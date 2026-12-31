# -*- coding: utf-8 -*-
"""Parte comum: estado na pasta, área, imagem e telas para o agente olhar."""
import concurrent.futures
import datetime
import hashlib
import json
import math
import os
import re
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import numpy as np
from qgis.core import (
    Qgis, QgsBlockingNetworkRequest, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsGeometry, QgsMapRendererParallelJob,
    QgsMapSettings, QgsPointXY, QgsProject, QgsRectangle, QgsVectorLayer, QgsFeature, NULL)
from qgis.PyQt.QtCore import QByteArray, QPointF, QRectF, QSize, Qt, QUrl
from qgis.PyQt.QtGui import QColor, QFont, QImage, QPainter, QPen, QPolygonF, QTransform
from qgis.PyQt.QtNetwork import QNetworkRequest

from .geometria import comprimento, ponto_em

AQUI = os.path.dirname(os.path.abspath(__file__))
GEO = "EPSG:4674"
CORES = dict(R="#ffe600", F="#ffffff", H="#00d5ff", A="#ff9f40", E="#30ff60", P="#ff50ff", D="#40c8ff", Q="#ffff30", N="#ffffff", O="#b0b0b0", L="#ff2fd0", G="#ff2020")


def leia(nome):
    with open(os.path.join(AQUI, "dados", nome), encoding="utf-8") as f:
        return json.load(f)


def limpo(v):
    return None if v is None or v == NULL else v


def busca(url, agente=b"QGIS inter_dsg"):
    """HTTP pela rede do QGIS (respeita o proxy e os certificados configurados nele)."""
    r = QNetworkRequest(QUrl(url))
    r.setRawHeader(QByteArray(b"User-Agent"), QByteArray(agente))
    r.setTransferTimeout(45000)
    b = QgsBlockingNetworkRequest()
    if b.get(r) != QgsBlockingNetworkRequest.ErrorCode.NoError:
        try:  # rede com proxy só nas variáveis de ambiente
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": agente.decode()}), timeout=30) as x:
                return x.read()
        except OSError:
            raise RuntimeError(f"Falha ao baixar {url.split('?')[0]}: {b.errorMessage()}")
    return bytes(b.reply().content())


CACHE = os.path.join(tempfile.gettempdir(), "inter_dsg_quadros")  # cada chamada do MCP pode ser um processo novo: o quadro baixado fica no disco


def _baixa_quadro(url):
    arq = os.path.join(CACHE, hashlib.sha1(url.encode()).hexdigest())
    if os.path.exists(arq):
        with open(arq, "rb") as f:
            return f.read()
    for k in range(5):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 QGIS"}), timeout=15) as r:
                b = r.read()
            os.makedirs(CACHE, exist_ok=True)
            tmp = f"{arq}.{os.getpid()}.{threading.get_ident()}"
            with open(tmp, "wb") as f:
                f.write(b)
            os.replace(tmp, arq)
            return b
        except urllib.error.HTTPError as x:
            if x.code == 404:
                return None  # 403 é o servidor pedindo calma: espera e tenta de novo
        except OSError:
            pass
        time.sleep(1.5 * 2 ** k)
    return None


def matriz(q):
    """QImage RGB32 -> matriz (linhas, colunas, 3) em R, G, B, uint8."""
    b = q.constBits()
    b.setsize(q.sizeInBytes())
    return np.frombuffer(bytes(b), np.uint8).reshape(q.height(), q.bytesPerLine() // 4, 4)[:, :q.width(), 2::-1].copy()


def imagem_de(m):
    """Matriz uint8 (linhas, colunas, 3) -> QImage."""
    m = np.ascontiguousarray(m)
    return QImage(m.tobytes(), m.shape[1], m.shape[0], 3 * m.shape[1], QImage.Format.Format_RGB888).convertToFormat(QImage.Format.Format_RGB32)


def caixa_texto(P, x, y, w, h, t, cor="white", fundo=170):
    P.fillRect(QRectF(x, y, w, h), QColor(0, 0, 0, fundo))
    P.setPen(QColor(cor))
    P.drawText(QRectF(x + 3, y, w - 3, h), int(Qt.AlignmentFlag.AlignVCenter), str(t))


class Tarefa:
    """Área, imagem e telas. O estado fica gravado na pasta, porque as variáveis não persistem entre chamadas."""
    ESTADO = "estado.json"

    def _arq(self, nome):
        return os.path.join(self.pasta, nome)

    def minimo(self, nome):
        """Valor em metros (ou m², se o nome acaba em mm2) no terreno."""
        k = self.escala / 1000.0
        return self.par[nome]["valor"] * (k * k if nome.endswith("mm2") else k)

    def _camada(self, ref):
        if hasattr(ref, "id"):
            return ref
        p = QgsProject.instance()
        l = [p.mapLayer(ref)] if ref and p.mapLayer(ref) else p.mapLayersByName(ref or "")
        if not l and ref and os.path.splitext(str(ref))[1]:  # veio o caminho do arquivo em vez do nome da camada
            alvo = os.path.normcase(os.path.abspath(str(ref)))
            l = [c for c in p.mapLayers().values() if os.path.normcase(os.path.abspath(c.source().split("|")[0])) == alvo]
            l = l if len(l) == 1 else []
        if not l:
            raise ValueError(f"Camada não encontrada no projeto: {ref}. Abertas: " + ", ".join(sorted(c.name() for c in p.mapLayers().values())[:30]))
        return l[0]

    def _tr(self, de, para):
        de, para = (QgsCoordinateReferenceSystem(x) if isinstance(x, str) else x for x in (de, para))
        return QgsCoordinateTransform(de, para, QgsProject.instance())

    def _registra(self, acao, dados):
        self.est["registro"].append(dict(hora=datetime.datetime.now().isoformat(timespec="seconds"), acao=acao, **dados))

    def _grava_estado(self):
        self.est["escala"] = self.escala
        tmp = self._arq(self.ESTADO + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.est, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self._arq(self.ESTADO))

    # ---------------------------------------------------------------- área
    def _le_area(self, area):
        if isinstance(area, str) and area == "tela":
            from qgis.utils import iface
            g = QgsGeometry.fromRect(iface.mapCanvas().extent())
            g.transform(self._tr(iface.mapCanvas().mapSettings().destinationCrs(), GEO))
        elif isinstance(area, (list, tuple)):
            g = QgsGeometry.fromRect(QgsRectangle(*area))
        else:
            c = self._camada(area)
            g = QgsGeometry.unaryUnion([f.geometry() for f in (list(c.selectedFeatures()) or list(c.getFeatures()))])
            g.transform(self._tr(c.crs(), GEO))
        if g.isEmpty():
            return False
        x = g.centroid().asPoint()
        self.est.update(crs=f"EPSG:{(31960 if x.y() < 0 else 31954) + int((x.x() + 180) // 6) + 1}", area=g.asWkt(12))
        self._a = None
        return True

    def _area(self):
        """Área em UTM. A moldura é reta em graus e curva em UTM: por isso os pontos no meio."""
        if getattr(self, "_a", None) is None:
            g = QgsGeometry.fromWkt(self.est["area"]).densifyByDistance(0.0005)
            g.transform(self._tr(GEO, self.est["crs"]))
            self._a = g
            self._borda_g = QgsGeometry(g.constGet().boundary())
            self._motor = QgsGeometry.createGeometryEngine(g.constGet())
            self._motor.prepareGeometry()
        return QgsGeometry(self._a)

    def _dentro(self, p):
        self._area()
        g = QgsGeometry.fromPointXY(QgsPointXY(*p))
        return self._motor.contains(g.constGet())

    def _borda(self, p):
        self._area()
        return self._borda_g.distance(QgsGeometry.fromPointXY(QgsPointXY(*p)))

    @staticmethod
    def _imagem_vedada(c):
        """Por que a camada não serve de imagem na produção, ou None. Vale arquivo local, WMS ou WMTS que o operador abriu no projeto."""
        if c.type() != Qgis.LayerType.Raster:
            return "não é imagem"
        fonte = urllib.parse.unquote(c.source())
        if c.providerType() == "gdal":
            if os.path.isfile(fonte) and os.path.splitext(fonte)[1].lower() in (".xml", ".wms", ".vrt"):  # descrição do GDAL que pode apontar para a internet
                with open(fonte, encoding="utf-8", errors="ignore") as f:
                    fonte += f.read(100000)
            remota = re.search(r"https?://[^\s<\"']*", fonte)
            google = remota and re.search(r"google|gstatic", remota[0], re.I)
        else:
            google = re.search(r"google|gstatic", fonte, re.I)
        if google or re.search(r"google\s*(sat|earth|maps|hyb|h[ií]b)", c.name(), re.I):
            return "é do Google, que serve só para teste e exemplo"
        if c.providerType() == "wms" and "type=xyz" in fonte or c.providerType() == "gdal" and re.search(r'Service name="(TMS|VirtualEarth|TiledWMS)"', fonte):
            return "é um serviço de blocos XYZ da internet, não um arquivo local nem um WMS"
        return None

    def _define_imagem(self, imagem, teste):
        """Guarda a imagem de trabalho. Devolve um erro se ela não serve."""
        c = self._camada(imagem)
        ruim = self._imagem_vedada(c)
        if ruim and (not teste or c.type() != Qgis.LayerType.Raster):
            return dict(erro=f"A imagem {c.name()} {ruim}. Peça ao operador uma ortoimagem em arquivo local ou um WMS aberto no projeto. Só se ele disser que é teste, use teste=True.")
        self.est["imagem"], self.est["imagem_teste"] = c.id(), f"{c.name()} {ruim}" if ruim else None
        return None

    def _imagem(self):
        """A camada de imagem. Confere de novo a cada uso, porque a camada pode ter sido trocada."""
        if not self.est["imagem"]:
            raise ValueError("Falta a imagem. Peça ao operador uma ortoimagem em arquivo local ou um WMS aberto no projeto e chame definir(imagem=...).")
        c = self._camada(self.est["imagem"])
        ruim = self._imagem_vedada(c)
        if ruim and not self.est.get("imagem_teste"):
            raise ValueError(f"A imagem {c.name()} {ruim}. Use uma ortoimagem local ou um WMS aberto no projeto.")
        return c

    def _texto_imagem(self):
        """Linha do relatório sobre a imagem usada."""
        c = QgsProject.instance().mapLayer(self.est["imagem"] or "")
        if self.est.get("imagem_teste"):
            return f"Imagem: {self.est['imagem_teste']}. **Trabalho de teste, não de produção.**"
        return f"Imagem: {c.name() if c else 'nenhuma'}."

    def janelas(self, lado=None):
        """Quadros que cobrem a área. Olhe todos."""
        lado = lado or self.est.get("lado") or 0.032 * self.escala
        b = self._area().boundingBox()
        nx, ny = max(1, math.ceil(b.width() / lado - 0.02)), max(1, math.ceil(b.height() / lado - 0.02))
        out = {}
        for j in range(ny):
            for i in range(nx):
                x0, y1 = b.xMinimum() + i * lado, b.yMaximum() - j * lado
                g = QgsGeometry.fromRect(QgsRectangle(x0, y1 - lado, x0 + lado, y1))
                if self._motor.intersects(g.constGet()):
                    out[f"{chr(65 + j) if j < 26 else 'Z' + str(j)}{i + 1}"] = (round(x0 + lado / 2, 1), round(y1 - lado / 2, 1))
        if self.est.get("lado") != lado:
            self.est.update(lado=lado, vistas={})
            self._grava_estado()
        por = [n for n in out if n not in self.est["vistas"]]
        return dict(total=len(out), por_ver=len(por), proximas=por[:12], lado_m=lado, centros=out)

    def marcar_vista(self, janelas, observacao=""):
        """Registra as janelas que você olhou de verdade."""
        for j in [janelas] if isinstance(janelas, str) else janelas:
            self.est["vistas"][j] = observacao or "conferida"
        self._grava_estado()
        return dict(janelas_por_ver=self.janelas()["proximas"])

    # -------------------------------------------------------------- imagem
    def _quadros(self, im, x, y, lado, px):
        """Monta a vista com os quadros de uma camada XYZ, baixados aqui mesmo.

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
        with concurrent.futures.ThreadPoolExecutor(4) as ex:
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
            if float((t == 0xFFFFFF).mean()) < 0.02:  # quadro que não chegou pela rede fica branco: tenta de novo
                break
            time.sleep(0.4 * (tentativa + 1))
        return q

    def _coord(self, p, vista):
        if not vista:
            return (float(p[0]), float(p[1]))
        x, y, lado, px = self.est["vista"][vista]
        return (x - lado / 2 + p[0] * lado / px, y + lado / 2 - p[1] * lado / px)

    def _desenha(self, P, feicoes, centro, lado, px, ox=0.0, oy=0.0, ids=True, grosso=2.0, seta=True):
        """feicoes: [(rótulo, letra, geometria 'p'|'l'|'a', [linhas ou anéis ou ponto])]. Devolve os rótulos visíveis."""
        esc, meia, vis = px / lado, lado / 2, []

        def tela(p):
            return QPointF(ox + (p[0] - centro[0] + meia) * esc, oy + (centro[1] + meia - p[1]) * esc)

        def fora(p):
            return max(q[0] for q in p) < centro[0] - meia or min(q[0] for q in p) > centro[0] + meia or \
                max(q[1] for q in p) < centro[1] - meia or min(q[1] for q in p) > centro[1] + meia
        P.save()
        P.setClipRect(QRectF(ox, oy, px, px))
        rot = []
        for nome, letra, t, partes in feicoes:
            cor = QColor(CORES.get(letra, "#ffffff"))
            if t == "p":
                if fora([partes]):
                    continue
                P.setPen(QPen(cor, grosso))
                q = tela(partes)
                P.drawEllipse(q, 7, 7)
                P.drawLine(QPointF(q.x() - 11, q.y()), QPointF(q.x() + 11, q.y()))
                rot.append((nome, QPointF(q.x() + 18, q.y() - 14)))
                continue
            for k, p in enumerate(partes):
                if len(p) < 2 or fora(p):
                    continue
                P.setPen(QPen(cor, grosso if letra in "LG" else 1.4))
                P.drawPolyline(QPolygonF([tela(q) for q in p]))
                if t == "l" and letra == "D" and seta:  # sentido do fluxo
                    L = comprimento(p)
                    for s in ([L / 2] if L < 900 else [L * .25, L * .75]):
                        q, an = ponto_em(p, s)
                        a = tela(q)
                        for w in (2.6, -2.6):
                            P.drawLine(a, QPointF(a.x() + 9 * math.cos(an + w), a.y() - 9 * math.sin(an + w)))
                    P.setPen(QPen(QColor("#ff8c00"), 1.5))
                    for q in (p[0], p[-1]):
                        P.drawEllipse(tela(q), 3, 3)
                if k:
                    continue
                L = comprimento(p)
                am = [ponto_em(p, L * i / 24)[0] for i in range(25)]
                am = [q for q in am if abs(q[0] - centro[0]) < meia * .95 and abs(q[1] - centro[1]) < meia * .95]
                if am:
                    rot.append((nome, tela(am[len(am) * 2 // 5])))
        P.setFont(QFont("Arial", 10, QFont.Weight.Bold))
        for nome, t in rot:
            vis.append(nome)
            if ids and str(nome) != "":
                w = 8 * len(str(nome)) + 6
                P.fillRect(QRectF(t.x() - w / 2, t.y() - 8, w, 16), QColor(0, 0, 0, 170))
                P.setPen(QColor("white"))
                P.drawText(QRectF(t.x() - w / 2, t.y() - 8, w, 16), int(Qt.AlignmentFlag.AlignCenter), str(nome))
        P.restore()
        return vis

    def _tela(self, base, feicoes, centro, lado, px, nome, ids=True):
        P = QPainter(base)
        P.setRenderHint(QPainter.RenderHint.Antialiasing)
        vis = self._desenha(P, feicoes, centro, lado, px, ids=ids)
        self._area()
        m = lado / 2
        g = self._borda_g.intersection(QgsGeometry.fromRect(QgsRectangle(centro[0] - m, centro[1] - m, centro[0] + m, centro[1] + m)))
        P.setPen(QPen(QColor("white"), 2))
        if not g.isEmpty() and g.type().value == 1:
            for p in (g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]):
                P.drawPolyline(QPolygonF([QPointF((q.x() - centro[0] + m) * px / lado, (centro[1] + m - q.y()) * px / lado) for q in p]))
        P.setFont(QFont("Arial", 8))
        for k in range(100, px, 100):
            caixa_texto(P, k - 14, 0, 30, 13, k, fundo=130)
            caixa_texto(P, 0, k - 6, 30, 13, k, fundo=130)
        P.end()
        png = self._arq(nome + ".jpg")
        base.save(png, "JPG", 88)
        self.est.setdefault("vista", {})[nome] = [centro[0], centro[1], lado, px]
        self._grava_estado()
        return png, vis

    def _memoria(self, nome, geom, crs, campos, feicoes, cor, larg):
        """Camada temporária no projeto, para o operador acompanhar na tela."""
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
            s.setSize(larg) if geom == "Point" else s.setWidth(larg) if geom == "LineString" else s.setOpacity(0.4)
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
