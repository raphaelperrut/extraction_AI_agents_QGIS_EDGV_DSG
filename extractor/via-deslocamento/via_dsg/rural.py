# -*- coding: utf-8 -*-
"""Escolha do método pela área e o método rural: o modelo marca pontos, o programa traça e traz do IBGE o que é oficial.

Método padrão: área urbana ou mista, urbano.py; área rural, este arquivo. Método completo: o modelo desenha em toda parte.
"""
import collections
import csv
import io
import json
import math
import os
import re
import time
import zipfile

import numpy as np
from osgeo import gdal
from qgis.core import (QgsBilinearRasterResampler, QgsGeometry, QgsPointXY, QgsProject, QgsRectangle)
from qgis.PyQt.QtCore import QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QColor, QFont, QImage, QPainter, QPen, QPolygonF

from . import atributos as A
from . import tracado as T
from .rede import _cruza, comprimento, ponto_em, projeta, recorta, simplifica

AGENTE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CENSO = "https://ftp.ibge.gov.br/Cadastro_Nacional_de_Enderecos_para_Fins_Estatisticos/Censo_Demografico_2022/"
QUADRICULA, DENSA, URBANA, MISTA = 500, 200, .25, .05      # metros; endereços por km²; fração densa a partir da qual a área é urbana ou mista
FERROVIA = "IBGE BC250 2025: ferrovia"
BC, FACES = "oficial: IBGE BC250 2025", "oficial: IBGE Faces de Logradouros 2022"
REVEST = {"Pavimentado": 3, "Revestimento primário (solto)": 2, "Leito natural": 1, "Calçado": 4}
NOME_T = {2: "estrada", 3: "caminho", 5: "rua"}
RUA = re.compile(r"^(Rua|Avenida|Travessa|Alameda|Praça|Viela|Beco|Largo|Ladeira)\b")
ZOOM, MEIO = 2.5, 500                                      # ampliação das figuras e lado máximo de cada uma, em pixels do traçado
SEDE = 150                                                 # m: endereço até aqui da ponta quer dizer que a via leva a uma sede


def fracao_densa(enderecos, b, km2):
    """Parte da área com mais de 200 endereços por km², em quadrículas de cerca de 500 m. enderecos e b em graus."""
    x0, y0, x1, y1 = b
    k = math.cos(math.radians((y0 + y1) / 2)) * 111320
    nx, ny = max(1, round((x1 - x0) * k / QUADRICULA)), max(1, round((y1 - y0) * 110600 / QUADRICULA))
    e = np.asarray(enderecos, float).reshape(-1, 2)
    h = np.histogram2d(e[:, 0], e[:, 1], bins=(nx, ny), range=((x0, x1), (y0, y1)))[0]
    return float((h > DENSA * km2 / (nx * ny)).mean())


def classe(fracao):
    return "urbana" if fracao >= URBANA else "mista" if fracao >= MISTA else "rural"


def _sem_laco(p, minimo=10):
    """Tira da linha o pedaço que volta e cruza por cima dela, e o vértice em bico."""
    i = 0
    while i < len(p) - 3:
        for j in range(len(p) - 2, i + 1, -1):
            c = _cruza(p[i], p[i + 1], p[j], p[j + 1])
            if c and not (i == 0 and j == len(p) - 2 and math.dist(p[0], p[-1]) < .01):
                x = (p[i][0] + (p[i + 1][0] - p[i][0]) * c[0], p[i][1] + (p[i + 1][1] - p[i][1]) * c[0])
                p = p[:i + 1] + [x] + p[j + 1:]
                break
        i += 1
    i = 1
    while i < len(p) - 1:
        a, b = (math.atan2(p[k][1] - p[i][1], p[k][0] - p[i][0]) for k in (i - 1, i + 1))
        if abs(math.degrees(math.atan2(math.sin(a - b), math.cos(a - b)))) < minimo + 2:
            p = p[:i] + p[i + 1:]
            i = max(1, i - 1)
        else:
            i += 1
    return p


class Rural:
    """Parte da classe Via que escolhe o método e faz a área rural."""

    # ======================================================== escolha do método
    def _teima(self, url, espera, vezes=4):
        """O servidor de arquivos do IBGE às vezes corta a conexão: tenta de novo antes de desistir."""
        for k in range(vezes):
            try:
                return self._busca(url, espera=espera)
            except RuntimeError:
                if k == vezes - 1:
                    raise
                time.sleep(2 * 2 ** k)

    def _censo(self, m, b):
        """Endereços do CNEFE 2022 do município, em graus, no retângulo b. Só os de coordenada própria (nível 1 e 2)."""
        uf, base = int(str(m)[:2]), CENSO + "Arquivos_CNEFE/CSV/Municipio/"

        def acha(url, padrao):
            x = re.search(r'href="(' + padrao + r')"', self._teima(url, 60).decode("utf-8", "replace"))
            if not x:
                raise RuntimeError(f"não achei {padrao} em {url}")
            return url + x.group(1)

        def baixa(r):
            z = zipfile.ZipFile(io.BytesIO(self._teima(acha(acha(base, rf"{uf}_[^\"/]+/"), rf"{m}_[^\"]+\.zip"), 300)))
            out = []
            with z.open(next(n for n in z.namelist() if n.lower().endswith(".csv"))) as f:
                for d in csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig", errors="replace"), delimiter=";"):
                    try:
                        x, y = float(d["LONGITUDE"].replace(",", ".")), float(d["LATITUDE"].replace(",", "."))
                    except (ValueError, KeyError, AttributeError):
                        continue
                    if d.get("NV_GEO_COORD") in ("1", "2") and r.xMinimum() <= x <= r.xMaximum() and r.yMinimum() <= y <= r.yMaximum():
                        out.append((round(x, 6), round(y, 6)))
            return dict(pontos=out)
        return self._guardado(f"cnefe_{m}.json", baixa, b)["pontos"]

    def _trajetos_ibge(self, m, b):
        """Por onde o recenseador passou com o GPS, em graus, no retângulo b."""
        uf = int(str(m)[:2])

        def baixa(r):
            url = CENSO + "Trajetos_dos_Recenseadores/"
            x = re.search(rf'href="({uf}_[^"]+\.zip)"', self._teima(url, 60).decode("utf-8", "replace"))
            z = f"/vsizip//vsicurl/{url}{x.group(1)}" if x else None
            n = next((n for n in gdal.ReadDir(z) or () if f"_{m}_" in n and n.lower().endswith(".kml")), None) if z else None
            f = gdal.VSIFOpenL(f"{z}/{n}", "rb") if n else None
            if f is None:
                raise RuntimeError(f"trajetos do município {m} não vieram")
            try:
                gdal.VSIFSeekL(f, 0, 2)
                t = gdal.VSIFTellL(f)
                gdal.VSIFSeekL(f, 0, 0)
                kml = bytes(gdal.VSIFReadL(1, t, f)).decode("utf-8", "replace")
            finally:
                gdal.VSIFCloseL(f)
            out = []
            for c in re.findall(r"<coordinates>([^<]+)</coordinates>", kml):
                l = [tuple(round(float(v), 6) for v in p.split(",")[:2]) for p in c.split()]
                if len(l) > 1 and min(p[0] for p in l) <= r.xMaximum() and max(p[0] for p in l) >= r.xMinimum() and min(p[1] for p in l) <= r.yMaximum() and max(p[1] for p in l) >= r.yMinimum():
                    out.append(l)
            return dict(linhas=out)
        return self._guardado(f"trajetos_{m}.json", baixa, b)["linhas"]

    def _guardado(self, nome, baixa, b):
        """Baixa uma vez: para todos os blocos do plano, ou para esta tarefa."""
        p = self._plano()

        def faz(arq):
            with open(arq, "w", encoding="utf-8") as f:
                json.dump(baixa(p[1] if p else b), f)
        with open(self._uma_vez(os.path.join(p[0], nome) if p else self._arq("ibge_" + nome), faz), encoding="utf-8") as f:
            return json.load(f)

    def _caixa_graus(self, folga=200):
        g = self._area().buffer(folga, 4)
        g.transform(self._tr(self.est["crs"], "EPSG:4674"))
        return g.boundingBox()

    def _enderecos(self):
        b = self._caixa_graus()
        dentro = lambda p: b.xMinimum() <= p[0] <= b.xMaximum() and b.yMinimum() <= p[1] <= b.yMaximum()
        return [p for m in self.est.get("municipios") or [] for p in self._censo(m, b) if dentro(p)]

    def _gps(self):
        """Trajetos na área, em metros. Sem eles o trabalho segue: são só pista."""
        b, out = self._caixa_graus(), []
        t = self._tr("EPSG:4674", self.est["crs"])
        for m in self.est.get("municipios") or []:
            try:
                l = self._trajetos_ibge(m, b)
            except (RuntimeError, OSError, ValueError, zipfile.BadZipFile) as x:
                self.est["sem_trajetos"] = str(x)[:200]
                continue
            for c in l:
                if min(p[0] for p in c) <= b.xMaximum() and max(p[0] for p in c) >= b.xMinimum() and min(p[1] for p in c) <= b.yMaximum() and max(p[1] for p in c) >= b.yMinimum():
                    out.append([(q.x(), q.y()) for q in (t.transform(QgsPointXY(*p)) for p in c)])
        return out

    def escolher_metodo(self, metodo="padrao"):
        """Diz como a área se faz. "padrao": rural pelos pontos, urbana e mista pelas ruas do IBGE conferidas na imagem. "completo": o modelo desenha tudo.

        A classe sai dos endereços do Censo 2022, sem gastar o modelo. Chame depois de baixar_ibge(). "rural" e "urbano" forçam o método.
        """
        if metodo not in ("padrao", "completo", "rural", "urbano"):
            return dict(erro='metodo é "padrao", "completo", "rural" ou "urbano".')
        r = {}
        if metodo == "padrao":
            if not self.est.get("municipios"):
                return dict(erro="Chame antes baixar_ibge().")
            g = self._area(False)
            b = g.boundingBox()
            try:
                f = fracao_densa(self._enderecos(), (b.xMinimum(), b.yMinimum(), b.xMaximum(), b.yMaximum()), self._area().boundingBox().width() * self._area().boundingBox().height() / 1e6)
            except (RuntimeError, OSError, ValueError, zipfile.BadZipFile) as x:
                return dict(erro=f"Os endereços do Censo não vieram, e sem eles não dá para dizer se a área é rural: {str(x)[:200]}. Tente de novo, ou pergunte ao operador se usa o método completo.")
            r = dict(classe=classe(f), parte_densa=round(f, 3))
        self.est["metodo"] = "modelo" if metodo == "completo" else metodo if metodo != "padrao" else "rural" if r["classe"] == "rural" else "urbano"
        self.est["classe"] = r.get("classe") or "escolhida pelo operador"
        self._guardar("escolher_metodo", pedido=metodo, metodo=self.est["metodo"], **r)
        return dict(metodo=self.est["metodo"], **r, proximo=dict(rural="rural_marcar()", urbano="urbano_partida()", modelo="passo 3 do roteiro: o modelo desenha")[self.est["metodo"]])

    # ============================================================== figuras
    def _imagem_lisa(self):
        """Cópia da camada com reamostragem bilinear, para a via não sair em degraus."""
        im = self._imagem()
        c = im.clone()
        c.resampleFilter().setZoomedInResampler(QgsBilinearRasterResampler())
        c.resampleFilter().setZoomedOutResampler(QgsBilinearRasterResampler())
        return c if c.providerType() == "gdal" else im

    @staticmethod
    def _rgb(q):
        """QImage -> (linhas, colunas, RGB)."""
        q = q.convertToFormat(QImage.Format.Format_RGB32)
        return np.frombuffer(q.constBits().asstring(q.sizeInBytes()), np.uint8).reshape(q.height(), q.bytesPerLine() // 4, 4)[:, :q.width(), 2::-1]

    def _base_rural(self):
        """Quadro único do traçado, na resolução da imagem (nunca mais fina que 4,5 m, a testada)."""
        if getattr(self, "_rural", None):
            return self._rural
        r = self.est["rural"]
        p, W, H = r["p"], r["W"], r["H"]
        n = max(W, H)
        a = self._rgb(self._render(r["x0"] + n * p / 2, r["y1"] - n * p / 2, n * p, 2 * n, [self._imagem_lisa()])).astype(np.float32)
        a = (a[::2, ::2] + a[1::2, ::2] + a[::2, 1::2] + a[1::2, 1::2])[:H, :W].transpose(2, 0, 1) / 4
        vazio = (a.min(0) >= 254.5) | (a.max(0) <= .5)     # fora da imagem; telhado e estrada claros são pequenos e ficam
        m = np.pad(vazio, 2)
        for e in (0, 1):
            m = np.minimum.reduce([np.roll(m, k, e) for k in range(-2, 3)])
        m = np.maximum.reduce([np.roll(np.roll(np.pad(m, 0), i, 0), j, 1) for i in range(-2, 3) for j in range(-2, 3)])[2:-2, 2:-2]
        self._rural = dict(a=a, val=~m, corte=np.percentile(a[:, ~m], (1, 99)) if (~m).any() else (0, 255))
        return self._rural

    def _ao_quadro(self, p):
        r = self.est["rural"]
        return (p[0] - r["x0"]) / r["p"] - .5, (r["y1"] - p[1]) / r["p"] - .5

    def _do_quadro(self, p):
        r = self.est["rural"]
        return r["x0"] + (p[0] + .5) * r["p"], r["y1"] - (p[1] + .5) * r["p"]

    def _figuras_rurais(self, nome, vias=(), grade=True, tracejado=False, ligacoes=None):
        """Quadros ampliados com as pistas do IBGE e, se houver, as vias numeradas: [(número, pontos em metros)]."""
        r, (lo, hi), out = self.est["rural"], self._base_rural()["corte"], []
        p, W, H = r["p"], r["W"], r["H"]
        nx, ny, im, tab = math.ceil((W - 30) / MEIO), math.ceil((H - 30) / MEIO), self._imagem_lisa(), np.clip((np.arange(256) - lo) / max(hi - lo, 1) * 255, 0, 255).astype(np.uint8)
        borda, M = self._area(), 34 if grade else 0
        contorno = [[(q.x(), q.y()) for q in anel] for pol in (borda.asMultiPolygon() if borda.isMultipart() else [borda.asPolygon()]) for anel in pol]
        for j in range(ny):
            for i in range(nx):
                x0, x1, y0, y1 = max(0, W * i // nx - 15), min(W, W * (i + 1) // nx + 15), max(0, H * j // ny - 15), min(H, H * (j + 1) // ny + 15)
                w, h = int((x1 - x0) * ZOOM), int((y1 - y0) * ZOOM)
                n = max(x1 - x0, y1 - y0)
                b = self._render(r["x0"] + (x0 + n / 2) * p, r["y1"] - (y0 + n / 2) * p, n * p, int(n * ZOOM), [im])
                b = tab[self._rgb(b)[:h, :w]]
                fundo = np.full((h, w, 4), 255, np.uint8)
                fundo[..., :3] = b[..., ::-1]
                fundo = np.ascontiguousarray(fundo)
                tot = QImage(w + M, h + M, QImage.Format.Format_RGB32)
                tot.fill(QColor("black"))
                tela = lambda q: QPointF((self._ao_quadro(q)[0] + .5 - x0) * ZOOM, (self._ao_quadro(q)[1] + .5 - y0) * ZOOM)
                P = QPainter(tot)
                try:
                    P.setRenderHint(QPainter.RenderHint.Antialiasing)
                    P.translate(M, M)
                    P.save()
                    P.setClipRect(QRectF(0, 0, w, h))
                    P.drawImage(0, 0, QImage(fundo.tobytes(), w, h, 4 * w, QImage.Format.Format_RGB32))
                    linha = lambda l, cor, larg: (P.setPen(QPen(QColor(*cor), larg)), P.drawPolyline(QPolygonF([tela(q) for q in l])))
                    for l in contorno:
                        linha(l, (255, 40, 40), 1)
                    for l in self._pistas["gps"]:
                        linha(l, (0, 230, 255), 1)
                    for l in self._pistas["ferrovia"]:
                        linha(l, (255, 140, 0), 1)
                    for l in self._prontas():
                        linha(l, (70, 130, 255), 3)
                    for cor, l, raio in (((255, 255, 0), self._pistas["enderecos"], 3), ((0, 255, 60), self._pistas["vizinhos"], 7)):
                        P.setPen(QPen(QColor(*cor), 2))
                        for q in l:
                            P.drawEllipse(tela(q), raio, raio)
                    P.setFont(self._fonte(20))
                    for v, l in vias:
                        c, d = [tela(q) for q in l], P.pen()
                        d = QPen(QColor(255, 0, 255), 3)
                        d.setCapStyle(Qt.PenCapStyle.FlatCap)
                        if tracejado:
                            d.setDashPattern([4, 8])
                        P.setPen(d)
                        P.drawPolyline(QPolygonF(c))
                    for v, l in vias:
                        L = comprimento(l)
                        n_ = int(L / (280 * p)) + 1
                        for k in range(n_):
                            q = tela(ponto_em(l, L * (k + .5) / n_)[0])
                            for dx, dy, cor in [(a_, b_, (255, 255, 255)) for a_ in (-2, 0, 2) for b_ in (-2, 0, 2) if a_ or b_] + [(0, 0, (220, 0, 220))]:
                                P.setPen(QColor(*cor))
                                P.drawText(QPointF(q.x() + 7 + dx, q.y() + 8 + dy), str(v))
                    for nome_l, l in (ligacoes or {}).items():
                        d = QPen(QColor(60, 255, 60), 2)
                        d.setDashPattern([3, 6])
                        P.setPen(d)
                        P.drawPolyline(QPolygonF([tela(q) for q in l]))
                        q = tela(ponto_em(l, comprimento(l) / 2)[0])
                        for dx, dy, cor in [(a_, b_, (0, 0, 0)) for a_ in (-2, 0, 2) for b_ in (-2, 0, 2) if a_ or b_] + [(0, 0, (60, 255, 60))]:
                            P.setPen(QColor(*cor))
                            P.drawText(QPointF(q.x() + 9 + dx, q.y() + 9 + dy), nome_l)
                    if grade:
                        d = QPen(QColor(255, 255, 255), 1)
                        d.setDashPattern([3, 22])
                        P.setPen(d)
                        for k in range(0, max(W, H), 50):
                            if x0 <= k < x1:
                                P.drawLine(QPointF((k + .5 - x0) * ZOOM, 0), QPointF((k + .5 - x0) * ZOOM, h))
                            if y0 <= k < y1:
                                P.drawLine(QPointF(0, (k + .5 - y0) * ZOOM), QPointF(w, (k + .5 - y0) * ZOOM))
                    P.restore()
                    P.setPen(QColor("white"))
                    P.setFont(self._fonte(15))
                    for k in range(0, max(W, H), 50) if grade else ():
                        if x0 <= k < x1:
                            P.drawText(QRectF((k + .5 - x0) * ZOOM - 25, -26, 50, 20), int(Qt.AlignmentFlag.AlignCenter), str(k))
                        if y0 <= k < y1:
                            P.drawText(QRectF(-M, (k + .5 - y0) * ZOOM - 10, M - 3, 20), int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), str(k))
                finally:
                    P.end()
                arq = self._arq(f"{nome}_{j + 1}{i + 1}.png")
                tot.save(arq)
                out.append(arq)
        return out

    @staticmethod
    def _fonte(px):
        f = QFont("Arial")
        f.setPixelSize(px)
        f.setBold(True)
        return f

    def _pedido(self, nome, texto, figs):
        arq = self._arq(nome + ".txt")
        with open(arq, "w", encoding="utf-8") as f:
            f.write(texto + "\n\nLeia de uma vez os quadros: " + ", ".join(os.path.basename(x) for x in figs) + ". Depois responda.\n")
        return dict(pedido=arq, figuras=figs)

    def _roteiro(self, nome):
        with open(os.path.join(AGENTE, nome), encoding="utf-8") as f:
            return f.read().replace("{escala}", f"{self.escala:,}".replace(",", ".")).replace("{pixel}", f'{self.est["rural"]["p"]:.1f}'.replace(".", ","))

    def _abre_rural(self):
        """O que as três etapas usam, relido do disco quando a sessão recomeça."""
        if getattr(self, "_pistas", None):
            return
        t, x = self._tr("EPSG:4674", self.est["crs"]), []
        for p in self._enderecos():
            q = t.transform(QgsPointXY(*p))
            x.append((q.x(), q.y()))
        viz = []
        for c in QgsProject.instance().mapLayersByName("divisa_vizinhos")[:1]:
            u = self._tr(c.crs(), self.est["crs"])
            for f in c.getFeatures():
                if "via_deslocamento" in str(f["camada"]):
                    q = u.transform(f.geometry().asPoint())
                    viz.append((q.x(), q.y()))
        self._pistas = dict(enderecos=x, gps=self._gps(), ferrovia=[l for _, l in self._linhas_ibge(FERROVIA)], vizinhos=viz)

    def _linhas_ibge(self, nome):
        """[(feição, pontos em metros)] de uma camada do IBGE aberta, perto da área."""
        out, caixa = [], self._area().boundingBox().buffered(300)
        for c in QgsProject.instance().mapLayersByName(nome)[:1]:
            t = self._tr(c.crs(), self.est["crs"])
            for f in c.getFeatures():
                g = QgsGeometry(f.geometry())
                g.transform(t)
                if g.isEmpty() or not g.boundingBox().intersects(caixa):
                    continue
                for l in g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]:
                    if len(l) > 1:
                        out.append((f, [(q.x(), q.y()) for q in l]))
        return out

    # ======================================================= 1: marcar e traçar
    def rural_marcar(self, complemento=False):
        """Começo do método rural: figuras com grade de coordenadas e as pistas do IBGE. Siga o texto de "pedido" e passe a resposta a rural_tracar().

        complemento=True: depois de urbano_fechar(), no quarto de cidade que ainda tem muita terra rural (sem_rua()). As ruas prontas ficam como estão.
        """
        if complemento and not self.rede.arestas:
            return dict(erro="complemento=True é para a área que já tem as ruas prontas. Chame rural_marcar().")
        if self._sem_fonte():
            return self._sem_fonte()
        im = self._imagem()
        b, p = self._area().boundingBox().buffered(60), 4.5
        if im.providerType() == "gdal":
            x = im.rasterUnitsPerPixelX()
            x *= 111320 if im.crs().isGeographic() else math.cos(math.radians(self._centro_graus()[1])) if im.crs().authid() == "EPSG:3857" else 1
            p = max(p, round(x, 2))
        if p > 12:
            return dict(erro=f"A imagem tem {p:.0f} m por pixel: grossa demais para este método. Use escolher_metodo('completo').")
        W, H = math.ceil(b.width() / p), math.ceil(b.height() / p)
        if max(W, H) > 3 * MEIO:
            return dict(erro=f"Área de {b.width() / 1000:.0f} x {b.height() / 1000:.0f} km: grande demais para uma vez. Divida em blocos de até {3 * MEIO * p / 1000 // 1:.0f} km de lado (BLOCOS.md).")
        self.est["rural"] = dict(x0=b.xMinimum(), y1=b.yMaximum(), p=p, W=W, H=H, passada=0, itens={}, **(dict(complemento=True) if complemento else {}))
        if complemento:
            for x in self.rede.arestas.values():
                x["fixa"] = True
        self._rural = self._pistas = None
        self._abre_rural()
        if not self._base_rural()["val"].any() or self._base_rural()["val"].mean() < .5:
            return dict(erro="A imagem não cobre a área.")
        self._guardar("rural_marcar", pixel_m=p, enderecos=len(self._pistas["enderecos"]), trajetos=len(self._pistas["gps"]))
        return self._pedido("pedido_3" if complemento else "pedido_1", self._roteiro("rural_marcar.md") + self._so_o_que_falta(), self._figuras_rurais("marcar"))

    def _prontas(self):
        """Linhas que já estavam na rede quando o método rural foi chamado só para completar."""
        return [self.rede.pts(e) for e, x in self.rede.arestas.items() if x.get("fixa")] if self.est["rural"].get("complemento") else []

    def _so_o_que_falta(self):
        return ("\nNESTA ÁREA as ruas da cidade já estão prontas, em azul. Não marque de novo nenhuma via azul. Marque só o que falta fora da cidade: estradas, acessos, caminhos e ruas de chácara "
                "que a imagem mostra sem linha azul. Comece e termine em cima da via azul a que cada uma se liga. Se não falta nada, responda {\"unidade\":\"pixel\",\"vias\":[]}." if self.est["rural"].get("complemento") else "")

    @staticmethod
    def _json_da(texto):
        m = re.search(r"\{.*\}", texto if isinstance(texto, str) else json.dumps(texto), re.S)
        if not m:
            raise ValueError("resposta sem JSON")
        return json.loads(m.group(0))

    def _marcadas(self, texto):
        r, vias = self.est["rural"], []
        for v in self._json_da(texto)["vias"]:
            q = [[min(max(float(x), 0), r["W"] - 1), min(max(float(y), 0), r["H"] - 1)] for x, y in v["pontos"]]
            q = [c for i, c in enumerate(q) if i == 0 or c != q[i - 1]]
            if len(q) > 1:
                vias.append(dict(id=len(vias) + 1, tipo=int(v.get("tipo") or 3), tom=v.get("tom") if v.get("tom") in ("claro", "escuro") else "", pontos=q))
        return vias

    def rural_tracar(self, resposta, ultima=False):
        """Traça pelos pontos marcados. A primeira vez devolve o traçado para uma segunda e última olhada; a segunda põe na rede e pede os atributos.

        resposta: o JSON pedido (texto). ultima=True dispensa a segunda olhada.
        """
        r = self.est.get("rural")
        if not r:
            return dict(erro="Chame antes rural_marcar().")
        try:
            vias = self._marcadas(resposta)
        except (ValueError, KeyError, TypeError) as x:
            return dict(erro=f"Resposta fora do formato: {x}. Mande só o JSON.")
        self._abre_rural()
        q = self._base_rural()
        if "campos" not in q:
            q["campos"] = T.respostas(q["a"], q["val"], r["p"])
        gps = [[self._ao_quadro(p) for p in l] for l in self._pistas["gps"]]
        prontas = self._prontas()
        tr = T.tracar(q["campos"], r["p"], vias, gps, [self._ao_quadro(p) for p in self._pistas["vizinhos"]], prontas=[[self._ao_quadro(p) for p in l] for l in prontas])
        linhas = [(vias[i], simplifica([self._do_quadro(p) for p in l], .35 * r["p"]), ap, fr) for i, l, ap, fr in tr]
        r["passada"] += 1
        self._guardar("rural_tracar", passada=r["passada"], vias=len(linhas), km=round(sum(comprimento(l) for _, l, _, _ in linhas) / 1000, 2))
        if r["passada"] == 1 and not ultima:
            figs = self._figuras_rurais("tracado", [(v["id"], l) for v, l, _, _ in linhas])
            sus = [dict(via=v["id"], trechos=f) for v, _, _, f in linhas if f]
            tri = [v["id"] for v, l, _, _ in linhas if self._junto(l, self._pistas["ferrovia"], 30) >= .7]
            fora, longe = self._esquecidas([l for _, l, _, _ in linhas] + prontas)
            osm = self._osm_lugares([l for _, l, _, _ in linhas] + prontas)
            sos = self._sem_ligacao([(v["id"], l) for v, l, _, _ in linhas] + [(0, l) for l in prontas])
            texto = self._roteiro("rural_marcar.md") + self._so_o_que_falta() + f"""
SEGUNDA PASSADA, a última. Pontos da primeira passada:
{json.dumps(dict(unidade="pixel", vias=vias), ensure_ascii=False)}
O traçado deles está em magenta, com o número da via, nos quadros abaixo.
Trechos suspeitos (custo/controle perto de 1 = sem via visível; desvio alto = deu volta): {json.dumps(sus, ensure_ascii=False)}
Trajetos do IBGE fora da rede [metros, início, fim]: {json.dumps(fora)}
Endereços a mais de 150 m da rede: {json.dumps(longe)}
Vias em cima da ferrovia do IBGE (tire se for o trilho): {json.dumps(tri)}
Grupos de vias sem ligação com as outras nem com a borda [números]: {json.dumps(sos)}. Siga cada um na imagem até a via em que ele chega e marque o que falta; só deixe solto se a imagem não mostra por onde se entra.
Consulta ao OpenStreetMap, lugares onde ele tem via e a rede não [metros, classe, x, y]: {json.dumps(osm)}. É só onde olhar: marque a via pelo que a imagem mostra, com as mesmas regras; se a imagem não mostra, ignore.
Corrija: acrescente a via que faltou, inclusive a faixa clara na mata ou entre talhões que liga duas vias e o acesso curto a cada sede; tire a que não existe na imagem e a trilha de lavoura ou pasto; ponha mais pontos onde a linha saiu da via. Responda com o JSON COMPLETO, incluindo as vias que ficam iguais."""
            return dict(self._pedido("pedido_4" if prontas else "pedido_2", texto, figs), vias=len(linhas), proximo="rural_tracar(resposta) outra vez")
        self._rural_rede(linhas)
        g = self._do_rural()
        if not g:
            return dict(vias=0, sem_via=True)
        cand = self._candidatas(q["campos"])
        r["candidatas"] = cand
        figs = self._figuras_rurais("atributos", [(int(k), self.rede.pts(e)) for k, l in g.items() for e in l], grade=False, tracejado=True, ligacoes=cand)
        lin, diz = [], self._osm_diz([(k, self.rede.pts(max(l, key=lambda e: comprimento(self.rede.pts(e))))) for k, l in g.items()])
        for k, l in sorted(g.items()):
            a, i = self.rede.arestas[l[0]]["at"], r["itens"][str(k)]
            lin.append(f"{k}: {sum(comprimento(self.rede.pts(e)) for e in l) / 1000:.1f} km, {NOME_T.get(a['tipo'], 'via')}" +
                       (f", {a['sigla'] or 'rodovia sem sigla'}, revestimento {a['revestimento']}" if i["rodovia"] else "") + (f", {a['nome']}" if a["nome"] else "") + (f" (OpenStreetMap: {diz[k]})" if k in diz else ""))
        return dict(self._pedido("pedido_5" if prontas else "pedido_3", self._roteiro("rural_atributos.md") + "\nProposta do programa:\n" + "\n".join(lin) + ("\nLigações a decidir, em verde: " + ", ".join(cand) if cand else ""), figs), vias=len(g), proximo="rural_atributos(resposta)")

    # ==================================================== consulta ao OpenStreetMap
    def _osm_lugares(self, linhas, folga=40.0, minimo=200.0, no_max=20, fora=()):
        """Lugares em que o OpenStreetMap tem via e a rede não: [metros, classe, x, y], só para olhar na imagem.

        É consulta: a geometria dele não entra na rede, não é desenhada nas figuras nem passada ao modelo. Sem resposta do servidor, segue sem ele.
        """
        if not os.path.exists(self._arq("osm.json")):
            try:
                self.consultar_osm(mostrar=False)
            except Exception as x:                         # servidor fora do ar, bloqueio de rede, resposta estranha
                self.est["osm_erro"] = str(x)[:200]
                return []
        nossa = QgsGeometry.unaryUnion([self._geo(l).buffer(folga, 4) for l in linhas]) if linhas else QgsGeometry.fromWkt("Polygon EMPTY")
        area, out = self._area(), []
        for _, tg, l in self._osm_linhas():
            if tg["highway"] in fora or A.das_etiquetas(tg, self.modelo, "OpenStreetMap") is None:
                continue                                   # calçada, ciclovia, acesso particular
            x = self._geo(l).intersection(area).difference(nossa)
            for g in x.asGeometryCollection() if x.isMultipart() else [x]:
                if g.length() < minimo:
                    continue
                n = max(1, round(g.length() / 700))        # trecho longo: um lugar a cada 700 m
                for k in range(n):
                    c = g.interpolate(g.length() * (k + .5) / n).asPoint()
                    if all(math.dist((c.x(), c.y()), z[4]) > minimo for z in out):
                        out.append([round(g.length()), tg["highway"], *(round(v) for v in self._ao_quadro((c.x(), c.y()))), (c.x(), c.y())])
        out = sorted(out, key=lambda z: -z[0])[:no_max]
        self.est["osm_lugares"] = [z[4] for z in out]
        return [z[:4] for z in out]

    def _osm_viraram(self):
        """Dos lugares apontados pela consulta, quantos têm via da rede agora."""
        l = self.est.get("osm_lugares") or []
        vias = [self.rede.pts(e) for e in self.rede.arestas]
        return dict(lugares=len(l), viraram_via=sum(any(projeta(p, v)[0] <= 60 for v in vias) for p in l), **(dict(erro=self.est["osm_erro"]) if self.est.get("osm_erro") else {}))

    def _osm_diz(self, linhas, folga=25.0):
        """O que o OpenStreetMap diz da superfície e da classe da via, para tirar dúvida: {número: texto}."""
        base = [(tg, l) for _, tg, l in self._osm_linhas() if A.das_etiquetas(tg, self.modelo, "OpenStreetMap") is not None]
        out = {}
        for k, l in linhas:
            n = collections.Counter()
            for a, b, i in self._casar(l, [x for _, x in base], folga, minimo=100):
                if i is not None:
                    tg = base[i][0]
                    n[", ".join([tg["highway"]] + [f"{z}={tg[z]}" for z in ("surface", "lanes") if z in tg])] += b - a
            if n and n.most_common(1)[0][1] > .4 * comprimento(l):
                out[k] = n.most_common(1)[0][0]
        return out

    def _sem_ligacao(self, linhas, perto=45.0):
        """Números das vias que não se ligam às outras nem chegam à borda, em grupos."""
        g, dono = [self._geo(l) for _, l in linhas], list(range(len(linhas)))

        def raiz(i):
            while dono[i] != i:
                i = dono[i]
            return i
        for i in range(len(g)):
            for k in range(i):
                if g[i].boundingBox().buffered(perto).intersects(g[k].boundingBox()) and g[i].distance(g[k]) <= perto:
                    dono[raiz(i)] = raiz(k)
        dentro, grupos = self._area().buffer(-20, 2), collections.defaultdict(list)
        for i in range(len(g)):
            grupos[raiz(i)].append(i)
        l = sorted(grupos.values(), key=lambda z: -sum(g[i].length() for i in z))
        return [[linhas[i][0] for i in z] for z in l[1:] if all(dentro.contains(g[i]) for i in z) and any(linhas[i][0] for i in z)]

    def _esquecidas(self, linhas):
        """Trajetos e endereços longe da rede, em pixels do quadro."""
        g = QgsGeometry.unaryUnion([self._geo(l).buffer(40, 4) for l in linhas]) if linhas else QgsGeometry.fromWkt("Polygon EMPTY")
        area, fora = self._area(), []
        px = lambda p: [round(z) for z in self._ao_quadro((p.x(), p.y()))]
        for l in self._pistas["gps"]:
            x = self._geo(l).intersection(area).difference(g)
            for s in x.asGeometryCollection() if x.isMultipart() else [x]:
                if s.length() >= 200:
                    c = s.asPolyline()
                    fora.append([round(s.length()), px(c[0]), px(c[-1])])
        longe = [px(QgsPointXY(*p)) for p in self._pistas["enderecos"] if area.contains(QgsPointXY(*p)) and g.distance(QgsGeometry.fromPointXY(QgsPointXY(*p))) > SEDE - 40]
        return sorted(fora, reverse=True)[:12], longe[:15]

    @staticmethod
    def _geo(l):
        return QgsGeometry.fromPolylineXY([QgsPointXY(*p) for p in l])

    @staticmethod
    def _junto(l, base, dist, passo=20):
        """Parte da linha que corre perto e na mesma direção de alguma linha de base."""
        L = comprimento(l)
        ks = np.arange(passo / 2, max(L, passo), passo)
        n = 0
        for k in ks:
            q, ang = ponto_em(l, min(k, L))
            n += any(d <= dist and abs(math.sin(a - ang)) < .45 for d, _, _, a in (projeta(q, b) for b in base))
        return n / len(ks)

    @staticmethod
    def _casar(l, base, dist, passo=20, minimo=400):
        """Trechos [de, até, índice] da via que acompanham uma linha da fonte: perto e na mesma direção."""
        L, r = comprimento(l), []
        cx = [min(p[0] for p in l) - dist, min(p[1] for p in l) - dist, max(p[0] for p in l) + dist, max(p[1] for p in l) + dist]
        perto = [i for i, b in enumerate(base) if min(p[0] for p in b) <= cx[2] and max(p[0] for p in b) >= cx[0] and min(p[1] for p in b) <= cx[3] and max(p[1] for p in b) >= cx[1]]
        if not perto:
            return [[0, L, None]]
        for k in np.arange(passo / 2, L, passo) if L > passo else [L / 2]:
            q, ang = ponto_em(l, k)
            m = (dist, None)
            for i in perto:
                d, _, _, a = projeta(q, base[i])
                if d < m[0] and abs(math.sin(a - ang)) < .45:
                    m = (d, i)
            if r and r[-1][2] == m[1]:
                r[-1][1] = k + passo / 2
            else:
                r.append([k - passo / 2, k + passo / 2, m[1]])
        while len(r) > 1:                                  # pedaço curto é engolido pelo vizinho mais longo
            c = min(range(len(r)), key=lambda j: r[j][1] - r[j][0])
            if r[c][1] - r[c][0] >= min(minimo, L / 2):
                break
            v = max((j for j in (c - 1, c + 1) if 0 <= j < len(r)), key=lambda j: r[j][1] - r[j][0])
            r[v][0], r[v][1] = min(r[v][0], r[c][0]), max(r[v][1], r[c][1])
            del r[c]
            for j in range(len(r) - 1, 0, -1):
                if r[j][2] == r[j - 1][2]:
                    r[j - 1][1] = r[j][1]
                    del r[j]
        r[0][0], r[-1][1] = 0, L
        return r

    def _sem_repeticao(self, linhas, dist=12, minimo=60, passo=5):
        """Tira de cada linha o trecho que já está em outra mais longa: o modelo às vezes marca a mesma via duas vezes."""
        feitas = []
        for v, l in sorted(linhas, key=lambda x: -comprimento(x[1])):
            L, sobra = comprimento(l), []
            ks = np.append(np.arange(0, L, passo), L)
            cx = [f(p[i] for p in l) for i in (0, 1) for f in (min, max)]
            perto = [o for _, o in feitas if min(p[0] for p in o) - dist <= cx[1] and max(p[0] for p in o) + dist >= cx[0] and min(p[1] for p in o) - dist <= cx[3] and max(p[1] for p in o) + dist >= cx[2]]
            em = []
            for k in ks:
                q, ang = ponto_em(l, k)
                em.append(any(d <= dist and abs(math.sin(a - ang)) < .3 for d, _, _, a in (projeta(q, o) for o in perto)))
            i = 0
            while i < len(ks):                             # sequência curta em cima da outra é só o cruzamento
                j = i
                while j + 1 < len(ks) and em[j + 1] == em[i]:
                    j += 1
                sobra.append([em[i] and ks[j] - ks[i] >= minimo, ks[i], ks[min(j + 1, len(ks) - 1)]])
                i = j + 1
            fica = []
            for tira, a, b in sobra:
                if tira:
                    fica.append(None)
                elif fica and fica[-1]:
                    fica[-1][1] = b
                else:
                    fica.append([a, b])
            for x in fica:
                if x and (x[1] - x[0] >= minimo or len(fica) == 1):
                    feitas.append((v, recorta(l, *x) if x != [0, L] else l))
        return feitas

    def _rural_rede(self, linhas):
        """Põe as linhas na rede, com nó nos cruzamentos, divididas onde muda a rodovia oficial e com o que o IBGE já diz."""
        r = self.est["rural"]
        rod = self._linhas_ibge("IBGE BC250 2025: trecho rodoviário") or self._linhas_ibge("IBGE BC250 2025: vias")
        base, partes = [l for _, l in rod], []
        for v, l in self._sem_repeticao([(v, l) for v, l, _, _ in linhas]):
            partes += [[v, l, a, b, i] for a, b, i in self._casar(l, base, 150)]

        def cobre(x):
            return sorted(projeta(ponto_em(x[1], k)[0], base[x[4]])[1] for k in (x[2], x[3]))
        for x in sorted((x for x in partes if x[4] is not None), key=lambda x: x[3] - x[2]):   # duas vias para a mesma rodovia: fica a mais longa
            a = cobre(x)
            for y in partes:
                if y is x or y[4] != x[4] or y[3] - y[2] <= x[3] - x[2]:
                    continue
                b = cobre(y)
                if min(a[1], b[1]) - max(a[0], b[0]) > .6 * (a[1] - a[0]):
                    x[4] = None
                    break
        for j in range(len(partes) - 1, 0, -1):
            if partes[j][1] is partes[j - 1][1] and partes[j][4] == partes[j - 1][4]:
                partes[j - 1][3] = partes[j][3]
                del partes[j]
        faces = self._linhas_ibge("IBGE faces de logradouros 2022")
        fl, rede = [l for _, l in faces], self.rede
        r["itens"] = {}
        if r.get("complemento"):                           # as ruas prontas ficam; da via nova entra só o que elas não cobrem
            partes = [[v, c, 0, comprimento(c), i] for v, l, a, b, i in partes for c in self._fora_da_rede(recorta(l, a, b) if (a, b) != (0, comprimento(l)) else l)]
        else:
            rede.arestas.clear()
            rede.nos.clear()
        for k, (v, l, a, b, i) in enumerate(partes, 1 + max([x.get("grupo") or 0 for x in rede.arestas.values()] + [0])):
            g = recorta(l, a, b) if (a, b) != (0, comprimento(l)) else l
            tipo = 2 if i is not None else {4: 5, 2: 2}.get(v["tipo"], 3)
            at = A.padrao(self.modelo, tipo)
            n = [rede.conecta(q, 15.0 if z else 1.0) for z, q in ((1, g[0]), (1, g[-1]))]
            n = [m if m is not None else rede.novo_no(q) for m, q in zip(n, (g[0], g[-1]))]
            e = rede.nova_aresta(n[0], n[1], g[1:-1], at, {c: "padrao" for c in at}, origem="agente", visto=True, grupo=k)
            self._atribui(e, dict(tipo=tipo), BC if i is not None else "imagem")
            r["itens"][str(k)] = dict(via=v["id"], rodovia=i is not None)
            if i is not None:
                self._da_bc250(e, rod[i][0])
            n = collections.Counter()
            for u, w, j in self._casar(g, fl, 25, minimo=80):
                if j is not None:
                    n[self._valor_fonte(faces[j][0], ["NM_TIP_LOG", "NM_TIT_LOG", "NM_LOG"], "nome")] += w - u
            if n and n.most_common(1)[0][0] and n.most_common(1)[0][1] > .4 * comprimento(g):
                self._atribui(e, dict(nome=n.most_common(1)[0][0]), FACES)
        self._noda()
        self._conserta()
        self._corte_final()
        self._guardar("rural_rede", vias=len(rede.arestas))

    def _conserta(self, tol=15.0):
        """Defeitos pequenos que o traçado por programa deixa: ponta quase encostada, laço, linha repetida, volta em bico."""
        rede = self.rede
        for n in list(rede.nos):                           # ponta solta que quase encosta em outra via
            l = rede.liga().get(n, [])
            if len(l) != 1:
                continue
            e, q = l[0][0], rede.nos[n]
            r = rede.arestas.pop(e)
            rede.nos.pop(n)
            m = rede.conecta(q, tol) if rede.arestas else None
            rede.arestas[e], rede.nos[n] = r, q
            if m is not None and m not in (r["a"], r["b"]):
                r["a" if r["a"] == n else "b"] = m
        for n, q in list(rede.nos.items()):                # nó em cima do meio de outra via, sem dividi-la
            for e in list(rede.arestas):
                if n in rede.nos and e in rede.arestas and n not in (rede.arestas[e]["a"], rede.arestas[e]["b"]) \
                        and rede.arestas[e]["at"].get("tipo_elemento_viario") in (None, A.NAO_APLICA) and projeta(q, rede.pts(e))[0] <= 1:  # viaduto passa por cima: sem nó
                    m, _ = rede.divide(e, q)
                    if m != n:
                        rede.funde_nos(n, m)
        rede.remove_minimas(max(self.minimo("raio_topologia_mm"), 12))
        for r in rede.arestas.values():
            r["meio"] = _sem_laco([rede.nos[r["a"]]] + list(r["meio"]) + [rede.nos[r["b"]]])[1:-1]
        por = collections.defaultdict(list)
        for e, r in sorted(rede.arestas.items(), key=lambda x: (not x[1]["at"].get("sigla"), not x[1]["at"].get("nome"), x[0])):
            p = rede.pts(e)
            if r["a"] == r["b"] and comprimento(p) < 4 * tol + 60:
                del rede.arestas[e]
                continue
            k = tuple(sorted((r["a"], r["b"])))
            if any(max(projeta(q, o)[0] for q in p) <= tol for o in por[k]):
                del rede.arestas[e]                        # fica a que tem sigla ou nome
                continue
            por[k].append(p)
        rede.limpa_nos()

    def _da_bc250(self, e, f):
        """Sigla, jurisdição, administração, concessionária, revestimento e canteiro do trecho oficial."""
        c = {x.name().lower(): x.name() for x in f.fields()}
        v = lambda k: str(f[c[k]]) if k in c and f[c[k]] not in (None, "") and str(f[c[k]]) != "NULL" else ""
        sg, novos = A.siglas(v("sigla")), {}
        if REVEST.get(v("revestimento")):
            novos["revestimento"] = REVEST[v("revestimento")]
        if sg:
            adm, con = v("administracao"), A.nome_proprio(v("concessionaria"))
            novos.update(sigla=";".join(sg), jurisdicao=1 if sg[0].startswith("BR") else 2,
                         administracao=7 if adm.startswith("Concess") and con else 1 if adm.startswith("Federal") else 2 if adm.startswith("Estadual") else 0)
            if novos["administracao"] == 7:
                novos["concessionaria"] = con
        if v("canteirodivisorio") == "Sim":
            novos.update(canteiro_divisorio=1, nr_pistas="2", nr_faixas="4")
        self._atribui(e, novos, BC)

    def _do_rural(self):
        """Grupos que o método rural desenhou: no complemento, as ruas prontas ficam de fora."""
        i = self.est["rural"]["itens"]
        return {k: l for k, l in self._grupos().items() if str(k) in i}

    def _grupos(self):
        g = collections.defaultdict(list)
        for e, r in self.rede.arestas.items():
            if r.get("grupo"):
                g[r["grupo"]].append(e)
        return g

    # ============================================================ 2: atributos
    def rural_atributos(self, resposta):
        """Grava na rede o que o modelo leu na imagem, tira as trilhas de lavoura e pasto e fecha a geometria. Depois é só gravar(salvar=True)."""
        r = self.est.get("rural")
        if not r or not self._do_rural():
            return dict(erro="Chame antes rural_tracar().")
        try:
            j = self._json_da(resposta)
        except ValueError as x:
            return dict(erro=f"Resposta fora do formato: {x}. Mande só o JSON.")
        self._abre_rural()
        g, falta, trilhas = self._do_rural(), [], []
        for k, l in g.items():
            x = j.get(str(k))
            try:
                t, rv, nf, np_, c = (int(z) for z in x[:5])
                ok = t in (2, 3, 5) and rv in (1, 2, 3, 4) and 1 <= nf <= 8 and np_ in (1, 2) and c in (1, 2)
            except (TypeError, ValueError):
                ok = False
            if not ok:
                falta.append(k)
        if len(falta) > len(g) / 2:
            return dict(erro=f"Resposta incompleta: faltam {len(falta)} de {len(g)} vias.", faltam=sorted(falta))
        for k, l in g.items():
            if k in falta:
                for e in l:
                    self._anota(e, "atributos sem resposta do modelo")
                continue
            t, rv, nf, np_, c = (int(z) for z in j[str(k)][:5])
            d = " ".join(str(j[str(k)][5]).split())[:80] if len(j[str(k)]) > 5 and j[str(k)][5] else ""
            rv = 3 if rv == 4 and t != 5 else rv
            np_ = 2 if c == 1 else 1
            for e in l:
                at, f = self.rede.arestas[e]["at"], self.rede.arestas[e]["fonte"]
                if r["itens"][str(k)]["rodovia"]:
                    if t != 2:                             # a rodovia oficial é outra via, ao lado
                        self._anota(e, f"BC250 traz rodovia {at['sigla'] or 'sem sigla'} perto; pela imagem é {NOME_T[t]}")
                        at.update(sigla=None, jurisdicao=0, administracao=0, concessionaria=None)
                        f.update({z: "padrao" for z in ("sigla", "jurisdicao", "administracao", "concessionaria")})
                    elif at["revestimento"] in (1, 2, 3) and rv != at["revestimento"]:
                        self._anota(e, f"revestimento da imagem; BC250 diz {self._diz('revestimento', at['revestimento'])}")
                self._atribui(e, dict(tipo=t, revestimento=rv, nr_faixas=str(nf), nr_pistas=str(np_), canteiro_divisorio=c, trafego=2 if t == 3 else 1), "imagem")
                if d:
                    self._anota(e, d)
            if t == 3 and "trilha" in d.lower():
                trilhas.append(k)
        ligadas = self._liga_candidatas([l for k, l in (r.get("candidatas") or {}).items() if k in (j.get("ligar") or [])])
        fora = self._tira_trilhas(trilhas)
        div = self.casar_divisa()
        ends = [QgsPointXY(*p) for p in self._pistas["enderecos"]]
        poda = dict(retiradas=0)
        for _ in range(2):                                 # juntar e consertar pode deixar outra ponta curta
            self._conserta()
            manter = [e for e, x in self.rede.arestas.items() if x.get("fixa")]
            manter += [e for n, e, _, b in self._pontas() if not b and any(p.distance(QgsPointXY(*self.rede.nos[n])) <= SEDE for p in ends)]
            poda["retiradas"] += self.podar(manter=manter)["retiradas"]
            self._conserta()
            fim = self.finalizar_geometria()
        aneis, rep = self._tira_contornos(), self._linhas_repetidas()
        if aneis or rep:
            self._conserta()
            fim = self.finalizar_geometria()
        soltos = self._avisa_isolados()
        for n, e, dist, _ in self._encontros():
            self._anota(e, f"para a {dist:.0f} m de outra via: conferir se liga")
            self.rede.arestas[e]["manter"] = True           # vai como dúvida ao revisor, não como erro
            self.est.setdefault("pontas_certas", []).append(self.rede.nos[n])
        self.est["vistas"] = {n: "rural" for n in self.janelas(self._lado())["centros"]}
        self.est["varrida"] = True                         # aqui a segunda passada faz o papel da varredura
        self._guardar("rural_atributos", sem_resposta=sorted(falta), trilhas_tiradas=fora["tiradas"], trilhas_mantidas=fora["mantidas"])
        return dict(vias=fim["vias"], km=round(sum(comprimento(self.rede.pts(e)) for e in self.rede.arestas) / 1000, 2), osm=self._osm_viraram(), sem_resposta=sorted(falta), trilhas=fora, contornos_tirados=aneis, repetidas_tiradas=rep, ligacoes_feitas=ligadas, grupos_isolados=soltos,
                    pontas_curtas_tiradas=poda["retiradas"], divisa=dict(casadas=div["casadas"], sem_par=len(div.get("sem_par", []))), proximo="gravar(salvar=True)")

    def _diz(self, k, x):
        return next(a["valores"] for a in self.modelo["atributos"] if a["nome"] == k).get(str(x), str(x)).lower()

    def _anota(self, e, texto):
        """Acrescenta uma dúvida à feição, sem apagar a que já está lá."""
        o = str(self.rede.arestas[e].get("observacao") or "")
        if texto not in o:
            self.rede.arestas[e]["observacao"] = (f"{o}; {texto}" if o.startswith("duvida:") else f"duvida: {texto}")[:255]

    def _tira_trilhas(self, grupos):
        """Trilha de lavoura ou pasto só fica se leva a uma sede, se liga duas vias diferentes ou se tem GPS do IBGE em cima."""
        g, itens = self._grupos(), self.est["rural"]["itens"]
        susp = {e for k in grupos for e in g[k]}
        firmes = [self._geo(self.rede.pts(e)) for e in self.rede.arestas if e not in susp]
        firme = QgsGeometry.unaryUnion(firmes) if firmes else None
        sedes = [QgsGeometry.fromPointXY(QgsPointXY(*p)) for p in self._pistas["enderecos"]]
        sedes = [p for p in sedes if firme is None or p.distance(firme) > SEDE]    # o endereço à beira da estrada não justifica a trilha
        liga, vistos, tiradas, km, mantidas = self.rede.liga(), set(), 0, 0.0, collections.Counter()
        for e0 in sorted(susp):
            if e0 in vistos:
                continue
            comp, fila, pes, donas = set(), [e0], set(), set()
            while fila:                                    # trilhas emendadas valem como uma
                e = fila.pop()
                if e in comp:
                    continue
                comp.add(e)
                for n in (self.rede.arestas[e]["a"], self.rede.arestas[e]["b"]):
                    for k, _ in liga[n]:
                        if k in susp:
                            fila.append(k)
                        else:
                            pes.add(n)
                            donas.add(itens.get(str(self.rede.arestas[k].get("grupo")), {}).get("via", -k))
            vistos |= comp
            l = [self.rede.pts(e) for e in comp]
            u, L = QgsGeometry.unaryUnion([self._geo(x) for x in l]), sum(map(comprimento, l))
            motivo = ("leva a uma sede" if any(p.distance(u) <= SEDE for p in sedes) else "liga duas vias" if len(pes) > 1 and len(donas) > 1 else    # volta à mesma via: contorno de talhão
                     
                      "tem GPS do IBGE" if sum(self._junto(x, self._pistas["gps"], 25) * comprimento(x) for x in l) >= .5 * L else None)
            for e in sorted(comp):
                if motivo:
                    self._anota(e, f"fica porque {motivo}")
                    mantidas[motivo] += 1
                else:
                    linha = self._linha(e)
                    x = self.rede.arestas.pop(e)
                    self.est["excluidas"].append(dict(id=e, nome=x["at"].get("nome"), origem="agente", motivo="trilha de lavoura ou pasto que não leva a sede, não liga duas vias e não tem GPS do IBGE", linha=linha))
            if not motivo:
                tiradas, km = tiradas + len(comp), km + L / 1000
        self.rede.limpa_nos()
        return dict(tiradas=tiradas, km=round(km, 2), mantidas=dict(mantidas))

    # ================================================= acertos, nos dois métodos
    def _acertos(self):
        """O que o programa sabe corrigir ou apontar sozinho, em qualquer método."""
        trilhos = [l for _, l in self._linhas_ibge(FERROVIA)]
        liga = self.rede.liga()
        for e, r in list(self.rede.arestas.items()):       # pedaço curto entre dois trechos da mesma rodovia
            at = r["at"]
            if at.get("tipo") == 2 and at.get("revestimento") == 3 and not at.get("sigla") and not RUA.match(at.get("nome") or "") and comprimento(self.rede.pts(e)) < 500:
                la, lb = ({self.rede.arestas[k[0]]["at"].get("sigla"): k[0] for k in liga.get(r[z], []) if k[0] != e} for z in "ab")
                comum = [z for z in la if z and z in lb]
                if len(comum) == 1:
                    dela = self.rede.arestas[la[comum[0]]]["at"]
                    self._atribui(e, {k: dela.get(k) for k in ("sigla", "jurisdicao", "administracao", "concessionaria") if dela.get(k) is not None}, BC)
        for e, r in self.rede.arestas.items():
            at, m = r["at"], re.fullmatch(r"Rodovia ([A-Z]{2})-(\d{3})", str(r["at"].get("nome") or ""))
            if m and at.get("tipo") == 2 and not at.get("sigla"):   # as faces do IBGE trazem a sigla no nome da rodovia
                self._atribui(e, dict(sigla=f"{m[1]}-{m[2]}", jurisdicao=1 if m[1] == "BR" else 2), FACES)
                at = r["at"]
            if at.get("tipo") == 2 and not at.get("sigla"):
                if RUA.match(at.get("nome") or ""):        # rua com nome de rua não é estrada
                    at["tipo"], r["fonte"]["tipo"] = 5, FACES + "+imagem" if "Faces" in str(r["fonte"].get("nome")) else r["fonte"].get("tipo", "regra")
                    r["at"] = A.coerencia(at)
                elif at.get("revestimento") == 3:
                    self._anota(e, "asfaltada, mas a BC250 não traz rodovia aqui: conferir sigla e revestimento")
            if trilhos and not r["at"].get("nome") and not r["at"].get("sigla") and self._junto(self.rede.pts(e), trilhos, 30) >= .7:
                self._anota(e, "acompanha a ferrovia do IBGE: conferir se é via ou trilho")
