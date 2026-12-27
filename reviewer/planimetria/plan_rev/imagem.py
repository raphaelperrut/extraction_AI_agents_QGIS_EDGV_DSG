# -*- coding: utf-8 -*-
"""Visão computacional sem aprendizado de máquina: sugere campo e quadra, painel solar e solo escavado por cor, textura, forma e borda.

Só sugere. Torre, cemitério, pista e o resto dependem de fonte e de alguém olhar.
"""
import math

import numpy as np
from osgeo import gdal, ogr

gdal.UseExceptions()
MPP = 1.0  # metros por pixel da busca


def caixa_media(a, r):
    """Média numa janela quadrada de raio r, por soma acumulada."""
    a = np.asarray(a, np.float32)
    n = 2 * r + 1
    for eixo in (0, 1):
        p = np.pad(a, [(r + 1, r) if k == eixo else (0, 0) for k in (0, 1)], mode="edge")
        s = np.cumsum(p, axis=eixo, dtype=np.float64)
        a = (((s[n:] - s[:-n]) if eixo == 0 else (s[:, n:] - s[:, :-n])) / n).astype(np.float32)
    return a


def erode(m, n=1):
    for _ in range(n):
        p = np.pad(m, 1, mode="edge")
        m = p[1:-1, 1:-1] & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]
    return m


def dilata(m, n=1):
    for _ in range(n):
        p = np.pad(m, 1)
        m = p[1:-1, 1:-1] | p[:-2, 1:-1] | p[2:, 1:-1] | p[1:-1, :-2] | p[1:-1, 2:]
    return m


def canais(rgb):
    """Brilho, vermelho, azulado, verde, borda e textura, em float32."""
    c = rgb.astype(np.float32)
    r, g, b = (caixa_media(c[:, :, k], 1) for k in range(3))
    brilho = (r + g + b) / 3
    gy, gx = np.gradient(brilho)
    m = caixa_media(brilho, 3)
    return dict(brilho=brilho, vermelho=r - g, azulado=b - r, verde=(2 * g - r - b) / (3 * brilho + 1), borda=np.hypot(gx, gy), textura=np.sqrt(np.maximum(caixa_media(brilho * brilho, 3) - m * m, 0)))


def _memoria():
    """Driver vetorial em memória: "MEM" a partir do GDAL 3.11, "Memory" antes."""
    d = ogr.GetDriverByName("MEM")
    return d if d is not None and d.TestCapability(ogr.ODrCCreateDataSource) else ogr.GetDriverByName("Memory")


def area(p):
    x, y = p[:, 0] - p[0, 0], p[:, 1] - p[0, 1]
    return .5 * float(np.sum(x[:-1] * y[1:] - x[1:] * y[:-1]))


def manchas(m, gt, minimo, maximo):
    """Contornos externos das manchas da máscara entre minimo e maximo m²: [(m², anel fechado)]."""
    H, W = m.shape
    d = gdal.GetDriverByName("MEM").Create("", W, H, 1, gdal.GDT_Byte)
    d.SetGeoTransform(gt)
    b = d.GetRasterBand(1)
    b.WriteArray(m.astype(np.uint8))
    gdal.SieveFilter(b, None, b, max(2, int(minimo / gt[1] ** 2 / 4)), 4)
    v = _memoria().CreateDataSource("p")
    l = v.CreateLayer("p", None, ogr.wkbPolygon)
    l.CreateField(ogr.FieldDefn("v", ogr.OFTInteger))
    gdal.Polygonize(b, b, l, 0, [])
    out = []
    for f in l:
        p = np.array(f.GetGeometryRef().GetGeometryRef(0).GetPoints(), np.float64)[:, :2]
        a = abs(area(p))
        if minimo <= a <= maximo:
            out.append((a, p))
    return out


def casco(p):
    """Envoltória convexa (cadeia monótona)."""
    p = sorted(set(map(tuple, p)))
    if len(p) < 3:
        return np.array(p)

    def meia(s):
        h = []
        for q in s:
            while len(h) > 1 and (h[-1][0] - h[-2][0]) * (q[1] - h[-2][1]) - (h[-1][1] - h[-2][1]) * (q[0] - h[-2][0]) <= 0:
                h.pop()
            h.append(q)
        return h[:-1]
    return np.array(meia(p) + meia(p[::-1]))


def retangulo(p):
    """Menor retângulo que contém os pontos: (quatro cantos, comprimento, largura)."""
    h = casco(p)
    d = np.roll(h, -1, 0) - h
    an = np.unique(np.round(np.arctan2(d[:, 1], d[:, 0]) % (math.pi / 2), 4))
    c, s = np.cos(an), np.sin(an)
    u, v = h[:, :1] * c + h[:, 1:] * s, -h[:, :1] * s + h[:, 1:] * c
    k = int(((u.max(0) - u.min(0)) * (v.max(0) - v.min(0))).argmin())
    c, s, u0, u1, v0, v1 = c[k], s[k], u[:, k].min(), u[:, k].max(), v[:, k].min(), v[:, k].max()
    q = np.array([(a * c - b * s, a * s + b * c) for a, b in ((u0, v0), (u1, v0), (u1, v1), (u0, v1))])
    return q, max(u1 - u0, v1 - v0), min(u1 - u0, v1 - v0)


def _pixels(p, gt, forma):
    j = np.clip(((p[:, 0] - gt[0]) / gt[1]).astype(int), 0, forma[1] - 1)
    i = np.clip(((p[:, 1] - gt[3]) / gt[5]).astype(int), 0, forma[0] - 1)
    return i, j


def _malha(q, n=9, folga=.12):
    """Pontos por dentro de um retângulo."""
    t = np.linspace(folga, 1 - folga, n)
    return np.array([q[0] + (q[1] - q[0]) * a + (q[3] - q[0]) * b for a in t for b in t])


def _contorno(q, n=24):
    t = (np.arange(n) + .5)[:, None] / n
    return np.vstack([q[k] + (q[(k + 1) % 4] - q[k]) * t for k in range(4)])


NIVEIS = dict(verde=(.02, .05, .08, .11, .15, .21, .3), vermelho=(12, 24, 36, 50), brilho=(95, 115, 135, 155, 175), azulado=(-25, -8, 8, 20))


def campos(rgb, gt, minimo, maximo):
    """Retângulos lisos, com proporção e tamanho de campo ou quadra: [dict(cantos, m2, nota)], do melhor para o pior."""
    c, out = canais(rgb), []
    for nome, ns in NIVEIS.items():
        for k, n in enumerate(ns):
            for m in (c[nome] > n, c[nome] <= n) if nome != "verde" else (c[nome] > n,):
                m = dilata(erode(m & (c["textura"] < 16) & (c["brilho"] > 45), 2), 2)
                for a, p in manchas(m, gt, minimo, maximo):
                    q, L, l = retangulo(p)
                    if l < 12 or L > 140 or not 1.1 < L / l < 2.8 or a < .74 * L * l:
                        continue
                    i, j = _pixels(_malha(q), gt, m.shape)
                    e, f = _pixels(_contorno(q), gt, m.shape)
                    borda = np.maximum.reduce([c["borda"][np.clip(e + u, 0, m.shape[0] - 1), np.clip(f + v, 0, m.shape[1] - 1)] for u, v in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1))])
                    cor = np.std([c[x][i, j].mean() for x in ("vermelho", "azulado")])
                    lisa = float(np.clip(1 - np.median(c["textura"][i, j]) / 12, 0, 1))
                    telhado = c["brilho"][i, j].mean() > 185 and abs(c["vermelho"][i, j].mean()) < 12
                    out.append(dict(cantos=q, m2=L * l, nota=round(.4 * (a / (L * l) - .74) / .26 + .3 * float((borda > 6).mean()) + .3 * lisa + .1 * min(1, cor / 30) - .5 * telhado, 2)))
    return _melhores(out)


def painel(c):
    """Onde a cor é de painel solar: cinza-azulado escuro, sem o verde da mata nem o vermelho do solo."""
    return (c["brilho"] > 45) & (c["brilho"] < 140) & (c["verde"] < .06) & (c["vermelho"] < 13) & (c["azulado"] > -30)


def solares(rgb, gt, minimo):
    """Painel solar: fileiras paralelas (gradiente com um rumo só, pelo tensor de estrutura) em cor de painel, ou placa lisa azul-escura, em forma de retângulo."""
    c, f = canais(rgb), rgb.astype(np.float32).mean(2)
    gy, gx = np.gradient(f)
    xx, yy, xy = (caixa_media(a, 5) for a in (gx * gx, gy * gy, gx * gy))
    rumo = np.hypot(xx - yy, 2 * xy) / (xx + yy + 1e-3)
    cor = painel(c)
    listra = (rumo > .35) & (xx + yy > 40) & (caixa_media(cor, 4) > .55)
    lisa = (c["azulado"] > -10) & (c["verde"] < .045) & (c["brilho"] < 115) & (c["vermelho"] > -14) & (c["textura"] < 14)
    out = []
    for m in (erode(dilata(listra, 3), 3), dilata(erode(dilata(lisa, 1), 4), 3)):
        for a, p in manchas(dilata(erode(m, 4), 4), gt, minimo, 2e5):
            q, L, l = retangulo(p)
            if l < 9 or L > 6 * l or a < .62 * L * l:
                continue
            i, j = _pixels(_malha(q), gt, m.shape)
            nota = .5 * a / (L * l) + .25 * float(cor[i, j].mean()) + .25 * min(1.0, float(np.median(rumo[i, j])) / .7)
            if nota >= .7:
                out.append(dict(cantos=q, m2=a, nota=round(nota, 2)))
    return _melhores(out)


def solos(rgb, gt, minimo, max_verde):
    """Solo exposto extenso: mineração, terraplenagem, pátio de terra. Devolve o contorno."""
    c = canais(rgb)
    m = (caixa_media(c["verde"], 4) < max_verde) & (c["brilho"] > 118) & (caixa_media(c["vermelho"], 4) > 8)
    m = dilata(erode(m, 5), 5)  # tira estrada e telhado estreito
    return [dict(cantos=p[:-1], m2=a, nota=round(min(1.0, math.log10(a / minimo + 1)), 2)) for a, p in manchas(m, gt, minimo, 1e8)]


def _melhores(l):
    """Um por lugar, o de melhor nota."""
    l.sort(key=lambda x: -x["nota"])
    fica = []
    for x in l:
        a = (*x["cantos"].min(0), *x["cantos"].max(0))
        for y in fica:
            b = y["caixa"]
            w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
            if w > 0 and h > 0 and w * h > .3 * min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1])):
                break
        else:
            fica.append(dict(x, caixa=a))
    return fica
