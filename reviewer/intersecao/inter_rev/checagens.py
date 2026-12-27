# -*- coding: utf-8 -*-
"""Checagens do revisor de interseção. Cada uma só anota em self._novos; quem grava as flags é revisor.py."""
import collections
import math
import re
import unicodedata

from .comum import BUEIRO, ELE, FER, NIV, NIVEL, NOMES, PONTES, VAUS, VIA, dec, familia, inteiro
from .base import limpo
from .geometria import comprimento, linha, ponto, ponto_em

CAMPOS_VIA = ("tipo_elemento_viario", "nome_elemento_viario", "posicao_pista_elemento_viario", "material_construcao_elemento_viario")


def _simples(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


class Checagens:
    def _ap(self, cod, grav, x, desc, fs=(), campo=None):
        """x: um ponto, uma linha ou uma obra (usa o meio dela)."""
        if isinstance(x, dict):
            fs = fs or self._fs(x)
            x = x["linha"][0] if len(x["linha"]) == 1 else ponto_em(x["linha"], comprimento(x["linha"]) / 2)[0]
        t = "p" if isinstance(x[0], (int, float)) else "l"
        self._novos.append(dict(cod=cod, grav=grav, tipo=t, geom=list(x) if t == "p" else [list(q) for q in x], fs=list(fs), campo=campo, desc=desc))

    @staticmethod
    def _fs(o):
        """Feições em que a obra está gravada."""
        d = o["db"]
        return d.get("via", []) + ([d["ele"]] if "ele" in d else []) + d.get("hid", []) + ([d["niv"]] if "niv" in d else [])

    @staticmethod
    def _g(o):
        return linha(o["linha"]) if len(o["linha"]) > 1 else ponto(o["linha"][0])

    # ========================================================== geometria
    def _ch_geometria(self):
        c = self._area().centroid().asPoint()
        for cam, fid in self.sem_geometria:
            self._ap("G01", "erro", (c.x(), c.y()), f"{cam}, feição {fid}, sem geometria: apagar ou refazer (a flag está no centro da área)", [f"{cam} {fid}"])
        nossas = {k for o in self.O for k in self._fs(o)}
        por = collections.defaultdict(list)
        for v in [v for d in self.L.values() for v in d.values()] + list(self.E.values()):
            por[v["cam"], v["uid"]].append(v)
            if v["k"] in nossas and v["partes"] > 1:
                self._ap("G03", "erro", self._meio(v["pts"]), f"Feição da obra com {v['partes']} partes separadas: uma feição por obra", [v["k"]])
        for n in self.N:
            por[NIV, n["uid"]].append(n)
        for (_, u), l in por.items():
            if (not u or len(l) > 1) and any(v["k"] in nossas for v in l):
                for v in ([v for v in l if v["k"] in nossas] if not u else [v for v in l if v["k"] in nossas][:1]):
                    o = [w["k"] for w in l if w is not v]
                    self._ap("G05", "erro", v["p"] if "p" in v else self._meio(v["pts"]), f"Campo id repetido com {', '.join(o[:3])}" if u else "Campo id vazio", [v["k"]] + (o[:3] if u else []), campo="id")
        for cam in {v["cam"] for d in self.L.values() for v in d.values() if v["k"] in nossas} | {v["cam"] for v in self.E.values() if v["k"] in nossas}:  # repetido com feição de fora da área ou sem geometria
            camada = self._id_camada(cam)
            conta = collections.Counter(str(limpo(f["id"]) or "") for f in camada.getFeatures()) if "id" in camada.fields().names() else {}
            for (c, u), l in por.items():
                if c == cam and u and len(l) == 1 and l[0]["k"] in nossas and conta.get(u, 0) > 1:
                    self._ap("G05", "erro", self._meio(l[0]["pts"]), "Campo id repetido com feição fora da área ou sem geometria", [l[0]["k"]], campo="id")

    @staticmethod
    def _meio(p):
        return ponto_em(p, comprimento(p) / 2)[0]

    # ========================================================= cruzamentos
    def _ch_cruzamentos(self):
        sem = []
        orfa = {id(o) for o in self.O if o["tipo"] == BUEIRO and "ele" not in o["db"] and comprimento(o["linha"]) > self._v("bueiro_longo_m")}  # rio inteiro marcado em galeria: não resolve cruzamento
        for x in self.C:
            l = [o for o in self.O if id(o) not in orfa and self._cobre(o, x)]
            outra = self._de_outra_subfase(x)
            quem = self._quem(x)
            if x["t"] == "N":
                if outra and l:
                    self._ap("C04", "erro", x["p"], f"Passagem em nível onde há {self._nome(outra)}: as linhas não se cruzam no mesmo nível", self._fs(l[0]))
                elif not outra and not l:
                    self._ap("C03", "conferir", x["p"], f"Via cruza ferrovia no chão e não há passagem em nível ({quem})", x["vias"] + x["hs"])
                elif len(l) > 1:
                    self._ap("C06", "erro", x["p"], "Duas passagens em nível no mesmo cruzamento", [k for o in l for k in self._fs(o)])
                continue
            if not l:
                if outra in (301, 302) and not self._outra_via_embaixo(x):
                    self._ap("C12", "conferir", x["p"], f"Está como {self._nome(outra)}, mas o que passa embaixo é água, sem outra via: deveria ser ponte ou bueiro", x["vias"], campo="tipo_elemento_viario")
                elif not outra:
                    sem.append(x)
            fs = collections.Counter(familia(o["tipo"]) for o in l)
            if len(l) > 1:
                self._ap("C06", "erro", x["p"], "Duas obras no mesmo cruzamento: " + " e ".join(NOMES[o["tipo"]] for o in l) + ("" if len(fs) > 1 else ", repetida"), [k for o in l for k in self._fs(o)])
        folga, usados = self.par["fonte_perto_m"]["valor"], []
        for o in self.O:
            t, g = o["tipo"], self._g(o)
            if t == NIVEL:
                if not any(self._cobre(o, x) for x in self.C if x["t"] == "N"):
                    self._ap("C04", "erro", o, "Passagem em nível fora do cruzamento de via com ferrovia")
                continue
            n = comprimento(o["linha"])
            agua = [x for x in self.C if x["t"] == "A" and self._cobre(o, x)]
            if t == BUEIRO:
                if "ele" in o["db"] and not any(self._perto(m, g, .05) for m in "RF"):
                    self._ap("C05", "erro", o, "O bueiro não passa por baixo de nenhuma via nem ferrovia")
                if n > self._v("bueiro_longo_m") + .5 and id(o) not in orfa:
                    self._ap("C08", "conferir", o, f"Bueiro de {n:.0f} m: a drenagem passa mesmo por baixo o tempo todo?")
                self._ch_bueiro(o, g)
                continue
            if not agua:
                toca = bool(self._perto("H", g, .5)) or not self._massa.isEmpty() and self._massa.distance(g) < .5
                perto = sorted((g.distance(ponto(x["p"])), i) for i, x in enumerate(sem) if x["m"] == o["m"])
                if toca:  # começa ou acaba no meio da água
                    self._ap("C08", "erro", o, f"{self._nome(t)} não vai de uma margem à outra: não cobre a água que a via cruza")
                    usados += [i for d, i in perto if d < folga or sem[i]["agua"] and g.distance(linha(sem[i]["agua"])) < 1]
                elif perto and perto[0][0] < 3 * folga:
                    usados.append(perto[0][1])
                    self._ap("C08", "erro", o, f"{self._nome(t)} fora do lugar: o cruzamento com a água está a {perto[0][0]:.0f} m e ficou sem obra", self._fs(o) + sem[perto[0][1]]["vias"])
                elif any(g.crosses(v["g"]) for m in "RF" for v in self._perto(m, g)) and t in PONTES:
                    self._ap("C02", "conferir", o, f"{self._nome(t)} sobre outra via e sem água embaixo: deveria ser viaduto", campo="tipo_elemento_viario")
                else:
                    self._ap("C02", "conferir", o, f"{self._nome(t)} sem drenagem nem massa d'água embaixo: a obra não existe, ou falta a drenagem")
                continue
            for x in agua:
                if x["agua"]:
                    a = comprimento(x["agua"])
                    falta = linha(x["agua"]).difference(g.buffer(.3, 4)).length()
                    if falta > .5 and self._em_aterro(g, a):
                        self._ap("C08", "conferir", o, f"{self._nome(t)} cobre o eixo do rio, mas não os {a:.0f} m de água: o resto é aterro?")
                    elif falta > .5:
                        self._ap("C08", "erro", o, f"{self._nome(t)} não vai de uma margem à outra: faltam {falta:.0f} m dos {a:.0f} m de água")
                    elif n > a + 60 and n > 2 * a:
                        self._ap("C08", "conferir", o, f"{self._nome(t)} de {n:.0f} m para {a:.0f} m de água: conferir as pontas")
            if not any(x["agua"] for x in agua):
                if n > 60 and t != 101:
                    self._ap("C08", "conferir", o, f"{self._nome(t)} de {n:.0f} m sobre drenagem de uma linha só: conferir as pontas")
                elif n < self._v("ponte_min_m") - .05 and t in PONTES:
                    self._ap("C08", "conferir", o, f"Ponte de {dec(n)} m: menor que isso costuma ser bueiro")
        for i, x in enumerate(sem):
            if i not in usados:
                self._ap("C01", "conferir", x["p"], f"Cruzamento com água sem ponte, bueiro nem vau ({self._quem(x)})" + (f"; {x['aviso']}" if x["aviso"] else ""), x["vias"] + x["hs"])
        self._ch_pontas()
        self._ch_vertices()
        self._ch_classe()

    def _nome(self, t):
        return {102: "passagem sob via", 301: "passagem elevada", 302: "viaduto"}.get(t, NOMES.get(t, str(t))).capitalize()

    def _outra_via_embaixo(self, x):
        """O viaduto que cruza a água também passa sobre outra via ou ferrovia?"""
        for k in x["vias"]:
            m, v = k[0], self.L[k[0]][k]
            grupo, fila = {k}, [v]
            while fila:  # o viaduto inteiro, que pode estar em vários trechos seguidos
                w = fila.pop()
                for u in self._perto(m, w["g"], .05):
                    if u["k"] not in grupo and inteiro(u["at"].get("tipo_elemento_viario")) == inteiro(v["at"].get("tipo_elemento_viario")):
                        grupo.add(u["k"])
                        fila.append(u)
            for q in grupo:
                g = self.L[m][q]["g"]
                if any(g.crosses(u["g"]) for n in "RF" for u in self._perto(n, g) if u["k"] not in grupo):
                    return True
        return False

    def _ch_bueiro(self, o, g):
        d = o["db"]
        em_cima = sum(v["g"].intersection(g.buffer(.5, 4)).length() for v in self._perto("H", g, .5))
        n = comprimento(o["linha"])
        if "ele" not in d:
            self._ap("C09", "erro", o, "Drenagem marcada como em galeria ou bueiro, e não há a linha do bueiro (501) em infra_elemento_viario_l")
        elif self._perto("H", g, 0) and em_cima < .8 * n:
            self._ap("C09", "erro", o, "A linha do bueiro não corre em cima da drenagem")
        elif not self._perto("H", g, 0) and (self._massa.isEmpty() or self._massa.distance(g) > 1):
            self._ap("C02", "conferir", o, "Bueiro sem drenagem: a obra não existe, ou falta a drenagem")
        elif em_cima > .8 * n and self._v("galeria_na_drenagem"):
            hs = [v for v in self.L["H"].values() if inteiro(v["at"].get("em_galeria_bueiro")) == 1 and v["g"].intersection(g.buffer(.5, 4)).length() > .5]
            certo = sum(v["g"].intersection(g.buffer(.5, 4)).length() for v in hs)
            if certo < .9 * n:
                self._ap("C09", "erro", o, "O trecho de drenagem dentro do bueiro não está com em_galeria_bueiro = Sim", campo="em_galeria_bueiro")
            elif sum(comprimento(v["pts"]) for v in hs) > 1.3 * n + 2:
                self._ap("C09", "erro", o, f"O trecho de drenagem em galeria tem {sum(comprimento(v['pts']) for v in hs):.0f} m e o bueiro {n:.0f} m: dividir a drenagem nas pontas do bueiro", campo="em_galeria_bueiro")

    def _ch_pontas(self):
        """Regra oficial: a ponta do trecho com obra encosta num trecho sem obra."""
        for m, campo in (("R", "tipo_elemento_viario"), ("F", "tipo_elemento_viario"), ("H", "em_galeria_bueiro")):
            pontas = [(p, inteiro(v["at"].get(campo)), v["k"]) for v in self.L[m].values() for p in (v["pts"][0], v["pts"][-1])]
            for o in self.O:
                ks = [k for k in o["db"].get("hid" if m == "H" else "via", []) if k[0] == m]
                if not ks:
                    continue
                if m == "H" and "ele" not in o["db"]:
                    continue
                L = [self.L[m][k]["pts"] for k in ks]
                for p in (q for l in L for q in (l[0], l[-1])):
                    aqui = [(z, k) for q, z, k in pontas if math.dist(p, q) < .01]
                    if self._borda(p) < 1 or len({k for _, k in aqui} & set(ks)) > 1 or any(z in ((2, None) if m == "H" else (97, 9999, None)) for z, _ in aqui):
                        continue
                    solta = len(aqui) == 1
                    perto = min((math.dist(p, q) for q, _, k in pontas if k not in ks), default=99)
                    self._ap("C07", "erro" if not solta or perto < 5 else "conferir", p, "A obra acaba solta: a ponta não encosta no trecho seguinte" + (f", que está a {dec(perto)} m" if perto < 5 else "") if solta else "A ponta da obra encosta só em trecho que também tem obra", ks)

    def _ch_vertices(self):
        """Regra oficial: linhas que se cruzam têm um vértice comum no cruzamento."""
        for x in self.C:
            if not any(self._cobre(o, x) for o in self.O) and (x["t"] == "A" or self._de_outra_subfase(x)):
                continue
            for a in x["vias"]:
                for b in x["hs"]:
                    v, w = self.L[a[0]][a], self.L[b[0]][b]
                    g = v["g"].intersection(w["g"])
                    for q in g.asGeometryCollection() if g.isMultipart() else [g]:
                        if not q.isEmpty() and q.type().value == 0:
                            p = (q.asPoint().x(), q.asPoint().y())
                            if self._dentro(p) and not all(any(math.dist(p, z) < .002 for z in u["pts"]) for u in (v, w)):
                                self._ap("C11", "erro", p, "Falta o vértice comum no cruzamento das duas linhas", [a, b])

    def _ch_classe(self):
        """Obra no trecho de via e em infra_elemento_viario_l: a 1.4 pede nos dois lugares; a 2.0, só na via."""
        dois = self._v("grava_nos_dois_lugares")[self.est["modelo"]]
        for o in self.O:
            if o["tipo"] in (BUEIRO, NIVEL, 601, 602):
                continue
            if "via" not in o["db"]:
                outra = [k for m in "RF" for v in self._perto(m, self._g(o), .5) if v["g"].intersection(self._g(o).buffer(.5, 4)).length() > 1 for k in [v["k"]]]
                self._ap("C10", "erro", o, f"{self._nome(o['tipo'])} só em infra_elemento_viario_l: falta preencher tipo_elemento_viario no trecho " + ("da via" if outra else "de via, que não passa por aqui"), self._fs(o) + outra)
            elif dois and "ele" not in o["db"]:
                self._ap("C10", "erro", o, f"{self._nome(o['tipo'])} só no trecho de via: a EDGV Topo 1.4 pede também a linha em infra_elemento_viario_l")
            elif not dois and "ele" in o["db"]:
                self._ap("C10", "erro", o, f"{self._nome(o['tipo'])} repetida em infra_elemento_viario_l: na EDGV Topo 2.0 ela fica só no trecho de via")

    # =========================================================== atributos
    def _ch_atributos(self):
        nossas = {k: o for o in self.O for k in self._fs(o)}
        for v in [*self.L["R"].values(), *self.L["F"].values(), *self.E.values()]:
            t = inteiro(v["at"].get("tipo" if v["cam"] == ELE else "tipo_elemento_viario"))
            if t in (301, 302, 102) or t == 101 and v["k"] not in nossas:
                continue  # de outra subfase
            m = self._meio(v["pts"])
            if not self._dentro(m):
                continue
            for campo, texto, grau in self._erros_de_atributo(v["cam"], v["at"]):
                if v["cam"] != ELE and campo not in CAMPOS_VIA:
                    continue
                cod = "A03" if grau == "incomum" else "A01" if "sem preencher" in texto or "domínio" in texto else "A02"
                self._ap(cod, "erro" if grau == "erro" else "conferir", m, texto, [v["k"]], campo=campo)
            if v["cam"] == FER and t is not None and v["at"].get("posicao_relativa") is not None:
                pr = inteiro(v["at"]["posicao_relativa"])
                if t in PONTES and pr != 3 or t == 101 and pr != 6:
                    self._ap("A02", "erro", m, f"posicao_relativa da ferrovia deve ser {'Elevado (3)' if t in PONTES else 'Subterrâneo (6)'} n{'a ponte' if t in PONTES else 'o túnel'}", [v["k"]], campo="posicao_relativa")
                elif t == 97 and pr in (3, 6):
                    self._ap("A02", "conferir", m, f"posicao_relativa {'Elevado' if pr == 3 else 'Subterrâneo'} em ferrovia sem obra", [v["k"]], campo="posicao_relativa")
            if v["cam"] == VIA and t in VAUS and inteiro(v["at"].get("revestimento")) == 3:
                self._ap("A03", "conferir", m, "Vau em via pavimentada", [v["k"]], campo="tipo_elemento_viario")
        for v in self.L["H"].values():
            e = v["at"].get("em_galeria_bueiro")
            if (e is None or inteiro(e) not in (1, 2)) and self._dentro(self._meio(v["pts"])) and "em_galeria_bueiro" in v["at"]:
                self._ap("A01", "erro", self._meio(v["pts"]), "em_galeria_bueiro sem preencher" if e in (None, 9999) else f"em_galeria_bueiro = {e} não existe no domínio", [v["k"]], campo="em_galeria_bueiro")
        for o in self.O:  # a mesma obra nos dois lugares
            if "via" in o["db"] and "ele" in o["db"]:
                a, b = self.L[o["db"]["via"][0][0]][o["db"]["via"][0]]["at"], self.E[o["db"]["ele"]]["at"]
                for x, y in (("nome_elemento_viario", "nome"), ("material_construcao_elemento_viario", "material_construcao")):
                    if (a.get(x) or None) != (b.get(y) or None):
                        self._ap("A02", "erro", o, f"{y}: {a.get(x)} no trecho de via e {b.get(y)} em infra_elemento_viario_l", campo=y)

    # ============================================================== fontes
    def _ch_fontes(self):
        """Tipo, nome e material contra as fontes, da mais para a menos prioritária: a que vem depois não contesta o que a anterior já disse. Fonte não é verdade: tudo é para conferir."""
        folga, com_nome, com_material, com_tipo = self._v("fonte_perto_m"), set(), set(), set()
        for s in sorted(self.est["fontes"], key=lambda x: x["ordem"]):
            g = linha(s["linha"]) if len(s["linha"]) > 1 else ponto(s["p"])
            perto = sorted((self._g(o).distance(g), i) for i, o in enumerate(self.O) if self._g(o).distance(g) <= folga)
            igual = [self.O[i] for _, i in perto if familia(self.O[i]["tipo"]) == familia(s["tipo"])]
            cz = [x for x in self.C if self._fonte_em(s, x)]
            if igual:
                o = igual[0]
                com_tipo.add(id(o))
                if s["nome"] and id(o) not in com_nome:
                    if _simples(o["at"].get("nome")) != _simples(s["nome"]):
                        self._ap("F03", "conferir", o, f"nome: está {o['at'].get('nome') or 'vazio'}, e o {s['fonte']} traz {s['nome']}", campo="nome")
                    com_nome.add(id(o))
                if s["material"] and id(o) not in com_material:
                    com_material.add(id(o))
                    if o["at"].get("material") not in (s["material"], None, 97):
                        self._ap("F03", "conferir", o, f"material: está {o['at'].get('material')}, e o {s['fonte']} indica {s['material']}", campo="material")
            elif cz and any(self._de_outra_subfase(x) for x in cz):
                continue
            elif cz and perto:
                o = self.O[perto[0][1]]
                if id(o) in com_tipo:
                    continue
                com_tipo.add(id(o))
                self._ap("F02", "conferir", o, f"tipo: está {NOMES[o['tipo']]}, e o {s['fonte']} indica {NOMES[s['tipo']]}", campo="tipo_elemento_viario")
            elif s["tipo"] in PONTES + (101,) and not cz and any(g.crosses(v["g"]) for m in "RF" for v in self._perto(m, g)):
                continue  # viaduto ou túnel de terra: outra subfase
            elif cz or s["tipo"] not in (BUEIRO,) or any(self._perto(m, g, 2) for m in "RF") and self._perto("H", g, folga):
                self._ap("F01", "conferir", s["p"], f"O {s['fonte']} indica {NOMES[s['tipo']]} aqui, e não há obra desse tipo por perto")
        leu = [x for x in self.est["fontes_lidas"] if not x.startswith("nenhuma")]
        for o in self.O:
            if o["at"].get("nome") and o["tipo"] != NIVEL and id(o) not in com_nome and self.est["fontes_lidas"]:
                self._ap("F04", "conferir", o, f"nome: {o['at']['nome']}, sem apoio em nenhuma fonte consultada" if leu else f"nome: {o['at']['nome']}, e não há fonte para conferir", campo="nome")

    # ============================================================== imagem
    def _ch_imagem(self):
        """O tipo gravado contra os indícios medidos na imagem. É indício fraco: tudo é para conferir."""
        for x in self.C:
            if x["t"] != "A" or not (l := [o for o in self.O if self._cobre(o, x)]):
                continue
            m = self._mede(x)
            if x["m"] == "F" and m["sugere"] == BUEIRO:  # na ferrovia a imagem não separa ponte de bueiro
                continue
            if m["sugere"] and familia(m["sugere"]) != familia(l[0]["tipo"]) and l[0]["tipo"] not in (101, 601, 602):
                self._ap("I01", "conferir", l[0], f"tipo: está {NOMES[l[0]['tipo']]}, e a imagem lembra {NOMES[m['sugere']]} ({m['porque']})", campo="tipo_elemento_viario")
