# -*- coding: utf-8 -*-
"""O que o executor e o revisor de vegetação têm em comum: linhas que fecham os polígonos, medidas da imagem e cores dos tipos."""
import math
import os
import re

import numpy as np
from osgeo import gdal, ogr
from qgis.core import QgsFeatureRequest, QgsGeometry, QgsProject, QgsRectangle
from qgis.PyQt.QtCore import QMetaType, QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QBrush, QColor, QFont, QPainterPath

from . import faces as G
from . import imagem as V
from .base import Tarefa, caixa_texto, matriz
from .faces import comprimento, contorno, dentro, linha, partes_area, partes_linha, poligono, ponto

TIPO = dict(varchar=QMetaType.Type.QString, smallint=QMetaType.Type.Int, integer=QMetaType.Type.Int)
NOMES = dict(R="vias", F="ferrovias", H="hidrografia", A="área edificada", O="outras linhas")
CORES_TIPO = {601: (0, 150, 60), 602: (120, 190, 60), 1296: (0, 110, 120), 201: (0, 120, 160), 501: (90, 140, 90), 701: (230, 140, 30), 801: (190, 120, 60), 1200: (170, 150, 40),
              401: (240, 200, 120), 301: (0, 200, 230), 901: (245, 235, 60), 198: (190, 230, 90),
              196: (140, 60, 230), 194: (255, 130, 150)}
TSI = "elemnat_terreno_sujeito_inundacao_a"
ESTRUTURA = {1: "mata fechada", 2: "vegetação aberta", 3: "terreno liso", 4: "solo exposto"}


def cor_tipo(t):
    """Cor de cada tipo nas telas. Cultivo em rosa, terreno exposto em vermelho."""
    if t is None:
        return (255, 255, 255)
    t = int(t)
    return CORES_TIPO.get(t) or ((230, 90, 210) if t < 200 else (235, 60, 40) if 1000 <= t < 1100 else (160, 160, 255))


def dec(x, n=1):
    return f"{x:.{n}f}".replace(".", ",")


def r1(p):
    return (round(float(p[0]), 1), round(float(p[1]), 1))


CURVA = re.compile(r"curvas?[ _-]*(de[ _-]*)?(n[ií]vel|mestra|intermedi|auxiliar|batim)|isolinha|is[oó]ips|hipsom|isob[aá]t|contour", re.I)


class Comum(Tarefa):
    _lim = None

    @staticmethod
    def _curva(c):
        """Curva de nível ou batimétrica, pelo nome da camada, da tabela de origem ou pelos atributos da EDGV (cota e indice). É relevo: não é linha no terreno e não fecha polígono."""
        m = re.search(r"layername=([^|]+)|table=(\"[^\"]+\"(?:\.\"[^\"]+\")?)", c.source())  # a pasta e o banco podem ter curva no nome sem a camada ser uma
        tabela = (m.group(1) or m.group(2)) if m else os.path.basename(c.source().split("|")[0])
        return bool(CURVA.search(f"{c.name()} {tabela}")) or {"cota", "indice"} <= {n.lower() for n in c.fields().names()}

    def _curvas_no_limite(self):
        """Curvas de nível indicadas como linha que fecha polígono, por engano."""
        return sorted({n for l in (self.est["camadas_limite"] or {}).values() for n in l for c in QgsProject.instance().mapLayersByName(n) if self._curva(c)})

    def _camadas_de(self, letra):
        nomes = (self.est["camadas_limite"] or {}).get(letra) or self.par["linhas"][letra]
        return [c for n in nomes for c in QgsProject.instance().mapLayersByName(n) if c.isValid() and not self._curva(c)]

    def _limites_de_osm(self):
        """Camadas de limite que vieram de fonte não oficial, pelo nome: a geometria delas não pode ser copiada para o contorno da vegetação."""
        cs = [c for x in "RFHAO" for c in self._camadas_de(x)] + [c for c, _ in self._mascaras_abertas()]
        return sorted({c.name() for c in cs if self._origem_da_camada(c) == 3})

    def _mascaras_abertas(self):
        """[(camada, letra se o contorno dela tem de servir de linha)]"""
        par = {"cobter_massa_dagua_a": "delimitador_massa_dagua_l", "cobter_area_edificada_a": "delimitador_area_edificada_l", "llp_area_sem_dados_a": "delimitador_area_sem_dados_l"}
        out = []
        for n in self.par["mascaras"]["camadas"]:
            for c in QgsProject.instance().mapLayersByName(n):
                if c.isValid():
                    tem = any(x.featureCount() for x in QgsProject.instance().mapLayersByName(par[n]))
                    out.append((c, None if tem else self.par["mascaras"]["contorno"][n]))
        return out

    def _limites(self):
        """[(letra, pontos)] das linhas que já existem, cortadas na área."""
        if self._lim is None:
            a = self._area()
            corte, self._lim, self._masc, self._agua = a.buffer(.3, 4), [], [], []

            def le(c):
                t = self._tr(c.crs(), self.est["crs"])
                ret = self._tr(self.est["crs"], c.crs()).transformBoundingBox(corte.boundingBox())
                for f in c.getFeatures(QgsFeatureRequest().setFilterRect(ret)):
                    g = QgsGeometry(f.geometry())
                    g.transform(t)
                    yield g
            for letra in "RFHAO":
                for c in self._camadas_de(letra):
                    for g in le(c):
                        self._lim += [(letra, p) for p in partes_linha(g.intersection(corte)) if comprimento(p) > .01]
            for c, letra in self._mascaras_abertas():
                for g in le(c):
                    if g.intersects(a):
                        self._masc.append(g)
                        if c.name() == "cobter_massa_dagua_a":
                            self._agua.append(g)
                        if letra:
                            self._lim += [(letra, p) for p in partes_linha(contorno(g).intersection(corte)) if comprimento(p) > .01]
            self._ilim = G.indice([linha(p) for _, p in self._lim])
        return self._lim

    def _quase(self, exato=False):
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
                out.append(dict(centro=r1(q), falta_m=round(d, 3), **(dict(p=tuple(q)) if exato else {})))
        return out

    # ============================================ terreno sujeito a inundação
    def _junta_tsi(self, gs):
        """Um polígono por área contínua: a via ou o rio em linha não divide; só a massa d'água sai."""
        self._limites()
        u = G.une_faces(gs)
        if self._agua and not u.isEmpty():
            u = u.difference(G.une(self._agua))
        out = [g for p in partes_area(u) if (g := poligono(p)).area() > 1]
        for g in out:
            g.removeDuplicateNodes(.002)  # a união deixa vértices a micrômetros um do outro, que viram laço ao passar para graus
        return out

    def _longe_da_agua(self, g):
        """Metros até a hidrografia mais próxima, se passar do limite; senão None."""
        self._limites()
        lim = self.par["tsi"]["valor"]["agua_mm"] * self.escala / 1000
        perto = [linha(p) for i in self._ilim.intersects(g.boundingBox().buffered(lim)) for letra, p in [self._lim[i]] if letra == "H"] + self._agua
        if any(h.distance(g) <= lim for h in perto):
            return None
        return min([linha(p).distance(g) for letra, p in self._lim if letra == "H"], default=9999.0)

    def _pinta_tsi(self, P, gs, centro, lado, px, ox=0, oy=0):
        """Hachura azul por cima da vegetação."""
        P.save()
        P.setClipRect(QRectF(ox, oy, px, px))
        for g in gs:
            c = self._caminho(g, lambda q: QPointF(ox + (q[0] - centro[0] + lado / 2) * px / lado, oy + (centro[1] + lado / 2 - q[1]) * px / lado))
            P.fillPath(c, QBrush(QColor(40, 90, 255, 220), Qt.BrushStyle.HorPattern))
        P.restore()

    # ================================================== medidas da imagem
    def _origem(self):
        b = self._area().boundingBox().buffered(60)
        return math.floor(b.xMinimum() / 10) * 10, math.ceil(b.yMaximum() / 10) * 10, math.ceil((b.xMaximum() - b.xMinimum()) / 10 + 1) * 10, math.ceil((b.yMaximum() - b.yMinimum()) / 10 + 1) * 10

    def _mosaico(self):
        """Imagem da área em 1 m por pixel, montada uma vez por imagem e área. Devolve (matriz, x da esquerda, y do topo)."""
        arq, meta = self._arq("imagem.npy"), self.est.get("mosaico")
        x0, y1, larg, alt = self._origem()
        chave = [self.est["imagem"], self.est["area"]]
        if not (meta == chave and os.path.exists(arq)):
            if not self.est["imagem"]:
                raise ValueError("Diga em definir(imagem=...) a ortoimagem local ou o WMS aberto no QGIS.")
            if (e := self._confere_imagem(self._camada(self.est["imagem"]), self.est.get("teste"))):
                raise ValueError(e["erro"])
            lado, im = 1000, self._camada(self.est["imagem"])
            m = np.zeros((alt, larg, 3), np.uint8)
            for j in range(0, alt, lado):
                for i in range(0, larg, lado):
                    q = QgsGeometry.fromRect(QgsRectangle(x0 + i, y1 - j - lado, x0 + i + lado, y1 - j))
                    if self._motor.intersects(q.constGet()):
                        z = matriz(self._render(x0 + i + lado / 2, y1 - j - lado / 2, float(lado), lado, [im]))[:alt - j, :larg - i]
                        m[j:j + z.shape[0], i:i + z.shape[1]] = z
            np.save(arq, m)
            self.est["mosaico"] = chave
            self._grava_estado()
            for v in ("celulas.npy",):
                if os.path.exists(self._arq(v)):
                    os.remove(self._arq(v))
        return np.load(arq, mmap_mode="r"), x0, y1

    def _celulas(self):
        """(medidas por célula de 5 m, x0, y1). Medidas: brilho (log), verde, vermelho, textura."""
        m, x0, y1 = self._mosaico()
        arq = self._arq("celulas.npy")
        if not os.path.exists(arq):
            np.save(arq, V.por_celula(V.medidas(np.asarray(m)), int(V.CELULA / V.MPP)))
        return np.load(arq), x0, y1

    def _limiares(self):
        return dict(self.par["limiares"]["valor"], **(self.est.get("limiares") or {}))

    def _estrutura(self):
        """Grade de 5 m: 1 mata fechada, 2 vegetação aberta, 3 terreno liso, 4 solo exposto."""
        f, x0, y1 = self._celulas()
        z, b = self._limiares(), np.exp(f[:, :, 0]) - 10
        e = np.full(b.shape, 2, np.uint8)
        e[f[:, :, 3] < z["lisa_textura"]] = 3
        e[(f[:, :, 1] < z["exposta_verde"]) & (f[:, :, 2] > z["exposta_vermelho"]) & (b > z["exposta_brilho"])] = 4
        e[(b < z["densa_brilho"]) & (f[:, :, 1] > z["densa_verde"]) & (f[:, :, 3] > z["densa_textura"])] = 1
        return e, x0, y1

    def _destoa(self, grupos):
        """[(tipo, anel, m², o que a imagem mostra)] onde a imagem mostra outra coisa que o tipo dado, em mancha maior que o mínimo. grupos: [(tipo, [polígonos])]."""
        e, x0, y1 = self._estrutura()
        geo, minimo, out = (x0, V.CELULA, 0, y1, 0, -V.CELULA), self.minimo("area_min_mm2"), []
        for t, gs in grupos:
            espera = self.par["estrutura_esperada"]["valor"].get(str(t))
            if not espera or not gs:
                continue
            c = self._carimba({1: dict(g=G.une(gs))}, e.shape, x0, y1) == 1
            for s in (1, 2, 3, 4):
                if s in espera:
                    continue
                m = c & (V.caixa_media(e == s, 4) > .6)  # maioria em 45 m: clareira e copa isolada não contam
                for p in V.poligonos(V.abre(m, 4), geo, minimo / 2):
                    g = poligono(p)
                    if g.area() >= minimo:
                        out.append((t, p[0], round(g.area()), s))
        return out

    def _carimba(self, fs, forma, x0, y1, cel=V.CELULA):
        """Número da face em cada célula da grade."""
        d = gdal.GetDriverByName("MEM").Create("", forma[1], forma[0], 1, gdal.GDT_Int32)
        d.SetGeoTransform((x0, cel, 0, y1, 0, -cel))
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

    # ================================================================ telas
    def _caminho(self, g, tela):
        c = QPainterPath()
        for p in partes_area(g):
            for a in p:
                c.moveTo(tela(a[0]))
                for q in a[1:]:
                    c.lineTo(tela(q))
        return c

    def _pinta_faces(self, P, itens, centro, lado, px, ox=0, oy=0, ids=True, forte=80):
        """itens: [(nome, polígono, tipo | None | 'mascara')]. Cada tipo com a sua cor; sem tipo, branco. Devolve os nomes que aparecem, com o tipo."""
        P.save()
        P.setClipRect(QRectF(ox, oy, px, px))
        e, ret = px / lado, QgsRectangle(centro[0] - lado / 2, centro[1] - lado / 2, centro[0] + lado / 2, centro[1] + lado / 2)

        def tela(q):
            return QPointF(ox + (q[0] - centro[0] + lado / 2) * e, oy + (centro[1] + lado / 2 - q[1]) * e)
        rot, vis = [], {}
        for k, g, t in itens:
            if not g.boundingBoxIntersects(ret):
                continue
            r = g.intersection(QgsGeometry.fromRect(ret))
            if r.isEmpty() or r.area() < 1:
                continue
            if t == "mascara":
                P.fillPath(self._caminho(g, tela), QBrush(QColor(60, 90, 255, 70)))
                continue
            vis[k] = t
            P.fillPath(self._caminho(g, tela), QBrush(QColor(*cor_tipo(t), 130 if t is None else forte)))
            if math.sqrt(r.area()) * e > 30:
                rot.append((k, t, tela(dentro(max((poligono(p) for p in partes_area(r)), key=lambda g: g.area())))))
        if ids:
            P.setFont(QFont("Arial", 9))
            for k, t, q in rot:
                s = f"{k}: {'?' if t is None else t}"
                w = 7 * len(s) + 6
                caixa_texto(P, q.x() - w / 2, q.y() - 7, w, 14, s, "#%02x%02x%02x" % tuple(min(255, c + 60) for c in cor_tipo(t)), 170)
        P.restore()
        return vis
