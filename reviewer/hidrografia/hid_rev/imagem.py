# -*- coding: utf-8 -*-
"""Visão computacional sem aprendizado de máquina: mata ciliar, caminho de menor custo e contorno de água."""
import heapq
import math

import numpy as np
from osgeo import gdal, ogr


def caixa_media(a, r):
    """Média numa janela quadrada de raio r, por soma acumulada."""
    a = np.asarray(a, np.float32)
    n = 2 * r + 1
    for eixo in (0, 1):
        p = np.pad(a, [(r + 1, r) if k == eixo else (0, 0) for k in (0, 1)], mode="edge")
        s = np.cumsum(p, axis=eixo, dtype=np.float64)
        a = ((s[n:] - s[:-n]) if eixo == 0 else (s[:, n:] - s[:, :-n])) / n
        a = a.astype(np.float32)
    return a


def mata(rgb):
    """0 a 1: quanto cada pixel parece copa de árvore (verde e escuro). Relativo à própria imagem, para valer em outras cores."""
    r, g, b = (rgb[:, :, k].astype(np.float32) for k in range(3))
    t = r + g + b + 1
    verde, claro = (2 * g - r - b) / t, t / 3
    esc = np.percentile(claro[::7, ::7], [10, 60])
    ver = np.percentile(verde[::7, ::7], [30, 85])
    e = np.clip((esc[1] - claro) / max(8.0, esc[1] - esc[0]), 0, 1)
    v = np.clip((verde - ver[0]) / max(0.02, ver[1] - ver[0]), 0, 1)
    return np.sqrt(e * v)


def brechas(rgb, m, r=12):
    """0 a 1: pixel sem verde e mais claro que a copa, cercado de mata. É onde a água do córrego aparece entre as árvores."""
    c = rgb.astype(np.float32)
    t = c.sum(2) + 1
    verde = (2 * c[:, :, 1] - c[:, :, 0] - c[:, :, 2]) / t
    claro = caixa_media(t / 3, r)
    v = caixa_media(verde, r)
    return np.clip((v - verde) / 0.06, 0, 1) * np.clip((t / 3 - claro) / 15, 0, 1) * np.clip((caixa_media(m, r) - .5) / .2, 0, 1)


def caminho(custo, partida, chegada, permitido):
    """Menor custo entre células (Dijkstra, 8 vizinhos). chegada: conjunto de células. Devolve [(l, c)] ou None."""
    H, W = custo.shape
    C, ok = custo.ravel(), permitido.ravel()
    alvo = {l * W + c for l, c in chegada}
    ini = partida[0] * W + partida[1]
    dist, ant, fila = {ini: 0.0}, {}, [(0.0, ini)]
    viz = [(dl * W + dc, dc, math.hypot(dl, dc)) for dl in (-1, 0, 1) for dc in (-1, 0, 1) if dl or dc]
    feito = set()
    while fila:
        d, i = heapq.heappop(fila)
        if i in feito:
            continue
        feito.add(i)
        if i in alvo:
            out = [i]
            while i in ant:
                i = ant[i]
                out.append(i)
            return [(k // W, k % W) for k in out[::-1]]
        ci, c0 = C[i], i % W
        for s, dc, comp in viz:
            j = i + s
            if j < 0 or j >= H * W or not 0 <= c0 + dc < W or not ok[j]:
                continue
            n = d + comp * (ci + C[j]) / 2
            if n < dist.get(j, 1e30):
                dist[j] = n
                ant[j] = i
                heapq.heappush(fila, (n, j))
    return None


def regiao(rgb, sementes, tol, dentro=None):
    """Máscara contínua, a partir das sementes, com cor parecida (distância à mediana em volta de cada uma).

    Cada semente cresce só com a cor dela, para o conjunto não juntar cores que nenhuma tem. dentro: máscara que limita o crescimento.
    """
    H, W = rgb.shape[:2]
    s = np.stack([caixa_media(rgb[:, :, k], 1) for k in range(3)], 2)
    tudo = np.zeros((H, W), bool)
    for l, c in sementes:
        if not (0 <= l < H and 0 <= c < W) or tudo[l, c]:
            continue
        ref = np.median(s[max(0, l - 3):l + 4, max(0, c - 3):c + 4].reshape(-1, 3), axis=0)
        ok = np.sqrt(((s - ref) ** 2).sum(2)) <= tol
        ok = caixa_media(ok, 1) > 0.5
        if dentro is not None:
            ok &= dentro
        if ok[l, c]:
            tudo |= _enche(ok, l, c)
    return tudo


def _enche(ok, l, c):
    """Células ligadas a (l, c), por faixas horizontais."""
    H, W = ok.shape
    marca = np.zeros((H, W), bool)
    marca[l, c] = True
    pilha = [(l, c)]
    while pilha:
        l, c = pilha.pop()
        a = b = c
        while a > 0 and ok[l, a - 1] and not marca[l, a - 1]:
            a -= 1
            marca[l, a] = True
        while b < W - 1 and ok[l, b + 1] and not marca[l, b + 1]:
            b += 1
            marca[l, b] = True
        for m in (l - 1, l + 1):
            if 0 <= m < H:
                livre = np.flatnonzero(ok[m, a:b + 1] & ~marca[m, a:b + 1]) + a
                if len(livre):
                    for k in livre[np.r_[True, np.diff(livre) > 1]]:
                        marca[m, k] = True
                        pilha.append((m, int(k)))
    return marca


def poligonos(m, gt, buraco_min):
    """Máscara -> [[anel externo, buracos...]], do maior para o menor, em coordenadas do terreno."""
    r = gdal.GetDriverByName("MEM").Create("", m.shape[1], m.shape[0], 1, gdal.GDT_Byte)
    r.SetGeoTransform(gt)
    b = r.GetRasterBand(1)
    b.WriteArray(m.astype(np.uint8))
    gdal.SieveFilter(b, None, b, max(2, int(buraco_min / abs(gt[1] * gt[5]))), 4)
    v = ogr.GetDriverByName("MEM" if ogr.GetDriverByName("Memory") is None else "Memory").CreateDataSource("p")
    l = v.CreateLayer("p", None, ogr.wkbPolygon)
    l.CreateField(ogr.FieldDefn("v", ogr.OFTInteger))
    gdal.Polygonize(b, b, l, 0, [])
    out = []
    for f in l:
        g = f.GetGeometryRef()
        out.append((g.GetArea(), [[(p[0], p[1]) for p in g.GetGeometryRef(k).GetPoints()] for k in range(g.GetGeometryCount())]))
    return [x[1] for x in sorted(out, key=lambda x: -x[0])]
