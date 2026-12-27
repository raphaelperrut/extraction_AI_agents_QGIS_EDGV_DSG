# -*- coding: utf-8 -*-
"""O que o extrator e o revisor de edificação têm em comum: leitura do banco, área edificada, busca de telhados, fontes de nomes e desenho."""
import json
import math
import re
import unicodedata

import numpy as np
from qgis.core import QgsFeatureRequest, QgsGeometry, QgsPointXY, QgsProject, QgsRectangle
from qgis.PyQt.QtCore import QMetaType, QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QColor, QFont, QPen, QPolygonF

from . import geometria as G
from . import imagem as V
from .base import CORES, Tarefa, busca, limpo, matriz
from .geometria import partes_area, partes_linha, poligono, ponto

TIPO = dict(varchar=QMetaType.Type.QString, smallint=QMetaType.Type.Int, integer=QMetaType.Type.Int, real=QMetaType.Type.Double)
CAMADAS = {("E", "p"): "constr_edificacao_p", ("E", "a"): "constr_edificacao_a", ("D", "p"): "constr_deposito_p", ("D", "a"): "constr_deposito_a"}
DE_QUEM = {n: k for k, n in CAMADAS.items()}
RANK = dict(operador=0, oficial=1, carta=2, imagem=3, nao_oficial=4)  # prioridade nos atributos; a geometria vem sempre da imagem em uso
ORIGEM = dict(operador="operador", oficial="oficial", carta="carta antiga", imagem="imagem", nao_oficial="não oficial, só consulta")
PALAVRAS = (("nao_oficial", ("osm", "openstreetmap", "google", "overture", "microsoft", "wikimapia", "wikidata")), ("operador", ("operador",)),
            ("oficial", ("cnefe", "ibge", "inep", "cnes", "dnit", "ana", "aneel", "anp", "anatel", "prefeitura", "oficial")), ("carta", ("carta", "cartas", "bdgex")), ("imagem", ("imagem", "valor inicial")))
OSM_API = "https://api.openstreetmap.org/api/0.6/map.json"
OVERPASS = "https://overpass-api.de/api/interpreter"
QUADRO, MARGEM = 300.0, 45.0   # metros: a busca de telhados anda em quadros, com margem para o prédio da beirada


def dec(x, n=1):
    return f"{x:.{n}f}".replace(".", ",")


def r1(p):
    return (round(p[0], 1), round(p[1], 1))


def _simples(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def grande(c):
    """Primeira letra maiúscula e sem espaço sobrando, como pede a regra oficial do nome."""
    c = re.sub(r"\s+", " ", str(c or "")).strip()
    return c[:1].upper() + c[1:] or None


def titulo(c):
    """Nome que a fonte traz todo em maiúsculas, como o CNEFE, com iniciais maiúsculas. Palavra de até 3 letras fica como está: costuma ser sigla."""
    c = grande(c)
    if not c or not c.isupper():
        return c
    return grande(" ".join(p.lower() if p in ("DE", "DA", "DO", "DAS", "DOS", "E", "EM") else p.capitalize() if len(p) > 3 or p == "RUA" else p for p in c.split()))


class Comum(Tarefa):
    _ae = _agua = _vias = None

    @property
    def modelo(self):
        return self.modelos[self.est["modelo"]]

    def _atributos(self, cam):
        return self.modelo["camadas"][cam]["atributos"]

    def _dominio(self, cam, nome="tipo"):
        return next((a.get("valores", {}) for a in self._atributos(cam) if a["nome"] == nome), {})

    def _nome_tipo(self, classe, t):
        return self._dominio(CAMADAS[classe, "p"]).get(str(t), "vazio" if t is None else str(t))

    # ===================================================== área edificada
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

    def _camadas_edificada(self):
        n = self.est.get("area_edificada")
        return [self._camada(n)] if n else self._acha(self.par["area_edificada"])

    def _edificada(self):
        """Área edificada do banco, unida, em metros. Vazia se não há."""
        if self._ae is None:
            self._ae = G.une([g.makeValid() for g in self._geoms(self._camadas_edificada(), 50)])
            self._ae_m = QgsGeometry.createGeometryEngine(self._ae.constGet()) if not self._ae.isEmpty() else None
            if self._ae_m:
                self._ae_m.prepareGeometry()
        return self._ae

    def _na_edificada(self, g):
        """A edificação está na área edificada? Polígono: quando mais da metade dele está."""
        u = self._edificada()
        if u.isEmpty():
            return False
        if g.type().value == 2:
            g = g if g.isGeosValid() else g.makeValid()
            return g.intersection(u).area() > .5 * g.area()
        c = g if g.type().value == 0 else g.pointOnSurface()
        return self._ae_m.contains(c.constGet()) or self._ae_m.intersects(c.constGet())

    def _hidro(self):
        if self._agua is None:
            self._agua = G.une([g.makeValid() for g in self._geoms(self._acha(self.par["agua"]))])
        return self._agua

    def _eixos(self):
        """Eixos de via, ferrovia e drenagem perto da área: [(letra, linha)] e índice."""
        if self._vias is None:
            self._vias = []
            for letra in "RFH":
                nomes = (self.est.get("camadas_limite") or {}).get(letra) or self.par["linhas"][letra]
                self._vias += [(letra, G.linha(p)) for g in self._geoms(self._acha(nomes), 50) for p in partes_linha(g)]
            self._ivias = G.indice([g for _, g in self._vias])
        return self._vias

    def _sobre_eixo(self, g, folga=1.0):
        """Letra da via, ferrovia ou rio cujo eixo passa por dentro da edificação, ou None."""
        self._eixos()
        n = g.buffer(-folga, 2)
        for i in self._ivias.intersects(g.boundingBox()):
            if not n.isEmpty() and self._vias[i][1].intersection(n).length() > 2:
                return self._vias[i][0]
        return None

    def prerequisitos(self):
        """Consulta o que o fluxo da DSG manda extrair antes da edificação e o que está aberto no projeto."""
        c, a = self._camadas_edificada(), self._area()
        d = {nome: [x.name() for x in self._acha((self.est.get("camadas_limite") or {}).get(l) or self.par["linhas"][l])] for nome, l in (("vias", "R"), ("ferrovia", "F"), ("hidrografia", "H"))}
        u = self._edificada().intersection(a)
        return dict(area_edificada=[x.name() for x in c], poligonos_na_area=sum(1 for _ in self._geoms(c)), edificada_km2=round(u.area() / 1e6, 2), fora_km2=round(a.difference(u).area() / 1e6 if not u.isEmpty() else a.area() / 1e6, 2), **d,
                    faltam=[k for k, v in dict(d, area_edificada=c).items() if not v])

    # ==================================================== leitura do banco
    def _le(self, cam, c):
        """Feições de uma camada na área: [dict(cam, classe, forma, fid, uid, g, pts, partes, furos, at)]. g em metros."""
        classe, forma = DE_QUEM[cam]
        t, campos, out = self._tr(c.crs(), self.est["crs"]), c.fields().names(), []
        for f in c.getFeatures():
            if not f.hasGeometry() or f.geometry().isEmpty():
                out.append(dict(cam=cam, classe=classe, forma=forma, fid=f.id(), g=None))
                continue
            g = QgsGeometry(f.geometry())
            bruto = g.boundingBox()
            g.transform(t)
            if not g.intersects(self._area()):
                continue
            if forma == "a":
                p = partes_area(g)
                m = max(p, key=lambda a: poligono([a[0]]).area())
                pts, furos = [list(q) for q in m[0][:-1]], len(m) - 1
            else:
                p = g.asMultiPoint() if g.isMultipart() else [g.asPoint()]
                pts, furos = [[p[0].x(), p[0].y()]], 0
            at = {a["nome"]: limpo(f[a["nome"]]) for a in self._atributos(cam) if a["nome"] in campos}
            if "observacao" in campos:
                at["observacao"] = limpo(f["observacao"])
            out.append(dict(cam=cam, classe=classe, forma=forma, fid=f.id(), uid=str(limpo(f["id"]) or "") if "id" in campos else "", g=g, pts=pts, partes=len(p), furos=furos, at=at, bruto=bruto))
        return out

    def _na_camada(self, pts, crs):
        """Pontos UTM no sistema da camada, com as duas coordenadas na mesma unidade (graus viram 'metros' iguais nos dois eixos)."""
        t = self._tr(self.est["crs"], crs)
        k = 111320.0 if t.destinationCrs().isGeographic() else 1.0
        return [(q.x() * k, q.y() * k) for q in (t.transform(QgsPointXY(*p)) for p in pts)], k, t

    def _reto(self, pts, crs):
        """Contorno em esquadro no sistema da camada de destino, que é onde o DSGTools mede os ângulos. Devolve em UTM."""
        q, k, t = self._na_camada(pts, crs)
        r = self._tr(crs, self.est["crs"])
        return [[v.x(), v.y()] for v in (r.transform(QgsPointXY(x / k, y / k)) for x, y in G.esquadro(q, self.par["lado_min_m"]["valor"]))]

    def _desvio(self, pts, crs):
        return 0.0 if G.redondo(pts) else G.desvio(self._na_camada(pts, crs)[0])

    # ================================================== busca de telhados
    def _sombra(self):
        """Lado da sombra nesta imagem, medido uma vez em até seis quadros da área."""
        s = self.est.get("sombra")
        if not s or s["imagem"] != self.est["imagem"]:
            im, b, m = self._camada(self.est["imagem"]), self._area().boundingBox(), []
            n = 0
            for i, j in ((.5, .5), (.2, .8), (.8, .8), (.2, .2), (.8, .2), (.5, .15)):
                c = (b.xMinimum() + i * b.width(), b.yMinimum() + j * b.height())
                if self._dentro(c) and n < 6:
                    n += 1
                    m.append(matriz(self._render(c[0], c[1], QUADRO, int(QUADRO / V.MPP), [im])))
            v, d = V.rumo_da_sombra(m) if m else ((0, 0), 1.0)
            self.est["sombra"] = s = dict(imagem=self.est["imagem"], vetor=v, destaque=round(d, 2))
            self._grava_estado()
        return s["vetor"] if s["destaque"] >= 1.12 else None

    def _telhados(self, dentro=False, quadros=None, nota=None):
        """Telhados que a imagem sugere, já sem os que caem em via, água ou, se dentro=False, na área edificada."""
        im, b, area = self._camada(self.est["imagem"]), self._area().boundingBox(), self._area()
        fora = area if dentro or self._edificada().isEmpty() else area.difference(self._edificada())
        motor = QgsGeometry.createGeometryEngine(fora.constGet())
        motor.prepareGeometry()
        som, out, lado = self._sombra(), [], QUADRO + 2 * MARGEM
        px = int(round(lado / V.MPP))
        if quadros is None:
            quadros = [(b.xMinimum() + (i + .5) * QUADRO, b.yMinimum() + (j + .5) * QUADRO) for j in range(math.ceil(b.height() / QUADRO)) for i in range(math.ceil(b.width() / QUADRO))]
        for x, y in quadros:
            q = QgsGeometry.fromRect(QgsRectangle(x - QUADRO / 2, y - QUADRO / 2, x + QUADRO / 2, y + QUADRO / 2))
            if not motor.intersects(q.constGet()):
                continue
            m = matriz(self._render(x, y, lado, px, [im]))
            l = V.telhados(m, (x - lado / 2, lado / px, 0, y + lado / 2, 0, -lado / px), self.par["telhado_min_m2"]["valor"], 30000.0, som)
            for r in l:
                c = r["cantos"].mean(0)
                g = ponto(c)  # em variável: constGet() de um valor temporário aponta para memória já liberada
                if r["nota"] >= (nota or self.par["nota_min"]["valor"]) and max(abs(c - (x, y))) <= QUADRO / 2 and motor.intersects(g.constGet()):
                    out.append(r)
        out = self._funde(out)
        agua = self._hidro()
        return [r for r in out if not self._sobre_eixo(r["g"]) and (agua.isEmpty() or not agua.intersects(r["g"]))]

    def _funde(self, l):
        """Une as duas águas do mesmo telhado: vizinhas que juntas fecham um retângulo."""
        for r in l:
            r["g"] = poligono([r["cantos"].tolist()])
        perto, mudou = self.par["mesmo_predio_m"]["valor"], True
        while mudou:
            mudou, ind, morto = False, G.indice([r["g"] for r in l]), set()
            for i, a in enumerate(l):
                if i in morto:
                    continue
                for j in ind.intersects(a["g"].boundingBox().buffered(perto)):
                    b = l[j]
                    if j <= i or j in morto or i in morto or a["g"].distance(b["g"]) > perto:
                        continue
                    q, L, w, _ = V.retangulo(np.vstack([a["cantos"], b["cantos"]]))
                    if (a["g"].area() + b["g"].area()) / (L * w) > .87 and L < 80:
                        l[i] = a = dict(a, cantos=q, comp=L, larg=w, m2=a["m2"] + b["m2"], nota=max(a["nota"], b["nota"]), g=poligono([q.tolist()]), anel=None)
                        morto.add(j)
                        mudou = True
            l = [r for i, r in enumerate(l) if i not in morto]
        return l

    # ================================================== fontes de nome e tipo
    def _origem(self, fonte):
        """Classe de uma fonte: operador, oficial, carta, imagem ou nao_oficial. None se não dá para saber."""
        o = (self.est.get("origens") or {}).get(fonte)
        if o:
            return o
        t = _simples(fonte)
        return next((o for o, ps in PALAVRAS for p in ps if re.search(rf"\b{p}\b", t)), None)

    def _le_fonte(self, camada, rotulo, origem, campo_tipo, campo_nome, mapa):
        """Lê uma camada de pontos ou polígonos aberta no projeto. Devolve (rótulo, pontos) ou (None, erro)."""
        if camada is None:
            return None, dict(erro="Diga a camada, aberta no projeto. Ordem: dado oficial (CNEFE do IBGE, INEP, CNES...), depois carta antiga do Exército, depois os outros. "
                                   "O OpenStreetMap só tira dúvida: consultar_osm(duvida=...).")
        c = self._camada(camada)
        rot, nomes = rotulo or c.name(), {x.upper() for x in c.fields().names()}
        origem = origem or ("oficial" if "COD_ESPECIE" in nomes else self._origem(rot))
        if origem not in ("oficial", "carta", "nao_oficial"):
            return None, dict(erro=f'Diga a origem de {rot}: origem="oficial" (IBGE, INEP, CNES, prefeitura...), "carta" (carta antiga do Exército) ou "nao_oficial" (Google Buildings, OSM...).')
        if origem == "carta" and not campo_tipo and "TIPO" in nomes and not mapa:  # carta já na EDGV Topo
            campo_tipo, campo_nome = "tipo", campo_nome or ("nome" if "NOME" in nomes else None)
        self.est.setdefault("origens", {})[rot] = origem
        l = self._da_camada(camada, rot, campo_tipo, campo_nome, mapa)
        return rot, [dict(x, origem=origem) for x in l if x["tipo"] or x["nome"]]

    def _pode_osm(self, duvida):
        """O OpenStreetMap é o último recurso: depois das outras fontes, e com uma dúvida escrita."""
        if not str(duvida or "").strip():
            return dict(erro="Diga a dúvida que o OpenStreetMap vai tirar. Ele não é insumo: por causa da licença (ODbL), não se copia geometria dele.")
        if not self.est["fontes_lidas"] and not self.est.get("sem_oficial"):
            return dict(erro='Leia antes as fontes oficiais e as cartas antigas, com a camada aberta no projeto. Se o operador disser que não há, use sem_fonte_oficial("motivo").')

    def sem_fonte_oficial(self, motivo):
        """Registra, dito pelo operador, que não há dado oficial nem carta antiga para esta área."""
        if not str(motivo or "").strip():
            return dict(erro="Diga o motivo.")
        self.est["sem_oficial"] = motivo
        self._guardar("sem_fonte_oficial", motivo=motivo)
        return dict(sem_fonte_oficial=motivo)

    def _osm(self):
        """Consulta ao OpenStreetMap: só um ponto de referência por lugar, com nome e tipo. O contorno não sai daqui; o revisor o usa apenas para acusar cópia (_osm_contornos)."""
        b = self._area().boundingBox()
        r = self._tr(self.est["crs"], "EPSG:4326").transformBoundingBox(b)
        try:
            d = json.loads(busca(f"{OSM_API}?bbox={r.xMinimum():.6f},{r.yMinimum():.6f},{r.xMaximum():.6f},{r.yMaximum():.6f}"))["elements"]
        except (RuntimeError, ValueError, KeyError):  # área com mais de 50 mil nós: só o Overpass aceita
            from urllib.parse import quote
            k = "|".join(sorted({x[0] for x in self.par["osm"]}))
            q = f'[out:json][timeout:60];nwr({r.yMinimum():.6f},{r.xMinimum():.6f},{r.yMaximum():.6f},{r.xMaximum():.6f})[~"^({k})$"~"."];(._;>;);out body;'
            d = json.loads(busca(f"{OVERPASS}?data={quote(q)}"))["elements"]
        nos = {e["id"]: (e["lon"], e["lat"]) for e in d if e["type"] == "node"}
        vias = {e["id"]: e for e in d if e["type"] == "way"}
        t, out = self._tr("EPSG:4326", self.est["crs"]), []
        self._osm_contornos = [[(q.x(), q.y()) for q in (t.transform(QgsPointXY(*nos[n])) for n in v["nodes"])] for v in vias.values() if (v.get("tags") or {}).get("building") and len(v["nodes"]) > 3 and all(n in nos for n in v["nodes"])]
        for e in d:
            tg = e.get("tags") or {}
            m = next((x for x in self.par["osm"] if tg.get(x[0]) == x[1]), None)
            if not m:
                continue
            if e["type"] == "node":
                pts = [nos[e["id"]]]
            else:
                ns = e.get("nodes") or [n for z in e.get("members", []) if z["type"] == "way" and z.get("role") != "inner" for n in vias.get(z["ref"], {}).get("nodes", [])]
                pts = [nos[n] for n in ns if n in nos]
            if not pts:
                continue
            pts = [(q.x(), q.y()) for q in (t.transform(QgsPointXY(*p)) for p in pts)]
            c = ((min(p[0] for p in pts) + max(p[0] for p in pts)) / 2, (min(p[1] for p in pts) + max(p[1] for p in pts)) / 2)
            if not self._dentro(c):
                continue
            tipo, nome, rua, num = m[3], grande(tg.get("name")), tg.get("addr:street"), tg.get("addr:housenumber")
            niveis = re.findall(r"\d", tg.get("isced:level", ""))
            if m[1] == "school" and niveis:
                tipo = 518 if {"1", "2"} & set(niveis) else 519 if "3" in niveis else 516
            if tg.get("emergency") == "yes" and re.search(r"\bUPA\b|pronto atendimento", str(nome), re.I):
                tipo = 2027
            if m[1] == "place_of_worship":
                tipo = {"christian": 601, "muslim": 606, "jewish": 607}.get(tg.get("religion"), 602)
            if tipo == 518 and nome and re.search(r"\bEMEI\b|\bCEI\b|creche", nome, re.I):
                tipo = 516
            out.append(dict(p=list(c), nome=nome, tipo=tipo, classe=m[2], fonte="OSM", origem="nao_oficial", ref=f"{e['type']} {e['id']}", endereco=", ".join(x for x in (rua, num) if x) or None, m2=None,
                            texto="; ".join(f"{k}={v}" for k, v in tg.items() if k in {x[0] for x in self.par["osm"]} | {"abandoned", "disused", "isced:level", "religion", "operator", "ref:INEP", "ref:CNES"})))
        vistos, fica = set(), []
        for x in sorted(out, key=lambda x: (x["nome"] is None, x["ref"])):  # escola mapeada no terreno e no prédio
            k = (x["nome"], x["tipo"]) if x["nome"] else (x["ref"],)
            if k not in vistos:
                vistos.add(k)
                fica.append(x)
        return fica

    def _da_camada(self, camada, rotulo, campo_tipo=None, campo_nome=None, mapa=None):
        """Pontos de uma camada do projeto: CNEFE do IBGE (campos reconhecidos sozinhos), INEP, CNES, carta antiga, cadastro da prefeitura."""
        c = self._camada(camada)
        n = {x.upper(): x for x in c.fields().names()}
        if "COD_ESPECIE" in n and not mapa:
            campo_tipo, campo_nome, mapa = n["COD_ESPECIE"], n.get("DSC_ESTABELECIMENTO"), self.par["cnefe"]
        t, out = self._tr(c.crs(), self.est["crs"]), []
        for f in c.getFeatures():
            if not f.hasGeometry():
                continue
            g = QgsGeometry(f.geometry())
            g.transform(t)
            q = (g if g.type().value == 0 and not g.isMultipart() else g.centroid()).asPoint()
            if not self._dentro((q.x(), q.y())):
                continue
            rua = " ".join(str(z) for a in ("NOM_TIPO_SEGLOGR", "NOM_TITULO_SEGLOGR", "NOM_SEGLOGR") if a in n and (z := limpo(f[n[a]])))
            num = str(limpo(f[n["NUM_ENDERECO"]]) or "").split(".")[0] if "NUM_ENDERECO" in n else ""
            v = str(limpo(f[campo_tipo])).split(".")[0] if campo_tipo else None
            tipo = (mapa or {}).get(v, (mapa or {}).get(int(v)) if v and v.isdigit() else None) if mapa else int(v) if v and v.isdigit() else None
            if mapa and tipo is None:
                continue
            out.append(dict(p=[q.x(), q.y()], nome=titulo(limpo(f[campo_nome])) if campo_nome else None, tipo=tipo, classe="E", fonte=rotulo, ref=f"{c.name()} {f.id()}", endereco=(titulo(rua) + (f", {num}" if num not in ("", "0") else "")) if rua else None, m2=None, texto=f"{campo_tipo}={v}" if campo_tipo else ""))
        return out

    # =============================================================== regras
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
        out, f = [], QgsFeature(fs)
        for i, n in enumerate(fs.names()):
            f.setAttribute(i, NULL if at.get(n) is None else at[n])
        ruins = set()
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

    # =============================================================== desenho
    def _pinta(self, P, itens, centro, lado, px, ox=0.0, oy=0.0, ids=True, grosso=2.0):
        """itens: [(rótulo, cor, 'p' ou 'a', pontos)]. Devolve os rótulos visíveis."""
        k, vis, rot = px / lado, [], []

        def T(p):
            return QPointF(ox + (p[0] - centro[0] + lado / 2) * k, oy + (centro[1] + lado / 2 - p[1]) * k)
        P.save()
        P.setClipRect(QRectF(ox, oy, px, px))
        P.setBrush(Qt.BrushStyle.NoBrush)
        for nome, cor, forma, pts in itens:
            c = (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
            if abs(c[0] - centro[0]) > lado / 2 or abs(c[1] - centro[1]) > lado / 2:
                continue
            P.setPen(QPen(QColor(CORES.get(cor, cor)), grosso))
            if forma == "a":
                P.drawPolygon(QPolygonF([T(p) for p in pts]))
                q = T(max(pts, key=lambda p: p[0] + p[1]))
            else:
                q = T(c)
                P.drawEllipse(q, 5, 5)
            vis.append(nome)
            rot.append((nome, q, cor))
        if ids:
            P.setFont(QFont("Arial", 8, QFont.Weight.Bold))
            for nome, q, cor in rot:
                w = 7 * len(str(nome)) + 4
                P.fillRect(QRectF(q.x() + 5, q.y() - 13, w, 13), QColor(0, 0, 0, 170))
                P.setPen(QColor(CORES.get(cor, cor)))
                P.drawText(QRectF(q.x() + 5, q.y() - 13, w, 13), int(Qt.AlignmentFlag.AlignCenter), str(nome))
        P.restore()
        return vis

    def _fundo(self):
        """Vias, ferrovia, água e contorno da área edificada, para _desenha()."""
        l = [("", x, "l", [[(q.x(), q.y()) for q in g.asPolyline()]]) for x, g in self._eixos()]
        return l + [("", "A", "l", [a for p in partes_area(self._edificada()) for a in p])]
