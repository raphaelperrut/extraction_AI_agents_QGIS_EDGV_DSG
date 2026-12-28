# -*- coding: utf-8 -*-
"""As checagens. Cada uma chama _ap(); 'erro' vira flag direto, 'conferir' passa pela triagem de quem olha a imagem."""
import collections
import math

import numpy as np
from qgis.core import (
    Qgis, QgsExpression, QgsExpressionContext, QgsExpressionContextUtils, QgsFeature, QgsFeatureRequest, QgsField, QgsFields, QgsGeometry, QgsProject, QgsVectorLayer, QgsWkbTypes, NULL)

from . import faces as G
from . import imagem as V
from .base import limpo
from .comum import ESTRUTURA, NOMES, TIPO, TSI, dec
from .faces import comprimento, contorno, dentro, linha, partes_area, partes_linha, poligono, ponto, ponto_em, recorta, vertices

DELIM, CENTRO, POLIG = "delimitador_vegetacao_l", "centroide_vegetacao_p", "cobter_vegetacao_a"
PERTO = 30.0     # metros: ponta a até esta distância da linha vizinha é ligação esquecida; a face é remontada como se ligasse
ENCOSTA = .02    # metros: abaixo disto a ponta está na linha


def giro(a, b, c):
    """Mudança de rumo em b, em graus, com sinal."""
    t = math.atan2(c[1] - b[1], c[0] - b[0]) - math.atan2(b[1] - a[1], b[0] - a[0])
    return math.degrees((t + math.pi) % (2 * math.pi) - math.pi)


class Checagens:
    _cur = None

    def _ap(self, cod, grav, geom, fs, desc, campo=None, tipo="p"):
        self._novos.append(dict(cod=cod, grav=grav, geom=geom, fs=list(fs), desc=desc, campo=campo, tipo=tipo))

    def _de(self, letra):
        return [k for k, x in self.f.items() if x["letra"] == letra]

    @staticmethod
    def _anel(g):
        """Contorno externo da maior parte, simplificado, para a flag em polígono."""
        p = max(partes_area(g), key=lambda a: poligono([a[0]]).area())[0]
        s = partes_area(poligono([p]).simplify(1.5))
        return s[0][0] if s else p

    # =========================================================== faces
    def _vizinhas(self, k, g, raio):
        """[(o que é, linha)] perto de g, sem o próprio delimitador k."""
        self._limites()
        out = [(NOMES[self._lim[i][0]], linha(self._lim[i][1])) for i in self._ilim.intersects(g.boundingBox().buffered(raio))]
        out += [(j, self.f[j]["g"]) for j in self._de("L") if j != k and self.f[j]["g"].boundingBox().buffered(raio).intersects(g.boundingBox())]
        return out

    def _pontas(self):
        """[(delimitador, ponta, distância, ponto vizinho, o que é, 'curta'|'passa'|'longe')] das pontas que não encostam em nada."""
        out = []
        self._area()
        for k in self._de("L"):
            p = self.f[k]["pts"]
            if math.dist(p[0], p[-1]) < .001:
                continue
            for q, outra in ((p[0], p[1]), (p[-1], p[-2])):
                g = ponto(q)
                viz = self._vizinhas(k, g, PERTO) + ([("moldura", self._borda_g)] if self._borda(q) < PERTO else [])
                if not self._dentro(q) and self._borda(q) > ENCOSTA:
                    if not self.est["moldura"] or self._borda(q) > 1:
                        continue  # segue para fora da área: não é ponta daqui
                d, nome, v = min(((h.distance(g), n, h) for n, h in viz), key=lambda x: x[0], default=(999, None, None))
                if d <= ENCOSTA:
                    continue
                corpo, passa = linha(p), False
                L = corpo.length()
                s0 = 0 if q == p[0] else L
                for _, h in self._vizinhas(k, corpo, 1):
                    if h.intersects(corpo):
                        for z in vertices(h.intersection(corpo)):
                            if .05 < abs(corpo.lineLocatePoint(ponto(z)) - s0) < 40:
                                passa = True
                if passa:
                    out.append((k, q, d, None, nome, "passa"))
                elif d <= PERTO:
                    z = v.nearestPoint(g).asPoint()
                    out.append((k, q, d, (z.x(), z.y()), nome, "curta"))
                else:
                    out.append((k, q, d, None, None, "longe"))
        return out

    def _faces(self):
        """[dict(g, c=[centroides], agua, v, inund)], já com as pontas curtas ligadas, para um erro não esconder os outros.

        v: o tipo, quando a face tem um centroide só (ou vários iguais) com tipo do domínio; senão None.
        """
        if self._fs is None:
            ls = [p for _, p in self._limites()] + [self.f[k]["pts"] for k in self._de("L")]
            self._pt = self._pontas()
            for _, q, _, z, _, t in self._pt:
                if t == "curta":
                    a = math.atan2(z[1] - q[1], z[0] - q[0])  # passa 5 cm da linha, para o cruzamento existir
                    ls.append([q, (z[0] + .05 * math.cos(a), z[1] + .05 * math.sin(a))])
            self._vaos = self._quase(True)
            for o in self._vaos:                               # idem para via ou rio que quase toca
                g = ponto(o["p"])
                viz = [linha(self._lim[i][1]) for i in self._ilim.intersects(g.buffer(6, 4).boundingBox())] + [self._borda_g]
                viz = [h for h in viz if .001 < h.distance(g) < 5]
                z = min(viz, key=lambda h: h.distance(g)).nearestPoint(g).asPoint()
                a = math.atan2(z.y() - o["p"][1], z.x() - o["p"][0])
                ls.append([o["p"], (z.x() + .05 * math.cos(a), z.y() + .05 * math.sin(a))])
            gs = G.monta(ls, self._area())
            self._fs = []
            for g in gs:
                c = g.pointOnSurface()
                self._fs.append(dict(g=g, c=[], agua=any(m.contains(c) for m in self._masc), v=None, inund=None))
            self._ind = G.indice(gs)
            self._soltos = []
            for k in self._de("C"):
                i = self._face_em(self.f[k]["p"])
                if i is None:
                    self._soltos.append(k)
                else:
                    self._fs[i]["c"].append(k)
            dom = self._valores("tipo")
            for x in self._fs:
                at = {(str(self.f[k]["at"].get("tipo")), str(self.f[k]["at"].get("sujeito_inundacao"))) for k in x["c"]}
                if len({t for t, _ in at}) == 1 and min(at)[0] in dom:
                    x.update(v=int(min(at)[0]), inund=min(at)[1])
            self._pol = self._le_poligonos()
        return self._fs

    def _valores(self, nome):
        return next(a["valores"] for a in self.modelo["camadas"][CENTRO]["atributos"] if a["nome"] == nome)

    def _nome_tipo(self, t):
        return self._valores("tipo").get(str(t), "vazio" if t is None else str(t))

    def _le_poligonos(self):
        """[dict(fid, g, at)] de cobter_vegetacao_a na área."""
        i = self.est["camadas"].get(POLIG)
        if not i:
            return []
        c, out = self._camada(i), []
        t = self._tr(c.crs(), self.est["crs"])
        for f in c.getFeatures():
            g = QgsGeometry(f.geometry())
            g.transform(t)
            if not g.isEmpty() and g.intersection(self._area()).area() > 1:
                out.append(dict(fid=f.id(), g=g, tipo=limpo(f["tipo"])))
        return out

    def _face_em(self, p):
        g = ponto(p)
        return next((i for i in self._ind.intersects(g.boundingBox()) if self._fs[i]["g"].contains(g)), None)

    def _manchas(self):
        """Terreno contínuo de mesmo tipo, somado através de vias, ferrovias e rios: é o que se compara com o mínimo. [dict(v, faces, m2, borda, duvida)]"""
        fs = self._faces()
        pai, duvida = list(range(len(fs))), set()

        def raiz(i):
            while pai[i] != i:
                i = pai[i]
            return i
        for i, x in enumerate(fs):
            if x["agua"] or x["v"] is None:
                continue
            for j in self._ind.intersects(x["g"].boundingBox()):
                y = fs[j]
                if j == i or y["agua"] or x["g"].distance(y["g"]) > .01:
                    continue
                if y["v"] is None:
                    duvida.add(i)  # a vizinha está sem tipo: a mancha pode ser maior
                elif y["v"] == x["v"] and raiz(i) != raiz(j):
                    pai[raiz(j)] = raiz(i)
        gr = collections.defaultdict(list)
        for i, x in enumerate(fs):
            if not x["agua"] and x["v"] is not None:
                gr[raiz(i)].append(i)
        return [dict(v=fs[l[0]]["v"], faces=l, m2=sum(fs[i]["g"].area() for i in l), borda=any(contorno(fs[i]["g"]).distance(self._borda_g) < .5 for i in l), duvida=bool(duvida & set(l))) for l in gr.values()]

    def _com_delim(self, g):
        b = contorno(g).buffer(.05, 2)
        return any(self.f[k]["g"].boundingBoxIntersects(b) and self.f[k]["g"].intersection(b).length() > 1 for k in self._de("L"))

    # ======================================================= geometria
    def _ch_geometria(self):
        for k in self.sem_geometria:
            q = self._area().centroid().asPoint()
            self._ap("G06", "erro", (q.x(), q.y()), [k], "Feição sem geometria (apontada no meio da área)")
        ids = collections.defaultdict(list)
        for k, x in self.f.items():
            if x["id"]:
                ids[x["id"]].append(k)
            if x["partes"] > 1:
                self._ap("G01", "erro", self._meio(k), [k], f"Feição com {x['partes']} partes: separe")
        for l in ids.values():
            for k in l[1:]:
                self._ap("G05", "erro", self._meio(k), [k, l[0]], "Campo id repetido em duas feições")
        for k in self._de("L"):
            p, g = self.f[k]["pts"], self.f[k]["g"]
            rep = [b for a, b in zip(p, p[1:]) if math.dist(a, b) < .02]
            if rep:
                self._ap("G02", "erro", rep[0], [k], "Vértice duplicado")
            p = [q for i, q in enumerate(p) if not i or math.dist(q, p[i - 1]) >= .02]
            if not g.isSimple() and len(p) > 2 and self._cruza(p):
                self._ap("G03", "erro", self._cruza(p), [k], "Delimitador cruza a si mesmo")
                continue
            t = [giro(*p[i - 1:i + 2]) for i in range(1, len(p) - 1)]
            for i, a in enumerate(t):
                if abs(a) > 150:
                    self._ap("G04", "erro", p[i + 1], [k], f"Bico de {180 - abs(a):.0f}° no delimitador: vértice fora do lugar")
                    break
            else:
                n = 0
                for i, a in enumerate(t):
                    vai = abs(a) > 50 and math.dist(p[i], p[i + 1]) < 30 and (n == 0 or a * t[i - 1] < 0)
                    n = n + 1 if vai else 0
                    if n >= 4:
                        self._ap("G04", "erro", p[i], [k], "Ziguezague no delimitador")
                        break

    @staticmethod
    def _cruza(p):
        for i in range(len(p) - 1):
            a = linha(p[i:i + 2])
            for j in range(i + 2, len(p) - 1):
                if i == 0 and j == len(p) - 2 and math.dist(p[0], p[-1]) < .001:
                    continue
                b = linha(p[j:j + 2])
                if a.intersects(b):
                    q = a.intersection(b).pointOnSurface().asPoint()
                    return (q.x(), q.y())
        return None

    # =================================================== delimitadores
    def _ch_delimitadores(self):
        self._faces()
        com_ponta = set()
        for k, q, d, _, nome, t in self._pt:
            com_ponta.add(k)
            if t == "passa":
                self._ap("D02", "erro", q, [k], "Delimitador passa do encontro com a linha vizinha: apare a sobra")
            elif t == "curta":
                alvo = "à moldura" if nome == "moldura" else "ao delimitador vizinho" if nome in self.f else f"à linha de {nome}"
                self._ap("D01", "erro", q, [k], f"Delimitador não chega {alvo}: faltam {dec(d, 1 if d >= 1 else 2)} m, e o polígono não fecha")
            else:
                self._ap("D01", "erro", q, [k], "Ponta de delimitador solta: não chega a via, ferrovia, hidrografia, moldura nem outro delimitador")
        feitos = set()
        for k in self._de("L"):
            g, p = self.f[k]["g"], self.f[k]["pts"]
            viz = self._vizinhas(k, g, 1)
            # encontro sem vértice comum
            for q in (p[0], p[-1]):
                o = ponto(q)
                toca = [(n, h) for n, h in viz if h.distance(o) <= ENCOSTA]
                if toca and self._borda(q) > ENCOSTA and not any(o.distance(ponto(z)) <= ENCOSTA for n, h in toca for z in vertices(h)):
                    self._ap("D05", "erro", q, [k], f"Delimitador encosta na linha de {toca[0][0]} onde ela não tem vértice: o polígono pode não fechar")
            for n, h in viz:
                if n not in self.f or (n, k) in feitos:
                    continue
                feitos.add((k, n))
                junto = g.intersection(h.buffer(.5, 3)).length()
                if junto > 10:
                    self._ap("D07", "erro", self._meio(k), [k, n], f"Delimitadores sobrepostos em {junto:.0f} m: apague a repetição")
                elif g.crosses(h):
                    z = g.intersection(h).pointOnSurface().asPoint()
                    if min(math.dist(v, (z.x(), z.y())) for v in vertices(g)) > ENCOSTA:
                        self._ap("D05", "erro", (z.x(), z.y()), [k, n], "Delimitadores se cruzam sem vértice comum")
            # repete uma linha que já existe
            d, L, junto, onde = self.minimo("paralelo_mm"), comprimento(p), 0, None
            for s in np.arange(d * 1.5, L - d * 1.5, 5.0):
                a = ponto_em(p, s)[0]
                if min((h.distance(ponto(a)) for n, h in self._vizinhas(k, ponto(a), d) if n not in self.f), default=99) < d:
                    junto, onde = junto + 5, a
            if junto > 4 * d:
                self._ap("D04", "erro" if junto > .6 * L else "conferir", onde, [k], f"Delimitador corre {junto} m ao lado de via, ferrovia ou rio que já fecha o polígono: use a linha existente")
            # não separa nada
            if any(x["cod"] == "D07" and k in x["fs"] for x in self._novos):
                continue
            ruim, onde, faz = 0, None, 0
            for s in np.arange(min(5, L / 2), L, 10.0):
                a, an = ponto_em(p, s)
                if min((h.distance(ponto(a)) for _, h in self._vizinhas(k, ponto(a), 1)), default=9) < 1 or not self._dentro(a):
                    continue
                ij = [self._face_em((a[0] + z * .4 * math.sin(an), a[1] - z * .4 * math.cos(an))) for z in (1, -1)]
                if None in ij:
                    continue
                faz += 1
                sit = [(self._fs[i]["v"], self._fs[i]["inund"], self._fs[i]["agua"]) for i in ij]
                if sit[0][0] == sit[1][0] is not None and sit[0][1] == sit[1][1] and not (sit[0][2] or sit[1][2]):
                    ruim, onde = ruim + 1, onde or (a, sit[0][0])
            if (ruim and ruim >= .3 * faz or ruim >= 10) and not (k in com_ponta and all(t == "longe" for j, _, _, _, _, t in self._pt if j == k)):
                self._ap("D03", "erro", onde[0], [k], f"Delimitador que não separa nada em uns {ruim * 10} m: {self._nome_tipo(onde[1])} dos dois lados. Sobra o delimitador, ou o tipo de um dos lados está errado")
        for o in self._vaos:
            self._ap("D08", "erro", o["p"], [], f"Via, ferrovia ou rio para a {dec(o['falta_m'], 2)} m de outra linha, sem tocar: o polígono de vegetação não fecha ali. Corrija na subfase dessa linha")

    # ====================================================== centroides
    def _ch_centroides(self):
        fs = self._faces()
        for k in self._soltos:
            if self._dentro(self.f[k]["p"]):
                self._ap("C03", "erro", self.f[k]["p"], [k], "Centroide em cima de uma linha: não cai dentro de polígono nenhum")
        presos = {i for k in self._soltos for i in self._ind.intersects(ponto(self.f[k]["p"]).buffer(.1, 2).boundingBox()) if fs[i]["g"].distance(ponto(self.f[k]["p"])) < .1}
        for i, x in enumerate(fs):
            if x["agua"]:
                for k in x["c"]:
                    if contorno(x["g"]).distance(ponto(self.f[k]["p"])) < .1:
                        self._ap("C03", "erro", self.f[k]["p"], [k], "Centroide em cima de uma linha: não se sabe de que polígono ele é")
                        continue
                    self._ap("C04", "erro", self.f[k]["p"], [k], "Centroide dentro de massa d'água, área edificada ou área sem dados")
                continue
            for k in x["c"]:
                d = contorno(x["g"]).distance(ponto(self.f[k]["p"]))
                if d < .1:
                    self._ap("C03", "erro", self.f[k]["p"], [k], "Centroide em cima de uma linha: não se sabe de que polígono ele é")
                elif d < 1 and x["g"].area() > 400:
                    self._ap("C03", "conferir", self.f[k]["p"], [k], f"Centroide a {dec(d, 2)} m da linha: ajuste pequeno troca o polígono dele")
            if len(x["c"]) > 1:
                t = list(dict.fromkeys(self._nome_tipo(self.f[k]["at"].get("tipo")) for k in x["c"]))
                if len(t) > 1:
                    self._ap("C02", "erro", self.f[x["c"][-1]]["p"], x["c"], f"Centroides de tipos diferentes no mesmo polígono ({', '.join(t[:4])}): falta delimitador entre eles, ou um está errado")
                else:
                    self._ap("C02", "erro", self.f[x["c"][-1]]["p"], x["c"], f"{len(x['c'])} centroides de {t[0]} no mesmo polígono: deixe um")
            elif not x["c"] and x["g"].area() > 1:
                self._ap("C01", "erro", self._anel(x["g"]), [], f"Polígono de {dec(x['g'].area() / 1e4, 2)} ha sem centroide: falta dizer o tipo" + (" (há um centroide em cima da linha dele)" if i in presos else ""), tipo="a")
        minimo, larg = self.minimo("area_min_mm2"), self.minimo("largura_min_mm")
        for m in self._manchas():
            if m["m2"] < minimo and not m["borda"] and not m["duvida"] and any(self._com_delim(fs[i]["g"]) for i in m["faces"]):
                g = max((fs[i]["g"] for i in m["faces"]), key=lambda g: g.area())
                self._ap("M01", "erro", self._anel(g), [k for i in m["faces"] for k in fs[i]["c"]][:3], f"Mancha de {self._nome_tipo(m['v'])} com {m['m2']:.0f} m², menor que o mínimo de {minimo:.0f} m²: junte ao tipo vizinho", tipo="a")
        for x in fs:
            if not x["agua"] and x["g"].area() > 200 and x["g"].buffer(-larg / 2, 4).isEmpty() and self._com_delim(x["g"]):
                self._ap("M02", "conferir", self._anel(x["g"]), x["c"][:1], f"Faixa com menos de {larg:.0f} m de largura criada por delimitador: precisa existir?", tipo="a")

    # ======================================================= atributos
    def _ch_atributos(self):
        d = self.modelo["camadas"][CENTRO]
        campos = QgsFields()
        for a in d["atributos"]:
            campos.append(QgsField(a["nome"], TIPO[a["tipo"].split("(")[0]]))
        ctx = QgsExpressionContext()
        ctx.appendScopes(QgsExpressionContextUtils.globalProjectLayerScopes(None))
        ctx.setFields(campos)
        fora = self.par["tipos_de_outra_regiao"]["valor"].get(self.est["bioma"], [])
        for k in self._de("C"):
            at, ruim, onde = self.f[k]["at"], set(), self.f[k]["p"]
            if not self._dentro(onde):
                continue
            q = QgsFeature(campos)
            for i, a in enumerate(d["atributos"]):
                v = at.get(a["nome"])
                q.setAttribute(i, v if v is not None else NULL)
                if a["obrigatorio"] and str(v) not in a["valores"]:
                    ruim.add(a["nome"])
                    self._ap("A01", "erro", onde, [k], f"{a['nome']}: " + ("vazio" if v is None else "a preencher (9999)" if str(v) == "9999" else f"valor {v} fora do domínio"), campo=a["nome"])
            ctx.setFeature(q)
            for r in d["regras"]:
                if r["atributo"] not in ruim and QgsExpression(r["regra"]).evaluate(ctx):
                    ruim.add(r["atributo"])
                    self._ap("A02", "erro", onde, [k], r["descricao"], campo=r["atributo"])
            if "tipo" not in ruim and int(at["tipo"]) in fora:
                self._ap("A04", "conferir", onde, [k], f"tipo: {self._nome_tipo(at['tipo'])} não é esperado no bioma informado ({self.est['bioma']}). Qual é a fonte?", campo="tipo")
            if "sujeito_inundacao" not in ruim and str(at.get("sujeito_inundacao")) == "1":
                self._ap("A03", "conferir", onde, [k], "sujeito_inundacao: Sim (1). A imagem de uma data só não mostra isso: qual é a fonte?", campo="sujeito_inundacao")

    # ======================================================== polígonos
    def _curvas(self):
        """Curvas de nível abertas no projeto, na área, em metros."""
        if self._cur is None:
            self._cur, area = [], self._area()
            for c in QgsProject.instance().mapLayers().values():
                if isinstance(c, QgsVectorLayer) and c.geometryType() == QgsWkbTypes.GeometryType.LineGeometry and self._curva(c):
                    t, r = self._tr(c.crs(), self.est["crs"]), self._tr(self.est["crs"], c.crs()).transformBoundingBox(area.boundingBox())
                    for f in c.getFeatures(QgsFeatureRequest().setFilterRect(r)):
                        g = QgsGeometry(f.geometry())
                        g.transform(t)
                        self._cur.append(g)
        return self._cur

    def _pela_curva(self, g):
        """Trechos do contorno de g que nenhuma linha válida fecha e que correm em cima de uma curva de nível."""
        perto = [q.buffer(1.5, 2) for q in self._curvas() if q.intersects(g.buffer(1.5, 2))]
        if not perto:
            return []
        self._limites()
        b = g.boundingBox().buffered(2)
        vale = [linha(self._lim[i][1]) for i in self._ilim.intersects(b)] + [linha(self.f[k]["pts"]) for k in self._de("L")] + [self._borda_g]
        resto = contorno(g).difference(G.une([q.buffer(1, 2) for q in vale if q.boundingBox().intersects(b)]))
        return [p for p in partes_linha(resto.intersection(G.une(perto)).mergeLines()) if comprimento(p) > 20]

    def _ch_poligonos(self):
        """cobter_vegetacao_a, se houver: sobreposição, tipo diferente do centroide, contorno fora das linhas, polígono faltando."""
        fs = self._faces()
        if not self._pol:
            return
        solto = [ponto(x["geom"]) for x in self._novos if x["cod"] in ("D01", "D02", "G03", "G04")]  # ali o contorno muda quando o delimitador for corrigido
        ind = G.indice([y["g"] for y in self._pol])
        for n, y in enumerate(self._pol):
            for j in ind.intersects(y["g"].boundingBox()):
                if j > n and (x := y["g"].intersection(self._pol[j]["g"]).intersection(self._area())).area() > 10:
                    self._ap("P01", "erro", self._anel(x), [], f"Polígonos sobrepostos em {dec(x.area() / 1e4, 2)} ha (cobter_vegetacao_a {y['fid']} e {self._pol[j]['fid']}): deixe um só", tipo="a")
        meio = [x["g"].pointOnSurface() for x in fs]
        dono = [[y for j in ind.intersects(q.boundingBox()) if (y := self._pol[j])["g"].contains(q)] for q in meio]
        repetido, ja_curva = set(), []
        for y in self._pol:
            den = [i for i in range(len(fs)) if y in dono[i]]
            tipos = {fs[i]["v"] for i in den if fs[i]["v"] is not None}
            c = [k for i in den for k in fs[i]["c"]]
            if tipos and tipos != {limpo(y["tipo"])}:
                self._ap("P02", "erro", self.f[c[0]]["p"], c[:3], f"tipo: o polígono (cobter_vegetacao_a {y['fid']}) tem {self._nome_tipo(y['tipo'])} e o centroide, {', '.join(self._nome_tipo(t) for t in sorted(tipos))}", campo="tipo")
            meu = y["g"].intersection(self._area())
            d = meu.symDifference(G.une_faces([fs[i]["g"] for i in den])) if den else meu
            pela_curva = self._pela_curva(y["g"]) if d.area() > 50 else []
            for p in pela_curva:
                if not any(linha(p).distance(z) < 2 for z in ja_curva):
                    ja_curva.append(ponto(ponto_em(p, comprimento(p) / 2)[0]))
                    self._ap("P05", "erro", p, c[:1], f"O polígono (cobter_vegetacao_a {y['fid']}) está fechado pela curva de nível em {comprimento(p):.0f} m: curva não fecha polígono. Falta o delimitador, desenhado pela imagem", tipo="l")
            for a in partes_area(d):
                g = poligono(a)
                if any(g.distance(linha(p)) < 2 for p in pela_curva):
                    continue
                m = g.pointOnSurface()
                if g.area() <= 50 or g.buffer(-.5, 2).isEmpty() or g.area() < 1000 and any(q.distance(g) < 40 for q in solto):
                    continue
                if any(m.distance(z) < 2 for z in repetido):
                    continue  # o vizinho do outro lado da linha já acusou o mesmo pedaço
                repetido.add(m)
                self._ap("P03", "erro", self._anel(g), c[:1], f"O polígono (cobter_vegetacao_a {y['fid']}) não segue as linhas: {g.area():.0f} m² " + ("a mais" if meu.contains(m) else "a menos") + ". Falta delimitador, ou o polígono está desatualizado", tipo="a")
        for x, l in zip(fs, dono):
            if not l and x["c"] and not x["agua"] and x["g"].area() > 50 and not any(x["g"].buffer(.1, 2).contains(m) for m in repetido):
                self._ap("P04", "erro", self._anel(x["g"]), x["c"][:1], f"Centroide sem polígono em cobter_vegetacao_a: {dec(x['g'].area() / 1e4, 2)} ha descobertos", tipo="a")

    # ============================================ terreno sujeito a inundação
    @staticmethod
    def _sobra(g, area=50, largura=1.0):
        """Partes de g que são erro de desenho, e não arredondamento."""
        return [p for a in partes_area(g.buffer(-largura / 2, 3).buffer(largura / 2, 3)) if (p := poligono(a)).area() > area]

    def _ch_tsi(self):
        """elemnat_terreno_sujeito_inundacao_a: todo brejo ou pântano coberto, água permanente fora, mínimo, atributo e coerência com sujeito_inundacao."""
        fs, area, par = self._faces(), self._area(), self.par["tsi"]["valor"]
        minimo, geo = self.minimo("area_min_mm2"), {}
        solto = [ponto(x["geom"]) for x in self._novos if x["cod"] in ("D01", "D02", "G03", "G04")]
        for k in self._de("T"):
            x = self.f[k]
            g = x["g"].intersection(area) if x["g"].isGeosValid() else x["g"].makeValid().intersection(area)
            if g.isEmpty() or g.area() < 1:
                continue
            geo[k], meio = g, dentro(max((poligono(p) for p in partes_area(g)), key=lambda p: p.area()))
            if not x["g"].isGeosValid():
                e = x["g"].validateGeometry(Qgis.GeometryValidationEngine.Geos)
                q = e[0].where() if e and e[0].hasWhere() else None
                self._ap("T06", "erro", (q.x(), q.y()) if q else meio, [k], "Terreno sujeito a inundação com contorno inválido: cruza ou toca a si mesmo")
            v = x["at"].get("visivel")
            if str(v) not in self.modelo["camadas"][TSI]["atributos"][0]["valores"]:
                self._ap("T07", "erro", meio, [k], "visivel: " + ("vazio" if v is None else "a preencher (9999)" if str(v) == "9999" else f"valor {v} fora do domínio"), campo="visivel")
            elif str(v) == "2":
                self._ap("T07", "conferir", meio, [k], "visivel: Não (2). O terreno sujeito a inundação não deve aparecer na carta?", campo="visivel")
            if x["g"].area() < minimo and x["g"].distance(self._borda_g) > .5:
                self._ap("T04", "erro", self._anel(g), [k], f"Terreno sujeito a inundação com {x['g'].area():.0f} m², menor que o mínimo de {minimo:.0f} m²", tipo="a")
            agua = g.intersection(G.une(self._agua)) if self._agua else QgsGeometry()
            for p in self._sobra(agua):
                self._ap("T02", "erro", self._anel(p), [k], f"Terreno sujeito a inundação por cima de massa d'água em {dec(p.area() / 1e4, 2)} ha: água permanente não entra", tipo="a")
        ks, junta = list(geo), collections.defaultdict(list)
        for i, a in enumerate(ks):
            for b in ks[i + 1:]:
                if geo[a].distance(geo[b]) > .05:
                    continue
                s = geo[a].intersection(geo[b])
                if s.area() > 10:
                    self._ap("T03", "erro", self._anel(s), [a, b], f"Terrenos sujeitos a inundação sobrepostos em {dec(s.area() / 1e4, 2)} ha: deixe um só", tipo="a")
                elif (c := contorno(geo[a]).intersection(geo[b].buffer(.05, 2))).length() > 1:
                    p = max(partes_linha(c), key=comprimento, default=None)
                    if p and self.f[a]["at"].get("visivel") == self.f[b]["at"].get("visivel"):
                        self._ap("T05", "erro", ponto_em(p, comprimento(p) / 2)[0], [a, b], "Terrenos sujeitos a inundação encostados, com os mesmos atributos: una num polígono só")
        tem = G.une(list(geo.values()))
        # todo brejo ou pântano coberto
        umidas = [x["g"] for x in fs if not x["agua"] and x["v"] in par["tipos"]]
        brejo = G.une_faces(umidas)
        nome = " ou ".join(self._nome_tipo(t) for t in par["tipos"])
        for g in self._junta_tsi(umidas):
            if g.area() < minimo and contorno(g).distance(self._borda_g) > .5 and (tem.isEmpty() or not g.intersects(tem)):
                continue  # o terreno não alcança o mínimo; a vegetação ficou por ser fechada por via ou rio
            falta = g if tem.isEmpty() else g.difference(tem)
            cs = [k for x in fs for k in x["c"] if x["v"] in par["tipos"] and g.contains(ponto(self.f[k]["p"]))]
            for p in self._sobra(falta):
                if p.area() < 1000 and any(q.distance(p) < 40 for q in solto):
                    continue
                self._ap("T01", "erro", self._anel(p), cs[:2], f"{nome} sem terreno sujeito a inundação por cima em {dec(p.area() / 1e4, 2)} ha: " +
                         ("crie o polígono" if p.area() > .95 * g.area() else "o contorno do terreno não acompanha o da vegetação"), tipo="a")
        # fora do brejo: precisa de fonte. Onde o tipo ainda não se sabe, espera a correção do centroide
        brejo = G.une([brejo] + [x["g"] for x in fs if not x["agua"] and x["v"] is None])
        for k, g in geo.items():
            obs = "; ".join(o for o in self.f[k]["obs"].split("; ") if o and o not in (nome, "banco"))
            seco = g if brejo.isEmpty() else g.difference(brejo)
            seco = seco.difference(G.une(self._agua)) if self._agua else seco  # por cima da água já é o T02
            for p in self._sobra(seco, 200, 5.0):
                if not obs or obs.startswith("imagem"):
                    self._ap("T09", "conferir", self._anel(p), [k], f"Terreno sujeito a inundação fora de {nome} em {dec(p.area() / 1e4, 2)} ha, " + (f"visto só na {obs[:90]}. Alaga mesmo?" if obs else "sem fonte em observacao: o que mostra que alaga?"), tipo="a")
            if self.ordem_da_fonte(obs) == 3 and "desenh" not in obs.lower():
                self._ap("T11", "erro", dentro(max((poligono(p) for p in partes_area(g)), key=lambda p: p.area())), [k], f"Contorno com fonte não oficial ({obs[:80]}): a geometria não pode ser copiada, só consultada. Desenhe pela imagem")
            d = self._longe_da_agua(g) if obs and not obs.startswith("imagem") and seco.area() > .5 * g.area() else None
            if d:
                self._ap("T10", "conferir", dentro(max((poligono(p) for p in partes_area(g)), key=lambda p: p.area())), [k],
                         "Terreno sujeito a inundação " + (f"a {d:.0f} m da" if d < 9999 else "sem") + " hidrografia: falta um rio, ou o terreno só alaga com a chuva?")
        # coerência com o atributo da vegetação
        for x in fs:
            if x["agua"] or x["v"] is None or x["v"] in (301, 150, 201):
                continue
            c = 0 if tem.isEmpty() else x["g"].intersection(tem).area() / x["g"].area()
            sim = x["inund"] == "1"
            if sim and c <= par["cobre"]:
                self._ap("T08", "erro", self.f[x["c"][0]]["p"], x["c"][:1], "sujeito_inundacao: Sim, mas não há terreno sujeito a inundação cobrindo o polígono: falta o terreno, ou o valor é Não", campo="sujeito_inundacao")
            elif c > par["cobre"] and x["inund"] == "2":
                self._ap("T08", "erro", self.f[x["c"][0]]["p"], x["c"][:1], f"sujeito_inundacao: Não, mas um terreno sujeito a inundação cobre {100 * c:.0f}% do polígono", campo="sujeito_inundacao")

    # ========================================================== imagem
    def _ch_imagem(self):
        fs, minimo, por = self._faces(), self.minimo("area_min_mm2"), collections.defaultdict(list)
        for x in fs:
            if x["v"] is not None and not x["agua"]:
                por[x["v"]].append(x["g"])
        vistos = []
        for t, anel, a, s in self._destoa(por.items()):
            g = poligono([anel])
            i = self._face_em(dentro(g))
            vistos.append(g)
            self._ap("I01", "conferir", self._anel(g), fs[i]["c"][:1] if i is not None else [], f"{ESTRUTURA[s][0].upper() + ESTRUTURA[s][1:]} em {dec(a / 1e4)} ha dentro de {self._nome_tipo(t)}: falta delimitador, ou o tipo está errado?", tipo="a")
        # medidas de cada face, longe da borda
        f, x0, y1 = self._celulas()
        f = f * np.array(self.par["pesos"]["valor"], np.float32)
        num = self._carimba({i + 1: dict(g=h) for i, x in enumerate(fs) if not (h := x["g"].buffer(-10, 2)).isEmpty()}, f.shape[:2], x0, y1)
        n = len(fs) + 1
        tot = np.bincount(num.ravel(), minlength=n)
        med = np.stack([np.bincount(num.ravel(), weights=f[:, :, j].ravel(), minlength=n) for j in range(f.shape[2])], 1) / np.maximum(tot, 1)[:, None]
        # a face inteira mostra outra coisa, mesmo que misturada
        e = self._estrutura()[0]
        for i, x in enumerate(fs, 1):
            espera = self.par["estrutura_esperada"]["valor"].get(str(x["v"]))
            if x["agua"] or not espera or tot[i] * V.CELULA ** 2 < minimo / 2 or any(g.intersection(x["g"]).area() > .3 * x["g"].area() for g in vistos):
                continue
            c = np.bincount(e[num == i], minlength=5)
            c = c / c.sum()
            if sum(c[espera]) < .3:
                c[espera] = 0
                if c.argmax() == 2 and 3 in espera:
                    continue  # pasto sujo e campo com arbusto dão isto o tempo todo
                vistos.append(x["g"])
                self._ap("I01", "conferir", self._anel(x["g"]), x["c"][:1], f"Polígono de {self._nome_tipo(x['v'])} em que a imagem mostra {ESTRUTURA[int(c.argmax())]} na maior parte: o tipo está errado?", tipo="a")
        # face com aspecto diferente do das outras do mesmo tipo
        for t in por:
            l = [i for i, x in enumerate(fs, 1) if x["v"] == t and not x["agua"] and tot[i] * V.CELULA ** 2 > minimo / 2]
            if len(l) < 5:
                continue
            m = np.median(med[l], 0)
            d = np.sqrt(((med[l] - m) ** 2).sum(1))
            for i, v in zip(l, d):
                if v > max(3 * np.median(d), .8) and not any(g.intersection(fs[i - 1]["g"]).area() > .3 * fs[i - 1]["g"].area() for g in vistos):
                    self._ap("I03", "conferir", self._anel(fs[i - 1]["g"]), fs[i - 1]["c"][:1], f"Polígono de {self._nome_tipo(t)} com aspecto diferente do dos outros {len(l) - 1} desse tipo na área: o tipo está certo?", tipo="a")
        # delimitador fora do lugar: junto dele, a imagem de um lado é a do outro
        ditas = {k for y in self.est["ap"] if y["cod"] in ("D03", "D04") and y["sit"] == "flag" for k in y["fs"]}

        def le(q):
            j, i = int((y1 - q[1]) / V.CELULA), int((q[0] - x0) / V.CELULA)
            return f[j, i] if 0 <= j < f.shape[0] and 0 <= i < f.shape[1] else None
        for k in self._de("L"):
            if k in ditas:
                continue
            p, L = self.f[k]["pts"], comprimento(self.f[k]["pts"])
            corre = []
            for s in np.arange(min(10, L / 2), L, 10.0):
                a, an = ponto_em(p, s)

                def lado(d):
                    return (a[0] + d * math.sin(an), a[1] - d * math.cos(an))
                ij = [self._face_em(lado(z * .4)) for z in (1, -1)]
                v = 0
                if None not in ij and fs[ij[0]]["v"] != fs[ij[1]]["v"] and None not in (fs[ij[0]]["v"], fs[ij[1]]["v"]) and min(tot[i + 1] for i in ij) > 100:
                    A, B = med[ij[0] + 1], med[ij[1] + 1]
                    if np.linalg.norm(A - B) > .7:
                        for z, meu, dele, i in ((1, A, B, ij[0]), (-1, B, A, ij[1])):
                            q = [le(lado(z * d)) for d in (14, 24)]
                            if all(self._face_em(lado(z * d)) == i for d in (14, 24)) and all(o is not None and np.linalg.norm(o - dele) < .6 * np.linalg.norm(o - meu) for o in q):
                                v = z
                corre.append((s, v))
            atual, melhor, sinal = [], [], 0
            for s, v in corre:
                atual = (atual + [s] if atual and v == sinal else [s]) if v else []
                sinal = v
                melhor = max(melhor, atual, key=len)
            if len(melhor) >= 6:
                self._ap("I02", "conferir", recorta(p, melhor[0], melhor[-1]), [k], f"Delimitador parece fora do lugar em uns {len(melhor) * 10} m: a imagem ao lado dele é a do outro tipo", tipo="l")

    def _meio(self, k):
        x = self.f[k]
        if x["letra"] == "C":
            return x["p"]
        if x["letra"] == "T":
            return dentro(max((poligono(p) for p in partes_area(x["g"])), key=lambda g: g.area()))
        L = comprimento(x["pts"])
        c = [ponto_em(x["pts"], L * s)[0] for s in (.5, .4, .6, .25, .75, .1, .9)]
        return next((q for q in c if self._dentro(q)), c[0])
