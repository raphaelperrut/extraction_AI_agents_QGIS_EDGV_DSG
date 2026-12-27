# -*- coding: utf-8 -*-
"""Demais meios de transporte da EDGV Topo: viadutos, túneis, dutos, balsas, calçadões, teleféricos, pistas de pouso.

As funções entram na classe Via (agente.py). Cada feição é um item com número próprio ("T12" nas vistas).
Viaduto e túnel são atributos do trecho de via. Na Topo 2.0 ficam só nele (infra_elemento_viario_l é para a obra sem via,
changelog da Topo 2.0, seção 1.8). Na Topo 1.4 o agente também grava a linha na classe, com a mesma geometria do trecho.
"""
import collections
import json
import os
import re
import uuid

from qgis.core import (Qgis, QgsExpression, QgsExpressionContext, QgsExpressionContextUtils, QgsFeature, QgsFeatureRequest, QgsField,
                       QgsFields, QgsGeometry, QgsPointXY, QgsProject, QgsVectorLayer, QgsWkbTypes, NULL)
from qgis.PyQt.QtCore import QMetaType, QRectF, Qt, QUrl
from qgis.PyQt.QtGui import QColor, QPen, QPolygonF

from . import atributos as A
from .fontes import CARTA, OFICIAL, OPERADOR, e_osm, fonte_invalida, nivel
from .rede import comprimento, ponto_em, projeta, recorta, simplifica

ELEMENTO = "infra_elemento_viario_l"
OBRAS = (101, 102, 301, 302)  # as que cruzam água (ponte, vau, bueiro) são do agente de interseção
NOME_OBRA = {101: "túnel", 102: "passagem subterrânea", 301: "passagem elevada", 302: "viaduto"}
NA_VIA = "obras gravadas no trecho de via"
DUTO, BALSA, HIDRO = "infra_trecho_duto_l", "infra_travessia_hidroviaria_l", "infra_trecho_hidroviario_l"
OSM = "não oficial: OpenStreetMap"
CALCADAO, PISTA, INFRA = "infra_mobilidade_urbana_l", "infra_pista_pouso_", "infra_elemento_infraestrutura_"
CORES = {DUTO: "#ff7a00", BALSA: "#3d7bff", HIDRO: "#3d7bff", CALCADAO: "#b6ff3d", ELEMENTO: "#ff2020"}

# etiquetas do OpenStreetMap que interessam, no formato do Overpass
CONSULTA = ['["man_made"~"^(pipeline|goods_conveyor|penstock|pier|quay)$"]', '["pipeline"]', '["route"="ferry"]', '["aerialway"]',
            '["railway"="funicular"]', '["highway"="pedestrian"]', '["highway"~"^(footway|path|steps|cycleway)$"]["bridge"]',
            '["highway"~"^(footway|path|steps|cycleway)$"]["tunnel"]', '["aeroway"~"^(runway|taxiway|helipad)$"]',
            '["waterway"="fairway"]', '["waterway"]["bridge"="aqueduct"]', '["seamark:type"="fairway"]', '["lock"="yes"]', '["amenity"="ferry_terminal"]',
            '["harbour"="yes"]["landuse"!="industrial"]']
CONDUZ = [(("natural_gas", "gas", "cng", "lng", "lpg", "propane"), 308), (("crude_oil", "petroleum", "crude"), 306), (("oil",), 302),
          (("gasoline", "petrol"), 303), (("ethanol", "alcohol", "ethyl_alcohol"), 304), (("kerosene", "jet_fuel"), 305), (("naphtha",), 307),
          (("water", "drinking_water", "hot_water", "raw_water", "steam"), 301), (("sewage",), 310), (("wastewater", "effluent", "slurry"), 309),
          (("rainwater", "stormwater"), 101)]


def _num(v):
    m = re.match(r"\s*(\d+(?:[.,]\d+)?)", str(v or ""))
    return float(m.group(1).replace(",", ".")) if m else None


def nome_obra(texto):
    """nome_proprio(), mas guarda sigla e código de duto e de pista como estão ("GASAN", "OSSP-SSPC 18")."""
    t = re.sub(r"\s+", " ", str(texto or "")).strip()
    if t == t.upper() and (re.search(r"[A-Z]-?\d|\d+$|[A-Z]-[A-Z]", t) or (" " not in t and 2 < len(t) < 8)):
        return t or None
    return A.nome_proprio(t)


def do_osm(t, geom, versao):
    """Etiquetas do OSM -> (camada, atributos, fontes) ou texto com o motivo de não entrar, ou None se não é do assunto.

    geom: "p", "l" ou "a" (o que o OSM desenhou). O que o OSM não diz fica com fonte "padrao", para o agente conferir.
    """
    a, f = dict(situacao_fisica=3), {}

    def poe(fonte=OSM, **k):
        a.update(k)
        f.update({x: fonte for x in k})
    nome = nome_obra(t.get("name"))
    if nome:
        poe(nome=nome)
    for k in ("disused", "abandoned"):
        if t.get(k) == "yes":
            poe(situacao_fisica=1)
    mm, hw, ar, ae = t.get("man_made"), t.get("highway"), t.get("aerialway"), t.get("aeroway")
    if any(t.get(k) in ("proposed",) for k in ("man_made", "highway", "aerialway", "aeroway")):
        return "planejado, não construído"
    if mm in ("pipeline", "penstock") or (t.get("pipeline") and geom == "l") or (t.get("bridge") == "aqueduct" and t.get("waterway")):
        if geom != "l":
            return "peça ou estação do duto, não é trecho"
        s = (t.get("substance") or t.get("product") or t.get("content") or ("water" if t.get("waterway") or mm == "penstock" else "")).lower()
        tipo = next((c for l, c in CONDUZ if s in l), None)
        if tipo == 308 and versao == "2.0":
            tipo = 311 if t.get("usage") == "transmission" else 312 if t.get("usage") == "distribution" else 308
        if tipo:
            poe(tipo=tipo)
        elif s:
            poe(tipo=398, observacao=f"Conteúdo no OpenStreetMap: {s}")
        else:
            poe("padrao", tipo=300)
        pos = {"underground": 6, "underwater": 5, "overground": 2, "surface": 2, "overhead": 3}.get(t.get("location"))
        if t.get("bridge") not in (None, "no"):
            pos = 3
        if pos is None and t.get("tunnel") not in (None, "no"):
            pos = 6
        if pos:
            poe(posicao_relativa=pos)
        else:
            poe("padrao", posicao_relativa=0 if versao == "2.0" else A.A_PREENCHER)
        return DUTO, a, f
    if mm == "goods_conveyor":
        s = str(t.get("resource") or t.get("substance") or "").lower()
        if any(x in s for x in ("ore", "iron", "coal", "bauxite", "limestone", "mineral")):
            poe(tipo=201)
        elif any(x in s for x in ("grain", "soy", "corn", "wheat")):
            poe(tipo=202)
        else:
            poe("padrao", tipo=298)
        if t.get("bridge") or t.get("location") == "overhead":
            poe(posicao_relativa=3)
        else:
            poe("padrao", posicao_relativa=0 if versao == "2.0" else A.A_PREENCHER)
        return DUTO, a, f
    if t.get("route") == "ferry":
        if geom != "l":
            return None
        a.pop("situacao_fisica")
        carro = any(t.get(k) in ("yes", "designated") for k in ("motor_vehicle", "motorcar", "vehicle", "hgv"))
        if carro or t.get("motor_vehicle") == "no" or t.get("motorcar") == "no":
            poe(tipo=1 if carro else 2)
        else:
            poe("padrao", tipo=1)
        return BALSA, a, f
    if t.get("waterway") == "fairway" or t.get("seamark:type") == "fairway":
        return (HIDRO, a, f) if geom == "l" else None
    if hw == "pedestrian":
        if geom != "l" or t.get("area") == "yes":
            return "largo ou praça de pedestre em área; o calçadão da EDGV é linha"
        poe(tipo=1)
        return CALCADAO, a, f
    if hw in ("footway", "path", "steps", "cycleway"):
        if geom != "l":
            return None
        if t.get("bridge") not in (None, "no"):
            poe(tipo=609 if t.get("bridge") in ("log", "simple_wood") or (hw == "path" and t.get("material") == "wood") else 608)
        elif t.get("tunnel") not in (None, "no"):
            poe(tipo=607)
        else:
            return None
        return INFRA + "l", a, f
    if ar:
        if geom != "l" or ar in ("pylon", "station", "zip_line"):
            return None
        if ar in ("cable_car", "gondola", "mixed_lift", "chair_lift"):
            poe(tipo=2001)
        else:
            poe(tipo=2098, observacao="Transporte de carga por cabo" if ar == "goods" else f"Caminho aéreo ({ar} no OpenStreetMap)")
        return INFRA + "l", a, f
    if t.get("railway") == "funicular":
        if geom != "l":
            return None
        poe(tipo=1501)
        return INFRA + "l", a, f
    if ae in ("runway", "taxiway", "helipad"):
        rev = next((c for l, c in ((A.PAVIMENTADO | A.CALCADO, 3), (A.PRIMARIO, 2), (A.LEITO, 1)) if t.get("surface") in l), None)
        poe(OSM if rev else "padrao", revestimento=rev or 0)
        uso = 12 if t.get("military") or t.get("landuse") == "military" else 6 if t.get("access") in ("private", "no") else None
        poe(OSM if uso else "padrao", uso_pista=uso or 0)
        poe(tipo={"runway": 9, "taxiway": 10, "helipad": 11}[ae])
        if _num(t.get("ele")):
            poe(altitude=_num(t.get("ele")))
        if not nome and t.get("ref"):
            poe(nome=f'{"Pista" if ae == "runway" else "Táxi" if ae == "taxiway" else "Heliponto"} {t["ref"]}')
        return PISTA + ("p" if ae == "helipad" else geom if geom in "la" else "l"), a, f
    if t.get("lock") == "yes":
        poe(tipo=1001)
        return INFRA + geom, a, f
    if mm in ("pier", "quay") or t.get("amenity") == "ferry_terminal":
        poe("padrao", tipo=1938 if mm == "quay" else 1942 if mm == "pier" else 1944)
        return INFRA + geom, a, f
    return None


class Transportes:
    """Parte da classe Via que cuida das demais classes de transporte."""

    @property
    def tr(self):
        return self.rede.outros

    @property
    def mt(self):
        return self.modelos_t[self.est["modelo"]]

    @property
    def _obra_na_classe(self):
        return self.est["modelo"] in self.par["obra_tambem_na_classe"]["modelos"]

    # ============================================================ utilidades
    def _g(self, i):
        r = self.tr[i]
        p = [QgsPointXY(*q) for q in r["pts"]]
        s = r["camada"][-1]
        return QgsGeometry.fromPointXY(p[0]) if s == "p" else QgsGeometry.fromPolylineXY(p) if s == "l" else QgsGeometry.fromPolygonXY([p])

    def _padrao_t(self, camada):
        """Valores iniciais de uma classe; o que é obrigatório e ninguém informou fica 9999 (a preencher)."""
        fixo = dict(visivel=1, justificativa_txt=2, situacao_fisica=3, simb_ponto=2, config_comprimento_simb=2,
                    exibir_lado_simbologia=1, exibir_ponta_simbologia=1)
        return {a["nome"]: fixo.get(a["nome"], A.A_PREENCHER) if a["obrigatorio"] else None for a in self.mt["classes"][camada]["atributos"]}

    def _confere_t(self, camada, novos):
        if camada not in self.mt["classes"]:
            return dict(erro=f"Classe {camada} fora deste agente.", classes=list(self.mt["classes"]))
        cod = {a["nome"]: a for a in self.mt["classes"][camada]["atributos"]}
        for k, v in novos.items():
            if k not in cod:
                return dict(erro=f"{camada} não tem o atributo {k}.", atributos=list(cod))
            d = cod[k].get("valores")
            if d and str(v) not in d and v != A.A_PREENCHER:
                return dict(erro=f"Valor {v} fora do domínio de {k}.", valores=d)
        meus = self.mt["classes"][camada]["tipos_do_agente"]
        if meus and novos.get("tipo") not in (None, A.A_PREENCHER) and novos["tipo"] not in meus:
            return dict(erro=f'Tipo {novos["tipo"]} de {camada} é de outro agente.', tipos=meus)
        return None

    def _novo_t(self, camada, pts, at, fonte, origem, **extra):
        a = self._padrao_t(camada)
        f = {k: "padrao" for k, v in a.items() if v is not None}
        nomes = set(a)
        a.update({k: v for k, v in at.items() if k in nomes})
        f.update({k: v for k, v in fonte.items() if k in nomes})
        self.rede.n_outros += 1
        i = self.rede.n_outros
        self.tr[i] = dict(camada=camada, pts=[(float(p[0]), float(p[1])) for p in pts], at=a, fonte=f, origem=origem, visto=False, **extra)
        return i

    # ============================================================== insumos
    def consultar_transportes(self, folga=300):
        """Consulta o OpenStreetMap sobre dutos, balsas, calçadões, passarelas, caminhos aéreos, pistas de pouso e afins.

        Nada entra no resultado: cada item vem com a classe provável e o lugar, para o agente olhar na imagem e desenhar com
        novo_transporte(), ou dispensar(id, motivo).
        """
        g = self._area().buffer(folga, 4)
        g.transform(self._tr(self.est["crs"], "EPSG:4326"))
        b = g.boundingBox()
        cx = f"{b.yMinimum():.6f},{b.xMinimum():.6f},{b.yMaximum():.6f},{b.xMaximum():.6f}"
        q = "[out:json][timeout:90];(" + "".join(f"nwr{s}({cx});" for s in CONSULTA) + ");(._;>;);out body;"
        d, origem = self._osm(b"data=" + bytes(QUrl.toPercentEncoding(q)), b, None)
        with open(self._arq("osm_transportes.json"), "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        r = dict(servidor=origem, referencias=self.referencias_transportes())
        self._guardar("consultar_transportes", referencias=len(r["referencias"]))
        return r

    def referencias_transportes(self):
        """O que as fontes têm de transporte na área, além das vias: id, classe e atributos prováveis, medida e onde ver()."""
        out, area = [], self._area()
        for _, fonte, _, l in self._referencias(vias=False):
            for i, nome, g, _ in l:
                p = (g.interpolate(g.length() / 2) if g.type() == QgsWkbTypes.GeometryType.LineGeometry and not g.isMultipart() else g.pointOnSurface()).asPoint()
                out.append(dict(id=i, fonte=fonte, nome=nome, metros=round(g.length()), centro=(round(p.x(), 1), round(p.y(), 1))))
        if os.path.exists(self._arq("osm_transportes.json")):
            for w, tg, geom, p in self._itens_osm():
                r = do_osm(tg, geom, self.est["modelo"])
                g = QgsGeometry.fromPointXY(QgsPointXY(*p[0])) if geom == "p" else QgsGeometry.fromPolylineXY([QgsPointXY(*q) for q in p])
                if r is None or isinstance(r, str) or r[0] not in self.mt["classes"] or not g.intersects(area):
                    continue
                g = g.intersection(area)
                q = (g.interpolate(g.length() / 2) if geom != "p" and not g.isMultipart() else g.pointOnSurface()).asPoint()
                out.append(dict(id="osm:" + w, fonte=OSM, classe=r[0], sugestao={k: v for k, v in r[1].items() if r[2].get(k) == OSM},
                                metros=round(g.length()), centro=(round(q.x(), 1), round(q.y(), 1))))
        return out

    def transportes_procurados(self, como):
        """Declara que os demais transportes foram procurados na área e como (imagem, fontes). Sem isso, gravar() recusa."""
        self.est["procurados"] = como
        self._guardar("transportes_procurados", como=como)
        return dict(feicoes=len(self.tr))

    def _itens_osm(self):
        """(id, etiquetas, geometria p/l/a, pontos em UTM) de tudo o que veio no arquivo do OSM."""
        with open(self._arq("osm_transportes.json"), encoding="utf-8") as f:
            d = json.load(f)
        t, pos = self._tr("EPSG:4326", self.est["crs"]), {}
        vias = {e["id"]: e for e in d["elements"] if e["type"] == "way"}
        for e in d["elements"]:
            if e["type"] == "node":
                p = t.transform(QgsPointXY(e["lon"], e["lat"]))
                pos[e["id"]] = (p.x(), p.y())
        visto = set()
        for e in d["elements"]:  # rota de balsa e duto às vezes são relação: as etiquetas valem para cada membro
            if e["type"] == "relation" and (e.get("tags", {}).get("route") in ("ferry",) or e.get("tags", {}).get("type") == "pipeline" or
                                            e.get("tags", {}).get("man_made") == "pipeline"):
                for m in e.get("members", []):
                    if m["type"] == "way" and m["ref"] in vias:
                        w = vias[m["ref"]]
                        w["tags"] = {**{k: v for k, v in e["tags"].items() if k != "type"}, **w.get("tags", {})}
        for e in d["elements"]:
            tg = e.get("tags") or {}
            if e["type"] == "node" and tg:
                yield f'n{e["id"]}', tg, "p", [pos[e["id"]]]
            elif e["type"] == "way" and tg and e["id"] not in visto:
                visto.add(e["id"])
                p = [pos[n] for n in e["nodes"] if n in pos]
                fechada = len(p) > 3 and e["nodes"][0] == e["nodes"][-1]
                area = fechada and (tg.get("area") == "yes" or tg.get("man_made") in ("pier", "quay") or tg.get("aeroway") == "helipad" or
                                    tg.get("amenity") == "ferry_terminal" or tg.get("area:aeroway"))
                if len(p) > 1:
                    yield str(e["id"]), tg, "a" if area else "l", p

    def _pista_area(self, p, largura):
        """Eixo + largura -> polígono, quando a pista passa do mínimo de 1 mm² na carta."""
        g = QgsGeometry.fromPolylineXY([QgsPointXY(*q) for q in p])
        if comprimento(p) * largura < self.par["pista_area_mm2"]["valor"] * (self.escala / 1000.0) ** 2:
            return PISTA + "l", p
        b = g.buffer(largura / 2, 4, Qgis.EndCapStyle.Flat, Qgis.JoinStyle.Miter, 5).asPolygon()[0]
        return PISTA + "a", [(q.x(), q.y()) for q in b]

    def _emendar_t(self):
        """Une linhas da mesma classe que se tocam ponta com ponta e têm os mesmos atributos (as bases repartem à toa)."""
        n, mudou = 0, True
        while mudou:
            mudou, pontas = False, collections.defaultdict(list)
            for i, r in self.tr.items():
                if r["camada"][-1] == "l" and len(r["pts"]) > 1:
                    for k in (0, -1):
                        pontas[(r["camada"], round(r["pts"][k][0], 1), round(r["pts"][k][1], 1))].append((i, k))
            for l in pontas.values():
                if len(l) != 2 or l[0][0] == l[1][0]:
                    continue
                (i, a), (j, b) = l
                if i not in self.tr or j not in self.tr or self.tr[i]["at"] != self.tr[j]["at"]:
                    continue
                p = self.tr[i]["pts"][::-1] if a == 0 else self.tr[i]["pts"]
                q = self.tr[j]["pts"] if b == 0 else self.tr[j]["pts"][::-1]
                self.tr[i]["pts"] = p + q[1:]
                self.tr[i]["visto"] = self.tr[i]["visto"] and self.tr[j]["visto"]
                self.tr[i]["origens"] = sorted({*self.tr[i].get("origens", [self.tr[i]["origem"]]), *self.tr[j].get("origens", [self.tr[j]["origem"]])})
                del self.tr[j]
                n, mudou = n + 1, True
                break
        return n

    def juntar_dutos(self, distancia=None):
        """Feixe de dutos do mesmo tipo e posição, lado a lado, vira uma linha só (a do meio), com os nomes e a conta em observacao.

        distancia: entre vizinhos do feixe, em metros. Padrão: 1 mm na carta (25 m em 1:25.000), porque o símbolo de um cobriria o outro.
        """
        d, feitos = distancia or self.minimo("feixe_dutos_mm"), []
        while True:
            l = [i for i, r in self.tr.items() if r["camada"] == DUTO]
            geo = {i: self._g(i) for i in l}

            def junto(i, j):
                if any(self.tr[i]["at"].get(k) != self.tr[j]["at"].get(k) for k in ("tipo", "posicao_relativa", "situacao_fisica")):
                    return False
                a, b = sorted((geo[i], geo[j]), key=lambda g: g.length())
                return a.length() > 0.8 * b.length() and b.buffer(d, 6).contains(a) or a.difference(b.buffer(d, 6)).length() < 0.1 * a.length() < 0.115 * b.length()
            feixe = next((f for f in ([i] + [j for j in l if j != i and junto(i, j)] for i in l) if len(f) > 1), None)
            if not feixe:
                break
            centro = min(feixe, key=lambda i: sum(geo[i].interpolate(geo[i].length() / 2).distance(geo[j]) for j in feixe))
            r = self.tr[centro]
            nomes = sorted({x for i in feixe for x in str(self.tr[i]["at"].get("nome") or "").split(" / ") if x})
            n = sum(self.tr[i].get("feixe", 1) for i in feixe)
            r["feixe"] = n
            r["origens"] = sorted({o for i in feixe for o in self.tr[i].get("origens", [self.tr[i]["origem"]])})
            r["at"]["nome"] = " / ".join(nomes) or None
            r["at"]["observacao"] = f"{n} dutos paralelos representados por uma linha"
            r["fonte"].update(nome=r["fonte"].get("nome", "agente"), observacao="agente")
            for i in feixe:
                if i != centro:
                    del self.tr[i]
            feitos.append(dict(id=centro, dutos=n))
        self._guardar("juntar_dutos", feixes=len(feitos), distancia_m=d)
        return dict(feixes=[x for x in feitos if x["id"] in self.tr])

    def usar_fonte(self, camada, classe, fonte, campos=None, **fixos):
        """Traz linhas, pontos ou áreas de um dado oficial aberto no projeto (IBGE BC250, ANP, EPE, ANAC, ANTAQ, concessionária).

        classe: camada da EDGV. campos: {"nome": "nm_duto"} ou {"tipo": ("substancia", {"Gás": 308})}. fixos: valor igual para todas.
        Ex.: usar_fonte("trecho_duto", "infra_trecho_duto_l", "oficial: IBGE BC250 2025", {"nome": "nome"}, tipo=308, posicao_relativa=6)
        A geometria da base é ponto de partida: leve à imagem com redesenhar_transporte(); só o duto enterrado fica com o traçado dela.
        """
        erro = self._confere_t(classe, fixos) or fonte_invalida(fonte)
        if erro:
            return erro
        c, area = self._camada(camada), self._area()
        if e_osm(c) or nivel(fonte) not in (OFICIAL, CARTA):
            return dict(erro="Só base oficial ou carta entra aqui. Dado não oficial, como o OpenStreetMap, é consulta: desenhe com novo_transporte().")
        t, n = self._tr(c.crs(), self.est["crs"]), []
        ret = QgsFeatureRequest().setFilterRect(self._tr(self.est["crs"], c.crs()).transformBoundingBox(area.boundingBox()))
        for ft in c.getFeatures(ret):
            g = QgsGeometry(ft.geometry())
            g.transform(t)
            if not g.intersects(area):
                continue
            at = dict(fixos)
            for k, v in (campos or {}).items():
                x = ft[v[0]] if isinstance(v, (tuple, list)) else ft[v]
                x = None if x is None or x == NULL else x
                x = v[1].get(x) if isinstance(v, (tuple, list)) else nome_obra(x) if k == "nome" else x
                if x is not None:
                    at[k] = x
            erro = self._confere_t(classe, at)
            if erro:
                return erro
            for p in _partes(g, classe[-1]):
                n.append(self._novo_t(classe, p, at, {k: fonte for k in at}, f"{fonte}:{ft.id()}"))
        self._guardar("usar_fonte", fonte=fonte, classe=classe, feicoes=len(n))
        return dict(novas=n)

    # ============================================================== edição
    def novo_transporte(self, camada, pontos, vista=None, fonte="imagem", largura=None, **atributos):
        """Desenha uma feição sobre a imagem. pontos em pixels da vista (ou UTM, sem vista).

        largura: para pista de pouso desenhada pelo eixo; vira área quando passa do mínimo na carta.
        """
        erro = self._confere_t(camada, atributos) or fonte_invalida(fonte)
        if erro:
            return erro
        p = [self._coord(q, vista) for q in pontos]
        if len(p) < dict(p=1, l=2, a=3)[camada[-1]]:
            return dict(erro="Poucos pontos para essa geometria.")
        if camada == PISTA + "l" and largura:
            camada, p = self._pista_area(p, largura)
        if camada[-1] == "a" and p[0] != p[-1]:
            p.append(p[0])
        if "nome" in atributos:
            atributos["nome"] = nome_obra(atributos["nome"])
        i = self._novo_t(camada, p, atributos, {k: fonte for k in atributos}, "agente")
        self.tr[i]["visto"] = True
        self._guardar("novo_transporte", id=i, camada=camada)
        return dict(id=i, medida=self._medida_t(i))

    def redesenhar_transporte(self, id, pontos, vista=None):
        """Troca o traçado inteiro de uma feição e a marca como vista."""
        if id not in self.tr:
            return dict(erro=f"T{id} não existe.")
        p = [self._coord(q, vista) for q in pontos]
        if self.tr[id]["camada"][-1] == "a" and p[0] != p[-1]:
            p.append(p[0])
        self.tr[id].update(pts=p, visto=True)
        self._guardar("redesenhar_transporte", id=id)
        return dict(id=id, medida=self._medida_t(id))

    def dividir_transporte(self, id, ponto, vista=None):
        """Divide a linha onde o atributo muda (o duto que sai da terra, por exemplo)."""
        r = self.tr[id]
        p, L = r["pts"], comprimento(r["pts"])
        s = projeta(self._coord(ponto, vista), p)[1]
        if r["camada"][-1] != "l" or s < 1 or s > L - 1:
            return dict(erro="Só dá para dividir linha, e fora das pontas.")
        n = self._novo_t(r["camada"], recorta(p, s, L), r["at"], r["fonte"], r["origem"])
        self.tr[n]["visto"] = r["visto"]
        if r.get("origens"):
            self.tr[n]["origens"] = list(r["origens"])
        r["pts"] = recorta(p, 0, s)
        self._guardar("dividir_transporte", id=id)
        return dict(ids=[id, n])

    def atribuir_transporte(self, ids, fonte="imagem", **atributos):
        """Preenche atributos das feições T. fonte: "imagem", "oficial: ANP 2025", "carta: ...", "não oficial: ..." ou "operador". Vale a de maior peso."""
        ids = [ids] if isinstance(ids, int) else list(ids)
        if fonte_invalida(fonte):
            return fonte_invalida(fonte)
        for i in ids:
            erro = dict(erro=f"T{i} não existe.") if i not in self.tr else self._confere_t(self.tr[i]["camada"], atributos)
            if erro:
                return erro
        if "nome" in atributos:
            atributos["nome"] = nome_obra(atributos["nome"])
        for i in ids:
            r = self.tr[i]
            for k, v in atributos.items():
                if self._por_fonte(r, k, v, fonte, f"T{i}"):
                    r["at"][k], r["fonte"][k] = v, fonte
        self._guardar("atribuir_transporte", ids=ids, atributos=atributos, fonte=fonte)
        return dict(feicoes=len(ids))

    def confirmar_transporte(self, ids, *campos, fonte="imagem"):
        """Diz que o agente olhou a posição (e, se citar campos, o valor deles). fonte explica: "imagem", "faixa de servidão"..."""
        for i in [ids] if isinstance(ids, int) else ids:
            r = self.tr[i]
            r["visto"] = True
            for k in campos:
                r["fonte"][k] = fonte if r["fonte"].get(k) in (None, "padrao") else r["fonte"][k].split("+")[0] + "+" + fonte
        self._guardar("confirmar_transporte", ids=ids, campos=campos, fonte=fonte)
        return dict(por_ver=[i for i, r in self.tr.items() if not r["visto"]])

    def excluir_transporte(self, ids, motivo):
        """Tira feições que não existem ou não são da EDGV nesta escala. O motivo vai para o relatório."""
        for i in [ids] if isinstance(ids, int) else ids:
            r = self.tr.pop(i, None)
            if r:
                for o in r.get("origens", [r["origem"]]):
                    self.est.setdefault("excluidas_t", []).append(dict(id=i, camada=r["camada"], nome=r["at"].get("nome"), origem=o, motivo=motivo, centro=self._centro_t(r)))
        self._guardar("excluir_transporte", ids=ids, motivo=motivo)
        return dict(feicoes=len(self.tr))

    def obra(self, id, inicio, fim, tipo, vista=None, fonte="imagem", **atributos):
        """Marca viaduto, passagem elevada, túnel ou passagem subterrânea num pedaço da via.

        Divide a via em inicio e fim (as cabeceiras ou os emboques) e atribui ao meio. nome, material etc. são da obra:
        nome=, material_construcao=, posicao_pista=. O nome não se lê na imagem: dê a fonte.
        """
        if tipo not in OBRAS:
            return dict(erro=f"Tipo {tipo} não é deste agente (o que cruza água é da interseção de hidrografia com transporte).", tipos=NOME_OBRA)
        if id not in self.rede.arestas:
            return dict(erro=f"Via {id} não existe.")
        a, b = self._coord(inicio, vista), self._coord(fim, vista)
        novos = dict(tipo_elemento_viario=tipo)
        for k, v in atributos.items():
            novos[{"nome": "nome_elemento_viario", "material_construcao": "material_construcao_elemento_viario",
                   "posicao_pista": "posicao_pista_elemento_viario"}.get(k, k)] = v
        erro = self._confere(novos, fonte)
        if erro:
            return erro
        p = self.rede.pts(id)
        sa, sb = sorted((projeta(a, p)[1], projeta(b, p)[1]))
        if sb - sa < 1:
            return dict(erro="Os dois pontos caem no mesmo lugar da via.")
        meio, qa, qb = ponto_em(p, (sa + sb) / 2)[0], ponto_em(p, sa)[0], ponto_em(p, sb)[0]
        es = self.rede.divide(id, qa)[1]
        e = min(es, key=lambda x: projeta(qb, self.rede.pts(x))[0])
        es = [e] if len(es) == 1 else es
        alvo = min(set(es) | set(self.rede.divide(e, qb)[1]), key=lambda x: projeta(meio, self.rede.pts(x))[0])
        self._atribui(alvo, novos, fonte)
        self._guardar("obra", id=alvo, tipo=tipo)
        return dict(via=alvo, obra=NOME_OBRA[tipo], comprimento_m=round(comprimento(self.rede.pts(alvo)), 1))

    # ============================================================= situação
    @staticmethod
    def _centro_t(r):
        p = r["pts"]
        q = p[0] if len(p) == 1 else ponto_em(p, comprimento(p) / 2)[0]
        return [round(q[0], 1), round(q[1], 1)]

    def _medida_t(self, i):
        g, s = self._g(i), self.tr[i]["camada"][-1]
        return None if s == "p" else f"{g.length():.0f} m" if s == "l" else f"{g.area():.0f} m²"

    def _duvidas_t(self, r):
        """Atributos com valor que ninguém conferiu (padrão) ou ainda a preencher."""
        fixos = {"visivel", "justificativa_txt", "simb_ponto", "situacao_fisica", "config_comprimento_simb",
                 "exibir_lado_simbologia", "exibir_ponta_simbologia"}
        return [k for k, v in r["at"].items() if v == A.A_PREENCHER or (r["fonte"].get(k) == "padrao" and k not in fixos)]

    def lista_transportes(self):
        """Tudo o que há de transporte além das vias: classe, tipo, medida, o que falta conferir e onde ver()."""
        out = {}
        for i, r in self.tr.items():
            c = self._g(i)
            c = (c.interpolate(c.length() / 2) if r["camada"][-1] == "l" else c.pointOnSurface()).asPoint()
            tipos = next((a.get("valores") for a in self.mt["classes"][r["camada"]]["atributos"] if a["nome"] == "tipo"), None) or {}
            out[i] = [r["camada"][6:], tipos.get(str(r["at"].get("tipo")), r["at"].get("tipo")), r["at"].get("nome"), self._medida_t(i),
                      ("" if r["visto"] else "ver ") + ("?" + ",".join(self._duvidas_t(r)) if self._duvidas_t(r) else ""),
                      (round(c.x(), 1), round(c.y(), 1))]
        obras = {e: [NOME_OBRA[r["at"]["tipo_elemento_viario"]], r["at"].get("nome_elemento_viario") or r["at"].get("nome"),
                     round(comprimento(self.rede.pts(e)))] for e, r in self.rede.arestas.items() if r["at"].get("tipo_elemento_viario") in OBRAS}
        return dict(feicoes=out, obras_na_via=obras)

    def obras_a_conferir(self, ferrovia=None, hidrografia=None):
        """Onde deve haver obra e não há, ou há e a posição pede conferência.

        Cruzamentos de vias sem nó; vias que cruzam a ferrovia; obra que cruza água (é ponte, do agente de interseção).
        ferrovia/hidrografia: camadas do projeto, se existirem.
        """
        out, ar = [], self.rede.arestas
        ev = {e: r["at"].get("tipo_elemento_viario") for e, r in ar.items()}
        for a, b, q in self.rede.cruzamentos_sem_no():
            quem = [e for e in (a, b) if ev[e] in OBRAS or ev[e] in (201, 202, 203, 204, 205)]
            out.append(dict(onde=(round(q[0], 1), round(q[1], 1)), vias=[a, b],
                            situacao="sem obra: defina qual passa por cima ou ligue com nó" if not quem else f"obra na via {quem}: confira qual passa por cima"))
        for nome, camada in (("ferrovia", ferrovia), ("água", hidrografia)):
            if camada is None:
                continue
            c = self._camada(camada)
            t = self._tr(c.crs(), self.est["crs"])
            ret = QgsFeatureRequest().setFilterRect(self._tr(self.est["crs"], c.crs()).transformBoundingBox(self._area().boundingBox()))
            outras = []
            for f in c.getFeatures(ret):
                g = QgsGeometry(f.geometry())
                g.transform(t)
                outras.append(g)
            for e in ar:
                g = QgsGeometry.fromPolylineXY([QgsPointXY(*p) for p in self.rede.pts(e)])
                for h in outras:
                    x = g.intersection(h)
                    if x.isEmpty():
                        continue
                    q = x.pointOnSurface().asPoint()
                    if nome == "ferrovia":
                        s = "obra marcada: confira quem passa por cima" if ev[e] in OBRAS else "cruza a ferrovia sem obra: viaduto, túnel ou passagem em nível (esta é do agente de interseção)"
                    elif ev[e] in OBRAS:
                        s = "cruza água: deve ser ponte, do agente de interseção de hidrografia com transporte"
                    else:
                        continue
                    out.append(dict(onde=(round(q.x(), 1), round(q.y(), 1)), vias=[e], situacao=s))
        return dict(total=len(out), pontos=out)

    # ============================================================ validação
    def _obras_feitas(self):
        """Atributos de infra_elemento_viario_l tirados dos trechos de via marcados com obra."""
        out = []
        for e, r in self.rede.arestas.items():
            v = A.coerencia(r["at"])
            if v.get("tipo_elemento_viario") not in OBRAS:
                continue
            a = self._padrao_t(ELEMENTO)
            a.update(tipo=v["tipo_elemento_viario"], nome=v.get("nome_elemento_viario"), modal_uso=4,
                     material_construcao=v.get("material_construcao_elemento_viario"), posicao_pista=v.get("posicao_pista_elemento_viario"),
                     nr_faixas=v.get("nr_faixas"), nr_pistas=v.get("nr_pistas"), situacao_fisica=v.get("situacao_fisica"))
            a.update({k: v.get(k) for k in ("carga_suport_maxima", "gabarito_vertical", "largura", "vao_livre") if k in a})
            f = r["fonte"]
            fontes = {k: f.get(o, "padrao") for k, o in (("tipo", "tipo_elemento_viario"), ("nome", "nome_elemento_viario"),
                      ("material_construcao", "material_construcao_elemento_viario"), ("nr_faixas", "nr_faixas"), ("nr_pistas", "nr_pistas"),
                      ("situacao_fisica", "situacao_fisica"))}
            out.append((e, a, dict(fontes, modal_uso="regra", posicao_pista="regra")))
        return out

    def _minimo_t(self, camada, tipo):
        m = self.par["transportes_min_mm"]
        v = m.get(f"{camada[:-2]}:{tipo}", m.get(camada[:-2]))
        return v * self.escala / 1000.0 if isinstance(v, (int, float)) else None

    def _campos_t(self, camada):
        T = dict(varchar=QMetaType.Type.QString, smallint=QMetaType.Type.Int, integer=QMetaType.Type.Int, real=QMetaType.Type.Double)
        c = QgsFields()
        for a in self.mt["classes"][camada]["atributos"]:
            c.append(QgsField(a["nome"], T[a["tipo"].split("(")[0]]))
        return c

    def _erros_t(self):
        """(tipo, descrição, feição, ponto) das demais classes, com as regras oficiais de atributação."""
        erros, ctx = [], QgsExpressionContext()
        ctx.appendScopes(QgsExpressionContextUtils.globalProjectLayerScopes(None))
        itens = [("T" + str(i), r["camada"], r["at"], self._g(i)) for i, r in self.tr.items()]
        if self._obra_na_classe:
            itens += [(e, ELEMENTO, a, QgsGeometry.fromPolylineXY([QgsPointXY(*p) for p in self.rede.pts(e)]))
                      for e, a, _ in self._obras_feitas()]
        regras = collections.defaultdict(list)
        for r in self.mt["regras_oficiais"]:
            for c in r["camadas"]:
                x = QgsExpression(r["expressao"])  # uma por classe: a expressão guarda a posição do campo na primeira que avalia
                if x.hasParserError():
                    raise RuntimeError(f'Regra ilegível: {r["descricao"]}: {x.parserErrorString()}')
                regras[c].append((r, x))
        area = self._area() if self.est.get("area") else None
        borda = QgsGeometry(area.constGet().boundary()) if area is not None else None
        for i, camada, at, g in itens:
            cs = self._campos_t(camada)
            f = QgsFeature(cs)
            for k, c in enumerate(cs):
                v = at.get(c.name())
                f.setAttribute(k, NULL if v is None else v)
            ctx.setFeature(f)
            ctx.setFields(cs)
            q = (g.interpolate(g.length() / 2) if camada[-1] == "l" else g.pointOnSurface()).asPoint()
            q, nome = (q.x(), q.y()), camada[6:]
            for r, x in regras[camada]:
                if x.evaluate(ctx) and not x.hasEvalError():
                    erros.append(("incomum" if "incomum" in r["estilo"].lower() else "atributo", f'{nome}: {r["descricao"]}', i, q))
            for a in self.mt["classes"][camada]["atributos"]:
                v = at.get(a["nome"])
                if a["obrigatorio"] and v is None:
                    erros.append(("atributo", f'{nome}: {a["nome"]} obrigatório vazio', i, q))
                elif a.get("valores") and v is not None and str(v) not in a["valores"]:
                    erros.append(("atributo", f'{nome}: {a["nome"]} com valor {v}, a preencher ou fora do domínio', i, q))
            if camada == DUTO and at.get("tipo") in (298, 398) and not at.get("observacao"):
                erros.append(("atributo", f"{nome}: tipo Outros pede a explicação em observacao", i, q))
            r = self.tr.get(int(i[1:])) if isinstance(i, str) else None
            if camada == DUTO and at.get("posicao_relativa") in (5, 6) and r and r["origem"] != "banco":
                if max(nivel(r["origem"]) or 0, nivel(r["fonte"].get("posicao_relativa")) or 0) not in (OFICIAL, CARTA, OPERADOR):
                    erros.append(("fonte", f"{nome}: duto enterrado ou submerso só entra com fonte oficial, carta ou operador", i, q))
            if not g.isGeosValid() or (camada[-1] == "l" and not g.isSimple()):
                erros.append(("geometria", f"{nome}: geometria inválida ou que cruza a si mesma", i, q))
            m = self._minimo_t(camada, at.get("tipo"))
            na_borda = borda is not None and borda.distance(g) < 0.5
            if m and camada[-1] == "l" and camada != ELEMENTO and g.length() < m and not na_borda:
                erros.append(("geometria", f"{nome}: {g.length():.0f} m, menor que o mínimo de {m:.0f} m", i, q))
            if camada == PISTA + "a" and g.area() < self.par["pista_area_mm2"]["valor"] * (self.escala / 1000.0) ** 2:
                erros.append(("geometria", f"{nome}: área menor que 1 mm² na carta", i, q))
            if area is not None and not area.buffer(0.05, 4).contains(g):
                erros.append(("geometria", f"{nome}: passa da moldura", i, q))
        marcadas = [QgsGeometry.fromPolylineXY([QgsPointXY(*p) for p in self.rede.pts(e)]).buffer(2, 4) for e, _, _ in self._obras_feitas()]
        for i, r in self.tr.items():
            if r["camada"] == ELEMENTO and any(m.contains(self._g(i)) for m in marcadas):
                erros.append(("atributo", "elemento_viario_l: repete a obra que já está no trecho de via", f"T{i}", r["pts"][0]))
        dutos = [(i, self._g(i)) for i, r in self.tr.items() if r["camada"] == DUTO]
        for i, g in dutos:
            for j, h in dutos:
                if i != j and (g.length(), i) < (h.length(), j) and h.buffer(1.0, 4).contains(g):
                    erros.append(("geometria", f"trecho_duto_l: repetido sobre T{j}", "T" + str(i), self.tr[i]["pts"][0]))
        return erros

    # ============================================================= gravação
    def finalizar_transportes(self):
        """Corta na moldura, emenda trechos iguais, simplifica e tira o que ficou abaixo do mínimo da norma."""
        area, saem = self._area(), []
        borda = QgsGeometry(area.constGet().boundary())
        for i in list(self.tr):
            r, s = self.tr[i], self.tr[i]["camada"][-1]
            g = self._g(i)
            if area.contains(g):
                continue
            partes = _partes(g.intersection(area), s) if g.intersects(area) else []
            if not partes:
                self.est.setdefault("excluidas_t", []).append(dict(id=i, camada=r["camada"], nome=r["at"].get("nome"), origem=r["origem"], motivo="fora da área", centro=self._centro_t(r)))
                del self.tr[i]
                continue
            r["pts"] = partes[0]
            for p in partes[1:]:
                n = self._novo_t(r["camada"], p, r["at"], r["fonte"], r["origem"])
                self.tr[n]["visto"] = r["visto"]
        u = self._emendar_t()
        for i in list(self.tr):
            r = self.tr[i]
            if r["camada"][-1] != "l":
                continue
            r["pts"] = simplifica(r["pts"], self.par["simplificacao_m"]["valor"])
            m, c = self._minimo_t(r["camada"], r["at"].get("tipo")), comprimento(r["pts"])
            if m and c < m and borda.distance(self._g(i)) >= 0.5 and not r.get("manter"):
                saem.append((i, r["camada"][6:], round(c), m))
                for o in r.get("origens", [r["origem"]]):
                    self.est.setdefault("excluidas_t", []).append(dict(id=i, camada=r["camada"], nome=r["at"].get("nome"), origem=o,
                                                                       motivo=f"menor que o mínimo de {m:.0f} m (ET-ADGV 3.0, Tabela 1)", centro=self._centro_t(r)))
                del self.tr[i]
        self._guardar("finalizar_transportes", unidas=u, abaixo_do_minimo=len(saem))
        return dict(unidas=u, retiradas=saem, feicoes=len(self.tr))

    def manter_transporte(self, ids, motivo):
        """Guarda uma feição abaixo do mínimo (único acesso, referência importante). O motivo vai para o relatório."""
        for i in [ids] if isinstance(ids, int) else ids:
            self.tr[i]["manter"] = motivo
        self._guardar("manter_transporte", ids=ids, motivo=motivo)
        return dict(feicoes=ids)

    def _camada_t(self, nome):
        """Camada de destino da classe: a do mesmo banco das vias ou, se o banco não a tiver, None."""
        d = self._camada(self.est["destino"])
        fonte = d.source().split("|")[0]
        for c in QgsProject.instance().mapLayers().values():
            if isinstance(c, QgsVectorLayer) and c.providerType() == d.providerType():
                if (d.providerType() == "ogr" and c.source().split("|")[0] == fonte and f"layername={nome}" in c.source().split("|")) or \
                        (d.providerType() == "postgres" and c.dataProvider().uri().table() == nome and c.dataProvider().uri().database() == d.dataProvider().uri().database()):
                    return c
        if d.providerType() == "ogr" and fonte.lower().endswith(".gpkg"):
            c = QgsVectorLayer(f"{fonte}|layername={nome}", nome, "ogr")
            if c.isValid():
                QgsProject.instance().addMapLayer(c)
                return c
        return None

    def _gravar_t(self):
        """Regrava só o que é deste agente em cada classe; o que os outros agentes puseram nelas fica como está."""
        por = collections.defaultdict(list)
        for i, r in self.tr.items():
            por[r["camada"]].append((r, r["at"], self._g(i)))
        for e, a, _ in self._obras_feitas() if self._obra_na_classe else ():
            r = self.rede.arestas[e].setdefault("elemento", {})
            por[ELEMENTO].append((r, a, e))
        antigas, res, faltam = self.est.get("gravadas_t") or {}, {}, []
        for nome in sorted(set(por) | set(antigas)):
            c = self._camada_t(nome)
            if c is None:
                if por.get(nome):
                    faltam.append(nome)
                continue
            if not c.isEditable() and not c.startEditing():
                return dict(erro=f"{nome} não aceita edição.")
            c.beginEditCommand("Agente de via de deslocamento: transportes")
            ids = set(antigas.get(nome, []))
            if ids:
                c.deleteFeatures([f.id() for f in c.getFeatures(QgsFeatureRequest().setFlags(QgsFeatureRequest.Flag.NoGeometry)) if str(f["id"]) in ids])
            t, nomes, fs, novos = self._tr(self.est["crs"], c.crs()), [f.name() for f in c.fields()], [], []
            borda = self._na_moldura(c.crs())
            for r, a, g in por.get(nome, []):
                f = QgsFeature(c.fields())
                for k, v in a.items():
                    if k in nomes:
                        f.setAttribute(k, NULL if v is None else v)
                u = r.get("id_banco")
                if not u or u in novos:
                    u = str(uuid.uuid4())
                    r.pop("geocodigo", None)
                r["id_banco"] = u
                novos.append(u)
                f.setAttribute("id", u)
                if "geocodigo" in nomes:
                    f.setAttribute("geocodigo", r.get("geocodigo") or u)
                if isinstance(g, int):  # obra: mesma geometria, vértice por vértice, do trecho de via gravado
                    g = QgsGeometry(self._geo_gravada[g])
                else:
                    if nome[-1] == "l":
                        p = [t.transform(QgsPointXY(*q)) for q in r["pts"]]
                        p[0], p[-1] = borda(p[0]), borda(p[-1])
                        g = QgsGeometry.fromPolylineXY(p)
                    else:
                        g.transform(t)
                if QgsWkbTypes.isMultiType(c.wkbType()):
                    g.convertToMultiType()
                f.setGeometry(g)
                fs.append(f)
            if fs and not c.addFeatures(fs):
                c.destroyEditCommand()
                return dict(erro=f"O QGIS recusou feições em {nome}.")
            c.endEditCommand()
            antigas[nome] = novos
            res[nome] = len(novos)
        self.est["gravadas_t"] = {k: v for k, v in antigas.items() if v}
        return dict(classes=res, **(dict(sem_camada_no_banco=faltam) if faltam else {}))

    def carregar_transportes(self):
        """Modo corretor: traz do banco as feições deste agente. As obras vêm pelo trecho de via (carregar_do_destino)."""
        area, n, ids = self._area(), collections.Counter(), {}
        self.tr.clear()
        for nome, cl in self.mt["classes"].items():
            c = self._camada_t(nome)
            if c is None:
                continue
            t, meus = self._tr(c.crs(), self.est["crs"]), cl["tipos_do_agente"]
            campos = [a["nome"] for a in cl["atributos"] if a["nome"] in c.fields().names()]
            ret = QgsFeatureRequest().setFilterRect(self._tr(self.est["crs"], c.crs()).transformBoundingBox(area.boundingBox()))
            for f in c.getFeatures(ret):
                g = QgsGeometry(f.geometry())
                g.transform(t)
                at = {k: None if f[k] is None or f[k] == NULL else f[k] for k in campos}
                if not g.intersects(area) or (meus and at.get("tipo") not in meus and at.get("tipo") != A.A_PREENCHER):
                    continue
                if nome == ELEMENTO:
                    if at.get("modal_uso") != 4:
                        continue
                e = self._via_da_obra(g, at["tipo"]) if nome == ELEMENTO and self._obra_na_classe else None
                if e is not None:
                    self.rede.arestas[e]["elemento"] = dict(id_banco=str(f["id"]), geocodigo=f["geocodigo"] if "geocodigo" in c.fields().names() else None)
                else:
                    for k, p in enumerate(_partes(g, nome[-1])):
                        i = self._novo_t(nome, p, at, {x: "banco" for x in campos}, "banco")
                        self.tr[i]["visto"] = True
                        if k == 0:
                            self.tr[i].update(id_banco=str(f["id"]), geocodigo=f["geocodigo"] if "geocodigo" in c.fields().names() else None)
                ids.setdefault(nome, []).append(str(f["id"]))
                n[nome] += 1
        self.est["gravadas_t"] = ids
        self._guardar("carregar_transportes", **dict(n))
        return dict(n)

    def _via_da_obra(self, g, tipo):
        q = g.interpolate(g.length() / 2)
        d = [(q.distance(QgsGeometry.fromPolylineXY([QgsPointXY(*p) for p in self.rede.pts(e)])), e) for e, r in self.rede.arestas.items()
             if r["at"].get("tipo_elemento_viario") == tipo]
        return min(d)[1] if d and min(d)[0] < 2 else None

    # ============================================================ relatório
    def tabela_transportes(self):
        """Uma linha por feição, com os atributos preenchidos, para mostrar ao operador."""
        out = collections.defaultdict(list)
        for i, r in self.tr.items():
            out[r["camada"]].append((f"T{i}", r["at"], r["fonte"], self._medida_t(i)))
        for e, a, f in self._obras_feitas():
            out[NA_VIA].append((f"via {e}", a, f, f"{comprimento(self.rede.pts(e)):.0f} m"))
        return dict(out)

    def completude_transportes(self):
        """Confere, item por item, o que as fontes têm na área: extraído, dispensado com motivo ou esquecido. O OpenStreetMap é só dúvida."""
        refs = self.referencias_transportes()
        folgas = {x["fonte"]: x["folga"] for x in self.est["referencias"]}
        geos = [(r["camada"], self._g(i)) for i, r in self.tr.items()]
        origens = {o for r in self.tr.values() for o in r.get("origens", [r["origem"]])}
        res, faltam = collections.Counter(), []
        for x in refs:
            c, p = x.get("classe"), QgsGeometry.fromPointXY(QgsPointXY(*x["centro"]))
            folga = max(self.minimo("feixe_dutos_mm") if c == DUTO else 15, folgas.get(x["fonte"], 0))
            de = "OpenStreetMap" if x["id"].startswith("osm:") else x["fonte"]
            m = self.est["dispensadas"].get(x["id"]) or next((y["motivo"] for y in self.est.get("excluidas_t", []) if (c is None or y["camada"][:-2] == c[:-2])
                                                              and QgsGeometry.fromPointXY(QgsPointXY(*y["centro"])).distance(p) < folga), None)
            if x["id"] in origens or any((c is None or k[:-2] == c[:-2]) and h.distance(p) < folga for k, h in geos):
                res[f"{de}: extraída"] += 1
            elif m:
                res[f"{de}: fora, {m}"] += 1
            else:
                res[f"{de}: SEM MOTIVO REGISTRADO"] += 1
                faltam.append(x)
        return dict(resumo=dict(res), faltam=faltam, desenhadas=[i for i, r in self.tr.items() if r["origem"] == "agente"])

    def _relatorio_t(self):
        t = ["", "## Viadutos, túneis, dutos e demais transportes", ""]
        tab = self.tabela_transportes()
        if not tab:
            t.append("Nenhuma feição destas classes na área.")
        for nome in sorted(tab):
            classe = ELEMENTO if nome == NA_VIA else nome
            vis = [a for a in self.mt["classes"][classe]["atributos"] if a["nome"] not in
                   ("visivel", "justificativa_txt", "label_x", "label_y", "texto_edicao", "simb_rot", "simb_ponto", "config_comprimento_simb",
                    "largura_simbologia", "exibir_lado_simbologia", "exibir_ponta_simbologia") and any(x[1].get(a["nome"]) is not None for x in tab[nome])]
            t += [f"### {nome} ({len(tab[nome])})", "", "| Feição | Medida | " + " | ".join(a["nome"] for a in vis) + " |", "|" + "---|" * (len(vis) + 2)]
            for i, at, fon, med in tab[nome]:
                cel = []
                for a in vis:
                    v = at.get(a["nome"])
                    v = "" if v is None else (a.get("valores") or {}).get(str(v), str(v))
                    cel.append(v + (f' ({fon[a["nome"]]})' if v and fon.get(a["nome"]) else ""))
                t.append(f"| {i} | {med or 'ponto'} | " + " | ".join(cel) + " |")
            t.append("")
        fic = {i: r["manter"] for i, r in self.tr.items() if r.get("manter")}
        if fic:
            t += ["Mantidas abaixo do mínimo: " + "; ".join(f"T{i}, {m}" for i, m in fic.items()), ""]
        c = self.completude_transportes()
        if c["resumo"]:
            t += ["Completude em relação às fontes (feições na área; o OpenStreetMap é só dúvida):", ""] + [f"- {k}: {n}" for k, n in c["resumo"].items()]
        t.append(f'- desenhadas pelo agente sobre a imagem: {len(c["desenhadas"])}')
        t.append(f'Como foram procuradas: {self.est["procurados"]}' if self.est.get("procurados") else
                 "ATENÇÃO: ninguém declarou ter procurado estas classes; podem estar incompletas.")
        return t

    # ================================================================ telas
    def _desenha_t(self, P, tela, centro, meia, ids):
        """Põe as feições T numa vista. Devolve o resumo das que aparecem."""
        out, quadro = {}, QgsGeometry.fromPolygonXY([[QgsPointXY(centro[0] + a * meia, centro[1] + b * meia) for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1), (-1, -1))]])
        for i, r in self.tr.items():
            g = self._g(i).intersection(quadro)
            if g.isEmpty():
                continue
            cor = QColor(CORES.get(r["camada"], "#ff9ff3"))
            P.setPen(QPen(cor, 2, Qt.PenStyle.DashLine if r["at"].get("posicao_relativa") in (5, 6) else Qt.PenStyle.SolidLine))
            if r["camada"][-1] == "p":
                P.drawEllipse(tela(r["pts"][0]), 9, 9)
            else:
                P.drawPolyline(QPolygonF([tela(q) for q in r["pts"]]))
            if ids:
                q = (g.interpolate(g.length() / 2) if g.type() == QgsWkbTypes.GeometryType.LineGeometry and not g.isMultipart() else g.pointOnSurface()).asPoint()
                t, s = tela((q.x(), q.y())), f"T{i}"
                w = 9 * len(s) + 6
                P.fillRect(QRectF(t.x() - w / 2, t.y() - 9, w, 18), cor)
                P.setPen(QColor("black"))
                P.drawText(QRectF(t.x() - w / 2, t.y() - 9, w, 18), int(Qt.AlignmentFlag.AlignCenter), s)
            out[f"T{i}"] = [r["camada"][6:], r["at"].get("tipo"), r["at"].get("nome"), "?" + ",".join(self._duvidas_t(r)) if self._duvidas_t(r) else ""]
        return out


def _partes(g, s):
    """Pontos de cada parte de uma geometria, do tipo que a camada pede (p, l ou a)."""
    out = []
    for x in g.asGeometryCollection() if g.isMultipart() else [g]:
        if s == "p" and x.type() == QgsWkbTypes.GeometryType.PointGeometry:
            out.append([(x.asPoint().x(), x.asPoint().y())])
        elif s == "l" and x.type() == QgsWkbTypes.GeometryType.LineGeometry and x.length() > 0.5:
            out.append([(q.x(), q.y()) for q in x.asPolyline()])
        elif s == "a" and x.type() == QgsWkbTypes.GeometryType.PolygonGeometry and x.area() > 1:
            out.append([(q.x(), q.y()) for q in x.asPolygon()[0]])
    return out
