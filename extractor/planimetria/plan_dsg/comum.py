# -*- coding: utf-8 -*-
"""O que o executor e o revisor de planimetria têm em comum: catálogo de tipos, mínimos, leitura do banco, fontes, regras espaciais e desenho."""
import collections
import json
import math
import re

from qgis.core import QgsFeatureRequest, QgsGeometry, QgsPointXY, QgsProject, QgsRaster, QgsRectangle
from qgis.PyQt.QtCore import QMetaType, QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QColor, QFont, QImage, QPainter, QPen, QPolygonF

from . import geometria as G
from . import imagem as V
from .base import CORES, Tarefa, busca, limpo, matriz
from .geometria import linha, partes_area, partes_linha, poligono, ponto

TIPO = dict(varchar=QMetaType.Type.QString, smallint=QMetaType.Type.Int, integer=QMetaType.Type.Int, real=QMetaType.Type.Double)
OSM_API = "https://api.openstreetmap.org/api/0.6/map.json"
# Ordem de prioridade dos atributos: o número menor vence. A geometria não segue esta ordem: ela segue a imagem.
ORDEM = dict(operador=0, oficial=1, carta=2, nao_oficial=3, imagem=4)
NOME_ORIGEM = dict(operador="operador", oficial="dado oficial", carta="carta antiga do Exército", nao_oficial="dado não oficial", imagem="imagem")
NAO_OFICIAL = r"osm|open\s*street|google|overture|microsoft|bing|esri|wikim|wikidata|waze|foursquare|mapbiomas|open\s*buildings"
OFICIAL = r"\b(ibge|bc\d+|cnefe|dnit|snv|ana|snirh|aneel|sigel|anm|sigmine|anac|anp|iphan|anatel|decea|ons|epe|marinha|dhn|inmet|inpe|incra|icmbio|cecav|ibama|funai|sgb|cprm|siagas|antt|antaq|prefeitura|inep|cnes)\b"
CARTA = r"\b(cartas?|ex[eé]rcito|dsg|bdgex)\b"
ENERGIA, INFRA, OCUPACAO, POUSO = "infra_elemento_energia", "infra_elemento_infraestrutura", "constr_ocupacao_solo", "infra_pista_pouso"
MINERAL, ANTROPICO, VERTICAL, CERCA = "constr_extracao_mineral", "infra_alteracao_fisiografica_antropica", "infra_obstaculo_vertical", "llp_delimitacao_fisica"
SUBESTACAO, NO_DA_REDE = (1801, 1802), (1401, 1801, 1802)
COR = dict(O="#30ff60", X="#ff9f40", U="#c0a0ff", N="#d09060", A="#ff8080", E="#ff50ff", I="#40c8ff", V="#ff2020", P="#ffffff", D="#ffb000", H="#00a0ff", C="#b0ffb0")
NOME_FORMA = dict(p="ponto", l="linha", a="polígono")


def dec(x, n=1):
    return f"{x:.{n}f}".replace(".", ",")


def r1(p):
    return (round(p[0], 1), round(p[1], 1))


def grande(c):
    """Primeira letra maiúscula e sem espaço sobrando, como pede a regra oficial do nome."""
    c = re.sub(r"\s+", " ", str(c or "")).strip()
    return c[:1].upper() + c[1:] or None


def geom(forma, pts, furos=()):
    return ponto(pts[0]) if forma == "p" else linha(pts) if forma == "l" else poligono([pts] + list(furos or ()))


def meio(forma, pts):
    """Ponto sobre a feição, para rótulo e flag."""
    if forma == "p":
        return tuple(pts[0])
    if forma == "l":
        return G.ponto_em(pts, G.comprimento(pts) / 2)[0]
    g = poligono([pts])
    q = (g if g.isGeosValid() else g.makeValid()).pointOnSurface().asPoint()
    return (q.x(), q.y())


def largura(g):
    """Largura média de um polígono comprido: área dividida pelo comprimento do retângulo que o envolve."""
    _, _, _, w, h = g.orientedMinimumBoundingBox()
    return g.area() / max(w, h, 1e-9)


class Comum(Tarefa):
    _ae = _agua = _vias = _edif = None

    # ============================================================ catálogo
    @property
    def modelo(self):
        return self.modelos[self.est["modelo"]]

    def _camadas(self):
        return list(self.modelo["camadas"])

    def _atributos(self, cam):
        return self.modelo["camadas"][cam]["atributos"]

    def _dominio(self, cam, nome="tipo"):
        return next((a.get("valores", {}) for a in self._atributos(cam) if a["nome"] == nome), {}) if cam in self.modelo["camadas"] else {}

    def _regra(self, classe, tipo):
        """Linha do catálogo (mínimos, grupo, aparência) de um tipo."""
        return next((x for x in self.par["tipos"] if x["classe"] == classe and tipo in x["tipos"]), None)

    def _classe(self, c):
        """Aceita a letra (E), o nome da classe ou o da camada."""
        inv = {v: k for k, v in self.par["letras"].items()}
        c = str(c)
        return inv.get(c.upper()) or (c if c in self.par["letras"] else c[:-2] if c[:-2] in self.par["letras"] else None)

    def _letra(self, classe):
        return self.par["letras"][classe]

    def _formas(self, classe, tipo):
        """Primitivas em que a EDGV Topo aceita o tipo."""
        out = ""
        for s in "pla":
            cam = f"{classe}_{s}"
            if cam in self.modelo["camadas"] and (tipo is None and not self._dominio(cam) or str(tipo) in self._dominio(cam)):
                out += s
        return out

    def _nome_tipo(self, classe, t):
        for s in "pla":
            if (n := self._dominio(f"{classe}_{s}").get(str(t))):
                return n
        r = self._regra(classe, t)
        return "vazio" if t is None and self._formas(classe, None) == "" else r["nome"] if r else str(t)

    def _k(self):
        return self.escala / 1000.0

    def _m2(self, r):
        return (r.get("area_mm2") or 0) * self._k() ** 2

    def _m(self, r):
        return (r.get("linha_mm") or 0) * self._k()

    def _toca_moldura(self, g):
        self._area()
        return self._borda_g.distance(g) < 1

    # ================================================ outras camadas do banco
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
                    yield g

    def _nomes(self, chave):
        return (self.est.get("camadas_limite") or {}).get(chave) or (self.par["linhas"][chave] if chave in self.par["linhas"] else self.par[chave])

    def _edificada(self):
        """Área edificada do banco, unida, em metros. Vazia se não há."""
        if self._ae is None:
            self._ae = G.une([g.makeValid() for g in self._geoms(self._acha(self._nomes("area_edificada")), 50)])
        return self._ae

    def _na_edificada(self, g):
        u = self._edificada()
        if u.isEmpty():
            return False
        return u.contains(ponto((lambda q: (q.x(), q.y()))((g if g.isGeosValid() else g.makeValid()).pointOnSurface().asPoint() if g.type().value else g.asPoint())))

    def _hidro(self):
        if self._agua is None:
            self._agua = G.une([g.makeValid() for g in self._geoms(self._acha(self._nomes("agua")))])
        return self._agua

    def _eixos(self):
        """Eixos de via, ferrovia e drenagem perto da área: [(letra, linha)] e índice."""
        if self._vias is None:
            self._vias = [(x, linha(p)) for x in "RFH" for g in self._geoms(self._acha(self._nomes(x)), 50) for p in partes_linha(g)]
            self._ivias = G.indice([g for _, g in self._vias])
        return self._vias

    def _perto_de_eixo(self, g, letras, m):
        """Menor distância até via (R), ferrovia (F) ou drenagem (H), procurando até m metros."""
        self._eixos()
        d = [self._vias[i][1].distance(g) for i in self._ivias.intersects(g.boundingBox().buffered(m)) if self._vias[i][0] in letras]
        return min(d) if d and min(d) <= m else None

    def _sobre_eixo(self, g, letras="RF", folga=2.0):
        """Letra da via ou ferrovia que atravessa o polígono, ou None."""
        self._eixos()
        n = g.buffer(-folga, 2)
        for i in self._ivias.intersects(g.boundingBox()):
            if self._vias[i][0] in letras and not n.isEmpty() and self._vias[i][1].intersection(n).length() > 10:
                return self._vias[i][0]
        return None

    def _predios(self):
        """Edificações em polígono já no banco: campo e estação não podem estar em cima delas."""
        if self._edif is None:
            self._edif = [g for g in self._geoms(self._acha(self._nomes("edificacao"))) if g.type().value == 2]
            self._iedif = G.indice(self._edif)
        return self._edif

    def prerequisitos(self):
        """O que o fluxo da DSG manda extrair antes da planimetria e o que está aberto no projeto."""
        a, u = self._area(), self._edificada()
        d = {nome: [x.name() for x in self._acha(self._nomes(c))] for nome, c in (("vias", "R"), ("ferrovia", "F"), ("drenagem", "H"), ("massa_dagua", "agua"), ("area_edificada", "area_edificada"), ("edificacao", "edificacao"))}
        return dict(d, area_km2=round(a.area() / 1e6, 2), edificada_km2=round(a.intersection(u).area() / 1e6, 2) if not u.isEmpty() else 0.0, faltam=[k for k, v in d.items() if not v])

    def _altitude(self, p):
        """Altitude do modelo digital de elevação informado em definir(mde=...), ou None."""
        if not self.est.get("mde"):
            return None
        c = self._camada(self.est["mde"])
        r = c.dataProvider().identify(self._tr(self.est["crs"], c.crs()).transform(QgsPointXY(*p)), QgsRaster.IdentifyFormat.IdentifyFormatValue).results()
        v = next(iter(r.values()), None)
        return None if v is None else round(float(v), 1)

    # ==================================================== leitura do banco
    def _le(self, cam, c):
        """Feições de uma camada na área, em metros. Só a maior parte de uma feição múltipla vira pts; partes diz quantas há."""
        classe, forma = cam[:-2], cam[-1]
        t, campos, out = self._tr(c.crs(), self.est["crs"]), c.fields().names(), []
        for f in c.getFeatures():
            if not f.hasGeometry() or f.geometry().isEmpty():
                out.append(dict(cam=cam, classe=classe, forma=forma, fid=f.id(), g=None))
                continue
            g = QgsGeometry(f.geometry())
            g.transform(t)
            if not g.intersects(self._area()):
                continue
            furos = []
            if forma == "a":
                p = partes_area(g)
                m = max(p, key=lambda a: poligono([a[0]]).area())
                pts, furos = [list(q) for q in m[0][:-1]], [[list(q) for q in a[:-1]] for a in m[1:]]
            elif forma == "l":
                p = partes_linha(g)
                pts = [list(q) for q in max(p, key=G.comprimento)]
            else:
                p = g.asMultiPoint() if g.isMultipart() else [g.asPoint()]
                pts = [[p[0].x(), p[0].y()]]
            at = {a["nome"]: limpo(f[a["nome"]]) for a in self._atributos(cam) if a["nome"] in campos}
            at["observacao"] = limpo(f["observacao"]) if "observacao" in campos else None
            out.append(dict(cam=cam, classe=classe, forma=forma, fid=f.id(), uid=str(limpo(f["id"]) or "") if "id" in campos else "", g=g, pts=pts, furos=furos, partes=len(p), at=at))
        return out

    # ============================================================== fontes
    def _origem(self, fonte):
        """De que tipo é a fonte: operador, oficial, carta, nao_oficial ou imagem. None se o nome não diz."""
        f = str(fonte or "").strip()
        o = self.est["origens"].get(f)
        if o:
            return o
        f = re.sub(r"[_\W]+", " ", f.lower()).strip()
        return next((k for k, r in (("nao_oficial", NAO_OFICIAL), ("oficial", OFICIAL), ("carta", CARTA), ("operador", r"^operador"), ("imagem", r"^imagem")) if re.search(r, f)), None)

    def _registra_origem(self, fonte, origem):
        """Anota a origem de uma fonte. Devolve o erro, ou None."""
        if origem is not None and origem not in ("oficial", "carta", "nao_oficial"):
            return "origem é 'oficial' (IBGE, DNIT, ANA, ANEEL...), 'carta' (carta antiga do Exército) ou 'nao_oficial' (OSM, Google Buildings...)."
        o = self._origem(fonte)
        if o == "nao_oficial" and origem not in (None, o):
            return f"{fonte} não é dado oficial nem carta do Exército."
        if origem is None and o is None:
            return f"Diga a origem de '{fonte}': origem='oficial', 'carta' ou 'nao_oficial'. É ela que decide qual atributo vale."
        self.est["origens"].setdefault(str(fonte).strip(), origem or o)
        if origem:
            self.est["origens"][str(fonte).strip()] = origem
        return None

    def consultar_osm(self, duvida, centro=None, vista=None, janela=None, lado=300):
        """Tira UMA dúvida sobre UM lugar no OpenStreetMap. Não traz feição nenhuma para o trabalho: devolve o que ele diz haver ali e uma figura, com a imagem limpa à esquerda e o desenho dele por cima à direita.

        A licença do OpenStreetMap (ODbL) não combina com a base da DSG. Por isso ele só ajuda a entender a imagem: a feição se desenha sobre a imagem, vértice por vértice, e o que não aparece nela não entra por causa dele.
        duvida: o que você viu e não soube dizer. centro: UTM, ou pixels com vista. lado: até 600 m.
        """
        if len(str(duvida or "").strip()) < 10:
            return dict(erro="Escreva a dúvida: o que você viu na imagem e não soube dizer.")
        if janela:
            j = self.janelas()
            if janela not in j["centros"]:
                return dict(erro="Janela inexistente.")
            centro, lado = j["centros"][janela], 600
        elif centro is None:
            return dict(erro="Diga o lugar: centro, com vista se for em pixels, ou janela.")
        else:
            centro = self._coord(centro, vista)
        lado = min(float(lado), 600.0)
        m = lado / 2
        q = QgsGeometry.fromRect(QgsRectangle(centro[0] - m, centro[1] - m, centro[0] + m, centro[1] + m))
        try:
            l = [x for x in self._osm(q.boundingBox()) if geom(x["forma"], x["pts"]).intersects(q)]
        except RuntimeError as e:
            return dict(erro=f"O OpenStreetMap não respondeu: {e}")
        n = str(len(self.est["consultas"]) + 1)
        self.est["consultas"][n] = dict(duvida=str(duvida).strip(), centro=r1(centro), lado=lado, achou=[f"{self._nome_tipo(x['classe'], x['tipo'])}{' (' + x['at']['nome'] + ')' if x['at'].get('nome') else ''}" for x in l],
                                        ref=[[x["forma"], x["pts"]] for x in l])
        px = 600
        im = self._render(centro[0], centro[1], lado, px, [self._camada(self.est["imagem"])])
        tot = QImage(2 * px, px, QImage.Format.Format_RGB32)
        P = QPainter(tot)
        P.drawImage(0, 0, im)
        P.drawImage(px, 0, im)
        P.setClipRect(QRectF(px, 0, px, px))
        P.setPen(QPen(QColor("#ffff80"), 1.5, Qt.PenStyle.DashLine))
        for x in l:
            t = [QPointF(px + (a - centro[0] + m) * px / lado, (centro[1] + m - b) * px / lado) for a, b in x["pts"]]
            if x["forma"] == "p":
                P.drawEllipse(t[0], 14, 14)
            else:
                P.drawPolyline(QPolygonF(t + t[:1] if x["forma"] == "a" else t))
        P.end()
        arq = self._arq(f"consulta_osm_{n}.jpg")
        tot.save(arq, "JPG", 88)
        self._guardar("consultar_osm", consulta=n, duvida=duvida, centro=r1(centro), achou=len(l))
        return dict(consulta=n, arquivo=arq, achou=[dict(tipo=self._nome_tipo(x["classe"], x["tipo"]), classe=self._letra(x["classe"]), codigo=x["tipo"], nome=x["at"].get("nome"), etiquetas=x["texto"]) for x in l],
                    lembrete="Só referência: olhe a imagem e desenhe por ela com ver() e desenhar(). Nome daqui só se não houver dado oficial nem carta.")

    @staticmethod
    def _copia(forma, pts, refs):
        """A geometria é a mesma, vértice por vértice, de alguma referência [(forma, pontos)]? Quem desenha pela imagem não repete os vértices de outro."""
        for f, r in refs:
            tol = .05 if forma == "p" or len(pts) < 3 else .3
            if (f == "p") == (forma == "p") and sum(any(abs(a[0] - b[0]) < tol and math.dist(a, b) < tol for b in r) for a in pts) >= .9 * len(pts):
                return True
        return False

    def _baixa_osm(self, r, fundo=0):
        """Elementos do OpenStreetMap num retângulo em graus. Área com nós demais é dividida em quatro."""
        try:
            return json.loads(busca(f"{OSM_API}?bbox={r[0]:.6f},{r[1]:.6f},{r[2]:.6f},{r[3]:.6f}"))["elements"]
        except (RuntimeError, ValueError, KeyError):
            if fundo >= 3:
                raise
            x, y = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
            return [e for q in ((r[0], r[1], x, y), (x, r[1], r[2], y), (r[0], y, x, r[3]), (x, y, r[2], r[3])) for e in self._baixa_osm(q, fundo + 1)]

    def _do_osm(self, tg):
        """Etiquetas do OpenStreetMap -> (classe, tipo, atributos), ou None."""
        s = self.par["osm_sub"]
        m = next((x for x in self.par["osm"] if tg.get(x[0]) == x[1]), None)
        if not m:
            return None
        k, v, classe, tipo = m
        at = dict(nome=grande(tg.get("name")))
        if v == "substation":
            if tg.get("substation") in ("minor_distribution", "transformer", "kiosk"):
                return None
            volts = [int(x) for x in re.findall(r"\d+", tg.get("voltage", ""))]
            tipo = 1801 if tg.get("substation") == "transmission" or volts and max(volts) >= 230000 else 1802
        elif k == "power" and v in ("plant", "generator"):
            f = (tg.get("plant:source") or tg.get("generator:source") or "").split(";")[0]
            tipo = 1701 if v == "generator" and f == "wind" else s["fonte_energia"].get(f, 498)
        elif k == "man_made" and v in ("tower", "mast"):
            if tg.get("tower:type", "communication" if v == "mast" else "") != "communication":
                return None
        elif k == "leisure" and v in ("pitch", "track"):
            tipo = s["sport"].get((tg.get("sport") or "").split(";")[0], tipo)
            if (v == "track") != (tipo // 100 == 3):
                tipo = 398 if v == "track" else 298
        elif k == "landuse" and v == "quarry":
            at["tipo_produto"] = s["produto"].get((tg.get("resource") or "").split(";")[0], 0)
        elif v in ("mineshaft", "adit"):
            at["forma_extracao"] = 6
        elif v == "petroleum_well":
            at["tipo_produto"] = 3
        elif k in ("embankment", "cutting"):
            if not (tg.get("highway") or tg.get("railway")):
                return None
            at = dict(sobreposto_transportes=1)
        elif v == "pipeline":
            tipo = s["substancia"].get((tg.get("substance") or tg.get("type") or "").split(";")[0], tipo)
            if tg.get("location"):
                at["posicao_relativa"] = {"underground": 6, "overground": 2, "overhead": 3, "underwater": 5}.get(tg["location"], 0)
        elif v == "monitoring_station":
            tipo = 1610 if tg.get("monitoring:water_level") == "yes" else 1601 if tg.get("monitoring:weather") == "yes" else 1604
        elif k == "amenity" and v == "parking" and tg.get("parking", "surface") != "surface":
            return None
        elif k == "aeroway" and v != "apron":
            p = tg.get("surface", "")
            at["revestimento"] = 3 if p in ("asphalt", "paved", "concrete") else 2 if p in ("gravel", "compacted", "fine_gravel") else 1 if p in ("grass", "ground", "dirt", "unpaved", "earth") else 0
        if tg.get("disused") == "yes" or tg.get("abandoned") == "yes":
            at["situacao_fisica"] = 1
        if tipo % 100 in (95, 98) or at.get("tipo_produto") == 99:
            at["observacao"] = f"{k}={v}" + (f", sport={tg['sport']}" if tg.get("sport") else "")
        return (classe, tipo, at) if self._formas(classe, tipo) else None

    def _osm(self, caixa):
        """O que o OpenStreetMap tem de planimetria numa caixa, em metros: [dict(classe, tipo, forma, pts, at, fonte, ref, texto)]. Só para consultar_osm() e para conferir cópia; nunca vira feição."""
        b = self._tr(self.est["crs"], "EPSG:4326").transformBoundingBox(caixa)
        d = {(e["type"], e["id"]): e for e in self._baixa_osm((b.xMinimum(), b.yMinimum(), b.xMaximum(), b.yMaximum()))}
        t = self._tr("EPSG:4326", self.est["crs"])

        def xy(ids):
            q = [d["node", i] for i in ids if ("node", i) in d]
            return [(z.x(), z.y()) for z in (t.transform(QgsPointXY(e["lon"], e["lat"])) for e in q)]
        out, membros = [], {m["ref"] for (tp, _), e in d.items() if tp == "relation" and self._do_osm(e.get("tags") or {}) for m in e.get("members", []) if m["type"] == "way"}
        for (tp, i), e in d.items():
            tg = e.get("tags") or {}
            r = self._do_osm(tg)
            if not r or tp == "way" and i in membros and not tg.get("name"):
                continue
            classe, tipo, at = r
            if tp == "node":
                l = [("p", xy([i]))]
            elif tp == "way":
                p = xy(e["nodes"])
                linear = classe in (ANTROPICO, CERCA, "infra_trecho_duto") or tg.get("power") in ("line", "minor_line") or tg.get("aeroway") in ("runway", "taxiway") and tg.get("area") != "yes"
                l = [("a" if len(p) > 3 and e["nodes"][0] == e["nodes"][-1] and not linear else "l", p)]
            else:
                aneis = self._costura([d["way", m["ref"]]["nodes"] for m in e.get("members", []) if m["type"] == "way" and m.get("role") != "inner" and ("way", m["ref"]) in d])
                l = [("a", xy(a)) for a in aneis if a[0] == a[-1]]
            for forma, p in l:
                if len(p) < dict(p=1, l=2, a=4)[forma]:
                    continue
                out.append(dict(classe=classe, tipo=tipo, forma=forma, pts=[list(q) for q in (p[:-1] if forma == "a" else p)], at={k: v for k, v in at.items() if v is not None}, fonte="OSM", ref=f"{tp} {i}",
                                texto="; ".join(f"{k}={v}" for k, v in tg.items() if k not in ("source", "created_by", "name"))[:200]))
        return out

    @staticmethod
    def _costura(ls):
        """Junta pedaços de anel que se tocam nas pontas."""
        ls, out = [list(l) for l in ls], []
        while ls:
            a = ls.pop()
            mudou = True
            while mudou and a[0] != a[-1]:
                mudou = False
                for k, b in enumerate(ls):
                    if a[-1] in (b[0], b[-1]):
                        a += (b if a[-1] == b[0] else b[::-1])[1:]
                        ls.pop(k)
                        mudou = True
                        break
            out.append(a)
        return out

    def _da_camada(self, camada, rotulo, classe, tipo=None, campo_tipo=None, campo_nome=None, mapa=None, atributos=None, campos=None):
        """Feições de uma camada do projeto (ANEEL, ANM, ANAC, ANP, IPHAN, carta antiga, cadastro) como fonte. campos: {"atributo": "campo"} ou {"atributo": ("campo", {"valor": codigo})}."""
        c = self._camada(camada)
        t, out = self._tr(c.crs(), self.est["crs"]), []
        r = self._tr(self.est["crs"], c.crs()).transformBoundingBox(self._area().boundingBox())
        for f in c.getFeatures(QgsFeatureRequest().setFilterRect(r)):
            if not f.hasGeometry():
                continue
            g = QgsGeometry(f.geometry())
            g.transform(t)
            if not g.intersects(self._area()):
                continue
            v = limpo(f[campo_tipo]) if campo_tipo else None
            tp = (mapa or {}).get(v, (mapa or {}).get(str(v))) if mapa else int(v) if campo_tipo and str(v).isdigit() else tipo
            if campo_tipo and tp is None:
                continue
            at = dict(atributos or {}, **({"nome": grande(limpo(f[campo_nome]))} if campo_nome and limpo(f[campo_nome]) else {}))
            for a, z in (campos or {}).items():
                z = (z, None) if isinstance(z, str) else z
                w = limpo(f[z[0]])
                w = z[1].get(w, z[1].get(str(w))) if z[1] else w
                if w is not None:
                    at[a] = w
            forma = "pla"[g.type().value]
            partes = [[[q.x(), q.y()]] for q in (g.asMultiPoint() if g.isMultipart() else [g.asPoint()])] if forma == "p" else [[list(q) for q in p] for p in partes_linha(g)] if forma == "l" else [[list(q) for q in p[0][:-1]] for p in partes_area(g)]
            out += [dict(classe=classe, tipo=tp, forma=forma, pts=p, at=at, fonte=rotulo, ref=f"{c.name()} {f.id()}.{i}", texto=f"{campo_tipo}={v}" if campo_tipo else "") for i, p in enumerate(partes)]
        return out

    def _recorta(self, forma, pts):
        """Parte da feição dentro da área: lista de listas de pontos. Na linha e no polígono o corte é na moldura."""
        g = geom(forma, pts)
        a = self._area()
        if forma == "p":
            return [pts] if a.contains(g) else []
        if a.contains(g):
            return [pts]
        i = (g if forma == "l" or g.isGeosValid() else g.makeValid()).intersection(a)
        return [[list(q) for q in p] for p in partes_linha(i)] if forma == "l" else [[list(q) for q in p[0][:-1]] for p in partes_area(i)]

    # ======================================================== forma e busca
    def _forma(self, classe, tipo, forma, pts):
        """Escolhe a primitiva pelos mínimos da norma: (forma, pontos, medida) ou (None, motivo, medida)."""
        r, fs = self._regra(classe, tipo), self._formas(classe, tipo)
        if not r or not fs:
            return None, f"O tipo {tipo} não existe em {classe} na {self.modelo['modelo']}. Veja catalogo().", 0
        if r.get("fora"):
            return None, f"Não entra em 1:{self.escala}: {r['fora']}.", 0
        nome, pt = self._nome_tipo(classe, tipo), "p" in fs and (r["ponto"] or r.get("ponto_1_4"))
        g = geom(forma, pts)
        if forma == "a":
            if not g.isGeosValid():
                return None, "O contorno se cruza: dê os cantos em ordem.", 0
            m2 = round(g.area())
            if "a" in fs and (m2 >= self._m2(r) * .98 and (not r.get("largura_area_m") or largura(g) >= r["largura_area_m"]) or self._toca_moldura(g)):
                return "a", pts, m2
            if "l" in fs and r["linha_mm"] and r.get("largura_area_m"):  # pista ou molhe estreito: fica o eixo
                return self._forma(classe, tipo, "l", self._eixo_de(g))
            if pt:
                c = meio("a", pts)
                return "p", [list(c)], m2
            return None, f"{nome}: {m2} m², abaixo do mínimo de {self._m2(r):.0f} m² em 1:{self.escala}.", m2
        if forma == "l":
            if "l" not in fs:
                return None, f"{nome} não existe como linha: desenhe o contorno ou marque o ponto.", 0
            L = round(g.length())
            rede = classe == ENERGIA and tipo in (302, 303)  # o mínimo é da rede ligada: quem cobra é validar()
            if L >= self._m(r) * .98 or rede or self._toca_moldura(g):
                return "l", pts, L
            if pt:
                return "p", [list(meio("l", pts))], L
            return None, f"{nome}: {L} m, abaixo do mínimo de {self._m(r):.0f} m em 1:{self.escala}.", L
        if not pt:
            return None, f"{nome} não existe como ponto: desenhe {'o contorno' if 'a' in fs else 'a linha'}.", 0
        return "p", pts, 0

    @staticmethod
    def _eixo_de(g):
        q = [(v.x(), v.y()) for v in g.orientedMinimumBoundingBox()[0].asPolygon()[0]][:4]
        a, b = (0, 1) if math.dist(q[0], q[1]) < math.dist(q[1], q[2]) else (1, 2)
        m = lambda i, j: [(q[i][0] + q[j][0]) / 2, (q[i][1] + q[j][1]) / 2]  # noqa: E731
        return [m(a, b), m((a + 2) % 4, (b + 2) % 4)]

    @staticmethod
    def _parecidas(a, b, f):
        if not a.boundingBox().intersects(b.boundingBox()):
            return False
        if f == "l":
            c, d = (a, b) if a.length() <= b.length() else (b, a)
            return c.intersection(d.buffer(5, 4)).length() > .8 * c.length()
        a, b = a.makeValid(), b.makeValid()
        return a.intersection(b).area() > .5 * min(a.area(), b.area())

    @staticmethod
    def _pontos_de(g, forma):
        return [[g.asPoint().x(), g.asPoint().y()]] if forma == "p" else [list(q) for q in (G.partes_linha(g)[0] if forma == "l" else G.partes_area(g)[0][0][:-1])]

    def _procura(self, tipos):
        """Busca na imagem, quadro a quadro: [(campo, solar ou solo, dict(cantos, m2, nota))]."""
        p, im, b, area = self.par["proposta"], self._camada(self.est["imagem"]), self._area().boundingBox(), self._area()
        QUADRO, MARGEM = 600.0, 120.0
        lado = QUADRO + 2 * MARGEM
        px, achados = int(round(lado / V.MPP)), []
        for j in range(math.ceil(b.height() / QUADRO)):
            for i in range(math.ceil(b.width() / QUADRO)):
                x, y = b.xMinimum() + (i + .5) * QUADRO, b.yMinimum() + (j + .5) * QUADRO
                q = poligono([[(x + u * QUADRO / 2, y + v * QUADRO / 2) for u, v in ((-1, -1), (1, -1), (1, 1), (-1, 1))]])
                if not q.intersects(area):
                    continue
                m, gt = matriz(self._render(x, y, lado, px, [im])), (x - lado / 2, V.MPP, 0, y + lado / 2, 0, -V.MPP)
                l = [("campo", r) for r in V.campos(m, gt, p["campo_min_m2"], p["campo_max_m2"])] if "campo" in tipos else []
                l += [("solar", r) for r in V.solares(m, gt, p["solar_min_m2"])] if "solar" in tipos else []
                l += [("solo", r) for r in V.solos(m, gt, p["solo_min_m2"], p["solo_max_verde"])] if "solo" in tipos else []
                for t, r in l:
                    c = r["cantos"].mean(0)
                    if t == "solo" or max(abs(c[0] - x), abs(c[1] - y)) <= QUADRO / 2:
                        achados.append((t, r))
        return achados

    # ========================================================= regras comuns
    def _rede(self, xs):
        """Comprimento da rede de linhas ligadas a que cada linha pertence. xs: {chave: geometria}."""
        ks, gs = list(xs), list(xs.values())
        ind, dono = G.indice(gs), list(range(len(gs)))

        def raiz(i):
            while dono[i] != i:
                i = dono[i]
            return i
        for i, g in enumerate(gs):
            for j in ind.intersects(g.boundingBox().buffered(1)):
                if j > i and g.distance(gs[j]) < .5:
                    dono[raiz(j)] = raiz(i)
        tot = collections.defaultdict(float)
        for i, g in enumerate(gs):
            tot[raiz(i)] += g.length()
        return {k: tot[raiz(i)] for i, k in enumerate(ks)}

    def _espaciais(self, xs):
        """Regras espaciais, com as oficiais da planimetria (passo 29 do workflow da Topo 2.0). xs: {chave: dict(classe, forma, at, g)}.

        Devolve [(código, grau, texto, [chaves], ponto ou None)].
        """
        out, ks = [], list(xs)
        gs = [xs[k]["g"] if xs[k]["forma"] != "a" or xs[k]["g"].isGeosValid() else xs[k]["g"].makeValid() for k in ks]
        gk, ind, agua = dict(zip(ks, gs)), G.indice(gs), self._hidro()
        T = {k: xs[k]["at"].get("tipo") for k in ks}
        F = {k: (xs[k]["classe"], xs[k]["forma"]) for k in ks}
        linhas = [gk[k] for k in ks if F[k] == (ENERGIA, "l") and T[k] in (302, 303)]
        il = G.indice(linhas)

        def ap(c, grau, t, *fs, p=None):
            out.append((c, grau, t, list(fs), p))

        def perto(g, m):
            return [ks[i] for i in ind.intersects(g.boundingBox().buffered(m)) if gs[i].distance(g) <= m]
        for i, k in enumerate(ks):
            x, g, t, cl, fo = xs[k], gs[i], T[k], *F[k]
            nome = self._nome_tipo(cl, t)
            # --- energia
            if (cl, fo) == (ENERGIA, "p") and t in NO_DA_REDE:
                d = [linhas[j].distance(g) for j in il.intersects(g.boundingBox().buffered(200))]
                if not d or min(d) > self.par["torre_na_linha_m"]["valor"]:
                    ap("E01", "erro", f"{nome} fora da linha de energia" + (f" (a {dec(min(d))} m)" if d and min(d) < 200 else ": não há linha até 200 m"), k)
            if (cl, fo) == (ENERGIA, "a") and t in SUBESTACAO:
                if not any(F[j] == (ENERGIA, "p") and T[j] in SUBESTACAO and g.contains(gk[j]) for j in perto(g, 0)):
                    ap("E02", "erro", "Subestação em polígono sem o ponto de subestação dentro", k)
            if cl == ENERGIA and t == 405 and fo == "a" and not any(T[j] in (1701, 1702) for j in perto(g, 0) if F[j][0] == ENERGIA):
                ap("E03", "erro", "Central eólica sem aerogerador dentro", k)
            # --- água
            if not agua.isEmpty() and agua.intersects(g):
                parte = 1.0 if fo == "p" else (g.intersection(agua).length() / g.length() if fo == "l" else g.intersection(agua).area() / g.area())
                if parte > .5 and (cl == MINERAL and t not in (8, 6) or cl == ENERGIA and t not in (407, 408, 303, 302, 1401) or cl == INFRA and t in (1201, 1301, 1601, 1701) or cl == OCUPACAO and t not in (1201, 1202, 1101, 1610, 1611, 1613, 1614)):
                    ap("H01", "erro", f"{nome} dentro de massa d'água", k)
            if cl == INFRA and t in (701, 801, 1400, 1401, 1402, 1495) and (agua.isEmpty() or agua.distance(g) > 5):
                ap("H02", "erro", f"{nome} fora da água", k)
            if cl == INFRA and t in range(1938, 1945) and self._acha(self._nomes("agua")) and (agua.isEmpty() or agua.distance(g) > 20) and (self._perto_de_eixo(g, "H", 20) is None):
                ap("H02", "conferir", f"{nome} longe da água", k)
            # --- ferrovia
            if cl == INFRA and t in (1601, 1701) and self._acha(self._nomes("F")) and ((d := self._perto_de_eixo(g, "F", 1)) is None or d > .05):
                ap("F01", "erro", f"{nome} não toca a ferrovia", k)
            # --- via por cima
            if fo == "a" and (cl == OCUPACAO and t // 100 in (1, 2, 7, 10) or cl == ENERGIA) and (l := self._sobre_eixo(g)):
                ap("T03", "erro", f"{'Via' if l == 'R' else 'Ferrovia'} passa por dentro de {nome}", k)
            if fo == "a" and cl == OCUPACAO and t // 100 == 2:
                self._predios()
                s = max((g.intersection(self._edif[j]).area() for j in self._iedif.intersects(g.boundingBox())), default=0)
                if s > .2 * g.area():
                    ap("T04", "erro", f"{nome} em cima de uma edificação ({s:.0f} m²)", k)
            if cl == ANTROPICO and x["at"].get("sobreposto_transportes") == 1 and self._acha(self._nomes("R")) and self._perto_de_eixo(g, "RF", self.par["antropico_ate_via_m"]["valor"]) is None:
                ap("C01", "erro", f"{nome} sobreposto a transporte, mas sem via nem ferrovia por perto", k)
            # --- repetição e sobreposição
            for j in ind.intersects(g.boundingBox().buffered(self.par["repetida_m"]["valor"])):
                if j <= i:
                    continue
                k2, h = ks[j], gs[j]
                if F[k2][0] != cl:
                    continue
                t2, f2 = T[k2], F[k2][1]
                conj = cl == ENERGIA and (t in SUBESTACAO and t2 in SUBESTACAO and fo != f2 or {t, t2} & {405} and {t, t2} & {1701, 1702} or 1401 in (t, t2) and t != t2)
                if conj or cl == ENERGIA and "l" in (fo, f2) and fo != f2:
                    continue
                if fo == f2 == "a":
                    s = g.intersection(h).area()
                    menor = min(g.area(), h.area())
                    aninhada = cl == OCUPACAO and (t // 100 == 3) != (t2 // 100 == 3) or cl == OCUPACAO and t // 100 != t2 // 100 and s > .98 * menor
                    if s > max(1.0, .01 * menor) and not aninhada:
                        ap("T01", "erro", f"{'Repetida' if s > .9 * menor else 'Sobreposta'}: {nome} e {self._nome_tipo(cl, t2)}, {s:.0f} m² em comum", k, k2)
                elif fo == f2 == "p":
                    m = 1.0 if t != t2 or t == 1401 else self.par["repetida_m"]["valor"]
                    if (d := g.distance(h)) < m:
                        ap("T02", "erro" if d < 3 else "conferir", f"Dois pontos de {nome} a {dec(d)} m", k, k2)
                elif fo == f2 == "l":
                    a, b = (g, h) if g.length() <= h.length() else (h, g)
                    if t == t2 and a.length() > 1 and a.intersection(b.buffer(2, 4)).length() > .8 * a.length():
                        ap("T01", "erro", f"Linha repetida: {nome}", k, k2)
                elif t == t2 and g.intersects(h) and t != 1401:
                    ap("T02", "erro", f"{nome} duas vezes: {NOME_FORMA[fo]} e {NOME_FORMA[f2]}", k, k2)
            # --- obstáculo vertical
            if cl == VERTICAL and not any(F[j][0] in (ENERGIA, INFRA) and F[j][1] == "p" for j in perto(g, 5)):
                q = g.buffer(15, 4).boundingBox()
                self._predios()
                if not self._iedif.intersects(q) and not any(z.intersects(q) for z in self._geoms([c for c in self._acha(self._nomes("edificacao")) if c.geometryType().value == 0])):
                    ap("V02", "conferir", "Obstáculo vertical sem torre, antena, aerogerador nem edificação no lugar", k)
        # --- ponta de linha solta perto da moldura
        for k in ks:
            if F[k][1] == "l" and F[k][0] in (ENERGIA, "infra_trecho_duto"):
                for q in (xs[k]["pts"][0], xs[k]["pts"][-1]):
                    if self._dentro(q) and .5 < self._borda(q) < 30:
                        ap("L02", "conferir", f"Linha para a {self._borda(q):.0f} m da moldura: leve até ela", k, p=tuple(q))
        return out

    def _minimos(self, xs):
        """[(código, grau, texto, [chave])]: mínimos da ET-ADGV, forma e o que não entra na escala. Feição que toca a moldura não é cobrada pelo tamanho."""
        out, por = [], {}
        for k, x in xs.items():
            if x["forma"] == "l" and x["classe"] == ENERGIA and x["at"].get("tipo") in (302, 303):
                por[k] = x["g"]
        rede = self._rede(por)
        toca = {k: self._toca_moldura(g) for k, g in por.items()}
        for k, x in xs.items():
            t = x["at"].get("tipo")
            r, g = self._regra(x["classe"], t), x["g"]
            if not r:
                continue
            nome = self._nome_tipo(x["classe"], t)
            if r.get("fora"):
                out.append(("M03", "erro", f"{nome} não entra em 1:{self.escala}: {r['fora']}", [k]))
                continue
            if x["forma"] == "p" and r.get("ponto_na_area_edificada") == "so_com_nome" and not x["at"].get("nome") and self._na_edificada(g):
                out.append(("M04", "conferir", f"{nome} em ponto dentro da área edificada, sem nome: só entra se for referência (ET-RDG 2025)", [k]))
            if x["forma"] == "p" or self._toca_moldura(g):
                continue
            if x["forma"] == "a" and g.isGeosValid() and g.area() < self._m2(r) * .98:
                p = "p" in self._formas(x["classe"], t) and r["ponto"]
                out.append(("M01", "erro", f"{nome} com {g.area():.0f} m², menor que o mínimo de {self._m2(r):.0f} m²: " + ("deve ser ponto" if p else "não entra"), [k]))
            if x["forma"] == "l":
                L = rede.get(k, g.length())
                if k in rede and any(toca[j] and por[j].distance(g) < 1 for j in por):
                    continue
                if L < self._m(r) * .98:
                    out.append(("M02", "erro", f"{nome} com {L:.0f} m, menor que o mínimo de {self._m(r):.0f} m", [k]))
        return out

    def _erros_de_atributo(self, cam, at):
        """[(campo, texto, 'erro' ou 'incomum')] pelos domínios e pelas regras oficiais de atributação."""
        from qgis.core import QgsExpression, QgsExpressionContext, QgsExpressionContextUtils, QgsFeature, QgsField, QgsFields, NULL
        if not hasattr(self, "_regras"):
            self._regras = {}
        if cam not in self._regras:
            fs = QgsFields()
            for a in self._atributos(cam):
                fs.append(QgsField(a["nome"], TIPO[a["tipo"].split("(")[0]]))
            fs.append(QgsField("observacao", TIPO["varchar"]))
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
                out.append((a["nome"], f"{a['nome']} = {v} não existe no domínio", "erro"))
            else:
                continue
            ruins.add(a["nome"])
        ctx.setFeature(f)
        for r, x in rs:
            if r["atributo"] not in ruins and "tipo" not in ruins and x.evaluate(ctx):
                out.append((r["atributo"], r["descricao"], "incomum" if r["tipo_estilo"] == "Atributo incomum" else "erro"))
        return out

    # ============================================================== esquadro
    def _na_camada(self, pts, crs):
        """Pontos no sistema da camada, com as duas coordenadas na mesma unidade (graus viram 'metros' iguais nos dois eixos)."""
        t = self._tr(self.est["crs"], crs)
        k = 111320.0 if t.destinationCrs().isGeographic() else 1.0
        return [(q.x() * k, q.y() * k) for q in (t.transform(QgsPointXY(*p)) for p in pts)], k

    def _reto(self, pts, crs):
        """Contorno em esquadro no sistema da camada de destino, que é onde o DSGTools mede os ângulos. Devolve em UTM."""
        q, k = self._na_camada(pts, crs)
        r = self._tr(crs, self.est["crs"])
        return [[v.x(), v.y()] for v in (r.transform(QgsPointXY(x / k, y / k)) for x, y in G.esquadro(q, 3.0))]

    # =============================================================== desenho
    def _pinta(self, P, itens, centro, lado, px, ox=0.0, oy=0.0, ids=True, grosso=2.0):
        """itens: [(rótulo, letra ou cor, forma, pontos)]. Devolve os rótulos visíveis."""
        k, vis, rot, m = px / lado, [], [], lado / 2

        def T(p):
            return QPointF(ox + (p[0] - centro[0] + m) * k, oy + (centro[1] + m - p[1]) * k)

        def dentro(p):
            return abs(p[0] - centro[0]) < m and abs(p[1] - centro[1]) < m
        P.save()
        P.setClipRect(QRectF(ox, oy, px, px))
        P.setBrush(Qt.BrushStyle.NoBrush)
        for nome, cor, forma, pts in itens:
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            if max(xs) < centro[0] - m or min(xs) > centro[0] + m or max(ys) < centro[1] - m or min(ys) > centro[1] + m:
                continue
            P.setPen(QPen(QColor(COR.get(cor, CORES.get(cor, cor))), grosso))
            if forma == "a":
                P.drawPolygon(QPolygonF([T(p) for p in pts]))
                q = next((p for p in sorted(pts, key=lambda p: -p[0] - p[1]) if dentro(p)), None) or (centro if G.poligono([pts]).contains(ponto(centro)) else None)
            elif forma == "l":
                P.drawPolyline(QPolygonF([T(p) for p in pts]))
                L = G.comprimento(pts)
                am = [p for p in (G.ponto_em(pts, L * i / 40)[0] for i in range(41)) if dentro(p)]
                q = am[len(am) // 3] if am else None
            else:
                q = pts[0]
                P.drawEllipse(T(q), 6, 6)
                P.drawPoint(T(q))
            vis.append(nome)
            if q is not None:
                rot.append((nome, T(q), cor))
        if ids:
            P.setFont(QFont("Arial", 8, QFont.Weight.Bold))
            for nome, q, cor in rot:
                w = 7 * len(str(nome)) + 4
                P.fillRect(QRectF(q.x() + 6, q.y() - 14, w, 13), QColor(0, 0, 0, 170))
                P.setPen(QColor(COR.get(cor, CORES.get(cor, cor))))
                P.drawText(QRectF(q.x() + 6, q.y() - 14, w, 13), int(Qt.AlignmentFlag.AlignCenter), str(nome))
        P.restore()
        return vis

    def _fundo(self):
        """Vias, ferrovia, drenagem e contorno da área edificada, para _desenha()."""
        l = [("", x, "l", [[(q.x(), q.y()) for q in g.asPolyline()]]) for x, g in self._eixos()]
        return l + [("", "A", "l", [a for p in partes_area(self._edificada()) for a in p])]
