# -*- coding: utf-8 -*-
"""Comparação com as fontes, na ordem DNIT, carta antiga e, só para tirar dúvida, OpenStreetMap: o que falta, o que sobra e os atributos que divergem."""
import collections
import json
import math
import os
import re

import numpy as np
from qgis.core import QgsBlockingNetworkRequest, QgsFeatureRequest, QgsGeometry, QgsPointXY, QgsProject, QgsVectorLayer, NULL
from qgis.PyQt.QtCore import QByteArray, QUrl, QUrlQuery
from qgis.PyQt.QtGui import QImage, QPainter
from qgis.PyQt.QtNetwork import QNetworkRequest

from . import atributos as A, fontes as F, obras as O
from .checagens import Indice, _junta, _obra, _v, comprimento, contorno, dif_angulo, meio, ponto_em, projeta, recorta

GEO = "EPSG:4674"
AGENTE_HTTP = b"QGIS ferrovia_rev/0.3"
OVERPASS = "https://overpass-api.de/api/interpreter"
OSM_API = "https://api.openstreetmap.org/api/0.6/map.json"
DNIT_FERROVIAS = "vgeo:vw_dif_ferrovias"
DNIT_WFS = "https://servicos.dnit.gov.br/dnitgeo/geoserver/ows"
DE_CARTA = ("nome", "bitola", "eletrificada", "nr_linhas", "situacao_fisica", "tipo_elemento_viario", "nome_elemento_viario")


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

    def consultar_osm(self, duvida, folga=300):
        """Consulta o OpenStreetMap para tirar uma dúvida que a imagem, o DNIT e as cartas não resolveram.

        duvida: o que se quer saber; vai para o relatório. Depois chame comparar_fonte() de novo: o que sair daqui é só pergunta,
        nunca erro. Diferença para o OpenStreetMap não prova nada; quem decide é a imagem. A linha dele não vai para as flags.
        """
        if len(str(duvida or "").strip()) < 8:
            return dict(erro="Escreva a dúvida que a consulta vai resolver.")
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
        for nome, x in (("consulta_osm.json", d), ("consulta_osm_entorno.json", perto)):
            with open(self._arq(nome), "w", encoding="utf-8") as f:
                json.dump(x, f, ensure_ascii=False)
        self.est["consultas"].append(duvida)
        self._guardar("consultar_osm", servidor=origem, duvida=duvida)
        c = collections.Counter(A.condicao(e.get("tags", {}))[0] for e in d["elements"] if e["type"] == "way")
        return dict(servidor=origem, linhas={k: n for k, n in c.items() if k != "fora"}, proximo="comparar_fonte()")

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
        """[(pontos em metros, tags, condição)] da consulta ao OpenStreetMap; vazio se não houve consulta."""
        if not self.est["consultas"] or not os.path.exists(self._arq("consulta_osm.json")):
            return []
        with open(self._arq("consulta_osm.json"), encoding="utf-8") as f:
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
        """([(pontos em metros, campos)] do DNIT, as mesmas da linha que ele dá como projetada ou em obra)."""
        if not self.est.get("dnit"):
            return [], []
        c = self._camada(self.est["dnit"])
        t, out, papel = self._tr(c.crs(), self.est["crs"]), [], []
        cx = self._area().boundingBox().buffered(1500)
        for f in c.getFeatures():
            g = QgsGeometry(f.geometry())
            g.transform(t)
            g = g.intersection(QgsGeometry.fromRect(cx))
            x = {k: str(_limpo(v) or "") for k, v in f.attributeMap().items()}
            if g.isEmpty():
                continue
            onde = papel if A.PAPEL.search(" ".join(x.values())) or A.OBRA.search(" ".join(x.values())) else out
            for p in (g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]):
                if len(p) > 1:
                    onde.append(([(q.x(), q.y()) for q in p], x))
        return out, papel

    def _junto(self, p, q):
        """Distância média da linha p à linha q; soma 150 m onde os rumos não combinam."""
        L, ds = comprimento(p), []
        for k in range(5):
            m, an = ponto_em(p, L * (k + .5) / 5)
            d, _, _, a2 = projeta(m, q)
            ds.append(d + (0 if dif_angulo(an, a2) < 37 else 150))
        return float(np.mean(ds))

    def _dnit_de(self, pts, linhas):
        """Campos das linhas do DNIT que podem ser este trecho, a mais perto primeiro. O traçado dele é grosseiro: pode haver mais de uma."""
        l = sorted(((d, x) for d, x in ((self._junto(pts, q), x) for q, x in linhas) if d <= self.par["distancia_dnit_m"]["valor"]), key=lambda c: c[0])
        return [x for d, x in l if d - l[0][0] < self.par["duvida_dnit_m"]["valor"]]

    def usar_carta(self, camada, campos=None):
        """Carta antiga do Exército: vetor (EDGV) ou folha escaneada e georreferenciada, já aberta no projeto.

        Vetor: comparar_fonte() usa os atributos dela onde não há dado oficial; campos traduz os nomes, ex.: {"nome": "nm_linha"}.
        Folha escaneada: leia com ver_carta().
        """
        c = self._camada(camada)
        vetor = isinstance(c, QgsVectorLayer)
        if vetor and F.e_osm(c):
            return dict(erro="Esta camada é do OpenStreetMap, não uma carta. Use consultar_osm(duvida).")
        self.est["cartas"] = [x for x in self.est["cartas"] if x["id"] != c.id()] + [dict(id=c.id(), nome=c.name(), vetor=vetor, campos=campos or {})]
        self._guardar("usar_carta", camada=c.name())
        return dict(carta=c.name(), tipo="vetor" if vetor else "folha", proximo="comparar_fonte()" if vetor else "ver_carta(centro=(x, y))")

    def usar_entorno(self, camada, tipo):
        """Vias ("via") ou águas ("agua") de camada do projeto, oficial ou já extraída, para comparar_fonte() achar onde a ferrovia cruza algo."""
        c = self._camada(camada)
        if tipo not in ("via", "agua"):
            return dict(erro='tipo é "via" ou "agua".')
        if F.e_osm(c):
            return dict(erro="Esta camada é do OpenStreetMap. Use consultar_osm(duvida).")
        self.est["entorno"] = [x for x in self.est["entorno"] if x["id"] != c.id()] + [dict(id=c.id(), nome=c.name(), tipo=tipo)]
        self._guardar("usar_entorno", camada=c.name(), tipo=tipo)
        return dict(cruzamentos=len(self.cruzamentos()), proximo="comparar_fonte()")

    def _linhas_carta(self):
        """[(pontos em metros, atributos com nome da EDGV, nome da carta)] das cartas em vetor."""
        out, area = [], self._area().boundingBox().buffered(300)
        for x in self.est["cartas"]:
            c = QgsProject.instance().mapLayer(x["id"])
            if not x["vetor"] or c is None:
                continue
            t, nomes = self._tr(c.crs(), self.est["crs"]), {f.name() for f in c.fields()}
            for f in c.getFeatures(QgsFeatureRequest().setFilterRect(self._tr(self.est["crs"], c.crs()).transformBoundingBox(area))):
                g = QgsGeometry(f.geometry())
                g.transform(t)
                at = {k: _limpo(f[x["campos"].get(k, k)]) for k in DE_CARTA if x["campos"].get(k, k) in nomes}
                for p in (g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]):
                    if len(p) > 1:
                        out.append(([(q.x(), q.y()) for q in p], {k: v for k, v in at.items() if v not in (None, "", 0, 9999, 97)}, x["nome"]))
        return out

    def ver_carta(self, centro, lado=600.0, px=800):
        """A imagem e a carta antiga lado a lado, no mesmo lugar: imagem à esquerda, carta à direita. Para ler nome e símbolo na folha."""
        cs = [QgsProject.instance().mapLayer(x["id"]) for x in self.est["cartas"]]
        cs = [c for c in cs if c is not None]
        if not cs:
            return dict(erro="Nenhuma carta aberta: usar_carta(camada).")
        tot = QImage(px * 2 + 4, px, QImage.Format.Format_RGB32)
        tot.fill(0)
        P = QPainter(tot)
        P.drawImage(0, 0, self._render(centro[0], centro[1], lado, px, [self._camada(self.est["imagem"])]))
        P.drawImage(px + 4, 0, self._render(centro[0], centro[1], lado, px, cs))
        P.end()
        png = self._arq("carta.png")
        tot.save(png)
        return dict(png=png, metros_por_pixel=round(lado / px, 2))

    def comparar_fonte(self):
        """Compara com o DNIT (baixar_dnit ou usar_dnit), com as cartas antigas (usar_carta) e, se houve consulta, com o OpenStreetMap.

        Nos atributos vale essa ordem: a flag diz o que a fonte mais forte traz. Tudo vira apontamento A CONFIRMAR na imagem, porque
        fonte também erra. O que só o OpenStreetMap diz é pergunta. Onde o banco segue a fonte mais forte e outra discorda não há flag:
        vai para o relatório.
        """
        linhas = self._linhas_osm()
        uteis = [(p, t) for p, t, c in linhas if c == "usar"]
        dnit, projeto = self._linhas_dnit()
        carta = self._linhas_carta()
        fontes = (["DNIT"] if self.est.get("dnit") else []) + sorted({n for _, _, n in carta}) + (["consulta ao OpenStreetMap"] if linhas else [])
        if not fontes:
            return dict(erro="Nenhuma fonte carregada: baixar_dnit() ou usar_dnit(arquivo), e usar_carta(camada) se o operador deu a carta antiga.")
        tem_fonte = ", ".join(fontes)
        out, brigas = [], []
        lim_d, lim_c = self.par["distancia_dnit_m"]["valor"], self.par["distancia_carta_m"]["valor"]
        iv = Indice([(f, v["pts"]) for f, v in self.vias.items()])
        iu = Indice([(i, p) for i, (p, _) in enumerate(uteis)])
        ip = Indice([(i, p) for i, (p, _) in enumerate(projeto)])
        idn, ica = Indice([(i, p) for i, (p, _) in enumerate(dnit)]), Indice([(i, x[0]) for i, x in enumerate(carta)])
        outras = {c: Indice([(i, p) for i, (p, _, k) in enumerate(linhas) if k == c]) for c in ("obra", "planejada", "removida")}
        tunel = self.par["tunel_raio_m"]["valor"]
        sep, minimo, fora_min = self.minimo("separacao_linhas_mm"), self.minimo("ponta_solta_min_mm"), 0.0
        # ---- falta em relação ao DNIT e às cartas: o traçado deles é grosseiro, então só conta o que não tem nada do banco por perto
        achados = []
        for quem, lim, l in (("O DNIT", lim_d, [(p, A.nome_linha(x.get("Linha"))) for p, x in dnit]), ("A carta antiga", lim_c, [(p, x.get("nome")) for p, x, _ in carta])):
            for p, nome in l:
                L = comprimento(p)
                n = max(2, int(L // 25))
                am = [ponto_em(p, L * (k + .5) / n) for k in range(n)]
                livre = [self._dentro(q) and not any(dif_angulo(a, a2) < 37 for _, _, _, _, a2 in iv.perto(q, lim)) for q, a in am]
                for k0, k1, x in _series(livre):
                    m = (k1 - k0) * L / n
                    c = am[(k0 + k1) // 2][0]
                    if x and m >= lim and not any(math.dist(c, z) < lim for z in achados):
                        achados.append(c)
                        out.append(dict(cod="F01", grav="confirmar", tipo="a", geom=contorno(recorta(p, L * k0 / n, L * k1 / n), 30), vias=[],
                                        desc=f"Falta ferrovia: {quem} traz {nome or 'linha sem nome'} aqui, cerca de {m:.0f} m, com traçado aproximado; há trilhos na imagem?"))
        # ---- dúvidas da consulta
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
            # retângulo, e não a linha: o traçado da consulta não vai para o banco, nem numa flag
            out.append(dict(cod="F01", grav="confirmar", tipo="a", geom=contorno([q for x in geo for q in x], 15), vias=[],
                            desc=f"Falta ferrovia nesta área? A consulta ao OpenStreetMap traz cerca de {tot:.0f} m ({', '.join(nomes)}); há trilhos na imagem?"[:230]))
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
                    c = next((c for c in ("planejada", "obra", "removida") if any(dif_angulo(a, a2) < 30 for _, _, _, _, a2 in outras[c].perto(q, 30))), None)
                    achou = any(dif_angulo(a, a2) < 37 for _, _, _, _, a2 in idn.perto(q, lim_d) + ica.perto(q, lim_c))
                    tipo.append(c or ("ok" if achou else "projeto_dnit" if any(dif_angulo(a, a2) < 37 for _, _, _, _, a2 in ip.perto(q, lim_d)) else "nada"))
            for k0, k1, c in _series(tipo):
                ext = (k1 - k0) * L / n
                if c in ("ok", "fora") or ext < 60 and k1 - k0 < 0.6 * n:
                    continue
                if c == "removida" and at.get("situacao_fisica") in (1, 2) or c == "obra" and at.get("situacao_fisica") == 4:
                    continue
                txt = dict(planejada="A consulta ao OpenStreetMap dá esta ferrovia como planejada, ainda não construída: retirar, salvo se a imagem mostrar os trilhos",
                           projeto_dnit="O DNIT dá esta ferrovia como projetada ou em obra: retirar, salvo se a imagem mostrar os trilhos",
                           obra=f"A consulta ao OpenStreetMap dá esta ferrovia como em construção: situacao_fisica é {_v(at.get('situacao_fisica'))}; há trilhos na imagem?",
                           removida=f"A consulta ao OpenStreetMap dá esta ferrovia como desativada e sem trilhos: situacao_fisica é {_v(at.get('situacao_fisica'))}; há trilhos na imagem?",
                           nada=f"Linha que nenhuma fonte traz ({tem_fonte}): existem trilhos na imagem?")[c]
                out.append(dict(cod=dict(planejada="F05", projeto_dnit="F05", obra="F06", removida="F07", nada="F02")[c], grav="confirmar", tipo="l", geom=recorta(p, L * k0 / n, L * k1 / n), vias=[f], desc=txt))
            if self._dentro(meio(p)):
                a, b = self._compara_atributos(f, v, am, uteis, iu, iv, dnit, carta, sep)
                out += a
                brigas += b
        out += self._compara_obras(uteis, carta)
        # ---- cópia: o traçado tem de ser desenhado sobre a imagem
        nos = [q for p, _, _ in linhas for q in p]
        for f, v in self.vias.items():
            if self._dentro(meio(v["pts"])) and F.e_copia(v["pts"], nos):
                out.append(dict(cod="F12", grav="erro", tipo="l", geom=v["pts"], vias=[f],
                                desc=f"Traçado copiado do OpenStreetMap: {F.copiados(v['pts'], nos)} de {len(v['pts'])} vértices no mesmo lugar. Redesenhar sobre a imagem"))
        self._entra(out, "F")
        self.est["brigas"] = brigas
        self._guardar("comparar_fonte", dnit=len(dnit), carta=len(carta), consulta=len(uteis), apontamentos=len(out))
        c = collections.Counter(c for _, _, c in linhas)
        return dict(fontes=fontes, linhas_do_dnit=len(dnit) if self.est.get("dnit") else "não carregado: use baixar_dnit() ou usar_dnit(arquivo)", linhas_da_carta=len(carta),
                    linhas_da_consulta=dict(c), copia_do_osm="conferida" if linhas else "não conferida: não houve consulta",
                    apontamentos=dict(collections.Counter(x["cod"] for x in out)), fontes_em_contradicao=brigas, menor_que_o_minimo_m=round(fora_min),
                    proximo="triagem(): confira na imagem")

    def cruzamentos(self):
        """Onde as linhas do banco cruzam rua, rodovia e água, na área: camadas de usar_entorno() e, se houve consulta, o OpenStreetMap."""
        pos, trilhos, vias = {}, {}, O.camadas_do_entorno(self.est["entorno"], self._tr, self.est["crs"], self._area().boundingBox())
        if self.est["consultas"] and os.path.exists(self._arq("consulta_osm_entorno.json")):
            with open(self._arq("consulta_osm_entorno.json"), encoding="utf-8") as f:
                d = json.load(f)["elements"]
            with open(self._arq("consulta_osm.json"), encoding="utf-8") as f:
                o = json.load(f)["elements"]
            t = self._tr("EPSG:4326", self.est["crs"])

            def m(e):
                p = t.transform(QgsPointXY(e["lon"], e["lat"]))
                return (p.x(), p.y())
            pos, trilhos = ({e["id"]: m(e) for e in x if e["type"] == "node"} for x in (d, o))
            vias += [([pos[n] for n in w["nodes"] if n in pos], w["tags"], w["nodes"]) for w in d if w["type"] == "way"]
        return [x for x in O.cruzamentos({f: (v["pts"], v["at"].get("tipo_elemento_viario")) for f, v in self.vias.items()}, [v for v in vias if len(v[0]) > 1], trilhos)
                if self._dentro(x["ponto"])]

    def _compara_obras(self, uteis, carta):
        """Viadutos, túneis e pontes: os cruzamentos com rua e água e, só se houve consulta, as dúvidas que o OpenStreetMap levanta."""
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
                    ap("F04", perto[0][2], perto[0][1], f"tipo_elemento_viario: 97; a consulta ao OpenStreetMap traz {nome_t} aqui, com {L:.0f} m"
                       + (f"; o trecho tem {T:.0f} m: divida nas pontas certas" if abs((T := comprimento(self.vias[perto[0][1]]["pts"])) - L) >= lim else ""), "tipo_elemento_viario")
                continue
            q, gb, ids = banco[par[1]]
            casadas.add(par[1])
            ev = self.vias[ids[0]]["at"]["tipo_elemento_viario"]
            if gb != g:
                if any(x["cod"] == "F08" and x["vias"] == [ids[0]] for x in out):
                    continue
                ap("F08", ponto_em(q, comprimento(q) / 2)[0], ids[0], f"tipo_elemento_viario: {ev} ({O.nome_tipo(ev)}); a consulta ao OpenStreetMap traz {nome_t}; o que a imagem mostra?", "tipo_elemento_viario")
                continue
            if math.dist(p[0], q[0]) + math.dist(p[-1], q[-1]) > math.dist(p[0], q[-1]) + math.dist(p[-1], q[0]):
                p = p[::-1]
            for a, b, dir_ in ((p[0], q[0], ponto_em(p, 0)[1] + math.pi), (p[-1], q[-1], ponto_em(p, L)[1])):
                d = (b[0] - a[0]) * math.cos(dir_) + (b[1] - a[1]) * math.sin(dir_)  # positivo: a obra do banco passa da ponta da fonte
                if abs(d) >= lim and self._dentro(b) and self._borda(b) > lim and self._dentro(a) and self._borda(a) > lim:
                    f = min(ids, key=lambda k: min(math.dist(b, z) for z in (self.vias[k]["pts"][0], self.vias[k]["pts"][-1])))
                    ap("F09", b, f, f"{O.nome_tipo(ev).capitalize()} {ev}: ponta {abs(d):.0f} m {'além' if d > 0 else 'aquém'} da posição na consulta ao OpenStreetMap: a obra parece {'comprida' if d > 0 else 'curta'} demais na imagem?")
            nome = next((n for t in ts for n in [A.nome_proprio(t.get("bridge:name") or t.get("tunnel:name"))] if n), None)
            for f in ids if nome else ():
                n = self.vias[f]["at"].get("nome_elemento_viario")
                if n != nome:
                    ap("F03", meio(self.vias[f]["pts"]), f, f"nome_elemento_viario: {n or 'vazio'}; a consulta ao OpenStreetMap diz {nome}", "nome_elemento_viario")
        for i, (q, _, ids) in enumerate(banco):
            if i not in casadas and uteis:
                f = max(ids, key=lambda k: comprimento(self.vias[k]["pts"]))
                ev = self.vias[f]["at"]["tipo_elemento_viario"]
                ap("F10", meio(self.vias[f]["pts"]), f, f"tipo_elemento_viario: {ev} ({O.nome_tipo(ev)}); a consulta ao OpenStreetMap não traz obra aqui: a imagem mostra?", "tipo_elemento_viario")
        # obra que a carta antiga traz e o banco não tem por perto, ou com outro nome
        rc = self.par["distancia_carta_m"]["valor"]
        for p, x, folha in carta:
            z = meio(p)
            if x.get("tipo_elemento_viario") not in O.OBRAS or not self._dentro(z):
                continue
            perto = sorted((projeta(z, v["pts"])[0], f) for f, v in self.vias.items() if _obra(v))
            if perto and perto[0][0] <= rc:
                f, n = perto[0][1], x.get("nome_elemento_viario")
                if n and A.parecido(self.vias[f]["at"].get("nome_elemento_viario"), n) < .75:
                    ap("F03", meio(self.vias[f]["pts"]), f, f"nome_elemento_viario: {self.vias[f]['at'].get('nome_elemento_viario') or 'vazio'}; a carta antiga diz {n}", "nome_elemento_viario")
                continue
            linha = min(((projeta(z, v["pts"]), f) for f, v in self.vias.items()), key=lambda y: y[0][0], default=None)
            if linha and linha[0][0] <= rc and not any(math.dist(linha[0][2], q) < 60 for q in faltam):
                faltam.append(linha[0][2])
                ap("F04", linha[0][2], linha[1], f"tipo_elemento_viario: 97; a carta antiga traz {O.nome_tipo(x['tipo_elemento_viario'])} aqui, com {comprimento(p):.0f} m: a imagem mostra?", "tipo_elemento_viario")
        cr, entorno = self.cruzamentos(), bool(self.est["entorno"] or self.est["consultas"])
        for f, v in self.vias.items():
            if not entorno:      # sem ruas nem rios carregados, só a imagem diz o que passa embaixo
                if v["at"].get("tipo_elemento_viario") in O.PONTES:
                    ap("F08", meio(v["pts"]), f, f"tipo_elemento_viario: {v['at']['tipo_elemento_viario']} ({O.nome_tipo(v['at']['tipo_elemento_viario'])}); há rio embaixo na imagem? Sobre rua, rodovia ou vale é viaduto (302)", "tipo_elemento_viario")
                continue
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

    def _da_consulta(self, f, v, am, uteis, iu, iv, sep):
        """O que o OpenStreetMap diz do trecho: (valores, nomes, tags mais comuns, (número de linhas, fração das amostras))."""
        votos, conta = collections.Counter(), collections.Counter()
        for q, a in am:
            viz = [i for d, i, _, _, a2 in iu.perto(q, 20) if dif_angulo(a, a2) < 30]
            if viz:
                votos[viz[0]] += 1
            # quantas linhas da consulta a perpendicular corta, sem contar as que pertencem a outra linha do banco
            c = (math.cos(a + math.pi / 2), math.sin(a + math.pi / 2))
            corta, faixas = 0, []
            for d, i, _, z, a2 in iu.perto(q, sep):
                s = (z[0] - q[0]) * c[0] + (z[1] - q[1]) * c[1]
                if dif_angulo(a, a2) < 25 and d < sep and abs(s) > 0.9 * d and iv.perto(z, sep + 1)[0][1] == f and not any(abs(s - y) < 2.5 for y in faixas):
                    faixas.append(s)
                    m = re.match(r"\d+", str(uteis[i][1].get("tracks") or ""))
                    corta += int(m.group(0)) if m else 1
            conta[min(3, max(1, corta))] += 1
        if sum(votos.values()) < 0.5 * len(am):
            return {}, [], {}, (None, 0)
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
            tg["service"][t.get("service")] += n
        m = {k: c.most_common(1)[0][0] for k, c in tg.items()}
        n, vezes = conta.most_common(1)[0]
        return {k: m.get(k) for k in ("bitola", "eletrificada", "concessionaria", "nome")}, [y for y in tg["nome"] if y], m, (n, vezes / len(am))

    def _compara_atributos(self, f, v, am, uteis, iu, iv, dnit, carta, sep):
        """Atributos do trecho contra as fontes, na ordem DNIT, carta, OpenStreetMap: (apontamentos, fontes que discordam da que vale)."""
        at, p, out, brigas = v["at"], v["pts"], [], []
        xs = self._dnit_de(p, dnit)
        perto = [((self.empresas.get(x.get("Concessionaria")) or {}).get("nome"), x) for x in xs]
        dn = dict(bitola=[A.bitola_dnit(x.get("Bitola")) for x in xs], concessionaria=[n for n, _ in perto], nome=[A.nome_linha(x.get("Linha")) for x in xs])
        c = min(((d, x) for d, x in ((self._junto(p, q), x) for q, x, _ in carta) if d <= self.par["distancia_carta_m"]["valor"]), key=lambda y: y[0], default=(0, {}))[1]
        osm, nomes_osm, tags, (nl_osm, certeza) = self._da_consulta(f, v, am, uteis, iu, iv, sep) if uteis else ({}, [], {}, (None, 0))
        m = meio(p)

        def igual(campo, a, b):
            return A.parecido(a, b) >= .75 if campo == "nome" else str(a) == str(b)
        for k in ("bitola", "concessionaria", "nome", "eletrificada", "nr_linhas"):
            a = at.get(k)
            diz = [("DNIT", list(dict.fromkeys(y for y in dn.get(k, []) if y not in (None, 0, "")))), ("carta antiga", [c[k]] if c.get(k) else []),
                   ("OpenStreetMap", nomes_osm if k == "nome" else [osm[k]] if osm.get(k) else [])]
            diz = [(q, l) for q, l in diz if l]
            if not diz:
                continue
            quem, vale = diz[0]
            if k == "nome" and a in (None, "") and quem == "OpenStreetMap" and tags.get("service"):
                continue      # desvio de pátio não tem nome próprio
            if a not in (None, "", 0, 9999) and any(igual(k, a, y) for y in vale):
                if any(not any(igual(k, a, y) for y in l) for _, l in diz[1:]):
                    brigas.append(dict(via=f, campo=k, banco=a, **{q: " ou ".join(map(str, l[:3])) for q, l in diz}))
                continue
            segue = [q for q, l in diz[1:] if a not in (None, "", 0) and any(igual(k, a, y) for y in l)]
            txt = f"{k}: {_v(a)}; " + (f"a consulta ao OpenStreetMap diz {' ou '.join(map(str, vale[:2]))}: confira na imagem" if quem == "OpenStreetMap"
                                       else f"{'a' if quem[0] == 'c' else 'o'} {quem} diz {' ou '.join(map(str, vale[:2]))}" + (f"; o banco segue {'a carta antiga' if segue[0][0] == 'c' else 'o OpenStreetMap'}, fonte mais fraca" if segue else ""))
            out.append(dict(cod="F03", grav="confirmar", tipo="p", geom=m, vias=[f], campo=k, desc=txt[:200]))
        if tags.get("railway") == "disused" and at.get("situacao_fisica") == 3:
            out.append(dict(cod="F03", grav="confirmar", tipo="p", geom=m, vias=[f], campo="situacao_fisica",
                            desc="situacao_fisica: 3; a consulta ao OpenStreetMap diz que a linha está fora de uso (1): há mato ou construção sobre os trilhos?"))
        nl = at.get("nr_linhas")
        if nl in (1, 2, 3) and nl_osm and nl_osm != nl and certeza >= 0.7 and comprimento(p) >= self.minimo("mudanca_nr_linhas_mm"):
            out.append(dict(cod="F03", grav="confirmar", tipo="p", geom=m, vias=[f], campo="nr_linhas",
                            desc=f"nr_linhas: {nl}; na consulta ao OpenStreetMap são {nl_osm if nl_osm < 3 else '3 ou mais'} linhas a menos de {sep:.0f} m; conte na imagem"))
        if xs and all(x.get("Sentido") == "Interrompido" for x in xs) and at.get("situacao_fisica") == 3:
            brigas.append(dict(via=f, campo="situacao_fisica", banco=3, DNIT="tráfego interrompido"))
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
