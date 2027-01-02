# -*- coding: utf-8 -*-
"""Imagem: quadros, desenho das vistas e medida do desvio. Mesmo código do agente executor."""
import collections
import concurrent.futures
import math
import time
import urllib.error
import urllib.parse
import urllib.request

import numpy as np
from qgis.core import (
    QgsCoordinateReferenceSystem, QgsFeature, QgsGeometry, QgsMapRendererParallelJob, QgsMapSettings, QgsPointXY, QgsProject,
    QgsRectangle, QgsVectorLayer)
from qgis.PyQt.QtCore import QPointF, QRectF, QSize, Qt
from qgis.PyQt.QtGui import QColor, QFont, QImage, QPainter, QPen, QPolygonF, QTransform

from .checagens import comprimento, ponto_em, recorta

_QUADROS = {}  # quadros da imagem já baixados nesta sessão do QGIS

CORES = {"O": "#ffffff", "D": "#ff8c00", "M": "#7cfc00", "I": "#b388ff", "T": "#40c4ff", "P": "#40c4ff", "H": "#2979ff"}


def _baixa_quadro(url):
    if url in _QUADROS:
        return _QUADROS[url]
    for k in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 QGIS"}), timeout=15) as r:
                b = r.read()
            if len(_QUADROS) > 6000:
                _QUADROS.clear()
            _QUADROS[url] = b
            return b
        except urllib.error.HTTPError as x:
            if x.code in (403, 404):
                return None
        except OSError:
            pass
        time.sleep(0.3 * 2 ** k)
    return None


def _texto(P, x, y, w, h, t, cor="white", fundo=170):
    P.fillRect(QRectF(x, y, w, h), QColor(0, 0, 0, fundo))
    P.setPen(QColor(cor))
    P.drawText(QRectF(x + 3, y, w - 3, h), int(Qt.AlignmentFlag.AlignVCenter), t)


class Imagem:
    """Parte visual do revisor (herdada por Revisor)."""

    def _quadros(self, im, x, y, lado, px):
        """Monta a vista com os quadros de uma camada XYZ (Google e afins), baixados aqui mesmo.

        O desenho do QGIS chamado por fora da tela deixa quadros em branco quando a rede engasga. Devolve None
        quando a camada não é XYZ ou falta quadro; aí o QGIS desenha.
        """
        q = dict(urllib.parse.parse_qsl(im.source()))
        if q.get("type") != "xyz" or "{x}" not in q.get("url", ""):
            return None
        t = self._tr(self.est["crs"], "EPSG:3857")
        cantos = [t.transform(QgsPointXY(x + i * lado / 2, y + j * lado / 2)) for i, j in ((-1, -1), (1, -1), (-1, 1), (1, 1))]
        x0, x1 = min(c.x() for c in cantos), max(c.x() for c in cantos)
        y0, y1 = min(c.y() for c in cantos), max(c.y() for c in cantos)
        mundo = 20037508.342789244
        z = max(int(q.get("zmin", 0)), min(int(q.get("zmax", 19)), math.ceil(math.log2(2 * mundo / 256 / ((x1 - x0) / px)) - 0.3)))
        d = 2 * mundo / 2 ** z
        lista = [(i, j) for i in range(int((x0 + mundo) // d), int((x1 + mundo) // d) + 1)
                 for j in range(int((mundo - y1) // d), int((mundo - y0) // d) + 1)]
        if len(lista) > 400:
            return None
        url = q["url"]
        urls = [url.replace("{x}", str(i)).replace("{y}", str(j)).replace("{-y}", str(2 ** z - 1 - j)).replace("{z}", str(z)) for i, j in lista]
        with concurrent.futures.ThreadPoolExecutor(8) as ex:
            dados = list(ex.map(_baixa_quadro, urls))
        if any(b is None for b in dados):
            return None
        volta = self._tr("EPSG:3857", self.est["crs"])

        def tela(a, b):
            c = volta.transform(QgsPointXY(a, b))
            return QPointF((c.x() - x + lado / 2) * px / lado, (y + lado / 2 - c.y()) * px / lado)
        tot = QImage(px, px, QImage.Format.Format_RGB32)
        tot.fill(QColor("white"))
        P = QPainter(tot)
        P.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        for (i, j), b in zip(lista, dados):
            g = QImage.fromData(b)
            if g.isNull():
                P.end()
                return None
            o, a, c = tela(i * d - mundo, mundo - j * d), tela((i + 1) * d - mundo, mundo - j * d), tela(i * d - mundo, mundo - (j + 1) * d)
            w, h = g.width(), g.height()
            P.setTransform(QTransform((a.x() - o.x()) / w, (a.y() - o.y()) / w, (c.x() - o.x()) / h, (c.y() - o.y()) / h, o.x(), o.y()))
            P.drawImage(QRectF(-0.5, -0.5, w + 1, h + 1), g, QRectF(0, 0, w, h))
        P.end()
        return tot

    def _render(self, x, y, lado, px, camadas):
        if len(camadas) == 1:
            q = self._quadros(camadas[0], x, y, lado, px)
            if q is not None:
                return q
        ms = QgsMapSettings()
        ms.setDestinationCrs(QgsCoordinateReferenceSystem(self.est["crs"]))
        ms.setLayers(camadas)
        ms.setOutputSize(QSize(px, px))
        ms.setExtent(QgsRectangle(x - lado / 2, y - lado / 2, x + lado / 2, y + lado / 2))
        ms.setBackgroundColor(QColor("white"))
        ms.setTransformContext(QgsProject.instance().transformContext())
        for tentativa in range(2):
            job = QgsMapRendererParallelJob(ms)
            job.start()
            job.waitForFinished()
            q = job.renderedImage().convertToFormat(QImage.Format.Format_RGB32)
            t = np.frombuffer(q.constBits().asstring(q.sizeInBytes()), dtype=np.uint32)[::7] & 0xFFFFFF
            branco = float((t == 0xFFFFFF).mean())
            if branco < 0.02 or all(c.providerType() != "wms" for c in camadas):  # quadro que não chegou pela rede fica branco: tenta de novo
                break
            time.sleep(0.4 * (tentativa + 1))
        else:
            self.imagem_incompleta = True
        return q

    def _leitor(self, T=600.0):
        """Devolve le(x, y) -> (brilho do vermelho de 0 a 1, verdor) para vetores de pontos, lendo a imagem em quadros só onde é preciso."""
        im, quadros = self._imagem(), {}

        def quadro(x, y, lado, px):
            q = self._render(x, y, lado, px, [im])
            a = np.frombuffer(q.constBits().asstring(q.sizeInBytes()), np.uint8).reshape(px, q.bytesPerLine() // 4, 4)[:, :px, :3].astype(np.float32)
            return a[:, :, 2], a[:, :, 1]
        b = self._area().boundingBox()
        lo, hi = np.percentile(quadro(b.center().x(), b.center().y(), max(b.width(), b.height()), 800)[0], (2, 98))

        def le(x, y):
            z, w = np.zeros(x.shape), np.zeros(x.shape)
            i, j = np.floor(x / T).astype(int), np.floor(y / T).astype(int)
            for a, c in set(zip(i.ravel().tolist(), j.ravel().tolist())):
                if (a, c) not in quadros:
                    quadros[a, c] = quadro((a + .5) * T, (c + .5) * T, T, 300)   # 2 m por pixel
                r, g = quadros[a, c]
                m = (i == a) & (j == c)
                k, n = np.clip(((x[m] - a * T) / 2).astype(int), 0, 299), np.clip(299 - ((y[m] - c * T) / 2).astype(int), 0, 299)
                z[m], w[m] = np.clip((r[n, k] - lo) / max(hi - lo, 1), 0, 1), (g[n, k] - r[n, k]) / (g[n, k] + r[n, k] + 1)
            return z, w
        return le

    def _perfis(self, ids=None, alcance=14.0, mpp=0.3):
        """Mede, na imagem, onde a faixa de rolamento está em relação à linha (perfil transversal).

        Processamento de imagem simples (médias ao longo da via), sem aprendizado de máquina.
        """
        im = self._imagem()
        ids = [e for e in (ids or self.vias) if e in self.vias]
        trechos = []
        for e in ids:
            if self.vias[e]["at"].get("canteiro_divisorio") == 1:
                continue  # canteiro arborizado engana o perfil; essas acompanham as vizinhas
            p = self.vias[e]["pts"]
            L = comprimento(p)
            n = max(1, int(L // 60))
            for k in range(n):
                s0, s1 = L * k / n + min(12, L * 0.15), L * (k + 1) / n - min(12, L * 0.15)
                if s1 - s0 >= 20:
                    trechos.append((e, recorta(p, s0, s1)))
        if not trechos:
            return []
        T = 280.0
        blocos = collections.defaultdict(list)
        for e, t in trechos:
            c = ponto_em(t, comprimento(t) / 2)[0]
            blocos[(int(c[0] // T), int(c[1] // T))].append((e, t, c))
        out = []
        folga = 60.0
        px = int((T + 2 * folga) / mpp)
        for (bx, by), l in blocos.items():
            cx, cy = (bx + .5) * T, (by + .5) * T
            q = self._render(cx, cy, T + 2 * folga, px, [im])
            b = q.constBits()
            b.setsize(q.sizeInBytes())
            img = np.frombuffer(bytes(b), np.uint8).reshape(px, q.bytesPerLine() // 4, 4)[:, :px, :3].astype(np.float32)
            claro = img.mean(2)
            sat = img.max(2) - img.min(2)
            verde = img[:, :, 1] - (img[:, :, 0] + img[:, :, 2]) / 2
            offs = np.arange(-alcance - 10, alcance + 10.01, 0.5)
            for e, t, c in l:
                L = comprimento(t)
                m = max(8, int(L / 1.5))
                am = [ponto_em(t, L * k / (m - 1)) for k in range(m)]
                P0 = np.array([a[0] for a in am])
                an = np.array([a[1] for a in am])
                nx, ny = -np.sin(an), np.cos(an)
                X = P0[:, 0:1] + nx[:, None] * offs
                Y = P0[:, 1:2] + ny[:, None] * offs
                u = np.round((X - cx) / mpp + px / 2).astype(int)
                v = np.round((cy - Y) / mpp + px / 2).astype(int)
                if u.min() < 0 or v.min() < 0 or u.max() >= px or v.max() >= px:
                    continue
                C, S, V = claro[v, u], sat[v, u], verde[v, u]
                # rolamento: pouca cor, pouca variação ao longo da via; margem: o contrário
                media = np.median(C, 0)
                a = self.vias[e]["at"]
                if a.get("revestimento") in (1, 2) or a.get("tipo") in (3, 6):  # terra tem cor: o que a separa é ser mais clara que a margem e sem verde
                    S = np.maximum(0, np.percentile(media, 90) - C) * 0.8
                custo = np.median(S, 0) / 25 + np.clip(np.median(V, 0), 0, 40) / 12 + np.percentile(np.abs(C - media), 60, axis=0) / 22
                borda = np.abs(np.gradient(media)) / 12
                larguras = (7, 9, 11, 14)
                melhor = None
                for w in larguras:
                    for o in np.arange(-alcance, alcance + .01, 0.5):
                        d = np.abs(offs - o)
                        dentro, fora = d <= w / 2 - 0.5, (d > w / 2 + 0.5) & (d <= w / 2 + 5)
                        if fora.sum() < 6 or offs[0] > o - w / 2 - 3 or offs[-1] < o + w / 2 + 3:
                            continue
                        b1 = borda[np.abs(offs - (o - w / 2)) <= 1].max()
                        b2 = borda[np.abs(offs - (o + w / 2)) <= 1].max()
                        nota = custo[fora].mean() - custo[dentro].mean() + 0.5 * min(b1, b2) - 0.012 * abs(o)
                        if melhor is None or nota > melhor[0]:
                            melhor = (float(nota), float(o), w)
                if melhor:
                    i = m // 2
                    out.append((e, float(P0[i, 0]), float(P0[i, 1]), float(nx[i]), float(ny[i]), melhor[1], melhor[0], melhor[2]))
        return out

    def _memoria(self, nome, geom, crs, campos, feicoes, cor, larg):
        p = QgsProject.instance()
        velhas = p.mapLayersByName(nome)
        if velhas:
            c = velhas[0]
            c.dataProvider().truncate()
        else:
            c = QgsVectorLayer(f"{geom}?crs={crs}&" + "&".join(f"field={x}:string" for x in campos), nome, "memory")
            c.setCustomProperty("skipMemoryLayersCheck", 1)
            s = c.renderer().symbol()
            s.setColor(QColor(cor))
            s.setSize(larg) if geom == "Point" else s.setWidth(larg)
            p.addMapLayer(c)
        fs = []
        for g, at in feicoes:
            f = QgsFeature(c.fields())
            f.setGeometry(g)
            f.setAttributes([None if v is None else str(v) for v in at])
            fs.append(f)
        c.dataProvider().addFeatures(fs)
        c.updateExtents()
        c.triggerRepaint()
        return c

    def _desenha(self, P, centro, lado, px, ox=0.0, oy=0.0, ids=True, alvo=None, so=None):
        """Vias (com o fid) e, em vermelho, o apontamento alvo, dentro de um quadro."""
        esc, meia = px / lado, lado / 2
        dentro = []

        def tela(p):
            return QPointF(ox + (p[0] - centro[0] + meia) * esc, oy + (centro[1] + meia - p[1]) * esc)
        P.save()
        P.setClipRect(QRectF(ox, oy, px, px))
        vis = []
        for f, v in list(self.vias.items()) + list(self.outras.items()):
            p = v["pts"]
            if max(q[0] for q in p) < centro[0] - meia or min(q[0] for q in p) > centro[0] + meia or \
                    max(q[1] for q in p) < centro[1] - meia or min(q[1] for q in p) > centro[1] + meia:
                continue
            a = v["at"]
            if isinstance(f, str):   # demais transportes: traço grosso e tracejado, para não esconder a via
                P.setPen(QPen(QColor(CORES[f[0]]), 4, Qt.PenStyle.DashLine))
            else:
                P.setPen(QPen(QColor("#ff2fd0" if a.get("tipo") in (2, 4, 7) else "#00e5ff" if a.get("canteiro_divisorio") == 1 else "#ffe600"), 2))
            P.drawPolyline(QPolygonF([tela(q) for q in p]))
            P.setBrush(QColor("#ff8c00"))
            for q in (p[0], p[-1]):
                P.drawEllipse(tela(q), 2.5, 2.5)
            P.setBrush(Qt.BrushStyle.NoBrush)
            vis.append((f, p))
        if alvo:
            P.setPen(QPen(QColor("#ff0000"), 3, Qt.PenStyle.DashLine if alvo["tipo"] != "p" else Qt.PenStyle.SolidLine))
            if alvo["tipo"] == "p":
                P.drawEllipse(tela(alvo["geom"]), 14, 14)
            else:
                P.drawPolyline(QPolygonF([tela(q) for q in alvo["geom"]]))
        P.setFont(QFont("Arial", 10, QFont.Weight.Bold))
        for f, p in vis:
            L = comprimento(p)
            am = [ponto_em(p, L * k / 20)[0] for k in range(21)]
            am = [q for q in am if abs(q[0] - centro[0]) < meia * .94 and abs(q[1] - centro[1]) < meia * .94]
            if not am:
                continue
            dentro.append(f)
            if ids:
                t = tela(am[len(am) // 2])
                _texto(P, t.x() - 4 * len(str(f)) - 3, t.y() - 8, 8 * len(str(f)) + 8, 16, str(f))
        P.restore()
        return dentro
