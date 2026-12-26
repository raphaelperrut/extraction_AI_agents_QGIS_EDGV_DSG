# -*- coding: utf-8 -*-
"""Visão computacional sem aprendizado de máquina: onde há telhado e quintal, e onde há campo, mata, água ou terra lisa."""
import numpy as np
from osgeo import gdal, ogr

CELULA = 5.0  # metros por célula da grade de indício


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


def indicio(rgb, mpp):
    """0 a 1 por pixel: quina de telhado, isto é, contraste forte entre superfície clara e sem verde e a sombra ou o quintal ao lado.

    Copa de árvore também tem contraste, mas é verde e escura; pasto, terra e asfalto são lisos.
    """
    c = rgb.astype(np.float32)
    t = c.sum(2) + 1
    claro = t / 3
    verde = (2 * c[:, :, 1] - c[:, :, 0] - c[:, :, 2]) / t
    gy, gx = np.gradient(caixa_media(claro, 1))
    quina = np.clip((np.hypot(gx, gy) / mpp - 8) / 16, 0, 1)
    r = max(1, int(round(1.5 / mpp)))
    limpo = caixa_media((verde < 0.05) & (claro > 105), r)  # superfície clara e sem verde encostada na quina
    return quina * np.clip(limpo * 2, 0, 1)


def grade(rgb, mpp):
    """Indício médio em células de CELULA metros."""
    k = max(1, int(round(CELULA / mpp)))
    q = indicio(rgb, mpp)
    H, W = q.shape[0] // k, q.shape[1] // k
    return q[:H * k, :W * k].reshape(H, k, W, k).mean((1, 3))


def disco(r):
    y, x = np.mgrid[-r:r + 1, -r:r + 1]
    return y * y + x * x <= r * r


def dilata(m, r):
    """Dilatação por disco de raio r (células), pela distância de cada célula à máscara em cada linha."""
    if r < 1:
        return m.copy()
    H, W = m.shape
    p = np.zeros((H + 2 * r, W + 2 * r), bool)
    for dy in range(-r, r + 1):
        w = int((r * r - dy * dy) ** .5)
        s = np.cumsum(np.pad(m, ((0, 0), (w + 1, w))).astype(np.int32), axis=1)
        p[r + dy:r + dy + H, r:r + W] |= (s[:, 2 * w + 1:] - s[:, :-2 * w - 1]) > 0
    return p[r:r + H, r:r + W]


def fecha(m, r):
    """Fechamento: junta o que está a menos de 2r, sem engordar o contorno."""
    g = np.pad(m, r + 1, mode="edge")
    return (~dilata(~dilata(g, r), r))[r + 1:-r - 1, r + 1:-r - 1]


def abre(m, r):
    g = np.pad(m, r + 1, mode="edge")
    return dilata(~dilata(~g, r), r)[r + 1:-r - 1, r + 1:-r - 1]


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
