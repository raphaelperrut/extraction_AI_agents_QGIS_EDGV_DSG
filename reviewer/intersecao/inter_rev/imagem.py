# -*- coding: utf-8 -*-
"""Medidas na imagem em volta de um cruzamento: borda reta da obra, mudança de piso e água dos dois lados. Só numpy, com limiares; não há aprendizado."""
import warnings

import numpy as np

from .geometria import comprimento, ponto_em

MPP = 0.25   # metros por pixel das medidas


def faixa(m, centro, lado, pts, s0, meio, larg):
    """Endireita a imagem ao longo da linha: colunas são metros ao longo dela em volta de s0, linhas são metros para os lados. NaN fora da linha."""
    px = m.shape[0] / lado
    ss, ts = np.arange(-meio, meio, MPP), np.arange(-larg, larg, MPP)
    L, out = comprimento(pts), np.full((len(ts), len(ss), 3), np.nan, np.float32)
    for j, s in enumerate(ss):
        if not 0 <= s0 + s <= L:
            continue
        (x, y), a = ponto_em(pts, s0 + s)
        u = ((x - np.sin(a) * ts - centro[0] + lado / 2) * px).astype(int)
        v = ((centro[1] + lado / 2 - y - np.cos(a) * ts) * px).astype(int)
        ok = (u >= 0) & (v >= 0) & (u < m.shape[1]) & (v < m.shape[0])
        out[ok, j] = m[v[ok], u[ok]]
    return out, ss, ts


def _media(a, n):
    """Média móvel nas colunas, sem contar NaN."""
    v, k = np.nan_to_num(a), (~np.isnan(a)).astype(np.float32)
    c = np.ones(n)
    f = lambda z: np.apply_along_axis(lambda r: np.convolve(r, c, "same"), 1, z)  # noqa: E731
    return f(v) / np.maximum(f(k), 1)


def bordas(f, ss, ts):
    """Quanto a borda reta paralela à via é mais forte no cruzamento que fora dele, e de onde a onde ela vai (metros em volta do cruzamento)."""
    g = f.mean(2)
    d = np.full_like(g, np.nan)
    d[3:-3] = g[6:] - g[:-6]
    e = np.abs(_media(d, int(8 / MPP)))[np.abs(ts) < 8].max(0)
    fora, no = e[np.abs(ss) > 20], e[np.abs(ss) < 4]
    fora = fora[fora > 0]
    if len(fora) < 10 / MPP:  # via curta demais para comparar
        return 0.0, (0.0, 0.0)
    base = float(np.median(fora))
    r, i = float(no.max() / max(base, 4.0)), int(np.argmin(np.abs(ss)))
    lim = max(base * 1.3, .6 * float(no.max()))
    a = b = i
    while a > 0 and e[a - 1] > lim:
        a -= 1
    while b < len(ss) - 1 and e[b + 1] > lim:
        b += 1
    return r, (float(ss[a]), float(ss[b]))


def piso(f, ss, ts):
    """Diferença de cor entre o piso no cruzamento e o da própria via, em desvios padrão."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)  # coluna fora da linha: média de nada
        c = np.nanmean(np.where((np.abs(ts) < 1.2)[:, None, None], f, np.nan), 0)
    fora, no = c[(np.abs(ss) > 12) & np.isfinite(c[:, 0])], c[(np.abs(ss) < 3) & np.isfinite(c[:, 0])]
    if len(fora) < 20 or not len(no):
        return 0.0
    return float(np.linalg.norm(no.mean(0) - np.median(fora, 0)) / max(float(fora.std(0).mean()) * 1.73, 10.0))


def agua(m):
    """Pixels com cor de água: escuros e sem o verde da mata, ou azulados."""
    r, g, b = (m[..., i].astype(np.float32) for i in range(3))
    v = (r + g + b) / 3
    return (v < 85) & (b > g - 6) & (g - r < 22) | (b > r + 18) & (b > g + 4)


def agua_dos_lados(m, centro, lado, pts, s0, borda):
    """Parte do rio com cor de água entre a borda da via e 20 m dela, no lado pior."""
    px, L, lados = m.shape[0] / lado, comprimento(pts), []
    a = agua(m)
    for sinal in (-1, 1):
        v = []
        for d in np.arange(borda, borda + 20, .5):
            s = s0 + sinal * d
            if 0 <= s <= L:
                x, y = ponto_em(pts, s)[0]
                i, j = int((centro[1] + lado / 2 - y) * px), int((x - centro[0] + lado / 2) * px)
                if 2 <= i < m.shape[0] - 2 and 2 <= j < m.shape[1] - 2:
                    v.append(float(a[i - 2:i + 3, j - 2:j + 3].mean()))
        lados.append(float(np.mean(v)) if v else 0.0)
    return min(lados)
