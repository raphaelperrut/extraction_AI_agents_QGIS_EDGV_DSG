# -*- coding: utf-8 -*-
"""O que o executor e o revisor da verificação final têm em comum: leitura de todas as camadas da EDGV na área, telas e janelas."""
import collections
import hashlib
import json
import os
import re

from qgis.core import (QgsGeometry, QgsMapLayerType, QgsProject, QgsRasterLayer, QgsRectangle)
from qgis.PyQt.QtCore import QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen

from . import geometria as G
from .base import SEM_GOOGLE, Tarefa, caixa_texto, leia, limpo
from .geometria import partes_area, partes_linha

VEG, URB, AGUA, SEM = "cobter_vegetacao_a", "cobter_area_edificada_a", "cobter_massa_dagua_a", "llp_area_sem_dados_a"
VIA, FER, DRE = "infra_via_deslocamento_l", "infra_ferrovia_l", "elemnat_trecho_drenagem_l"
CURVA, COTADO, OBRA, TSI = "elemnat_curva_nivel_l", "elemnat_ponto_cotado_p", "infra_elemento_viario_l", "elemnat_terreno_sujeito_inundacao_a"
CENTRO = {VEG: "centroide_vegetacao_p", URB: "centroide_area_edificada_p", AGUA: "centroide_massa_dagua_p", SEM: "centroide_area_sem_dados_p"}
DELIM = {VEG: "delimitador_vegetacao_l", URB: "delimitador_area_edificada_l", AGUA: "delimitador_massa_dagua_l", SEM: "delimitador_area_sem_dados_l"}
COR_COB = {VEG: (70, 170, 70), URB: (255, 150, 60), AGUA: (50, 120, 255), SEM: (150, 150, 150)}
FORA = ("aux_", "edicao_")  # camadas de apoio: não são conferidas


def dec(x, n=1):
    return f"{x:.{n}f}".replace(".", ",")


def r1(p):
    return (round(float(p[0]), 1), round(float(p[1]), 1))


def inteiro(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def letra(cam):
    """Cor de cada família nas telas."""
    if cam == VIA:
        return "R"
    if cam in (FER, OBRA):
        return "F"
    if cam.startswith("delimitador"):
        return "V"
    if cam == CURVA:
        return "C"
    if cam.startswith("elemnat_trecho") or "massa_dagua" in cam or "hidro" in cam or "ilha" in cam:
        return "H"
    if cam.startswith("constr"):
        return "E"
    if cam.startswith("infra"):
        return "N"
    return "O"


class Comum(Tarefa):
    """Lê todas as classes da EDGV Topo que estiverem no projeto. Cada feição tem o código camada/fid."""

    def _abre(self, pasta, escala):
        self.pasta = os.path.abspath(pasta)
        os.makedirs(self.pasta, exist_ok=True)
        self.par = leia("parametros.json")
        self.modelos = leia("modelo_edgv.json")
        self.est = dict(registro=[], camadas={}, revisao={}, vistas={}, imagem=None, teste=False, modelo=None)
        if os.path.exists(self._arq(self.ESTADO)):
            with open(self._arq(self.ESTADO), encoding="utf-8") as f:
                self.est.update(json.load(f))
        self.escala = int(escala or self.est.get("escala") or self.par["escala_padrao"])
        self.f = None

    @property
    def modelo(self):
        return self.modelos[self.est["modelo"]]

    # ============================================================ camadas
    @staticmethod
    def _tabela(c):
        """Nome da tabela da camada, mesmo que o operador tenha mudado o nome no projeto."""
        s = c.source()
        m = re.search(r"layername=([^|]+)", s) or re.search(r'table="[^"]*"\."([^"]+)"', s) or re.search(r'table="([^"]+)"', s)
        return m.group(1) if m else c.name()

    def _acha_camadas(self, trocas=None):
        nomes = {n for m in ("2.0", "1.4") for n in self.modelos[m]["camadas"]} | {"moldura"}
        out, repetidas = {}, []
        for c in QgsProject.instance().mapLayers().values():
            if c.type() != QgsMapLayerType.VectorLayer or not c.isValid():
                continue
            t = self._tabela(c)
            n = t if t in nomes else c.name() if c.name() in nomes else None
            if n is None:
                continue
            if n in out:
                a = QgsProject.instance().mapLayer(out[n])
                repetidas.append(n)
                if a.featureCount() >= c.featureCount():
                    continue
            out[n] = c.id()
        for n, ref in (trocas or {}).items():
            out[n] = self._camada(ref).id()
        return out, sorted(set(repetidas))

    def _cam(self, n):
        i = self.est["camadas"].get(n)
        return QgsProject.instance().mapLayer(i) if i else None

    def _definir(self, imagem, area, camadas, teste):
        cams, repetidas = self._acha_camadas(camadas)
        if not cams:
            return dict(erro="Nenhuma camada da EDGV Topo no projeto. Abra o banco da atividade.")
        if area is None:
            area = next((n for n in ("aux_moldura_a", "moldura", "aux_moldura_area_continua_a") if n in cams and QgsProject.instance().mapLayer(cams[n]).featureCount()), None)
            if area is None:
                return dict(erro="Diga a área de trabalho em area=... (camada, [xmin, ymin, xmax, ymax] em graus ou 'tela').")
            area = cams[area]
        elif isinstance(area, str) and area in cams:
            area = cams[area]
        if not self._le_area(area):
            return dict(erro="A área de trabalho está vazia.")
        try:
            im = self._camada(imagem) if imagem else None
        except ValueError as e:
            return dict(erro=str(e))
        if im is not None and self._do_google(im) and not teste:
            return dict(erro=SEM_GOOGLE)
        # a 2.0 pôs limite_legal nas vias e nos rios; sem essas camadas, as que só existem numa das versões decidem
        campos = [{f.name() for f in QgsProject.instance().mapLayer(cams[n]).fields()} for n in (VIA, DRE) if n in cams]
        antigo = not any("limite_legal" in c for c in campos) if campos else any(n in cams for n in ("llp_pais_a", "llp_unidade_federacao_a"))
        self.est.update(camadas=cams, teste=bool(teste), modelo="1.4" if antigo else "2.0", imagem=im.id() if im is not None else None, vistas={})
        self.est["revisao"] = {s: cams[f"aux_revisao_{s}"] for s in "pla" if f"aux_revisao_{s}" in cams}
        ref = self._cam(VEG) or self._cam(URB) or self._cam(AGUA) or QgsProject.instance().mapLayer(next(iter(cams.values())))
        self.est["exato"] = ref.crs().authid() or "EPSG:4674"
        r = {}
        if repetidas:
            r["camadas_repetidas"] = repetidas
        if im is None:
            r["falta_imagem"] = [c.name() for c in QgsProject.instance().mapLayers().values() if isinstance(c, QgsRasterLayer) and not self._do_google(c)] or \
                "Nenhuma imagem no projeto. Peça ao operador a ortoimagem ou o WMS."
        return r

    def _le_area(self, area):
        self._ae = None
        return super()._le_area(area)

    def _area_exata(self):
        """A área no sistema das camadas de cobertura, sem pontos no meio: é ela que tem de bater exata."""
        if getattr(self, "_ae", None) is None:
            g = QgsGeometry.fromWkt(self.est["area"])
            if self.est["exato"] != "EPSG:4674":
                g = g.densifyByDistance(0.0005)
                g.transform(self._tr("EPSG:4674", self.est["exato"]))
            self._ae = g
        return self._ae

    def _para_utm(self, g):
        g = QgsGeometry(g)
        g.transform(self._tr(self.est["exato"], self.est["crs"]))
        return g

    def _para_exato(self, g):
        g = QgsGeometry(g)
        g.transform(self._tr(self.est["crs"], self.est["exato"]))
        return g

    # ============================================================ feições
    def _ler(self, so=None):
        """Lê as feições da área. so: só estas camadas (as outras ficam como estavam). Cada uma: cam, fid, g (UTM), e (sistema exato), at."""
        if self.f is None or so is None:
            self.f, self.vazias, so = collections.OrderedDict(), [], None
        else:
            self.f = collections.OrderedDict((k, x) for k, x in self.f.items() if x["cam"] not in so)
            self.vazias = [k for k in self.vazias if k.split("/")[0] not in so]
        self._ind, self._cob = {}, None
        perto = self._area().buffer(2, 4)
        motor = QgsGeometry.createGeometryEngine(perto.constGet())
        motor.prepareGeometry()
        for n in self.est["camadas"]:
            if n.startswith(FORA) or n == "moldura" or so is not None and n not in so:
                continue
            c = self._cam(n)
            if c is None:
                raise ValueError(f"A camada {n} saiu do projeto. Abra-a e chame definir() de novo.")
            ex, ut = self._tr(c.crs(), self.est["exato"]), self._tr(self.est["exato"], self.est["crs"])
            muda = c.crs().authid() != self.est["exato"]
            nomes = c.fields().names()
            for f in c.getFeatures():
                k = f"{n}/{f.id()}"
                at = {a: limpo(v) for a, v in zip(nomes, f.attributes())}
                if not f.hasGeometry() or f.geometry().isEmpty():
                    self.vazias.append(k)
                    continue
                e = QgsGeometry(f.geometry())
                if muda:
                    e.transform(ex)
                g = QgsGeometry(e)
                g.transform(ut)
                if motor.intersects(g.constGet()):
                    self.f[k] = dict(k=k, cam=n, fid=f.id(), t={0: "p", 1: "l", 2: "a"}[int(g.type().value)], e=e, g=g, at=at)

    def _de(self, *cams):
        return [x for x in self.f.values() if x["cam"] in cams]

    def _indice(self, *cams):
        """(lista de feições, índice espacial) de um grupo de camadas."""
        if cams not in self._ind:
            l = self._de(*cams)
            self._ind[cams] = (l, G.indice([x["g"] for x in l]))
        return self._ind[cams]

    def _perto(self, g, d, *cams):
        """Feições destas camadas cujo retângulo está a até d metros da geometria."""
        l, s = self._indice(*cams)
        return [l[i] for i in sorted(s.intersects(g.boundingBox().buffered(d)))]

    def _campo(self, cam, campo):
        c = self._cam(cam)
        return c is not None and c.fields().indexOf(campo) >= 0

    def _dominio(self, cam, campo):
        for a in self.modelo["camadas"].get(cam, {}).get("atributos", []):
            if a["nome"] == campo and a.get("dominio"):
                d = self.modelo["dominios"].get(a["dominio"], {})
                return {int(k): v for k, v in d.items() if not a.get("valores") or int(k) in a["valores"]}
        return None

    def tipos(self, camada=VEG, campo="tipo"):
        """Códigos aceitos num atributo da EDGV."""
        d = self._dominio(camada, campo)
        return d if d is not None else dict(erro=f"{camada}.{campo} não tem lista de valores.")

    def _impressao(self):
        """Impressão digital das camadas da EDGV (geometria e atributos), para provar que nada mudou."""
        h = hashlib.sha256()
        for n, i in sorted(self.est["camadas"].items()):
            if n.startswith("aux_revisao"):
                continue
            h.update(n.encode())
            for f in sorted(self._cam(n).getFeatures(), key=lambda f: f.id()):
                h.update(repr((f.id(), [None if limpo(x) is None else str(x) for x in f.attributes()])).encode("utf-8"))
                h.update(bytes(f.geometry().asWkb()))
        return h.hexdigest()

    def _inventario(self):
        """O que há na área, por camada, e o que está vazio ou ausente do projeto."""
        n = collections.Counter(x["cam"] for x in self.f.values())
        pede = [k for k in self.modelo["camadas"] if not k.startswith(FORA)]
        return dict(feicoes=sum(n.values()), por_camada=dict(sorted(n.items())), vazias=[k for k in pede if k in self.est["camadas"] and not n[k]], ausentes=[k for k in pede if k not in self.est["camadas"]])

    # ================================================================ telas
    def _caminho(self, g, tela):
        c = QPainterPath()
        for p in partes_area(g):
            for a in p:
                c.moveTo(tela(a[0]))
                for q in a[1:]:
                    c.lineTo(tela(q))
        return c

    def _fundo(self, centro, lado, px):
        im = self._imagem()
        return self._render(centro[0], centro[1], lado, px, [im] if im is not None else [])

    def _pinta(self, P, centro, lado, px, ox=0, oy=0, cobertura=True, forte=55):
        """Cobertura terrestre em cor, sem nada nos buracos; linhas e pontos por cima. Devolve as feições visíveis."""
        ret = QgsRectangle(centro[0] - lado / 2, centro[1] - lado / 2, centro[0] + lado / 2, centro[1] + lado / 2)

        def tela(q):
            return QPointF(ox + (q[0] - centro[0] + lado / 2) * px / lado, oy + (centro[1] + lado / 2 - q[1]) * px / lado)
        P.save()
        P.setClipRect(QRectF(ox, oy, px, px))
        vis = []
        for x in self.f.values():
            if not x["g"].boundingBoxIntersects(ret):
                continue
            vis.append(x["k"])
            if x["cam"] in COR_COB:
                if cobertura:
                    P.fillPath(self._caminho(x["g"], tela), QBrush(QColor(*COR_COB[x["cam"]], forte)))
                P.setPen(QPen(QColor(*COR_COB[x["cam"]], 160), 1))
                P.drawPath(self._caminho(x["g"], tela))
                if x["cam"] == VEG:  # o código do tipo, na parte que aparece
                    g = x["g"].intersection(QgsGeometry.fromRect(ret.buffered(-lado * .03)))
                    if not g.isEmpty() and g.area() > (22 * lado / px) ** 2 * 1.5:
                        q = g.poleOfInaccessibility(lado / 100)[0].asPoint() if len(partes_area(g)) == 1 else g.pointOnSurface().asPoint()
                        q = tela((q.x(), q.y()))
                        s = str(inteiro(x["at"].get("tipo")))
                        caixa_texto(P, q.x() - 4 * len(s) - 3, q.y() - 7, 8 * len(s) + 7, 15, s, "#b0ffb0", 150)
        fs = []
        for k in vis:
            x = self.f[k]
            if x["cam"] in COR_COB or x["cam"].startswith("centroide"):
                continue
            if x["t"] == "p":
                q = (x["g"].asMultiPoint() if x["g"].isMultipart() else [x["g"].asPoint()])[0]
                P.setPen(QPen(QColor("#30ff60" if x["cam"] != COTADO else "#ffffff"), 1.6))
                P.drawEllipse(tela((q.x(), q.y())), 3.5, 3.5)
                if x["cam"] == COTADO:
                    P.setFont(QFont("Arial", 9, QFont.Weight.Bold))
                    P.drawText(tela((q.x(), q.y())) + QPointF(6, 4), str(inteiro(x["at"].get("cota"))))
            else:
                fs.append(("", letra(x["cam"]), "l", partes_linha(x["g"]) if x["t"] == "l" else [a for p in partes_area(x["g"]) for a in p]))
        P.restore()
        self._desenha(P, fs, centro, lado, px, ox, oy, ids=False, seta=False)
        return vis

    def _marca(self, P, itens, centro, lado, px, ox=0, oy=0):
        """Os problemas: contorno vermelho e número."""
        def tela(q):
            return QPointF(ox + (q[0] - centro[0] + lado / 2) * px / lado, oy + (centro[1] + lado / 2 - q[1]) * px / lado)
        P.save()
        P.setClipRect(QRectF(ox, oy, px, px))
        for x in itens:
            c = tela(x["centro"])
            if not (ox - 5 <= c.x() <= ox + px + 5 and oy - 5 <= c.y() <= oy + px + 5) and x["tipo"] == "p":
                continue
            P.setPen(QPen(QColor("#ff2020"), 2.2))
            if x["tipo"] == "p":
                P.drawEllipse(c, 11, 11)
            else:
                g = QgsGeometry.fromWkt(x["wkt"])
                for p in partes_linha(g) if x["tipo"] == "l" else [a for q in partes_area(g) for a in q]:
                    q = [tela(v) for v in p]
                    for a, b in zip(q, q[1:]):
                        P.drawLine(a, b)
                if g.length() * px / lado < 40:
                    P.drawEllipse(c, 14, 14)
            P.setFont(QFont("Arial", 9, QFont.Weight.Bold))
            s = str(x["n"])
            caixa_texto(P, c.x() + 12, c.y() - 18, 8 * len(s) + 7, 15, s, "#ffd0d0", 200)
        P.restore()

    def _tela_de(self, itens, centro, lado, px, nome, vetor=True):
        q = self._fundo(centro, lado, px)
        P = QPainter(q)
        P.setRenderHint(QPainter.RenderHint.Antialiasing)
        vis = self._pinta(P, centro, lado, px) if vetor else []
        self._marca(P, itens, centro, lado, px)
        P.end()
        arq, _ = self._tela(q, [], centro, lado, px, nome)
        return arq, vis

    def _ver(self, itens, janela, centro, lado, px, vetor):
        if janela:
            centro = self.janelas()["centros"].get(janela)
            if centro is None:
                return dict(erro=f"Janela desconhecida: {janela}")
            lado = lado or self.est["lado"] * 1.1
            if hasattr(self, "finalizar"):  # no executor, janela aberta conta como vista
                self.est["vistas"].setdefault(janela, "aberta")
        elif centro is None:
            b = self._area().boundingBox()
            centro, lado = (b.center().x(), b.center().y()), lado or max(b.width(), b.height()) * 1.04
        lado = float(lado or 600)
        m = lado / 2
        aqui = [x for x in itens if abs(x["centro"][0] - centro[0]) < m and abs(x["centro"][1] - centro[1]) < m]
        nome = f"vista_{janela or f'{centro[0]:.0f}_{centro[1]:.0f}_{lado:.0f}'}"
        arq, vis = self._tela_de(aqui, centro, lado, px, nome, vetor)
        n = collections.Counter(k.split("/")[0] for k in vis)
        return dict(arquivo=arq, vista=nome, metros_por_pixel=round(lado / px, 3), problemas=[dict(n=x["n"], cod=x["cod"], desc=x["desc"]) for x in aqui][:60], feicoes=dict(n))

    def _pranchas(self, itens, nome, colunas, linhas, px):
        """Folha com um quadro por problema: à esquerda com as camadas, à direita só a imagem."""
        from qgis.PyQt.QtGui import QImage
        from qgis.PyQt.QtCore import QRect
        larg = 2 * px + 6
        q = QImage(colunas * (larg + 8), linhas * (px + 40), QImage.Format.Format_RGB32)
        q.fill(QColor("#202020"))
        P = QPainter(q)
        P.setRenderHint(QPainter.RenderHint.Antialiasing)
        for i, x in enumerate(itens):
            ox, oy = (i % colunas) * (larg + 8), (i // colunas) * (px + 40)
            b = QgsGeometry.fromWkt(x["wkt"]).boundingBox()
            lado = min(2500.0, max(120.0, 1.5 * max(b.width(), b.height())))
            fundo = self._fundo(x["centro"], lado, px)
            for k in (0, 1):
                P.drawImage(QRect(ox + k * (px + 6), oy + 36, px, px), fundo)
            self._pinta(P, x["centro"], lado, px, ox, oy + 36, forte=70)
            self._marca(P, [x], x["centro"], lado, px, ox, oy + 36)
            P.setPen(QColor("white"))
            P.setFont(QFont("Arial", 9))
            P.drawText(QRectF(ox + 4, oy + 1, larg - 8, 34), int(Qt.TextFlag.TextWordWrap), f'{x["n"]}. {x["cod"]} ({lado:.0f} m) {x["desc"]}'[:230])
        P.end()
        arq = self._arq(nome + ".jpg")
        q.save(arq, "JPG", 88)
        return arq

    def feicao(self, k):
        """Atributos de uma feição, pelo código camada/fid, com o texto do domínio."""
        if self.f is None:
            self._ler()
        x = self.f.get(k)
        if not x:
            return dict(erro=f"Feição não encontrada na área: {k}")
        at = {}
        for a, v in x["at"].items():
            d = self._dominio(x["cam"], a)
            at[a] = f"{v} ({d[inteiro(v)]})" if d and inteiro(v) in d else v
        c = x["g"].pointOnSurface().asPoint() if x["t"] == "a" else x["g"].centroid().asPoint()
        return dict(feicao=k, centro=r1((c.x(), c.y())), area_m2=round(x["g"].area(), 1) if x["t"] == "a" else None, comprimento_m=round(x["g"].length(), 1) if x["t"] == "l" else None, atributos=at)
