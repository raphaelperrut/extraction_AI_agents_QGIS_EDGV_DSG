# -*- coding: utf-8 -*-
"""Geometria: linhas e polígonos. Coordenadas métricas (UTM)."""
import math

from qgis.core import QgsFeature, QgsGeometry, QgsGeometryParameters, QgsPointXY, QgsSpatialIndex, QgsWkbTypes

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


def na_face(f, q, d=0.5):
    """O ponto está na face com folga: em cima da linha (até d metros) ele não é de face nenhuma."""
    return f.contains(q) and contorno(f).distance(q) > d


def une(gs, grade=None):
    """União. grade: arredonda para essa malha, em metros, para linhas que quase se tocam ganharem nó."""
    gs = [g for g in gs if g is not None and not g.isEmpty()]
    if not gs:
        return QgsGeometry()
    if grade is None:
        return QgsGeometry.unaryUnion(gs)
    p = QgsGeometryParameters()
    p.setGridSize(grade)
    return QgsGeometry.unaryUnion(gs, p)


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
