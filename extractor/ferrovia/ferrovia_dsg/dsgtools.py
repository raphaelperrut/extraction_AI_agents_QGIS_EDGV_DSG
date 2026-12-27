"""Conferência final com o DSGTools, na área de trabalho: geometrias inválidas e vértices não compartilhados. O que elas apontam é corrigido aqui."""
import math
import re

from qgis.core import QgsApplication, QgsFeature, QgsFeatureRequest, QgsGeometry, QgsPointXY, QgsProject, QgsVectorLayer, QgsWkbTypes

INVALIDA, CRUZA, BORDA = "dsgtools:identifyandfixinvalidgeometries", "dsgtools:identifyunsharedvertexonintersectionsalgorithm", "dsgtools:identifyunsharedvertexonsharededgesalgorithm"
VIZINHAS = r"(via_deslocamento|ferrovia|trecho_drenagem|elemento_viario|trecho_duto|barragem|pista_ponto_pouso|travessia_hidroviaria).*_l$"


def falta():
    """Texto do motivo quando a conferência não pode ser feita, ou None."""
    reg = QgsApplication.processingRegistry()
    f = [a for a in (INVALIDA, CRUZA, BORDA) if not reg.algorithmById(a)]
    return "O DSGTools não está instalado ou ativo neste QGIS: a conferência final NÃO foi feita. Instale o complemento e chame conferir_dsgtools()." if f else None


def _banco(c):
    """Identifica o banco da camada: arquivo, ou servidor e nome."""
    from qgis.core import QgsProviderRegistry
    d = QgsProviderRegistry.instance().decodeUri(c.providerType(), c.source())
    return d.get("path") or (d.get("host"), d.get("dbname"), d.get("service")) if any(d.get(k) for k in ("path", "dbname", "service")) else c.id()


def _tabela(c):
    from qgis.core import QgsProviderRegistry
    d = QgsProviderRegistry.instance().decodeUri(c.providerType(), c.source())
    return d.get("layerName") or d.get("table") or c.name()


def vizinhas(destino):
    """Camadas de linha do mesmo banco, abertas no projeto, com que a ferrovia tem de compartilhar vértice."""
    return [c for c in QgsProject.instance().mapLayers().values() if isinstance(c, QgsVectorLayer) and c.id() != destino.id() and c.isValid()
            and c.geometryType() == QgsWkbTypes.GeometryType.LineGeometry and re.search(VIZINHAS, _tabela(c)) and _banco(c) == _banco(destino)]


def _boa(g):
    """Sem vértice repetido nem defeito que faça a rotina de vértices parar."""
    return not g.isEmpty() and g.isGeosValid() and not g.validateGeometry() and not QgsGeometry(g).removeDuplicateNodes(1e-12)


def _copia(c, area, tr, limpas=False):
    """(cópia em memória das feições da camada que tocam a área, com o fid de origem; fids deixados de fora por defeito).

    É assim que as rotinas rodam só na área de trabalho, sem mexer na seleção do operador.
    """
    a = QgsGeometry(area)
    a.transform(tr(c.crs()))
    m = QgsVectorLayer(f"{QgsWkbTypes.displayString(c.wkbType())}?crs={c.crs().authid()}&field=origem:string(20)", c.name(), "memory")
    ficam, fora = [], []
    for f in c.getFeatures(QgsFeatureRequest().setFilterRect(a.boundingBox()).setNoAttributes()):
        if not f.geometry().intersects(a):
            continue
        if limpas and not _boa(f.geometry()):
            fora.append(f.id())
            continue
        g = QgsFeature(m.fields())
        g.setGeometry(f.geometry())
        g.setAttributes([str(f.id())])
        ficam.append(g)
    m.dataProvider().addFeatures(ficam)
    m.updateExtents()
    return m, fora


def _invalidas(m):
    """Rotina 1: [(fid de origem, motivo, ponto)]."""
    import processing
    fids, out = {f.id(): int(f["origem"]) for f in m.getFeatures()}, []
    for f in processing.run(INVALIDA, dict(INPUT=m, SELECTED=False, IGNORE_CLOSED=True, TYPE=False, FLAGS="memory:"))["FLAGS"].getFeatures():
        t = str(f["reason"])
        n = re.search(r"\bid(?:=| )(\d+)", t)
        p = f.geometry().centroid().asPoint()
        out.append((fids.get(int(n.group(1))) if n else None, t.strip(), (round(p.x(), 7), round(p.y(), 7))))
    return out


def _nao_compartilhados(copias, tol, area):
    """Rotina 2: pontos, na área, em que a ferrovia cruza ou toca uma linha sem vértice em comum."""
    import processing
    cheias, pts = [c for c in copias if c.featureCount()], {}
    if not copias[0].featureCount():
        return []
    d = dict(INPUT_LINES=cheias, INPUT_POLYGONS=[], SELECTED=False, FLAGS="memory:")
    for alg, x in ((CRUZA, dict(d, INPUT_POINTS=[])), (BORDA, dict(d, SEARCH_RADIUS=tol))):
        for f in processing.run(alg, x)["FLAGS"].getFeatures():
            if area.intersects(f.geometry()):
                pts.update({(p.x(), p.y()): QgsPointXY(p.x(), p.y()) for p in f.geometry().vertices()})
    # cruzamento entre duas vias ou dois rios é dos agentes delas
    nossas = [f.geometry() for f in copias[0].getFeatures()]
    return [p for p in pts.values() if any(_segmento(g, p)[0] <= (2 * tol) ** 2 for g in nossas)]


def _conserta(g, tipo):
    """Tira vértices repetidos e refaz a geometria inválida. None se o conserto partiria a linha: aí é preciso olhar a imagem."""
    g = QgsGeometry(g)
    while g.removeDuplicateNodes(1e-9):
        pass
    if _boa(g):
        return g
    p = [q for q in g.makeValid().asGeometryCollection() if q.type() == QgsWkbTypes.geometryType(tipo) and q.length() > 0]
    if len(p) != 1:
        return None
    if QgsWkbTypes.isMultiType(tipo):
        p[0].convertToMultiType()
    return p[0] if _boa(p[0]) else None


def _segmento(g, p):
    """(distância ao quadrado, índice do vértice que fecha o segmento mais perto de p).

    Conta própria: closestSegmentWithContext() trata como zero todo quadrado menor que 1e-8, e em graus isso é cerca de 11 m.
    """
    melhor, i = (math.inf, -1), 0
    for parte in g.constParts():
        q = [(v.x(), v.y()) for v in parte.vertices()]
        for n, ((ax, ay), (bx, by)) in enumerate(zip(q, q[1:]), i + 1):
            dx, dy = bx - ax, by - ay
            m = dx * dx + dy * dy
            t = min(1.0, max(0.0, ((p.x() - ax) * dx + (p.y() - ay) * dy) / m)) if m else 0.0
            d = (ax + t * dx - p.x()) ** 2 + (ay + t * dy - p.y()) ** 2
            if d < melhor[0]:
                melhor = (d, n)
        i += len(q)
    return melhor


def _insere(g, p, tol):
    """Põe o vértice p na linha g, se ela passa por ali e ainda não o tem. Devolve a geometria nova ou None."""
    d2, depois = _segmento(g, p)
    if d2 > tol ** 2:
        return None
    if any(q.x() == p.x() and q.y() == p.y() for q in g.vertices()):
        return None
    n = QgsGeometry(g)
    v, i, *_ = n.closestVertex(p)
    if v.sqrDist(p) <= (tol / 100) ** 2:      # o vértice está ali, a menos de milímetros: passa a ser o mesmo
        return n if n.moveVertex(p.x(), p.y(), i) else None
    return n if n.insertVertex(p.x(), p.y(), depois) else None


def conferir(destino, viz, area, tr, corrigir=True, tol_m=0.1, voltas=5):
    """Roda as rotinas, corrige na edição das camadas e roda de novo até zerar. Devolve o antes, o depois e o que mudou, e as camadas que abriu para edição."""
    out = dict(antes={}, depois={}, corrigidas=0, vertices={}, a_mao=[], sem_edicao=[], vizinhas=[c.name() for c in viz], fora_do_sistema=[c.name() for c in viz if c.crs() != destino.crs()], vizinhas_com_defeito={})
    viz, abertas = [c for c in viz if c.crs() == destino.crs()], []
    tol = tol_m / 111320.0 if destino.crs().isGeographic() else tol_m
    a = QgsGeometry(area)
    a.transform(tr(destino.crs()))

    def grava(c, novas):
        if not novas:
            return False
        if not c.isEditable():
            if not c.startEditing():
                out["sem_edicao"] = sorted({*out["sem_edicao"], c.name()})
                return False
            abertas.append(c)
        c.beginEditCommand("Agente de ferrovia: conferência com o DSGTools")
        ok = [c.changeGeometry(i, g) for i, g in novas.items()]
        c.endEditCommand()
        return all(ok)

    def conta(chave, n):
        out["antes"].setdefault(chave, n)
        out["depois"][chave] = n

    refeitas = set()
    for _ in range(voltas):
        inv = _invalidas(_copia(destino, area, tr)[0])
        conta("geometrias_invalidas", len(inv))
        if not inv or not corrigir:
            break
        fids, novas = {x[0] for x in inv}, {}
        for f in destino.getFeatures(QgsFeatureRequest() if None in fids else QgsFeatureRequest().setFilterFids(list(fids))):
            if f.geometry().intersects(a) and not _boa(f.geometry()):
                g = _conserta(f.geometry(), destino.wkbType())
                if g is not None:
                    novas[f.id()] = g
        if not grava(destino, novas):
            break
        refeitas |= set(novas)
    out["corrigidas"], out["a_mao"] = len(refeitas), [dict(fid=x[0], motivo=x[1], ponto=x[2]) for x in inv]

    camadas = [destino, *viz]
    for _ in range(voltas):
        cop = [_copia(c, area, tr, limpas=True) for c in camadas]
        out["vizinhas_com_defeito"] = {c.name(): len(x[1]) for c, x in zip(camadas[1:], cop[1:]) if x[1]}
        pts = _nao_compartilhados([x[0] for x in cop], tol, a)
        conta("vertices_nao_compartilhados", len(pts))
        if not pts or not corrigir:
            break
        mudou = False
        for c, (m, _x) in zip(camadas, cop):
            novas, n = {}, 0
            for f in m.getFeatures():
                g = f.geometry()
                for p in pts:
                    r = _insere(g, p, tol)
                    if r is not None:
                        g, n = r, n + 1
                        novas[int(f["origem"])] = g
            if grava(c, novas):
                mudou = True
                out["vertices"][c.name()] = out["vertices"].get(c.name(), 0) + n
        if not mudou:
            break
    return out, abertas
