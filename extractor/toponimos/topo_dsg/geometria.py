# -*- coding: utf-8 -*-
"""Geometria: linhas e polígonos. Coordenadas métricas (UTM)."""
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


def onde(pts, p):
    """Distância ao longo da linha até o ponto dela mais perto de p, e o afastamento."""
    melhor, soma = (float("inf"), 0.0), 0.0
    for a, b in zip(pts, pts[1:]):
        L = math.dist(a, b)
        t = 0.0 if L == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * (b[0] - a[0]) + (p[1] - a[1]) * (b[1] - a[1])) / L ** 2))
        d = math.dist(p, (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
        if d < melhor[0] - 1e-9:
            melhor = (d, soma + t * L)
        soma += L
    return melhor[1], melhor[0]


def corta(pts, s0, s1):
    """Pedaço da linha entre duas distâncias, com os vértices do meio."""
    s0, s1, out, soma = max(0.0, s0), min(comprimento(pts), s1), [], 0.0
    out.append(ponto_em(pts, s0)[0])
    for a, b in zip(pts, pts[1:]):
        soma += math.dist(a, b)
        if s0 + 1e-6 < soma < s1 - 1e-6:
            out.append(tuple(b))
    out.append(ponto_em(pts, s1)[0])
    return out


def emenda(linhas, tol=0.01):
    """Junta pedaços que se tocam pelas pontas numa linha só. Devolve None se não formam um caminho único."""
    l = [list(map(tuple, p)) for p in linhas]
    atual = l.pop(0)
    while l:
        for i, p in enumerate(l):
            if math.dist(atual[-1], p[0]) < tol:
                atual += p[1:]
            elif math.dist(atual[-1], p[-1]) < tol:
                atual += p[::-1][1:]
            elif math.dist(atual[0], p[-1]) < tol:
                atual = p[:-1] + atual
            elif math.dist(atual[0], p[0]) < tol:
                atual = p[::-1][:-1] + atual
            else:
                continue
            l.pop(i)
            break
        else:
            return None
    return atual


def insere_vertice(g, q, perto):
    """Põe o vértice q no segmento mais próximo de g, se ele passa a menos de `perto`. Devolve False, sem mudar g, quando não dá.

    A tolerância padrão do QGIS na busca do segmento (1e-8, ao quadrado) equivale a uns 10 m em camada em graus: perto de um vértice
    ela devolve o segmento vizinho, e a linha daria uma volta. Por isso a tolerância mínima e a conferência do comprimento.
    """
    d, _, depois, _ = g.closestSegmentWithContext(q, 1e-24)
    if not 0 <= d <= perto ** 2:
        return False
    novo = QgsGeometry(g)
    if not novo.insertVertex(q.x(), q.y(), depois) or abs(novo.length() - g.length()) > 2 * perto:
        return False
    g.set(novo.constGet().clone())
    return True
