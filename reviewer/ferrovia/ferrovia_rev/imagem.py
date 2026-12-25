# -*- coding: utf-8 -*-
"""Imagem: quadros, faixa ao longo da linha e desenho das vistas. Mesmo código do agente executor."""
import collections
import concurrent.futures
import math
import time
import urllib.error
import urllib.parse
import urllib.request

import numpy as np
from qgis.core import (
    QgsCoordinateReferenceSystem, QgsMapRendererParallelJob, QgsMapSettings, QgsPointXY, QgsProject, QgsRectangle)
from qgis.PyQt.QtCore import QPointF, QRectF, QSize, Qt
from qgis.PyQt.QtGui import QColor, QFont, QImage, QPainter, QPen, QPolygonF, QTransform

from .checagens import comprimento, ponto_em

_QUADROS = {}  # quadros da imagem já baixados nesta sessão do QGIS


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
            if branco < 0.02:  # quadro da imagem que não chegou pela rede fica branco: tenta de novo
                break
            time.sleep(0.4 * (tentativa + 1))
        else:
            self.imagem_incompleta = True
        return q

    def ver_faixa(self, ids=None, pagina=1, meia=12.0, metros=150.0, px_por_m=8, linhas=6):
        """Imagem esticada ao longo da linha: o eixo desenhado é sempre o meio da faixa (pontos amarelos).

        Se a linha está certa, os trilhos correm no meio. Cada fileira cobre 150 m (24 m de largura); os números em cima são os metros desde o
        começo da linha. Se os trilhos saem do meio, leia no PNG o pixel (x, y) deles e chame medir_desvio(). Em desvio e pátio,
        confira se o eixo está em cima de uma linha de verdade. Linha muito fora do lugar: meia=24, metros=300, px_por_m=4.
        """
        qs = []
        ids = [ids] if isinstance(ids, int) else ids
        if ids and any(e not in self.vias for e in ids):
            return dict(erro=f"Estas linhas não existem: {[e for e in ids if e not in self.vias]}.")
        for e in ids or self._na_area():
            L = comprimento(self.vias[e]["pts"])
            qs += [(e, s0, min(L, s0 + metros)) for s0 in np.arange(0, L - 1, metros).tolist()]
        lote = qs[(pagina - 1) * linhas: pagina * linhas]
        paginas = math.ceil(len(qs) / linhas)
        if not lote:
            return dict(erro="Página vazia.", paginas=paginas)
        W, H, topo = int(metros * px_por_m), int(2 * meia * px_por_m), 18
        im = self._camada(self.est["imagem"])
        tot = QImage(W, (H + topo) * len(lote), QImage.Format.Format_RGB32)
        tot.fill(QColor("black"))
        P = QPainter(tot)
        P.setFont(QFont("Arial", 9, QFont.Weight.Bold))
        guarda = []
        for i, (e, s0, s1) in enumerate(lote):
            pts, y0 = self.vias[e]["pts"], i * (H + topo)
            n = max(2, int((s1 - s0) * px_por_m))
            eixo = [ponto_em(pts, s0 + (k + .5) / px_por_m) for k in range(n)]
            c = np.array([q for q, _ in eixo])
            d = np.gradient(np.array([ponto_em(pts, max(0, min(comprimento(pts), s0 + (k + .5) / px_por_m)))[0] for k in range(-20, n + 20)]), axis=0)
            nucleo = np.ones(17) / 17
            d = np.stack([np.convolve(d[:, j], nucleo, "same") for j in (0, 1)], 1)[20:-20]
            d /= np.maximum(np.hypot(*d.T), 1e-9)[:, None]
            t = (np.arange(H) + .5) / px_por_m - meia
            X = c[:, 0][None] + t[:, None] * d[:, 1][None]
            Y = c[:, 1][None] - t[:, None] * d[:, 0][None]
            cx, cy = (X.min() + X.max()) / 2, (Y.min() + Y.max()) / 2
            lado = max(X.max() - X.min(), Y.max() - Y.min()) + 4
            px = min(2400, int(lado * px_por_m))
            q = self._render(cx, cy, lado, px, [im])
            a = np.frombuffer(q.constBits().asstring(q.sizeInBytes()), dtype=np.uint32).reshape(px, px)
            u = ((X - cx + lado / 2) * px / lado).astype(int).clip(0, px - 1)
            v = ((cy + lado / 2 - Y) * px / lado).astype(int).clip(0, px - 1)
            b = np.ascontiguousarray(a[v, u])
            P.drawImage(0, y0 + topo, QImage(b.tobytes(), n, H, n * 4, QImage.Format.Format_RGB32))
            P.setPen(QColor("#ffe600"))
            for m in range(0, int(s1 - s0) + 1, 10):
                P.drawPoint(QPointF(m * px_por_m, y0 + topo + H / 2))
            for m in range(0, int(s1 - s0) + 1, 50):
                P.drawText(QPointF(m * px_por_m + 2, y0 + 13), f"{e}@{s0 + m:.0f}" if m == 0 else f"{s0 + m:.0f}")
                P.drawLine(m * px_por_m, y0 + 14, m * px_por_m, y0 + topo)
            guarda.append([e, s0, s1, y0 + topo, H, px_por_m, meia])
        P.end()
        nome = f"faixa_{pagina}"
        png = self._arq(nome + ".png")
        tot.save(png)
        self.est.setdefault("faixas", {})[nome] = guarda
        self._guardar()
        return dict(png=png, faixa=nome, paginas=paginas, fileiras=[f"{e}: {a:.0f} a {b:.0f} m" for e, a, b in lote])

    def medir_desvio(self, faixa, pontos):
        """pontos: [(x, y), ...] dos trilhos lidos no PNG de ver_faixa(). Mede a distância até o eixo do banco e, acima do limite, põe a flag."""
        lim, por = self.par["fora_do_trilho_m"]["valor"], collections.defaultdict(list)
        if faixa not in self.est.get("faixas", {}):
            return dict(erro=f"A faixa {faixa} não existe: desenhe com ver_faixa().")
        for x, y in pontos:
            for e, s0, s1, y0, H, esc, meia in self.est["faixas"][faixa]:
                if y0 <= y <= y0 + H:
                    por[e].append((s0 + x / esc, abs((y - y0) / esc - meia)))
        feitas = {}
        for e, l in por.items():
            s, d = max(l, key=lambda q: q[1])
            feitas[e] = round(d, 1)
            if d >= lim:
                self.apontar(f"Linha fora dos trilhos: cerca de {d:.0f} m de desvio na imagem", ponto=ponto_em(self.vias[e]["pts"], s)[0], vias=[e], cod="I01")
        return dict(desvio_maximo_m=feitas, limite_m=lim, flags=sum(d >= lim for d in feitas.values()))

    def _desenha(self, P, centro, lado, px, ox=0.0, oy=0.0, ids=True, alvo=None, so=None):
        """Linhas (com o fid; rosa: não construída ou abandonada, azul: dupla ou múltipla) e, em vermelho, o apontamento alvo, dentro de um quadro."""
        esc, meia = px / lado, lado / 2
        dentro = []

        def tela(p):
            return QPointF(ox + (p[0] - centro[0] + meia) * esc, oy + (centro[1] + meia - p[1]) * esc)
        P.save()
        P.setClipRect(QRectF(ox, oy, px, px))
        vis = []
        for f, v in self.vias.items():
            p = v["pts"]
            if max(q[0] for q in p) < centro[0] - meia or min(q[0] for q in p) > centro[0] + meia or \
                    max(q[1] for q in p) < centro[1] - meia or min(q[1] for q in p) > centro[1] + meia:
                continue
            a = v["at"]
            P.setPen(QPen(QColor("#ff2fd0" if a.get("situacao_fisica") != 3 else "#00e5ff" if a.get("nr_linhas") in (2, 3) else "#ffe600"), 2))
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
