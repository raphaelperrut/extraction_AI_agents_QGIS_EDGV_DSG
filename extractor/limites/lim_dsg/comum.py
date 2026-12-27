# -*- coding: utf-8 -*-
"""O que o executor e o revisor de limites têm em comum: leitura do banco, faces, fontes externas, nomes, regras e desenho."""
import collections
import json
import math
import re
import time
import unicodedata
import urllib.parse

from qgis.core import QgsFeatureRequest, QgsGeometry, QgsPointXY, QgsProject, QgsRectangle, QgsVectorLayer
from qgis.PyQt.QtCore import QMetaType, QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QColor, QFont, QImage, QPainter, QPen, QPolygonF

from .base import CORES, GEO, Tarefa, busca, caixa_texto, limpo
from .geometria import comprimento, emenda, indice, linha, onde, partes_area, partes_linha, ponto, ponto_em, une

TIPO = dict(varchar=QMetaType.Type.QString, smallint=QMetaType.Type.Int, integer=QMetaType.Type.Int, real=QMetaType.Type.Double)
OSM_API = "https://api.openstreetmap.org/api/0.6/"
CENSO = "https://servicodados.ibge.gov.br/api/v3/agregados/4714/periodos/2022/variaveis/93?localidades=N6"  # população residente, Censo 2022
ANA = "https://portal1.snirh.gov.br/server/rest/services/Servicos_Base_IG/MapServer"
# feições que podem levar o limite, na ordem do snap da DSG; a barragem só fecha área sem dados
HOSP = dict(H="drenagem", M="margem", R="via", F="ferrovia", C="cerca")
FECHA_SD = dict(HOSP, B="barragem")
NOME_HOSP = dict(H="drenagem", M="margem de água", R="via", F="ferrovia", C="cerca ou muro", B="barragem", L="limite legal", E="limite especial")
NIVEL = {1: "internacional", 2: "estadual", 3: "municipal", 4: "distrital"}
NOME_T = {1: "país", 2: "unidade da federação", 3: "município", 4: "distrito"}
SIGLAS = ("AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO", "MA", "MG", "MS", "MT", "PA", "PB", "PE", "PI", "PR", "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO")
UF = {11: ("RO", "Rondônia"), 12: ("AC", "Acre"), 13: ("AM", "Amazonas"), 14: ("RR", "Roraima"), 15: ("PA", "Pará"), 16: ("AP", "Amapá"), 17: ("TO", "Tocantins"), 21: ("MA", "Maranhão"), 22: ("PI", "Piauí"),
      23: ("CE", "Ceará"), 24: ("RN", "Rio Grande do Norte"), 25: ("PB", "Paraíba"), 26: ("PE", "Pernambuco"), 27: ("AL", "Alagoas"), 28: ("SE", "Sergipe"), 29: ("BA", "Bahia"), 31: ("MG", "Minas Gerais"),
      32: ("ES", "Espírito Santo"), 33: ("RJ", "Rio de Janeiro"), 35: ("SP", "São Paulo"), 41: ("PR", "Paraná"), 42: ("SC", "Santa Catarina"), 43: ("RS", "Rio Grande do Sul"), 50: ("MS", "Mato Grosso do Sul"),
      51: ("MT", "Mato Grosso"), 52: ("GO", "Goiás"), 53: ("DF", "Distrito Federal")}
PAISES = dict(BRA="Brasil", ARG="Argentina", BOL="Bolívia", COL="Colômbia", GUF="Guiana Francesa", GUY="Guiana", PER="Peru", PRY="Paraguai", SUR="Suriname", URY="Uruguai", VEN="Venezuela")
MIUDAS = {"da", "das", "de", "do", "dos", "e", "a", "o", "em", "na", "no", "nas", "nos", "del", "la", "y"}
# (padrão no nome ou na categoria, sem acento, tipo da EDGV Topo). A ordem importa
TIPOS_ESPECIAIS = (
    (r"terras? indigenas?|reserva indigena|aboriginal", 2), (r"quilombo", 3), (r"assentamento", 4), (r"reserva particular|rppn", 30), (r"area de protecao ambiental|\bapa\b", 24), (r"relevante interesse|\barie\b", 25),
    (r"floresta (nacional|estadual|municipal|extrativista)|\bflo(na|ta)\b|\bfloresta\b", 26), (r"desenvolvimento sustentavel|\brds\b", 27), (r"extrativista|\bresex\b", 28), (r"reserva de fauna|\brefau\b", 29),
    (r"estacao ecologica|\besec\b", 31), (r"\bparque\b|\bparna\b", 32), (r"monumento natural|\bmona(t)?\b", 33), (r"reserva biologica|\brebio\b", 34), (r"refugio (de|da) vida|\brevis\b|\brvs\b", 35),
    (r"militar|batalhao|quartel|exercito|marinha|aeronautica|base aerea|tiro de guerra|\bbtl\b|regimento|brigada", 36))
OFICIAL, CARTA, OUTRA = 1, 2, 3  # quem manda nos atributos: órgão oficial, depois carta antiga do Exército, depois o resto
ORIGENS = {"oficial": OFICIAL, "carta": CARTA, "outra": OUTRA}
NOME_ORIGEM = {OFICIAL: "oficial", CARTA: "carta antiga", OUTRA: "não oficial"}
DISPUTADOS = ("nome", "tipo", "geocodigo", "uf", "populacao", "situacao")


def e_osm(*textos):
    return any(re.search(r"\bosm\b|_osm|osm_|openstreetmap|geofabrik|overpass", str(t or "").lower()) for t in textos)


PREFIXO = {2: "Terra Indígena"}
# campos conhecidos das bases públicas brasileiras
CAMPOS = dict(nome=("nm_mun", "mun_nm", "nm_municip", "nm_uf", "nm_estado", "ufd_nm", "tin_nm", "terrai_nom", "terrai_nome", "unc_nm", "nome_uc", "nomeuc", "nome_uc1", "nome_projeto", "nome_proje", "nm_comunid", "nm_comunidade", "nome", "name", "nm"),
              geocodigo=("cd_mun", "cd_geocmu", "mun_nu_ibge7_municipio", "cd_uf", "cd_geocuf", "ufd_nu_ibge2_uf", "geocodigo_ibge", "geocodigo", "codeiduni"), uf=("sigla_uf", "mun_sg_uf", "ufd_sg", "uf_sigla", "uf", "nm_uf"),
              populacao=("mun_nu_populacao", "populacao", "pop"), categoria=("unc_ca", "categoria", "categori3", "tiposust", "tipoprotinteg", "modalidade", "modalidade_ti"),
              situacao=("tin_ds_etapa_lega", "fase_ti", "tin_ds_situacao_juridica", "fase", "situacao"), data=("mun_ve", "ufd_ve", "tin_ve", "unc_ve", "data_versa", "dt_versao"), ref=("unc_cd_uc", "mun_cd", "tin_cd", "terrai_cod", "cnuc", "cd_sipra", "id"))


def dec(x, n=1):
    return f"{x:.{n}f}".replace(".", ",")


def r1(p):
    return [round(p[0], 1), round(p[1], 1)]


def inteiro(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def simples(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def nucleo(s):
    """Nome sem o tipo na frente, para comparar 'APA Lago de Palmas' com 'Área de Proteção Ambiental Lago de Palmas'."""
    s = re.sub(r"\b(area de protecao ambiental|terra indigena|reserva indigena|parque|nacional|estadual|municipal|floresta|estacao ecologica|reserva|extrativista|biologica|monumento natural|apa|ti|parna|flona|resex|esec|rebio|natural|area|projeto de assentamento|pa|do|da|de|dos|das|e|o|a)\b", " ", simples(s))
    return re.sub(r"\s+", " ", s).strip() or simples(s)


def grande(c):
    """Primeira letra maiúscula e sem espaço sobrando, como pede a regra oficial do nome."""
    c = re.sub(r"\s+", " ", str(c or "")).strip()
    return c[:1].upper() + c[1:] or None


def nome_proprio(c):
    """Nome todo em maiúsculas vira iniciais maiúsculas; o resto fica como veio."""
    c = re.sub(r"\s+", " ", str(c or "")).strip()
    if c and c == c.upper() and re.search(r"[A-ZÀ-Ý]{4}", c):
        c = " ".join(w if re.fullmatch(r"[IVXLC]+|[A-Z]{1,3}\d+", w) else w.lower() if i and w.lower() in MIUDAS else "-".join(x.capitalize() for x in w.split("-")) for i, w in enumerate(c.split(" ")))
        c = re.sub(r"(['’])([a-zà-ý])", lambda m: m[1] + m[2].upper(), c)
    return grande(c)


def tipo_especial(*textos):
    """Tipo da EDGV pelo nome e pela categoria; None quando nada diz. O nome manda: a categoria das bases às vezes erra."""
    for t in textos:
        s = simples(t)
        for padrao, n in TIPOS_ESPECIAIS:
            if s and re.search(padrao, s):
                return n
    return None


def gj(g):
    """Geometria GeoJSON -> QgsGeometry."""
    if not g:
        return QgsGeometry()

    def anel(a):
        return [QgsPointXY(p[0], p[1]) for p in a]
    if g["type"] == "Polygon":
        return QgsGeometry.fromPolygonXY([anel(a) for a in g["coordinates"]])
    if g["type"] == "MultiPolygon":
        return QgsGeometry.fromMultiPolygonXY([[anel(a) for a in p] for p in g["coordinates"]])
    return QgsGeometry()


def so_area(g):
    """Só a parte de polígono, válida."""
    if g is None or g.isEmpty():
        return QgsGeometry()
    if not g.isGeosValid():
        g = g.makeValid()
    return une([QgsGeometry.fromPolygonXY([[QgsPointXY(*q) for q in a] for a in p]) for p in partes_area(g)])


class Comum(Tarefa):
    @property
    def modelo(self):
        return self.modelos[self.est["modelo"]]

    @property
    def novo(self):
        """Topo 2.0? Muda onde o limite é gravado."""
        return self.est["modelo"] == "2.0"

    def _atributos(self, cam):
        return self.modelo["camadas"][cam]["atributos"]

    def _v(self, nome):
        return self.par[nome]["valor"]

    def _n(self, apelido):
        return self.par["camadas"][apelido]

    def _nossas(self):
        """Camadas desta subfase que a versão da modelagem tem, menos o ponto de controle."""
        return [n for n in self.par["camadas"].values() if n in self.modelo["camadas"] and n != self._n("ponto_controle")]

    # ==================================================== leitura do banco
    def _id_camada(self, nome):
        """Camada escolhida em definir(), ou a do projeto com o nome da EDGV."""
        i = self.est["camadas"].get(nome)
        c = QgsProject.instance().mapLayer(i) if i else None
        if c is None:
            c = next((x for x in QgsProject.instance().mapLayersByName(nome) if x.isValid()), None)
        return c

    def _feicoes(self, nome, folga=0.0):
        """Feições de uma camada que tocam a área: [dict(fid, uid, g em UTM, at)]. Geometria vazia fica de fora."""
        c, out = self._id_camada(nome), []
        if c is None:
            return out
        a = self._area().buffer(folga, 4) if folga else self._area()
        t, campos = self._tr(c.crs(), self.est["crs"]), c.fields().names()
        r = self._tr(self.est["crs"], c.crs()).transformBoundingBox(a.boundingBox())
        for f in c.getFeatures(QgsFeatureRequest().setFilterRect(r)):
            if not f.hasGeometry() or f.geometry().isEmpty():
                continue
            g = QgsGeometry(f.geometry())
            area = g.type().value == 2
            if area and c.crs().isGeographic():
                g = g.densifyByDistance(0.0005)  # lado longo é reto em graus e curvo em UTM
            g.transform(t)
            if g.distance(a) > .5:
                continue
            if not area:
                for a0, b0 in zip(f.geometry().vertices(), g.vertices()):
                    self.orig[b0.x(), b0.y()] = (a0.x(), a0.y())  # coordenada original, para regravar cada vértice sem perda
            out.append(dict(fid=f.id(), uid=str(limpo(f["id"]) or "") if "id" in campos else "", g=g, at={n: limpo(f[n]) for n in campos if n != "fid"}))
        return out

    def _ler_hospedeiras(self):
        """Rios, margens, vias, ferrovias, cercas e barragens: self.H = {letra: {código: dict(k, fid, uid, pts, partes, at)}}."""
        self.orig, self.H = {}, {}
        for x, ap in FECHA_SD.items():
            d = self.H[x] = {}
            for f in self._feicoes(self._n(ap)):
                p = partes_linha(f["g"])
                if p:
                    u = p[0] if len(p) == 1 else emenda(p, .05) or max(p, key=comprimento)
                    d[f"{x}{f['fid']}"] = dict(k=f"{x}{f['fid']}", fid=f["fid"], uid=f["uid"], pts=[tuple(q) for q in u], partes=len(p), at=f["at"])

    def prerequisitos(self):
        """O que o fluxo da DSG manda extrair antes dos limites e o que está aberto."""
        d = {n: (c.name() if (c := self._id_camada(self._n(n))) else None) for n in FECHA_SD.values()}
        return dict(d, faltam=[k for k, v in d.items() if not v])

    # ============================================================== faces
    def _moldura(self):
        self._area()
        return QgsGeometry(self._borda_g)

    def _na_borda(self, p, d=.5):
        return self._borda(p) < d

    def _faces(self, linhas):
        """Polígonos que as linhas formam dentro da moldura: [QgsGeometry]."""
        a = self._area()
        u = une([linha(p) for p in linhas if len(p) > 1] + [self._moldura()], .01)
        faces = QgsGeometry.polygonize([u])
        gs = [QgsGeometry.fromPolygonXY([[QgsPointXY(*q) for q in r] for r in p]) for p in partes_area(faces)]
        return [g for g in gs if g.area() > .5 and a.contains(ponto(self._miolo(g)))]

    @staticmethod
    def _miolo(g):
        """Ponto bem dentro do polígono, para o centroide."""
        b = g.boundingBox()
        q = g.poleOfInaccessibility(max(1.0, min(b.width(), b.height()) / 50))[0]
        p = (q if not q.isEmpty() else g.pointOnSurface()).asPoint()
        return (p.x(), p.y())

    def _sobre(self, pts, letras, folga=None):
        """Parte da linha que corre em cima das feições das letras pedidas, de 0 a 1."""
        g = linha(pts)
        r = g.boundingBox().buffered(2)
        perto = [linha(v["pts"]).buffer(folga or self._v("sobre_linha_m"), 4) for x in letras for v in self.H.get(x, {}).values() if linha(v["pts"]).boundingBox().intersects(r)]
        return g.intersection(une(perto)).length() / max(g.length(), .01) if perto else 0.0

    # ============================================================= fontes
    def _caixa(self):
        r = self._tr(self.est["crs"], GEO).transformBoundingBox(self._area().boundingBox())
        return (r.xMinimum(), r.yMinimum(), r.xMaximum(), r.yMaximum())

    def _recorta(self, g, crs=GEO):
        """Geometria da fonte em UTM, só o que toca a área com 1 km de folga (o resto do estado não interessa)."""
        x0, y0, x1, y1 = self._caixa()
        caixa = QgsGeometry.fromPolygonXY([[QgsPointXY(*p) for p in ((x0 - .01, y0 - .01), (x1 + .01, y0 - .01), (x1 + .01, y1 + .01), (x0 - .01, y1 + .01), (x0 - .01, y0 - .01))]])
        g = QgsGeometry(g)
        if crs != GEO:
            g.transform(self._tr(crs, GEO))
        if not g.isGeosValid():
            g = g.makeValid()
        g = so_area(g.intersection(caixa))
        g.transform(self._tr(GEO, self.est["crs"]))
        return g if not g.isEmpty() and g.intersection(self._area()).area() > 1 else None

    @staticmethod
    def _campo(at, papel, campos=None):
        """Valor de um papel (nome, geocodigo, uf...) numa feição, pelos nomes de campo das bases públicas ou pelo mapa dado."""
        if campos and papel in campos:
            return limpo(at.get(campos[papel]))
        baixo = {k.lower(): v for k, v in at.items()}
        return next((limpo(baixo[c]) for c in CAMPOS[papel] if limpo(baixo.get(c)) not in (None, "", " ")), None)

    def _territorio(self, classe, at, g, fonte, campos=None, tipo=None):
        """Território da fonte -> dict(reg, nivel ou tipo, nome, ...). classe: municipio, uf, pais, ti, uc, especial."""
        nome = nome_proprio(self._campo(at, "nome", campos))
        t = dict(classe=classe, nome=nome, fonte=fonte, ref=str(self._campo(at, "ref", campos) or ""), data=str(self._campo(at, "data", campos) or "")[:20], g=g)
        if classe in ("municipio", "uf", "pais"):
            geo, uf = str(self._campo(at, "geocodigo", campos) or "").split(".")[0], str(self._campo(at, "uf", campos) or "")
            cod = next((c for c, (s, n) in UF.items() if uf.upper() == s or simples(uf) == simples(n) or geo[:2] == str(c) and classe != "pais"), None)
            if classe == "uf" and cod is None:
                cod = next((c for c, (s, n) in UF.items() if simples(nome) == simples(n)), None)
            t.update(reg="legal", nivel=dict(pais=1, uf=2, municipio=3)[classe], uf=cod, geocodigo=geo or None, populacao=None, populacao_fonte=None)
            if classe == "municipio" and (campos or {}).get("populacao"):  # só a que o operador indicou; a da ANA é uma estimativa antiga
                t.update(populacao=inteiro(self._campo(at, "populacao", campos)), populacao_fonte=fonte)
            if classe == "uf" and cod:
                t.update(nome=UF[cod][1], geocodigo=str(cod))
        else:
            cat = self._campo(at, "categoria", campos)
            n = tipo or (2 if classe == "ti" else tipo_especial(nome, cat) or (5 if classe == "uc" else None))
            if n in PREFIXO and nome and not re.search(TIPOS_ESPECIAIS[0][0], simples(nome)):
                nome = f"{PREFIXO[n]} {nome}"
            t.update(reg="especial", tipo=n, nome=nome, situacao=self._campo(at, "situacao", campos), categoria=cat)
        return t

    @staticmethod
    def _insiste(url, vezes=3):
        """O servidor da ANA às vezes não responde: tenta de novo."""
        for i in range(vezes):
            try:
                return busca(url, b"QGIS lim_dsg")
            except RuntimeError:
                if i == vezes - 1:
                    raise
                time.sleep(2 * i + 1)

    def _censo_ibge(self, geos):
        """{geocódigo: população residente no Censo 2022}, pela API do IBGE."""
        out, geos = {}, sorted(geos)
        for i in range(0, len(geos), 50):
            d = json.loads(self._insiste(CENSO + "[" + ",".join(geos[i:i + 50]) + "]"))
            for s in (d[0]["resultados"][0]["series"] if d else []):
                n = inteiro(s["serie"].get("2022"))
                if n:
                    out[str(s["localidade"]["id"])] = n
        return out

    def _poe_censo(self, ts):
        """População dos municípios que não a trazem do operador. Devolve o aviso, se algum ficou sem."""
        ts = [t for t in ts if t["reg"] == "legal" and t.get("nivel") == 3 and not t.get("populacao_fonte") and self.novo]
        geos = {str(t["geocodigo"]) for t in ts if re.fullmatch(r"\d{7}", str(t.get("geocodigo") or ""))}
        if not ts:
            return None
        try:
            pop = self._censo_ibge(geos) if geos else {}
        except (RuntimeError, ValueError, KeyError, IndexError, TypeError, AttributeError):
            pop = {}
        for t in ts:
            n = pop.get(str(t.get("geocodigo")))
            t.update(populacao=n, populacao_fonte="Censo 2022, IBGE" if n else None)
        sem = sorted({str(t["nome"]) for t in ts if not t["populacao"]})
        return f"População do Censo 2022 não obtida no IBGE: {', '.join(sem)}. Fica vazia" if sem else None

    def _ana(self, classes=("municipio", "uc", "ti")):
        """Municípios (IBGE), unidades de conservação (ICMBio) e terras indígenas (FUNAI) publicados pela ANA no SNIRH."""
        out, cx = [], self._caixa()
        for classe, n in (("municipio", 10), ("uf", 11), ("uc", 6), ("ti", 7)):
            if classe not in classes:
                continue
            p = dict(geometry=",".join(f"{v:.6f}" for v in cx), geometryType="esriGeometryEnvelope", inSR=4674, outSR=4674, spatialRel="esriSpatialRelIntersects", outFields="*", returnGeometry="true", geometryPrecision=7, f="geojson")
            d = json.loads(self._insiste(f"{ANA}/{n}/query?" + urllib.parse.urlencode(p)))
            if "features" not in d:
                raise RuntimeError(f"A ANA recusou a camada {n}: {str(d)[:200]}")
            for f in d["features"]:
                g = self._recorta(gj(f["geometry"]))
                if g is not None:
                    at = f["properties"]
                    out.append(self._territorio(classe, at, g, "ANA/SNIRH"))
        return out

    def _osm_mapa(self, r, nivel=0):
        """Elementos do OpenStreetMap num retângulo em graus. A API recusa mais de 50 mil nós: divide em quatro."""
        try:
            return json.loads(busca(f"{OSM_API}map.json?bbox={r[0]:.6f},{r[1]:.6f},{r[2]:.6f},{r[3]:.6f}", b"QGIS lim_dsg"))["elements"]
        except (RuntimeError, ValueError, KeyError):
            if nivel >= 3:
                raise
        x, y = (r[0] + r[2]) / 2, (r[1] + r[3]) / 2
        return [e for q in ((r[0], r[1], x, y), (x, r[1], r[2], y), (r[0], y, x, r[3]), (x, y, r[2], r[3])) for e in self._osm_mapa(q, nivel + 1)]

    @staticmethod
    def _osm_poligono(e, d):
        """Polígono de uma linha fechada ou relação do OSM; d tem todos os elementos."""
        def pts(w):
            return [QgsPointXY(d["node", n]["lon"], d["node", n]["lat"]) for n in w["nodes"] if ("node", n) in d]
        if e["type"] == "way":
            p = pts(e)
            return QgsGeometry.fromPolygonXY([p]) if len(p) > 3 and e["nodes"][0] == e["nodes"][-1] else QgsGeometry()
        fora, dentro = [], []
        for m in e["members"]:
            w = d.get(("way", m["ref"])) if m["type"] == "way" else None
            if w and len(p := pts(w)) > 1:
                (dentro if m["role"] == "inner" else fora).append(QgsGeometry.fromPolylineXY(p))

        def area(l):
            return so_area(QgsGeometry.polygonize([QgsGeometry.unaryUnion(l)])) if l else QgsGeometry()
        a, b = area(fora), area(dentro)
        return a if a.isEmpty() or b.isEmpty() else a.difference(b)

    def _osm(self):
        """Municípios, terras indígenas, unidades de conservação e áreas militares do OpenStreetMap, mais os países vizinhos, a costa e os marcos.

        Devolve (territórios, avisos): avisos = dict(paises=[sigla], costa=bool, marcos=[...]).
        """
        d = {(e["type"], e["id"]): e for e in self._osm_mapa(self._caixa())}
        out, av, t = [], dict(paises=[], costa=False, marcos=[]), self._tr(GEO, self.est["crs"])
        membros = {m["ref"] for (te, _), e in d.items() if te == "relation" for m in e["members"]}
        for (te, i), e in list(d.items()):
            k = e.get("tags") or {}
            if k.get("natural") == "coastline":
                av["costa"] = True
            if te == "node" and (k.get("boundary") == "marker" or k.get("historic") == "boundary_stone" or k.get("man_made") == "survey_point"):
                q = t.transform(QgsPointXY(e["lon"], e["lat"]))
                if self._dentro((q.x(), q.y())):
                    av["marcos"].append(dict(p=r1((q.x(), q.y())), nome=k.get("name") or k.get("ref"), texto="; ".join(f"{a}={k[a]}" for a in ("boundary", "historic", "man_made", "ref", "operator") if a in k), ref=f"node {i}"))
                continue
            if te == "node":
                continue
            nivel, b = k.get("admin_level"), k.get("boundary")
            if te == "relation" and b == "administrative" and nivel == "2":
                iso = k.get("ISO3166-1:alpha3")
                if iso and iso not in av["paises"]:
                    av["paises"].append(iso)
                continue
            classe = "municipio" if te == "relation" and b == "administrative" and nivel == "8" and k.get("IBGE:GEOCODIGO") else \
                "ti" if b == "aboriginal_lands" else "uc" if b in ("protected_area", "national_park") or k.get("leisure") == "nature_reserve" else "especial" if k.get("landuse") == "military" or b == "military" else None
            if classe is None or te == "way" and i in membros and b:
                continue
            if classe == "uc" and tipo_especial(k.get("name"), k.get("protection_title")) is None:
                continue  # praça e "área verde" marcadas como reserva
            if te == "relation":
                try:
                    dd = {(x["type"], x["id"]): x for x in json.loads(busca(f"{OSM_API}relation/{i}/full.json", b"QGIS lim_dsg"))["elements"]}
                except (RuntimeError, ValueError, KeyError):
                    av.setdefault("falhas", []).append(k.get("name"))
                    continue
            else:
                dd = d
            g = self._recorta(self._osm_poligono(e, dd))
            if g is not None:
                at = dict(nome=k.get("name:pt") or k.get("name"), categoria=k.get("protection_title"), geocodigo=k.get("IBGE:GEOCODIGO"), populacao=k.get("population"), id=f"{te} {i}")
                out.append(self._territorio(classe, at, g, "OSM", tipo=36 if classe == "especial" else None))
        return out, av

    def _da_camada(self, camada, classe, rotulo=None, campos=None, tipo=None):
        """Territórios de uma camada de polígonos aberta no projeto (IBGE, FUNAI, ICMBio, CNUC, INCRA, carta antiga)."""
        c = self._camada(camada)
        out = []
        x0, y0, x1, y1 = self._caixa()
        r = self._tr(GEO, c.crs()).transformBoundingBox(QgsRectangle(x0, y0, x1, y1))
        for f in c.getFeatures(QgsFeatureRequest().setFilterRect(r)):
            if not f.hasGeometry() or f.geometry().type().value != 2:
                continue
            g = self._recorta(f.geometry(), c.crs())
            if g is not None:
                at = dict(zip(c.fields().names(), f.attributes()))
                out.append(self._territorio(classe, at, g, rotulo or c.name(), campos, tipo))
                out[-1]["ref"] = out[-1]["ref"] or str(f.id())
        return out

    @staticmethod
    def _origem(origem):
        """'oficial', 'carta' ou 'outra' -> 1, 2 ou 3; None se não disser."""
        return ORIGENS.get(origem)

    def _wfs(self, url, nome):
        """Abre uma camada de um WFS (IBGE, FUNAI, ICMBio, INDE) no projeto, só na caixa da área."""
        x0, y0, x1, y1 = self._caixa()
        c = QgsVectorLayer(f"pagingEnabled='true' restrictToRequestBBOX='1' srsname='EPSG:4674' typename='{nome}' url='{url}'", nome.split(":")[-1], "WFS")
        if not c.isValid():
            raise RuntimeError(f"O serviço não abriu {nome}: {c.error().summary()[:200]}")
        QgsProject.instance().addMapLayer(c)
        return c

    # ============================================================= regras
    def _erros_de_atributo(self, cam, at):
        """[(campo, texto, 'erro' ou 'incomum')] pelos domínios e pelas regras oficiais de atributação."""
        from qgis.core import QgsExpression, QgsExpressionContext, QgsExpressionContextUtils, QgsFeature, QgsField, QgsFields, NULL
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
            if a["obrigatorio"] and (v is None or v == 9999 or v == ""):
                out.append((a["nome"], f"{a['nome']} sem preencher", "erro"))
            elif v is not None and a.get("valores") and str(inteiro(v)) not in a["valores"]:
                out.append((a["nome"], f"{a['nome']} = {v} não existe no domínio", "erro"))
            elif v is not None and a["tipo"].startswith("varchar") and len(str(v)) > int(re.search(r"\d+", a["tipo"])[0]):
                out.append((a["nome"], f"{a['nome']} não cabe no campo ({a['tipo']})", "erro"))
            else:
                continue
            ruins.add(a["nome"])
        ctx.setFeature(f)
        for r, e in rs:
            if r["atributo"] not in ruins and "tipo" not in ruins and e.evaluate(ctx):
                out.append((r["atributo"], r["descricao"], "incomum" if r["tipo_estilo"] == "Atributo incomum" else "erro"))
                ruins.add(r["atributo"])
        return out

    # ============================================================ desenho
    def _fundo(self):
        """Rios, margens, vias, ferrovias e cercas, para desenhar por baixo."""
        cor = dict(H="H", M="D", R="R", F="F", C="O", B="A")
        return [("", cor[x], "l", [v["pts"]]) for x, d in self.H.items() for v in d.values()]

    def _traco(self, P, linhas, centro, lado, px, ox=0.0, oy=0.0):
        """linhas: [(pts, cor, largura, tracejado)]."""
        def T(p):
            return QPointF(ox + (p[0] - centro[0] + lado / 2) * px / lado, oy + (centro[1] + lado / 2 - p[1]) * px / lado)
        P.save()
        P.setClipRect(QRectF(ox, oy, px, px))
        for pts, cor, larg, trac in linhas:
            c = QPen(QColor("#000000"), larg + 2)
            for pen in (c, QPen(QColor(cor), larg, Qt.PenStyle.DashLine if trac else Qt.PenStyle.SolidLine)):
                P.setPen(pen)
                P.drawPolyline(QPolygonF([T(q) for q in pts]))
        P.restore()

    def _placa(self, P, p, texto, centro, lado, px, ox=0.0, oy=0.0, cor="#ffff00", bola=5):
        x, y = ox + (p[0] - centro[0] + lado / 2) * px / lado, oy + (centro[1] + lado / 2 - p[1]) * px / lado
        if not (ox <= x <= ox + px and oy <= y <= oy + px):
            return False
        if bola:
            P.setPen(QPen(QColor("black"), 1.5))
            P.setBrush(QColor(cor))
            P.drawEllipse(QPointF(x, y), bola, bola)
            P.setBrush(Qt.BrushStyle.NoBrush)
        if texto:
            P.setFont(QFont("Arial", 9, QFont.Weight.Bold))
            w = 6.6 * len(texto) + 8
            caixa_texto(P, min(max(ox, x + 7), ox + px - w), min(max(oy, y - 8), oy + px - 16), w, 16, texto, cor, 200)
        return True

    def _folha(self, casos, nome, pagina, traco, colunas=3, linhas=3, px=330, fontes=lambda i: []):
        """Folha de casos: à esquerda a imagem limpa, à direita com vetores. casos: [(título, centro, lado, dado)]; traco(dado) -> linhas de _traco()."""
        n = colunas * linhas
        lote = casos[(pagina - 1) * n:pagina * n]
        if not lote:
            return None, []
        tot = QImage(colunas * px * 2, math.ceil(len(lote) / colunas) * (px + 18), QImage.Format.Format_RGB32)
        tot.fill(QColor("black"))
        P, im, fundo = QPainter(tot), self._camada(self.est["imagem"]), self._fundo()
        P.setRenderHint(QPainter.RenderHint.Antialiasing)
        for i, (titulo, c, lado, dado) in enumerate(lote):
            ox, oy = (i % colunas) * px * 2, (i // colunas) * (px + 18) + 18
            q = self._render(c[0], c[1], lado, px, [im])
            P.drawImage(ox, oy, q)
            P.drawImage(ox + px, oy, q)
            self._desenha(P, fundo, c, lado, px, ox + px, oy, ids=False, grosso=1.2, seta=False)
            self._traco(P, traco(dado), c, lado, px, ox + px, oy)
            P.setFont(QFont("Arial", 9, QFont.Weight.Bold))
            caixa_texto(P, ox, oy - 18, px * 2, 18, f"{titulo}   quadro {lado:.0f} m", "#ffe600", 255)
            P.setPen(QPen(QColor("black"), 3))
            P.drawRect(QRectF(ox, oy, px * 2, px))
        P.end()
        arq = self._arq(f"{nome}_{pagina}.jpg")
        tot.save(arq, "JPG", 88)
        return arq, lote

    @staticmethod
    def _quadro(pts, minimo=300.0, maximo=6000.0):
        xs, ys = [q[0] for q in pts], [q[1] for q in pts]
        return ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2), min(maximo, max(minimo, 1.15 * max(max(xs) - min(xs), max(ys) - min(ys))))

    def _vista(self, janela, centro, lado, vetor, px, traco, placas):
        """Desenho comum de ver(): fundo, linhas de limite e placas [(ponto, texto, cor)]."""
        if janela:
            j = self.janelas()
            if janela not in j["centros"]:
                return dict(erro=f"Janela {janela} não existe.", janelas=list(j["centros"]))
            centro, lado = j["centros"][janela], j["lado_m"] * 1.05
        elif not centro:
            b = self._area().boundingBox()
            centro, lado = (b.center().x(), b.center().y()), lado or max(b.width(), b.height()) * 1.04
        lado = lado or 600.0
        im = self._render(centro[0], centro[1], lado, px, [self._camada(self.est["imagem"])])
        nome = f"vista_{janela or f'{centro[0]:.0f}_{centro[1]:.0f}_{lado:.0f}'}" + ("" if vetor else "_limpa")
        vis = []
        if vetor:
            P = QPainter(im)
            P.setRenderHint(QPainter.RenderHint.Antialiasing)
            self._desenha(P, self._fundo(), centro, lado, px, ids=False, grosso=1.0, seta=False)
            self._traco(P, traco, centro, lado, px)
            vis = [t for p, t, cor in placas if self._placa(P, p, t, centro, lado, px, cor=cor)]
            P.end()
        arq, _ = self._tela(im, [], centro, lado, px, nome)
        return dict(arquivo=arq, vista=nome, centro=r1(centro), lado_m=round(lado), visiveis=vis[:40])
