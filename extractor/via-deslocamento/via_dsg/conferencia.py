# -*- coding: utf-8 -*-
"""Conferência final com o DSGTools, na área de trabalho: geometrias inválidas e vértices não compartilhados.

As rotinas apontam; o agente corrige só o que ele gravou e roda de novo, para mostrar o que sobrou.
"""
import math

import processing
from qgis.core import QgsApplication, QgsFeatureRequest, QgsGeometry, QgsPoint, QgsProcessingFeedback, QgsWkbTypes

INVALIDAS = "dsgtools:identifyandfixinvalidgeometries"
CRUZAMENTOS = "dsgtools:identifyunsharedvertexonintersectionsalgorithm"
BORDAS = "dsgtools:identifyunsharedvertexonsharededgesalgorithm"


def _donas(c, ponto):
    """Feição ainda não salva vem sem número no apontamento: procura pelo lugar, de preferência a que está inválida."""
    l = [f for f in c.getFeatures(QgsFeatureRequest().setFilterRect(ponto.boundingBox().buffered(1e-7 if c.crs().isGeographic() else 0.01)))
         if f.geometry().distance(ponto) < 1e-7]
    return [f.id() for f in ([f for f in l if f.geometry().validateGeometry()] or l)[:1]]


class Conferencia:
    """Parte da classe Via que roda as rotinas do DSGTools."""

    def conferir_dsgtools(self, corrigir=True, outras=()):
        """Roda no fim as duas rotinas do DSGTools (geometrias inválidas e vértices não compartilhados) na área e corrige o gravado.

        outras: camadas de outros agentes, como a ferrovia, para conferir junto. Nelas nada muda: o que faltar aparece em "nos_vizinhos".
        gravar() já chama esta função. Tudo fica em edição, como as feições gravadas.
        """
        reg = QgsApplication.processingRegistry()
        if any(reg.algorithmById(a) is None for a in (INVALIDAS, CRUZAMENTOS, BORDAS)):
            r = dict(feita=False, aviso="DSGTools não instalado ou desativado: a conferência de geometrias inválidas e de vértices não compartilhados NÃO foi feita.")
            self.est["dsgtools"] = r
            self._guardar("conferir_dsgtools", feita=False)
            return r
        meus, camadas = self._gravados(), []
        for c, ids in meus:
            camadas.append((c, ids, self._na_area(c)))
        for o in outras:
            c = self._camada(o)
            camadas.append((c, set(), self._na_area(c)))
        camadas = [x for x in camadas if x[2]]
        antes = [(c, c.selectedFeatureIds()) for c, _, _ in camadas]
        try:
            for c, _, fids in camadas:
                c.selectByIds(list(fids))
            # primeiro as inválidas: a rotina de vértices não roda com geometria inválida na entrada
            ini, fim, mudou = {}, {}, 0
            for nome, roda in (("invalidas", self._invalidas), ("vertices", self._vertices)):
                ini[nome] = fim[nome] = roda(camadas)
                for _ in range(4):
                    n = self._corrige(camadas, nome, fim[nome]) if corrigir and fim[nome] else 0
                    if not n:
                        break
                    mudou += n
                    fim[nome] = roda(camadas)
            if mudou:
                fim["invalidas"] = self._invalidas(camadas)
        finally:
            for c, s in antes:
                c.selectByIds(s)
        sobra, vizinhos, falsos = [], [], []
        for nome, l in (("geometria inválida", fim["invalidas"]), ("vértice não compartilhado", fim["vertices"])):
            for x in l:
                # a rotina de bordas às vezes repete um ponto onde todas as feições já têm vértice na mesma coordenada
                falso = x["fid"] is None and not any(self._sem_vertice(c, fids, x["geom"]) for c, _, fids in camadas)
                (falsos if falso else sobra if self._e_minha(camadas, x) else vizinhos).append(
                    dict(problema=nome, motivo=x["motivo"], centro=self._utm(x)))
        r = dict(feita=True, feicoes=sum(len(x[2]) for x in camadas),
                 antes=dict(invalidas=len(ini["invalidas"]), vertices=len(ini["vertices"])),
                 depois=dict(invalidas=len(fim["invalidas"]), vertices=len(fim["vertices"])), correcoes=mudou, sobrou=sobra[:40], nos_vizinhos=vizinhos[:40],
                 vertice_ja_existe=falsos[:40])
        self.est["dsgtools"] = r
        self._guardar("conferir_dsgtools", antes=r["antes"], depois=r["depois"], correcoes=mudou)
        return r

    # ------------------------------------------------------------ apoio
    def _gravados(self):
        """[(camada, ids gravados pelo agente)] nas classes de linha e de área, e nas de ponto."""
        out = [(self._camada(self.est["destino"]), set(self.est.get("gravadas") or []))]
        for nome, ids in (self.est.get("gravadas_t") or {}).items():
            c = self._camada_t(nome)
            if c is not None:
                out.append((c, set(ids)))
        return out

    def _na_area(self, c):
        area = self._area()
        area.transform(self._tr(self.est["crs"], c.crs()))
        return {f.id() for f in c.getFeatures(QgsFeatureRequest().setFilterRect(area.boundingBox())) if f.geometry().intersects(area)}

    @staticmethod
    def _tolerancia(c):
        """Cerca de 1 cm, na unidade da camada."""
        return 1e-7 if c.crs().isGeographic() else 0.01

    @staticmethod
    def _invalidas(camadas):
        fb, out = QgsProcessingFeedback(), []
        for c, _, _ in camadas:
            fl = processing.run(INVALIDAS, dict(INPUT=c, SELECTED=True, IGNORE_CLOSED=False, TYPE=False, FLAGS="memory:"), feedback=fb)["FLAGS"]
            for f in fl.getFeatures():
                g = QgsGeometry(f.geometry())
                for i in [int(f["featid"])] if str(f["featid"]).lstrip("-").isdigit() else _donas(c, g):
                    out.append(dict(camada=c, fid=i, motivo=str(f["reason"]).strip(), geom=g))
        return out

    def _vertices(self, camadas):
        T, fb, grupos, c0 = QgsWkbTypes.GeometryType, QgsProcessingFeedback(), {}, None
        for c, _, fids in camadas:
            # cópia só do que está na área e é válido: com seleção, a rotina de bordas não acha a camada
            copia = c.materialize(QgsFeatureRequest().setFilterFids(
                [f.id() for f in c.getFeatures(QgsFeatureRequest().setFilterFids(list(fids))) if not f.geometry().validateGeometry()]))
            if copia.featureCount():
                grupos.setdefault(c.geometryType(), []).append(copia)
                c0 = c if c0 is None or c.geometryType() != T.PointGeometry else c0
        lin, pol, pts = (grupos.get(t, []) for t in (T.LineGeometry, T.PolygonGeometry, T.PointGeometry))
        if not lin and not pol:
            return []
        out, vistos = [], set()
        for motivo, alg, par in (("cruzamento sem vértice nas duas feições", CRUZAMENTOS, dict(INPUT_POINTS=pts)),
                                 ("vértice de uma feição sobre a outra, sem vértice nela", BORDAS, dict(SEARCH_RADIUS=self._tolerancia(c0)))):
            fl = processing.run(alg, dict(par, INPUT_LINES=lin, INPUT_POLYGONS=pol, SELECTED=False, FLAGS="memory:"), feedback=fb)["FLAGS"]
            for f in fl.getFeatures():
                p = f.geometry().constGet()
                if (p.x(), p.y()) not in vistos:
                    vistos.add((p.x(), p.y()))
                    out.append(dict(camada=c0, fid=None, motivo=motivo, geom=QgsGeometry(f.geometry())))
        return out

    def _utm(self, x):
        g = QgsGeometry(x["geom"])
        g.transform(self._tr(x["camada"].crs(), self.est["crs"]))
        p = g.pointOnSurface().asPoint()
        return round(p.x(), 1), round(p.y(), 1)

    def _e_minha(self, camadas, x):
        """Falta algo numa feição gravada por este agente?"""
        for c, ids, fids in camadas:
            if x["fid"] is not None:
                if c is x["camada"]:
                    return str(c.getFeature(x["fid"])["id"]) in ids
                continue
            if ids and any(str(f["id"]) in ids for f, _ in self._sem_vertice(c, fids, x["geom"])):
                return True
        return False

    def _sem_vertice(self, c, fids, ponto):
        """(feição, geometria) que passam no ponto e não têm vértice exatamente nele."""
        p, tol, out = ponto.asPoint(), self._tolerancia(c), []
        if c.geometryType() == QgsWkbTypes.GeometryType.PointGeometry:
            return out
        for f in c.getFeatures(QgsFeatureRequest().setFilterRect(ponto.boundingBox().buffered(tol * 2))):
            if f.id() not in fids:
                continue
            g = QgsGeometry(f.geometry())
            borda = QgsGeometry(g.constGet().boundary()) if g.type() == QgsWkbTypes.GeometryType.PolygonGeometry else g
            if borda.distance(ponto) <= tol and not any(v.x() == p.x() and v.y() == p.y() for v in g.vertices()):
                out.append((f, g))
        return out

    def _corrige(self, camadas, nome, achado):
        """Tira vértice duplicado, conserta polígono inválido e insere o vértice que falta. Linha que cruza a si mesma fica para redesenhar."""
        n = 0
        for c, ids, fids in camadas:
            if not ids:
                continue
            if not c.isEditable() and not c.startEditing():
                continue
            c.beginEditCommand("Agente de via de deslocamento: conferência com o DSGTools")
            tol = self._tolerancia(c)
            for fid in {x["fid"] for x in achado if x["camada"] is c} if nome == "invalidas" else ():
                f = c.getFeature(fid)
                if str(f["id"]) not in ids:
                    continue
                g = QgsGeometry(f.geometry())
                g.removeDuplicateNodes(tol / 10)
                if g.type() == QgsWkbTypes.GeometryType.PolygonGeometry and not g.isGeosValid():
                    h = g.makeValid()
                    if h.type() == g.type() and (len(h.asGeometryCollection()) == 1 or g.isMultipart()):
                        g = h
                        if QgsWkbTypes.isMultiType(c.wkbType()):
                            g.convertToMultiType()
                if not g.isEmpty() and not g.equals(f.geometry()) or g.constGet().nCoordinates() != f.geometry().constGet().nCoordinates():
                    n += bool(c.changeGeometry(fid, g))
            for x in achado if nome == "vertices" else ():
                p = x["geom"].asPoint()
                for f, g in self._sem_vertice(c, fids, x["geom"]):
                    if str(f["id"]) not in ids:
                        continue
                    _, i, _, _, d2 = g.closestVertex(p)
                    if math.sqrt(d2) <= tol:  # já há vértice no mesmo lugar, com diferença de casa decimal: encaixa
                        g.moveVertex(p.x(), p.y(), i)
                    else:
                        # tolerância padrão do QGIS (1e-8) é de metros: em graus ela escolheria um segmento vizinho
                        antes, (_, _, i, _) = g.length(), g.closestSegmentWithContext(p, 1e-24)
                        g.insertVertex(QgsPoint(p.x(), p.y()), i)
                        if abs(g.length() - antes) > 4 * tol:
                            continue  # o vértice mudaria o traçado: fica apontado
                    n += bool(c.changeGeometry(f.id(), g))
            c.endEditCommand()
        return n
