# -*- coding: utf-8 -*-
"""O que o executor e o revisor de área edificada têm em comum: linhas que fecham os polígonos e o indício de construção na imagem."""
import math
import os

import numpy as np
from osgeo import gdal, ogr
from qgis.core import QgsFeatureRequest, QgsGeometry, QgsProject, QgsRectangle
from qgis.PyQt.QtCore import QMetaType

from . import faces as G
from . import imagem as V
from .base import Tarefa, eh_curva, eh_osm, matriz
from .faces import comprimento, linha, partes_linha, ponto

TIPO = dict(varchar=QMetaType.Type.QString, smallint=QMetaType.Type.Int, integer=QMetaType.Type.Int)
NOMES = dict(R="vias", F="ferrovias", H="hidrografia", O="outras linhas")


def dec(x, n=1):
    return f"{x:.{n}f}".replace(".", ",")


def r1(p):
    return (round(p[0], 1), round(p[1], 1))


class Comum(Tarefa):
    _lim = None

    def _camadas_de(self, letra):
        nomes = (self.est["camadas_limite"] or {}).get(letra) or self.par["linhas"][letra]
        l = [c for n in nomes for c in QgsProject.instance().mapLayersByName(n) if c.isValid()]
        for c in l:
            if eh_osm(c):
                raise ValueError(f"{c.name()} vem do OpenStreetMap, que não pode servir de limite: a geometria dele não se copia. Use as {NOMES[letra]} extraídas sobre a imagem.")
            if eh_curva(c):
                raise ValueError(f"{c.name()} é curva de nível, que não fecha polígono: ela não é um limite no terreno. Desenhe o delimitador desse lado, pela imagem.")
        return l

    def _curvas(self):
        """(nomes das camadas de curva de nível abertas no projeto, união das curvas na área ou None). Nunca são limite: servem para achar contorno que se apoiou nelas."""
        nomes, gs = [], []
        r = self._area().boundingBox()
        for c in QgsProject.instance().mapLayers().values():
            if not eh_curva(c):
                continue
            nomes.append(c.name())
            t = self._tr(c.crs(), self.est["crs"])
            for f in c.getFeatures(QgsFeatureRequest().setFilterRect(self._tr(self.est["crs"], c.crs()).transformBoundingBox(r))):
                g = QgsGeometry(f.geometry())
                g.transform(t)
                gs += [linha(p) for p in partes_linha(g.intersection(self._area()))]
        return sorted(set(nomes)), QgsGeometry.unaryUnion(gs) if gs else None

    def _na_curva(self, g, curvas):
        """Trechos da linha g que correm em cima de uma curva de nível: a menos de 1 m dela, por mais de 30 m. Cruzar não conta."""
        if curvas is None or g.distance(curvas) > 1:
            return []
        z = g.intersection(curvas.buffer(1, 4))
        return [p for p in partes_linha(z.mergeLines() if z.isMultipart() else z) if comprimento(p) > 30]

    def _cobertura(self, camada, faces):
        """{chave: parte coberta} pelos polígonos da camada; vazio se a camada não chega à área. faces: {chave: geometria}."""
        c = self._camada(camada)
        t, gs = self._tr(c.crs(), self.est["crs"]), []
        for f in c.getFeatures():
            if f.hasGeometry():
                g = QgsGeometry(f.geometry())
                g.transform(t)
                gs.append(g)
        if not gs or not self._area().boundingBox().intersects(t.transformBoundingBox(c.extent())):
            return {}
        perto = [g for g in gs if self._motor.intersects(g.constGet())]
        if not perto:
            return {k: 0.0 for k in faces}
        u = G.une(perto)
        return {k: g.intersection(u).area() / max(g.area(), .01) for k, g in faces.items()}

    def _limites(self):
        """[(letra, pontos)] das linhas que já existem, cortadas na área."""
        if self._lim is None:
            a = self._area()
            corte, self._lim, self._masc = a.buffer(.3, 4), [], []
            for letra in "RFHO":
                for c in self._camadas_de(letra):
                    t = self._tr(c.crs(), self.est["crs"])
                    ret = self._tr(self.est["crs"], c.crs()).transformBoundingBox(corte.boundingBox())
                    for f in c.getFeatures(QgsFeatureRequest().setFilterRect(ret)):
                        g = QgsGeometry(f.geometry())
                        g.transform(t)
                        self._lim += [(letra, p) for p in partes_linha(g.intersection(corte)) if comprimento(p) > .01]
            for n in self.par["mascaras"]["camadas"]:
                for c in QgsProject.instance().mapLayersByName(n):
                    t = self._tr(c.crs(), self.est["crs"])
                    for f in c.getFeatures():
                        g = QgsGeometry(f.geometry())
                        g.transform(t)
                        if g.intersects(a):
                            self._masc.append(g)
            self._ilim = G.indice([linha(p) for _, p in self._lim])
        return self._lim

    def _quase(self):
        """Pontas de vias, ferrovias e rios que param perto de outra linha sem tocar: a face vaza por ali."""
        l, out = [p for _, p in self._limites()], []
        gs = [linha(p) for p in l]
        for i, k, q in G.pontas_livres(l):
            if not self._dentro(q):
                continue  # cortada um pouco além da moldura
            g = ponto(q)
            d = [gs[j].distance(g) for j in self._ilim.intersects(g.buffer(6, 4).boundingBox()) if j != i]
            d = min(d + [self._borda(q)], default=99)
            if .001 < d < 5:
                out.append(dict(centro=r1(q), falta_m=round(d, 3)))
        return out

    # ================================================== indício na imagem
    def _indicio(self):
        """Grade de 5 m com o indício de telhado (0 a 1), calculada uma vez por imagem e área."""
        arq, meta = self._arq("indicio.npy"), self.est.get("indicio")
        im = self._imagem()
        chave = [self.est["imagem"], self.est["area"]]
        if meta and meta["chave"] == chave and os.path.exists(arq):
            return np.load(arq), meta["x0"], meta["y1"]
        cel, lado, px = V.CELULA, 1000.0, 2000
        b = self._area().boundingBox().buffered(60)
        x0, y1 = math.floor(b.xMinimum() / cel) * cel, math.ceil(b.yMaximum() / cel) * cel
        nx, ny = math.ceil((b.xMaximum() - x0) / lado), math.ceil((y1 - b.yMinimum()) / lado)
        k = int(lado / cel)
        g = np.zeros((ny * k, nx * k), np.float32)
        for j in range(ny):
            for i in range(nx):
                c = (x0 + (i + .5) * lado, y1 - (j + .5) * lado)
                q = QgsGeometry.fromRect(QgsRectangle(c[0] - lado / 2, c[1] - lado / 2, c[0] + lado / 2, c[1] + lado / 2))
                if self._motor.intersects(q.constGet()):
                    g[j * k:(j + 1) * k, i * k:(i + 1) * k] = V.grade(matriz(self._render(c[0], c[1], lado, px, [im])), lado / px)
        np.save(arq, g)
        self.est["indicio"] = dict(chave=chave, x0=x0, y1=y1)
        self._grava_estado()
        return g, x0, y1

    def _mancha_imagem(self):
        """Máscara (células de 5 m) do que parece conjunto edificado: indício alto em volta, vãos de até 20 m fechados."""
        g, x0, y1 = self._indicio()
        m = V.caixa_media(g, 2) > self.par["indicio_edificado"]["valor"]
        r = max(1, int(self.minimo("juntar_mm") / 2 / V.CELULA))
        return V.abre(V.fecha(m, r), 1), x0, y1

    def _carimba(self, fs, forma, x0, y1):
        """Número da face em cada célula da grade."""
        d = gdal.GetDriverByName("MEM").Create("", forma[1], forma[0], 1, gdal.GDT_Int32)
        d.SetGeoTransform((x0, V.CELULA, 0, y1, 0, -V.CELULA))
        v = ogr.GetDriverByName("MEM" if ogr.GetDriverByName("Memory") is None else "Memory").CreateDataSource("f")
        l = v.CreateLayer("f", None, ogr.wkbPolygon)
        l.CreateField(ogr.FieldDefn("k", ogr.OFTInteger))
        for k, x in fs.items():
            f = ogr.Feature(l.GetLayerDefn())
            f.SetField(0, k)
            f.SetGeometry(ogr.CreateGeometryFromWkb(bytes(x["g"].asWkb())))
            l.CreateFeature(f)
        gdal.RasterizeLayer(d, [1], l, options=["ATTRIBUTE=k"])
        return d.ReadAsArray()
