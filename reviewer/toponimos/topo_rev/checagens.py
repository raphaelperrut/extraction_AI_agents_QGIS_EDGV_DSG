# -*- coding: utf-8 -*-
"""Checagens do revisor de topônimos. Cada uma só anota em self._novos; quem grava as flags é revisor.py."""
import collections

from . import nomes as N
from .comum import CLASSE
from .geometria import ponto


class Checagens:
    def _ap(self, cod, grav, onde, desc, fs=(), campo=None):
        """onde: um ponto, ou a lista de vértices de uma linha."""
        t = "p" if isinstance(onde[0], (int, float)) else "l"
        self._novos.append(dict(cod=cod, grav=grav, tipo=t, geom=list(onde) if t == "p" else [list(q) for q in onde], fs=list(fs), campo=campo, desc=desc))

    # ============================================================== regras
    def _ch_regras(self):
        c = self._area().centroid().asPoint()
        for k in self.sem_geometria:
            self._ap("G01", "erro", (c.x(), c.y()), f"Feição {k} sem geometria: apagar ou refazer (a flag está no centro da área)", [k])
        por = collections.defaultdict(list)
        for k, x in self.f.items():
            por[x["uid"]].append(k)
            if x["partes"] > 1 and x["forma"] != "a":
                self._ap("G03", "erro", self._meio(x), f"Feição com {x['partes']} partes: uma feição por lugar", [k])
        for u, ks in por.items():
            for k in ks if not u else ks[1:]:
                self._ap("G05", "erro", self._meio(self.f[k]), "Campo id vazio" if not u else f"Campo id repetido com {ks[0]}", [k], campo="id")
        for cod, grav, fs, p, texto, campo in self._regras_do_conjunto(self.f):
            de_linha = fs and self.f[fs[0]]["forma"] == "l" and not campo and cod in ("G02", "G07", "T01")
            self._ap(cod, grav, self.f[fs[0]]["pts"] if de_linha else p, texto, fs, campo)
        for x in self._nomeaveis():
            if x["exige"] and not x["nome"]:
                q = x["g"].pointOnSurface().asPoint()
                self._ap("S02", "conferir", (q.x(), q.y()), f"{x['id']}: sem nome, e a regra oficial exige", [x["id"]], campo="nome")

    # ============================================================== fontes
    def _ch_fontes(self):
        """Compara o banco com os nomes das fontes lidas. Tudo é 'conferir': fonte também erra."""
        fontes, self._soltas = self.est["fontes"], set()
        par, apoio, perto = {}, collections.defaultdict(list), self._v("mesmo_lugar_m")
        gs = {k: x["g"] for k, x in self.f.items()}
        for i, y in fontes.items():
            q, l = ponto(y["p"]), []
            for k, x in self.f.items():
                m = gs[k].distance(q)
                r = N.igual(x["at"].get("nome"), y["nome"], self.par["genericos"]) if m < 2 * perto else None
                if r and not (r != "igual" and {x["classe"], y["classe"]} == {"L", "R"}):  # praia e bairro de nome parecido são dois
                    l.append(({"igual": 0, "parecido": 1, "contido": 2}[r], x["classe"] != y["classe"], m, k))
            if l:
                par[i] = min(l)
                for a in l:  # o ponto e o polígono da mesma localidade têm o mesmo apoio
                    if a[0] == par[i][0] and N.chave(self.f[a[3]]["at"]["nome"]) == N.chave(self.f[par[i][3]]["at"]["nome"]):
                        apoio[a[3]].append((i, a))
        ditos, trocados = set(), set()
        for i, y in fontes.items():
            if i in par:
                continue
            irmas = [j for j in fontes if j != i and self._casa(fontes[j], y) == "igual"]
            if any(j in par for j in irmas) or any(j in ditos for j in irmas):
                continue
            if y["classe"] == "O":
                if "massa d" in y["tipo"] and not self._hidro().isEmpty() and self._hidro().distance(ponto(y["p"])) > 300 and N.simples(y["nome"]).split()[0] not in ("rio", "ribeirao", "corrego", "riacho", "igarape", "arroio", "sanga"):
                    ditos.add(i)
                    self._ap("F01", "conferir", y["p"], f"{y['nome']} ({y['fonte']}) não está no banco: o nome parece de água, mas não há água aqui. É localidade?", [f"F{i}"])
                continue
            ditos.add(i)
            aqui = min(((gs[k].distance(ponto(y["p"])), k) for k in self.f if k not in apoio and k not in trocados and self.f[k]["classe"] == y["classe"]), default=(9e9, None))
            if aqui[0] < 300 and self.f[aqui[1]]["at"].get("nome"):  # no mesmo lugar, com outro nome
                trocados.add(aqui[1])
                self._ap("F02", "conferir", self._meio(self.f[aqui[1]]), f"nome: {self.f[aqui[1]]['at']['nome']} no banco, {y['nome']} em {y['fonte']}, no mesmo lugar", [aqui[1]], campo="nome")
                continue
            self._soltas.add(i)
            sem = f"; há um topônimo sem nome aqui, {aqui[1]}" if aqui[0] < 300 else ""
            self._ap("F01", "conferir", y["p"], f"{y['nome']} ({y['fonte']}, {CLASSE[y['classe']]}: {self._nome_tipo(y['classe'], y['tipo'])}) não está no banco{sem}", [f"F{i}"])
        for k, x in self.f.items():
            l = [(a, fontes[i]) for i, a in apoio[k]]
            p, nome, t = self._meio(x), x["at"].get("nome"), x["at"].get("tipo")
            if not l:
                if self.est["fontes_lidas"] and nome and k not in trocados:
                    self._ap("F04", "conferir", p, f"nome: nenhuma fonte lida traz {nome} por aqui", [k], campo="nome")
                continue
            if min(a[0] for a, _ in l) > 0:
                a, y = min(l, key=lambda z: z[0])
                self._ap("F02", "conferir", p, f"nome: {nome} no banco, {y['nome']} em {y['fonte']}", [k], campo="nome")
            iguais = [y for a, y in l if a[0] == 0]
            for y in sorted(iguais, key=lambda y: y["fonte"] == "OSM"):
                if y["classe"] == x["classe"] == "L" and y["texto"] not in ("", "lido na carta") and y["tipo"] not in (8, 11, t):
                    self._ap("F03", "conferir", p, f"tipo: {self._nome_tipo('L', t)} no banco, {self._nome_tipo('L', y['tipo'])} em {y['fonte']}", [k], campo="tipo")
                    break
                if y["classe"] != x["classe"] and y["classe"] != "O":
                    self._ap("F03", "conferir", p, f"tipo: {CLASSE[x['classe']]} no banco, {CLASSE[y['classe']]} em {y['fonte']}", [k], campo="tipo")
                    break
            m = min(a[2] for a, _ in l)
            if m > self._v("longe_da_fonte_m"):
                self._ap("F05", "conferir", p, f"{nome} a {m:.0f} m de onde a fonte mais próxima põe o nome", [k])
