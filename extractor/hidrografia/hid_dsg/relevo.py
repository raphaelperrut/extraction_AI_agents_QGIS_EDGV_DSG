# -*- coding: utf-8 -*-
"""Relevo: leitura do MDT, escoamento, vales e curvas de nível (GDAL e numpy)."""
import heapq
import math

import numpy as np
from osgeo import gdal, ogr, osr

gdal.UseExceptions()
VIZ = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))
CENTIMETRO = {"centimeters", "centimetres", "centimeter", "centimetre", "cm"}


def unidade(ds):
    """Fator para metros. O FathomDEM vem em centímetros e diz isso só nos metadados."""
    b = ds.GetRasterBand(1)
    u = (ds.GetMetadataItem("VERTICAL_UNITS") or b.GetUnitType() or "").strip().lower()
    f = 0.01 if u in CENTIMETRO else 0.3048 if u in ("ft", "feet", "foot") else 1.0
    return f * (b.GetScale() or 1.0), (b.GetOffset() or 0.0), u or "não informada (tratada como metro)"


def ler(caminhos, saida, crs, caixa, celula):
    """Junta os arquivos, recorta e leva para UTM. Devolve metadados; o resultado, em metros, fica em 'saida'."""
    partes, info = [], []
    s = osr.SpatialReference()
    s.SetFromUserInput(crs)
    for k, c in enumerate(caminhos):
        ds = gdal.Open(c)
        f, o, u = unidade(ds)
        info.append(dict(arquivo=c, unidade=u, datum_vertical=ds.GetMetadataItem("VERTICAL_DATUM"), camada=ds.GetMetadataItem("LAYERID"),
                         celula=round(abs(ds.GetGeoTransform()[1]), 7)))
        w = gdal.Warp("", ds, format="MEM", dstSRS=s.ExportToWkt(), outputBounds=caixa, xRes=celula, yRes=celula, resampleAlg="cubicspline",
                      outputType=gdal.GDT_Float32, dstNodata=-99999.0)
        z = w.GetRasterBand(1).ReadAsArray()
        z = np.where(z <= -9999 / f if f < 1 else z <= -9999, np.nan, z * f + o)
        partes.append(z)
        gt = w.GetGeoTransform()
    z = partes[0]
    for p in partes[1:]:
        z = np.where(np.isnan(z), p, z)
    vazio = float(np.isnan(z).mean())
    grava(saida, z, gt, s.ExportToWkt())
    return dict(arquivos=info, sem_dado=round(vazio, 4), minimo=round(float(np.nanmin(z)), 1) if vazio < 1 else None,
                maximo=round(float(np.nanmax(z)), 1) if vazio < 1 else None)


def grava(arq, z, gt, wkt):
    d = gdal.GetDriverByName("GTiff").Create(arq, z.shape[1], z.shape[0], 1, gdal.GDT_Float32, ["COMPRESS=DEFLATE"])
    d.SetGeoTransform(gt)
    d.SetProjection(wkt)
    b = d.GetRasterBand(1)
    b.SetNoDataValue(-99999.0)
    b.WriteArray(np.where(np.isnan(z), -99999.0, z).astype(np.float32))
    b.SetUnitType("m")
    d = None


class Grade:
    """MDT em UTM, em metros, com amostragem."""

    def __init__(self, arq):
        d = gdal.Open(arq)
        self.z = d.GetRasterBand(1).ReadAsArray().astype(np.float64)
        self.z[self.z <= -9999] = np.nan
        self.gt, self.wkt = d.GetGeoTransform(), d.GetProjection()
        self.cel = self.gt[1]

    def lc(self, p):
        return int((self.gt[3] - p[1]) // self.cel), int((p[0] - self.gt[0]) // self.cel)

    def xy(self, l, c):
        return (self.gt[0] + (c + .5) * self.cel, self.gt[3] - (l + .5) * self.cel)

    def cota(self, pts):
        """Bilinear em vários pontos."""
        p = np.asarray(pts, float).reshape(-1, 2)
        x = np.clip((p[:, 0] - self.gt[0]) / self.cel - .5, 0, self.z.shape[1] - 1.001)
        y = np.clip((self.gt[3] - p[:, 1]) / self.cel - .5, 0, self.z.shape[0] - 1.001)
        c, l = x.astype(int), y.astype(int)
        u, v = x - c, y - l
        z = self.z
        return (z[l, c] * (1 - u) + z[l, c + 1] * u) * (1 - v) + (z[l + 1, c] * (1 - u) + z[l + 1, c + 1] * u) * v

    def sombra(self, x, y, lado, px, exagero=4.0):
        """Relevo sombreado com cor por altitude, em uint8, para o quadro pedido."""
        n = 400
        g = np.linspace(-.5 + .5 / n, .5 - .5 / n, n) * lado
        X, Y = np.meshgrid(x + g, y - g)
        z = self.cota(np.stack([X.ravel(), Y.ravel()], 1)).reshape(n, n)
        gy, gx = np.gradient(z, lado / n)
        s = np.clip(0.55 + (gx * 0.7 - gy * 0.7) * exagero, 0.1, 1.0)
        t = (z - np.nanmin(z)) / max(1.0, float(np.nanmax(z) - np.nanmin(z)))
        cor = np.stack([90 + 150 * t, 140 + 70 * t, 90 + 100 * t], 2) * s[:, :, None]
        m = np.nan_to_num(cor).clip(0, 255).astype(np.uint8)
        i = np.arange(px) * n // px
        return m[i][:, i]


def escoamento(z):
    """Preenche depressões (priority-flood com gradiente mínimo) e devolve (z preenchido, receptor, células a montante)."""
    H, W = z.shape
    f = np.where(np.isnan(z), np.inf, z).ravel().tolist()
    feito = bytearray(H * W)
    rec = [-1] * (H * W)
    fila, ordem = [], []
    for c in range(W):
        for l in (0, H - 1):
            fila.append((f[l * W + c], l * W + c))
    for l in range(1, H - 1):
        for c in (0, W - 1):
            fila.append((f[l * W + c], l * W + c))
    for _, i in fila:
        feito[i] = 1
    heapq.heapify(fila)
    desl = [(dl * W + dc, math.hypot(dl, dc)) for dl, dc in VIZ]
    while fila:
        h, i = heapq.heappop(fila)
        ordem.append(i)
        c = i % W
        l = i // W
        # receptor: descida mais forte entre os vizinhos já fechados
        for (d, _), (dl, dc) in zip(desl, VIZ):
            if 0 <= l + dl < H and 0 <= c + dc < W:
                j = i + d
                if not feito[j]:
                    feito[j] = 1
                    if f[j] <= h:
                        f[j] = h + 1e-4
                    heapq.heappush(fila, (f[j], j))
    F = np.array(f).reshape(H, W)
    melhor, R = np.zeros((H, W)), np.full((H, W), -1, np.int64)
    I = np.arange(H * W).reshape(H, W)
    P = np.pad(F, 1, constant_values=np.inf)
    Q = np.pad(I, 1, constant_values=-1)
    for (dl, dc), (_, dist) in zip(VIZ, desl):
        with np.errstate(invalid="ignore"):
            q = (F - P[1 + dl:1 + dl + H, 1 + dc:1 + dc + W]) / dist
        m = np.nan_to_num(q, nan=-1.0, posinf=-1.0, neginf=-1.0) > melhor
        melhor = np.where(m, q, melhor)
        R = np.where(m, Q[1 + dl:1 + dl + H, 1 + dc:1 + dc + W], R)
    rec = R.ravel().tolist()
    ac = [1] * (H * W)
    for i in reversed(ordem):
        if rec[i] >= 0:
            ac[rec[i]] += ac[i]
    return F, R, np.array(ac).reshape(H, W)


def cadeias(rec, ac, minimo):
    """Cursos do mais longo para os afluentes: [dict(cel=[índices, de montante para jusante], pai, n)].

    'pai' é o curso em que deságua e 'n' a contribuição, em células, na foz.
    """
    A, R = ac.ravel(), rec.ravel()
    canal = np.flatnonzero(A >= minimo)
    dentro = set(canal.tolist())
    doa = {}
    for i in canal.tolist():
        if R[i] >= 0:
            doa.setdefault(int(R[i]), []).append(i)
    pilha = sorted((i for i in dentro if int(R[i]) not in dentro), key=lambda i: -A[i])
    pilha = [(i, None) for i in pilha]
    out = []
    while pilha:
        foz, pai = pilha.pop(0)
        cel, i = [foz], foz
        eu = len(out)
        while doa.get(i):
            l = sorted(doa[i], key=lambda k: -A[k])
            pilha += [(k, eu) for k in l[1:]]
            i = l[0]
            cel.append(i)
        if pai is not None:
            cel.insert(0, int(R[foz]))
        out.append(dict(cel=cel[::-1], pai=pai, n=int(A[foz])))
    return out


def condicionar(g, linhas, massas=(), raio=80.0, corte=0.5):
    """MDT coerente com a hidrografia: o fundo do vale vai para baixo da linha e nunca sobe para jusante.

    linhas: [pontos, de montante para jusante]. massas: [(máscara booleana, tem_fluxo)]. Só mexe até 'raio' metros da linha
    (e dentro das massas d'água). Serve para traçar curvas; a conferência de coerência usa o MDT original.
    """
    z, H, W = g.z.copy(), *g.z.shape
    d2, zl, orig = np.full((H, W), np.inf), np.zeros((H, W)), np.zeros((H, W))
    k = int(raio // g.cel) + 1
    for p in linhas:
        q = np.asarray(p, float)
        s = np.r_[0, np.cumsum(np.hypot(*np.diff(q, axis=0).T))]
        t = np.arange(0, s[-1] + g.cel / 2, g.cel / 2)
        x, y = np.interp(t, s, q[:, 0]), np.interp(t, s, q[:, 1])
        c = g.cota(np.stack([x, y], 1))
        if np.isnan(c).any():
            continue
        alvo = (np.minimum.accumulate(c) + np.maximum.accumulate(c[::-1])[::-1]) / 2 if len(c) > 1 else c
        alvo = np.minimum.accumulate(alvo)
        for a, b, v, o in zip(x, y, alvo, c):
            l0, c0 = g.lc((a, b))
            l1, l2, c1, c2 = max(0, l0 - k), min(H, l0 + k + 1), max(0, c0 - k), min(W, c0 + k + 1)
            if l1 >= l2 or c1 >= c2:
                continue
            Y = g.gt[3] - (np.arange(l1, l2) + .5) * g.cel - b
            X = g.gt[0] + (np.arange(c1, c2) + .5) * g.cel - a
            e = Y[:, None] ** 2 + X[None, :] ** 2
            J = d2[l1:l2, c1:c2]
            m = e < J
            J[m] = e[m]
            zl[l1:l2, c1:c2][m] = v
            orig[l1:l2, c1:c2][m] = o
    d = np.sqrt(d2)
    m = d <= raio
    w = np.clip(1 - d / raio, 0, 1)
    novo = z + w * (zl - orig - corte)
    piso = zl - corte + 0.02 * np.minimum(d, raio)          # perto da linha nada fica abaixo dela
    z = np.where(m, np.maximum(novo, piso), z)
    cunha = zl + 0.25 * d                                    # a linha é o ponto mais baixo da seção
    z = np.where(d <= 1.5 * g.cel, np.minimum(z, cunha), z)
    for masc, fluxo in massas:
        if not masc.any():
            continue
        if fluxo and (np.isfinite(d2) & masc).any():
            z = np.where(masc & np.isfinite(d2), np.minimum(z, zl), z)
        else:
            z = np.where(masc, float(np.nanpercentile(g.z[masc], 20)), z)
    return z


def suaviza(z, n=1):
    for _ in range(n):
        p = np.pad(z, 1, mode="edge")
        z = (p[:-2, 1:-1] + p[2:, 1:-1] + p[1:-1, :-2] + p[1:-1, 2:] + 4 * p[1:-1, 1:-1]) / 8
    return z


def curvas(g, z, equidistancia):
    """[(cota, pontos)] com a linha já alisada."""
    s = osr.SpatialReference()
    s.ImportFromWkt(g.wkt)
    r = gdal.GetDriverByName("MEM").Create("", z.shape[1], z.shape[0], 1, gdal.GDT_Float32)
    r.SetGeoTransform(g.gt)
    r.SetProjection(g.wkt)
    b = r.GetRasterBand(1)
    b.SetNoDataValue(-99999.0)
    # cota exatamente igual ao nível faz curva degenerada: desloca 1 mm
    q = np.where(np.isnan(z), -99999.0, z)
    b.WriteArray(np.where(np.abs(q / equidistancia - np.round(q / equidistancia)) < 1e-4, q + 1e-3 * equidistancia, q).astype(np.float32))
    v = ogr.GetDriverByName("MEM" if ogr.GetDriverByName("Memory") is None else "Memory").CreateDataSource("c")
    l = v.CreateLayer("c", s, ogr.wkbLineString)
    l.CreateField(ogr.FieldDefn("id", ogr.OFTInteger))
    l.CreateField(ogr.FieldDefn("cota", ogr.OFTReal))
    gdal.ContourGenerate(b, equidistancia, 0, [], 1, -99999.0, l, 0, 1)
    return [(int(round(f.GetField("cota"))), [(p[0], p[1]) for p in f.GetGeometryRef().GetPoints()]) for f in l]


def alisa(p, n=2):
    """Corta cantos (Chaikin). Extremos fixos; anel continua fechado."""
    p = [tuple(q) for q in p]
    anel = len(p) > 3 and math.dist(p[0], p[-1]) < 1e-6
    for _ in range(n):
        o = [] if anel else [p[0]]
        for a, b in zip(p, p[1:]):
            o += [(a[0] * .75 + b[0] * .25, a[1] * .75 + b[1] * .25), (a[0] * .25 + b[0] * .75, a[1] * .25 + b[1] * .75)]
        o.append(o[0] if anel else p[-1])
        p = o
    return p
