# -*- coding: utf-8 -*-
"""Divide e emenda vias, ferrovias e drenagem em memória; quem escreve no banco é agente.py."""
import math
import uuid

from .comum import inteiro
from .geometria import comprimento, corta, emenda, linha, onde, ponto_em

LIVRES = {"id", "geocodigo", "observacao"}      # não contam para saber se dois trechos são iguais


class Malha:
    """Linhas de uma camada que vão ser mexidas. v: {código: dict(pts, at, uid, fid, partes)}."""

    def __init__(self, linhas):
        self.v = {k: dict(x, pts=list(x["pts"]), at=dict(x["at"])) for k, x in linhas.items()}
        self.tocadas, self.apagadas, self.n = set(), [], 0

    def _nova(self, molde, pts, at):
        self.n += 1
        k = f"+{self.n}"
        self.v[k] = dict(molde, k=k, fid=None, uid=str(uuid.uuid4()), pts=pts, at=at, partes=1)
        self.tocadas.add(k)
        return k

    def _some(self, k):
        x = self.v.pop(k)
        self.tocadas.discard(k)
        if x["fid"] is not None:
            self.apagadas.append(x["fid"])

    def _no(self, p):
        """Linhas que terminam no ponto."""
        return [k for k, x in self.v.items() if math.dist(x["pts"][0], p) < .02 or math.dist(x["pts"][-1], p) < .02]

    def _iguais(self, a, b):
        return all(a["at"].get(n) == b["at"].get(n) for n in set(a["at"]) | set(b["at"]) if n not in LIVRES)

    def _emenda_vizinhas(self, k, nos):
        """Une o trecho às vizinhas de mesmos atributos nas antigas pontas da obra, em nó de duas linhas só. Devolve o código que ficou."""
        mudou = True
        while mudou:
            mudou = False
            x = self.v[k]
            for p in (x["pts"][0], x["pts"][-1]):
                no = [j for j in self._no(p) if j != k] if any(math.dist(p, q) < .02 for q in nos) else []
                if len(no) != 1 or not self._iguais(x, self.v[no[0]]) or self.v[no[0]]["partes"] > 1 or x["partes"] > 1:
                    continue
                y = self.v[no[0]]
                fica, sai = (k, no[0]) if (x["fid"] is not None, comprimento(x["pts"])) >= (y["fid"] is not None, comprimento(y["pts"])) else (no[0], k)
                q = emenda([self.v[fica]["pts"], self.v[sai]["pts"]], .02)
                if not q or math.dist(q[0], q[-1]) < .02:
                    continue
                self.v[fica]["pts"] = q
                self._some(sai)
                self.tocadas.add(fica)
                k, mudou = fica, True
                break
        return k

    def tira(self, ks, valores):
        """Desfaz a obra: volta os atributos e une o trecho de novo à via ou ao rio."""
        nos = [p for k in ks if k in self.v for p in (self.v[k]["pts"][0], self.v[k]["pts"][-1])]
        for k in ks:
            if k in self.v:
                self.v[k]["at"].update({a: z for a, z in valores.items() if a in self.v[k]["at"]})
                self.tocadas.add(k)
                self._emenda_vizinhas(k, nos)

    def poe(self, obra, valores, folga, ponta):
        """Divide as linhas que passam por baixo da obra nas pontas dela e grava os atributos no pedaço. Devolve (códigos, linha resultante) ou None."""
        g, feitos = linha(obra), []
        for k in list(self.v):
            x = self.v[k]
            if x["partes"] > 1 or not linha(x["pts"]).boundingBox().intersects(g.boundingBox().buffered(folga)):
                continue
            L = comprimento(x["pts"])
            ss = [s for s, d in (onde(x["pts"], p) for p in obra) if d < folga] + [s for s, p in ((0.0, x["pts"][0]), (L, x["pts"][-1])) if onde(obra, p)[1] < folga]
            if not ss or max(ss) - min(ss) < 1:
                continue
            a, b = min(ss), max(ss)
            meio = ponto_em(x["pts"], (a + b) / 2)[0]
            if onde(obra, meio)[1] > folga:
                continue  # toca a obra nas duas pontas, mas corre por fora
            a, b = 0.0 if a < ponta else a, L if L - b < ponta else b
            partes = [(s, t) for s, t in ((0.0, a), (a, b), (b, L)) if t - s > 1e-6]
            sobra = [z for z in partes if z != (a, b)]
            dono = max(sobra, key=lambda z: z[1] - z[0]) if sobra else (a, b)
            pts, at = x["pts"], x["at"]
            for z in partes:
                p, no = corta(pts, *z), dict(at)
                p[0], p[-1] = pts[0] if z[0] == 0 else p[0], pts[-1] if z[1] == L else p[-1]
                if z == (a, b):
                    no.update({n: w for n, w in valores.items() if n in no})
                if z == dono:
                    x.update(pts=p, at=no)
                    self.tocadas.add(k)
                    kk = k
                else:
                    kk = self._nova(x, p, no)
                if z == (a, b):
                    feitos.append(kk)
        if not feitos:
            return None
        junto = True
        while junto and len(feitos) > 1:  # a mesma obra em trechos seguidos e iguais vira um trecho só
            junto = False
            for k in feitos:
                x = self.v[k]
                for p in (x["pts"][0], x["pts"][-1]):
                    no = [j for j in self._no(p) if j != k]
                    if len(no) == 1 and no[0] in feitos and self._iguais(x, self.v[no[0]]):
                        q = emenda([x["pts"], self.v[no[0]]["pts"]], .02)
                        if q:
                            y = self.v[no[0]]
                            if x["fid"] is None and y["fid"] is not None:
                                x["fid"], x["uid"], y["fid"] = y["fid"], y["uid"], None
                                x["at"].update({n: y["at"][n] for n in ("id", "geocodigo") if n in y["at"]})
                            x["pts"] = q
                            self._some(no[0])
                            feitos.remove(no[0])
                            junto = True
                            break
                if junto:
                    break
        q = emenda([self.v[k]["pts"] for k in feitos], .05)
        return feitos, q or max((self.v[k]["pts"] for k in feitos), key=comprimento)

    def vertice(self, ks, p):
        """Põe um vértice no ponto do cruzamento, para as duas camadas compartilharem o nó."""
        for k in ks:
            x = self.v.get(k)
            if not x or x["partes"] > 1:
                continue
            s, d = onde(x["pts"], p)
            if d > .05 or any(math.dist(q, p) < .01 for q in x["pts"]):
                continue
            soma = 0.0
            for i, (a, b) in enumerate(zip(x["pts"], x["pts"][1:])):
                soma += math.dist(a, b)
                if s < soma:
                    x["pts"].insert(i + 1, tuple(p))
                    self.tocadas.add(k)
                    break

    def em(self, p, d=.05):
        """Linhas que passam pelo ponto."""
        return [k for k, x in self.v.items() if onde(x["pts"], p)[1] < d]


def numero(v, padrao):
    n = inteiro(v)
    return str(n if n and n > 0 else padrao)
