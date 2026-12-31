# -*- coding: utf-8 -*-
"""O que o executor e o revisor de topônimos têm em comum: leitura do banco, fontes de nomes, carta antiga, relevo, regras e desenho."""
import collections
import json
import math
import os
import re
import urllib.error
import urllib.request

from qgis.core import QgsBlockingNetworkRequest, QgsFeatureRequest, QgsGeometry, QgsHillshadeRenderer, QgsPointXY, QgsProject, QgsRectangle
from qgis.PyQt.QtCore import QByteArray, QMetaType, QPointF, QRectF, Qt, QUrl
from qgis.PyQt.QtGui import QColor, QFont, QFontMetricsF, QImage, QPainter, QPen, QPolygonF
from qgis.PyQt.QtNetwork import QNetworkRequest

from . import nomes as N
from .base import Tarefa, caixa_texto, limpo
from .geometria import comprimento, indice, linha, partes_area, partes_linha, ponto, ponto_em, une

TIPO = dict(varchar=QMetaType.Type.QString, smallint=QMetaType.Type.Int, integer=QMetaType.Type.Int, real=QMetaType.Type.Double)
CAMADAS = {("L", "p"): "llp_localidade_p", ("L", "a"): "llp_localidade_a", ("R", "p"): "elemnat_toponimo_fisiografico_natural_p", ("R", "l"): "elemnat_toponimo_fisiografico_natural_l"}
DE_QUEM = {n: k for k, n in CAMADAS.items()}
CLASSE = dict(L="localidade", R="topônimo fisiográfico", O="outra subfase")
CORES = dict(L="#ffe600", R="#ff9f40", F="#ffffff", O="#9fd8ff", G="#ff2020")
OSM_API = "https://api.openstreetmap.org/api/0.6/map.json"
SERRA, MORRO, PRAIA, PICO = 1, 2, 12, 17


def dec(x, n=1):
    return f"{x:.{n}f}".replace(".", ",")


def r1(p):
    return (round(p[0], 1), round(p[1], 1))


def _pede(url):
    """(código HTTP, corpo), pela rede do QGIS ou, se ela não sai, pela do sistema."""
    r = QNetworkRequest(QUrl(url))
    r.setRawHeader(QByteArray(b"User-Agent"), QByteArray(b"QGIS topo_dsg"))
    r.setTransferTimeout(60000)
    b = QgsBlockingNetworkRequest()
    ok = b.get(r) == QgsBlockingNetworkRequest.ErrorCode.NoError
    cod = b.reply().attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
    if ok or cod in (400, 509):
        return (200 if ok else cod), bytes(b.reply().content())
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "QGIS topo_dsg"}), timeout=60) as x:
            return 200, x.read()
    except urllib.error.HTTPError as x:
        return x.code, b""
    except OSError as x:
        raise RuntimeError(f"Falha ao baixar {url.split('?')[0]}: {x}")


class Comum(Tarefa):
    _agua = _ae = None

    @property
    def modelo(self):
        return self.modelos[self.est["modelo"]]

    def _v(self, nome):
        return self.par[nome]["valor"]

    def _atributos(self, cam):
        return self.modelo["camadas"][cam]["atributos"]

    def _dominio(self, cam, nome="tipo"):
        return next((a.get("valores", {}) for a in self._atributos(cam) if a["nome"] == nome), {})

    def _nome_tipo(self, classe, t):
        """Nome do tipo em qualquer primitiva da classe."""
        for (c, _), cam in CAMADAS.items():
            if c == classe and str(t) in self._dominio(cam):
                return self._dominio(cam)[str(t)]
        return "vazio" if t is None else str(t)

    def tipos(self, classe=None):
        """Códigos do atributo tipo com a definição da EDGV Topo e a camada em que cada um cabe. classe: L localidade, R topônimo fisiográfico."""
        out = {}
        for (c, f), cam in CAMADAS.items():
            if classe in (None, c):
                for k, n in self._dominio(cam).items():
                    x = out.setdefault(f"{c} {k}", dict(nome=n, definicao=self.modelos["descricao_tipos"][c].get(k, "").split(": ", 1)[-1], camadas=[]))
                    x["camadas"].append({"p": "ponto", "l": "linha", "a": "polígono"}[f])
        return out

    # ============================================================== quadros
    def _lado(self, fundo):
        if fundo != "carta":
            return 0.08 * self.escala
        c = self._camada(self.est["carta"]["id"])
        e = self._tr(c.crs(), self.est["crs"]).transformBoundingBox(c.extent())
        return min(20000.0, max(500.0, round(1150 * e.width() / max(1, c.width()), -1)))  # a letra da carta sai no tamanho em que foi escaneada

    def janelas(self, fundo=None, lado=None):
        """Quadros que cobrem a área: fundo="carta" para ler a carta antiga (códigos C-A1...), fundo="imagem" para varrer a imagem."""
        fundo = fundo or ("carta" if self.est["carta"] else "imagem")
        if fundo == "carta" and not self.est["carta"]:
            return dict(erro="Não há carta antiga: use definir(carta=...).")
        q = self.est["quadros"].setdefault(fundo, dict(lado=None, vistas={}))
        lado = lado or q["lado"] or self._lado(fundo)
        if q["lado"] != lado:
            q.update(lado=lado, vistas={})
            self._grava_estado()
        b, out = self._area().boundingBox(), {}
        nx, ny = max(1, math.ceil(b.width() / lado - .02)), max(1, math.ceil(b.height() / lado - .02))
        for j in range(ny):
            for i in range(nx):
                x0, y1 = b.xMinimum() + i * lado, b.yMaximum() - j * lado
                g = QgsGeometry.fromRect(QgsRectangle(x0, y1 - lado, x0 + lado, y1))
                if self._motor.intersects(g.constGet()):
                    out[f"{'C-' if fundo == 'carta' else ''}{chr(65 + j) if j < 26 else 'Z' + str(j)}{i + 1}"] = (round(x0 + lado / 2, 1), round(y1 - lado / 2, 1))
        por = [n for n in out if n not in q["vistas"]]
        return dict(fundo=fundo, total=len(out), por_ver=len(por), proximas=por[:20], lado_m=lado, centros=out)

    def marcar_vista(self, janelas, observacao=""):
        """Registra os quadros que você olhou de verdade."""
        l = [janelas] if isinstance(janelas, str) else list(janelas)
        for j in l:
            f = "carta" if j.startswith("C-") else "imagem"
            if j not in self.janelas(f).get("centros", {}):
                return dict(erro=f"Quadro inexistente: {j}.")
            self.est["quadros"][f]["vistas"][j] = observacao or "conferida"
        self._grava_estado()
        return {f"por_ver_{f}": self.janelas(f)["por_ver"] for f in self.est["quadros"]}

    # ======================================================= leitura do banco
    def _acha(self, nomes):
        return [c for n in nomes for c in QgsProject.instance().mapLayersByName(n) if c.isValid()]

    def _geoms(self, camadas, folga=0.0):
        a = self._area().buffer(folga, 4) if folga else self._area()
        for c in camadas:
            t, r = self._tr(c.crs(), self.est["crs"]), self._tr(self.est["crs"], c.crs()).transformBoundingBox(a.boundingBox())
            for f in c.getFeatures(QgsFeatureRequest().setFilterRect(r)):
                g = QgsGeometry(f.geometry())
                g.transform(t)
                if not g.isEmpty() and g.intersects(a):
                    yield g if g.type().value != 2 or g.isGeosValid() else g.makeValid()

    def _hidro(self):
        if self._agua is None:
            self._agua = une(list(self._geoms(self._acha(self.par["camadas"]["agua"]), 300)))
        return self._agua

    def _edificada(self):
        """Polígonos da área edificada perto da área de trabalho."""
        if self._ae is None:
            self._ae = list(self._geoms(self._acha(self.par["camadas"]["area_edificada"]), 300))
        return self._ae

    def _le(self, cam, c):
        """Feições de uma camada na área: [dict(cam, classe, forma, fid, uid, g, pts, partes, at)], em metros. Ponto até 200 m fora da moldura entra, para ser apontado."""
        classe, forma = DE_QUEM[cam]
        t, campos, out, a = self._tr(c.crs(), self.est["crs"]), c.fields().names(), [], self._area().buffer(200, 4)
        for f in c.getFeatures():
            if not f.hasGeometry() or f.geometry().isEmpty():
                out.append(dict(cam=cam, classe=classe, forma=forma, fid=f.id(), g=None))
                continue
            g = QgsGeometry(f.geometry())
            g.transform(t)
            if not g.intersects(a):
                continue
            if forma == "p":
                p = g.asMultiPoint() if g.isMultipart() else [g.asPoint()]
                pts = [[p[0].x(), p[0].y()]]
            elif forma == "l":
                p = partes_linha(g)
                pts = [list(q) for q in max(p, key=comprimento)] if p else []
            else:
                p = partes_area(g)
                q = g.pointOnSurface().asPoint()
                pts = [[q.x(), q.y()]]
            at = {x["nome"]: limpo(f[x["nome"]]) for x in self._atributos(cam) if x["nome"] in campos}
            if "observacao" in campos:
                at["observacao"] = limpo(f["observacao"])
            out.append(dict(cam=cam, classe=classe, forma=forma, fid=f.id(), uid=str(limpo(f["id"]) or "") if "id" in campos else "", g=g, pts=pts, partes=len(p), at=at))
        return out

    def _g(self, x):
        """Geometria em metros de um registro de trabalho."""
        if x.get("wkt"):
            return QgsGeometry.fromWkt(x["wkt"])
        return linha(x["pts"]) if x["forma"] == "l" else ponto(x["pts"][0])

    def _meio(self, x):
        return tuple(ponto_em(x["pts"], comprimento(x["pts"]) / 2)[0]) if x["forma"] == "l" and len(x["pts"]) > 1 else tuple(x["pts"][0])

    def _nomeaveis(self):
        """Feições de outras subfases que podem ter nome: [dict(id, camada, fid, nome, exige, g)]. O agente nunca as cria nem move."""
        out = []
        for n, exige in self.par["recebem_nome"].items():
            for c in self._acha([n]) if n != "_leia" else []:
                if "nome" not in c.fields().names():
                    continue
                t, a = self._tr(c.crs(), self.est["crs"]), self._area()
                r = self._tr(self.est["crs"], c.crs()).transformBoundingBox(a.boundingBox())
                for f in c.getFeatures(QgsFeatureRequest().setFilterRect(r)):
                    g = QgsGeometry(f.geometry())
                    g.transform(t)
                    if g.intersects(a):
                        out.append(dict(id=f"{n} {f.id()}", camada=n, lid=c.id(), fid=f.id(), nome=limpo(f["nome"]), exige=exige, g=g))
        return out

    # =============================================================== relevo
    def _mdt(self):
        return self._camada(self.est["mdt"]["id"]) if self.est.get("mdt") else None

    def _altitude(self, pts):
        """Altitude, em metros, de cada ponto UTM; None fora do MDT."""
        c = self._mdt()
        t, p, k = self._tr(self.est["crs"], c.crs()), c.dataProvider(), self.est["mdt"]["fator"]
        out = []
        for q in pts:
            v, ok = p.sample(t.transform(QgsPointXY(*q)), 1)
            out.append(v * k if ok and v == v and v > -9000 else None)
        return out

    def _cume(self, p, raio):
        """Ponto mais alto em volta: (ponto, altitude, altitude em p)."""
        n = 20
        l = [(p[0] + raio * i / n, p[1] + raio * j / n) for i in range(-n, n + 1) for j in range(-n, n + 1) if i * i + j * j <= n * n]
        z = [(h, q) for h, q in zip(self._altitude(l), l) if h is not None]
        a = self._altitude([p])[0]
        return (max(z)[1], max(z)[0], a) if z and a is not None else None

    # =============================================================== fontes
    def _sugere(self, nome, da_fonte=None):
        """[classe, tipo]: o que a fonte diz, corrigido pelo começo do nome quando ele não deixa dúvida."""
        n = N.pelo_nome(nome, self.par, self.est["modelo"])
        f = N.no_modelo(da_fonte, self.est["modelo"], self.par)
        if not f:
            return n or ["L", 8]
        if n and n[0] != "L" and f[0] == "L" and f[1] != 8:  # povoado chamado Praia Grande continua povoado; bairro chamado Laguna II, bairro
            return f
        if n and (n[0] != f[0] or f[1] in (8, None) or f[0] == "R"):
            return n
        return f

    def _poe_fontes(self, novos, rotulo):
        """Guarda as fontes novas, sem repetir as já lidas, e diz com que nome já lido cada uma casa."""
        vistos, n = {(x["fonte"], x["ref"]) for x in self.est["fontes"].values()}, []
        for x in novos:
            if (x["fonte"], x["ref"]) in vistos:
                continue
            vistos.add((x["fonte"], x["ref"]))
            k = str(max(map(int, self.est["fontes"]), default=0) + 1)
            self.est["fontes"][k] = dict(x, sit=None)
            n.append(k)
        if rotulo not in self.est["fontes_lidas"]:
            self.est["fontes_lidas"].append(rotulo)
        return n

    def _osm_blocos(self, r, prof=0):
        """Elementos do OpenStreetMap no retângulo. O servidor recusa área com mais de 50 mil nós: aí divide em quatro."""
        cod, corpo = _pede(f"{OSM_API}?bbox={r.xMinimum():.6f},{r.yMinimum():.6f},{r.xMaximum():.6f},{r.yMaximum():.6f}")
        if cod == 200:
            return json.loads(corpo)["elements"]
        if cod != 400 or prof > 5:
            raise RuntimeError(f"O OpenStreetMap respondeu {cod}. Tente mais tarde ou use uma área menor.")
        c = r.center()
        return [e for q in (QgsRectangle(r.xMinimum(), r.yMinimum(), c.x(), c.y()), QgsRectangle(c.x(), r.yMinimum(), r.xMaximum(), c.y()), QgsRectangle(r.xMinimum(), c.y(), c.x(), r.yMaximum()), QgsRectangle(c.x(), c.y(), r.xMaximum(), r.yMaximum()))
                for e in self._osm_blocos(q, prof + 1)]

    def _osm(self, ret):
        """Lugares e acidentes com nome no OpenStreetMap: ([nomes], quantos eram endereço de quadra ou lote). Só para consultar_osm()."""
        r = self._tr(self.est["crs"], "EPSG:4326").transformBoundingBox(ret)
        d = {(e["type"], e["id"]): e for e in self._osm_blocos(r)}
        nos = {i: (e["lon"], e["lat"]) for (t, i), e in d.items() if t == "node"}
        t, out, lotes = self._tr("EPSG:4326", self.est["crs"]), [], 0
        for (te, i), e in d.items():
            tg = e.get("tags") or {}
            m = next((x for x in self.par["osm"] if tg.get(x[0]) == x[1]), None)
            nome = tg.get("name")
            if not m or not nome:
                continue
            if m[0] == "boundary" and m[1] == "administrative" and tg.get("admin_level") not in ("9", "10", "11"):
                continue
            if N.endereco(nome):
                lotes += 1
                continue
            if te == "node":
                pts = [nos[i]]
            elif te == "way":
                pts = [nos[n] for n in e["nodes"] if n in nos]
            else:
                vias = [d.get(("way", x["ref"])) for x in e["members"] if x["type"] == "way" and x.get("role") != "inner"]
                if not vias or None in vias:  # só veio um pedaço do contorno: o centro sairia errado
                    continue
                pts = [nos[n] for v in vias for n in v["nodes"] if n in nos]
            if not pts:
                continue
            pts = [(q.x(), q.y()) for q in (t.transform(QgsPointXY(*p)) for p in pts)]
            sug = self._sugere(nome, m[2:4])
            p = ((min(q[0] for q in pts) + max(q[0] for q in pts)) / 2, (min(q[1] for q in pts) + max(q[1] for q in pts)) / 2)
            if self._dentro(p):
                out.append(dict(p=p, nome=N.nome_proprio(nome), classe=sug[0], tipo=sug[1], texto=f"{m[0]}={m[1]}"))
        return out, lotes

    def consultar_osm(self, duvida, centro=None, raio=1500.0, vista=None):
        """Olha o OpenStreetMap para tirar uma dúvida: se um nome existe, como se escreve, se faltou algum. Nada do que volta entra no trabalho nem no banco.

        A licença do OSM (ODbL) não combina com copiar dele para a base. O nome tem de vir de fonte oficial, da carta antiga ou de campo, e o lugar se aponta na imagem.
        duvida: o que se quer saber; vai para o relatório. centro: [x, y] em pixels da vista ou em UTM; sem ele, a área toda.
        Em cada nome, ja_ha é o que o trabalho já tem com esse nome, e olhar_perto_de é arredondado a 100 m: serve para achar o lugar na imagem, não para desenhar.
        """
        if not str(duvida or "").strip():
            return dict(erro="Diga a dúvida. O OpenStreetMap só se consulta para tirar dúvida.")
        ret = self._area().boundingBox()
        if centro is not None:
            x, y = self._coord(centro, vista)
            ret = QgsRectangle(x - raio, y - raio, x + raio, y + raio)
        l, lotes = self._osm(ret)
        meus, out, so = self._meus_nomes(), [], []
        for o in sorted(l, key=lambda o: o["nome"]):
            m = sorted((math.dist(o["p"], q), c, n) for c, n, q in meus if n and N.igual(o["nome"], n, self.par["genericos"]) and math.dist(o["p"], q) < self._v("mesmo_nome_longe_m"))
            out.append(dict(nome=o["nome"], parece=f'{CLASSE[o["classe"]]}: {self._nome_tipo(o["classe"], o["tipo"]) if o["classe"] != "O" else o["tipo"]}', ja_ha=f"{m[0][1]} {m[0][2]} a {m[0][0]:.0f} m" if m else None, olhar_perto_de=[round(v, -2) for v in o["p"]]))
            if not m and o["classe"] != "O":
                so.append(o["nome"])
        velho = self.est.setdefault("osm", [])
        self.est["osm"] = [c for c in velho if c["duvida"] != duvida] + [dict(duvida=str(duvida), nomes=len(l), so_no_osm=sorted(set(so)))]
        self._guardar("consultar_osm", duvida=duvida, nomes=len(l))
        return dict(nomes=out, endereco_de_quadra_ou_lote=lotes, so_no_osm=sorted(set(so)), aviso="Só consulta. O que está em so_no_osm não entra no banco: procure o nome no IBGE e na carta, ou peça confirmação de campo.")

    def _linhas_osm(self):
        """Trecho do relatório sobre as consultas."""
        l = self.est.get("osm") or []
        if not l:
            return ["O OpenStreetMap não foi consultado."]
        return ["Consultado só para tirar dúvida. Nenhum nome, atributo ou posição foi copiado dele. Dados © colaboradores do OpenStreetMap, ODbL.", ""] + [f'- {c["duvida"]}: {c["nomes"]} nomes vistos.' + (f' Só no OpenStreetMap, a confirmar em campo ou em fonte oficial: {", ".join(c["so_no_osm"])}.' if c["so_no_osm"] else "") for c in l]

    # ------------------------------------------------------- origem da fonte
    @staticmethod
    def _e_osm(texto):
        return "Camada do OpenStreetMap não entra: a posição dele não se copia, por causa da licença. Para tirar dúvida, use consultar_osm()." if re.search(r"\bosm\b|open ?street ?map|geofabrik|overpass|\bosm_", N.simples(texto)) else None

    def _proibida(self, texto):
        """Motivo para não aceitar a fonte, ou None. O OpenStreetMap e o Google servem de consulta, não de fonte."""
        t = N.simples(texto)
        if self._e_osm(t) and not self._v("aceitar_nome_so_do_osm"):
            return "O OpenStreetMap só serve de consulta, por causa da licença: use consultar_osm(). O nome tem de vir de fonte oficial, da carta antiga ou de campo."
        if re.search(r"\bgoogle\b", t):
            return "O Google não serve de fonte. O nome tem de vir de fonte oficial, da carta antiga ou de campo."
        return None

    def _origem(self, texto):
        """'oficial', 'carta' ou None, pelo rótulo."""
        t = N.simples(texto)
        l = [o for o, ks in self.par["origem_da_fonte"].items() if o != "_leia" and any(re.search(rf"\b{re.escape(k)}\b", t) for k in ks)]
        return l[0] if len(l) == 1 else None

    def _ordem(self, x):
        """Quem manda nos atributos: 0 fonte oficial, 1 carta antiga, 2 as outras."""
        o = x.get("origem") or self._origem(x["fonte"]) or "outra"
        return ["oficial", "carta", "outra"].index(o)

    def _diz_tipo(self, y):
        """A fonte informa o tipo da localidade? "Nome local" e o que se deduz do texto da carta não contam."""
        return y["classe"] == "L" and y["tipo"] != 8 and y["texto"] not in ("", "lido na carta")

    def _campo(self, c, lista):
        n = {x.lower(): x for x in c.fields().names()}
        return next((n[x] for x in lista if x in n), None)

    def _da_camada(self, camada, rotulo, campo_nome=None, campo_tipo=None, mapa=None, classe=None, tipo=None, campo_populacao=None):
        """Nomes de uma camada do projeto: IBGE (localidades do Censo, base cartográfica, nomes geográficos, bairros), FUNAI, INCRA, prefeitura, carta antiga vetorizada."""
        c = self._camada(camada)
        campo_nome = campo_nome or self._campo(c, self.par["campos_de_nome"])
        campo_tipo = campo_tipo or (self._campo(c, self.par["campos_de_categoria"]) if tipo is None else None)
        campo_sub = self._campo(c, self.par["campos_de_subcategoria"]) if campo_tipo else None  # IBGE: "Cidade" e, ao lado, "Capital Estadual"
        campo_populacao = campo_populacao or self._campo(c, self.par["campos_de_populacao"])
        ruim = [x for x in (campo_nome, campo_tipo, campo_populacao) if x and x not in c.fields().names()]
        if ruim or not campo_nome:
            return dict(erro=f"Diga campo_nome{'; não existe: ' + ', '.join(ruim) if ruim else ''}.", campos=c.fields().names())
        t, out, sem, juntos = self._tr(c.crs(), self.est["crs"]), [], collections.Counter(), 0
        r = self._tr(self.est["crs"], c.crs()).transformBoundingBox(self._area().boundingBox())
        for f in c.getFeatures(QgsFeatureRequest().setFilterRect(r)):
            bruto = limpo(f[campo_nome])
            nome = N.nome_proprio(bruto)
            if not nome or not f.hasGeometry():
                continue
            g = QgsGeometry(f.geometry())
            g.transform(t)
            v = str(limpo(f[campo_tipo]) or "") if campo_tipo else ""
            m = (mapa or {}).get(v) or (mapa or {}).get(int(v) if v.isdigit() else v)
            if campo_sub and limpo(f[campo_sub]):
                v = f"{v} ({limpo(f[campo_sub])})"
            if classe:
                s = [classe, tipo]
            elif m:
                s = m if isinstance(m, (list, tuple)) else ["L", m]
            else:
                s = next((x for k, x in self.par["categorias"].items() if k != "_leia" and re.search(rf"\b{re.escape(k)}\b", v.lower())), None)
                if v and not s:
                    sem[v] += 1
            lugar = v.lower().startswith(tuple(self.par["categorias_so_de_lugar"]))  # "Rio Abaixo" que o IBGE lista como localidade não é rio
            if not classe:
                s = ["L", 8] if lugar else self._sugere(nome, s)
            l = None
            if g.type().value == 1:
                p = partes_linha(g)
                l = [list(q) for q in max(p, key=comprimento)]
                q = ponto_em(l, comprimento(l) / 2)[0]
            else:
                q = (g.pointOnSurface() if g.type().value == 2 else g.centroid()).asPoint()
                q = (q.x(), q.y())
            pop = limpo(f[campo_populacao]) if campo_populacao else None
            if self._dentro(q):
                # O IBGE repete o lugar uma vez por categoria ("Localidade Indígena" e "Povoado"): fica um, com o tipo mais específico
                igual = next((x for x in out if x["nome"] == nome and math.dist(x["p"], q) < 1), None)
                if igual:
                    juntos += 1
                    if v and v not in igual["texto"]:
                        igual["texto"] += f" + {v}"
                    ordem = self.par["ordem_das_categorias"]
                    if s[0] == igual["classe"] == "L" and s[1] in ordem and igual["tipo"] in ordem and ordem.index(s[1]) < ordem.index(igual["tipo"]):
                        igual["tipo"] = s[1]
                    continue
                out.append(dict(p=list(q), linha=l if s == ["R", SERRA] else None, bruto=str(bruto), nome=nome, classe=s[0], tipo=s[1], fonte=rotulo, ref=f"{c.name()} {f.id()}", texto=v, populacao=int(float(pop)) if str(pop or "").replace(".", "", 1).isdigit() else None))
        return dict(fontes=out, usados=dict(nome=campo_nome, categoria=campo_tipo, subcategoria=campo_sub, populacao=campo_populacao), categorias_sem_correspondencia=dict(sem), linhas_repetidas=juntos)

    def fontes(self, camada=None, rotulo=None, campo_nome=None, campo_tipo=None, mapa=None, classe=None, tipo=None, campo_populacao=None, origem=None):
        """Lê nomes com posição de uma camada aberta no projeto e numera como F.

        camada: IBGE, ANA, DNIT, FUNAI, INCRA, prefeitura, carta antiga em vetor. O OpenStreetMap não é fonte: veja consultar_osm().
        origem: "oficial", "carta" ou "outra", nessa ordem de quem manda no nome e no tipo. Sai do rótulo quando ele traz IBGE, ANA, DNIT, "carta" etc.; senão, informe.
        Campos de nome, categoria e população são procurados sozinhos; confira em 'usados'.
        mapa: {"valor da categoria": tipo da localidade, ou ["R", tipo]}. classe e tipo: os mesmos para toda a camada.
        """
        if camada is None:
            return dict(erro="Diga a camada: localidades do IBGE, outra fonte oficial ou carta antiga em vetor. Para tirar dúvida no OpenStreetMap, use consultar_osm(duvida).")
        c = self._camada(camada)
        rot = rotulo or c.name()
        ruim = self._e_osm(f"{rot} {c.name()} {os.path.basename(c.source().split('|')[0])} {' '.join(c.fields().names())}") or self._proibida(rot)
        origem = origem or self._origem(rot)
        if ruim or origem not in ("oficial", "carta", "outra"):
            return dict(erro=ruim or 'Diga a origem: "oficial" (IBGE, ANA, DNIT...), "carta" (carta antiga do Exército) ou "outra". Ela decide quem manda no nome e no tipo.')
        self._antes()
        r = self._da_camada(camada, rot, campo_nome, campo_tipo, mapa, classe, tipo, campo_populacao)
        if "erro" in r:
            return r
        novos, extra = [dict(x, origem=origem) for x in r.pop("fontes")], dict(r, origem=origem)
        n = self._poe_fontes(novos, rot)
        self._guardar("fontes", fonte=rot, novos=len(n), **{k: v for k, v in extra.items() if v})
        return dict(novas=len(n), **extra, **self._depois_da_fonte(rot))

    def ler(self, vista, itens, rotulo=None):
        """Nomes que você leu na carta antiga. vista: a de ver(fundo="carta"). itens, um por nome:

        [texto, px, py] ou [texto, px, py, classe, tipo]; serra: [texto, [[px, py], [px, py], ...]], do começo ao fim do nome.
        O ponto é o centro do lugar: o símbolo ou as casas, se a carta os mostra; senão, o meio do texto. Escreva como está na carta: o programa põe por extenso.
        """
        if not self.est["carta"]:
            return dict(erro="Defina a carta: definir(carta=..., carta_rotulo=\"carta 1:100.000 de 1980\").")
        if vista not in self.est.get("vista", {}):
            return dict(erro="Vista inexistente.", vistas=list(self.est.get("vista", {}))[-6:])
        self._antes()
        novos, nao = [], []
        for it in itens:
            nome = N.nome_proprio(it[0])
            l = None
            if isinstance(it[1], (list, tuple)):
                l = [list(self._coord(q, vista)) for q in it[1]]
                p, resto = ponto_em(l, comprimento(l) / 2)[0], it[2:]
            else:
                p, resto = self._coord(it[1:3], vista), it[3:]
            if not nome or not self._dentro(p):
                nao.append(dict(texto=it[0], porque="não é nome" if not nome else "fora da área"))
                continue
            s = list(resto) if len(resto) == 2 else self._sugere(nome)
            if s[0] != "O" and self._nome_tipo(s[0], s[1]) in ("vazio", str(s[1])):
                nao.append(dict(texto=it[0], porque=f"tipo {s} não existe"))
                continue
            if any(x["fonte"] == self.est["carta"]["rotulo"] and N.igual(x["nome"], nome) == "igual" and math.dist(x["p"], p) < 300 for x in self.est["fontes"].values()):
                nao.append(dict(texto=it[0], porque="já lido, no quadro vizinho"))
                continue
            novos.append(dict(p=list(p), linha=l, bruto=it[0], nome=nome, classe=s[0], tipo=s[1], fonte=self.est["carta"]["rotulo"], ref=f"{vista} {p[0]:.0f},{p[1]:.0f}", texto="lido na carta", populacao=None, origem="carta"))
        n = self._poe_fontes(novos, self.est["carta"]["rotulo"])
        self._guardar("ler", vista=vista, nomes=len(n))
        return dict(lidos={f"F{k}": self.est["fontes"][k]["nome"] for k in n}, **(dict(nao_entraram=nao) if nao else {}))

    def _casa(self, a, b, raio=None):
        """As duas fontes, ou a fonte e o topônimo, são o mesmo lugar? 'igual', 'parecido', 'contido' ou None."""
        pa, pb = a.get("p") or self._meio(a), b.get("p") or self._meio(b)
        if math.dist(pa, pb) > (raio or self._v("mesmo_lugar_m")):
            return None
        na, nb = a["nome"] if "nome" in a else a["at"].get("nome"), b["nome"] if "nome" in b else b["at"].get("nome")
        r = N.igual(na, nb, self.par["genericos"])
        if r and {a["classe"], b["classe"]} == {"L", "R"}:  # a praia e o bairro com o nome da praia são dois
            return None
        return r

    # =============================================================== regras
    def _erros_de_atributo(self, cam, at):
        """[(campo, texto, 'erro' ou 'incomum')] pelos domínios e pelas regras oficiais de atributação."""
        from qgis.core import NULL, QgsExpression, QgsExpressionContext, QgsExpressionContextUtils, QgsFeature, QgsField, QgsFields
        if not hasattr(self, "_regras"):
            self._regras = {}
        if cam not in self._regras:
            fs = QgsFields()
            for a in self._atributos(cam):
                fs.append(QgsField(a["nome"], TIPO[a["tipo"].split("(")[0]]))
            ctx = QgsExpressionContext()
            ctx.appendScopes(QgsExpressionContextUtils.globalProjectLayerScopes(None))
            ctx.setFields(fs)
            self._regras[cam] = (fs, ctx, [(r, QgsExpression(r["regra"])) for r in self.modelo["camadas"][cam]["regras"]])
        fs, ctx, rs = self._regras[cam]
        out, f, ruins = [], QgsFeature(fs), set()
        for i, n in enumerate(fs.names()):
            f.setAttribute(i, NULL if at.get(n) is None else at[n])
        for a in self._atributos(cam):
            v = at.get(a["nome"])
            if a["obrigatorio"] and (v is None or v == 9999):
                out.append((a["nome"], f"{a['nome']} sem preencher", "erro"))
            elif v is not None and a.get("valores") and str(v) not in a["valores"]:
                out.append((a["nome"], f"{a['nome']} = {v} não existe no domínio desta camada", "erro"))
            else:
                continue
            ruins.add(a["nome"])
        ctx.setFeature(f)
        for r, x in rs:
            if r["atributo"] not in ruins and "tipo" not in ruins and x.evaluate(ctx):
                claro = "população: obrigatória em cidade e capital; nos outros tipos fica vazia (R142_V)" if r["atributo"] == "populacao" else r["descricao"]
                out.append((r["atributo"], claro, "incomum" if r["tipo_estilo"] == "Atributo incomum" else "erro"))
        return out

    def _regras_do_conjunto(self, d):
        """Todas as regras que não dependem de fonte. d: {código: registro com classe, forma, pts, at, g}.

        Devolve [(código da regra, 'erro' ou 'conferir', [feições], ponto, descrição, campo)].
        """
        out, ks = [], list(d)
        gs = [d[k]["g"] for k in ks]
        ind, agua, area = indice(gs), self._hidro(), self._area()
        nome = {k: d[k]["at"].get("nome") for k in ks}
        rot = {k: f"{k} ({nome[k] or 'sem nome'})" for k in ks}

        def ap(cod, grav, k, texto, campo=None, p=None):
            fs = [k] if isinstance(k, str) else list(k)
            out.append((cod, grav, fs, p or self._meio(d[fs[0]]), texto, campo))
        folga = area.buffer(.5, 4)
        for i, k in enumerate(ks):
            x, g, a = d[k], gs[i], d[k]["at"]
            t = a.get("tipo")
            # geometria
            if x["forma"] == "l":
                if not g.isSimple():
                    ap("G02", "erro", k, "A linha se cruza")
                if any(math.dist(p, q) < .01 for p, q in zip(x["pts"], x["pts"][1:])):
                    ap("G06", "erro", k, "Vértice repetido na linha")
                if len(x["pts"]) > 2 and len(g.simplify(self._v("simplifica_m") / 4).asPolyline()) < .5 * len(x["pts"]):
                    ap("G07", "conferir", k, f"Linha com vértices demais ({len(x['pts'])}): simplificar")
            elif x["forma"] == "a" and not g.isGeosValid():
                ap("G02", "erro", k, "Contorno inválido: a linha se cruza")
                g = gs[i] = g.makeValid()
            if not g.within(folga):
                ap("T01", "erro", k, f"Fora da moldura{'' if x['forma'] == 'p' else ', no todo ou em parte'}")
            # atributos
            for campo, texto, grau in self._erros_de_atributo(x["cam"], a):
                ap("A03" if grau == "incomum" else "A01" if "sem preencher" in texto or "domínio" in texto else "A02", "erro" if grau == "erro" else "conferir", k, texto, campo)
            f = N.forma(nome[k])
            if f:
                ap("N01", "erro", k, f, "nome")
            s = N.pelo_nome(nome[k], self.par, self.est["modelo"])
            if s and not (s[0] == "L" and x["classe"] == "L"):
                if s[0] == "O" and not (x["classe"] == "L" and t in (1, 2, 3, 4, 5, 6, 7, 9, 10, 11)):
                    ap("N02", "conferir", k, f'tipo: "{nome[k]}" parece ser de outra subfase: {s[1]}', "tipo")
                elif s[0] == "R" and x["classe"] == "R" and s[1] != t:
                    ap("N02", "conferir", k, f'tipo: "{nome[k]}" está como {self._nome_tipo("R", t)}, e o nome diz {self._nome_tipo("R", s[1])}', "tipo")
                elif s[0] == "R" and x["classe"] == "L" and t == 8:
                    ap("N02", "conferir", k, f'"{nome[k]}" está como nome local, e o nome diz {self._nome_tipo("R", s[1])}: não seria topônimo fisiográfico?', "tipo")
                elif s[0] == "L" and x["classe"] == "R":
                    ap("N02", "conferir", k, f'"{nome[k]}" está como topônimo fisiográfico e parece localidade', "tipo")
            # lugar
            p = ponto(self._meio(x))
            if not agua.isEmpty():
                if x["classe"] == "L" and x["forma"] == "p" and agua.intersects(g):
                    ap("P01", "erro", k, "Localidade dentro d'água")
                if x["classe"] == "R" and t == PRAIA and (m := agua.distance(g)) > self._v("praia_agua_m"):
                    ap("P02", "conferir", k, f"Praia a {m:.0f} m da água")
            if self._mdt() is not None and x["classe"] == "R" and x["forma"] == "p" and t in (MORRO, PICO, 3) and (c := self._cume(self._meio(x), self._v("cume_m"))) and c[1] - c[2] > self._v("cume_folga_m"):
                ap("P03", "conferir", k, f"{self._nome_tipo('R', t)} fora do alto: a {math.dist(c[0], self._meio(x)):.0f} m daqui o terreno está {c[1] - c[2]:.0f} m acima")
            ae = self._edificada()
            if ae and x["classe"] == "L" and x["forma"] == "p" and t in (1, 2, 3, 4) and min(z.distance(p) for z in ae) > 500:
                ap("P04", "conferir", k, f"{self._nome_tipo('L', t)} longe de área edificada")
            # vizinhos
            for j in ind.intersects(g.boundingBox().buffered(max(self._v("repetido_m"), 1))):
                if j <= i:
                    continue
                kk, y, h = ks[j], d[ks[j]], gs[j]
                m = g.distance(h)
                igual = N.chave(nome[k]) and N.chave(nome[k]) == N.chave(nome[kk]) and x["classe"] == y["classe"]
                if igual and "a" in (x["forma"], y["forma"]) and x["forma"] != y["forma"] and m < 1:
                    continue  # o ponto e o polígono da mesma localidade
                pontos = x["forma"] == y["forma"] == "p"
                if igual and m < 300:
                    ap("T05", "erro", [k, kk], f"Nome repetido: {rot[k]} e {rot[kk]}, a {m:.0f} m")
                elif igual and m < self._v("repetido_m"):
                    ap("T05", "conferir", [k, kk], f"O mesmo nome duas vezes, a {m:.0f} m: {rot[k]} e {rot[kk]}. São dois pedaços do lugar ou repetição?")
                elif pontos and m < self._v("sobreposto_m"):
                    ap("T02", "erro", [k, kk], f"Dois pontos sobrepostos: {rot[k]} e {rot[kk]}")
                elif pontos and m < self._v("apertado_mm") * self.escala / 1000:
                    ap("T03", "conferir", [k, kk], f"{rot[k]} e {rot[kk]} a {m:.0f} m: os nomes não cabem lado a lado na carta. São dois lugares?")
                elif x["forma"] == y["forma"] == "l" and m == 0:
                    ap("T04", "erro", [k, kk], f"Linhas que se cruzam ou se tocam: {rot[k]} e {rot[kk]}")
                elif {x["forma"], y["forma"]} == {"l", "p"} and m < self._v("sobreposto_m"):
                    ap("T04", "erro", [k, kk], f"A linha passa em cima do ponto: {rot[k]} e {rot[kk]}")
                if not igual and x["classe"] == y["classe"] and m < 3000 and N.igual(nome[k], nome[kk]) == "parecido" and N.especifico(nome[k], self.par["genericos"]) != N.especifico(nome[kk], self.par["genericos"]):
                    ap("N03", "conferir", [k, kk], f"nome: {rot[k]} e {rot[kk]} são quase iguais: grafia trocada?", "nome")
        # o que ficou sem nome
        locais = [gs[i] for i, k in enumerate(ks) if d[k]["classe"] == "L"]
        minimo = self._v("mancha_minima_mm2") * (self.escala / 1000) ** 2
        for z in self._edificada():
            dentro = z.intersection(area)
            if dentro.area() >= minimo and not any(z.distance(h) < self._v("mancha_sem_nome_m") for h in locais):
                q = dentro.pointOnSurface().asPoint()
                out.append(("S01", "conferir", [], (q.x(), q.y()), f"Área edificada de {dentro.area() / 1e4:.0f} ha sem localidade: que lugar é este?", None))
        return out

    # =============================================================== desenho
    def _fundo(self, fundo):
        if fundo == "carta":
            return self._camada(self.est["carta"]["id"])
        if fundo == "relevo":
            c = self._mdt()
            s = c.clone()
            r = QgsHillshadeRenderer(s.dataProvider(), 1, 315, 40)
            r.setZFactor(2.5 * self.est["mdt"]["fator"] / (111320.0 if c.crs().isGeographic() else 1.0))
            s.setRenderer(r)
            s.setResamplingStage(s.resamplingStage())
            self._guarda_relevo = s  # o desenho roda noutra linha de execução: a cópia não pode sumir
            return s
        return self._camada(self.est["imagem"])

    def _pinta(self, P, itens, centro, lado, px, ox=0.0, oy=0.0, ids=True, grosso=2.0):
        """itens: [(rótulo, cor, forma, pontos)]. Devolve os rótulos visíveis."""
        k, vis, rot = px / lado, [], []

        def T(p):
            return QPointF(ox + (p[0] - centro[0] + lado / 2) * k, oy + (centro[1] + lado / 2 - p[1]) * k)
        P.save()
        P.setClipRect(QRectF(ox, oy, px, px))
        P.setBrush(Qt.BrushStyle.NoBrush)
        for nome, cor, forma, pts in itens:
            v = [p for p in pts if abs(p[0] - centro[0]) < lado / 2 and abs(p[1] - centro[1]) < lado / 2]
            if not v:
                continue
            P.setPen(QPen(QColor(CORES.get(cor, cor)), grosso))
            if forma == "l":
                P.drawPolyline(QPolygonF([T(p) for p in pts]))
                q = T(v[len(v) // 2])
            else:
                q = T(pts[0])
                P.drawEllipse(q, 5, 5)
            vis.append(nome)
            rot.append((nome, q, cor))
        if ids:
            f = QFont("Arial", 9, QFont.Weight.Bold)
            P.setFont(f)
            m = QFontMetricsF(f)
            for nome, q, cor in rot:
                w = m.horizontalAdvance(str(nome)) + 6
                x = min(q.x() + 7, ox + px - w)
                P.fillRect(QRectF(x, q.y() - 15, w, 15), QColor(0, 0, 0, 175))
                P.setPen(QColor(CORES.get(cor, cor)))
                P.drawText(QRectF(x, q.y() - 15, w, 15), int(Qt.AlignmentFlag.AlignCenter), str(nome))
        P.restore()
        return vis

    def _contornos(self, P, centro, lado, px, ox=0.0, oy=0.0):
        """Limite da área edificada, em laranja, e da água, em azul."""
        q = QgsGeometry.fromRect(QgsRectangle(centro[0] - lado / 2, centro[1] - lado / 2, centro[0] + lado / 2, centro[1] + lado / 2))
        for cor, gs in (("#ff9f40", self._edificada()), ("#00d5ff", [self._hidro()])):
            for g in gs:
                if not g.isEmpty() and g.intersects(q):
                    self._pinta(P, [("", cor, "l", a) for p in partes_area(g) for a in p], centro, lado, px, ox, oy, ids=False, grosso=1.3)

    def ver(self, janela=None, centro=None, lado=None, fundo=None, vetor=None, ids=True, px=1200):
        """Desenha a vista e devolve o arquivo para OLHAR. Réguas de 100 em 100 pixels.

        janela: código de janelas() ("C-A1" é da carta), ou centro=(x, y) em UTM e lado em metros; sem nada, a área inteira.
        fundo: "imagem", "carta" ou "relevo" (sombreado do MDT, para achar crista e cume).
        Amarelo: localidade; laranja: topônimo fisiográfico; branco: nome de fonte por decidir. Na carta, vetor começa desligado, para não tapar o texto.
        """
        fundo = fundo or ("carta" if str(janela or "").startswith("C-") else "imagem")
        falta = dict(carta="carta", relevo="mdt", imagem="imagem").get(fundo)
        if not falta or not self.est.get(falta):
            return dict(erro=f"Fundo não definido: use definir({falta or 'imagem'}=...).")
        if janela:
            j = self.janelas(fundo)
            if janela not in j["centros"]:
                return dict(erro="Quadro inexistente.", janelas=list(j["centros"]))
            centro, lado = j["centros"][janela], j["lado_m"] * 1.06
            if hasattr(self, "_abriu"):
                self._abriu(janela)
        elif not centro:
            b = self._area().boundingBox()
            centro, lado = (b.center().x(), b.center().y()), lado or max(b.width(), b.height()) * 1.04
        lado = lado or 2000.0
        im = self._render(centro[0], centro[1], lado, px, [self._fundo(fundo)])
        nome, vis = f"{fundo}_{janela}" if janela else f"{fundo}_{int(centro[0])}_{int(centro[1])}_{int(lado)}", []
        if vetor or vetor is None and fundo != "carta":
            P = QPainter(im)
            P.setRenderHint(QPainter.RenderHint.Antialiasing)
            self._contornos(P, centro, lado, px)
            vis = self._pinta(P, self._itens(), centro, lado, px, ids=ids)
            P.end()
        arq, _ = self._tela(im, [], centro, lado, px, nome, False)
        return dict(arquivo=arq, vista=nome, metros_por_pixel=round(lado / px, 3), nomes=vis)

    def _painel(self, l, nome, pagina, colunas, linhas, px, lado):
        """l: [(título, item para _pinta)]. Um quadro por nome, com ele no centro."""
        n = colunas * linhas
        parte = l[(pagina - 1) * n:pagina * n]
        if not parte:
            return dict(arquivo=None, paginas=math.ceil(len(l) / n))
        im = QImage(colunas * px, math.ceil(len(parte) / colunas) * (px + 18), QImage.Format.Format_RGB32)
        im.fill(QColor("black"))
        P, base, todos = QPainter(im), self._camada(self.est["imagem"]), self._itens()
        P.setRenderHint(QPainter.RenderHint.Antialiasing)
        for i, (titulo, x) in enumerate(parte):
            ox, oy = (i % colunas) * px, (i // colunas) * (px + 18) + 18
            pts = x[3]
            c = ((min(p[0] for p in pts) + max(p[0] for p in pts)) / 2, (min(p[1] for p in pts) + max(p[1] for p in pts)) / 2)
            m = max(lado, 1.3 * max(max(p[0] for p in pts) - min(p[0] for p in pts), max(p[1] for p in pts) - min(p[1] for p in pts)))
            P.drawImage(QRectF(ox, oy, px, px), self._render(c[0], c[1], m, px, [base]))
            self._contornos(P, c, m, px, ox, oy)
            self._pinta(P, [t for t in todos if t[0] != x[0]], c, m, px, ox, oy, ids=False, grosso=1)
            self._pinta(P, [x], c, m, px, ox, oy, ids=False, grosso=3)
            P.setFont(QFont("Arial", 9, QFont.Weight.Bold))
            caixa_texto(P, ox, oy - 18, px, 18, titulo, "#ffe600", 255)
            P.setPen(QPen(QColor("black"), 3))
            P.drawRect(ox, oy, px, px)
        P.end()
        arq = self._arq(f"{nome}_{pagina}.jpg")
        im.save(arq, "JPG", 88)
        return dict(arquivo=arq, quadros=[t for t, _ in parte], paginas=math.ceil(len(l) / n), lado_m=lado)
