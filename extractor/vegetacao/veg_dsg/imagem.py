# -*- coding: utf-8 -*-
"""Visão computacional clássica, sem aprendizado de máquina: brilho, cor, textura e fileiras; crescimento de regiões; ajuste do limite pelo contraste.

Tudo aqui é conta feita sobre os pixels desta imagem, com limiares escritos em parametros.json. Nada foi treinado com exemplos.
"""
import heapq
import math

import numpy as np
from osgeo import gdal, ogr

CELULA = 5.0    # metros por célula da grade
MPP = 1.0       # metros por pixel da imagem de trabalho


# ================================================================ filtros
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


def medidas(rgb):
    """Quatro camadas por pixel de 1 m, em janela de 15 m, na ordem (brilho, verde, vermelho, textura).

    brilho: logaritmo da média, porque mata e cerrado diferem no escuro. verde e vermelho: índices de cor, sem efeito do brilho.
    textura: quanto o brilho varia de um metro para outro; copa e sombra variam, lavoura e pasto limpo não.
    """
    c = rgb.astype(np.float32)
    t = c.sum(2) + 1
    claro = t / 3
    fino = claro - caixa_media(claro, 4)
    return np.stack([np.log(caixa_media(claro, 7) + 10), caixa_media((2 * c[:, :, 1] - c[:, :, 0] - c[:, :, 2]) / t, 7), caixa_media((c[:, :, 0] - c[:, :, 2]) / t, 7),
                     np.sqrt(np.maximum(caixa_media(fino * fino, 7), 0))], 2)


def por_celula(a, k):
    """Média em blocos de k x k pixels."""
    H, W = a.shape[0] // k, a.shape[1] // k
    return a[:H * k, :W * k].reshape(H, k, W, k, -1).mean((1, 3)).astype(np.float32)


def fileiras(rgb, lado=64):
    """0 a 1: quanto da variação do brilho segue uma direção só, como em linha de plantio. Mata e pasto variam para todo lado.

    rgb: recorte de lado x lado pixels. As direções exatas da grade da imagem ficam de fora, porque a compressão deixa marca nelas.
    """
    y = rgb[:lado, :lado].astype(np.float32).sum(2) / 3
    if y.shape != (lado, lado):
        return None
    w = np.hanning(lado)
    p = np.abs(np.fft.fftshift(np.fft.fft2((y - y.mean()) * w[:, None] * w))) ** 2
    q = np.arange(lado) - lado // 2
    fx, fy = np.meshgrid(q, q)
    f = np.hypot(fx, fy) / lado
    banda = (f > 1 / 25) & (f < 1 / 2.5)
    ang = np.degrees(np.arctan2(fy, fx)) % 180
    h = np.bincount((ang[banda] // 5).astype(int) % 36, weights=p[banda], minlength=36)
    s = h + np.roll(h, 1) + np.roll(h, -1)
    s[[35, 0, 1, 17, 18, 19]] = 0
    return float(s.max() / max(h.sum(), 1e-9))


# ============================================================== morfologia
def dilata(m, r):
    """Dilatação por disco de raio r (células)."""
    if r < 1:
        return m.copy()
    H, W = m.shape
    p = np.zeros((H + 2 * r, W + 2 * r), bool)
    for dy in range(-r, r + 1):
        w = int((r * r - dy * dy) ** .5)
        s = np.cumsum(np.pad(m, ((0, 0), (w + 1, w))).astype(np.int32), axis=1)
        p[r + dy:r + dy + H, r:r + W] |= (s[:, 2 * w + 1:] - s[:, :-2 * w - 1]) > 0
    return p[r:r + H, r:r + W]


def abre(m, r):
    """Tira o que é mais estreito que 2r + 1 células."""
    g = np.pad(m, r + 1, mode="edge")
    return dilata(~dilata(~g, r), r)[r + 1:-r - 1, r + 1:-r - 1]


def espalha(a, onde, voltas=None):
    """Preenche as células False de `onde` com o valor da vizinha preenchida mais próxima. a: (H, W) ou (H, W, n)."""
    a, onde, n = a.copy(), onde.copy(), 0
    while not onde.all() and onde.any() and (voltas is None or n < voltas):
        n += 1
        antes = onde.copy()
        for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
            de = tuple(slice(max(0, -d), s - max(0, d)) for d, s in zip((dy, dx), onde.shape))
            para = tuple(slice(max(0, d), s - max(0, -d)) for d, s in zip((dy, dx), onde.shape))
            falta = antes[de] & ~onde[para]
            a[para][falta] = a[de][falta]
            onde[para][falta] = True
    return a


def partes(m):
    """Numera as manchas (4 vizinhos) de cada valor de m. Devolve (números a partir de 0, valor de cada mancha, células de cada uma)."""
    H, W = m.shape
    pai = np.arange(H * W)

    def une(a, b):
        while True:  # propaga o menor número até parar; converge em poucas voltas
            ra, rb = pai[a], pai[b]
            dif = ra != rb
            if not dif.any():
                return
            lo, hi = np.minimum(ra, rb)[dif], np.maximum(ra, rb)[dif]
            np.minimum.at(pai, hi, lo)
            while True:
                q = pai[pai]
                if (q == pai).all():
                    break
                pai[:] = q
    n = np.arange(H * W).reshape(H, W)
    h, v = m[:, 1:] == m[:, :-1], m[1:] == m[:-1]
    une(np.r_[n[:, :-1][h], n[:-1][v]], np.r_[n[:, 1:][h], n[1:][v]])
    raiz, num = np.unique(pai, return_inverse=True)
    return num.reshape(H, W), m.ravel()[raiz], np.bincount(num.ravel())


# ================================================================ regiões
def regioes(f, valido, escala, minimo):
    """Junta células vizinhas parecidas até o custo de juntar passar de `escala` (Koepfler, Lopez e Morel, 1994). Região menor que `minimo` células vai para a vizinha mais parecida.

    f: (H, W, n) já com peso. Devolve a grade de números, de 1 em diante; 0 fora de `valido`.
    O custo de juntar A e B é nA nB / (nA + nB) vezes a diferença das médias ao quadrado, dividido pelo limite comum: limite comprido e pouco contraste somem primeiro.
    """
    H, W, n = f.shape
    num = np.full((H, W), -1)
    num[valido] = np.arange(valido.sum())
    media, tam = [list(map(float, x)) for x in f[valido]], [1] * int(valido.sum())
    viz = [dict() for _ in tam]
    for a, b in ((num[:, :-1], num[:, 1:]), (num[:-1], num[1:])):
        ok = (a >= 0) & (b >= 0)
        for i, j in zip(a[ok].tolist(), b[ok].tolist()):
            viz[i][j] = viz[j][i] = 1
    pai, versao = list(range(len(tam))), [0] * len(tam)

    def custo(i, j):
        d = sum((p - q) ** 2 for p, q in zip(media[i], media[j]))
        return tam[i] * tam[j] / (tam[i] + tam[j]) * d / viz[i][j]
    fila = [(custo(i, j), i, j, 0, 0) for i in range(len(tam)) for j in viz[i] if i < j]
    heapq.heapify(fila)

    def junta(i, j):
        if len(viz[i]) < len(viz[j]):
            i, j = j, i
        t = tam[i] + tam[j]
        media[i] = [(p * tam[i] + q * tam[j]) / t for p, q in zip(media[i], media[j])]
        tam[i], pai[j] = t, i
        versao[i] += 1
        versao[j] += 1
        for k, c in viz[j].items():
            if k != i:
                viz[i][k] = viz[k][i] = viz[i].get(k, 0) + c
            viz[k].pop(j, None)
        viz[j] = {}
        return i
    while fila:
        c, i, j, a, b = heapq.heappop(fila)
        if versao[i] != a or versao[j] != b:
            continue
        if c > escala:
            break
        i = junta(i, j)
        for k in viz[i]:
            heapq.heappush(fila, (custo(i, k), i, k, versao[i], versao[k]))
    pequenas = [(tam[i], i) for i in range(len(tam)) if pai[i] == i and tam[i] < minimo]
    heapq.heapify(pequenas)
    while pequenas:
        t, i = heapq.heappop(pequenas)
        if pai[i] != i or tam[i] != t or not viz[i]:
            continue
        j = min(viz[i], key=lambda k: sum((p - q) ** 2 for p, q in zip(media[i], media[k])) / viz[i][k] ** .5)
        k = junta(i, j)
        if tam[k] < minimo:
            heapq.heappush(pequenas, (tam[k], k))

    def raiz(i):
        while pai[i] != i:
            pai[i] = pai[pai[i]]
            i = pai[i]
        return i
    r = np.array([raiz(i) for i in range(len(tam))])
    out = np.zeros((H, W), np.int32)
    out[valido] = np.unique(r, return_inverse=True)[1] + 1
    return out


# ================================================================ limites
def fronteiras(m):
    """Linhas entre células de valores diferentes, em cantos de célula (coluna, linha), partidas onde três valores se encontram. [(pontos, valor de um lado, valor do outro)]"""
    H, W = m.shape
    ar = {}
    v = np.argwhere(m[:, 1:] != m[:, :-1])
    h = np.argwhere(m[1:] != m[:-1])
    for y, x in v.tolist():
        ar.setdefault((x + 1, y), []).append((x + 1, y + 1))
        ar.setdefault((x + 1, y + 1), []).append((x + 1, y))
    for y, x in h.tolist():
        ar.setdefault((x, y + 1), []).append((x + 1, y + 1))
        ar.setdefault((x + 1, y + 1), []).append((x, y + 1))
    feitas, out = set(), []

    def lados(p, q):
        (x0, y0), (x1, y1) = p, q
        return (m[min(y0, y1), x0 - 1], m[min(y0, y1), x0]) if x0 == x1 else (m[y0 - 1, min(x0, x1)], m[y0, min(x0, x1)])

    def segue(p, q):
        l = [p, q]
        feitas.add(frozenset((p, q)))
        while len(ar[l[-1]]) == 2 and l[-1] != l[0]:
            a = next(z for z in ar[l[-1]] if z != l[-2])
            if frozenset((l[-1], a)) in feitas:
                break
            feitas.add(frozenset((l[-1], a)))
            l.append(a)
        return (l,) + tuple(int(z) for z in lados(p, q))
    for nos in ([p for p in ar if len(ar[p]) != 2], list(ar)):  # primeiro as que começam em encontro ou na beira, depois os anéis
        for p in nos:
            for q in ar[p]:
                if frozenset((p, q)) not in feitas:
                    out.append(segue(p, q))
    return out


def alisa(p, voltas=6):
    """Tira a escada das células. As pontas ficam; anel fechado alisa por igual."""
    p = np.asarray(p, float)
    anel = len(p) > 3 and np.allclose(p[0], p[-1], rtol=0, atol=1e-3)
    for _ in range(voltas):
        if anel:
            q = p[:-1]
            q = (np.roll(q, 1, 0) + 2 * q + np.roll(q, -1, 0)) / 4
            p = np.r_[q, q[:1]]
        elif len(p) > 2:
            p = np.r_[p[:1], (p[:-2] + 2 * p[1:-1] + p[2:]) / 4, p[-1:]]
    return p


def ajusta(p, f, x0, y1, alcance=15.0, passo=1.5, braco=6.0):
    """Leva cada ponto da linha, na perpendicular, para onde a imagem mais muda de um lado para o outro, sem dar saltos (programação dinâmica).

    p: pontos em metros, a cada 5 m mais ou menos. f: medidas por pixel, com peso. As pontas ficam.
    """
    p = np.asarray(p, float)
    if len(p) < 5:
        return p
    anel = np.allclose(p[0], p[-1], rtol=0, atol=1e-3)
    t = np.gradient(p, axis=0)
    if anel:
        t[0] = t[-1] = p[1] - p[-2]
    n = np.c_[t[:, 1], -t[:, 0]] / np.maximum(np.hypot(*t.T), 1e-9)[:, None]
    o = np.arange(-alcance, alcance + .01, passo)

    def le(d):
        q = p[:, None] + n[:, None] * d[None, :, None]
        i = np.clip(((y1 - q[..., 1]) / MPP).astype(int), 0, f.shape[0] - 1)
        j = np.clip(((q[..., 0] - x0) / MPP).astype(int), 0, f.shape[1] - 1)
        return f[i, j]
    ganho = np.sqrt(((le(o + braco) - le(o - braco)) ** 2).sum(2))
    ganho = ganho / max(np.percentile(ganho, 90), 1e-6) - .25 * np.abs(o) / alcance
    k, c = len(o), np.abs(np.arange(len(o))[:, None] - np.arange(len(o))[None]).astype(float)
    c = np.where(c > 2, 9e9, .25 * c)
    s, vem = ganho[0].copy(), []
    if not anel:
        s[:] = -9e9
        s[k // 2] = 0
    for g in ganho[1:]:
        tudo = s[None] - c
        vem.append(tudo.argmax(1))
        s = tudo.max(1) + g
    i = k // 2 if not anel else int(s.argmax())
    cam = [i]
    for v in vem[::-1]:
        i = int(v[i])
        cam.append(i)
    q = p + n * o[cam[::-1]][:, None]
    if anel:
        q[0] = q[-1] = (q[0] + q[-1]) / 2
    else:
        q[0], q[-1] = p[0], p[-1]
    return alisa(q, 2)


def _quebras(p, tol):
    """Índices que ficam na simplificação de Douglas-Peucker."""
    fica, fila = {0, len(p) - 1}, [(0, len(p) - 1)]
    while fila:
        a, b = fila.pop()
        if b - a < 2:
            continue
        d, q = p[b] - p[a], p[a + 1:b] - p[a]
        n = np.hypot(*d)
        h = np.abs(d[0] * q[:, 1] - d[1] * q[:, 0]) / n if n > 1e-6 else np.hypot(*q.T)
        i = int(h.argmax())
        if h[i] > tol:
            fica.add(a + 1 + i)
            fila += [(a, a + 1 + i), (a + 1 + i, b)]
    return sorted(fica)


def retifica(p, tol=4.0, menor=60.0):
    """Trecho quase reto vira reta e o canto de talhão volta a ser canto. Limite sinuoso não muda; as pontas ficam."""
    p = np.asarray(p, float)
    if len(p) < 6:
        return p
    q = np.cumsum(np.r_[0, np.hypot(*np.diff(p, axis=0).T)])
    n = max(3, int(q[-1] / 4) + 1)
    s = np.linspace(0, q[-1], n)
    p = np.c_[np.interp(s, q, p[:, 0]), np.interp(s, q, p[:, 1])]  # um ponto a cada 4 m
    retas, k = [], _quebras(p, tol * 1.5)
    for a, b in zip(k, k[1:]):
        g = min(3, (b - a) // 6)
        z = p[a + g:b - g + 1]
        if s[b] - s[a] < menor or len(z) < 5:
            continue
        c = z.mean(0)
        d = np.linalg.svd(z - c, full_matrices=False)[2][0]
        d = d if d @ (z[-1] - z[0]) > 0 else -d
        if np.abs((z - c) @ [-d[1], d[0]]).max() <= tol:
            retas.append([a + g, b - g, c, d])
    if not retas:
        return p
    out, fim = [p[0]], 0
    for i, (a, b, c, d) in enumerate(retas):
        ini = c + d * ((p[a] - c) @ d)
        ant = retas[i - 1] if i else None
        canto = None
        if ant:
            x = ant[3][0] * d[1] - ant[3][1] * d[0]
            if abs(x) > .35 and s[a] - s[ant[1]] < 60:
                canto = ant[2] + ant[3] * (((c - ant[2])[0] * d[1] - (c - ant[2])[1] * d[0]) / x)
                if np.hypot(*(p[ant[1]:a + 1] - canto).T).min() > 20:
                    canto = None
        if canto is not None:
            out.append(canto)
        else:
            out += list(p[max(fim + 1, 1):a]) + [ini]
        out.append(c + d * ((p[b] - c) @ d))
        if i + 1 < len(retas):
            fim = b
            e = retas[i + 1]
            x = d[0] * e[3][1] - d[1] * e[3][0]
            if abs(x) > .35 and s[e[0]] - s[b] < 60:  # o próximo laço põe o canto; a ponta desta reta sai
                k2 = c + d * (((e[2] - c)[0] * e[3][1] - (e[2] - c)[1] * e[3][0]) / x)
                if np.hypot(*(p[b:e[0] + 1] - k2).T).min() <= 20:
                    out.pop()
        else:
            out += list(p[b + 1:-1])
    a, b, c, d = retas[-1]
    if s[-1] - s[b] < 20:  # a ponta é fixa: tira os pontos entre a reta e ela
        out = out[:len(out) - len(p[b + 1:-1])]
        out.pop()
    a = retas[0][0]
    if s[a] < 20:
        del out[1:1 + a]
    return np.array(out + [p[-1]])


def poligonos(m, gt, minimo):
    """Máscara -> [[anel externo, buracos...]], do maior para o menor, em coordenadas do terreno. Junta mancha e buraco menores que minimo m²."""
    r = gdal.GetDriverByName("MEM").Create("", m.shape[1], m.shape[0], 1, gdal.GDT_Byte)
    r.SetGeoTransform(gt)
    b = r.GetRasterBand(1)
    b.WriteArray(m.astype(np.uint8))
    gdal.SieveFilter(b, None, b, max(2, int(minimo / abs(gt[1] * gt[5]))), 4)
    v = ogr.GetDriverByName("MEM" if ogr.GetDriverByName("Memory") is None else "Memory").CreateDataSource("p")
    l = v.CreateLayer("p", None, ogr.wkbPolygon)
    l.CreateField(ogr.FieldDefn("v", ogr.OFTInteger))
    gdal.Polygonize(b, b, l, 0, [])
    out = []
    for f in l:
        g = f.GetGeometryRef()
        out.append((g.GetArea(), [[(p[0], p[1]) for p in g.GetGeometryRef(k).GetPoints()] for k in range(g.GetGeometryCount())]))
    return [x[1] for x in sorted(out, key=lambda x: -x[0])]


def retangular(m):
    """0 a 1: quanto a mancha preenche o menor retângulo inclinado que a contém. Talhão de lavoura fica perto de 1."""
    y, x = np.nonzero(m)
    if len(x) < 4:
        return 0.0
    melhor = 9e9
    for a in range(0, 90, 5):
        c, s = math.cos(math.radians(a)), math.sin(math.radians(a))
        u, v = x * c + y * s, y * c - x * s
        melhor = min(melhor, (np.ptp(u) + 1) * (np.ptp(v) + 1))
    return float(min(1.0, len(x) / melhor))
