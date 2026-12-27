# -*- coding: utf-8 -*-
"""Comparação com outras fontes: o que falta, o que sobra e atributos que divergem.

Ordem para atributos: dado oficial, carta antiga, dado não oficial. A posição é sempre a da imagem.
O OpenStreetMap entra por último, para tirar dúvida; a geometria dele não vai para flag nenhuma.
"""
import collections
import json
import math
import re

from qgis.core import QgsBlockingNetworkRequest, QgsExpression, QgsExpressionContext, QgsExpressionContextUtils, QgsGeometry, QgsPointXY, NULL
from qgis.PyQt.QtCore import QByteArray, QUrl
from qgis.PyQt.QtNetwork import QNetworkRequest

from . import nomes as N
from .checagens import Indice, _junta, comprimento, contorno, dif_angulo, meio, ponto_em, projeta, recorta

AGENTE_HTTP = b"QGIS via_rev/0.1"
OVERPASS = "https://overpass-api.de/api/interpreter"
OSM_API = "https://api.openstreetmap.org/api/0.6/map.json"
# Não são via de deslocamento nesta subfase, ou o executor decide caso a caso
FORA = {"footway", "cycleway", "steps", "corridor", "elevator", "platform", "construction", "proposed", "raceway", "bus_stop", "rest_area", "services",
        "razed", "abandoned", "pedestrian", "service", "path", "bridleway"}
REVEST = dict([(k, 3) for k in ("paved", "asphalt", "concrete", "concrete:plates", "concrete:lanes", "chipseal")] +
              [(k, 4) for k in ("paving_stones", "sett", "cobblestone", "unhewn_cobblestone")] +
              [(k, 2) for k in ("gravel", "fine_gravel", "compacted", "pebblestone")] +
              [(k, 1) for k in ("unpaved", "ground", "dirt", "earth", "sand", "grass", "mud", "clay")])

# Peso de cada origem: a menor vale mais
ORIGENS = {"oficial": 1, "carta": 2, "osm": 3, "outra": 3}
OSM = "OpenStreetMap"
FAMILIA = ("F01", "F02", "F03", "F05", "F06")

# O que se pede ao OpenStreetMap, além das vias
TAGS = ('["highway"]', '["man_made"~"^(pipeline|goods_conveyor|pier)$"]', '["bridge"="aqueduct"]', '["aerialway"]', '["railway"="funicular"]', '["route"="ferry"]', '["aeroway"~"^(runway|taxiway|helipad)$"]')


def _interessa(t):
    return "highway" in t or "aerialway" in t or t.get("man_made") in ("pipeline", "goods_conveyor", "pier") or t.get("bridge") == "aqueduct" or t.get("railway") == "funicular" \
        or t.get("route") == "ferry" or t.get("aeroway") in ("runway", "taxiway", "helipad")


def _busca(url, corpo=None):
    """HTTP pela rede do QGIS (respeita o proxy e os certificados configurados nele)."""
    r = QNetworkRequest(QUrl(url))
    r.setRawHeader(QByteArray(b"User-Agent"), QByteArray(AGENTE_HTTP))
    r.setTransferTimeout(120000)
    b = QgsBlockingNetworkRequest()
    if corpo is None:
        erro = b.get(r)
    else:
        r.setRawHeader(QByteArray(b"Content-Type"), QByteArray(b"application/x-www-form-urlencoded"))
        erro = b.post(r, QByteArray(corpo))
    if erro != QgsBlockingNetworkRequest.ErrorCode.NoError:
        raise RuntimeError(f"Falha ao baixar {url.split('?')[0]}: {b.errorMessage()}")
    return bytes(b.reply().content())


class Fonte:
    """Comparações com a fonte (herdada por Revisor)."""

    def consultar_osm(self, motivo, vias=None):
        """Última consulta, para tirar dúvida que imagem, dado oficial e carta antiga não resolveram.

        motivo: a dúvida; vai para o relatório. vias: só esses fids. Sem vias, procura também o que falta na área inteira,
        e só depois de olhar todas as janelas.
        """
        if not str(motivo or "").strip():
            return dict(erro="Diga o motivo da consulta.")
        if vias is None and self.janelas()["por_ver"]:
            return dict(erro="Olhe antes todas as janelas da imagem, ou informe as vias em dúvida.", janelas_por_ver=self.janelas()["por_ver"])
        vias = None if vias is None else [vias] if isinstance(vias, (int, str)) else list(vias)
        if vias is not None and (not vias or any(f not in self.vias and f not in self.outras for f in vias)):
            return dict(erro="Via não existe.")
        b = self.baixar_osm(vias=vias)
        r = dict(b, vias_comparadas=self.comparar_fonte(so=vias), transportes=self.comparar_transportes(so=vias))
        self._guardar("consultar_osm", motivo=motivo, vias=vias)
        return r

    def baixar_osm(self, folga=300, vias=None):
        """Baixa do OpenStreetMap, para consulta, a área ou só o entorno das vias. Fica em osm.json, na pasta de trabalho."""
        g = self._area()
        if vias:
            g = QgsGeometry.unaryUnion([QgsGeometry.fromPolylineXY([QgsPointXY(*q) for q in self._feicao(f)["pts"]]).buffer(1, 2) for f in vias])
        g = g.buffer(folga, 4)
        g.transform(self._tr(self.est["crs"], "EPSG:4326"))
        b = g.boundingBox()
        c = f"{b.yMinimum():.6f},{b.xMinimum():.6f},{b.yMaximum():.6f},{b.xMaximum():.6f}"
        q = f'[out:json][timeout:90];({"".join(f"way{x}({c});" for x in TAGS)});(._;>;);out body;'
        try:
            d, origem = json.loads(_busca(OVERPASS, b"data=" + bytes(QUrl.toPercentEncoding(q))).decode("utf-8")), "Overpass"
        except (RuntimeError, ValueError):
            d, origem = self._osm_api(b), "API do OpenStreetMap"
        with open(self._arq("osm.json"), "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        self._guardar("baixar_osm", servidor=origem)
        return dict(servidor=origem, vias=sum(1 for e in d["elements"] if e["type"] == "way" and "highway" in e.get("tags", {})),
                    outros_transportes=sum(1 for e in d["elements"] if e["type"] == "way" and "highway" not in e.get("tags", {})))

    @staticmethod
    def _osm_api(b, quadro=0.02):
        vistos = {}
        nx, ny = max(1, math.ceil(b.width() / quadro)), max(1, math.ceil(b.height() / quadro))
        if nx * ny > 60:
            raise RuntimeError("Área grande demais para a API do OpenStreetMap; use o Overpass ou um arquivo já baixado.")
        for i in range(nx):
            for j in range(ny):
                x, y = b.xMinimum() + b.width() * i / nx, b.yMinimum() + b.height() * j / ny
                u = f"{OSM_API}?bbox={x:.6f},{y:.6f},{x + b.width() / nx:.6f},{y + b.height() / ny:.6f}"
                for e in json.loads(_busca(u).decode("utf-8"))["elements"]:
                    if e["type"] in ("node", "way"):
                        vistos[(e["type"], e["id"])] = e
        vias = [e for (t, _), e in vistos.items() if t == "way" and _interessa(e.get("tags", {}))]
        usados = {n for w in vias for n in w["nodes"]}
        return dict(elements=[e for (t, i), e in vistos.items() if t == "node" and i in usados] + vias)

    def _linhas_fonte(self, camada, campos):
        """[(pontos em metros, valores por nome de tag do OSM ou de atributo da EDGV)]"""
        out = []
        if camada is None:
            with open(self._arq("osm.json"), encoding="utf-8") as f:
                d = json.load(f)
            t, pos = self._tr("EPSG:4326", self.est["crs"]), {}
            for e in d["elements"]:
                if e["type"] == "node":
                    p = t.transform(QgsPointXY(e["lon"], e["lat"]))
                    pos[e["id"]] = (p.x(), p.y())
            return [([pos[n] for n in w["nodes"] if n in pos], w.get("tags", {})) for w in d["elements"]
                    if w["type"] == "way" and sum(n in pos for n in w["nodes"]) > 1]
        c = self._camada(camada)
        t = self._tr(c.crs(), self.est["crs"])
        ret = self._tr(self.est["crs"], c.crs()).transformBoundingBox(self._area().buffer(300, 4).boundingBox())
        ctx = QgsExpressionContext(QgsExpressionContextUtils.globalProjectLayerScopes(c))
        nomes, expr = {x.name() for x in c.fields()}, {}
        for k, v in (campos or {}).items():
            v, mapa = v if isinstance(v, (tuple, list)) else (v, None)
            e = None if v in nomes else QgsExpression(v)
            if e and (e.hasParserError() or e.referencedColumns() - nomes):
                raise ValueError(f"Campo ou expressão inválida em campos: {v}")
            expr[k] = (v, e, mapa)
        for f in c.getFeatures(ret):
            g = QgsGeometry(f.geometry())
            g.transform(t)
            ctx.setFeature(f)
            tags = {}
            for k, (v, e, mapa) in expr.items():
                x = e.evaluate(ctx) if e else f[v]
                x = mapa.get(x) if mapa else x
                if x is not None and x != NULL and x != "":
                    tags[k] = str(x)
            for k, e in (("nome", "name"), ("sigla", "ref")):
                if k in tags:
                    tags.setdefault(e, tags[k])
            tags.setdefault("highway", "road")
            for p in (g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]):
                if len(p) > 1:
                    out.append(([(q.x(), q.y()) for q in p], tags))
        return out

    def _codigo(self, campo, valor):
        """Valor de uma fonte (código, texto do domínio ou texto livre) no formato do banco; None se não der para entender."""
        a = next(x for x in self.modelo["atributos"] if x["nome"] == campo)
        if campo in ("nome", "sigla"):
            return valor
        v = str(valor).strip()
        if re.fullmatch(r"-?\d+(\.0+)?", v):
            v = int(float(v))
            return v if not a.get("valores") or str(v) in a["valores"] else None
        return next((int(k) for k, t in (a.get("valores") or {}).items() if N.chave(re.sub(r"\s*\(\d+\)$", "", v)) == N.chave(t)), None)

    def _origem(self, camada, origem, nome):
        """(origem, peso, nome da fonte) ou erro."""
        if camada is None:
            return "osm", ORIGENS["osm"], OSM
        if origem not in ("oficial", "carta", "outra"):
            return dict(erro='Diga a origem: "oficial" (IBGE, DNIT, ANA, ANP...), "carta" (carta antiga do Exército) ou "outra" (não oficial).')
        # quem abre no QGIS um arquivo do OpenStreetMap continua consultando o OpenStreetMap
        c = self._camada(camada)
        if re.search(r"openstreetmap|geofabrik|overpass|(^|[^a-z])osm([^a-z]|$)", f"{c.source()} {c.name()} {nome or ''}", re.I) or {"osm_id", "osm_type"} & {f.name().lower() for f in c.fields()}:
            return "osm", ORIGENS["osm"], OSM
        return origem, ORIGENS[origem], nome or c.name()

    def _entra_fonte(self, novos, familia, fonte, peso, dito, so=None):
        """Junta os apontamentos desta fonte aos das outras e aplica a ordem das fontes."""
        cham = "vias" if "F01" in familia else "transportes"
        if so is not None:
            novos = [x for x in novos if x["vias"] and set(x["vias"]) & set(so)]
            dito = {k: v for k, v in dito.items() if k[0] in so}
        fortes = [x for x in self.est["ap"] if x["cod"] in ("F01", "F05") and x.get("peso", 9) < peso]
        entra = []
        for x in novos:
            x.update(peso=peso, fonte=fonte)
            if x["cod"] in ("F01", "F05"):
                g = x["geom"]
                am = [ponto_em(g, comprimento(g) * k / 10)[0] for k in range(11)] if comprimento(g) else g[:1]
                if x["tipo"] == "l" and any(y["cod"] == x["cod"] and sum(projeta(q, y["geom"])[0] < 25 for q in am) > .6 * len(am) for y in fortes if y["tipo"] == "l"):
                    continue  # uma fonte melhor já disse
                if peso >= ORIGENS["osm"]:
                    # dado não oficial só mostra onde olhar: retângulo arredondado, nunca a linha dele
                    xs, ys, p = [q[0] for q in g], [q[1] for q in g], 10.0
                    x0, x1, y0, y1 = math.floor(min(xs) / p) * p, math.ceil(max(xs) / p) * p, math.floor(min(ys) / p) * p, math.ceil(max(ys) / p) * p
                    x.update(tipo="a", geom=[(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)])
            entra.append(x)
        # numa consulta de poucas vias, o que a mesma fonte já disse das outras continua valendo
        fica = [dict(x) for x in self.est["ap"] if x["cod"] in familia and x["origem"] == "regra" and
                (x.get("fonte") != fonte or so is not None and not set(x["vias"]) & set(so))]
        self._entra(entra + fica, familia)
        d = self.est.setdefault("dito", {})
        for (f, campo), v in dito.items():
            d.setdefault(f"{f}|{campo}", {})[fonte] = [peso, str(v)]
        self._prioriza()
        self.est.setdefault("fontes", {}).setdefault(fonte, dict(peso=peso, usos=[]))
        if cham not in self.est["fontes"][fonte]["usos"]:
            self.est["fontes"][fonte]["usos"].append(cham)

    def _prioriza(self):
        """Se uma fonte melhor informa o atributo, a divergência apontada por uma pior cai, qualquer que seja a ordem das consultas."""
        dito = self.est.get("dito", {})
        for x in self.est["ap"]:
            if x["cod"] not in ("F03", "F06") or x["sit"] != "triar" or not x.get("campo") or x["origem"] != "regra":
                continue
            manda = {f: min(((p, n) for n, (p, _) in dito.get(f"{f}|{x['campo']}", {}).items() if p < x["peso"]), default=None) for f in x["vias"]}
            ficam = [f for f in x["vias"] if not manda[f]]
            if not ficam:
                x.update(sit="descartado", motivo=f"{min(manda.values())[1]} informa este atributo e vale mais que {x['fonte']}")
            elif len(ficam) < len(x["vias"]):
                x.update(vias=ficam, desc=x["base"] + (f" ({len(ficam)} trechos)" if len(ficam) > 1 else ""), geom=list(meio(self.vias[ficam[0]]["pts"])))

    def _texto_fontes(self):
        """Linhas do relatório: imagem, fontes na ordem e consultas ao OpenStreetMap."""
        p = {1: "oficial", 2: "carta antiga", 3: "não oficial"}
        try:
            im = self._imagem().name()
        except ValueError:
            im = "não informada"
        t = [f"- Imagem: {im}" + (". MODO DE TESTE, não usar na produção." if self.est.get("teste") else "")]
        t += [f"- {n}: {p[x['peso']]}; comparou {' e '.join(x['usos'])}" for n, x in sorted(self.est.get("fontes", {}).items(), key=lambda y: y[1]["peso"])] or ["- Nenhuma fonte comparada."]
        t += [f"- Consulta ao OpenStreetMap{'' if x['vias'] is None else ', vias ' + ', '.join(map(str, x['vias'][:12]))}: {x['motivo']}" for x in self.est["registro"] if x["acao"] == "consultar_osm"]
        return t + ["- Ordem para atributos: oficial, carta antiga, não oficial. A posição é a da imagem. Nenhuma geometria do OpenStreetMap foi copiada para as flags."]

    def comparar_fonte(self, camada=None, campos=None, origem=None, nome=None, so=None):
        """Compara com uma camada de vias aberta. Tudo vira apontamento A CONFIRMAR na imagem: a fonte também erra.

        origem: "oficial", "carta" ou "outra". nome: como citar a fonte na flag.
        campos: atributo da EDGV -> campo, expressão do QGIS ou (campo, {valor: código}), ex.: {"sigla": "'BR-' || vl_br", "revestimento": "revestimen"}.
        Também aceita as chaves highway, name, ref, surface, bridge e tunnel, com valores do OpenStreetMap.
        Sem camada, usa a consulta ao OpenStreetMap; chame por consultar_osm().
        """
        o = self._origem(camada, origem, nome)
        if isinstance(o, dict):
            return o
        origem, peso, fonte = o
        proprios = [a["nome"] for a in self.modelo["atributos"]]
        estranhos = [k for k in campos or {} if k not in proprios and k not in ("highway", "name", "ref", "surface", "bridge", "tunnel", "area")]
        if estranhos:
            return dict(erro="Chave desconhecida em campos: " + ", ".join(estranhos))
        nao_oficial = "; fonte não oficial, confirmar" if peso == 3 else ""
        dito, incompreendidos = {}, collections.Counter()
        linhas = [(p, t) for p, t in self._linhas_fonte(camada, campos) if t.get("area") != "yes" and t.get("highway")]
        uteis = [(p, t) for p, t in linhas if t.get("highway") and t["highway"] not in FORA]
        out, perto = [], 16.0
        iv = Indice([(f, v["pts"]) for f, v in self.vias.items()])
        dupla = {f for f, v in self.vias.items() if v["at"].get("canteiro_divisorio") == 1}
        minimo = self.minimo("ponta_solta_min_mm")
        fora_min = 0.0

        def coberto(p, an, nome):
            # uma pista ou marginal da mesma avenida está coberta pelo eixo único; outra rua ao lado, não
            return any((d <= perto or f in dupla and d <= 28 and (not nome or N.chave(nome) == N.chave(self.vias[f]["at"].get("nome")) or self.vias[f]["at"].get("sigla")))
                       and dif_angulo(an, a2) < 35 or d <= 4 for d, f, _, _, a2 in iv.perto(p, 40))
        # ---- falta
        faltas = []
        for i, (p, t) in enumerate(uteis):
            L = comprimento(p)
            n = max(2, int(L // 4))
            am = [ponto_em(p, L * (k + .5) / n) for k in range(n)]
            livre = [self._dentro(q) and not coberto(q, a, t.get("name")) for q, a in am]
            k = 0
            while k < n:
                if not livre[k]:
                    k += 1
                    continue
                j = k
                while j + 1 < n and livre[j + 1]:
                    j += 1
                if (j - k + 1) * L / n >= 25:
                    s0, s1 = max(0.0, L * k / n - perto), min(L, L * (j + 1) / n + perto)
                    faltas.append((recorta(p, s0, s1), t, i))
                k = j + 1

        unicas = []
        for x in sorted(faltas, key=lambda x: -comprimento(x[0])):   # as duas faces da mesma rua contam uma vez
            L = comprimento(x[0])
            am = [ponto_em(x[0], L * (k + .5) / 8) for k in range(8)]
            irmas = [y[0] for y in unicas if x[1].get("name") == y[1].get("name")]
            ii = Indice(list(enumerate(irmas))) if irmas else None
            if not ii or sum(any(d <= 14 and dif_angulo(a, a2) < 30 for d, _, _, _, a2 in ii.perto(q, 14)) for q, a in am) < 6:
                unicas.append(x)
        faltas = sorted(unicas, key=lambda x: x[2])

        def encosta(a, b, r=22.0):
            if Indice([(0, a[0]), (1, b[0])]).cruzamentos():
                return True
            return any(Indice([(0, b[0])]).perto(q, r) for q in (a[0][0], a[0][-1])) or any(Indice([(0, a[0])]).perto(q, r) for q in (b[0][0], b[0][-1]))
        for g in _junta(faltas, encosta):
            soltas = 0
            tot = sum(comprimento(x[0]) for x in g)
            for x in g:
                for q in (x[0][0], x[0][-1]):
                    outros = [y for y in g if y is not x and Indice([(0, y[0])]).perto(q, 22)]
                    if not outros and not iv.perto(q, 22) and self._borda(q) > 22:
                        soltas += 1
            ligadas = sum(1 for x in g for q in (x[0][0], x[0][-1]) if iv.perto(q, 22) or self._borda(q) <= 22)
            if ligadas < 2 and tot < minimo:
                fora_min += tot
                continue  # sem saída menor que o mínimo: não extrair está certo
            nomes = sorted({N.nome_proprio(x[1].get("name")) or x[1].get("ref") or "sem nome" for x in g})
            r = [math.atan2(x[0][-1][1] - x[0][0][1], x[0][-1][0] - x[0][0][0]) for x in g]
            if len(g) >= 3 or len(g) == 2 and dif_angulo(*r) > 30:  # ruas que se cruzam: falta um pedaço da malha
                pts = [q for x in g for q in x[0]]
                out.append(dict(cod="F01", grav="confirmar", tipo="a", geom=contorno(pts, 10), vias=[],
                                desc=f"Faltam vias nesta área: cerca de {tot:.0f} m em {fonte} ({', '.join(nomes)})"[:230]))
            else:
                for x in g:
                    out.append(dict(cod="F01", grav="confirmar", tipo="l", geom=x[0], vias=[],
                                    desc=f"Falta via: {N.nome_proprio(x[1].get('name')) or x[1].get('ref') or 'sem nome na fonte'}, cerca de {comprimento(x[0]):.0f} m em {fonte}"))
        # ---- sobra e atributos
        it = Indice([(i, p) for i, (p, _) in enumerate(linhas)])
        sem_par, vistas = [], 0
        util = {i for i, (_, t) in enumerate(linhas) if t.get("highway") and t["highway"] not in FORA}
        for f, v in self.vias.items():
            m = meio(v["pts"])
            if not self._dentro(m):
                continue
            vistas += 1
            L = comprimento(v["pts"])
            n = max(3, int(L // 8))
            votos, nada = collections.Counter(), 0
            for k in range(n):
                q, a = ponto_em(v["pts"], L * (k + .5) / n)
                viz = [(d, i) for d, i, _, _, a2 in it.perto(q, 40 if f in dupla else 20) if dif_angulo(a, a2) < 30]
                nada += not viz
                viz = [i for d, i in viz if i in util]
                if f in dupla:  # o eixo fica no meio das pistas: a marginal pode estar mais perto que a pista
                    s = set(N.siglas(v["at"].get("sigla")))
                    viz.sort(key=lambda i: not (s & set(N.siglas(linhas[i][1].get("ref"))) or v["at"].get("nome") and N.chave(linhas[i][1].get("name")) == N.chave(v["at"]["nome"])))
                if viz:
                    votos[viz[0]] += 1
            if nada > 0.6 * n and L > 25:
                sem_par.append(dict(cod="F02", grav="confirmar", tipo="l", geom=v["pts"], vias=[f], desc=f"Via sem correspondente em {fonte}: existe na imagem?"))
                continue
            if sum(votos.values()) < 0.6 * n:
                continue
            tg = collections.defaultdict(collections.Counter)
            for i, c in votos.items():
                for k in ("name", "ref", "surface", "highway", "bridge", "tunnel", *proprios):
                    tg[k][linhas[i][1].get(k)] += c
            maior = {k: c.most_common(1)[0][0] for k, c in tg.items()}
            at, nome = v["at"], N.nome_proprio(maior["name"])
            alca = str(maior["highway"]).endswith("_link")

            def ap(campo, txt):
                out.append(dict(cod="F03", grav="confirmar", tipo="p", geom=m, vias=[f], campo=campo, desc=txt + nao_oficial, base=txt + nao_oficial))
            for k in proprios:  # atributos da EDGV que a própria camada traz: carta antiga, dado oficial já no modelo
                if maior[k] is None or k in ("nome", "sigla"):
                    continue
                x = self._codigo(k, maior[k])
                if x is None:
                    incompreendidos[f"{k}: {maior[k]}"] += 1
                elif x not in (0, 9999):   # desconhecido e a preencher não informam nada
                    dito[(f, k)] = x
                    if str(at.get(k)) != str(x):
                        ap(k, f"{k}: {'vazio' if at.get(k) is None else at.get(k)}; {fonte} diz {x}")
            acento = N.mesmo_nome(nome, at.get("nome")) and N.chave(nome) != N.chave(at.get("nome")) or N.chave(nome) == N.chave(at.get("nome")) and sum(ord(x) > 127 for x in at.get("nome") or "") > sum(ord(x) > 127 for x in nome or "")
            if nome and nome != at.get("nome") and not (tg["name"].get(at.get("nome")) or alca or acento or at.get("sigla") and not at.get("nome")):
                ap("nome", f"nome: {at.get('nome') or 'vazio'}; {fonte} diz {nome}")
            if nome:
                dito[(f, "nome")] = nome
            ref = [] if alca else N.siglas(maior["ref"])
            if ref:
                dito[(f, "sigla")] = ";".join(ref)
            tem = N.siglas(at.get("sigla"))
            if set(ref) - set(tem) or (tem and maior["highway"] and origem == "osm" and not ref and at.get("tipo") != 7):
                ap("sigla", f"sigla: {at.get('sigla') or 'vazia'}; {fonte} diz {';'.join(ref) or 'nenhuma'}" + ("; vale o SNV do DNIT" if peso == 3 else ""))
            r = REVEST.get(maior["surface"])
            if r:
                dito[(f, "revestimento")] = r
            if r and at.get("revestimento") != r and at.get("tipo") not in (3, 6):
                ap("revestimento", f"revestimento: {at.get('revestimento')}; {fonte} diz {r} ({maior['surface']})")
            esp = {"track": (3, 6), "motorway": (2, 4), "trunk": (2, 4)}.get(maior["highway"])
            if esp and at.get("tipo") not in esp:
                ap("tipo", f"tipo: {at.get('tipo')}; {fonte} diz {maior['highway']}")
            elif not esp and maior["highway"] != "road" and at.get("tipo") in (3, 4, 6) or alca and at.get("tipo") in (3, 6):
                ap("tipo", f"tipo: {at.get('tipo')}; {fonte} diz {maior['highway']}")
            if maior["bridge"] not in (None, "no") and at.get("tipo_elemento_viario") in (97, None):
                ap("tipo_elemento_viario", f"tipo_elemento_viario: 97; {fonte} diz que há ponte ou viaduto")
            elif maior["tunnel"] in ("yes", "covered") and at.get("tipo_elemento_viario") in (97, None):
                ap("tipo_elemento_viario", f"tipo_elemento_viario: 97; {fonte} diz que há túnel ou passagem subterrânea")
        parcial = len(sem_par) > max(3, 0.15 * vistas)   # fonte que não cobre a malha não serve para dizer que a via não existe
        if not parcial:
            out += sem_par
        # a mesma divergência de sigla ao longo da rodovia é uma pergunta só
        juntos, resto = {}, []
        for x in out:
            if x.get("campo") != "sigla":
                resto.append(x)
            elif x["desc"] in juntos:
                juntos[x["desc"]]["vias"] += x["vias"]
            else:
                juntos[x["desc"]] = x
        for x in juntos.values():
            if len(x["vias"]) > 1:
                x["desc"] += f" ({len(x['vias'])} trechos)"
        out = resto + list(juntos.values())
        self._entra_fonte(out, ("F01", "F02", "F03"), fonte, peso, dito, so)
        self._guardar("comparar_fonte", fonte=fonte, origem=origem, linhas=len(uteis), apontamentos=len(out))
        r = dict(fonte=fonte, origem=origem, linhas_da_fonte=len(uteis), apontamentos=dict(collections.Counter(x["cod"] for x in self.est["ap"] if x.get("fonte") == fonte and x["sit"] == "triar" and x["cod"] in ("F01", "F02", "F03"))),
                 sem_saida_menor_que_o_minimo_m=round(fora_min), proximo="triagem(): confira na imagem")
        if parcial:
            r["fonte_parcial"] = f"{len(sem_par)} de {vistas} vias sem correspondente nela: não é erro, confira a existência pela imagem"
        if incompreendidos:
            r["valores_fora_do_dominio"] = dict(incompreendidos.most_common(20))
        return r
