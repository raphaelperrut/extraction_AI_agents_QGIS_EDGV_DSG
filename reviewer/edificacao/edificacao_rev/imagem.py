# -*- coding: utf-8 -*-
"""Visão computacional sem aprendizado de máquina: procura telhados pela forma, pela borda e pela sombra.

Telhado é uma mancha de cor uniforme, sem verde, de lados retos, com borda forte e sombra sempre do mesmo lado. O programa corta a imagem
em vários níveis de brilho e de cor, guarda as manchas que têm forma de retângulo e fica, em cada lugar, com a de melhor nota.
"""
import math

import numpy as np
from osgeo import gdal, ogr

gdal.UseExceptions()
MPP = 0.3  # metros por pixel da busca


def caixa_media(a, r):
    """Média numa janela quadrada de raio r, por soma acumulada."""
    a = np.asarray(a, np.float32)
    n = 2 * r + 1
    for eixo in (0, 1):
        p = np.pad(a, [(r + 1, r) if k == eixo else (0, 0) for k in (0, 1)], mode="edge")
        s = np.cumsum(p, axis=eixo, dtype=np.float64)
        a = (((s[n:] - s[:-n]) if eixo == 0 else (s[:, n:] - s[:, :-n])) / n).astype(np.float32)
    return a


def _erode(m):
    p = np.pad(m, 1, mode="edge")
    return p[1:-1, 1:-1] & p[:-2, 1:-1] & p[2:, 1:-1] & p[1:-1, :-2] & p[1:-1, 2:]


def _dilata(m):
    p = np.pad(m, 1)
    return p[1:-1, 1:-1] | p[:-2, 1:-1] | p[2:, 1:-1] | p[1:-1, :-2] | p[1:-1, 2:]


def canais(rgb):
    """Brilho, vermelho, azulado, verde e força da borda, em float32."""
    c = rgb.astype(np.float32)
    r, g, b = (caixa_media(c[:, :, k], 1) for k in range(3))
    brilho = (r + g + b) / 3
    gy, gx = np.gradient(brilho)
    hy, hx = np.gradient(r - b)  # telhado de barro sobre terra: muda a cor, quase não muda o brilho
    return dict(brilho=brilho, vermelho=r - g, azulado=b - r, verde=(2 * g - r - b) / (3 * brilho + 1), borda=np.hypot(gx, gy) + .5 * np.hypot(hx, hy))


def _memoria():
    """Driver vetorial em memória: "MEM" a partir do GDAL 3.11, "Memory" antes."""
    d = ogr.GetDriverByName("MEM")
    return d if d is not None and d.TestCapability(ogr.ODrCCreateDataSource) else ogr.GetDriverByName("Memory")


def _manchas(m, gt, minimo, maximo):
    """Contornos (só o anel externo) das manchas da máscara entre minimo e maximo m²."""
    H, W = m.shape
    d = gdal.GetDriverByName("MEM").Create("", W, H, 1, gdal.GDT_Byte)
    d.SetGeoTransform(gt)
    b = d.GetRasterBand(1)
    b.WriteArray(m.astype(np.uint8))
    gdal.SieveFilter(b, None, b, max(2, int(minimo / gt[1] ** 2)), 4)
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


def area(p):
    x, y = p[:, 0] - p[0, 0], p[:, 1] - p[0, 1]
    return .5 * float(np.sum(x[:-1] * y[1:] - x[1:] * y[:-1]))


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
    """Menor retângulo que contém os pontos: (quatro cantos, comprimento, largura, rumo em radianos)."""
    h = casco(p)
    d = np.roll(h, -1, 0) - h
    an = np.unique(np.round(np.arctan2(d[:, 1], d[:, 0]) % (math.pi / 2), 4))
    c, s = np.cos(an), np.sin(an)
    u, v = h[:, :1] * c + h[:, 1:] * s, -h[:, :1] * s + h[:, 1:] * c
    k = int(((u.max(0) - u.min(0)) * (v.max(0) - v.min(0))).argmin())
    c, s, u0, u1, v0, v1 = c[k], s[k], u[:, k].min(), u[:, k].max(), v[:, k].min(), v[:, k].max()
    q = np.array([(a * c - b * s, a * s + b * c) for a, b in ((u0, v0), (u1, v0), (u1, v1), (u0, v1))])
    a, b = u1 - u0, v1 - v0
    return q, max(a, b), min(a, b), float(an[k] + (math.pi / 2 if b > a else 0))


def _amostra(a, p, gt):
    j = np.clip(((p[:, 0] - gt[0]) / gt[1]).astype(int), 0, a.shape[1] - 1)
    i = np.clip(((p[:, 1] - gt[3]) / gt[5]).astype(int), 0, a.shape[0] - 1)
    return a[i, j]


def _borda_do_retangulo(q, passo=.6):
    """Pontos ao longo dos quatro lados e a normal para fora de cada um."""
    ps, ns = [], []
    for k in range(4):
        a, b = q[k], q[(k + 1) % 4]
        L = math.dist(a, b)
        n = max(2, int(L / passo))
        t = (np.arange(n) + .5)[:, None] / n
        ps.append(a + (b - a) * t)
        ns.append(np.repeat([((b - a)[1] / L, -(b - a)[0] / L)], n, 0))
    return np.vstack(ps), np.vstack(ns)


NIVEIS = dict(brilho=tuple(range(105, 246, 14)), vermelho=(22, 30, 38, 46, 56, 68), azulado=(-34, -26, -18, -10, -3, 5, 14))


def telhados(rgb, gt, minimo=25.0, maximo=30000.0, sombra=None):
    """Candidatos a telhado: [dict(cantos, m2, comp, larg, cheio, borda, sombra, nota, anel)], sem sobreposição, do melhor para o pior.

    gt: transformação do GDAL. sombra: vetor unitário (dx, dy) do lado para onde a sombra cai, ou None.
    """
    c = canais(rgb)
    solo = (c["verde"] < .045) & (c["brilho"] > 62)  # nem planta, nem sombra
    cand = []
    for nome, ns in NIVEIS.items():
        base = solo & (c["brilho"] > 85) if nome == "azulado" else solo
        for n in ns:
            m = _dilata(_erode((c[nome] > n) & base))
            if not m.any():
                continue
            for a, p in _manchas(m, gt, minimo, maximo):
                q, L, l, an = retangulo(p)
                if l < 3.5 or L > 9 * l or a < .62 * L * l:
                    continue
                cand.append((q, a, L, l, a / (L * l), nome, p if a > 400 else None))
    out = []
    for q, a, L, l, cheio, nome, anel in cand:
        p, n = _borda_do_retangulo(q)
        v = np.maximum.reduce([_amostra(c["borda"], p + n * d, gt) for d in (-.6, -.3, 0, .3, .6)])
        firme = float((v > 9).mean())  # parte do contorno em que há borda de verdade
        forte = float(np.clip(np.median(v) / 24, 0, 1))
        som = 0.0
        if sombra is not None:
            k = n @ np.asarray(sombra) > .5
            if k.any():
                fora = np.minimum.reduce([_amostra(c["brilho"], p[k] + n[k] * d, gt) for d in (1.0, 1.7, 2.4)])
                som = float((fora < .62 * np.median(_amostra(c["brilho"], p[k] - n[k] * 1.2, gt))).mean())
        out.append(dict(cantos=q, m2=a, comp=L, larg=l, cheio=cheio, borda=firme, forca=forte, sombra=som, canal=nome, anel=anel,
                        nota=.35 * (cheio - .62) / .33 + .35 * firme + .15 * forte + .25 * som + .03 * math.log(a / 40)))
    out.sort(key=lambda x: -x["nota"])
    fica = []
    for x in out:
        x["caixa"] = (*x["cantos"].min(0), *x["cantos"].max(0))
        if all(_sobra(x, y) < .25 for y in fica):
            fica.append(x)
    return fica


def _sobra(x, y):
    """Parte comum, em relação ao menor dos dois retângulos."""
    a, b = x["caixa"], y["caixa"]
    if a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1]:
        return 0.0
    p = _recorta(x["cantos"], y["cantos"])
    return 0.0 if len(p) < 3 else abs(area(np.vstack([p, p[:1]]))) / min(x["comp"] * x["larg"], y["comp"] * y["larg"])


def _recorta(p, q):
    """Interseção de dois polígonos convexos em sentido anti-horário (Sutherland-Hodgman)."""
    p = [tuple(v) for v in p]
    for k in range(len(q)):
        a, b = q[k], q[(k + 1) % len(q)]
        lado = [(b[0] - a[0]) * (v[1] - a[1]) - (b[1] - a[1]) * (v[0] - a[0]) for v in p]
        r = []
        for i, v in enumerate(p):
            w, s, t = p[i - 1], lado[i - 1], lado[i]
            if (s >= 0) != (t >= 0):
                f = s / (s - t)
                r.append((w[0] + f * (v[0] - w[0]), w[1] + f * (v[1] - w[1])))
            if t >= 0:
                r.append(v)
        p = r
        if len(p) < 3:
            return []
    return np.array(p)


def rumo_da_sombra(rgbs, gt=(0, MPP, 0, 0, 0, -MPP)):
    """Lado para onde a sombra cai, medido nos melhores telhados: testa 16 rumos e fica com o que tem mais escuro logo fora da borda.

    Devolve (vetor, destaque). Destaque perto de 1 quer dizer que os rumos não se distinguem: não use a sombra.
    """
    ang = np.arange(16) * math.pi / 8
    soma = np.zeros(16)
    for rgb in rgbs:
        b = canais(rgb)["brilho"]
        for x in telhados(rgb, gt)[:40]:
            p, n = _borda_do_retangulo(x["cantos"])
            d = np.median(_amostra(b, p - n * 1.2, gt)) - _amostra(b, p + n * 1.7, gt)
            for k, a in enumerate(ang):
                w = np.clip(n @ (math.cos(a), math.sin(a)), 0, 1) ** 2
                if w.sum() > 0:
                    soma[k] += float((d * w).sum() / w.sum())
    k = int(soma.argmax())
    m = np.median(soma)
    return (math.cos(ang[k]), math.sin(ang[k])), float(soma[k] / m) if m > 0 else 9.0
