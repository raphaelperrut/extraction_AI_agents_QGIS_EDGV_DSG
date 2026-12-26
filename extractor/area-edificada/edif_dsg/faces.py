# -*- coding: utf-8 -*-
"""Geometria: linhas, faces fechadas por elas, furos e pontas. Coordenadas métricas (UTM), salvo onde se diz."""
import math

from qgis.core import QgsGeometry, QgsPointXY, QgsSpatialIndex, QgsWkbTypes

LINHA, POLI = QgsWkbTypes.GeometryType.LineGeometry, QgsWkbTypes.GeometryType.PolygonGeometry


def comprimento(pts):
    return sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))


def ponto_em(pts, s):
    for a, b in zip(pts, pts[1:]):
        seg = math.dist(a, b)
        if s <= seg and seg > 0:
            t = max(0.0, s / seg)
            return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])), math.atan2(b[1] - a[1], b[0] - a[0])
        s -= seg
    a, b = pts[-2], pts[-1]
    return tuple(b), math.atan2(b[1] - a[1], b[0] - a[0])


def ponto(p):
    return QgsGeometry.fromPointXY(QgsPointXY(*p))


def linha(p):
    return QgsGeometry.fromPolylineXY([QgsPointXY(*q) for q in p])


def poligono(aneis):
    return QgsGeometry.fromPolygonXY([[QgsPointXY(*q) for q in a] for a in aneis])


def vertices(g):
    """Vértices de qualquer geometria, em lista (o iterador do QGIS falha se a geometria for temporária)."""
    return [(v.x(), v.y()) for v in g.vertices()]


def recorta(pts, a, b):
    """Trecho da linha entre os metros a e b."""
    g = linha(pts)  # com nome, para o objeto não sumir antes do uso
    c = g.constGet().curveSubstring(max(0.0, a), min(comprimento(pts), b))
    return [(q.x(), q.y()) for q in c.points()]


def partes_linha(g):
    if g is None or g.isEmpty():
        return []
    if g.type() != LINHA:
        return [p for x in g.asGeometryCollection() if x.type() == LINHA for p in partes_linha(x)] if g.isMultipart() else []
    return [[(q.x(), q.y()) for q in p] for p in (g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]) if len(p) > 1]


def partes_area(g):
    """[[anel externo, buracos...], ...]"""
    if g is None or g.isEmpty():
        return []
    if g.type() != POLI:
        return [p for x in g.asGeometryCollection() if x.type() == POLI for p in partes_area(x)] if g.isMultipart() else []
    return [[[(q.x(), q.y()) for q in a] for a in p] for p in (g.asMultiPolygon() if g.isMultipart() else [g.asPolygon()])]


def contorno(g):
    """Contorno de um polígono, com os buracos, como linha."""
    return QgsGeometry.collectGeometry([linha(a) for p in partes_area(g) for a in p])


def une(gs):
    gs = [g for g in gs if g is not None and not g.isEmpty()]
    return QgsGeometry.unaryUnion(gs) if gs else QgsGeometry()


def dentro(g):
    """Ponto bem dentro do polígono (o mais longe da borda), que é onde o centroide resiste a pequenos ajustes das linhas."""
    r = g.poleOfInaccessibility(max(.2, min(2.0, math.sqrt(g.area()) / 60)))
    q = (r[0] if isinstance(r, tuple) else r).asPoint()
    if not g.contains(ponto((q.x(), q.y()))):
        q = g.pointOnSurface().asPoint()
    return (q.x(), q.y())


def estica(p, d):
    """Linha com as duas pontas prolongadas em d metros."""
    def fora(a, b):
        L = math.dist(a, b) or 1.0
        return (a[0] + (a[0] - b[0]) * d / L, a[1] + (a[1] - b[1]) * d / L)
    return [fora(p[0], p[1])] + list(p) + [fora(p[-1], p[-2])]


def pontas_livres(linhas):
    """[(índice da linha, 0 ou -1, ponto)] das pontas em que nenhuma outra linha tem ponta (a menos de 1 cm)."""
    g = {}
    for i, p in enumerate(linhas):
        for k in (0, -1):
            g.setdefault((round(p[k][0], 2), round(p[k][1], 2)), []).append((i, k, p[k]))
    return [v[0] for v in g.values() if len(v) == 1]


def junta_pontas(linhas):
    """Mesmas linhas, com as pontas que quase coincidem (1 cm) na mesma coordenada: a união só liga o que é exatamente igual."""
    vistas, out = {}, []
    for p in linhas:
        p = list(p)
        for k in (0, -1):
            x, y = round(p[k][0] * 100), round(p[k][1] * 100)
            q = next((vistas[c] for c in ((x + a, y + b) for a in (0, -1, 1) for b in (0, -1, 1)) if c in vistas), None)
            if q is None:
                vistas[(x, y)] = q = tuple(p[k])
            p[k] = q
        out.append(p)
    return out


def monta(linhas, area, folga=0.5):
    """Faces fechadas pelas linhas e pelo contorno da área.

    A ponta livre que para a menos de `folga` metros da linha vizinha fecha mesmo assim; quem cobra a ligação exata é pontas_abertas().
    """
    linhas = junta_pontas(linhas)
    livres = {(i, k) for i, k, _ in pontas_livres(linhas)}
    borda = contorno(area)  # na moldura toda ponta é esticada, mesmo a de linha repetida: ali a coordenada nunca bate exata
    livres |= {(i, k) for i, p in enumerate(linhas) for k in (0, -1) if borda.distance(ponto(p[k])) < folga}
    gs = []
    for i, p in enumerate(linhas):
        q = estica(p, folga)
        q = (q if (i, 0) in livres else q[1:])
        q = (q if (i, -1) in livres else q[:-1])
        gs.append(linha(q))
    u = une(gs + [borda])
    if u.isEmpty():
        return []
    motor = QgsGeometry.createGeometryEngine(area.constGet())
    motor.prepareGeometry()
    out = []
    for g in QgsGeometry.polygonize([linha(p) for p in partes_linha(u)]).asGeometryCollection():
        c = g.pointOnSurface()  # com nome, para o objeto não sumir antes de o motor usar
        if g.area() > 1 and motor.contains(c.constGet()):
            out.append(g)
    return out


def indice(gs):
    """Índice espacial de uma lista de geometrias, pela posição na lista."""
    from qgis.core import QgsFeature
    s = QgsSpatialIndex()
    for i, g in enumerate(gs):
        f = QgsFeature(i)
        f.setGeometry(g)
        s.addFeature(f)
    return s


def furos(mancha):
    """Vazios de um conjunto de polígonos já unidos."""
    return [poligono([a]) for p in partes_area(mancha) for a in p[1:]]


def une_faces(gs):
    """União das faces vizinhas; fecha as frestas de arredondamento entre elas."""
    u = une(gs)
    if u.isEmpty():
        return u
    p = []
    for q in partes_area(u):
        p.append(poligono([a for i, a in enumerate(q) if i == 0 or poligono([a]).area() > 1]))
    return QgsGeometry.collectGeometry(p)


def unidas(n_faces, n_centroides):
    """O banco tem um centroide por área unida (True) ou um por quadra (False)? n_faces: quadras cobertas pelos polígonos do banco."""
    return n_faces > 0 and n_centroides <= max(1, .5 * n_faces)


def passagens(mancha, largura, borda=None):
    """Trechos mais estreitos que `largura` que ligam dois lados de um conjunto de polígonos, ou dois pontos do mesmo polígono em volta de um vazio.

    A mancha é encolhida meia largura e volta ao tamanho: o que não volta é estreito. Só conta o que encosta no resto em dois lugares; bico de um lado só, não.
    borda: contorno da área de trabalho; o trecho cortado por ela não conta, porque não se sabe como continua.
    """
    r, out = largura / 2, []
    for p in partes_area(mancha):
        g = poligono(p)
        miolo = g.buffer(-r, 8)
        if miolo.isEmpty():
            continue
        largo = miolo.buffer(r + .5, 8).intersection(g)
        beira = contorno(largo)
        for q in partes_area(g.difference(largo)):
            h = poligono(q)
            if h.area() < 10 or (borda is not None and h.distance(borda) < .5):
                continue
            toque = [linha(t) for t in partes_linha(beira.intersection(h.buffer(.3, 4)))]
            grupos = une([t.buffer(1, 4) for t in toque if t.length() > 1])
            if len(partes_area(grupos)) > 1:
                out.append(h)
    return sorted(out, key=lambda h: -h.area())
