# -*- coding: utf-8 -*-
"""Parte comum: estado na pasta, área, imagem e telas para o agente olhar."""
import concurrent.futures
import datetime
import json
import math
import os
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

import numpy as np
from qgis.core import (
    Qgis, QgsBlockingNetworkRequest, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsGeometry, QgsMapRendererParallelJob,
    QgsMapSettings, QgsPointXY, QgsProject, QgsRasterLayer, QgsRectangle, QgsVectorLayer, QgsFeature, QgsWkbTypes, NULL)
from qgis.PyQt.QtCore import QByteArray, QPointF, QRectF, QSize, Qt, QUrl
from qgis.PyQt.QtGui import QColor, QFont, QImage, QPainter, QPen, QPolygonF, QTransform
from qgis.PyQt.QtNetwork import QNetworkRequest

from .faces import comprimento, ponto_em

AQUI = os.path.dirname(os.path.abspath(__file__))
GEO = "EPSG:4674"
GOOGLE = "type=xyz&url=https://mt1.google.com/vt/lyrs%3Ds%26x%3D{x}%26y%3D{y}%26z%3D{z}&zmin=0&zmax=20"
FONTES = dict(operador=0, oficial=1, carta=2, nao_oficial=3)          # nos atributos, vale o número menor
NOME_FONTE = dict(operador="operador", oficial="dado oficial", carta="carta antiga do Exército", nao_oficial="dado não oficial")
CORES = dict(R="#ffe600", F="#ffffff", H="#00d5ff", O="#b0b0b0", L="#ff2fd0", G="#ff2020")


def leia(nome):
    with open(os.path.join(AQUI, "dados", nome), encoding="utf-8") as f:
        return json.load(f)


def tipo_imagem(c):
    """(o que é a imagem, serve para produção). Produção: arquivo local ou WMS/WMTS que o operador abriu no projeto."""
    s, prov = urllib.parse.unquote(urllib.parse.unquote(c.source())), c.providerType()
    arq = s.split("|")[0]
    if prov == "gdal" and arq.lower().endswith((".xml", ".vrt")) and os.path.isfile(arq):  # o arquivo pode só apontar para um servidor
        with open(arq, encoding="utf-8", errors="ignore") as f:
            s += f.read(200000)
    s = s.lower()
    if re.search(r"google\w*\.|gstatic\.", s) or "google" in os.path.basename(arq).lower():
        return "Google", False
    if "openstreetmap" in s:
        return "OpenStreetMap", False
    if prov == "wms":
        if "type=mbtiles" in s:
            return "arquivo local", True
        return ("quadros XYZ da internet", False) if "type=xyz" in s else ("WMS", True)
    if prov == "gdal":
        remota = re.search(r"https?://|/vsi(curl|s3|gs|az)|<gdal_wms", s)
        return ("imagem da internet", False) if remota else ("arquivo local", True)
    return ("banco de imagens", True) if prov == "postgresraster" else (prov, False)


def eh_osm(c):
    """A camada vem do OpenStreetMap? Reconhece pelos campos, pelo nome e pela origem."""
    campos = {n.lower() for n in c.fields().names()}
    onde = " ".join([c.name(), os.path.basename(c.source().split("|")[0]), *re.findall(r"layername=([^|]+)", c.source())]).lower()
    return bool(campos & {"osm_id", "osm_way_id", "osm_type", "full_id", "@id"} or re.search(r"(^|[^a-z])osm([^a-z]|$)", onde)
                or re.search(r"openstreetmap|overpass|geofabrik", c.source().lower() + onde))


def eh_curva(c):
    """A camada é de curva de nível ou batimétrica? Reconhece pelo nome e pelos campos."""
    if c.type() != Qgis.LayerType.Vector or c.geometryType() != QgsWkbTypes.GeometryType.LineGeometry:
        return False
    onde = " ".join([c.name(), os.path.basename(c.source().split("|")[0]), *re.findall(r"layername=([^|]+)", c.source())]).lower()
    onde = "".join(x for x in unicodedata.normalize("NFD", onde) if unicodedata.category(x) != "Mn")
    return bool(re.search(r"curvas?[ _-]*(de[ _-]*)?(nivel|batimetrica|mestra)|isolinha|isoipsa|contour", onde) or {"cota", "indice"} <= {n.lower() for n in c.fields().names()})


def limpo(v):
    return None if v is None or v == NULL else v


def busca(url, agente=b"QGIS area_edificada_dsg"):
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


_QUADROS = {}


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

    def _usa_imagem(self, c, teste=False):
        """Adota a imagem. Devolve um erro se ela não serve para produção e o operador não disse que é teste."""
        tipo, serve = tipo_imagem(c)
        if tipo == "OpenStreetMap":
            return dict(erro="O mapa do OpenStreetMap não é imagem para extração. Peça ao operador a imagem local ou o WMS.")
        if not serve and not teste:
            return dict(erro=f"{c.name()}: {tipo}. Na produção só vale arquivo local ou WMS que o operador abriu no projeto; peça a ele. Só se ele disser que é um teste, use teste=True.")
        ja = self.est.setdefault("imagens", [])
        if any(x["teste"] == serve for x in ja):
            return dict(erro="Esta pasta de trabalho já usou imagem de " + ("teste" if serve else "produção") + ". Não misture: comece outra pasta.")
        if not any(x["nome"] == c.name() and x["tipo"] == tipo for x in ja):
            ja.append(dict(nome=c.name(), tipo=tipo, teste=not serve))
        self.est["imagem"] = c.id()
        return None

    def _imagem(self):
        """A camada de imagem em uso, conferida."""
        if not self.est["imagem"]:
            raise ValueError("Falta a imagem. Peça ao operador que abra no projeto a imagem local ou o WMS e chame definir(imagem=...).")
        c = self._camada(self.est["imagem"])
        r = self._usa_imagem(c, any(x["teste"] for x in self.est.get("imagens", [])))
        if r:
            raise ValueError(r["erro"])
        return c

    def _em_teste(self):
        return any(x["teste"] for x in self.est.get("imagens", []))

    def _texto_imagem(self):
        """Linhas do relatório sobre a imagem."""
        l = self.est.get("imagens", [])
        t = ["Imagem: " + ("; ".join(f'{x["nome"]} ({x["tipo"]})' for x in l) or "nenhuma") + "."]
        return t + (["", "**TESTE: a imagem não é de produção. Não use este resultado como produto.**"] if self._em_teste() else [])

    def imagem_google(self, teste=False):
        """Só para teste e exemplo: carrega o Google Satellite. Na produção, use a imagem do projeto."""
        if not teste:
            return dict(erro="O Google Satellite não serve para produção. Peça ao operador a imagem local ou o WMS. Só se ele disser que é um teste, use imagem_google(teste=True).")
        c = QgsRasterLayer(GOOGLE, "Google Satellite", "wms")
        if not c.isValid():
            return dict(erro="Não foi possível abrir o Google Satellite.")
        r = self._usa_imagem(c, True)
        if r:
            return r
        QgsProject.instance().addMapLayer(c)
        self._grava_estado()
        return dict(camada=c.id(), aviso="Imagem só de teste: o relatório e a gravação vão dizer isso.")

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
