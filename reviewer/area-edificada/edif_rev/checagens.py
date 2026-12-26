# -*- coding: utf-8 -*-
"""As checagens. Cada uma chama _ap(); 'erro' vira flag direto, 'conferir' passa pela triagem de quem olha a imagem."""
import collections
import math

import numpy as np
from qgis.core import QgsExpression, QgsExpressionContext, QgsExpressionContextUtils, QgsFeature, QgsField, QgsFields, QgsGeometry, NULL

from . import faces as G
from . import imagem as V
from .comum import NOMES, TIPO, dec
from .faces import comprimento, contorno, linha, partes_area, poligono, ponto, ponto_em, recorta, vertices

PERTO = 30.0     # metros: ponta a até esta distância da linha vizinha é ligação esquecida; a face é remontada como se ligasse
ENCOSTA = .02    # metros: abaixo disto a ponta está na linha


def giro(a, b, c):
    """Mudança de rumo em b, em graus, com sinal."""
    t = math.atan2(c[1] - b[1], c[0] - b[0]) - math.atan2(b[1] - a[1], b[0] - a[0])
    return math.degrees((t + math.pi) % (2 * math.pi) - math.pi)


class Checagens:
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
        """[dict(g, c=[centroides], agua)], já com as pontas curtas ligadas, para um erro não esconder os outros."""
        if self._fs is None:
            ls = [p for _, p in self._limites()] + [self.f[k]["pts"] for k in self._de("L")]
            self._pt = self._pontas()
            for _, q, _, z, _, t in self._pt:
                if t == "curta":
                    a = math.atan2(z[1] - q[1], z[0] - q[0])  # passa 5 cm da linha, para o cruzamento existir
                    ls.append([q, (z[0] + .05 * math.cos(a), z[1] + .05 * math.sin(a))])
            gs = G.monta(ls, self._area())
            self._fs = []
            for g in gs:
                c = g.pointOnSurface()
                self._fs.append(dict(g=g, c=[], agua=any(m.contains(c) for m in self._masc)))
            self._ind = G.indice(gs)
            self._soltos = []
            for k in self._de("C"):
                i = self._face_em(self.f[k]["p"])
                if i is None:
                    self._soltos.append(k)
                else:
                    self._fs[i]["c"].append(k)
        return self._fs

    def _face_em(self, p):
        g = ponto(p)
        return next((i for i in self._ind.intersects(g.boundingBox()) if self._fs[i]["g"].contains(g)), None)

    def _mancha(self):
        return G.une_faces([x["g"] for x in self._faces() if x["c"] and not x["agua"]])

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
                alvo = "à moldura" if nome == "moldura" else f"ao delimitador {nome[1:]}" if nome[0] == "L" else f"à linha de {nome}"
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
                sit = [(bool(self._fs[i]["c"]), {str(self.f[c]["at"].get("assentamento_precario")) for c in self._fs[i]["c"]} if len(self._fs[i]["c"]) == 1 else None) for i in ij]
                if sit[0][0] == sit[1][0] and (sit[0][1] == sit[1][1] or None in (sit[0][1], sit[1][1])):
                    ruim, onde = ruim + 1, onde or (a, sit[0][0])
            if ruim and ruim >= .3 * faz and not (k in com_ponta and all(t == "longe" for j, _, _, _, _, t in self._pt if j == k)):
                self._ap("D03", "erro", onde[0], [k], f"Delimitador que não separa nada em uns {ruim * 10} m: " + ("há centroide dos dois lados" if onde[1] else "não há centroide em nenhum dos lados") + ". Sobra o delimitador, ou o centroide de um lado está errado")

    # ====================================================== centroides
    def _ch_centroides(self):
        fs = self._faces()
        for k in self._soltos:
            if self._dentro(self.f[k]["p"]):
                self._ap("C03", "erro", self.f[k]["p"], [k], "Centroide em cima de uma linha: não cai dentro de polígono nenhum")
        for x in fs:
            if x["agua"]:
                for k in x["c"]:
                    self._ap("C04", "erro", self.f[k]["p"], [k], "Centroide dentro de massa d'água ou de área sem dados")
                continue
            for k in x["c"]:
                d = contorno(x["g"]).distance(ponto(self.f[k]["p"]))
                if d < .1:
                    self._ap("C03", "erro", self.f[k]["p"], [k], "Centroide em cima de uma linha: não se sabe de que polígono ele é")
                elif d < 1 and x["g"].area() > 400:
                    self._ap("C03", "conferir", self.f[k]["p"], [k], f"Centroide a {dec(d, 2)} m da linha: ajuste pequeno troca o polígono dele")
            if len(x["c"]) > 1:
                v = {str(self.f[k]["at"].get("assentamento_precario")) for k in x["c"]}
                self._ap("C02", "erro", self.f[x["c"][-1]]["p"], x["c"], f"{len(x['c'])} centroides no mesmo polígono" + (", com atributos diferentes" if len(v) > 1 else "") + ": deixe um, ou falta delimitador entre eles")
        minimo, mask = self.minimo("furo_min_mm2"), G.une(self._masc) if self._masc else QgsGeometry()
        m = self._mancha()
        self._vaz = []
        for h in G.furos(m):
            seco = h if mask.isEmpty() else h.difference(mask)
            if seco.isEmpty() or seco.area() < 5:
                continue
            self._vaz.append(h)
            pequeno = h.area() < minimo
            self._ap("C01" if pequeno else "C06", "erro" if pequeno else "conferir", self._anel(h), [], f"Furo de {h.area():.0f} m² na área edificada: " + (
                "falta centroide neste polígono" if pequeno else "falta centroide, ou é vazio de verdade (parque, campo, terreno)?"), tipo="a")
            if not pequeno:  # pedaço pequeno na beira do vazio grande: costuma ser quadra ou canteiro esquecido
                for x in fs:
                    if not x["c"] and not x["agua"] and 5 < x["g"].area() < minimo and h.buffer(.1, 2).contains(x["g"].pointOnSurface()):
                        self._ap("C07", "conferir", self._anel(x["g"]), [], f"Polígono de {x['g'].area():.0f} m² sem centroide, encostado num vazio grande: faz parte do vazio, ou foi esquecido?", tipo="a")
        minimo = self.minimo("area_min_mm2")
        for p in partes_area(m):
            g = poligono(p)
            if g.area() < minimo and contorno(g).distance(self._borda_g) > .5:
                self._ap("M01", "erro", self._anel(g), [k for k in self._de("C") if g.contains(ponto(self.f[k]["p"]))][:3],
                         f"Área edificada isolada de {g.area():.0f} m², menor que o mínimo de {minimo:.0f} m²: represente as edificações, sem a mancha", tipo="a")

    # ======================================================= atributos
    def _ch_atributos(self):
        d = self.modelo["camadas"]["centroide_area_edificada_p"]
        campos = QgsFields()
        for a in d["atributos"]:
            campos.append(QgsField(a["nome"], TIPO[a["tipo"].split("(")[0]]))
        ctx = QgsExpressionContext()
        ctx.appendScopes(QgsExpressionContextUtils.globalProjectLayerScopes(None))
        ctx.setFields(campos)
        fs = self._faces()
        for k in self._de("C"):
            at, ruim = self.f[k]["at"], set()
            if not self._dentro(self.f[k]["p"]):
                continue
            q = QgsFeature(campos)
            for i, a in enumerate(d["atributos"]):
                v = at.get(a["nome"])
                q.setAttribute(i, v if v is not None else NULL)
                if a["obrigatorio"] and str(v) not in a["valores"]:
                    ruim.add(a["nome"])
                    self._ap("A01", "erro", self.f[k]["p"], [k], f"{a['nome']}: " + ("vazio" if v is None else "a preencher (9999)" if str(v) == "9999" else f"valor {v} fora do domínio") + ". Use Sim (1) ou Não (2)", campo=a["nome"])
            ctx.setFeature(q)
            for r in d["regras"]:
                if r["atributo"] not in ruim and QgsExpression(r["regra"]).evaluate(ctx):
                    self._ap("A02", "erro", self.f[k]["p"], [k], r["descricao"], campo=r["atributo"])
        # assentamento precário isolado entre quadras que não são
        sim = [x for x in fs if any(str(self.f[k]["at"].get("assentamento_precario")) == "1" for k in x["c"])]
        for x in sim:
            viz = [y for y in fs if y is not x and y["c"] and y["g"].distance(x["g"]) < .1]
            if viz and all(str(self.f[y["c"][0]]["at"].get("assentamento_precario")) == "2" for y in viz):
                k = x["c"][0]
                self._ap("A03", "conferir", self.f[k]["p"], [k], "assentamento_precario: Sim (1), mas todos os polígonos vizinhos têm Não (2). Qual é a fonte?", campo="assentamento_precario")

    # ========================================================== imagem
    def _ch_imagem(self):
        m, x0, y1 = self._mancha_imagem()
        fs, minimo, geo = self._faces(), self.minimo("area_min_mm2"), (x0, V.CELULA, 0, y1, 0, -V.CELULA)
        num = self._carimba({i + 1: x for i, x in enumerate(fs)}, m.shape, x0, y1)
        n = len(fs) + 1
        tot, sim = np.bincount(num.ravel(), minlength=n), np.bincount(num.ravel(), weights=m.ravel(), minlength=n)
        parte = [float(sim[i] / tot[i]) if tot[i] else None for i in range(n)]
        ja, com = np.zeros(n, bool), np.zeros(n, bool)
        # o que as regras já acusaram não é perguntado de novo
        ditas = {f for y in self.est["ap"] if y["cod"] in ("D03", "D04", "M01") and y["sit"] == "flag" for f in y["fs"]}
        for i, x in enumerate(fs, 1):
            com[i] = bool(x["c"]) or x["agua"]
            if x["agua"] or parte[i] is None or any(h.buffer(.1, 2).contains(x["g"].pointOnSurface()) for h in self._vaz_atual()):
                ja[i] = not x["c"]
                continue
            a = x["g"].area()
            if not x["c"] and parte[i] >= .5 and a > 1500:
                ja[i] = True
                self._ap("I01", "conferir", self._anel(x["g"]), [], f"Polígono de {dec(a / 1e4)} ha com construção em {parte[i]:.0%} e sem centroide: falta marcar como área edificada?", tipo="a")
            elif x["c"] and not set(x["c"]) & ditas and parte[i] <= .25 and a > minimo / 2:
                ja[i] = True
                self._ap("I02", "conferir", self._anel(x["g"]), x["c"][:1], f"Polígono de {dec(a / 1e4)} ha marcado como área edificada, com construção em só {parte[i]:.0%}: é edificado?", tipo="a")
        area = num > 0
        for z, cod, t in ((m & area & ~com[num] & ~ja[num], "I03", "Conjunto de construções de {} m² fora da área edificada: falta delimitar?"),
                          (~m & area & com[num] & ~ja[num], "I04", "Vazio de {} m² dentro da área edificada: falta delimitar?")):
            mancha = self._mancha()
            for p in V.poligonos(V.abre(z, 4 if cod == "I04" else 1), geo, minimo / 4):
                g = poligono(p)
                # encostado na mancha, basta um quarto do mínimo: a quadra se junta à área que já existe
                if g.area() >= (minimo if cod == "I04" else minimo / 4 if g.distance(mancha) < 15 else minimo / 2):
                    self._ap(cod, "conferir", self._anel(g), [], t.format(round(g.area())), tipo="a")
        # de um lado e do outro do delimitador
        for k in self._de("L"):
            if k in ditas:
                continue
            p, corre = self.f[k]["pts"], dict(I05=[], I06=[])
            L = comprimento(p)
            for s in np.arange(min(10, L / 2), L, 10.0):
                a, an = ponto_em(p, s)
                n_ = (math.sin(an), -math.cos(an))
                ij = [self._face_em((a[0] + z * .4 * n_[0], a[1] + z * .4 * n_[1])) for z in (1, -1)]
                if None in ij or bool(fs[ij[0]]["c"]) == bool(fs[ij[1]]["c"]):
                    continue
                z = 1 if fs[ij[0]]["c"] else -1  # lado edificado

                def tem(d):
                    j, i = int((y1 - a[1] - z * d * n_[1]) / V.CELULA), int((a[0] + z * d * n_[0] - x0) / V.CELULA)
                    return 0 <= j < m.shape[0] and 0 <= i < m.shape[1] and bool(m[j, i])
                corre["I05"].append((s, tem(-12) and tem(-20)))
                corre["I06"].append((s, not any(tem(d) for d in (12, 20, 28, 36))))
            for cod, t in (("I05", "Delimitador parece deixar casas de fora em uns {} m"), ("I06", "Delimitador parece folgado: uns {} m sem construção do lado de dentro")):
                l, atual, melhor = corre[cod], [], []
                for s, v in l:
                    atual = atual + [s] if v and (not atual or s - atual[-1] < 11) else [s] if v else []
                    melhor = max(melhor, atual, key=len)
                if len(melhor) >= 5:
                    self._ap(cod, "conferir", recorta(p, melhor[0], melhor[-1]), [k], t.format(len(melhor) * 10), tipo="l")

    def _vaz_atual(self):
        if getattr(self, "_vaz", None) is None:
            mask = G.une(self._masc) if self._masc else QgsGeometry()
            self._vaz = [h for h in G.furos(self._mancha()) if mask.isEmpty() or h.difference(mask).area() > 5]
        return self._vaz

    # ======================================================== polígono
    def _ch_poligonos(self):
        """cobter_area_edificada_a, se houver: dois polígonos um sobre o outro."""
        i = self.est["camadas"].get("cobter_area_edificada_a")
        if not i:
            return
        c, gs = self._camada(i), []
        t = self._tr(c.crs(), self.est["crs"])
        for f in c.getFeatures():
            g = QgsGeometry(f.geometry())
            g.transform(t)
            gs.append((f.id(), g))
        for n, (a, g) in enumerate(gs):
            for b, h in gs[n + 1:]:
                if not g.boundingBox().intersects(h.boundingBox()):
                    continue
                x = g.intersection(h).intersection(self._area())
                if x.area() > 10:
                    self._ap("P01", "erro", self._anel(x), [], f"Polígonos de área edificada sobrepostos em {dec(x.area() / 1e4, 2)} ha (cobter_area_edificada_a {a} e {b}): deixe um só", tipo="a")

    def _poligono_do_banco(self):
        """Compara cobter_area_edificada_a, se houver, com o que as linhas e centroides formam hoje. É aviso: quem refaz esse polígono é o DSGTools."""
        i = self.est["camadas"].get("cobter_area_edificada_a")
        if not i:
            return "sem camada"
        c = self._camada(i)
        t, gs = self._tr(c.crs(), self.est["crs"]), []
        for f in c.getFeatures():
            g = QgsGeometry(f.geometry())
            g.transform(t)
            gs.append(g)
        if not gs:
            return "camada vazia"
        u = G.une(gs).intersection(self._area())
        if sum(g.intersection(self._area()).area() for g in gs) - u.area() > 10:
            return "polígonos sobrepostos: veja as flags P01"
        d = u.symDifference(self._mancha()).area()
        return f"difere em {dec(d / 1e4, 2)} ha do que as linhas e os centroides formam: refaça-o no DSGTools depois da correção" if d > 10 else "igual ao que as linhas e os centroides formam"

    def _meio(self, k):
        x = self.f[k]
        if x["letra"] == "C":
            return x["p"]
        L = comprimento(x["pts"])
        c = [ponto_em(x["pts"], L * s)[0] for s in (.5, .4, .6, .25, .75, .1, .9)]
        return next((q for q in c if self._dentro(q)), c[0])
