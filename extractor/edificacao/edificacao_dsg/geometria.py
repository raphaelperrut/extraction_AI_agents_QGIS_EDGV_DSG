# -*- coding: utf-8 -*-
"""Geometria: linhas, polígonos e contorno em esquadro. Coordenadas métricas (UTM), salvo onde se diz."""
import math

from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsSpatialIndex, QgsWkbTypes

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


def indice(gs):
    """Índice espacial de uma lista de geometrias, pela posição na lista."""
    s = QgsSpatialIndex()
    for i, g in enumerate(gs):
        f = QgsFeature(i)
        f.setGeometry(g)
        s.addFeature(f)
    return s


def aberto(p):
    """Anel sem o último ponto repetido."""
    p = [tuple(q) for q in p]
    return p[:-1] if len(p) > 1 and math.dist(p[0], p[-1]) < 1e-9 else p


def desvio(p):
    """Maior diferença para 90 graus entre os lados do anel, no sistema em que as coordenadas estão. Canto de 270 graus também serve, e vértice no meio de um lado reto (o compartilhado com a feição vizinha) não é canto."""
    p, d = aberto(p), 0.0
    for i in range(len(p)):
        a, b, c = p[i - 1], p[i], p[(i + 1) % len(p)]
        t = abs(math.degrees(math.atan2(a[1] - b[1], a[0] - b[0]) - math.atan2(c[1] - b[1], c[0] - b[0])))
        if abs(t - 180) < .5:
            continue
        t %= 180
        d = max(d, abs(t - 90))
    return d


def _rumo(p):
    """Rumo que melhor serve a todos os lados, módulo 90 graus, com peso pelo quadrado do comprimento."""
    x = y = 0.0
    for a, b in zip(p, p[1:] + p[:1]):
        L, t = math.dist(a, b), 4 * math.atan2(b[1] - a[1], b[0] - a[0])
        x += L * L * math.cos(t)
        y += L * L * math.sin(t)
    return math.atan2(y, x) / 4


def esquadro(p, lado_min=3.0):
    """Contorno com todos os cantos retos, o mais perto possível do original. Tira reentrância com lado menor que lado_min.

    Com menos de quatro lados úteis, devolve o retângulo que envolve o original.
    """
    p = aberto(p)
    cx, cy = sum(q[0] for q in p) / len(p), sum(q[1] for q in p) / len(p)
    t = _rumo(p)
    c, s = math.cos(t), math.sin(t)
    r = [((x - cx) * c + (y - cy) * s, -(x - cx) * s + (y - cy) * c) for x, y in p]
    lados = []  # [horizontal?, posição, comprimento]: horizontal tem posição em y
    for a, b in zip(r, r[1:] + r[:1]):
        dx, dy = abs(b[0] - a[0]), abs(b[1] - a[1])
        if max(dx, dy) > 1e-9:
            h = dx >= dy
            lados.append([h, (a[1] + b[1]) / 2 if h else (a[0] + b[0]) / 2, math.dist(a, b)])

    def junta(l):
        """Lados seguidos de mesmo sentido viram um, na posição média."""
        while len(l) > 1:
            k = next((k for k in range(len(l)) if l[k][0] == l[(k + 1) % len(l)][0]), None)
            if k is None:
                return l
            a, b = l[k], l[(k + 1) % len(l)]
            w = a[2] + b[2]
            l[k] = [a[0], (a[1] * a[2] + b[1] * b[2]) / w, w]
            del l[(k + 1) % len(l)]
        return l
    lados = junta(lados)
    while len(lados) > 4:
        n = len(lados)
        real = [abs(lados[(k + 1) % n][1] - lados[k - 1][1]) for k in range(n)]
        k = min(range(n), key=lambda i: real[i])
        if real[k] >= lado_min:
            break
        lados = junta([x for i, x in enumerate(lados) if i != k])
    if len(lados) < 4 or len(lados) % 2:
        xs, ys = [q[0] for q in r], [q[1] for q in r]
        lados = [[True, min(ys), 1], [False, max(xs), 1], [True, max(ys), 1], [False, min(xs), 1]]
    q = []
    for a, b in zip(lados, lados[1:] + lados[:1]):
        x, y = (b[1], a[1]) if a[0] else (a[1], b[1])
        q.append((cx + x * c - y * s, cy + x * s + y * c))
    return q


def circulo(c, r):
    """Polígono regular com a mesma área do círculo. O validador do QGIS, em graus, acusa falso laço em lado de menos de uns 10 m: por isso poucos lados."""
    n = max(8, min(24, int(2 * math.pi * r / 11)))
    k = r * math.sqrt(2 * math.pi / (n * math.sin(2 * math.pi / n)))
    return [[c[0] + k * math.cos(2 * math.pi * i / n), c[1] + k * math.sin(2 * math.pi * i / n)] for i in range(n)]


def redondo(p):
    """Contorno de tanque ou silo: oito ou mais cantos, todos à mesma distância do centro."""
    if len(p) < 8:
        return False
    c = (sum(q[0] for q in p) / len(p), sum(q[1] for q in p) / len(p))
    d = [math.dist(q, c) for q in p]
    return max(d) - min(d) < .06 * max(d)
