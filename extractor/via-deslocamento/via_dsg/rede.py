# -*- coding: utf-8 -*-
"""Rede viária em memória: nós compartilhados e arestas (Python puro + numpy).

As coordenadas são sempre métricas (UTM). Como cada nó existe uma única vez, mover
um nó move todas as vias que chegam nele: a conectividade não se perde no ajuste.
"""
import json
import math

import numpy as np


def comprimento(pts):
    return sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))


def projeta(p, pts):
    """Ponto mais próximo de p na linha: (distância, posição ao longo, ponto, ângulo)."""
    melhor, s = (float("inf"), 0.0, pts[0], 0.0), 0.0
    for a, b in zip(pts, pts[1:]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        l2 = dx * dx + dy * dy
        if l2 == 0:
            continue
        t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2))
        q = (a[0] + t * dx, a[1] + t * dy)
        d, seg = math.dist(p, q), math.sqrt(l2)
        if d < melhor[0]:
            melhor = (d, s + t * seg, q, math.atan2(dy, dx))
        s += seg
    return melhor


def ponto_em(pts, s):
    for a, b in zip(pts, pts[1:]):
        seg = math.dist(a, b)
        if s <= seg and seg > 0:
            t = max(0.0, s / seg)
            return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])), math.atan2(b[1] - a[1], b[0] - a[0])
        s -= seg
    a, b = pts[-2], pts[-1]
    return tuple(b), math.atan2(b[1] - a[1], b[0] - a[0])


def recorta(pts, s0, s1):
    """Trecho da linha entre as posições s0 e s1."""
    out, s = [ponto_em(pts, s0)[0]], 0.0
    for a, b in zip(pts, pts[1:]):
        s += math.dist(a, b)
        if s0 + 1e-6 < s < s1 - 1e-6:
            out.append(tuple(b))
    out.append(ponto_em(pts, s1)[0])
    return out


def simplifica(pts, tol):
    if len(pts) < 3:
        return list(pts)
    a, b = pts[0], pts[-1]
    if math.dist(a, b) < 1e-9:
        ds = [math.dist(a, p) for p in pts]
    else:
        ds = [projeta(p, [a, b])[0] for p in pts]
    i = max(range(1, len(pts) - 1), key=lambda k: ds[k])
    if ds[i] <= tol:
        return [a, b]
    return simplifica(pts[: i + 1], tol)[:-1] + simplifica(pts[i:], tol)


def _cruza(p, q, r, s):
    """Interseção própria de dois segmentos: (t, u) ou None."""
    d = (q[0] - p[0]) * (s[1] - r[1]) - (q[1] - p[1]) * (s[0] - r[0])
    if abs(d) < 1e-12:
        return None
    t = ((r[0] - p[0]) * (s[1] - r[1]) - (r[1] - p[1]) * (s[0] - r[0])) / d
    u = ((r[0] - p[0]) * (q[1] - p[1]) - (r[1] - p[1]) * (q[0] - p[0])) / d
    return (t, u) if 0 <= t <= 1 and 0 <= u <= 1 else None


class Rede:
    def __init__(self):
        self.nos = {}       # id -> (x, y)
        self.arestas = {}   # id -> {"a","b","meio":[pts],"at":{...},"fonte":{...},"visto":bool}
        self.outros = {}    # demais transportes: id -> {"camada","pts","at","fonte","origem","visto"}
        self.n_outros = 0
        self._n = 0
        self._e = 0

    # ---------------------------------------------------------------- básico
    def novo_no(self, p):
        self._n += 1
        self.nos[self._n] = (float(p[0]), float(p[1]))
        return self._n

    def no_em(self, p, tol=0.05):
        for i, q in self.nos.items():
            if abs(q[0] - p[0]) <= tol and abs(q[1] - p[1]) <= tol and math.dist(p, q) <= tol:
                return i
        return self.novo_no(p)

    def nova_aresta(self, a, b, meio, at=None, fonte=None, **extra):
        self._e += 1
        self.arestas[self._e] = dict(a=a, b=b, meio=[tuple(p) for p in meio], at=dict(at or {}),
                                     fonte=dict(fonte or {}), **extra)
        return self._e

    def pts(self, e):
        r = self.arestas[e]
        return [self.nos[r["a"]]] + list(r["meio"]) + [self.nos[r["b"]]]

    def liga(self):
        """nó -> lista de (aresta, ponta)."""
        g = {}
        for i, r in self.arestas.items():
            g.setdefault(r["a"], []).append((i, "a"))
            g.setdefault(r["b"], []).append((i, "b"))
        return g

    def limpa_nos(self):
        usados = {r[k] for r in self.arestas.values() for k in "ab"}
        self.nos = {i: p for i, p in self.nos.items() if i in usados}

    def salvar(self, caminho):
        with open(caminho, "w", encoding="utf-8") as f:
            json.dump(dict(nos=self.nos, arestas=self.arestas, n=self._n, e=self._e, outros=self.outros, n_outros=self.n_outros), f, ensure_ascii=False)

    @classmethod
    def abrir(cls, caminho):
        with open(caminho, encoding="utf-8") as f:
            d = json.load(f)
        r = cls()
        r.nos = {int(k): tuple(v) for k, v in d["nos"].items()}
        r.arestas = {int(k): v for k, v in d["arestas"].items()}
        for v in r.arestas.values():
            v["meio"] = [tuple(p) for p in v["meio"]]
        r._n, r._e = d["n"], d["e"]
        r.outros = {int(k): v for k, v in d.get("outros", {}).items()}
        for v in r.outros.values():
            v["pts"] = [tuple(p) for p in v["pts"]]
        r.n_outros = d.get("n_outros", 0)
        return r

    # ------------------------------------------------------------- edição
    def funde_nos(self, fica, sai):
        if fica == sai:
            return
        for r in self.arestas.values():
            for k in "ab":
                if r[k] == sai:
                    r[k] = fica
        self.nos.pop(sai, None)

    def divide(self, e, p):
        """Divide a aresta no ponto mais próximo de p. Devolve (nó, [arestas])."""
        r, pts = self.arestas[e], self.pts(e)
        _, s, q, _ = projeta(p, pts)
        total = comprimento(pts)
        if s < 0.05:
            return r["a"], [e]
        if s > total - 0.05:
            return r["b"], [e]
        n = self.novo_no(q)
        m1, m2 = recorta(pts, 0, s)[1:-1], recorta(pts, s, total)[1:-1]
        resto = {k: v for k, v in r.items() if k not in ("a", "b", "meio", "at", "fonte")}
        e2 = self.nova_aresta(n, r["b"], m2, r["at"], r["fonte"], **resto)
        r["b"], r["meio"] = n, m1
        return n, [e, e2]

    def conecta(self, p, tol):
        """Nó da rede a até tol de p; se só houver via por perto, divide a via ali."""
        perto = [(math.dist(p, q), i) for i, q in self.nos.items() if abs(q[0] - p[0]) <= tol and abs(q[1] - p[1]) <= tol]
        if perto and min(perto)[0] <= tol:
            return min(perto)[1]
        cand = [(projeta(p, self.pts(e))[0], e) for e in self.arestas]
        if cand and min(cand)[0] <= tol:
            return self.divide(min(cand)[1], p)[0]
        return None

    def remove_minimas(self, tol):
        """Arestas menores que tol: funde os extremos (raio de topologia)."""
        n, mudou = 0, True
        while mudou:
            mudou = False
            for e in list(self.arestas):
                r = self.arestas[e]
                if comprimento(self.pts(e)) < tol:
                    a, b = r["a"], r["b"]
                    del self.arestas[e]
                    if a != b:
                        self.funde_nos(a, b)
                    n, mudou = n + 1, True
                    break
        return n

    def tira_vertices_duplos(self, tol=0.05):
        """Vértice em cima do vizinho (sobra de corte) deixa a geometria inválida para o QGIS."""
        n = 0
        for r in self.arestas.values():
            fim, m = self.nos[r["b"]], []
            for q in r["meio"]:
                if math.dist(q, m[-1] if m else self.nos[r["a"]]) > tol and math.dist(q, fim) > tol:
                    m.append(q)
            n += len(r["meio"]) - len(m)
            r["meio"] = m
        return n

    def une_grau_dois(self, chaves, livre=None):
        """Une arestas seguidas com os mesmos atributos (nó com só duas chegadas)."""
        n = 0
        fila = [no for no, l in self.liga().items() if len(l) == 2]
        g = self.liga()
        for no in fila:
            l = g.get(no, [])
            if len(l) != 2 or (livre and no in livre):
                continue
            (e1, k1), (e2, k2) = l
            if e1 == e2:
                continue
            r1, r2 = self.arestas[e1], self.arestas[e2]
            if any(r1["at"].get(c) != r2["at"].get(c) for c in chaves):
                continue
            p1 = self.pts(e1) if k1 == "b" else self.pts(e1)[::-1]
            p2 = self.pts(e2) if k2 == "a" else self.pts(e2)[::-1]
            ini = r1["a"] if k1 == "b" else r1["b"]
            fim = r2["b"] if k2 == "a" else r2["a"]
            r1.update(a=ini, b=fim, meio=(p1 + p2[1:])[1:-1], visto=bool(r1.get("visto") and r2.get("visto")))
            del self.arestas[e2]
            # refaz as ligações dos dois extremos
            g[no] = []
            g[ini] = [x for x in g[ini] if x != (e1, "b" if k1 == "a" else "a")] + [(e1, "a")]
            g[fim] = [x for x in g[fim] if x[0] != e2] + [(e1, "b")]
            n += 1
        self.limpa_nos()
        return n

    def cruzamentos_sem_no(self):
        """Pares de arestas que se cruzam fora dos nós (viaduto ou erro)."""
        segs, malha, tam, achados = [], {}, 60.0, {}
        for e in self.arestas:
            p = self.pts(e)
            for a, b in zip(p, p[1:]):
                i = len(segs)
                segs.append((e, a, b))
                for cx in range(int(min(a[0], b[0]) // tam), int(max(a[0], b[0]) // tam) + 1):
                    for cy in range(int(min(a[1], b[1]) // tam), int(max(a[1], b[1]) // tam) + 1):
                        malha.setdefault((cx, cy), []).append(i)
        for l in malha.values():
            for x in range(len(l)):
                e1, a, b = segs[l[x]]
                for y in range(x + 1, len(l)):
                    e2, c, d = segs[l[y]]
                    if e1 == e2:
                        continue
                    t = _cruza(a, b, c, d)
                    if not t:
                        continue
                    q = (a[0] + t[0] * (b[0] - a[0]), a[1] + t[0] * (b[1] - a[1]))
                    ext = [self.nos[self.arestas[k][w]] for k in (e1, e2) for w in "ab"]
                    comuns = {self.arestas[e1][w] for w in "ab"} & {self.arestas[e2][w] for w in "ab"}
                    if any(math.dist(q, self.nos[n]) < 0.05 for n in comuns):
                        continue
                    if min(math.dist(q, z) for z in ext) < 0.01 and comuns:
                        continue
                    achados[(min(e1, e2), max(e1, e2), round(q[0]), round(q[1]))] = q
        return [(k[0], k[1], q) for k, q in achados.items()]

    # ------------------------------------------------- ajuste sobre a imagem
    def desloca(self, medidas, raio=200.0, peso_zero=0.05, so=None):
        """Deslocamento suave estimado por medidas.

        medidas: lista de (x, y, nx, ny, valor, peso): o deslocamento em (x, y) projetado
        na direção (nx, ny) deve valer `valor` metros. Um par de pontos dá duas medidas;
        o perfil transversal de uma via dá uma (só a direção perpendicular é observável).
        """
        if not medidas:
            return 0.0
        M = np.array(medidas, float)
        cache = {}

        def d(p):
            k = (round(p[0], 1), round(p[1], 1))
            if k not in cache:
                w = M[:, 5] * np.exp(-((M[:, 0] - p[0]) ** 2 + (M[:, 1] - p[1]) ** 2) / (2 * raio * raio))
                N = M[:, 2:4]
                A = (N * w[:, None]).T @ N + peso_zero * np.eye(2)
                cache[k] = np.linalg.solve(A, (N * w[:, None]).T @ M[:, 4])
            return cache[k]

        maximo = 0.0
        nos = set(self.nos) if so is None else {self.arestas[e][k] for e in so for k in "ab"}
        novos = {}
        for i in nos:
            v = d(self.nos[i])
            maximo = max(maximo, float(np.hypot(*v)))
            novos[i] = (self.nos[i][0] + v[0], self.nos[i][1] + v[1])
        for e in (self.arestas if so is None else so):
            r = self.arestas[e]
            r["meio"] = [(p[0] + d(p)[0], p[1] + d(p)[1]) for p in r["meio"]]
        self.nos.update({k: (float(v[0]), float(v[1])) for k, v in novos.items()})
        return maximo

    def move_nos(self, destinos):
        """Leva cada nó ao destino dado; o miolo das vias acompanha, na proporção da distância às pontas."""
        d = {n: (q[0] - self.nos[n][0], q[1] - self.nos[n][1]) for n, q in destinos.items()}
        for e, r in self.arestas.items():
            da, db = d.get(r["a"], (0, 0)), d.get(r["b"], (0, 0))
            if not r["meio"] or (da == (0, 0) and db == (0, 0)):
                continue
            p, s = self.pts(e), 0.0
            L, novo = comprimento(p), []
            for a, b in zip(p, p[1:-1]):
                s += math.dist(a, b)
                t = s / L if L else 0
                novo.append((b[0] + da[0] * (1 - t) + db[0] * t, b[1] + da[1] * (1 - t) + db[1] * t))
            r["meio"] = novo
        for n, q in destinos.items():
            self.nos[n] = (float(q[0]), float(q[1]))

    # ------------------------------------------------- pista dupla -> um eixo
    def junta_pistas(self, dist_max=50.0, mesma=lambda a, b: a.get("nome") == b.get("nome") and (a.get("nome") or a.get("tipo") == b.get("tipo") == 5),
                     tol_no=14.0, exceto=()):
        """Troca pares de mão única, paralelos e opostos, por um eixo central.

        Regra da ET-ADGV 3.0 (Trecho_Rodoviario): só há um eixo por pista quando elas
        estão a 2 mm ou mais na escala (50 m em 1:25.000). Devolve a lista de eixos.
        """
        unica = {e for e, r in self.arestas.items() if r.get("mao_unica") and r["at"].get("nome") not in exceto}
        feitos = []
        while True:
            semente = None
            for e in sorted(unica, key=lambda k: -comprimento(self.pts(k))):
                semente = e
                break
            if semente is None:
                break
            cadeia = self._cadeia(semente, unica, mesma)
            unica -= set(cadeia)
            linha, marcas = [], []
            for e in cadeia:
                p = self.pts(e)
                linha += p if not linha else p[1:]
            total = comprimento(linha)
            if total < 15:
                continue
            at = self.arestas[semente]["at"]
            rivais = [e for e in unica if mesma(at, self.arestas[e]["at"])]
            if not rivais:
                continue
            geo = {e: self.pts(e) for e in rivais}
            passo = 8.0
            n = max(2, int(total / passo) + 1)
            for i in range(n):
                p, ang = ponto_em(linha, total * i / (n - 1))
                m = None
                for e, g in geo.items():
                    d, s, q, a2 = projeta(p, g)
                    # sentido oposto e lado a lado, não em sequência
                    if d <= dist_max and math.cos(ang - a2) < -0.8 and abs(math.cos(math.atan2(q[1] - p[1], q[0] - p[0]) - ang)) < 0.35:
                        if m is None or d < m[0]:
                            m = (d, e, q, s)
                marcas.append((total * i / (n - 1), p, m))
            # trechos contínuos com par
            i = 0
            while i < n:
                if marcas[i][2] is None:
                    i += 1
                    continue
                j = i
                while j + 1 < n and (marcas[j + 1][2] is not None or (j + 2 < n and marcas[j + 2][2] is not None)):
                    j += 1
                if marcas[j][0] - marcas[i][0] >= 30:
                    feitos.append(self._eixo(cadeia, [m for m in marcas[i:j + 1] if m[2]], tol_no, dist_max))
                    unica &= set(self.arestas)
                i = j + 1
        self.remove_minimas(1.0)
        self.limpa_nos()
        return [f for f in feitos if f]

    def _cadeia(self, e, livres, mesma):
        at, g = self.arestas[e]["at"], self.liga()
        cad = [e]
        for lado, sai, entra in ((0, "b", "a"), (1, "a", "b")):
            atual = e
            while True:
                no = self.arestas[atual][sai]
                cand = [i for i, k in g.get(no, []) if k == entra and i in livres and i not in cad and mesma(at, self.arestas[i]["at"])]
                if not cand:
                    break
                p = self.pts(atual)
                ref = math.atan2(p[-1][1] - p[-2][1], p[-1][0] - p[-2][0]) if lado == 0 else math.atan2(p[1][1] - p[0][1], p[1][0] - p[0][0])

                def desvio(i):
                    q = self.pts(i)
                    a = math.atan2(q[1][1] - q[0][1], q[1][0] - q[0][0]) if lado == 0 else math.atan2(q[-1][1] - q[-2][1], q[-1][0] - q[-2][0])
                    return -math.cos(a - ref)
                atual = min(cand, key=desvio)
                if desvio(atual) > -0.5:
                    break
                cad.append(atual) if lado == 0 else cad.insert(0, atual)
        return cad

    def _eixo(self, cadeia, marcas, tol_no, dist_max):
        eixo = [((p[0] + m[2][0]) / 2, (p[1] + m[2][1]) / 2) for _, p, m in marcas]
        lado_b = {m[1] for _, _, m in marcas}
        seps = [m[0] for _, _, m in marcas]
        larg = float(np.median(seps))
        # suaviza o eixo (média de três) sem mexer nos extremos
        eixo = [eixo[0]] + [tuple(np.mean(eixo[i - 1:i + 2], axis=0)) for i in range(1, len(eixo) - 1)] + [eixo[-1]]
        total = comprimento(eixo)
        # só trocam as arestas que correm ao longo do eixo
        troca = []
        for e in list(cadeia) + sorted(lado_b):
            if e not in self.arestas:
                continue
            p = self.pts(e)
            L = comprimento(p)
            am = [projeta(ponto_em(p, L * k / 6)[0], eixo) for k in range(7)]
            if sum(a[0] <= larg * 0.5 + 6 for a in am) >= 5:
                troca.append(e)
        if not troca or not (set(troca) & lado_b):
            return None
        base = max(troca, key=lambda e: comprimento(self.pts(e)))
        at, fonte = dict(self.arestas[base]["at"]), dict(self.arestas[base]["fonte"])
        soma = {}
        for lado, es in (("a", set(cadeia)), ("b", lado_b)):
            v = [self.arestas[e].get("faixas_fonte") for e in es if e in self.arestas and self.arestas[e].get("faixas_fonte")]
            if v:
                soma[lado] = max(set(v), key=v.count)
        nos = {self.arestas[e][k] for e in troca for k in "ab"}
        # as pistas continuam além do fim do par medido: prolonga o eixo até elas, em vez de puxar os nós
        for fim in (0, -1):
            pq = eixo[::-1] if fim == 0 else eixo
            tr = recorta(pq, max(0.0, comprimento(pq) - 25), comprimento(pq))
            v = np.subtract(tr[-1], tr[0]) / max(1e-6, math.dist(tr[0], tr[-1]))
            sobra = [float(np.dot(np.subtract(self.nos[i], tr[-1]), v)) for i in nos
                     if projeta(self.nos[i], eixo)[1] in (0.0, total) and projeta(self.nos[i], pq)[1] > total / 2]
            sobra = [t for t in sobra if t > 3]
            if sobra:
                q = tuple(np.add(tr[-1], v * max(sobra)))
                eixo.insert(0, q) if fim == 0 else eixo.append(q)
        total = comprimento(eixo)
        # nós dentro do canteiro (retornos, pontes curtas de rua que cruza) entram na junção
        for i, q in self.nos.items():
            if i not in nos and projeta(q, eixo)[0] <= larg * 0.45 and 1 < projeta(q, eixo)[1] < total - 1:
                nos.add(i)
        for e in troca:
            del self.arestas[e]
        # ligações curtas dentro do canteiro (retornos) somem com ele
        for e, r in list(self.arestas.items()):
            if r["a"] in nos and r["b"] in nos and comprimento(self.pts(e)) <= max(larg * 1.8, 20) and \
                    all(projeta(q, eixo)[0] <= larg * 0.5 + 8 for q in self.pts(e)):
                del self.arestas[e]
        g = self.liga()
        vivos = sorted((projeta(self.nos[i], eixo)[1], i) for i in nos if g.get(i))
        grupos = []
        for s, i in vivos:
            if grupos and s - grupos[-1][0] <= tol_no:
                grupos[-1][1].append(i)
            else:
                grupos.append([s, [i]])
        paradas = []
        for s, ids in grupos:
            s = float(np.mean([projeta(self.nos[i], eixo)[1] for i in ids]))
            if s <= tol_no:
                s = 0.0
            if s >= total - tol_no:
                s = total
            fica = ids[0]
            for o in ids[1:]:
                self.funde_nos(fica, o)
            fora = projeta(self.nos[fica], eixo)
            # a via que chega é prolongada até o eixo; no fim da pista dupla, o eixo é que vai até o nó
            if s in (0.0, total) and len(ids) == 1 and fora[0] <= 3:
                eixo[0 if s == 0.0 else -1] = self.nos[fica]
            else:
                self.nos[fica] = ponto_em(eixo, s)[0]
            paradas.append((s, fica))
        if not paradas or paradas[0][0] > 0:
            paradas.insert(0, (0.0, self.novo_no(eixo[0])))
        if paradas[-1][0] < total:
            paradas.append((total, self.novo_no(eixo[-1])))
        novos = []
        extra = dict(eixo_de_pista_dupla=True, separacao_m=round(larg, 1), visto=False)
        if len(soma) == 2:
            extra["faixas_fonte"] = soma["a"] + soma["b"]
        for (s0, a), (s1, b) in zip(paradas, paradas[1:]):
            if s1 - s0 < 0.5:
                self.funde_nos(a, b)
                continue
            meio = simplifica(recorta(eixo, s0, s1), 0.4)[1:-1]
            novos.append(self.nova_aresta(a, b, meio, at, fonte, **extra))
        self.arestas = {e: r for e, r in self.arestas.items() if not (r["a"] == r["b"] and comprimento(self.pts(e)) < 1)}
        return novos
