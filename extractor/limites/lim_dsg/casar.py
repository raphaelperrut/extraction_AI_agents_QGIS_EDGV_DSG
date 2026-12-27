# -*- coding: utf-8 -*-
"""Leva a linha de limite da fonte para cima da feição que ela acompanha (rio, margem, via, cerca).

É um caminho mais barato num grafo: andar pela feição custa pouco se ela está perto da linha da fonte; andar pela própria linha da fonte custa mais; trocar de uma para a outra tem preço. Sem aprendizado de máquina.
"""
import collections
import heapq
import math

from .geometria import comprimento, corta, indice, linha, onde, partes_linha, ponto, ponto_em, une


def adensa(pts, passo):
    out = [tuple(pts[0])]
    for a, b in zip(pts, pts[1:]):
        n = max(1, math.ceil(math.dist(a, b) / passo))
        out += [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(1, n)] + [tuple(b)]
    return out


def chave(p):
    return (round(p[0], 2), round(p[1], 2))


class Casador:
    """feicoes: [(letra, pts)]. pesos: {letra: peso}. alcance: {letra: desvio aceito em metros}."""

    def __init__(self, feicoes, pesos, alcance, troca, passo=12.0):
        self.pesos, self.alcance, self.passo = pesos, alcance, passo
        self.tol = max(alcance.values(), default=1.0)
        self.troca = troca * self.tol
        self.viz, self.p = collections.defaultdict(list), {}
        gs = [linha(p) for _, p in feicoes]
        ind = indice(gs)
        for q in partes_linha(une(gs)):  # a união põe nó em todo cruzamento
            m = ponto_em(q, comprimento(q) / 2)[0]
            donos = [feicoes[i][0] for i in ind.intersects(ponto(m).boundingBox().buffered(.05)) if gs[i].distance(ponto(m)) < .03]
            if not donos:
                continue
            letra = min(donos, key=lambda x: pesos.get(x, 9))
            d = adensa(q, passo)
            for a, b in zip(d, d[1:]):
                ka, kb, n = chave(a), chave(b), math.dist(a, b)
                self.p.setdefault(ka, a)
                self.p.setdefault(kb, b)
                self.viz[ka].append((kb, letra, n))
                self.viz[kb].append((ka, letra, n))
        self.grade = collections.defaultdict(list)
        for k in self.p:
            self.grade[int(k[0] // self.tol), int(k[1] // self.tol)].append(k)

    def _perto(self, p, d):
        i, j, r = int(p[0] // self.tol), int(p[1] // self.tol), math.ceil(d / self.tol)
        return [(k, e) for a in range(-r, r + 1) for b in range(-r, r + 1) for k in self.grade.get((i + a, j + b), ()) if (e := math.dist(k, p)) <= d]

    def arco(self, pts, letras=None, fator=1.0):
        """Grafo de uma linha da fonte. letras: só estas feições podem levá-la; vazio, nenhuma. fator: alarga o desvio aceito."""
        L = comprimento(pts)
        n = max(2, math.ceil(L / self.passo))
        am = [ponto_em(pts, L * i / n)[0] for i in range(n + 1)]
        ok = {x for x in self.alcance if letras is None or x in letras}
        gr, perto, longe = collections.defaultdict(list), {}, {}
        for i, p in enumerate(am):
            if i:
                s = L / n
                gr[i].append((i - 1, None, s))
                gr[i - 1].append((i, None, s))
            for k, d in self._perto(p, self.tol * fator):
                if d < longe.get(k, 9e9):
                    longe[k] = d
                if d < perto.get(k, (9e9, 0))[0]:
                    perto[k] = (d, i)
        for k, d in longe.items():
            for j, x, s in self.viz[k]:
                if x in ok and j in longe:
                    m = (d + longe[j]) / 2
                    if m <= self.alcance[x] * fator:
                        gr[k].append((j, x, s * self.pesos[x] * (.25 + .7 * (m / self.alcance[x] / fator) ** 2)))
        for k, (d, i) in perto.items():
            if gr.get(k):
                c = self.troca + d
                gr[k].append((i, "+", c))
                gr[i].append((k, "+", c))
        return dict(g=gr, pts=[tuple(p) for p in pts], L=L, n=n)

    @staticmethod
    def custos(a, de):
        """Custo do nó `de` até todos, e o caminho de volta."""
        c, volta, fila, vez = {de: 0.0}, {}, [(0.0, 0, de)], 0
        while fila:
            d, _, u = heapq.heappop(fila)
            if d > c.get(u, 9e18):
                continue
            for v, _, s in a["g"].get(u, ()):
                if d + s < c.get(v, 9e18) - 1e-9:
                    c[v], volta[v], vez = d + s, u, vez + 1
                    heapq.heappush(fila, (d + s, vez, v))
        return c, volta

    def caminho(self, a, de, ate):
        """Pedaços do caminho: [(letra ou None, pts)]. de e ate: índice da linha da fonte ou nó de feição."""
        _, volta = self.custos(a, de)
        if ate != de and ate not in volta:
            return None
        nos = [ate]
        while nos[-1] != de:
            nos.append(volta[nos[-1]])
        nos.reverse()
        arco, out = {}, []
        for u, v in zip(nos, nos[1:]):
            arco[u, v] = min((x for x in a["g"][u] if x[0] == v), key=lambda x: x[2])[1]

        def onde_no(u):
            return a["pts"][0] if u == 0 else a["pts"][-1] if u == a["n"] else ponto_em(a["pts"], a["L"] * u / a["n"])[0] if isinstance(u, int) else self.p[u]
        for u, v in zip(nos, nos[1:]):
            x = arco[u, v]
            if x is None:
                s, t = a["L"] * u / a["n"], a["L"] * v / a["n"]
                q = corta(a["pts"], min(s, t), max(s, t))
                q = q if s < t else q[::-1]
                q[0], q[-1] = onde_no(u), onde_no(v)
            else:
                q = [onde_no(u), onde_no(v)]
                x = None if x == "+" else x
            if math.dist(q[0], q[-1]) < 1e-9 and len(q) == 2:
                continue
            if out and out[-1][0] == x:
                out[-1][1].extend(q[1:])
            else:
                out.append((x, list(q)))
        return out


def _enxuga(pts):
    """Tira os pontos que adensa() pôs no meio de um segmento reto."""
    out = [pts[0]]
    for i in range(1, len(pts) - 1):
        a, b, c = out[-1], pts[i], pts[i + 1]
        n = math.dist(a, c)
        if n < 1e-9 or abs((c[0] - a[0]) * (a[1] - b[1]) - (a[0] - b[0]) * (c[1] - a[1])) / n > 1e-4:
            out.append(b)
    return out + [pts[-1]]


def casa(cas, arcos, na_borda, minimo, ordens=None, orig=None):
    """Casa um conjunto de linhas que se encontram em nós.

    arcos: [pts]. na_borda(p): o ponto está na moldura? ordens: {índice: (letras permitidas, fator do desvio)}. Devolve, para cada arco, [(letra ou None, pts)].
    Os nós (tríplices divisas, encontro com a moldura) mudam de lugar juntos, para nada ficar solto.
    """
    ordens = ordens or {}
    gr = [cas.arco(p, *ordens.get(i, (None, 1.0))) for i, p in enumerate(arcos)]
    nos = collections.defaultdict(list)
    for i, a in enumerate(gr):
        nos[chave(a["pts"][0])].append((i, 0))
        nos[chave(a["pts"][-1])].append((i, a["n"]))
    lugar = {}
    for kn, inc in nos.items():
        p = gr[inc[0][0]]["pts"][0 if inc[0][1] == 0 else -1]
        borda = na_borda(p)
        cand = {k: d for k, d in cas._perto(p, cas.tol) if not borda or na_borda(cas.p[k])}
        fechado = len(inc) == 2 and inc[0][0] == inc[1][0]
        if not cand or fechado:
            lugar[kn] = None
            continue
        tot, base, conta = collections.defaultdict(float), 0.0, collections.Counter()
        for i, ponta in inc:
            c, _ = cas.custos(gr[i], gr[i]["n"] - ponta)
            base += c.get(ponta, 9e9)
            for k in cand:
                if k in c:
                    tot[k] += c[k]
                    conta[k] += 1
        bons = {k: v + .3 * cand[k] for k, v in tot.items() if conta[k] == len(inc)}
        k = min(bons, key=bons.get) if bons else None
        lugar[kn] = k if k and bons[k] < base else None
    out = []
    for i, a in enumerate(gr):
        de, ate = lugar[chave(a["pts"][0])], lugar[chave(a["pts"][-1])]
        ped = cas.caminho(a, 0 if de is None else de, a["n"] if ate is None else ate) or [(None, a["pts"])]
        # passagem curta demais por uma feição volta a ser traçado próprio
        limpo = []
        for x, q in ped:
            if x in ("H", "M", "R", "F", "C") and comprimento(q) < (max(minimo, 10 * m) if (m := medida(q, a["pts"])[0]) > .5 else 5.0):
                x = None
            if limpo and limpo[-1][0] == x:
                limpo[-1][1].extend(q[1:])
            else:
                limpo.append((x, list(q)))
        out.append([(x, _enxuga(q)) for x, q in limpo if comprimento(q) > .01])
    return out


def medida(pts, fonte):
    """Afastamento médio e máximo de um pedaço em relação à linha da fonte."""
    L = comprimento(pts)
    d = [onde(fonte, ponto_em(pts, L * i / 20)[0])[1] for i in range(21)]
    return sum(d) / len(d), max(d)
