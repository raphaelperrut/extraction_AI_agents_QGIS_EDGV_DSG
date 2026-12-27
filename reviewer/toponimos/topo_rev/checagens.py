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
            if self._proibida(x["at"].get("observacao")):
                self._ap("A04", "conferir", self._meio(x), "observacao: a fonte anotada é só de consulta (OpenStreetMap ou Google); trocar por fonte oficial, carta antiga ou campo", [k], campo="observacao")
        for u, ks in por.items():
            for k in ks if not u else ks[1:]:
                self._ap("G05", "erro", self._meio(self.f[k]), "Campo id vazio" if not u else f"Campo id repetido com {ks[0]}", [k], campo="id")
        for cod, grav, fs, p, texto, campo in self._regras_do_conjunto(self.f):
            de_linha = fs and self.f[fs[0]]["forma"] == "l" and not campo and cod in ("G02", "G07", "T01")
            self._ap(cod, grav, self.f[fs[0]]["pts"] if de_linha else p, texto, fs, campo)
        for k, x in self.f.items():
            if x["classe"] == "L" and x["at"].get("tipo") == 5:
                self._ap("N02", "conferir", self._meio(x), f"tipo: {x['at'].get('nome') or k} está como Núcleo, que é aglomerado ligado a um só dono. Se há comércio, escola ou igreja de uso comum, é povoado", [k], campo="tipo")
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
        for i, y in fontes.items():  # a mesma fonte escreve o nome em dois lugares, e o banco só tem um deles
            gemea = next((j for j, z in fontes.items() if j != i and i in par and j in par and z["fonte"] == y["fonte"] and N.chave(z["nome"]) == N.chave(y["nome"]) and par[j][3] == par[i][3] and par[j][2] < par[i][2]), None)
            if gemea and par[i][0] == 0 and par[i][2] > 300 and y["classe"] != "O" and not any(gs[k].distance(ponto(y["p"])) < 300 and N.igual(x["at"].get("nome"), y["nome"], self.par["genericos"]) for k, x in self.f.items()):
                self._soltas.add(i)
                self._ap("F01", "conferir", y["p"], f"{y['nome']} ({y['fonte']}) aparece em dois lugares na fonte e o banco só tem um, {par[i][3]}, a {par[i][2]:.0f} m daqui. Falta este pedaço?", [f"F{i}"])
        for k, x in self.f.items():
            l = [(a, fontes[i]) for i, a in apoio[k]]
            p, nome, t = self._meio(x), x["at"].get("nome"), x["at"].get("tipo")
            if not l:
                if self.est["fontes_lidas"] and nome and k not in trocados:
                    cita = str(x["at"].get("observacao") or "").partition("Fonte do nome: ")[2]
                    cita = f" (a observação cita {cita})" if cita and not any(y in cita for y in self.est["fontes_lidas"]) else ""
                    self._ap("F04", "conferir", p, f"nome: nenhuma fonte lida traz {nome} por aqui{cita}", [k], campo="nome")
                continue
            if min(a[0] for a, _ in l) > 0:  # nome diferente em todas: vale a grafia da fonte que manda mais, entre as mais parecidas
                a, y = min(l, key=lambda z: (z[0][0], self._ordem(z[1]), z[0]))
                self._ap("F02", "conferir", p, f"nome: {nome} no banco, {y['nome']} em {y['fonte']}", [k], campo="nome")
            else:  # a carta escreve igual, mas a fonte oficial escreve de outro jeito
                y = next((y for a, y in l if self._ordem(y) == 0 and a[2] < perto and N.outra_grafia(nome, y["nome"], self.par["genericos"])), None)
                if y:
                    self._ap("F02", "conferir", p, f"nome: {nome} no banco, {y['nome']} em {y['fonte']}, que é fonte oficial e vale mais", [k], campo="nome")
            iguais = sorted((y for a, y in l if a[0] == 0), key=self._ordem)
            tipo = next((y for y in iguais if x["classe"] == "L" and self._diz_tipo(y)), None)
            classe = next((y for y in iguais if y["classe"] not in ("O", x["classe"])), None)
            if tipo and tipo["tipo"] != t and not (tipo["tipo"] == 11 and t == 8):
                self._ap("F03", "conferir", p, f"tipo: {self._nome_tipo('L', t)} no banco, {self._nome_tipo('L', tipo['tipo'])} em {tipo['fonte']}", [k], campo="tipo")
            elif classe:
                self._ap("F03", "conferir", p, f"tipo: {CLASSE[x['classe']]} no banco, {CLASSE[classe['classe']]} em {classe['fonte']}", [k], campo="tipo")
            m = min(a[2] for a, _ in l)
            if m > self._v("longe_da_fonte_m"):
                self._ap("F05", "conferir", p, f"{nome} a {m:.0f} m de onde a fonte mais próxima põe o nome", [k])
