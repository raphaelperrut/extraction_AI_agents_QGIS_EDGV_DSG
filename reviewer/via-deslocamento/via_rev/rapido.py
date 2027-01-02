# -*- coding: utf-8 -*-
"""Revisão por perguntas: o programa roda as regras, compara com as fontes, separa o que é ruído e monta as figuras; o modelo responde
duas perguntas curtas; o programa grava as flags. Continua sem tocar nas vias.

    rapido_partida(fontes) -> perguntas 1    rapido_aplicar(respostas) -> pergunta 2 (confirmação de perto)    rapido_fechar(resposta) -> flags gravadas
"""
import collections
import json
import math
import os
import re
import statistics

from qgis.core import QgsExpression, QgsExpressionContext, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsVectorLayer, QgsWkbTypes
from qgis.PyQt.QtCore import QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QColor, QFont, QImage, QPainter, QPen, QPolygonF

from . import checagens as C
from . import nomes as N
from .imagem import _texto

AQUI = os.path.dirname(os.path.abspath(__file__))
PX = 1000                                                  # lado da figura de janela
POR_PERGUNTA = 12                                          # janelas em cada pergunta
TEXTO = ("N02", "A03", "A05", "F03", "A02")                # a imagem não responde: vão como texto
FACES = {"nome": "nullif(title(concat_ws(' ', NM_TIP_LOG, NM_TIT_LOG, NM_LOG)), 'Rua Sem Denominacao')"}


def _json_de(t):
    """O JSON da resposta, mesmo com texto ou cerca em volta."""
    if isinstance(t, (dict, list)):
        return t
    i = t.find("{")
    if i < 0:
        raise ValueError("resposta sem JSON")
    return json.JSONDecoder().raw_decode(t[i:])[0]


class Rapido:
    # ======================================================= o que é do programa
    def _pixel(self):
        """Tamanho do pixel da imagem no terreno, em metros (0 se não der para saber)."""
        c = self._imagem()
        if c.providerType() != "gdal":
            return 0.0
        y = QgsGeometry.fromWkt(self.est["area"]).centroid().asPoint().y()
        return c.rasterUnitsPerPixelX() * (111320 if c.crs().isGeographic() else math.cos(math.radians(y)) if c.crs().authid() == "EPSG:3857" else 1)

    def _fora(self, x, motivo):
        x.update(sit="descartado", motivo="programa: " + motivo)

    def _ja_tracada(self, p, nome, iv, perto):
        """A linha da fonte corre ao lado de uma via já traçada? Lado de quadra não é eixo: fica a meia rua dele, mais longe em avenida larga."""
        L, chave = C.comprimento(p), N.chave(nome) if nome else ""
        n = max(4, int(L // 10))
        bom = 0
        for k in range(n):
            q, a = C.ponto_em(p, L * (k + .5) / n)
            bom += any(abs((math.degrees(a - a2) + 90) % 180 - 90) < 30 and (d <= perto or chave and chave == N.chave(self.vias[f]["at"].get("nome"))) for d, f, _, _, a2 in iv.perto(q, 45))
        return bom >= .7 * n

    def _limpa_faltas(self, fontes):
        """Refaz a completude só com o que não corre ao lado de via já traçada, e tira o que não cabe na escala."""
        iv, fora = C.Indice([(f, v["pts"]) for f, v in self.vias.items()]), 0
        todas, soltas = [], []
        for k, (campos, nome) in fontes.items():
            c = self._camada(k)
            o = QgsVectorLayer(f"LineString?crs={c.crs().authid()}", "rapido_soltas", "memory")
            o.dataProvider().addAttributes(c.fields().toList())
            o.updateFields()
            ex, ctx, fs = QgsExpression(campos["nome"] if "(" in campos["nome"] else f'"{campos["nome"]}"'), QgsExpressionContext(), []
            ctx.setFields(c.fields())
            t, a = self._tr(c.crs(), self.est["crs"]), self._prepara_area()[1]
            for f in c.getFeatures():
                g = QgsGeometry(f.geometry())
                if g.isEmpty() or g.transform(t) != 0 or not a.intersects(g.constGet()):
                    continue
                ctx.setFeature(f)
                n = ex.evaluate(ctx)
                for p in g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]:
                    p = [(q.x(), q.y()) for q in p]
                    if len(p) < 2 or C.comprimento(p) == 0:
                        continue
                    todas.append((p, N.chave(str(n)) if n else ""))
                    if self._ja_tracada(p, str(n) if n else "", iv, 24 if campos is FACES else 40):
                        fora += 1
                        continue
                    soltas.append(todas[-1])
                    h = QgsFeature(o.fields())
                    h.setAttributes(f.attributes())
                    w = QgsGeometry.fromPolylineXY([QgsPointXY(*q) for q in p])
                    w.transform(self._tr(self.est["crs"], c.crs()))
                    h.setGeometry(w)
                    fs.append(h)
            o.dataProvider().addFeatures(fs)
            self.est["ap"] = [x for x in self.est["ap"] if not (x["cod"] == "F01" and x.get("fonte") == nome and x["sit"] == "triar")]
            if fs:
                QgsProject.instance().addMapLayer(o)
                so = nome + " "                            # nome próprio, para não apagar os nomes já comparados com a fonte inteira
                self.comparar_fonte(o.id(), campos, origem="oficial", nome=so)
                QgsProject.instance().removeMapLayer(o.id())
                self.est["ap"] = [x for x in self.est["ap"] if x.get("fonte") != so or x["cod"] == "F01"]
                for x in self.est["ap"]:
                    if x.get("fonte") == so:
                        x.update(fonte=nome, desc=x["desc"].replace(so, nome))
        self._dois_lados(todas, soltas)
        for x in self.est["ap"]:
            if x["sit"] != "triar":
                continue
            m = re.search(r"cerca de (\d+) m", x["desc"]) if x["cod"] == "F01" else None
            if m and int(m.group(1)) < .0008 * self.escala:
                self._fora(x, "curta demais para a escala (menos de 0,8 mm)")
            m = re.match(r"nome: (.+?); .+ diz (.+)$", x["desc"]) if x["cod"] == "F03" else None
            if m and N.chave(m.group(1)) == N.chave(m.group(2)):
                self._fora(x, "o mesmo nome, com outra grafia")
        return fora

    @staticmethod
    def _lados(ix, todas, p, chave, raio=60):
        """Para pontos ao longo da linha, a distância com sinal até as linhas da fonte de mesmo nome e mesma direção."""
        L = C.comprimento(p)
        n = max(3, int(L // 15))
        for k in range(n):
            q, a = C.ponto_em(p, L * (k + .5) / n)
            yield sorted((q2[0] - q[0]) * -math.sin(a) + (q2[1] - q[1]) * math.cos(a) for d, i, _, q2, a2 in ix.perto(q, raio)
                         if todas[i][1] == chave and abs((math.degrees(a - a2) + 90) % 180 - 90) < 20)

    @staticmethod
    def _junto(p, g, raio):
        """A maior parte da linha p corre ao lado de g, na mesma direção?"""
        L = C.comprimento(p)
        am = [C.ponto_em(p, L * (k + .5) / 10) for k in range(10)]
        return sum(t[0] <= raio and abs((math.degrees(a - t[3]) + 90) % 180 - 90) < 30 for q, a in am for t in [C.projeta(q, g)]) >= 6

    def _dois_lados(self, todas, soltas):
        """A fonte do IBGE traz os dois lados de cada rua. Com os dois lados, sabe-se por onde o eixo passa: serve para a rua que falta e para a linha deslocada."""
        ix = C.Indice([(i, t[0]) for i, t in enumerate(todas)])
        self._soltas = [t[0] for t in soltas]
        for x in self.est["ap"]:
            if x["cod"] != "F01" or x["sit"] != "triar":
                continue
            a = [(p, c) for p, c in soltas if c and (x["tipo"] == "a" and QgsGeometry.fromPolygonXY([[QgsPointXY(*q) for q in x["geom"]]]).contains(QgsPointXY(*C.ponto_em(p, C.comprimento(p) / 2)[0]))
                                                    or x["tipo"] == "l" and C.projeta(C.ponto_em(x["geom"], C.comprimento(x["geom"]) / 2)[0], p)[0] < 3)]
            v = [any(6 <= abs(d) <= 40 for d in l) for p, c in a for l in self._lados(ix, todas, p, c, 40)]
            if v and sum(v) >= .6 * len(v):
                x["desc"] += " (a fonte traz os dois lados da rua)"
        # os dois lados da mesma rua são uma falta só: fica o lado mais comprido
        l = sorted((x for x in self.est["ap"] if x["cod"] == "F01" and x["sit"] == "triar" and x["tipo"] == "l"), key=lambda x: -C.comprimento(x["geom"]))
        fica = []
        for x in l:
            rua = re.match(r"Falta via: (.+?), cerca de", x["desc"])
            if any(rua and rua.group(1) == n and self._junto(x["geom"], g, 45) for n, g in fica):
                self._fora(x, "o outro lado da mesma rua")
            else:
                fica.append((rua.group(1) if rua else None, x["geom"]))
        out = []
        for f in self._na_area():
            v = self.vias[f]
            c, L = N.chave(v["at"].get("nome")) if v["at"].get("nome") else "", C.comprimento(v["pts"])
            if not c or L < 40 or not self._dentro(C.ponto_em(v["pts"], L / 2)[0]):
                continue
            ds = []
            for l in self._lados(ix, todas, v["pts"], c):
                par = [(a, b) for a, b in zip(l, l[1:]) if 7 <= b - a <= 45]
                if par:
                    a, b = min(par, key=lambda t: abs(t[0] + t[1]))
                    ds.append(((a + b) / 2, a > 4 or b < -4))
            if len(ds) >= 3 and sum(t[1] for t in ds) >= .6 * len(ds):
                m = statistics.median(t[0] for t in ds if t[1])
                if abs(m) >= max(.3 * self.escala / 1000, 10):
                    out.append(dict(cod="I01", grav="confirmar", tipo="l", geom=v["pts"], vias=[f], desc=f"Linha fora da via: pelos dois lados da rua no IBGE, o eixo passa a cerca de {C._m(abs(m))} m"))
        self._fora_ibge = out

    def _destoa(self):
        """Revestimento e faixas que destoam do resto da mesma rua: nesta imagem não dá para ver, mas a rua inteira conta."""
        ruas, ja = collections.defaultdict(list), {(x["vias"][0], x.get("campo")) for x in self.est["ap"] if x["vias"]}
        for f in self._na_area():
            if self.vias[f]["at"].get("nome"):
                ruas[N.chave(self.vias[f]["at"]["nome"])].append(f)
        out = []
        for l in ruas.values():
            for k in ("revestimento", "nr_faixas") if len(l) > 1 else ():
                por = collections.Counter()
                for f in l:
                    por[self.vias[f]["at"].get(k)] += C.comprimento(self.vias[f]["pts"])
                v, m = por.most_common(1)[0]
                if len(por) < 2 or m < .6 * sum(por.values()):
                    continue
                for f in l:
                    at = self.vias[f]["at"]
                    if at.get(k) not in (v, None, "") and (f, k) not in ja and self._dentro(C.meio(self.vias[f]["pts"])):
                        out.append(dict(cod="A05", grav="confirmar", tipo="p", geom=C.meio(self.vias[f]["pts"]), vias=[f], campo=k,
                                        desc=f"{k}: {C._v(at[k])} neste trecho, mas {C._v(v)} no resto de {at['nome']}"))
        return out

    def _medir_firme(self):
        """Linha fora da via: só fica o que várias medidas da mesma via dizem, para o mesmo lado, acima do que a escala e o pixel deixam ver."""
        lim = max(self.par["fora_da_via_m"]["valor"], .2 * self.escala / 1000, 2 * self._pixel())
        por = collections.defaultdict(list)
        for x in self._perfis(self._na_area()):
            if x[6] >= 1.0 and self._dentro((x[1], x[2])):
                por[x[0]].append(x)
        out = getattr(self, "_fora_ibge", [])
        ja = {x["vias"][0] for x in out}
        for f, l in por.items():
            if f in ja:
                continue
            o = [x[5] for x in l]
            m = statistics.median(o)
            if len(l) >= 2 and abs(m) >= lim and sum(abs(v - m) <= 3 for v in o) >= .7 * len(l):
                x = min(l, key=lambda x: abs(x[5] - m))
                out.append(dict(cod="I01", grav="confirmar", tipo="p", geom=(x[1], x[2]), vias=[f], desc=f"Linha fora da via: cerca de {C._m(abs(m))} m de desvio na imagem"))
        self._entra(out, "I")
        return len(out)

    # ================================================================== figuras
    def _quadros_area(self):
        """Janelas que cobrem a área: {nome: (x, y, lado)}. Fica perto do lado de sempre, sem janela de sobra."""
        b = self._area().boundingBox()
        lado = self._lado()
        nx, ny = (max(1, math.ceil(v / lado - .25)) for v in (b.width(), b.height()))
        lado = max(b.width() / nx, b.height() / ny) * 1.04
        eng = self._prepara_area()[1]
        out = {}
        for j in range(ny):
            for i in range(nx):
                x, y = b.xMinimum() + b.width() * (i + .5) / nx, b.yMaximum() - b.height() * (j + .5) / ny
                g = QgsGeometry.fromPointXY(QgsPointXY(x, y)).buffer(lado / 2, 1)   # a variável segura a geometria
                if eng.intersects(g.constGet()):
                    out[f"{chr(65 + j)}{i + 1}"] = (x, y, lado)
        return out

    def _malha(self, P, c, lado, px, ox=0, oy=0, larg=2):
        """Vias sem número. Amarelo = pavimentada, ciano = sem pavimento, magenta = rodovia, branco tracejado = ponte, viaduto ou túnel."""
        e, m = px / lado, lado / 2
        t = lambda p: QPointF(ox + (p[0] - c[0] + m) * e, oy + (c[1] + m - p[1]) * e)
        P.save()
        P.setClipRect(QRectF(ox, oy, px, px))
        for v in self.vias.values():
            p, a = v["pts"], v["at"]
            cor = "#ff2fd0" if a.get("tipo") in (2, 4) else "#00e5ff" if a.get("revestimento") in (1, 2) else "#ffe600"
            P.setPen(QPen(QColor(cor), larg))
            P.drawPolyline(QPolygonF([t(q) for q in p]))
            if C._obra(v):
                P.setPen(QPen(QColor("white"), larg + 1, Qt.PenStyle.DashLine))
                P.drawPolyline(QPolygonF([t(q) for q in p]))
        for v in self.outras.values():
            P.setPen(QPen(QColor("#ff8c00"), larg + 1, Qt.PenStyle.DashLine))
            P.drawPolyline(QPolygonF([t(q) for q in v["pts"]]))
        P.restore()

    def _moldura(self, P, c, lado, px, ox=0, oy=0):
        m, e = lado / 2, px / lado
        g = self._prepara_area()[2].intersection(QgsGeometry.fromRect(QgsGeometry.fromPointXY(QgsPointXY(*c)).buffer(m, 1).boundingBox()))
        P.setPen(QPen(QColor("#ff0000"), 2))
        for p in ([] if g.isEmpty() else g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]):
            P.drawPolyline(QPolygonF([QPointF(ox + (q.x() - c[0] + m) * e, oy + (c[1] + m - q.y()) * e) for q in p]))

    def _fig_janela(self, nome, c):
        x, y, lado = c
        im = self._render(x, y, lado, PX, [self._imagem()])
        out = []
        for que in ("limpo", "vias"):
            q = im.copy()
            P = QPainter(q)
            P.setRenderHint(QPainter.RenderHint.Antialiasing)
            if que == "vias":
                self._malha(P, (x, y), lado, PX)
            self._moldura(P, (x, y), lado, PX)
            P.setFont(QFont("Arial", 9))
            P.setPen(QPen(QColor(255, 255, 255, 90), 1))
            for k in range(100, PX, 100):
                P.drawLine(k, 0, k, PX)
                P.drawLine(0, k, PX, k)
            for k in range(100, PX, 100):
                _texto(P, k - 14, 0, 30, 14, str(k), fundo=130)
                _texto(P, 0, k - 7, 30, 14, str(k), fundo=130)
            P.end()
            a = self._arq(f"{nome}_{que}.png")
            q.save(a)
            out.append(a)
        return out

    def _painel(self, casos, arq, colunas=4, px=330):
        """Um caso por quadro, com o alvo em vermelho. casos: [(número, tipo, geom)]."""
        tot = QImage(px * colunas, px * math.ceil(len(casos) / colunas), QImage.Format.Format_RGB32)
        tot.fill(QColor("black"))
        P = QPainter(tot)
        P.setRenderHint(QPainter.RenderHint.Antialiasing)
        piso = max(260.0, 60 * self._pixel())
        for i, (n, tipo, g) in enumerate(casos):
            ox, oy = (i % colunas) * px, (i // colunas) * px
            if tipo == "p":
                c, lado = tuple(g), piso
            else:
                xs, ys = [q[0] for q in g], [q[1] for q in g]
                c, lado = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2), min(900.0, max(piso, 1.5 * max(max(xs) - min(xs), max(ys) - min(ys))))
            q = max(40, min(px, int(lado / (self._pixel() or 1) * 1.5)))     # ampliação suave: quadriculado de pixel atrapalha a leitura
            P.drawImage(ox, oy, self._render(c[0], c[1], lado, q, [self._imagem()]).scaled(px, px, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation))
            self._malha(P, c, lado, px, ox, oy, 1)
            self._moldura(P, c, lado, px, ox, oy)
            e, m = px / lado, lado / 2
            t = lambda p: QPointF(ox + (p[0] - c[0] + m) * e, oy + (c[1] + m - p[1]) * e)
            P.save()
            P.setClipRect(QRectF(ox, oy, px, px))
            P.setPen(QPen(QColor("#ff0000"), 2, Qt.PenStyle.SolidLine if tipo == "p" else Qt.PenStyle.DashLine))
            if tipo == "p":
                P.drawEllipse(t(g), 16, 16)
            else:
                den = [l for l in getattr(self, "_soltas", []) if tipo == "a" and QgsGeometry.fromPolygonXY([[QgsPointXY(*q) for q in g]]).buffer(3, 2).contains(QgsPointXY(*C.ponto_em(l, C.comprimento(l) / 2)[0]))]
                for l in den or [g]:
                    P.drawPolyline(QPolygonF([t(q) for q in l]))
            P.restore()
            P.setFont(QFont("Arial", 10, QFont.Weight.Bold))
            _texto(P, ox, oy, 120, 18, f"{n}   {lado:.0f} m", "#ffe600", 255)
            P.setPen(QPen(QColor("black"), 3))
            P.drawRect(QRectF(ox, oy, px, px))
        P.end()
        tot.save(self._arq(arq))
        return self._arq(arq)

    # ================================================================== perguntas
    def rapido_partida(self, fontes=None):
        """Regras, fontes e medida; descarta o que é ruído e monta a pergunta 1 (uma a cada 12 janelas). fontes: {camada: (campos, nome)}; sem nada, acha as do IBGE abertas."""
        self.verificar()
        if fontes is None:
            fontes = self._fontes_do_ibge()
        for k, (campos, nome) in fontes.items():
            r = self.comparar_fonte(k, campos, origem="oficial", nome=nome)
            if "erro" in r:
                return r
        fora = self._limpa_faltas(fontes)
        self._medir_firme()
        novos = self._destoa()
        self._entra([x for x in self.est["ap"] if x["cod"] == "A05"] + novos, ["A05"])
        q = self._quadros_area()
        self.est["rapido"] = dict(quadros=q, novos=[], fontes=[v[1] for v in fontes.values()])
        ab = [l[0] for l in self._abertos()]
        fig = [x for x in ab if x["cod"] not in TEXTO]
        # um texto por assunto: a mesma troca de nome em dez trechos da rua é uma pergunta
        txt = collections.OrderedDict()
        for x in ab:
            if x["cod"] in TEXTO:
                nome = self._feicao(x["vias"][0])["at"].get("nome") if x["vias"] else None
                txt.setdefault((x["cod"], x["desc"], nome if x["cod"] == "F03" else None), []).append(x["n"])
        self.est["rapido"]["textos"] = {str(l[0]): l for l in txt.values()}
        nomes = list(q)
        lotes = [nomes[i:i + POR_PERGUNTA] for i in range(0, len(nomes), POR_PERGUNTA)]
        out = []
        for i, l in enumerate(lotes):
            f = [a for n in l for a in self._fig_janela(n, q[n])]
            T = ["Janelas: " + ", ".join(f"{n} (lado {q[n][2]:.0f} m)" for n in l)]
            if i == 0:
                for k in range(0, len(fig), 16):
                    f.append(self._painel([(x["n"], x["tipo"], x["geom"]) for x in fig[k:k + 16]], f"casos_{k // 16 + 1}.png"))
                T += ["", "Casos com figura (casos_*.png):"] + ([f"{x['n']}: {x['desc']}" for x in fig] or ["nenhum"])
                T += ["", "Casos só de texto:"] + ([f"{g[0]}: {d}" + (f" ({len(g)} trechos)" if len(g) > 1 else "") for (_, d, _), g in txt.items()] or ["nenhum"])
            out.append(dict(texto=self._instrucao(1) + "\n\n" + "\n".join(T), figuras=f))
        self._guardar("rapido_partida", casos=len(fig), textos=len(txt), janelas=len(nomes))
        return dict(perguntas=out, fontes=self.est["rapido"]["fontes"], casos=len(fig), textos=len(txt), janelas=len(nomes), ja_tracadas=fora, descartados_pelo_programa=sum(str(x.get("motivo")).startswith("programa") for x in self.est["ap"]))

    @staticmethod
    def _fontes_do_ibge():
        """As camadas do IBGE abertas no projeto, reconhecidas pelos campos (faces) ou pelo nome (BC250), com qualquer nome de arquivo."""
        out, bc = {}, {}
        for c in QgsProject.instance().mapLayers().values():
            if not isinstance(c, QgsVectorLayer) or c.geometryType() != QgsWkbTypes.GeometryType.LineGeometry:
                continue
            campos, n = {f.name() for f in c.fields()}, c.name().lower()
            if {"NM_TIP_LOG", "NM_TIT_LOG", "NM_LOG"} <= campos:
                out[c.name()] = (FACES, "IBGE Faces de Logradouros 2022")
            elif "bc250" in n and "nome" in campos and ("via_deslocamento" in n or "trecho_rodoviario" in n):
                bc["via" if "via_deslocamento" in n else "trecho"] = c.name()
        if bc:                                             # as duas trazem as mesmas vias: uma basta
            out[bc.get("via") or bc["trecho"]] = ({"nome": "nome"}, "IBGE BC250 2025")
        return out

    def _instrucao(self, k):
        with open(os.path.join(AQUI, "dados", f"rapido_{k}.md"), encoding="utf-8") as f:
            t = f.read().strip()
        d = self.minimo("ponta_solta_min_mm")
        return t.replace("{escala}", f"{self.escala:,}".replace(",", ".")).replace("{minimo}", f"{d:.0f}").replace("{desvio}", f"{max(.3 * self.escala / 1000, 3 * self._pixel()):.0f}").replace("{pixel}", f"{self._pixel():.1f}")

    def _casos(self, j):
        """Aplica as decisões {n: "erro" | "nao" | "duvida" | [decisão, texto]}."""
        por, tx = {x["n"]: x for x in self.est["ap"]}, self.est["rapido"]["textos"]
        for n, d in (j.get("casos") or {}).items():
            d, t = (d[0], str(d[1])[:200]) if isinstance(d, list) and len(d) > 1 else (d[0] if isinstance(d, list) else d, None)
            ns = tx.get(str(n)) or ([int(n)] if str(n).isdigit() and int(n) in por else [])
            if not ns or d not in ("erro", "nao", "duvida"):
                continue
            if d == "nao":
                self._decide(ns, "descartado", t or "não é erro, pela imagem ou pelo texto")
            elif d == "erro":
                self._decide(ns, "flag", "conferido")
                if t:
                    for k in ns:
                        por[k]["desc"] = f"{por[k]['desc']} ({t})"[:250]
            # dúvida fica por triar: sai na flag como "Confirmar"

    def rapido_aplicar(self, respostas):
        """Junta as respostas da pergunta 1. Devolve a pergunta 2, com o que o modelo apontou, ou nenhuma."""
        R, ruins = self.est["rapido"], []
        R["novos"] = []
        for t in respostas if isinstance(respostas, list) else [respostas]:
            j = _json_de(t)
            self._casos(j)
            for a in j.get("achados") or []:
                try:
                    x0, y0, lado = R["quadros"][a["janela"]]
                    g = [(x0 - lado / 2 + float(p[0]) * lado / PX, y0 + lado / 2 - float(p[1]) * lado / PX) for p in a["pontos"]]
                    if a["que"] not in ("falta", "fora", "sobra", "atributo", "outro") or a["que"] != "atributo" and a["que"] != "outro" and len(g) < 2:
                        raise ValueError
                except (KeyError, TypeError, ValueError, IndexError):
                    ruins.append(a)
                    continue
                n = self._novo(a["que"], g, str(a.get("texto") or "")[:160])
                if n:
                    R["novos"].append(dict(n, k=len(R["novos"]) + 1))
        self._guardar("rapido_aplicar", achados=len(R["novos"]), ilegiveis=ruins[:20])
        if not R["novos"]:
            return dict(perguntas=[], achados=0, ilegiveis=len(ruins))
        f = [self._painel([(x["k"], "l" if len(x["geom"]) > 1 else "p", x["geom"] if len(x["geom"]) > 1 else x["geom"][0]) for x in R["novos"][k:k + 9]], f"achados_{k // 9 + 1}.png", 3, 440) for k in range(0, len(R["novos"]), 9)]
        L = [f"{x['k']}: {x['desc']}" for x in R["novos"]]
        return dict(perguntas=[dict(texto=self._instrucao(2) + "\n\nAchados:\n" + "\n".join(L), figuras=f)], achados=len(R["novos"]), ilegiveis=len(ruins))

    def _novo(self, que, g, texto):
        """Um achado do modelo, conferido com a malha: falta que já tem via em cima, ou fora/sobra sem via embaixo, não entra."""
        iv = C.Indice([(f, v["pts"]) for f, v in self.vias.items()])
        if not any(self._dentro(q) for q in g):
            return None
        L = C.comprimento(g) if len(g) > 1 else 0
        am = [C.ponto_em(g, L * (k + .5) / 12) for k in range(12)] if L else [(g[0], None)]
        votos = collections.Counter()
        for q, a in am:
            v = [(d, f) for d, f, _, _, a2 in iv.perto(q, 30) if a is None or abs((math.degrees(a - a2) + 90) % 180 - 90) < 30]
            if v:
                votos[min(v)[1]] += 1
        if que == "falta":
            if sum(votos.values()) >= 8:
                return None                                # já há via ali, a menos de 30 m e na mesma direção
            ligadas = sum(bool(iv.perto(q, 40)) or self._borda(q) <= 40 for q in (g[0], g[-1]))
            pontas = collections.Counter((round(q[0]), round(q[1])) for v in self.vias.values() for q in (v["pts"][0], v["pts"][-1]))
            completa = any(n == 1 and min(math.dist(e, q) for q in (g[0], g[-1])) <= 40 for e, n in pontas.items()) and L >= .0008 * self.escala
            if ligadas < 2 and L < self.minimo("ponta_solta_min_mm") and not completa:
                return None                                # sem saída menor que o mínimo: não extrair está certo; completar via já traçada, não
            return dict(que=que, geom=g, vias=[], desc=f"Falta via, cerca de {L:.0f} m" + (f": {texto}" if texto else ""))
        vias = [f for f, n in votos.most_common(4) if n >= 2 or len(am) == 1]
        if not vias:
            return None
        d = dict(fora="Linha fora da via na imagem", sobra="Via que não se vê na imagem", atributo="Atributo não bate com a imagem", outro="Conferir")[que]
        campo = next((c for c in ("revestimento", "tipo_elemento_viario", "nr_pistas", "canteiro_divisorio", "tipo", "situacao_fisica") if c in texto), None) if que == "atributo" else None
        if que == "atributo" and not campo:
            campo = "revestimento" if re.search(r"terra|asfalt|paviment", texto, re.I) else "tipo_elemento_viario" if re.search(r"ponte|viaduto|t[úu]nel", texto, re.I) else None
        return dict(que=que, geom=g, vias=vias, campo=campo, desc=(f"{campo}: " if campo else d + (": " if texto else "")) + texto)

    def rapido_fechar(self, resposta=None, salvar=True):
        """Grava só o que a segunda olhada manteve. Dúvida sai como pergunta."""
        R = self.est["rapido"]
        j = _json_de(resposta) if resposta else {}
        d = {str(k): (v[0] if isinstance(v, list) else v) for k, v in (j.get("achados") or {}).items()}
        for x in R["novos"]:
            s = d.get(str(x["k"]), "duvida")
            if s == "nao":
                continue
            desc = ("Confirmar: " if s == "duvida" else "") + x["desc"]
            g = x["geom"]
            if x["que"] == "falta":
                # a fonte já apontou esta rua: uma flag só
                if any(y["cod"] == "F01" and y["sit"] in ("flag", "triar") and (self._junto(g, y["geom"], 30) if y["tipo"] == "l" else
                       QgsGeometry.fromPolylineXY([QgsPointXY(*q) for q in g]).intersection(QgsGeometry.fromPolygonXY([[QgsPointXY(*q) for q in y["geom"]]]).buffer(15, 4)).length() > .6 * C.comprimento(g)) for y in self.est["ap"]):
                    continue
                self.apontar(desc, linha=g)
            else:
                v = x["vias"][0]
                p = g[len(g) // 2] if len(g) != 2 else ((g[0][0] + g[1][0]) / 2, (g[0][1] + g[1][1]) / 2)
                q = C.projeta(p, self._feicao(v)["pts"])[2]
                self.apontar(desc, ponto=list(q), vias=x["vias"][:1] if x.get("campo") else x["vias"], campo=x.get("campo"))
        # a mesma dúvida de atributo em vários trechos é uma flag só, com todas as vias
        iguais = collections.defaultdict(list)
        for x in self.est["ap"]:
            if x["cod"] == "A03" and x["sit"] == "triar":
                iguais[x["desc"]].append(x)
        for l in iguais.values():
            if len(l) > 1:
                l[0]["vias"] = sorted({v for x in l for v in x["vias"]})
                l[0]["desc"] += f" ({len(l)} trechos)"
                for x in l[1:]:
                    self._fora(x, "repetido: junto com o primeiro trecho")
        for n in self.janelas()["centros"]:
            self.est["vistas"][n] = "conferida"
        return self.gravar_flags(mesmo_com_pendencias=True, salvar=salvar)
