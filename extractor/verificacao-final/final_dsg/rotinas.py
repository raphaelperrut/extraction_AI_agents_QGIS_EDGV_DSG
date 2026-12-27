# -*- coding: utf-8 -*-
"""Rotinas finais do DSGTools nas camadas do banco, só dentro da área de trabalho, e a correção do que elas acusam.

1. Geometria inválida, vértice repetido etc.: identifyandfixinvalidgeometries, que também corrige.
2. Vértice não compartilhado, nas interseções e nos segmentos em comum: o DSGTools identifica e daqui sai a correção, que
   insere o vértice que falta. Vértices a menos do raio um do outro viram um só, em todas as feições ao mesmo tempo.

Nada anda mais que três raios, somando tudo (6 cm com o raio que este agente usa). Tudo fica no buffer de edição; quem salva é o operador.
"""
import collections
import math
import re

import numpy as np
from qgis.core import QgsApplication, QgsFeatureRequest, QgsGeometry, QgsPointXY, QgsWkbTypes

INVALIDAS = "dsgtools:identifyandfixinvalidgeometries"
INTERSECOES = "dsgtools:identifyunsharedvertexonintersectionsalgorithm"
SEGMENTOS = "dsgtools:identifyunsharedvertexonsharededgesalgorithm"
LIMITE = 3
RAIO = 1e-5  # graus, cerca de 1,1 m: o mesmo raio dos modelos de validação da DSG
FALTA = "O DSGTools não está instalado ou ativo neste QGIS: as rotinas finais não rodaram. Peça ao operador para instalar e chame conferir_dsgtools()."


def disponivel():
    r = QgsApplication.processingRegistry()
    return all(r.algorithmById(a) for a in (INVALIDAS, INTERSECOES, SEGMENTOS))


def _roda(alg, **p):
    import processing
    ha = {d.name() for d in QgsApplication.processingRegistry().algorithmById(alg).parameterDefinitions()}
    return processing.run(alg, {k: v for k, v in dict(p, FLAGS="memory:").items() if k in ha})["FLAGS"]


def _tipo(c):
    return c.geometryType().value


def _curva(c):
    return "curva_nivel" in c.name()


def _copia(c):
    """As feições selecionadas numa camada de memória, sem vértice repetido, que faria a rotina dos segmentos parar."""
    m = c.materialize(QgsFeatureRequest().setFilterFids(c.selectedFeatureIds()))
    muda = {}
    for f in m.getFeatures():
        g = QgsGeometry(f.geometry())
        if g.type().value and g.removeDuplicateNodes(0):
            muda[f.id()] = g
    if muda:
        m.dataProvider().changeGeometryValues(muda)
    return m


class Rotinas:
    def __init__(self, camadas, area, raio=None):
        """camadas: vetoriais do banco. area: função que dá a área de trabalho no sistema de uma camada.

        As curvas de nível ficam fora da rotina de vértices, como nos modelos da DSG: elas cruzam a drenagem sem nó."""
        self.cams = [c for c in camadas if c.featureCount()]
        self.area = area
        crs = self.cams[0].crs() if self.cams else None
        self.original = {}
        self.falsos = 0
        self.raio = raio or (RAIO if crs is None or crs.isGeographic() else RAIO * 111000)

    def _seleciona(self):
        """O DSGTools trabalha no que está selecionado: só as feições que tocam a área."""
        for c in self.cams:
            a = self.area(c)
            m = QgsGeometry.createGeometryEngine(a.constGet())
            m.prepareGeometry()
            c.selectByIds([f.id() for f in c.getFeatures(QgsFeatureRequest().setFilterRect(a.boundingBox())) if f.hasGeometry() and m.intersects(f.geometry().constGet())])

    def _com(self, *tipos, curvas=False):
        return [c for c in self.cams if _tipo(c) in tipos and c.selectedFeatureCount() and (curvas or not _curva(c))]

    # --------------------------------------------------------- 1. geometria
    def invalidas(self, corrigir=False):
        out = {}
        for c in self._com(0, 1, 2, curvas=True):
            if corrigir and not c.isEditable() and not c.startEditing():
                continue
            fl = _roda(INVALIDAS, INPUT=c, SELECTED=True, IGNORE_CLOSED=True, TYPE=corrigir)
            l = [f for f in fl.getFeatures() if not self._falso(c, f)]
            if l:
                out[c.name()] = [(f["reason"].strip().replace("\n", " "), tuple(round(v, 7) for v in f.geometry().asPoint())) for f in l]
        return out

    def _falso(self, c, f):
        """O validador interno do QGIS 4.4 acusa cruzamento de lados em polígono em graus que não tem cruzamento nenhum (na 4.2 não acusa).

        Só vale como falso se o motivo é esse e toda feição no lugar é válida e simples pelo GEOS, o outro validador que a rotina usa."""
        motivos = [m for m in re.split(r"(?=QGIS invalid reason|GEOS invalid reason)", f["reason"]) if "invalid reason" in m]
        if not motivos or not all(re.search(r"QGIS invalid reason: segments? \d+ (and|of)", m) for m in motivos):
            return False
        r = f.geometry().boundingBox().buffered(self.raio * 1e-2)
        l = [x.geometry() for x in c.getFeatures(QgsFeatureRequest().setFilterRect(r)) if x.geometry().intersects(QgsGeometry.fromRect(r))]
        falso = bool(l) and all(g.isGeosValid() and g.isSimple() for g in l)
        self.falsos += falso
        return falso

    # ----------------------------------------------------------- 2. vértices
    def flags_vertice(self):
        """(interseções, segmentos): pontos únicos que o DSGTools acusa dentro da área."""
        # cópia só com as feições da área: com SELECTED=True a rotina dos segmentos não acha a camada (DSGTools 5.4.1)
        L, A, P = ([_copia(c) for c in self._com(t)] for t in (1, 2, 0))
        if not L + A:
            return [], []
        a = self.area((L + A)[0])
        a = a.buffer(2 * self.raio, 4)
        dentro = lambda fl: list({(p.x(), p.y()) for p in (f.geometry().asPoint() for f in fl.getFeatures()) if a.contains(QgsGeometry.fromPointXY(p))})
        return dentro(_roda(INTERSECOES, INPUT_POINTS=P, INPUT_LINES=L, INPUT_POLYGONS=A, SELECTED=False)), dentro(_roda(SEGMENTOS, INPUT_LINES=L, INPUT_POLYGONS=A, SELECTED=False, SEARCH_RADIUS=self.raio))

    def _abre(self):
        """{(camada, fid): [partes]} das linhas e áreas selecionadas; parte = lista de pontos."""
        self.g, self.tocadas = {}, set()
        for i, c in enumerate(self.cams):
            if _tipo(c) in (1, 2) and not _curva(c):
                for f in c.getSelectedFeatures():
                    g = f.geometry()
                    ps = [r for x in (g.asMultiPolygon() if g.isMultipart() else [g.asPolygon()]) for r in x] if _tipo(c) == 2 else (g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()])
                    self.g[i, f.id()] = [[(p.x(), p.y()) for p in r] for r in ps]
        self.caixa = {}
        for k in self.g:
            self._caixa(k)

    def _caixa(self, k):
        x, y = [p[0] for r in self.g[k] for p in r], [p[1] for r in self.g[k] for p in r]
        self.caixa[k] = (min(x), min(y), max(x), max(y))

    def _junta(self, P):
        """Um vértice comum em P para tudo o que passa a menos do raio."""
        r = self.raio * 1.001
        perto = [k for k, b in self.caixa.items() if b[0] - r <= P[0] <= b[2] + r and b[1] - r <= P[1] <= b[3] + r]
        nota = collections.Counter()
        for k in perto:
            fechada = _tipo(self.cams[k[0]]) == 2
            for l in self.g[k]:
                for i, p in enumerate(l):
                    if math.dist(p, P) <= r:
                        # ponta de linha e vértice sobre a moldura mandam: são eles que ligam a rede e a folha vizinha
                        nota[p] += 1 + (20 if not fechada and i in (0, len(l) - 1) else 0) + (1000 if self._na_moldura(p) else 0)
        ordem = sorted(nota, key=lambda p: (-nota[p], math.dist(p, P), p))[:6]
        for Q in ordem + ([P] if P not in ordem else []):
            novas = {}
            for k in perto:
                n = [self._com_vertice(l, Q, r) for l in self.g[k]]
                if n != self.g[k]:
                    novas[k] = n
            if novas and all(self._vale(k, n, Q) for k, n in novas.items()):  # muda em todas ou em nenhuma: contorno e área não se separam
                for k, n in novas.items():
                    self.g[k] = n
                    self.tocadas.add(k)
                    self._caixa(k)
                return

    @staticmethod
    def _com_vertice(l, Q, r):
        n = [Q if math.dist(p, Q) <= r else p for p in l]
        if Q not in n:
            d, i = min((_dist(Q, a, b), i) for i, (a, b) in enumerate(zip(n, n[1:])))
            if d <= r:
                n.insert(i + 1, Q)
        return [p for i, p in enumerate(n) if not i or p != n[i - 1]]

    def _na_moldura(self, p):
        if getattr(self, "_borda", None) is None:
            a = self.area(self.cams[0])
            self._borda = QgsGeometry(a.constGet().boundary())
        return self._borda.distance(QgsGeometry.fromPointXY(QgsPointXY(*p))) < self.raio * 1e-2

    def _monta(self, k, partes):
        c = self.cams[k[0]]
        l = [[QgsPointXY(*p) for p in r] for r in partes]
        if _tipo(c) == 1:
            return QgsGeometry.fromMultiPolylineXY(l)
        n, out = 0, []  # os anéis voltam ao polígono de onde vieram
        g = c.getFeature(k[1]).geometry()
        for x in (g.asMultiPolygon() if g.isMultipart() else [g.asPolygon()]):
            out.append(l[n:n + len(x)])
            n += len(x)
        return QgsGeometry.fromMultiPolygonXY(out)

    def _vale(self, k, partes, Q):
        """A feição continua válida e, somando todas as passadas, a até LIMITE raios de onde estava (3,3 m, 0,13 mm em 1:25.000)."""
        area = _tipo(self.cams[k[0]]) == 2
        if any(len(n) < (4 if area else 2) for n in partes):
            return False
        g = self._monta(k, partes)
        if k not in self.original:
            self.original[k] = (self._monta(k, self.g[k]).isSimple(), [np.array(l) for l in self.g[k]])
        simples, o = self.original[k]
        if not (g.isGeosValid() if area else g.isSimple() or not simples):
            return False
        # basta medir perto de Q, que foi o que mudou
        lim, novo = LIMITE * self.raio, [np.array(l) for l in partes]
        antigos = np.concatenate(o)
        antigos = antigos[np.hypot(*(antigos - Q).T) <= 2 * lim]
        return _longe(np.array([Q]), o) <= lim and (not len(antigos) or _longe(antigos, novo) <= lim)

    def vertices(self, passadas=8):
        """Corrige até o DSGTools não acusar mais nada, ou até não haver progresso. Devolve (antes, sobraram)."""
        antes = agora = self.flags_vertice()
        melhor = len(agora[0]) + len(agora[1])
        for _ in range(passadas):
            if not melhor:
                break
            self._abre()
            for P in sorted(set(agora[0] + agora[1])):
                self._junta(P)
            if not self.tocadas:
                break
            for i in {k[0] for k in self.tocadas}:
                c = self.cams[i]
                if not c.isEditable() and not c.startEditing():
                    raise ValueError(f"A camada {c.name()} não aceita edição.")
                c.beginEditCommand("Vértices compartilhados")
                for k in (k for k in self.tocadas if k[0] == i):
                    g = self._monta(k, self.g[k])
                    if not QgsWkbTypes.isMultiType(c.wkbType()):
                        g.convertToSingleType()
                    c.changeGeometry(k[1], g)
                c.endEditCommand()
            agora = self.flags_vertice()
            n = len(agora[0]) + len(agora[1])
            if n >= melhor and _ > 2:
                break
            melhor = min(n, melhor)
        return antes, agora

    def tudo(self, corrigir=True):
        """Roda as duas rotinas, corrige e roda de novo para conferir. Devolve a selecão das camadas como estava."""
        sel = [(c, c.selectedFeatureIds()) for c in self.cams]
        try:
            self._seleciona()
            inv = self.invalidas()
            if corrigir and inv:
                self.invalidas(True)
                self._seleciona()
            v = self.vertices() if corrigir else (self.flags_vertice(),) * 2
            self.falsos = 0
            fim = self.invalidas()
            if corrigir and fim:  # juntar vértices pode ter deixado um repetido
                self.invalidas(True)
                self._seleciona()
                self.falsos = 0
                fim, v = self.invalidas(), (v[0], self.flags_vertice())
        finally:
            for c, ids in sel:
                c.selectByIds(ids)
        conta = lambda d: sum(len(x) for x in d.values())
        return dict(raio=self.raio, falsos=self.falsos, geometrias_invalidas=conta(inv), vertices_intersecoes=len(v[0][0]), vertices_segmentos=len(v[0][1]),
                    sobraram=dict(geometrias_invalidas=conta(fim), vertices_intersecoes=len(v[1][0]), vertices_segmentos=len(v[1][1])),
                    onde=[dict(camada=n, motivo=m, ponto=p) for n, l in fim.items() for m, p in l][:20] + [dict(motivo="vértice não compartilhado", ponto=(round(p[0], 7), round(p[1], 7))) for p in sorted(set(v[1][0] + v[1][1]))[:20]])


def _longe(pontos, linhas):
    """Maior distância de um conjunto de pontos ao segmento mais próximo das linhas."""
    m = np.full(len(pontos), np.inf)
    for l in linhas:
        a, v = l[:-1], np.diff(l, axis=0)
        q = np.maximum((v ** 2).sum(1), 1e-300)
        for i, p in enumerate(pontos):
            t = np.clip(((p - a) * v).sum(1) / q, 0, 1)
            m[i] = min(m[i], np.hypot(*(a + t[:, None] * v - p).T).min())
    return float(m.max())


def _dist(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    q = dx * dx + dy * dy
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / q)) if q else 0.0
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)
