# -*- coding: utf-8 -*-
"""As duas rotinas finais do DSGTools na área de trabalho: geometria inválida e vértice não compartilhado. O agente corrige o que é dele."""
import collections
import math

from qgis.core import QgsApplication, QgsFeature, QgsFeatureRequest, QgsGeometry, QgsPointXY, QgsRectangle, QgsVectorLayer, QgsWkbTypes

from .base import limpo
from .faces import partes_area, partes_linha, ponto

INVALIDA = "dsgtools:identifyandfixinvalidgeometries"
CRUZA, BORDA = "dsgtools:identifyunsharedvertexonintersectionsalgorithm", "dsgtools:identifyunsharedvertexonsharededgesalgorithm"
RAIO = 1e-5                # graus, o do fluxo oficial (edgv_topo, gerais_edit_area_edificada); 1 m em camada métrica
JUNTO = .02                # m: até aqui o vértice entra sem mudar a forma
SEM = "O DSGTools não está instalado ou ativo neste QGIS."


def sem_repetido(g, geografica):
    """A mesma geometria sem vértices seguidos no mesmo lugar (a menos de 1 mm), que o QGIS conta como duplicados."""
    if g.type() == QgsWkbTypes.GeometryType.PointGeometry:
        return g
    area = g.type() == QgsWkbTypes.GeometryType.PolygonGeometry

    folga = 1e-8 if geografica else .001

    def tira(l):
        out = []
        for p in l:
            if not out or max(abs(p[0] - out[-1][0]), abs(p[1] - out[-1][1])) > folga:
                out.append(p)
        if len(out) > 1 and tuple(out[-1]) != tuple(l[-1]):   # a ponta da linha e o fecho do anel não saem do lugar
            out[-1] = l[-1]
        return out if len(out) > (3 if area else 1) else l
    multi = g.isMultipart()
    if area:
        n = QgsGeometry.fromMultiPolygonXY([[[QgsPointXY(*p) for p in tira(a)] for a in q] for q in partes_area(g)])
    else:
        n = QgsGeometry.fromMultiPolylineXY([[QgsPointXY(*p) for p in tira(l)] for l in partes_linha(g)])
    if not multi:
        n.convertToSingleType()
    return n


class Rotinas:
    def _da_area(self, c):
        """[feições da camada que tocam a área]"""
        r = self._tr(self.est["crs"], c.crs()).transformBoundingBox(self._area().boundingBox().buffered(2))
        area, t = self._area().buffer(1, 4), self._tr(c.crs(), self.est["crs"])
        out = []
        for f in c.getFeatures(QgsFeatureRequest().setFilterRect(r)):
            g = QgsGeometry(f.geometry())
            g.transform(t)
            if g.intersects(area):
                out.append(f)
        return out

    @staticmethod
    def _copia(c, fs, crs):
        """Cópia em memória, com as coordenadas exatas: as rotinas leem a camada inteira, e aqui só interessa a área."""
        m = QgsVectorLayer(f"{QgsWkbTypes.displayString(c.wkbType())}?crs={crs.authid()}", c.name(), "memory")
        fs_ = []
        for f in fs:
            q = QgsFeature()
            q.setGeometry(f.geometry())
            fs_.append(q)
        m.dataProvider().addFeatures(fs_)
        return m

    def _invalidas(self, camadas, crs):
        """Primeira rotina: ({camada: [motivo]}, [cópias da área, sem as feições inválidas]). A segunda rotina para se encontrar geometria inválida."""
        import processing
        ruins, copias = {}, []
        for c in camadas:
            m = self._copia(c, self._da_area(c), crs)
            if m.featureCount():
                fl = list(processing.run(INVALIDA, dict(INPUT=m, SELECTED=False, IGNORE_CLOSED=False, TYPE=False, FLAGS="memory:"))["FLAGS"].getFeatures())
                if fl:
                    ruins[c.name()] = [str(f["reason"]).strip() for f in fl]
                    fora = [f.id() for f in m.getFeatures() if any(f.geometry().distance(x.geometry()) < 1e-9 for x in fl)]
                    m.dataProvider().deleteFeatures(fora)
                copias.append(m)
        return ruins, copias

    @staticmethod
    def _soltos(copias, crs):
        """Segunda rotina, nos cruzamentos e nas bordas comuns: os pontos dos vértices não compartilhados, no sistema crs."""
        import processing
        L, A = QgsWkbTypes.GeometryType.LineGeometry, QgsWkbTypes.GeometryType.PolygonGeometry
        base = dict(INPUT_LINES=[m for m in copias if m.geometryType() == L], INPUT_POLYGONS=[m for m in copias if m.geometryType() == A], SELECTED=False, FLAGS="memory:")
        ps, out = [], {}
        if base["INPUT_LINES"] or base["INPUT_POLYGONS"]:
            ps += processing.run(CRUZA, dict(base, INPUT_POINTS=[]))["FLAGS"].getFeatures()
            ps += processing.run(BORDA, dict(base, SEARCH_RADIUS=RAIO if crs.isGeographic() else 1.0))["FLAGS"].getFeatures()
        for f in ps:
            for v in f.geometry().asMultiPoint() if f.geometry().isMultipart() else [f.geometry().asPoint()]:
                out[v.x(), v.y()] = v
        return list(out.values())

    def _vertice_em(self, c, f, p, m):
        """Dá à feição f um vértice exatamente em p, se ela passa a menos de JUNTO. m: metros por unidade da camada, em x e y. Devolve a geometria nova ou None."""
        g = QgsGeometry(f.geometry())

        def dist(a):
            return math.hypot((a.x() - p.x()) * m[0], (a.y() - p.y()) * m[1])
        v, i, ant, dep, _ = g.closestVertex(p)
        if dist(v) == 0:
            return None
        if dist(v) < JUNTO:
            g.moveVertex(p.x(), p.y(), i)          # em anel fechado, o QGIS move o primeiro e o último juntos
            return sem_repetido(g, c.crs().isGeographic())
        _, na, dep, _ = g.closestSegmentWithContext(p, 0.0)
        if dist(na) >= JUNTO:
            return None
        g.insertVertex(p.x(), p.y(), dep)
        return g

    def _corrige_vertices(self, pontos, minhas, vizinhas, inserir, postos, ids):
        """Leva cada ponto apontado a todas as linhas e polígonos que passam por ele. Quem manda na coordenada é a via, a ferrovia ou o rio; depois o delimitador."""
        mudou, crs = 0, minhas[0].crs()
        tm = self._tr(crs, self.est["crs"])
        for p in pontos:
            q = tm.transform(p)
            if not self._area().buffer(1, 4).contains(ponto((q.x(), q.y()))):
                continue
            passa = []
            for c in vizinhas + minhas:
                t = self._tr(self.est["crs"], c.crs())
                r = t.transformBoundingBox(QgsRectangle(q.x() - 1, q.y() - 1, q.x() + 1, q.y() + 1))
                pc = self._tr(crs, c.crs()).transform(p) if c.crs() != crs else p
                m = (2 / r.width(), 2 / r.height())
                for f in c.getFeatures(QgsFeatureRequest().setFilterRect(r)):
                    na = f.geometry().closestSegmentWithContext(pc, 0.0)[1]
                    if math.hypot((na.x() - pc.x()) * m[0], (na.y() - pc.y()) * m[1]) < JUNTO:
                        v = f.geometry().closestVertex(pc)[0]
                        passa.append((c, f, m, v if math.hypot((v.x() - pc.x()) * m[0], (v.y() - pc.y()) * m[1]) < JUNTO else None))
            if not any(c in minhas for c, *_ in passa):
                continue                                 # encontro de outra subfase: só entra no relato
            ref = next(((c, v) for c, _, _, v in passa if v is not None), None)
            alvo = self._tr(ref[0].crs(), crs).transform(ref[1]) if ref and ref[0].crs() != crs else ref[1] if ref else p
            for c, f, m, v in passa:
                if c in vizinhas and (v is not None or not inserir):
                    continue
                if c in minhas and str(limpo(f["id"])) not in ids[c.id()]:
                    continue                             # do vizinho, ou de quem extraiu antes: não toca
                g = self._vertice_em(c, f, self._tr(crs, c.crs()).transform(alvo) if c.crs() != crs else alvo, m)
                if g is None or (not c.isEditable() and not c.startEditing()):
                    continue
                c.beginEditCommand("Agente de área edificada: vértice compartilhado")
                c.changeGeometry(f.id(), g)
                c.endEditCommand()
                mudou += 1
                if c in vizinhas:
                    postos[c.id()] += 1
        return mudou

    def _corrige_invalidas(self, c, minhas_ids):
        """Tira vértice repetido e refaz o que segue inválido, se a forma não muda. Devolve quantas mudou."""
        n = 0
        for f in self._da_area(c):
            if str(limpo(f["id"])) not in minhas_ids:
                continue
            velha = QgsGeometry(f.geometry())
            g = sem_repetido(velha, c.crs().isGeographic())
            if not g.isGeosValid():
                z = g.makeValid()
                partes = [x for x in z.asGeometryCollection() if x.type() == velha.type()] or [z]
                z = QgsGeometry.collectGeometry(partes) if len(partes) > 1 else partes[0]
                if z.type() == velha.type() and z.isGeosValid() and abs(z.area() - velha.area()) <= 1e-6 * max(velha.area(), 1e-12) and (velha.isMultipart() or len(partes) == 1):
                    g = z
                    g.convertToMultiType() if velha.isMultipart() else g.convertToSingleType()
            if g.asWkb() != velha.asWkb() and (c.isEditable() or c.startEditing()):
                c.beginEditCommand("Agente de área edificada: geometria inválida")
                c.changeGeometry(f.id(), g)
                c.endEditCommand()
                n += 1
        return n

    def rotinas_dsgtools(self, vertices=True):
        """Roda as rotinas do DSGTools na área e corrige: geometria inválida, vértice duplicado e vértice não compartilhado. gravar() já chama.

        vertices=False não insere vértice em via, ferrovia nem rio. O que é encontro só de outras subfases não é corrigido aqui; volta contado.
        """
        reg = QgsApplication.processingRegistry()
        if any(not reg.algorithmById(a) for a in (INVALIDA, CRUZA, BORDA)):
            return dict(erro=SEM + " As duas rotinas finais não rodaram: ative o DSGTools e chame rotinas_dsgtools().")
        dest = self.est["destino"]
        minhas = [self._camada(dest[n]) for n in ("delimitador_area_edificada_l", "cobter_area_edificada_a") if n in dest]
        vizinhas = [c for x in "RFHO" for c in self._camadas_de(x)]
        ids = {c.id(): {str(i) for i in self.est["gravadas"].get(c.name(), [])} for c in minhas}
        antes, postos, voltas, crs = None, collections.Counter(), 0, minhas[0].crs()
        while True:
            ruins, copias = self._invalidas(minhas + vizinhas, crs)
            n_ruins = sum(map(len, ruins.values()))
            if sum(self._corrige_invalidas(c, ids[c.id()]) for c in minhas if c.name() in ruins):
                ruins, copias = self._invalidas(minhas + vizinhas, crs)
            pontos = self._soltos(copias, crs)
            antes = antes or (n_ruins, len(pontos))
            if voltas == 5:
                break
            n = self._corrige_vertices(pontos, minhas, vizinhas, vertices, postos, ids)
            if not n:
                break
            voltas += 1
        tm, meus, outros = self._tr(crs, self.est["crs"]), [], 0
        moldura = 0
        deles = {(p.x(), p.y()) for p in self._soltos(self._invalidas(vizinhas, crs)[1], crs)} if pontos and vizinhas else set()  # o que já seria apontado sem a área edificada
        for p in pontos:
            q = tm.transform(p)
            r = QgsRectangle(q.x() - 1.2, q.y() - 1.2, q.x() + 1.2, q.y() + 1.2)
            if self._borda((q.x(), q.y())) < 1.2:
                moldura += 1                             # a via cruza a moldura em ângulo fechado, e o canto do polígono fica ao lado dela
            elif (p.x(), p.y()) not in deles and any(self._passa(c, r) for c in minhas):
                meus.append((round(q.x(), 1), round(q.y(), 1)))
            else:
                outros += 1
        nossos = {c.name() for c in minhas}
        self._lim = None
        r = dict(achados=dict(geometrias_invalidas=antes[0], vertices_nao_compartilhados=antes[1]), invalidas_que_restam={k: v for k, v in ruins.items() if k in nossos},
                 nao_compartilhados_que_restam=meus[:20], de_outras_subfases=dict(geometrias_invalidas={k: len(v) for k, v in ruins.items() if k not in nossos}, vertices_nao_compartilhados=outros), junto_da_moldura=moldura,
                 vertices_postos={self._camada(i).name(): n for i, n in postos.items()})
        r["ok"] = not r["invalidas_que_restam"] and not meus
        self.est["rotinas"] = r
        self._guardar("rotinas_dsgtools", ok=r["ok"], achados=r["achados"], restam=len(meus))
        return r

    def _passa(self, c, r):
        """Alguma feição da camada passa no retângulo r, dado em metros?"""
        z = self._tr(self.est["crs"], c.crs()).transformBoundingBox(r)
        g = QgsGeometry.fromRect(z)
        return any(f.geometry().type() == QgsWkbTypes.GeometryType.LineGeometry and f.geometry().intersects(g) or QgsGeometry(f.geometry().constGet().boundary()).intersects(g)
                   for f in c.getFeatures(QgsFeatureRequest().setFilterRect(z)))
