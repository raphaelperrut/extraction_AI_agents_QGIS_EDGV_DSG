# -*- coding: utf-8 -*-
"""Conferência final com o DSGTools: geometrias inválidas e vértices não compartilhados, na área de trabalho, com a correção do que elas apontarem."""
import collections
import math

from qgis.core import QgsApplication, QgsFeature, QgsGeometry, QgsPointXY, QgsRectangle, QgsSpatialIndex, QgsVectorLayer, QgsWkbTypes

from .base import GEO
from .comum import HOSP, inteiro

INVALIDA = "dsgtools:identifyandfixinvalidgeometries"
CRUZA = "dsgtools:identifyunsharedvertexonintersectionsalgorithm"
BORDA = "dsgtools:identifyunsharedvertexonsharededgesalgorithm"
FALTA = "O DSGTools não está instalado ou ativo neste QGIS: a conferência final de geometrias inválidas e vértices não compartilhados NÃO foi feita. Instale ou ative o complemento e chame rotinas_dsgtools()."


class Rotinas:
    def rotinas_dsgtools(self, corrigir=True, salvar=False, voltas=6):
        """Roda as duas rotinas do DSGTools nas camadas de limite e nas feições que os limites usam ou tocam, só na área de trabalho, corrige e roda de novo até zerar. gravar() já chama; chame de novo depois de qualquer edição à mão.

        Geometria inválida: tira vértice repetido e refaz o polígono que se cruza. Vértice não compartilhado: insere nas feições que passam pelo ponto. Fica em edição, a não ser com salvar=True.
        """
        reg = QgsApplication.processingRegistry()
        if any(not reg.algorithmById(a) for a in (INVALIDA, CRUZA, BORDA)):
            self.est["dsgtools"] = dict(feita=False, aviso=FALTA)
            self._guardar("rotinas_dsgtools", feita=False)
            return self.est["dsgtools"]
        antes, resta, feito, tocadas = {}, {}, collections.Counter(), set()
        rotinas = dict(geometrias_invalidas=self._invalidas, vertices_nao_compartilhados=self._soltos)
        for volta in range(voltas + 1):
            mudou = 0
            for rot, aponta in rotinas.items():  # as inválidas primeiro: a outra rotina para numa geometria inválida
                try:
                    resta[rot] = aponta()
                except Exception as x:
                    self.est["dsgtools"] = dict(feita=False, aviso=f"O DSGTools parou, e a conferência final NÃO foi concluída: {(str(x).strip().splitlines() or ['sem mensagem'])[-1][:300]}", corrigido=dict(+feito))
                    self._guardar("rotinas_dsgtools", feita=False)
                    return self.est["dsgtools"]
                antes.setdefault(rot, len(resta[rot]))
                if corrigir and resta[rot] and volta < voltas:
                    n = self._corrige(resta[rot], rot, tocadas)
                    feito.update(n)
                    mudou += sum(n.values())
            if not mudou:
                break
        nossas = set(self._nossas()) | {self._n("ponto_controle")}
        out = dict(feita=True, antes=antes, corrigido={k: v for k, v in feito.items() if v}, depois={k: len(v) for k, v in resta.items()},
                   fora_do_limite=getattr(self, "_alheios", 0),
                   em_camada_de_outra_subfase={k: v for k, v in feito.items() if v and k.split(": ")[0] not in nossas},
                   restam=[dict(rotina=k, camadas=x["camadas"], centro=x["centro"], motivo=x["motivo"]) for k, l in resta.items() for x in l][:20])
        if salvar:
            for n in tocadas:
                c = self._id_camada(n)
                if c.isEditable() and not c.commitChanges():
                    return dict(erro=f"Falha ao salvar {n}.", detalhe=c.commitErrors())
        self.H, self._prod = None, None
        self.est["dsgtools"] = out
        self.est["rotinas"] = [r for r in self.est.get("rotinas", []) if any(r["antes"].values())] + [out]
        self._guardar("rotinas_dsgtools", antes=antes, depois=out["depois"])
        return out

    # ------------------------------------------------------------ apontar
    def _alvos(self):
        """Cópias em memória das feições a conferir: as nossas na área e as hospedeiras que levam limite ou encostam nele. Devolve [(nome, camada, {id da cópia: fid}, cópia, metro, cópia só do que está junto do limite)]."""
        area = QgsGeometry.fromWkt(self.est["area"])
        nossas, hosp = [], []
        for n in dict.fromkeys(self._nossas() + [self._n(a) for a in list(HOSP.values()) + ["barragem"]]):
            c = self._id_camada(n)
            if c is None or c.geometryType().value == 0 or not c.featureCount():
                continue
            quadro = self._tr(GEO, c.crs()).transformBoundingBox(area.boundingBox())
            a = QgsGeometry(area)
            a.transform(self._tr(GEO, c.crs()))
            fs = [f for f in c.getFeatures(quadro) if f.hasGeometry() and not f.geometry().isEmpty() and f.geometry().intersects(a)]
            (nossas if n in self._nossas() else hosp).append((n, c, fs))

        def leva(f):
            nomes = f.fields().names()
            return any(a in nomes and inteiro(f[a]) not in v for a, v in (("limite_legal", (97, None)), ("limite_especial", (2, None))))

        def geo(f, c):
            g = QgsGeometry(f.geometry())
            g.transform(self._tr(c.crs(), GEO))
            return g
        # o traçado dos limites, lado a lado, num índice: só interessa o que está em cima dele
        self._lados, self._ix = [], QgsSpatialIndex()
        for g in [geo(f, c) for n, c, fs in nossas for f in fs] + [geo(f, c) for n, c, fs in hosp for f in fs if leva(f)]:
            for l in _linhas(g):
                for p, q in zip(l, l[1:]):
                    self._ix.addFeature(len(self._lados), QgsRectangle(*p, *q))
                    self._lados.append((p, q))

        def pedacos(f, c):
            """Da vizinha, só os lados junto do limite: o resto é conferido pela subfase dela."""
            out = []
            for l, lg in zip(_linhas(f.geometry()), _linhas(geo(f, c))):
                atual = []
                for i in range(len(l) - 1):
                    if self._ix.intersects(QgsRectangle(*lg[i], *lg[i + 1]).buffered(2e-6)):
                        atual = (atual or [l[i]]) + [l[i + 1]]
                    elif atual:
                        out.append(atual)
                        atual = []
                if atual:
                    out.append(atual)
            return QgsGeometry.fromMultiPolylineXY([[QgsPointXY(*q) for q in l] for l in out]) if out else None

        def copia(n, c, gs):
            m = QgsVectorLayer(f"{QgsWkbTypes.displayString(c.wkbType())}?crs={c.crs().authid()}", n, "memory")
            novas = []
            for g in gs:
                x = QgsFeature()
                x.setGeometry(g)
                novas.append(x)
            novas = m.dataProvider().addFeatures(novas)[1]
            m.updateExtents()
            return m, novas
        out = []
        for n, c, fs in nossas + hosp:
            meu = n in self._nossas()
            rec = [(f, QgsGeometry(f.geometry()) if meu or leva(f) else pedacos(f, c)) for f in fs]
            rec = [(f, g) for f, g in rec if g is not None]
            if rec:
                m, novas = copia(n, c, [QgsGeometry(f.geometry()) for f, _ in rec])
                out.append((n, c, {x.id(): f.id() for x, (f, _) in zip(novas, rec)}, m, 1 / 111320 if c.crs().isGeographic() else 1.0, copia(n, c, [g for _, g in rec])[0]))
        return out

    def _no_limite(self, p, folga):
        """O ponto, em graus, está em cima do traçado de algum limite?"""
        return any(_dist(p, *self._lados[i]) < folga for i in self._ix.intersects(QgsRectangle(*p, *p).buffered(folga)))

    def _lugar(self, g, c):
        """O ponto está na área de trabalho? E as coordenadas dele em UTM."""
        q = QgsGeometry(g)
        q.transform(self._tr(c.crs(), GEO))
        dentro = QgsGeometry.fromWkt(self.est["area"]).distance(q) < 1e-9
        q.transform(self._tr(GEO, self.est["crs"]))
        return dentro, [round(q.asPoint().x(), 1), round(q.asPoint().y(), 1)]

    def _invalidas(self):
        import processing
        self._alv, out = self._alvos(), []
        for n, c, ids, _, metro, m in self._alv:
            for f in processing.run(INVALIDA, dict(INPUT=m, SELECTED=False, IGNORE_CLOSED=True, TYPE=False, FLAGS="memory:"))["FLAGS"].getFeatures():
                g = f.geometry() if f.geometry().type().value == 0 else f.geometry().pointOnSurface()
                # vale a feição inteira, mesmo que o defeito esteja no pedaço que passa da moldura: com ela inválida a outra rotina não roda
                out.append(dict(camadas=[n], centro=self._lugar(g, c)[1], motivo=" ".join(str(f["reason"]).split())[:120], p=g.asPoint(), crs=c.crs(), metro=metro))
        return out

    def _soltos(self):
        import processing
        self._alv, crs, out = self._alvos(), collections.defaultdict(list), []
        self._alheios = 0
        for x in self._alv:
            crs[x[1].crs().authid()].append(x)
        for grupo in crs.values():
            c, metro = grupo[0][1], grupo[0][4]
            raio = self._v("vertice_perto_m") * metro
            d = dict(INPUT_LINES=[x[5] for x in grupo if x[1].geometryType().value == 1], INPUT_POLYGONS=[x[5] for x in grupo if x[1].geometryType().value == 2], SELECTED=False, FLAGS="memory:")
            pts = {(v.x(), v.y()) for r in (processing.run(CRUZA, dict(d, INPUT_POINTS=[])), processing.run(BORDA, dict(d, SEARCH_RADIUS=raio))) for f in r["FLAGS"].getFeatures() for v in f.geometry().vertices()}
            for p in sorted(pts):
                p = QgsPointXY(*p)
                g = QgsGeometry.fromPointXY(p)
                dentro, xy = self._lugar(g, c)
                z = self._tr(c.crs(), GEO).transform(p)
                if dentro and not self._no_limite((z.x(), z.y()), 2 * self._v("vertice_perto_m") / 111320):
                    self._alheios += 1
                elif dentro:
                    aqui = [x[0] for x in grupo if any(f.geometry().distance(g) < 2 * raio for f in x[3].getFeatures(QgsRectangle(p, p).buffered(2 * raio)))]
                    out.append(dict(camadas=aqui, centro=xy, motivo="vértice não compartilhado", p=p, crs=c.crs(), metro=metro))
        return out

    # ----------------------------------------------------------- corrigir
    def _corrige(self, achados, rotina, tocadas):
        cont, muda = collections.Counter(), {}
        nossas = set(self._nossas())

        def feicoes(x, n, tol):
            for nome, c, ids, m, *_ in self._alv:
                if nome == n and c.crs() == x["crs"]:
                    for f in m.getFeatures(QgsRectangle(x["p"], x["p"]).buffered(tol)):
                        g = muda.get((n, ids[f.id()]))
                        yield (n, ids[f.id()]), QgsGeometry(g if g is not None else f.geometry())
        for x in achados if rotina == "geometrias_invalidas" else []:
            for n in x["camadas"]:
                metro = x["metro"]
                for k, g in list(feicoes(x, n, .01 * metro)):
                    if g.distance(QgsGeometry.fromPointXY(x["p"])) > .01 * metro:
                        continue
                    antes, tipo, refeito = g.constGet().nCoordinates(), g.type().value, False
                    g = _limpa(g, self._v("vertice_junto_m") * metro if n in nossas else .001 * metro)
                    cont[f"{n}: vértices repetidos tirados"] += antes - g.constGet().nCoordinates()
                    if tipo == 2 and n in nossas and (not g.isGeosValid() or antes == g.constGet().nCoordinates()):
                        v = self._refaz_poligono(g, metro)
                        if v is not None:
                            g, refeito = v, True
                            cont[f"{n}: polígonos refeitos"] += 1
                    if refeito or antes != g.constGet().nCoordinates():
                        muda[k] = g
        if rotina != "geometrias_invalidas":
            for crs, metro, ancoras in self._ancoras(achados):
                perto, junto = self._v("vertice_perto_m") * metro * 1.05, self._v("vertice_junto_m") * metro
                for n, c, ids, m, *_ in self._alv:
                    if c.crs() != crs:
                        continue
                    for f in m.getFeatures():
                        g = f.geometry()
                        r = g.boundingBox().buffered(junto)
                        an = [p for p in ancoras if r.xMinimum() <= p[0] <= r.xMaximum() and r.yMinimum() <= p[1] <= r.yMaximum()]
                        novo, postos, levados = ancora(g, an, perto, junto)
                        if postos + levados:
                            muda[n, ids[f.id()]] = novo
                            cont[f"{n}: vértices inseridos"] += postos
                            cont[f"{n}: vértices ajustados"] += levados
        for (n, fid), g in muda.items():
            c = self._id_camada(n)
            if not c.isEditable() and not c.startEditing():
                continue
            c.changeGeometry(fid, g)
            tocadas.add(n)
        return cont

    def _refaz_poligono(self, g, metro):
        """Polígono que se cruza ou se encosta: separa as partes e tira lasca e furo com menos de 1 m²."""
        limpos = []
        for parte in g.makeValid().asGeometryCollection():
            if parte.type().value != 2:
                continue
            aneis = [a for a in parte.asPolygon() if QgsGeometry.fromPolygonXY([a]).area() > metro ** 2]
            if aneis and parte.area() > metro ** 2:
                q = QgsGeometry.fromPolygonXY(aneis)
                q.removeDuplicateNodes(self._v("vertice_junto_m") * metro)
                limpos.append(q if q.isGeosValid() else q.makeValid())
        if not limpos:
            return None
        r = QgsGeometry.unaryUnion(limpos)
        r.convertToMultiType()
        return r

    def _ancoras(self, achados):
        """Pontos em que as feições têm de se encontrar: [(sistema, metro, [(x, y)])]. Apontamentos quase juntos são o mesmo lugar, e nele vale o vértice que uma feição hospedeira já tem; senão, o primeiro apontado."""
        nossas, por = set(self._nossas()), {}
        for x in achados:
            _, metro, l = por.setdefault(x["crs"].authid(), (x["crs"], x["metro"], []))
            p, r = (x["p"].x(), x["p"].y()), self._v("vertice_junto_m") * metro
            if any(math.dist(p, q) < r for q in l):
                continue
            cand = []
            for n, c, ids, m, *_ in self._alv:
                if c.crs() == x["crs"] and n not in nossas:
                    for f in m.getFeatures(QgsRectangle(*p, *p).buffered(r)):
                        v = f.geometry().closestVertex(x["p"])[0]
                        cand.append((math.dist(p, (v.x(), v.y())), v.x(), v.y()))
            q = min(cand)[1:] if cand and min(cand)[0] < r else p
            if q not in l:
                l.append(q)
        return list(por.values())


def _linhas(g):
    """Todas as linhas ou anéis de g, como listas de (x, y)."""
    if g.type().value == 1:
        ls = g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]
    else:
        ls = [a for p in (g.asMultiPolygon() if g.isMultipart() else [g.asPolygon()]) for a in p]
    return [[(q.x(), q.y()) for q in l] for l in ls]


def _dist(p, a, b):
    L2 = (b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2
    s = max(0, min(1, ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / L2)) if L2 else 0
    return math.dist(p, (a[0] + s * (b[0] - a[0]), a[1] + s * (b[1] - a[1])))


def _limpa(g, folga):
    """Tira vértice repetido; em linha, tira também a parte que é um ponto só."""
    if g.type().value == 2:
        g.removeDuplicateNodes(folga)
        return g
    ls = []
    for l in _linhas(g):
        n = l[:1]
        for q in l[1:]:
            if math.dist(q, n[-1]) > folga:
                n.append(q)
        if len(n) > 1:
            n[-1] = l[-1]
            while len(n) > 2 and math.dist(n[-2], n[-1]) <= folga:
                del n[-2]
            ls.append(n)
    if not ls:
        return g
    r = QgsGeometry.fromMultiPolylineXY([[QgsPointXY(*q) for q in l] for l in ls])
    if not g.isMultipart():
        r.convertToSingleType()
    return r


def ancora(g, ancoras, perto, junto):
    """Faz g passar exatamente pelas âncoras: vértice colado numa delas vai para ela; onde só o lado passa, insere. Devolve (geometria, inseridos, levados)."""
    postos = levados = 0

    def une_pontos(l, anel):
        nonlocal postos, levados
        out = []
        for q in l:
            a = min(ancoras, key=lambda a: math.dist(a, q))
            if a != q and math.dist(a, q) < junto:
                q = a
                levados += 1
            out.append(q)
        cheio = out[:1]
        for a, b in zip(out, out[1:]):
            L = math.dist(a, b)
            meio = []
            for p in ancoras if L else []:
                s = ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / L
                if p not in (a, b) and 0 < s < L and abs((p[0] - a[0]) * (b[1] - a[1]) - (p[1] - a[1]) * (b[0] - a[0])) / L < perto:
                    meio.append((s, p))
            postos += len(meio)
            cheio += [p for _, p in sorted(meio)] + [b]
        l = [q for i, q in enumerate(cheio) if not i or q != cheio[i - 1]]
        i = 1
        while anel and i < len(l) - 1 and len(l) > 4:  # ida e volta pelo mesmo lado
            if l[i - 1] == l[i + 1]:
                del l[i:i + 2]
                i = max(1, i - 1)
            else:
                i += 1
        return l
    if not ancoras:
        return g, 0, 0
    if g.type().value == 1:
        ls = [une_pontos([(q.x(), q.y()) for q in l], False) for l in (g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()])]
        r = QgsGeometry.fromMultiPolylineXY([[QgsPointXY(*q) for q in l] for l in ls if len(l) > 1])
    else:
        ps = [[une_pontos([(q.x(), q.y()) for q in a], True) for a in p] for p in (g.asMultiPolygon() if g.isMultipart() else [g.asPolygon()])]
        r = QgsGeometry.fromMultiPolygonXY([[[QgsPointXY(*q) for q in a] for a in p if len(a) > 3] for p in ps if len(p[0]) > 3])
    if not g.isMultipart():
        r.convertToSingleType()
    return (r, postos, levados) if not r.isEmpty() else (g, 0, 0)
