# -*- coding: utf-8 -*-
"""O que o executor e o revisor de interseção têm em comum: leitura do banco, cruzamentos, medidas na imagem, fontes externas, regras e desenho."""
import json
import math
import os
import re

from qgis.core import QgsFeatureRequest, QgsGeometry, QgsPointXY, QgsProject, QgsRectangle
from qgis.PyQt.QtCore import QMetaType, QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QColor, QFont, QImage, QPainter, QPen

from . import imagem as V
from .base import Tarefa, busca, caixa_texto, limpo, matriz
from .geometria import comprimento, emenda, indice, linha, onde, partes_linha, ponto, ponto_em, une

TIPO = dict(varchar=QMetaType.Type.QString, smallint=QMetaType.Type.Int, integer=QMetaType.Type.Int, real=QMetaType.Type.Double)
OSM_API = "https://api.openstreetmap.org/api/0.6/map.json"  # só para consultar_osm()
CONSULTAS_OSM = 10
OSM = re.compile(r"openstreetmap|geofabrik|overpass|(?<![a-z])osm(?![a-z])", re.I)
CLASSES = {"oficial": (1, "DNIT, IBGE, ANA e outros órgãos"), "carta_antiga": (2, "carta antiga do Exército"), "nao_oficial": (3, "cadastro de terceiros, levantamento sem órgão")}  # prioridade dos atributos
VIA, FER, HID, ELE, NIV = "infra_via_deslocamento_l", "infra_ferrovia_l", "elemnat_trecho_drenagem_l", "infra_elemento_viario_l", "aux_passagem_nivel_p"
CAM_DE = dict(R=VIA, F=FER, H=HID)
PONTES, VAUS, BUEIRO, NIVEL = (201, 202, 203, 204, 205), (401, 402), 501, 0      # 0: passagem em nível, que não tem código na EDGV Topo
NOSSAS = PONTES + VAUS + (601, 602)                                              # o que esta subfase grava na via; o túnel (101) só quando passa sob a água
PASSA_AGUA = (101, 102, 301, 302) + NOSSAS                                       # obra que já resolve o cruzamento com a água, de qualquer subfase
DESNIVEL = (101, 102, 301, 302) + PONTES                                         # via ou ferrovia que não está no chão
NOMES = {101: "túnel sob a água", 201: "ponte móvel", 202: "ponte pênsil", 203: "ponte fixa", 204: "ponte estaiada", 205: "ponte flutuante", 401: "vau natural", 402: "vau construído",
         501: "bueiro ou galeria", 601: "via sobre barragem", 602: "via sobre dique", 0: "passagem em nível"}
BARRAGENS = (601, 602)


def familia(t):
    return "ponte" if t in PONTES else "vau" if t in VAUS else {BUEIRO: "bueiro", NIVEL: "nivel", 101: "tunel"}.get(t, "barragem")


def dec(x, n=1):
    return f"{x:.{n}f}".replace(".", ",")


def r1(p):
    return [round(p[0], 1), round(p[1], 1)]


def inteiro(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def grande(c):
    """Primeira letra maiúscula e sem espaço sobrando, como pede a regra oficial do nome."""
    c = re.sub(r"\s+", " ", str(c or "")).strip()
    return c[:1].upper() + c[1:] or None


class Comum(Tarefa):
    L = _massa = None

    @property
    def modelo(self):
        return self.modelos[self.est["modelo"]]

    def _atributos(self, cam):
        return self.modelo["camadas"][cam]["atributos"]

    def _v(self, nome):
        return self.par[nome]["valor"]

    # ==================================================== leitura do banco
    def _id_camada(self, nome):
        """Camada escolhida em definir(), ou a do projeto com o nome da EDGV."""
        i = self.est["camadas"].get(nome)
        c = QgsProject.instance().mapLayer(i) if i else None
        if c is None:
            c = next((x for x in QgsProject.instance().mapLayersByName(nome) if x.isValid()), None)
        return c

    def _le(self, cam, folga=60.0):
        """Linhas de uma camada perto da área: {código: dict(k, cam, fid, uid, pts, partes, at, g)}, em metros."""
        c, out = self._id_camada(cam), {}
        if c is None:
            return out
        letra = {VIA: "R", FER: "F", HID: "H", ELE: "L"}[cam]
        a = self._area().buffer(folga, 4)
        t, campos = self._tr(c.crs(), self.est["crs"]), c.fields().names()
        r = self._tr(self.est["crs"], c.crs()).transformBoundingBox(a.boundingBox())
        for f in c.getFeatures(QgsFeatureRequest().setFilterRect(r)):
            g = QgsGeometry(f.geometry())
            g.transform(t)
            if g.isEmpty() or not g.intersects(a):
                continue
            p = partes_linha(g)
            if not p:
                continue
            for a0, b0 in zip([z for q in partes_linha(f.geometry()) for z in q], [z for q in p for z in q]):
                self.orig[tuple(b0)] = a0  # coordenada original, para regravar cada vértice sem perda
            u = p[0] if len(p) == 1 else emenda(p, .05) or max(p, key=comprimento)
            out[f"{letra}{f.id()}"] = dict(k=f"{letra}{f.id()}", cam=cam, fid=f.id(), uid=str(limpo(f["id"]) or "") if "id" in campos else "", pts=[tuple(q) for q in u], partes=len(p), g=linha(u),
                                           at={n: limpo(f[n]) for n in campos if n != "fid"})
        return out

    def _sem_geometria(self, cam):
        c = self._id_camada(cam)
        return [f.id() for f in c.getFeatures() if not f.hasGeometry() or f.geometry().isEmpty()] if c else []

    def _pontos_nivel(self):
        c, out = self._id_camada(NIV), []
        if c is None:
            return out
        t = self._tr(c.crs(), self.est["crs"])
        for f in c.getFeatures():
            if f.hasGeometry() and not f.geometry().isEmpty():
                g = QgsGeometry(f.geometry())
                g.transform(t)
                q = g.asMultiPoint()[0] if g.isMultipart() else g.asPoint()
                if self._dentro((q.x(), q.y())) or self._borda((q.x(), q.y())) < 1:
                    out.append(dict(k=f"N{f.id()}", cam=NIV, fid=f.id(), uid=str(limpo(f["id"]) or ""), p=(q.x(), q.y()), at=dict(nome=limpo(f["nome"]), observacao=limpo(f["observacao"]))))
        return out

    def _ler(self):
        """Relê vias, ferrovias, drenagem e massa d'água."""
        self.orig = {}
        self.L = {x: self._le(c) for x, c in CAM_DE.items()}
        self.I = {}
        for x, d in self.L.items():
            ks = list(d)
            self.I[x] = (ks, indice([d[k]["g"] for k in ks]))
        c = self._id_camada(self.par["camadas"]["agua"])
        gs = []
        if c is not None:
            a = self._area().buffer(60, 4)
            t, r = self._tr(c.crs(), self.est["crs"]), self._tr(self.est["crs"], c.crs()).transformBoundingBox(a.boundingBox())
            for f in c.getFeatures(QgsFeatureRequest().setFilterRect(r)):
                g = QgsGeometry(f.geometry())
                g.transform(t)
                gs.append(g if g.isGeosValid() else g.makeValid())
        self._massa = une(gs)

    def _perto(self, letra, g, d=0.0):
        """Linhas de uma classe a até d metros da geometria."""
        ks, ind = self.I[letra]
        return [self.L[letra][ks[i]] for i in ind.intersects(g.boundingBox().buffered(d + .01)) if self.L[letra][ks[i]]["g"].distance(g) <= d]

    def prerequisitos(self):
        """O que o fluxo da DSG manda extrair antes da interseção e o que está aberto."""
        d = {n: (c.name() if (c := self._id_camada(self.par["camadas"][n])) else None) for n in ("via", "ferrovia", "drenagem", "agua")}
        return dict(d, faltam=[k for k, v in d.items() if not v])

    # ============================================================== obras
    def _obras_do_banco(self):
        """Obras desta subfase que já estão no banco: [dict(tipo, m, linha, at, db)].

        db diz em que feições a obra está: via (trechos de via ou ferrovia), ele (infra_elemento_viario_l), hid (drenagem em galeria), niv (passagem em nível).
        """
        out = []
        for m in "RF":
            soltos = [v for v in self.L[m].values() if (e := inteiro(v["at"].get("tipo_elemento_viario"))) in NOSSAS or e == 101 and self._na_agua(v["g"])]
            while soltos:
                g = [soltos.pop(0)]
                cresceu = True
                while cresceu:  # a mesma ponte em dois trechos seguidos, divididos num nó
                    cresceu = False
                    for v in soltos:
                        if any(v["at"].get("tipo_elemento_viario") == w["at"].get("tipo_elemento_viario") and v["at"].get("nome_elemento_viario") == w["at"].get("nome_elemento_viario")
                               and min(math.dist(a, b) for a in (v["pts"][0], v["pts"][-1]) for b in (w["pts"][0], w["pts"][-1])) < .05 for w in g) and emenda([w["pts"] for w in g] + [v["pts"]], .05):
                            g.append(v)
                            soltos.remove(v)
                            cresceu = True
                            break
                a = g[0]["at"]
                out.append(dict(tipo=inteiro(a["tipo_elemento_viario"]), m=m, linha=emenda([v["pts"] for v in g], .05), db=dict(via=[v["k"] for v in g]),
                                at=dict(nome=a.get("nome_elemento_viario"), material=inteiro(a.get("material_construcao_elemento_viario")), posicao_pista=inteiro(a.get("posicao_pista_elemento_viario")),
                                        situacao_fisica=inteiro(a.get("situacao_fisica")), nr_pistas=a.get("nr_pistas"), nr_faixas=a.get("nr_faixas"))))
        self.E = self._le(ELE)
        for v in self.E.values():
            t, a = inteiro(v["at"].get("tipo")), v["at"]
            if t not in NOSSAS + (BUEIRO,) and not (t == 101 and self._na_agua(v["g"])):
                continue
            par = next((o for o in out if o["tipo"] == t and "ele" not in o["db"] and t != BUEIRO and self._comum(v["pts"], o["linha"]) > .7), None)
            if par:
                par["db"]["ele"] = v["k"]
                continue
            out.append(dict(tipo=t, m=None if t == BUEIRO else "F" if inteiro(a.get("modal_uso")) == 5 else "R", linha=v["pts"], db=dict(ele=v["k"]),
                            at=dict(nome=a.get("nome"), material=inteiro(a.get("material_construcao")), posicao_pista=inteiro(a.get("posicao_pista")), situacao_fisica=inteiro(a.get("situacao_fisica")),
                                    nr_pistas=a.get("nr_pistas"), nr_faixas=a.get("nr_faixas"))))
        for v in self.L["H"].values():
            if inteiro(v["at"].get("em_galeria_bueiro")) != 1:
                continue
            par = [o for o in out if o["tipo"] == BUEIRO and self._comum(v["pts"], o["linha"]) > .5]
            if par:
                par[0]["db"].setdefault("hid", []).append(v["k"])
            else:
                out.append(dict(tipo=BUEIRO, m=None, linha=v["pts"], db=dict(hid=[v["k"]]), at=dict(nome=None, material=0, posicao_pista=97, situacao_fisica=3, nr_pistas="0", nr_faixas="0")))
        for n in self._pontos_nivel():
            out.append(dict(tipo=NIVEL, m="R", linha=[n["p"]], db=dict(niv=n["k"]), at=dict(nome=n["at"]["nome"])))
        a = self._area()
        return [o for o in out if (linha(o["linha"]) if len(o["linha"]) > 1 else ponto(o["linha"][0])).distance(a) < .5]

    def _na_agua(self, g):
        return bool(self._perto("H", g, .1)) or not self._massa.isEmpty() and self._massa.distance(g) < .1

    @staticmethod
    def _comum(p, q, folga=.5):
        """Parte da linha p que corre em cima da linha q, de 0 a 1."""
        if len(p) < 2 or len(q) < 2:
            return 0.0
        return linha(p).intersection(linha(q).buffer(folga, 4)).length() / max(comprimento(p), .01)

    def _cobre(self, o, x):
        """A obra resolve este cruzamento?"""
        if (o["tipo"] == NIVEL) != (x["t"] == "N"):
            return False
        g = linha(o["linha"]) if len(o["linha"]) > 1 else ponto(o["linha"][0])
        if o["tipo"] == NIVEL:
            return g.distance(ponto(x["p"])) < 2
        if o["tipo"] != BUEIRO and o["m"] != x["m"]:
            return False
        if x["agua"] and o["tipo"] != BUEIRO:
            n, sobre = comprimento(x["agua"]), linha(x["agua"]).intersection(g.buffer(.5, 4)).length()
            return sobre > .5 * n or self._em_aterro(g, n, sobre)
        if x["agua"]:
            return g.distance(linha(x["agua"])) < 1
        return g.distance(ponto(x["p"])) < 1

    def _em_aterro(self, g, n, sobre=None):
        """Ponte que cobre só o vão sobre o eixo do rio, numa travessia longa: o resto da via é aterro dentro d'água."""
        return n > self._v("travessia_longa_m") and (sobre is None or sobre >= self._v("ponte_min_m")) and bool(self._perto("H", g, 2.0))

    # ======================================================== cruzamentos
    def _grupos(self, pts, tol):
        """Agrupa pontos vizinhos: [(centro, [dados])]."""
        g = []
        for p, x in pts:
            for h in g:
                if math.dist(h[0], p) < tol:
                    h[1].append(x)
                    break
            else:
                g.append((p, [x]))
        return g

    @staticmethod
    def _bracos(l, p):
        """Quantos lados a linha tem a partir do ponto, somando as linhas do grupo: 2 é passar, 1 é terminar ali."""
        n = 0
        for x in l:
            s, L = onde(x["pts"], p)[0], comprimento(x["pts"])
            n += (s > 1) + (L - s > 1)
        return n

    def _acha_cruzamentos(self):
        """Todos os lugares em que via ou ferrovia cruza água (drenagem ou massa d'água) e em que via cruza ferrovia.

        [dict(t 'A' água ou 'N' nível, m 'R' ou 'F', p, vias [códigos], hs [códigos], agua [linha dentro da massa d'água] ou None, aviso)]
        """
        tol, out = self._v("mesmo_cruzamento_m"), []
        for m in "RF":
            pts, mol = [], []
            for v in self.L[m].values():
                for h in self._perto("H", v["g"]):
                    x = v["g"].intersection(h["g"])
                    for q in (x.asGeometryCollection() if x.isMultipart() else [x]):
                        if q.type().value == 0:
                            z = q.asPoint()
                            pts.append(((z.x(), z.y()), (v, h, False)))
                        elif q.length() > .05:
                            z = q.interpolate(q.length() / 2).asPoint()
                            pts.append(((z.x(), z.y()), (v, h, True)))
                if not self._massa.isEmpty() and v["g"].intersects(self._massa):
                    mol += partes_linha(v["g"].intersection(self._massa))
            gr = [dict(p=p, vias={v["k"]: v for v, _, _ in l}, hs={h["k"]: h for _, h, _ in l}, junto=any(j for _, _, j in l)) for p, l in self._grupos(pts, tol)]
            u = une([linha(p) for p in mol])
            pedacos = [p for p in partes_linha(u.mergeLines() if not u.isEmpty() else u) if comprimento(p) >= self._v("agua_min_m")]
            for a in pedacos:
                ga = linha(a)
                meio = ponto_em(a, comprimento(a) / 2)[0]
                nele = [x for x in gr if ga.distance(ponto(x["p"])) < tol]
                gr = [x for x in gr if not any(x is y for y in nele)]
                vs = [v["k"] for v in self._perto(m, ga, .05) if v["g"].intersection(ga.buffer(.1, 2)).length() > 1]
                out.append(dict(t="A", m=m, p=meio, vias=vs, hs=sorted({k for x in nele for k in x["hs"]}), agua=[list(q) for q in a], aviso=None))
            for x in gr:
                av = []
                if x["junto"]:
                    av.append("a via corre em cima do rio neste ponto")
                if self._bracos(x["hs"].values(), x["p"]) < 2:
                    av.append("a drenagem termina na via")
                if self._bracos(x["vias"].values(), x["p"]) < 2:
                    av.append("a via termina no rio")
                out.append(dict(t="A", m=m, p=x["p"], vias=sorted(x["vias"]), hs=sorted(x["hs"]), agua=None, aviso="; ".join(av) or None))
        pts = []
        for v in self.L["R"].values():
            for f in self._perto("F", v["g"]):
                x = v["g"].intersection(f["g"])
                for q in (x.asGeometryCollection() if x.isMultipart() else [x]):
                    z = q.asPoint() if q.type().value == 0 else q.interpolate(q.length() / 2).asPoint()
                    pts.append(((z.x(), z.y()), (v, f)))
        for p, l in self._grupos(pts, tol):
            out.append(dict(t="N", m="R", p=p, vias=sorted({v["k"] for v, _ in l}), hs=sorted({f["k"] for _, f in l}), agua=None, aviso=None))
        return [dict(x, p=list(x["p"])) for x in out if self._dentro(x["p"])]

    def _linhas_de(self, x):
        return [self.L[k[0]][k] for k in x["vias"] + x["hs"] if k in self.L[k[0]]]

    def _eixo(self, ks, m, p, alcance=250.0):
        """Linha contínua que passa pelo cruzamento, seguindo pelas vizinhas mais alinhadas, porque a obra pode passar de um nó."""
        ls = [self.L[m][k]["pts"] for k in ks if k in self.L[m]]
        if not ls:
            return None
        e = emenda(ls, .05) if len(ls) > 1 else ls[0]
        e = [tuple(q) for q in (e or min(ls, key=lambda l: (round(onde(l, p)[1]), -comprimento(l))))]
        if math.dist(e[0], e[-1]) < .05:
            return e
        for _ in range(2):  # uma ponta de cada vez
            usados = set(ks)
            while comprimento(e) - onde(e, p)[0] < alcance:
                fim, a0 = e[-1], ponto_em(e, max(0.0, comprimento(e) - 5))[0]
                op = []
                for k, v in self.L[m].items():
                    if k in usados or not v["pts"]:
                        continue
                    for q in (v["pts"], v["pts"][::-1]):
                        if math.dist(q[0], fim) < .05:
                            b0 = ponto_em(q, min(5.0, comprimento(q)))[0]
                            d = abs((math.atan2(b0[1] - fim[1], b0[0] - fim[0]) - math.atan2(fim[1] - a0[1], fim[0] - a0[0]) + math.pi) % (2 * math.pi) - math.pi)
                            op.append((d, k, q))
                if not op or min(op, key=lambda z: z[0])[0] > math.radians(50):
                    break
                _, k, q = min(op, key=lambda z: z[0])
                usados.add(k)
                e = e + [tuple(z) for z in q[1:]]
                if math.dist(e[0], e[-1]) < .05:
                    break
            e = e[::-1]
        return e

    def _de_outra_subfase(self, x):
        """Código da obra já marcada na via ou na ferrovia e que não é desta subfase, mas resolve o cruzamento."""
        p = ponto(x["p"])
        for k in x["vias"] + (x["hs"] if x["t"] == "N" else []):
            v = self.L[k[0]].get(k)
            e = v and inteiro(v["at"].get("tipo_elemento_viario"))
            if e and v["g"].distance(p) < .5 and e in (DESNIVEL if x["t"] == "N" else (101, 102, 301, 302)):
                return e
        return None

    def _larg(self, x):
        """Largura provável da plataforma, em metros."""
        ls = []
        for k in x["vias"]:
            v = self.L[k[0]].get(k)
            if not v:
                continue
            f = inteiro(v["at"].get("nr_faixas"))
            t = "F" if k[0] == "F" else str(v["at"].get("tipo"))
            ls.append(max(3.5 * f, self._v("larguras_m").get(t, 6)) if f and t != "F" else self._v("larguras_m").get(t, 6))
        return max(ls or [6])

    def _quem(self, x):
        """Descrição curta das vias e dos rios do cruzamento."""
        tv, th = {2: "rodovia", 3: "caminho carroçável", 4: "auto-estrada", 5: "arruamento", 6: "trilha", 7: "alça"}, []
        for k in x["vias"] + x["hs"]:
            v = self.L[k[0]].get(k)
            if v:
                th.append("ferrovia" if k[0] == "F" else (v["at"].get("nome") or "drenagem") if k[0] == "H" else tv.get(inteiro(v["at"].get("tipo")), "via") + ("" if not (v["at"].get("sigla") or v["at"].get("nome")) else " " + str(v["at"].get("sigla") or v["at"].get("nome"))))
        return " x ".join(dict.fromkeys(th)) + (" x massa d'água" if x["agua"] else "")

    # ============================================================= imagem
    def _mede(self, x):
        """Indícios da imagem num cruzamento com água e o tipo que eles sugerem."""
        vs = [self.L[k[0]][k] for k in x["vias"] if k in self.L[k[0]]]
        if not vs:
            return dict(sugere=None, porque="via não encontrada")
        eixo = self._eixo(x["vias"], vs[0]["k"][0], x["p"], 60.0)
        lado = 130.0
        px = int(lado / V.MPP)
        m = matriz(self._render(x["p"][0], x["p"][1], lado, px, [self._imagem()]))
        s0, w = onde(eixo, x["p"])[0], self._larg(x)
        f, ss, ts = V.faixa(m, x["p"], lado, eixo, s0, 45.0, 14.0)
        par, tr = V.bordas(f, ss, ts)
        out = dict(borda=round(par, 2), piso=round(V.piso(f, ss, ts), 2), trecho=[round(tr[0], 1), round(tr[1], 1)], agua_lados=0.0)
        hs = [self.L["H"][k] for k in x["hs"] if k in self.L["H"]]
        if hs:
            r = self._eixo(x["hs"], "H", x["p"], 40.0)
            out["agua_lados"] = round(V.agua_dos_lados(m, x["p"], lado, r, onde(r, x["p"])[0], w / 2 + 1), 2)
        terra = all(k[0] == "R" and inteiro(self.L["R"][k]["at"].get("tipo")) in (3, 6) for k in x["vias"] if k in self.L[k[0]])
        n = tr[1] - tr[0]
        if x["agua"]:
            s, p = 203, f"a via passa {comprimento(x['agua']):.0f} m sobre massa d'água"
        elif par >= self._v("parapeito_min") and n >= self._v("ponte_min_m"):
            s, p = 203, f"borda reta de {n:.0f} m, {dec(par)} vezes mais forte que na via"
        elif terra and (out["piso"] >= self._v("piso_muda_min") or out["agua_lados"] >= self._v("agua_lado_min")):
            s, p = 401, "caminho sem revestimento e piso diferente ou água dos dois lados"
        elif self._v("rio_com_nome_sugere_ponte") and any(h["at"].get("nome") for h in hs):
            s, p = 203, "rio com nome: é ponte em metade dos casos; olhe de perto"
        else:
            s, p = BUEIRO, "piso contínuo, sem borda de ponte"
        return dict(out, sugere=s, porque=p)

    # ============================================================= fontes
    def _classe_fonte(self, texto):
        """Prioridade do que está escrito numa fonte: 1 oficial, 2 carta antiga do Exército, 3 não oficial. None: não é fonte (imagem, banco)."""
        texto = str(texto or "")
        for rot in sorted(self.est["classes"], key=len, reverse=True):
            if texto.startswith(rot):
                return self.est["classes"][rot]
        if OSM.search(texto) or re.search(r"google", texto, re.I):
            return 3
        if re.search(r"\b(DNIT|SNV|IBGE|ANA|ANTT|DER|INDE|ANAC|ICMBio)\b", texto):
            return 1
        return 2 if re.search(r"carta|DSG", texto) else None

    def _le_fonte(self, camada, classe, rotulo, campo_tipo, campo_nome, campo_material, mapa):
        """Obras de uma camada do projeto, com a prioridade da fonte. Devolve (rótulo, obras) ou (None, erro)."""
        if classe not in CLASSES:
            return None, dict(erro="Diga a classe da fonte: " + ", ".join(f'"{k}" ({v[1]})' for k, v in CLASSES.items()) + ".")
        c = self._camada(camada)
        rot = rotulo or c.name()
        if OSM.search(f"{rot} {c.name()} {os.path.basename(c.source().split('|')[0])}") or c.fields().indexOf("osm_id") >= 0:
            return None, dict(erro="Camada do OpenStreetMap não entra como fonte, por causa da licença. Para tirar uma dúvida num cruzamento, use consultar_osm(x, motivo) e decida na imagem.")
        ordem = CLASSES[classe][0]
        self.est["classes"][rot] = ordem
        return rot, [dict(f, ordem=ordem) for f in self._da_camada(c, rot, campo_tipo, campo_nome, campo_material, mapa)]

    def _da_camada(self, c, rotulo, campo_tipo=None, campo_nome=None, campo_material=None, mapa=None):
        """Obras de uma camada: DNIT, carta antiga, cadastro. mapa: {"valor do campo": código da EDGV Topo}. O material vale pelo código ou pelo nome da EDGV."""
        t, out = self._tr(c.crs(), self.est["crs"]), []
        mats = next(a for a in self._atributos(ELE) if a["nome"] == "material_construcao")["valores"]
        nomes = {re.split(r"[ (]", v.lower())[0]: int(k) for k, v in mats.items()}
        for f in c.getFeatures():
            if not f.hasGeometry():
                continue
            g = QgsGeometry(f.geometry())
            g.transform(t)
            p = partes_linha(g)
            if p:
                l = max(p, key=comprimento)
                q = ponto_em(l, comprimento(l) / 2)[0]
            else:
                z = g.centroid().asPoint()
                q, l = (z.x(), z.y()), [(z.x(), z.y())]
            if not self._dentro(q):
                continue
            v = str(limpo(f[campo_tipo])) if campo_tipo else None
            tipo = (mapa or {}).get(v, inteiro(v)) if campo_tipo else 203
            if tipo not in NOMES:
                continue
            m = limpo(f[campo_material]) if campo_material else None
            m = inteiro(m) if str(inteiro(m)) in mats else nomes.get(re.split(r"[ (]", str(m).strip().lower())[0])
            out.append(dict(linha=[list(z) for z in l], p=list(q), tipo=tipo, m="R", nome=grande(limpo(f[campo_nome])) if campo_nome else None, material=None if m in (0, 9999) else m, fonte=rotulo, ref=f"{c.name()} {f.id()}", texto=f"{campo_tipo}={v}" if campo_tipo else ""))
        return out

    def _fonte_em(self, f, x):
        if (f["tipo"] == NIVEL) != (x["t"] == "N"):
            return False
        g = linha(f["linha"]) if len(f["linha"]) > 1 else ponto(f["p"])
        return g.distance(ponto(x["p"])) <= self._v("fonte_perto_m") and (f["tipo"] in (BUEIRO, NIVEL) or f["m"] == x["m"])

    def sem_fontes(self, motivo):
        """Registra que nenhuma fonte foi usada e por quê. Pergunte antes ao operador se ele tem DNIT, IBGE, ANA ou carta antiga."""
        if not motivo:
            return dict(erro="Diga o motivo: por exemplo, 'o operador não tem camada de pontes nem carta antiga da área'.")
        self.est["fontes_lidas"] = [x for x in self.est["fontes_lidas"] if not x.startswith("nenhuma")] or [f"nenhuma ({motivo})"]
        self._guardar("sem_fontes", motivo=motivo)
        return dict(fontes_lidas=self.est["fontes_lidas"])

    # ================================================ OpenStreetMap: só consulta
    def _consulta_osm(self, lugares, motivo):
        """Pergunta ao OpenStreetMap o que há em volta de cada lugar. Devolve só palavras (tipo, nome, material, distância): a geometria é usada para medir a distância e jogada fora."""
        if not motivo:
            return dict(erro="Diga a dúvida que a imagem e as outras fontes não resolveram.")
        if len(lugares) > CONSULTAS_OSM:
            return dict(erro=f"O OpenStreetMap é só para tirar dúvida: no máximo {CONSULTAS_OSM} lugares por vez.")
        raio, out = self._v("consulta_osm_m"), []
        ida, volta = self._tr(self.est["crs"], "EPSG:4326"), self._tr("EPSG:4326", self.est["crs"])
        for quem, p in lugares:
            r = ida.transformBoundingBox(QgsRectangle(p[0] - raio, p[1] - raio, p[0] + raio, p[1] + raio))
            es = json.loads(busca(f"{OSM_API}?bbox={r.xMinimum():.6f},{r.yMinimum():.6f},{r.xMaximum():.6f},{r.yMaximum():.6f}", b"QGIS inter_dsg"))["elements"]
            nos, diz = {e["id"]: e for e in es if e["type"] == "node"}, []
            for e in es:
                a = self._le_osm(e)
                if a is None:
                    continue
                ns = [e] if e["type"] == "node" else [nos[n] for n in e["nodes"] if n in nos]
                l = [(q.x(), q.y()) for q in (volta.transform(QgsPointXY(n["lon"], n["lat"])) for n in ns)]
                d = (linha(l) if len(l) > 1 else ponto(l[0])).distance(ponto(p)) if l else raio + 1
                if d <= raio:
                    diz.append(dict(a, distancia_m=round(d)))
            out.append(dict(onde=quem, indica=sorted(diz, key=lambda x: x["distancia_m"])))
        self.est["consultas_osm"] += [dict(x, motivo=motivo) for x in out]
        self._guardar("consultar_osm", onde=[q for q, _ in lugares], motivo=motivo)
        return dict(consultas=out, o_que_fazer="É só uma pista, sem posição. Olhe de novo a imagem e decida nela. Nada foi escrito nas obras.")

    @staticmethod
    def _le_osm(e):
        """Tipo, nome e material que as etiquetas de um elemento indicam, ou None."""
        g, no = e.get("tags") or {}, e["type"] == "node"
        via, rio, tipo = "highway" in g or "railway" in g, "waterway" in g, None
        if no and g.get("railway") == "level_crossing":
            tipo = NIVEL
        elif g.get("ford") not in (None, "no") and (via or no):
            tipo = 402 if g["ford"] == "yes" and g.get("surface") in ("concrete", "paved", "sett") else 401
        elif e["type"] == "way" and via and g.get("bridge") not in (None, "no"):
            tipo = {"suspension": 202, "simple-suspension": 202, "cable-stayed": 204, "floating": 205}.get(g.get("bridge:structure"), 201 if g["bridge"] == "movable" else 203)
        elif e["type"] == "way" and rio and g.get("tunnel") not in (None, "no"):
            tipo = BUEIRO
        elif e["type"] == "way" and via and g.get("tunnel") not in (None, "no"):
            tipo = 101
        if tipo is None:
            return None
        nome = g.get("bridge:name") or (g.get("name") if re.match(r"(?i)ponte|passagem", g.get("name", "")) else None)
        return dict(tipo=NOMES[tipo], codigo=tipo, via="ferrovia" if g.get("railway") and "highway" not in g else "via" if via else None, nome=nome, material=g.get("bridge:material") or g.get("material"))

    def _texto_osm(self):
        """Parte do relatório sobre as consultas ao OpenStreetMap."""
        t = ["", "## Consultas ao OpenStreetMap", "", "Só para tirar dúvida. Nenhuma geometria dele foi copiada nem ajustada; a obra foi desenhada pela imagem.", ""]
        return t + ([f"- {x['onde']}: {x['motivo']}. Indica " + (", ".join(f"{y['tipo']}{' ' + y['nome'] if y['nome'] else ''} a {y['distancia_m']} m" for y in x["indica"]) or "nada") + "." for x in self.est["consultas_osm"]] or ["Nenhuma."])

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
            if a["obrigatorio"] and (v is None or v == 9999):
                out.append((a["nome"], f"{a['nome']} sem preencher", "erro"))
            elif v is not None and a.get("valores") and str(inteiro(v)) not in a["valores"]:
                out.append((a["nome"], f"{a['nome']} = {v} não existe no domínio", "erro"))
            else:
                continue
            ruins.add(a["nome"])
        ctx.setFeature(f)
        base = {"tipo", "tipo_elemento_viario"}
        for r, e in rs:
            if r["atributo"] not in ruins and not ruins & base and e.evaluate(ctx):
                out.append((r["atributo"], r["descricao"], "incomum" if r["tipo_estilo"] == "Atributo incomum" else "erro"))
        for n in ("nome", "nome_elemento_viario"):
            if at.get(n) and at[n] != grande(at[n]):
                out.append((n, f"{n} deve começar com maiúscula e não ter espaço sobrando", "erro"))
        return out

    # ============================================================ desenho
    def _fundo(self, ids=False):
        """Vias, ferrovias, drenagem e margens, para _desenha()."""
        l = [(k if ids else "", x, "l", [v["pts"]]) for x in "RFH" for k, v in self.L[x].items()]
        from .geometria import partes_area
        return l + [("", "D", "a", [a]) for p in partes_area(self._massa) for a in p]

    def _marca(self, P, c, centro, lado, px, ox=0.0, oy=0.0, cor="#ffff00", r=9, texto=None):
        x, y = ox + (c[0] - centro[0] + lado / 2) * px / lado, oy + (centro[1] + lado / 2 - c[1]) * px / lado
        if not (ox <= x <= ox + px and oy <= y <= oy + px):
            return False
        P.setPen(QPen(QColor(cor), 2))
        P.setBrush(Qt.BrushStyle.NoBrush)
        P.drawEllipse(QPointF(x, y), r, r)
        if texto:
            P.setFont(QFont("Arial", 9, QFont.Weight.Bold))
            caixa_texto(P, x + r + 2, y - r - 8, 7.5 * len(texto) + 6, 15, texto, cor)
        return True

    def _folha(self, casos, nome, pagina, colunas=3, linhas=3, px=330, min_lado=90.0):
        """Folha de cruzamentos: à esquerda a imagem limpa, à direita com os vetores. casos: [(título, ponto, tamanho em metros)]."""
        n = colunas * linhas
        lote = casos[(pagina - 1) * n:pagina * n]
        if not lote:
            return None, []
        tot = QImage(colunas * px * 2, math.ceil(len(lote) / colunas) * (px + 18), QImage.Format.Format_RGB32)
        tot.fill(QColor("black"))
        P, im, fundo, ob = QPainter(tot), self._imagem(), self._fundo(), self._desenho_obras()
        P.setRenderHint(QPainter.RenderHint.Antialiasing)
        for i, (titulo, c, tam) in enumerate(lote):
            ox, oy, lado = (i % colunas) * px * 2, (i // colunas) * (px + 18) + 18, max(min_lado, 1.5 * tam)
            q = self._render(c[0], c[1], lado, px, [im])
            P.drawImage(ox, oy, q)
            P.drawImage(ox + px, oy, q)
            self._desenha(P, fundo, c, lado, px, ox + px, oy, ids=False, grosso=1.2, seta=False)
            self._desenha(P, ob, c, lado, px, ox + px, oy, ids=False, grosso=3.5, seta=False)
            self._marca(P, c, c, lado, px, ox + px, oy, r=12)
            P.setFont(QFont("Arial", 9, QFont.Weight.Bold))
            caixa_texto(P, ox, oy - 18, px * 2, 18, f"{titulo}   quadro {lado:.0f} m", "#ffe600", 255)
            P.setPen(QPen(QColor("black"), 3))
            P.drawRect(QRectF(ox, oy, px * 2, px))
        P.end()
        arq = self._arq(f"{nome}_{pagina}.jpg")
        tot.save(arq, "JPG", 90)
        return arq, lote

    def _vista(self, janela, centro, lado, vetor, px, marcas):
        """Desenho comum de ver(): fundo, obras e marcas [(ponto, cor, texto)]."""
        if janela:
            j = self.janelas()
            if janela not in j["centros"]:
                return dict(erro=f"Janela {janela} não existe.", janelas=list(j["centros"]))
            centro, lado = j["centros"][janela], j["lado_m"] * 1.05
        elif not centro:
            b = self._area().boundingBox()
            centro, lado = (b.center().x(), b.center().y()), lado or max(b.width(), b.height()) * 1.04
        lado = lado or 150.0
        im = self._render(centro[0], centro[1], lado, px, [self._imagem()])
        nome = f"vista_{janela or f'{centro[0]:.0f}_{centro[1]:.0f}_{lado:.0f}'}" + ("" if vetor else "_limpa")
        vis = []
        if vetor:
            P = QPainter(im)
            P.setRenderHint(QPainter.RenderHint.Antialiasing)
            self._desenha(P, self._fundo(), centro, lado, px, ids=False, grosso=1.2, seta=False)
            self._desenha(P, self._desenho_obras(), centro, lado, px, ids=False, grosso=3.5, seta=False)
            vis = [t for p, cor, t in marcas if self._marca(P, p, centro, lado, px, cor=cor, texto=t if lado < 4000 else None)]
            P.end()
        arq, _ = self._tela(im, [], centro, lado, px, nome, False)
        return dict(arquivo=arq, vista=nome, metros_por_pixel=round(lado / px, 3), visiveis=vis)

    @staticmethod
    def _rot_x(k):
        return f"X{k}"
