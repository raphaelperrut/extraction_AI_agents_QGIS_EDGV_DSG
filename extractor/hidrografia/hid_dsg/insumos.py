# -*- coding: utf-8 -*-
"""Insumos comuns ao extrator e ao revisor: MDT, imagem da área inteira, base da ANA, e conversões de geometria."""
import collections
import math
import os
import re

import numpy as np
from osgeo import gdal
from qgis.core import QgsField, QgsFields, QgsGeometry, QgsPointXY, QgsWkbTypes
from qgis.PyQt.QtCore import QMetaType, QUrl, QUrlQuery

from . import imagem as V
from . import nomes as N
from . import relevo as T
from .base import limpo, matriz
from .rede import comprimento, ponto_em, projeta

ANA = "https://portal1.snirh.gov.br/arcgis/rest/services/SPR/BHO2017_50K_TRECHODRENAGEM/MapServer/0"
ANA_MASSAS = "https://portal1.snirh.gov.br/arcgis/rest/services/SPR/Massa_dagua/MapServer/0"
LINHA, POLI = QgsWkbTypes.GeometryType.LineGeometry, QgsWkbTypes.GeometryType.PolygonGeometry
CLASSES = dict(massa_dagua="M", ilha="I", barragem="B", elemento_hidrografico="E", sumidouro_vertedouro="S", vala="V", terreno_sujeito_inundacao="T",
               elemento_infraestrutura="X")
COM_FLUXO = (1, 2, 9, 10)
TIPO = dict(varchar=QMetaType.Type.QString, smallint=QMetaType.Type.Int, integer=QMetaType.Type.Int, real=QMetaType.Type.Double)


def dec(x, n=1):
    return f"{x:.{n}f}".replace(".", ",")


def linha(p):
    return QgsGeometry.fromPolylineXY([QgsPointXY(*q) for q in p])


def poligono(aneis):
    return QgsGeometry.fromPolygonXY([[QgsPointXY(*q) for q in a] for a in aneis])


def partes_linha(g):
    if g.isEmpty() or g.type() != LINHA:
        if not g.isEmpty() and g.isMultipart():
            return [p for x in g.asGeometryCollection() if x.type() == LINHA for p in partes_linha(x)]
        return []
    return [[(q.x(), q.y()) for q in p] for p in (g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]) if len(p) > 1]


def partes_area(g):
    if g.isEmpty():
        return []
    if g.type() != POLI:
        return [p for x in g.asGeometryCollection() if x.type() == POLI for p in partes_area(x)]
    return [[[(q.x(), q.y()) for q in a] for a in p] for p in (g.asMultiPolygon() if g.isMultipart() else [g.asPolygon()])]


def area_de(anel):
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(anel, anel[1:]))) / 2


class Insumos:
    """Precisa de Tarefa (pasta, área, imagem)."""

    @property
    def grade(self):
        if self._g is None:
            if not self.est["mdt"]:
                raise ValueError("Informe o MDT com usar_mdt().")
            self._g = T.Grade(self._arq("mdt.tif"))
        return self._g

    def usar_mdt(self, fontes, celula=15.0):
        """MDT da área: camadas do projeto, arquivos ou uma pasta de quadrículas (FathomDEM, por exemplo). Leva para metros e UTM.

        A unidade vem dos metadados do arquivo; confira o mínimo e o máximo devolvidos com a altitude da região.
        """
        fontes = [fontes] if isinstance(fontes, str) or hasattr(fontes, "id") else list(fontes)
        g = self._area().buffer(1500, 4)
        cx, gg = g.boundingBox(), QgsGeometry(g)
        gg.transform(self._tr(self.est["crs"], "EPSG:4326"))
        b, arqs = gg.boundingBox(), []
        for f in fontes:
            if hasattr(f, "id") or not os.path.exists(str(f)):
                arqs.append(self._camada(f).source().split("|")[0])
            elif os.path.isdir(f):
                for n in sorted(os.listdir(f)):
                    m = re.match(r"([ns])(\d\d)_?([ew])(\d{3}).*\.tif$", n, re.I)
                    if m:  # quadrícula de 1 grau com o canto sudoeste no nome
                        y, x = int(m[2]) * (1 if m[1].lower() == "n" else -1), int(m[4]) * (1 if m[3].lower() == "e" else -1)
                        if x < b.xMaximum() and x + 1 > b.xMinimum() and y < b.yMaximum() and y + 1 > b.yMinimum():
                            arqs.append(os.path.join(f, n))
            else:
                arqs.append(f)
        if not arqs:
            return dict(erro="Nenhuma quadrícula cobre a área.")
        r = T.ler(arqs, self._arq("mdt.tif"), self.est["crs"], [cx.xMinimum(), cx.yMinimum(), cx.xMaximum(), cx.yMaximum()], celula)
        self.est["mdt"], self._g = r, None
        self._guardar("usar_mdt", arquivos=[os.path.basename(a) for a in arqs])
        if r["sem_dado"] > 0:
            r["aviso"] = "Há células sem dado; falta quadrícula ou a área toca o limite do MDT."
        return r

    def _mosaico(self, mpp=2.5, folga=250.0):
        """Imagem da área inteira numa matriz só, para procurar a mata ciliar. Fica guardada na pasta."""
        if getattr(self, "_mos", None) is not None:
            return self._mos
        arq, im = self._arq("mosaico.npz"), self._camada(self.est["imagem"])
        self._confere_imagem([im])
        chave = f'{im.source()}|{self.est["area"]}'
        if os.path.exists(arq):
            d = np.load(arq, allow_pickle=False)
            if str(d["chave"]) == chave and "brecha" in d:
                self._bre = d["brecha"]
                self._mos = (d["rgb"], d["mata"], float(d["x0"]), float(d["y1"]), mpp)
                return self._mos
        b, n = self._area().boundingBox().buffered(folga), 1000
        x0, y1, lado = b.xMinimum(), b.yMaximum(), n * mpp
        nx, ny = math.ceil(b.width() / lado), math.ceil(b.height() / lado)
        rgb = np.zeros((ny * n, nx * n, 3), np.uint8)
        for j in range(ny):
            for i in range(nx):
                q = self._render(x0 + (i + .5) * lado, y1 - (j + .5) * lado, lado, n, [im])
                rgb[j * n:(j + 1) * n, i * n:(i + 1) * n] = matriz(q)
        rgb = rgb[:math.ceil(b.height() / mpp), :math.ceil(b.width() / mpp)]
        f = V.mata(rgb)
        self._bre = (V.caixa_media(V.brechas(rgb, f), 1) * 255).astype(np.uint8)
        m = (V.caixa_media(f, 3) * 255).astype(np.uint8)
        np.savez(arq, rgb=rgb, mata=m, brecha=self._bre, x0=x0, y1=y1, chave=chave)
        self._mos = (rgb, m, x0, y1, mpp)
        return self._mos

    def _consulta(self, servico, folga):
        """Endereço da consulta de um serviço ArcGIS da ANA para a área."""
        g = self._area().buffer(folga, 4)
        g.transform(self._tr(self.est["crs"], "EPSG:4326"))
        b = g.boundingBox()
        u, q = QUrl(servico.rstrip("/") + "/query"), QUrlQuery()
        for k, v in dict(where="1=1", geometry=f"{b.xMinimum():.5f},{b.yMinimum():.5f},{b.xMaximum():.5f},{b.yMaximum():.5f}", geometryType="esriGeometryEnvelope", inSR="4326",
                         outSR="4674", spatialRel="esriSpatialRelIntersects", outFields="*", returnGeometry="true", f="geojson").items():
            q.addQueryItem(k, v)
        u.setQuery(q)
        return u.toString()

    def _linhas_fonte(self, camada, campo=None):
        c = self._camada(camada)
        t, ret = self._tr(c.crs(), self.est["crs"]), self._area().boundingBox().buffered(400)
        for f in c.getFeatures():
            g = QgsGeometry(f.geometry())
            g.transform(t)
            if g.boundingBox().intersects(ret):
                for p in partes_linha(g):
                    yield p, (N.nome_proprio(limpo(f[campo])) if campo else None), f

    def _mascara(self, geoms, gt, forma):
        """Polígonos -> máscara booleana na grade dada."""
        from osgeo import ogr
        r = gdal.GetDriverByName("MEM").Create("", forma[1], forma[0], 1, gdal.GDT_Byte)
        r.SetGeoTransform(gt)
        v = ogr.GetDriverByName("MEM" if ogr.GetDriverByName("Memory") is None else "Memory").CreateDataSource("m")
        l = v.CreateLayer("m", None, ogr.wkbPolygon)
        for g in geoms:
            f = ogr.Feature(l.GetLayerDefn())
            f.SetGeometry(ogr.CreateGeometryFromWkb(bytes(g.asWkb())))
            l.CreateFeature(f)
        gdal.RasterizeLayer(r, [1], l, burn_values=[1])
        return r.GetRasterBand(1).ReadAsArray().astype(bool)

    def _campos(self, d):
        c = QgsFields()
        for a in d["atributos"]:
            c.append(QgsField(a["nome"], TIPO[a["tipo"].split("(")[0]]))
        return c

    @staticmethod
    def _nome_por_perto(fonte, trechos, distancia):
        """fonte: [(pontos, nome)]; trechos: {chave: pontos}. Devolve ({chave: nome}, [dúvidas]) pelo rio que corre junto e no mesmo rumo."""
        feitos, duvida = {}, []
        for e, p in trechos.items():
            t, nota = comprimento(p), collections.defaultdict(list)
            for k in range(9):
                q, a = ponto_em(p, t * (k + .5) / 9)
                perto = {}
                for l, n in fonte:
                    d, _, _, b = projeta(q, l)
                    if d <= distancia and abs(math.cos(a - b)) > .35 and d < perto.get(n, 1e9):
                        perto[n] = d
                for n, d in perto.items():
                    nota[n].append(d)
            bons = sorted((sum(v) / len(v) + 40 * (9 - len(v)), n) for n, v in nota.items() if len(v) >= 5)
            if not bons:
                continue
            if len(bons) > 1 and bons[1][0] - bons[0][0] < 25:
                duvida.append(dict(id=e, opcoes=[b[1] for b in bons]))
            feitos[e] = bons[0][1]
        return feitos, duvida
