# -*- coding: utf-8 -*-
"""Comparação com o OpenStreetMap e o DNIT: o que falta, o que sobra, o que ainda não foi construído e atributos que divergem."""
import collections
import json
import math
import re

import numpy as np
from qgis.core import QgsBlockingNetworkRequest, QgsGeometry, QgsPointXY, QgsProject, QgsVectorLayer, NULL
from qgis.PyQt.QtCore import QByteArray, QUrl, QUrlQuery
from qgis.PyQt.QtNetwork import QNetworkRequest

from . import atributos as A, obras as O
from .checagens import Indice, _junta, _obra, _v, comprimento, contorno, dif_angulo, meio, ponto_em, projeta, recorta

GEO = "EPSG:4674"
AGENTE_HTTP = b"QGIS ferrovia_rev/0.2"
OVERPASS = "https://overpass-api.de/api/interpreter"
OSM_API = "https://api.openstreetmap.org/api/0.6/map.json"
DNIT_FERROVIAS = "vgeo:vw_dif_ferrovias"
DNIT_WFS = "https://servicos.dnit.gov.br/dnitgeo/geoserver/ows"


def _limpo(v):
    return None if v is None or v == NULL else v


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
    """Comparações com as fontes (herdada por Revisor)."""

    def baixar_osm(self, folga=300):
        """Baixa as ferrovias do OpenStreetMap da área, inclusive as planejadas, em obra e removidas, e guarda em osm.json.

        Traz junto as ruas, rodovias e águas perto dos trilhos (osm_entorno.json), para conferir viadutos e túneis."""
        g = self._area().buffer(folga, 4)
        g.transform(self._tr(self.est["crs"], "EPSG:4326"))
        b = g.boundingBox()
        r = f"({b.yMinimum():.6f},{b.xMinimum():.6f},{b.yMaximum():.6f},{b.xMaximum():.6f})"
        q = f'[out:json][timeout:90];(way["railway"]{r};way[~"railway$"~"."]{r};);->.f;(.f;way(around.f:60)["highway"];way(around.f:60)["waterway"];way(around.f:60)["natural"="water"];);(._;>;);out body;'
        try:
            d, origem = json.loads(_busca(OVERPASS, b"data=" + bytes(QUrl.toPercentEncoding(q))).decode("utf-8")), "Overpass"
        except (RuntimeError, ValueError):
            d, origem = self._osm_api(b), "API do OpenStreetMap"
        def trem(t):
            return A.condicao(t)[0] != "fora"
        perto = O.entorno(d["elements"], trem)
        vias = [e for e in d["elements"] if e["type"] == "way" and trem(e.get("tags", {}))]
        usados = {n for w in vias for n in w["nodes"]}
        d = dict(elements=[e for e in d["elements"] if e["type"] == "node" and e["id"] in usados] + vias)
        for nome, x in (("osm.json", d), ("osm_entorno.json", perto)):
            with open(self._arq(nome), "w", encoding="utf-8") as f:
                json.dump(x, f, ensure_ascii=False)
        self._guardar("baixar_osm", servidor=origem)
        c = collections.Counter(A.condicao(e.get("tags", {}))[0] for e in d["elements"] if e["type"] == "way")
        return dict(servidor=origem, linhas={k: n for k, n in c.items() if k != "fora"})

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
        return dict(elements=list(vistos.values()))

    def baixar_dnit(self, camada=DNIT_FERROVIAS, folga=1500):
        """Baixa do servidor do DNIT as ferrovias da área: concessionária, bitola, nome da linha e se o tráfego está interrompido.

        Se o servidor não responder, devolve o endereço para abrir no navegador: salve o resultado como .geojson
        e abra com usar_dnit(caminho).
        """
        g = self._area().buffer(folga, 4)
        g.transform(self._tr(self.est["crs"], GEO))
        b = g.boundingBox()
        u = QUrl(DNIT_WFS)
        q = QUrlQuery()
        for k, v in dict(service="WFS", version="1.1.0", request="GetFeature", typeName=camada, outputFormat="application/json",
                         srsName=GEO, bbox=f"{b.xMinimum():.5f},{b.yMinimum():.5f},{b.xMaximum():.5f},{b.yMaximum():.5f},{GEO}").items():
            q.addQueryItem(k, v)
        u.setQuery(q)
        try:
            d = json.loads(_busca(u.toString()).decode("utf-8"))
        except Exception as x:
            return dict(erro=f"O servidor do DNIT não respondeu ({x}).", abra_no_navegador=u.toString(),
                        depois="salve como .geojson e chame usar_dnit(caminho)")
        arq = self._arq("ferrovias_" + re.sub(r"\W", "_", camada) + ".geojson")
        with open(arq, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        return self.usar_dnit(arq)

    def usar_dnit(self, arquivo):
        """Abre um arquivo de ferrovias do DNIT (geojson, shp, gpkg) e o carrega no projeto."""
        c = QgsVectorLayer(arquivo, "DNIT ferrovias", "ogr")
        if not c.isValid():
            return dict(erro=f"Não consegui abrir {arquivo}.")
        QgsProject.instance().addMapLayer(c)
        self.est["dnit"] = c.id()
        self._guardar()
        return dict(camada=c.id(), feicoes=c.featureCount(), campos=c.fields().names(),
                    linhas=[{k: str(_limpo(v) or "") for k, v in f.attributeMap().items() if k in ("Linha", "Concessionaria", "Bitola", "Sentido")} for f in list(c.getFeatures())[:20]],
                    proximo="comparar_fonte()")

    def _linhas_osm(self):
        """[(pontos em metros, tags, condição)] das ferrovias do osm.json."""
        with open(self._arq("osm.json"), encoding="utf-8") as f:
            d = json.load(f)
        t, pos, out = self._tr("EPSG:4326", self.est["crs"]), {}, []
        for e in d["elements"]:
            if e["type"] == "node":
                p = t.transform(QgsPointXY(e["lon"], e["lat"]))
                pos[e["id"]] = (p.x(), p.y())
        for w in d["elements"]:
            if w["type"] == "way":
                c, p = A.condicao(w.get("tags", {}))[0], [pos[n] for n in w["nodes"] if n in pos]
                if c != "fora" and len(p) > 1:
                    out.append((p, w["tags"], c))
        return out

    def _linhas_dnit(self):
        """[(pontos em metros, campos)] do DNIT; a linha que o DNIT der como projetada ou em obra não serve de referência."""
        c = self._camada(self.est["dnit"])
        t, out = self._tr(c.crs(), self.est["crs"]), []
        cx = self._area().boundingBox().buffered(1500)
        for f in c.getFeatures():
            g = QgsGeometry(f.geometry())
            g.transform(t)
            g = g.intersection(QgsGeometry.fromRect(cx))
            x = {k: str(_limpo(v) or "") for k, v in f.attributeMap().items()}
            if g.isEmpty() or A.PAPEL.search(" ".join(x.values())) or A.OBRA.search(" ".join(x.values())):
                continue
            for p in (g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]):
                if len(p) > 1:
                    out.append(([(q.x(), q.y()) for q in p], x))
        return out

    def _dnit_de(self, pts, nomes, empresa, linhas):
        """Campos do DNIT da linha que corresponde a este trecho, ou None.

        Nome igual pesa mais que alguns metros; nomes e empresa vêm do OpenStreetMap, nunca do banco, que é o que está em revisão."""
        L, m = comprimento(pts), None
        for q, x in linhas:
            ds = []
            for k in range(5):
                p, an = ponto_em(pts, L * (k + .5) / 5)
                d, _, _, a2 = projeta(p, q)
                ds.append(d + (0 if dif_angulo(an, a2) < 37 else 150))
            d = float(np.mean(ds))
            if d <= self.par["distancia_dnit_m"]["valor"]:
                emp = (self.empresas.get(x.get("Concessionaria")) or {}).get("nome")
                nota = d - 200 * (max([A.parecido(n, x.get("Linha")) for n in nomes] or [0]) >= .75) - 60 * bool(emp and emp == empresa)
                if m is None or nota < m[0]:
                    m = (nota, x)
        return m[1] if m else None

    def comparar_fonte(self):
        """Compara com o OpenStreetMap (osm.json) e, se aberto com usar_dnit() ou baixar_dnit(), com o DNIT.

        Tudo aqui vira apontamento A CONFIRMAR na imagem: a fonte também erra. Onde DNIT e OpenStreetMap se contradizem e o
        banco segue um dos dois, não há flag: a contradição vai para o relatório.
        """
        linhas = self._linhas_osm()
        uteis = [(p, t) for p, t, c in linhas if c == "usar"]
        dnit = self._linhas_dnit() if self.est.get("dnit") else []
        out, brigas = [], []
        iv = Indice([(f, v["pts"]) for f, v in self.vias.items()])
        iu = Indice([(i, p) for i, (p, _) in enumerate(uteis)])
        outras = {c: Indice([(i, p) for i, (p, _, k) in enumerate(linhas) if k == c]) for c in ("obra", "planejada", "removida")}
        tunel = self.par["tunel_raio_m"]["valor"]
        sep, minimo, fora_min = self.minimo("separacao_linhas_mm"), self.minimo("ponta_solta_min_mm"), 0.0
        # ---- falta
        faltas = []
        for i, (p, t) in enumerate(uteis):
            L = comprimento(p)
            n = max(2, int(L // 5))
            am = [ponto_em(p, L * (k + .5) / n) for k in range(n)]
            longe = max(sep, tunel) if O.sim(t, "tunnel") else sep
            livre = [self._dentro(q) and not any(d <= sep and dif_angulo(a, a2) < 25 or d <= 4 or d <= longe and _obra(self.vias[f]) for d, f, _, _, a2 in iv.perto(q, longe)) for q, a in am]
            for k0, k1, x in _series(livre):
                if x and (k1 - k0) * L / n >= 25:
                    faltas.append((recorta(p, L * k0 / n, L * k1 / n), t))

        def encosta(a, b):
            return any(Indice([(0, b[0])]).perto(q, 20) for q in (a[0][0], a[0][-1])) or any(Indice([(0, a[0])]).perto(q, 20) for q in (b[0][0], b[0][-1]))
        for g in _junta(faltas, encosta):
            # linhas paralelas do mesmo pátio contam uma vez só
            tot, geo = 0.0, []
            for x in sorted(g, key=lambda x: -comprimento(x[0])):
                m = Indice([(0, y) for y in geo]) if geo else None
                if m is None or not all(m.perto(ponto_em(x[0], comprimento(x[0]) * k)[0], sep) for k in (.1, .5, .9)):
                    tot += comprimento(x[0])
                    geo.append(x[0])
            liga = sum(1 for x in g for q in (x[0][0], x[0][-1]) if iv.perto(q, 20) or self._borda(q) <= 20)
            if tot < minimo and liga < 2:
                fora_min += tot
                continue
            nomes = sorted({A.nome_proprio(x[1].get("name")) or "sem nome" for x in g})
            if len(geo) > 2:
                out.append(dict(cod="F01", grav="confirmar", tipo="a", geom=contorno([q for x in geo for q in x], 10), vias=[],
                                desc=f"Faltam linhas nesta área: cerca de {tot:.0f} m na fonte ({', '.join(nomes)}); os trilhos existem na imagem?"[:230]))
            else:
                for q in geo:
                    out.append(dict(cod="F01", grav="confirmar", tipo="l", geom=q, vias=[], desc=f"Falta ferrovia: {', '.join(nomes)}, cerca de {comprimento(q):.0f} m na fonte; os trilhos existem na imagem?"))
        # ---- sobra, planejada, em obra, removida
        for f, v in self.vias.items():
            p, at, L = v["pts"], v["at"], comprimento(v["pts"])
            n = max(3, int(L // 8))
            am = [ponto_em(p, L * (k + .5) / n) for k in range(n)]
            raio = 20 if not _obra(v) else tunel if at.get("tipo_elemento_viario") in (O.TUNEL, O.SOB_VIA) else self.par["obra_raio_m"]["valor"]
            tipo = []
            for q, a in am:
                if not self._dentro(q):
                    tipo.append("fora")
                elif any(dif_angulo(a, a2) < 30 or d < 5 for d, _, _, _, a2 in iu.perto(q, raio)):
                    tipo.append("ok")
                else:
                    tipo.append(next((c for c in ("planejada", "obra", "removida") if any(dif_angulo(a, a2) < 30 for _, _, _, _, a2 in outras[c].perto(q, 30))), "nada"))
            for k0, k1, c in _series(tipo):
                ext = (k1 - k0) * L / n
                if c in ("ok", "fora") or ext < 60 and k1 - k0 < 0.6 * n:
                    continue
                if c == "removida" and at.get("situacao_fisica") in (1, 2) or c == "obra" and at.get("situacao_fisica") == 4:
                    continue
                txt = dict(planejada="Ferrovia que a fonte dá como planejada, ainda não construída: retirar, salvo se a imagem mostrar os trilhos",
                           obra=f"Ferrovia que a fonte dá como em construção: situacao_fisica é {_v(at.get('situacao_fisica'))}; há trilhos na imagem?",
                           removida=f"Ferrovia que a fonte dá como desativada e sem trilhos: situacao_fisica é {_v(at.get('situacao_fisica'))}; há trilhos na imagem?",
                           nada="Linha sem correspondente na fonte: existem trilhos na imagem?")[c]
                out.append(dict(cod=dict(planejada="F05", obra="F06", removida="F07", nada="F02")[c], grav="confirmar", tipo="l", geom=recorta(p, L * k0 / n, L * k1 / n), vias=[f], desc=txt))
            if self._dentro(meio(p)) and tipo.count("ok") >= 0.5 * n:
                a, b = self._compara_atributos(f, v, am, uteis, iu, iv, dnit, sep)
                out += a
                brigas += b
        out += self._compara_obras(uteis)
        self._entra(out, "F")
        self.est["brigas"] = brigas
        self._guardar("comparar_fonte", osm=len(uteis), dnit=len(dnit), apontamentos=len(out))
        c = collections.Counter(c for _, _, c in linhas)
        return dict(linhas_da_fonte=dict(c), linhas_do_dnit=len(dnit) or "não carregado: use baixar_dnit() ou usar_dnit(arquivo)",
                    apontamentos=dict(collections.Counter(x["cod"] for x in out)), fontes_em_contradicao=brigas, menor_que_o_minimo_m=round(fora_min),
                    proximo="triagem(): confira na imagem")

    def cruzamentos(self):
        """Onde as linhas do banco cruzam rua, rodovia e água da fonte, na área."""
        try:
            with open(self._arq("osm_entorno.json"), encoding="utf-8") as f:
                d = json.load(f)["elements"]
            with open(self._arq("osm.json"), encoding="utf-8") as f:
                o = json.load(f)["elements"]
        except FileNotFoundError:
            return []
        t = self._tr("EPSG:4326", self.est["crs"])

        def m(e):
            p = t.transform(QgsPointXY(e["lon"], e["lat"]))
            return (p.x(), p.y())
        pos, trilhos = ({e["id"]: m(e) for e in x if e["type"] == "node"} for x in (d, o))
        vias = [([pos[n] for n in w["nodes"] if n in pos], w["tags"], w["nodes"]) for w in d if w["type"] == "way"]
        return [x for x in O.cruzamentos({f: (v["pts"], v["at"].get("tipo_elemento_viario")) for f, v in self.vias.items()}, [v for v in vias if len(v[0]) > 1], trilhos)
                if self._dentro(x["ponto"])]

    def _compara_obras(self, uteis):
        """Viadutos, túneis e pontes do banco contra a fonte: falta, sobra, tipo, pontas e nome."""
        raio, lim, out = self.par["obra_raio_m"]["valor"], self.par["obra_ponta_m"]["valor"], []

        def ap(cod, p, f, desc, campo=None):
            out.append(dict(cod=cod, grav="confirmar", tipo="p", geom=p, vias=[f], campo=campo, desc=desc))

        def grupo(ev):
            return "tunel" if ev in (O.TUNEL, O.SOB_VIA) else "ponte" if ev in O.OBRAS else None

        def emenda(l):
            """Pedaços do mesmo grupo que se encostam são uma obra só: [(pontos, grupo, [itens])]."""
            l, mudou = [list(x) for x in l], True
            while mudou:
                mudou = False
                for i, a in enumerate(l):
                    for b in l[i + 1:]:
                        if a[1] != b[1]:
                            continue
                        for p, q in ((a[0], b[0]), (a[0][::-1], b[0]), (a[0], b[0][::-1]), (a[0][::-1], b[0][::-1])):
                            if math.dist(p[-1], q[0]) < 0.5:
                                a[0], a[2], mudou = p + q[1:], a[2] + b[2], True
                                l.remove(b)
                                break
                        if mudou:
                            break
                    if mudou:
                        break
            return l

        def junto(p, q, raio):
            """Parte de p que corre ao lado de q."""
            L, Lq = comprimento(p), comprimento(q) - 1e-6
            n = max(4, int(L // 10))
            ok = 0
            for k in range(n):
                z, a = ponto_em(p, L * (k + .5) / n)
                d, s, _, a2 = projeta(z, q)
                ok += d <= raio and 0 < s < Lq and dif_angulo(a, a2) < 35  # quem só está depois da ponta não está ao lado
            return ok / n
        fonte = emenda([(list(p), "tunel" if O.sim(t, "tunnel") else "ponte", [t]) for p, t in uteis if O.sim(t, "tunnel") or O.sim(t, "bridge")])
        banco = emenda([(list(v["pts"]), grupo(v["at"].get("tipo_elemento_viario")), [f]) for f, v in self.vias.items() if _obra(v) and grupo(v["at"].get("tipo_elemento_viario"))])
        casadas, faltam = set(), []
        for p, g, ts in fonte:
            L = comprimento(p)
            dentro = [z for z in (ponto_em(p, L * k / 20)[0] for k in range(21)) if self._dentro(z)]
            if not dentro:
                continue
            nome_t = "túnel" if g == "tunel" else "ponte ou viaduto"
            r = self.par["tunel_raio_m"]["valor"] if g == "tunel" else raio
            par = max(((max(junto(p, b[0], r), junto(b[0], p, r)), i) for i, b in enumerate(banco)), default=(0, None))
            # linhas lado a lado: a obra pode estar marcada só na vizinha
            z, a = ponto_em(p, L / 2)
            lado = [(projeta(z, v["pts"]), _obra(v)) for v in self.vias.values()] if self._dentro(z) else []
            lado = sorted((x[0], o) for x, o in lado if x[0] <= raio and dif_angulo(a, x[3]) < 35)
            na_vizinha = par[0] >= 0.4 and lado and not lado[0][1] and lado[0][0] < 10 and any(o and d > lado[0][0] + 3 for d, o in lado)
            if par[0] < 0.4 or na_vizinha:
                if not self._dentro(z):
                    z = dentro[len(dentro) // 2]
                    a = projeta(z, p)[3]
                perto = [(projeta(z, v["pts"]), f) for f, v in self.vias.items() if not _obra(v)]
                perto = sorted((x[0], f, x[2]) for x, f in perto if x[0] <= raio and dif_angulo(a, x[3]) < 35)
                if perto and not any(math.dist(perto[0][2], q) < self.minimo("separacao_linhas_mm") for q in faltam):
                    faltam.append(perto[0][2])
                    ap("F04", perto[0][2], perto[0][1], f"tipo_elemento_viario: 97; a fonte traz {nome_t} aqui, com {L:.0f} m"
                       + (f"; o trecho tem {T:.0f} m: divida nas pontas certas" if abs((T := comprimento(self.vias[perto[0][1]]["pts"])) - L) >= lim else ""), "tipo_elemento_viario")
                continue
            q, gb, ids = banco[par[1]]
            casadas.add(par[1])
            ev = self.vias[ids[0]]["at"]["tipo_elemento_viario"]
            if gb != g:
                if any(x["cod"] == "F08" and x["vias"] == [ids[0]] for x in out):
                    continue
                ap("F08", ponto_em(q, comprimento(q) / 2)[0], ids[0], f"tipo_elemento_viario: {ev} ({O.nome_tipo(ev)}); a fonte traz {nome_t}", "tipo_elemento_viario")
                continue
            if math.dist(p[0], q[0]) + math.dist(p[-1], q[-1]) > math.dist(p[0], q[-1]) + math.dist(p[-1], q[0]):
                p = p[::-1]
            for a, b, dir_ in ((p[0], q[0], ponto_em(p, 0)[1] + math.pi), (p[-1], q[-1], ponto_em(p, L)[1])):
                d = (b[0] - a[0]) * math.cos(dir_) + (b[1] - a[1]) * math.sin(dir_)  # positivo: a obra do banco passa da ponta da fonte
                if abs(d) >= lim and self._dentro(b) and self._borda(b) > lim and self._dentro(a) and self._borda(a) > lim:
                    f = min(ids, key=lambda k: min(math.dist(b, z) for z in (self.vias[k]["pts"][0], self.vias[k]["pts"][-1])))
                    ap("F09", b, f, f"{O.nome_tipo(ev).capitalize()} {ev}: ponta {abs(d):.0f} m {'além' if d > 0 else 'aquém'} da posição da fonte: a obra parece {'comprida' if d > 0 else 'curta'} demais")
            nome = next((n for t in ts for n in [A.nome_proprio(t.get("bridge:name") or t.get("tunnel:name"))] if n), None)
            for f in ids if nome else ():
                n = self.vias[f]["at"].get("nome_elemento_viario")
                if n != nome:
                    ap("F03", meio(self.vias[f]["pts"]), f, f"nome_elemento_viario: {n or 'vazio'}; a fonte diz {nome}", "nome_elemento_viario")
        for i, (q, _, ids) in enumerate(banco):
            if i not in casadas:
                f = max(ids, key=lambda k: comprimento(self.vias[k]["pts"]))
                ev = self.vias[f]["at"]["tipo_elemento_viario"]
                ap("F10", meio(self.vias[f]["pts"]), f, f"tipo_elemento_viario: {ev} ({O.nome_tipo(ev)}); a fonte não traz ponte, viaduto nem túnel aqui", "tipo_elemento_viario")
        cr = self.cruzamentos()
        for f, v in self.vias.items():
            sob = [x["papel"] for x in cr if x["id"] == f]
            # obra que a fonte não tem, ou com tipo que ela contradiz, já foi apontada acima
            ja = any(x["cod"] in ("F08", "F10") and x["vias"] == [f] for x in out)
            s = O.sugere(v["at"].get("tipo_elemento_viario"), sob, "via" in sob, comprimento(v["pts"])) if _obra(v) and not ja else None
            if s:
                ap("F08", meio(v["pts"]), f, f"tipo_elemento_viario: {v['at']['tipo_elemento_viario']}; {s[1]}", "tipo_elemento_viario")
        for x in cr:
            if x["papel"] == "via" and x["relacao"] == "sem obra" and x["classe"] not in ("trilha", "caminho de pedestre", "escada") and not any(math.dist(x["ponto"], q) < 60 for q in faltam):
                ap("F11", x["ponto"], x["id"], f"A linha cruza {x['classe']} {x['nome'] or 'sem nome'} e não há viaduto, túnel nem passagem em nível: quem passa por cima?")
        return out

    def _compara_atributos(self, f, v, am, uteis, iu, iv, dnit, sep):
        """Atributos do trecho contra as duas fontes: (apontamentos, contradições entre as fontes)."""
        at, p, out, brigas = v["at"], v["pts"], [], []
        votos, conta = collections.Counter(), collections.Counter()
        for q, a in am:
            viz = [i for d, i, _, _, a2 in iu.perto(q, 20) if dif_angulo(a, a2) < 30]
            if viz:
                votos[viz[0]] += 1
            # quantas linhas da fonte a perpendicular corta, sem contar as que pertencem a outra linha do banco
            c = (math.cos(a + math.pi / 2), math.sin(a + math.pi / 2))
            corta, faixas = 0, []
            for d, i, _, z, a2 in iu.perto(q, sep):
                s = (z[0] - q[0]) * c[0] + (z[1] - q[1]) * c[1]
                if dif_angulo(a, a2) < 25 and d < sep and abs(s) > 0.9 * d and iv.perto(z, sep + 1)[0][1] == f and not any(abs(s - y) < 2.5 for y in faixas):
                    faixas.append(s)
                    m = re.match(r"\d+", str(uteis[i][1].get("tracks") or ""))
                    corta += int(m.group(0)) if m else 1
            conta[min(3, max(1, corta))] += 1
        if not votos:
            return [], []
        tg = collections.defaultdict(collections.Counter)
        for i, n in votos.items():
            t = uteis[i][1]
            tg["bitola"][A.bitola_osm(t.get("gauge"))] += n
            tg["eletrificada"][{"no": 2, None: None}.get(t.get("electrified"), 1)] += n
            tg["concessionaria"][A.empresa_osm(t, self.empresas)] += n
            tg["railway"][t.get("railway")] += n
            for k in ("official_name", "name", "old_name", "description"):
                if t.get(k):
                    tg["nome"][A.nome_proprio(t[k])] += n
            tg["servico"][t.get("service")] += n
        osm = {k: c.most_common(1)[0][0] for k, c in tg.items()}
        x = self._dnit_de(p, list(tg["nome"]), osm.get("concessionaria"), dnit) or {}
        emp = self.empresas.get(x.get("Concessionaria")) or {}
        dn = dict(bitola=A.bitola_dnit(x.get("Bitola")), concessionaria=emp.get("nome"), nome=A.nome_linha(x.get("Linha")))
        m = meio(p)

        def ap(campo, txt):
            out.append(dict(cod="F03", grav="confirmar", tipo="p", geom=m, vias=[f], campo=campo, desc=txt))
        for k in ("bitola", "concessionaria"):
            a, d, o = at.get(k), dn[k], osm.get(k)
            if d in (None, 0) and o in (None, 0) or a == d:
                pass
            elif o not in (None, 0) and a == o:
                if d not in (None, 0):
                    brigas.append(dict(via=f, campo=k, banco=a, dnit=d, osm=o))
                continue
            else:
                ap(k, f"{k}: {_v(a)}; " + (f"o DNIT diz {d}" if d else "") + ("; " if d and o else "") + (f"o OpenStreetMap diz {o}" if o else ""))
                continue
            if d and o and d != o:
                brigas.append(dict(via=f, campo=k, banco=a, dnit=d, osm=o))
        nomes = [y for y in list(tg["nome"]) + [dn["nome"]] if y]
        if at.get("nome"):
            if nomes and max(A.parecido(at["nome"], y) for y in nomes) < 0.75:
                ap("nome", f"nome: {at['nome']}; as fontes dizem {' ou '.join(dict.fromkeys(nomes[:2]))}"[:200])
            elif dn["nome"] and osm.get("nome") and A.parecido(dn["nome"], osm["nome"]) < 0.75:
                brigas.append(dict(via=f, campo="nome", banco=at["nome"], dnit=dn["nome"], osm=osm["nome"]))
        elif nomes and not osm.get("servico"):
            ap("nome", f"nome: vazio; a fonte diz {nomes[0]}")
        e = osm.get("eletrificada")
        if e and at.get("eletrificada") not in (e, None, 9999):
            ap("eletrificada", f"eletrificada: {at.get('eletrificada')}; a fonte diz {e}")
        if osm.get("railway") == "disused" and at.get("situacao_fisica") == 3:
            ap("situacao_fisica", "situacao_fisica: 3; a fonte diz que a linha está fora de uso (1): há mato ou construção sobre os trilhos?")
        n, vezes = conta.most_common(1)[0]
        nl = at.get("nr_linhas")
        if nl in (1, 2, 3) and n != nl and vezes >= 0.7 * len(am) and comprimento(p) >= self.minimo("mudanca_nr_linhas_mm"):
            ap("nr_linhas", f"nr_linhas: {nl}; na fonte são {n if n < 3 else '3 ou mais'} linhas a menos de {sep:.0f} m; conte na imagem")
        if x.get("Sentido") == "Interrompido" and at.get("situacao_fisica") == 3:
            brigas.append(dict(via=f, campo="situacao_fisica", banco=3, dnit="tráfego interrompido", osm=osm.get("railway")))
        return out, brigas


def _series(l):
    """Trechos seguidos de mesmo valor: [(início, fim, valor)]."""
    out = []
    for i, x in enumerate(l):
        if out and out[-1][2] == x:
            out[-1][1] = i + 1
        else:
            out.append([i, i + 1, x])
    return out
