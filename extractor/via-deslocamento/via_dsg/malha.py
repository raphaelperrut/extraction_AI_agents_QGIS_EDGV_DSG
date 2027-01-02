# -*- coding: utf-8 -*-
"""Acertos da malha que valem nos dois métodos: grupo isolado, contorno de talhão, rotatória, linha repetida e avenida com córrego no meio."""
import collections
import math

import numpy as np
from qgis.core import QgsGeometry, QgsPointXY

from . import atributos as A
from . import tracado as T
from .rede import comprimento, ponto_em, projeta, simplifica

FINA = 20.0                                                # m: duas linhas mais juntas que isso, com as mesmas pontas, são a mesma via
ROTATORIA = 100.0                                          # m: rotatória menor que isso vira cruzamento simples
PERFIL = 4.5                                               # m: passo do perfil que procura as duas pistas


def _geo(l):
    return QgsGeometry.fromPolylineXY([QgsPointXY(*p) for p in l])


def duas_pistas(a, p, eixo, de=(-116, 23), ate=(-23, 116), larg=(36, 160)):
    """As duas pistas da avenida que tem uma faixa escura ou verde no meio: (linha de um lado, linha do outro), em pixels (coluna, linha).

    a: (3, linhas, colunas); p: metros por pixel; eixo: a linha de hoje, que pode estar na pista, no córrego ou entre os dois.
    """
    L = comprimento(eixo)
    n = max(5, int(L * p / 13))
    Q = np.array([ponto_em(eixo, L * k / (n - 1))[0] for k in range(n)], float)
    for _ in range(6):
        Q[1:-1] = (Q[:-2] + 2 * Q[1:-1] + Q[2:]) / 4
    t = np.gradient(Q, axis=0)
    t /= np.hypot(*t.T)[:, None] + 1e-9
    N, k = np.column_stack([t[:, 1], -t[:, 0]]), np.arange(-34, 35)
    z = k * PERFIL / p
    X, Y = Q[:, None, 0] + z * N[:, None, 0], Q[:, None, 1] + z * N[:, None, 1]
    R = T._le(a[0], Y, X)
    lo, hi = np.percentile(R, (3, 85))
    R = np.clip((R - lo) / max(hi - lo, 1), 0, 1)
    R = np.minimum(R, np.median(R) * 1.12)                 # telhado claro não pode valer mais que asfalto
    w = np.array([1, 2, 3, 4, 3, 2, 1]) / 16
    R = np.stack([np.convolve(np.pad(c, 3, mode="edge"), w, "valid") for c in R.T], 1)
    cs = np.column_stack([np.zeros(n), np.cumsum(R, 1)])
    i0 = lambda m: int(round(m / PERFIL))
    AA, BB = np.meshgrid(np.arange(i0(de[0]), i0(de[1]) + 1), np.arange(i0(ate[0]), i0(ate[1]) + 1), indexing="ij")
    ok = (BB - AA >= i0(larg[0])) & (BB - AA <= i0(larg[1]))
    AA, BB = AA[ok], BB[ok]
    m = lambda i, j: (cs[:, j + 35] - cs[:, i + 34]) / (j - i + 1)
    S = m(AA - 1, AA + 1) + m(BB - 1, BB + 1) - 1.6 * m(AA + 3, BB - 3) - .012 * (BB - AA)
    G, de_, salto = S[0], [], .18 * (abs(AA[:, None] - AA[None]) + abs(BB[:, None] - BB[None]))
    for i in range(1, n):
        W = G[:, None] - salto
        de_.append(W.argmax(0))
        G = W.max(0) + S[i]
    o = [int(G.argmax())]
    for v in de_[::-1]:
        o.append(int(v[o[-1]]))
    o = o[::-1]
    out = []
    for v in (AA[o].astype(float), BB[o].astype(float)):
        for _ in range(4):
            v[1:-1] = (v[:-2] + 2 * v[1:-1] + v[2:]) / 4
        out.append([tuple(q) for q in Q + (v * PERFIL / p)[:, None] * N])
    return out


class Malha:
    def sem_rua(self, longe=150.0):
        """Parte da área a mais de 150 m de qualquer via: num quarto de cidade, é a terra rural que as ruas do IBGE não cobrem."""
        a = self._area()
        g = QgsGeometry.unaryUnion([self._linha_g(e).buffer(longe, 4) for e in self.rede.arestas]) if self.rede.arestas else None
        return round(a.difference(g).area() / a.area(), 3) if g else 1.0

    # ======================================================== grupos isolados
    def _grupos_isolados(self):
        """Conjuntos de vias sem ligação com o resto, nem com a borda da área, do maior para o menor: [[vias]]."""
        liga, vistos, out = self.rede.liga(), set(), []
        for e0 in self.rede.arestas:
            if e0 in vistos:
                continue
            fila, c = [e0], []
            vistos.add(e0)
            while fila:
                e = fila.pop()
                c.append(e)
                for n in (self.rede.arestas[e]["a"], self.rede.arestas[e]["b"]):
                    for k, _ in liga[n]:
                        if k not in vistos:
                            vistos.add(k)
                            fila.append(k)
            out.append(c)
        km = lambda c: sum(comprimento(self.rede.pts(e)) for e in c)
        out.sort(key=km, reverse=True)
        borda = {e for _, e, _, b in self._pontas() if b}
        return [c for c in out[1:] if not borda & set(c)]

    def _candidatas(self, campos, maximo=10, alcance=700.0):
        """Para cada grupo isolado, o caminho mais barato na imagem até o resto da malha: {"L1": linha em metros}. Quem decide é o modelo."""
        p, out = self.est["rural"]["p"], {}
        H, W = campos["brilho"].shape
        C = T.custo(campos[None])[0]
        for c in self._grupos_isolados()[:maximo]:
            meu, eu = np.zeros((H, W), bool), set(c)

            def risca(m, l):
                q = np.array(T._densa([self._ao_quadro(z) for z in l], .7))
                x, y = np.round(q.T).astype(int)
                ok = (x >= 0) & (x < W) & (y >= 0) & (y < H)
                m[y[ok], x[ok]] = True
            for e in c:
                risca(meu, self.rede.pts(e))
            if not meu.any():
                continue
            resto = np.zeros((H, W), bool)
            for e in self.rede.arestas:
                if e not in eu:
                    risca(resto, self.rede.pts(e))
            y, x = np.nonzero(meu)
            f = round(alcance / p)
            r0, r1, c0, c1 = max(0, y.min() - f), min(H, y.max() + f + 1), max(0, x.min() - f), min(W, x.max() + f + 1)
            K = np.where(meu, 1e-4, C)[r0:r1, c0:c1]
            D = T._menor(K, (int(y[0] - r0), int(x[0] - c0)))
            alvo = np.where(resto[r0:r1, c0:c1], D, np.inf)
            q = np.unravel_index(int(alvo.argmin()), alvo.shape)
            if not np.isfinite(alvo[q]):
                continue
            cam = [(i + r0, j + c0) for i, j in T._volta(D, K, (int(y[0] - r0), int(x[0] - c0)), tuple(int(v) for v in q))]
            dentro = [k for k, z in enumerate(cam) if meu[z]]
            cam = [(float(j), float(i)) for i, j in cam[max(dentro or [0]):]]
            if len(cam) < 2 or comprimento(cam) * p > 1.6 * alcance:
                continue
            l = T.endireitar(campos, p, [(cam, [])], [cam[0], cam[-1]])[0] if len(cam) > 12 else [cam[0], cam[-1]]
            out[f"L{len(out) + 1}"] = [self._do_quadro(z) for z in l]
        return out

    def _liga_candidatas(self, escolhidas, **extra):
        """Põe na rede as ligações que o modelo viu na imagem."""
        n = 0
        for l in escolhidas:
            a, b = self.rede.conecta(l[0], 15.0), self.rede.conecta(l[-1], 15.0)
            if a is None or b is None or a == b:
                continue
            viz = self.rede.arestas[self.rede.liga()[a][0][0]]
            self.rede.nova_aresta(a, b, simplifica(l, 1.5)[1:-1], dict(viz["at"]), dict(viz["fonte"]), origem="agente", visto=True, grupo=viz.get("grupo"))
            n += 1
        self._noda()
        self.rede.limpa_nos()
        return n

    def _avisa_isolados(self):
        g = self._grupos_isolados()
        for c in g:
            for e in c:
                self._anota(e, "grupo sem ligação com o resto: conferir")
        return len(g)

    # ==================================================== contorno de talhão
    def _tira_contornos(self, limite=250.0):
        """Caminho que sai de uma via e volta à mesma via sem servir a ninguém é contorno de talhão ou de mata, não via."""
        itens, grupos = self.est["rural"].get("itens", {}), self._grupos()
        de = {e: itens.get(str(k), {}).get("via", -k) for k, l in grupos.items() for e in l}
        sedes, fora = [QgsPointXY(*p) for p in self._pistas["enderecos"]], []
        for k, l in sorted(grupos.items()):
            ar = self.rede.arestas
            if str(k) not in itens or any(ar[e]["at"].get("tipo") != 3 or ar[e]["at"].get("sigla") or ar[e]["at"].get("nome") or ar[e].get("manter") for e in l):
                continue
            liga, v, hosp = self.rede.liga(), {de[e] for e in l}, collections.defaultdict(set)
            for e in l:
                for n in (ar[e]["a"], ar[e]["b"]):
                    for o, _ in liga[n]:
                        if de.get(o, -o) not in v:
                            hosp[n].add(de.get(o, -o))
            L = sum(comprimento(self.rede.pts(e)) for e in l)
            fecha = any(ar[e]["a"] == ar[e]["b"] for e in l)
            if not (len(hosp) >= 2 or hosp and fecha) or len(set().union(*hosp.values())) != 1 or L < limite or any(len(liga[n]) == 1 for e in l for n in (ar[e]["a"], ar[e]["b"])):
                continue                                   # não volta à mesma via, tem outra via ligada a ele ou uma ponta que segue
            u = QgsGeometry.unaryUnion([self._linha_g(e) for e in l])
            pes = [QgsPointXY(*self.rede.nos[n]) for n in hosp]
            if any(u.distance(QgsGeometry.fromPointXY(s)) <= 60 and min(s.distance(q) for q in pes) > 60 for s in sedes) or sum(self._junto(self.rede.pts(e), self._pistas["gps"], 25) * comprimento(self.rede.pts(e)) for e in l) >= .5 * L:
                continue
            for e in l:
                linha = self._linha(e)
                x = ar.pop(e)
                self.est["excluidas"].append(dict(id=e, nome=None, origem=x.get("origem"), motivo="contorno de talhão ou mata: sai de uma via e volta à mesma, sem chegar a sede", linha=linha))
            fora.append(k)
        self.rede.limpa_nos()
        return len(fora)

    # ============================================= rotatória e linha repetida
    def _faces_da_malha(self):
        """Faces da malha: [(polígono, [vias da beira])]."""
        vias = {e: self._linha_g(e) for e in self.rede.arestas}
        if not vias:
            return []
        out = []
        for f in QgsGeometry.polygonize([QgsGeometry.unaryUnion(list(vias.values()))]).asGeometryCollection():
            b, cx = f.buffer(.05, 2), f.boundingBox()
            out.append((f, [e for e, g in vias.items() if g.boundingBox().intersects(cx) and b.contains(g)]))
        return out

    def _solta_obra(self, e):
        return self.rede.arestas[e]["at"].get("tipo_elemento_viario") in (None, A.NAO_APLICA)

    def _rotatorias(self):
        """Rotatória menor que 100 m vira cruzamento; na maior ficam o anel e uma chegada por via, sem os triângulos."""
        feitas, limpas = 0, 0
        for f, l in self._faces_da_malha():
            d = 2 * math.sqrt(f.area() / math.pi)
            r = 4 * math.pi * f.area() / f.length() ** 2
            if not (25 <= d <= 200 and r >= .85) or not l or len(f.asPolygon()[0]) < 7 or any(e not in self.rede.arestas or not self._solta_obra(e) for e in l):
                continue
            nos = {n for e in l for n in (self.rede.arestas[e]["a"], self.rede.arestas[e]["b"])}
            if d < ROTATORIA:
                c = f.centroid().asPoint()
                for e in l:
                    del self.rede.arestas[e]
                fica = min(nos)
                for n in nos - {fica}:
                    self.rede.funde_nos(fica, n)
                self.rede.nos[fica] = (c.x(), c.y())
                feitas += 1
                continue
            # anel grande: duas pernas da mesma via formam um triângulo com ele; fica uma só
            liga = self.rede.liga()
            perna = collections.defaultdict(list)
            for n in nos:
                for e, _ in liga.get(n, []):
                    if e not in l and comprimento(self.rede.pts(e)) < 90 and self._outro_no(e, n) not in nos:
                        perna[self._outro_no(e, n)].append(e)
            for v in perna.values():
                for e in sorted(v, key=lambda e: comprimento(self.rede.pts(e)))[1:]:
                    if self._solta_obra(e):
                        self.rede.arestas.pop(e, None)
                        limpas += 1
        if feitas or limpas:
            self.rede.limpa_nos()
            self._unir()
        return dict(viraram_cruzamento=feitas, triangulos=limpas)

    def _linhas_repetidas(self):
        """Duas linhas quase juntas com as mesmas pontas são a mesma via: fica a que tem sigla, nome ou é mais curta."""
        n = 0
        for f, l in self._faces_da_malha():
            if 2 * f.area() / f.length() >= FINA or len(l) < 2 or any(e not in self.rede.arestas or self.rede.arestas[e].get("pista") or not self._solta_obra(e) for e in l):
                continue
            nomes = {self.rede.arestas[e]["at"].get("nome") for e in l} - {None}
            if len(nomes) > 1 and 2 * f.area() / f.length() >= 8:
                continue                                   # ruas de nomes diferentes: são duas mesmo
            grau = {k: len(v) for k, v in self.rede.liga().items()}
            # só sai a beira inteira entre dois cruzamentos: assim nada que chega nela fica solto
            sai = [e for e in l if comprimento(self.rede.pts(e)) >= .3 * f.length() and min(grau[self.rede.arestas[e][k]] for k in "ab") >= 3]
            if sai:
                at = lambda e: self.rede.arestas[e]["at"]
                e = min(sai, key=lambda e: (bool(at(e).get("sigla")), bool(at(e).get("nome")), at(e).get("tipo") == 2, -comprimento(self.rede.pts(e))))
                linha = self._linha(e)
                x = self.rede.arestas.pop(e)
                self.est["excluidas"].append(dict(id=e, nome=x["at"].get("nome"), origem=x.get("origem"), motivo="linha repetida: a mesma via já está desenhada ao lado", linha=linha))
                n += 1
        for _, e, L, b in self._pontas():                  # com uma ponta solta não fecha face: compara com a vizinha
            x = self.rede.arestas.get(e)
            if b or not x or x.get("pista") or x["at"].get("sigla") or L < 40 or not self._solta_obra(e):
                continue
            cx = self._linha_g(e).boundingBox().buffered(FINA)
            outras = [self.rede.pts(k) for k in self.rede.arestas if k != e and self._linha_g(k).boundingBox().intersects(cx)]
            if self._junto(self.rede.pts(e), outras, FINA * .8) >= .8:
                linha = self._linha(e)
                del self.rede.arestas[e]
                self.est["excluidas"].append(dict(id=e, nome=x["at"].get("nome"), origem=x.get("origem"), motivo="linha repetida: a mesma via já está desenhada ao lado", linha=linha))
                n += 1
        if n:
            self.rede.limpa_nos()
            self._unir()
        return n

    # ================================================ avenida com córrego no meio
    def _divide_avenida(self, T_, pontes=()):
        """Troca os trechos seguidos T_, que formam um eixo só, por uma linha em cada pista. A rua lateral liga na pista do seu lado; só a ponte atravessa."""
        r = self.rede
        cont = collections.Counter(n for e in T_ for n in (r.arestas[e]["a"], r.arestas[e]["b"]))
        pontas = [n for n in (r.arestas[T_[0]]["a"], r.arestas[T_[0]]["b"]) if cont[n] == 1]
        if not pontas:
            raise ValueError("o trecho dá a volta")
        ini = n = pontas[0]
        eixo, nos = [r.nos[n]], []
        for e in T_:
            l = r.pts(e)
            eixo += (l if r.arestas[e]["a"] == n else l[::-1])[1:]
            n = self._outro_no(e, n)
            nos.append(n)
        fim = nos.pop()
        if comprimento(eixo) < 80:
            raise ValueError("trecho curto demais para duas pistas")
        q = self._base_rural()
        lados = [simplifica([self._do_quadro(z) for z in l], 2.0) for l in duas_pistas(q["a"], self.est["rural"]["p"], [self._ao_quadro(z) for z in eixo])]
        x = r.arestas[T_[0]]
        for e in T_:
            del r.arestas[e]
        liga, novas = r.liga(), [[], []]
        for l in lados:                                    # no fim das duas pistas a avenida volta a uma linha só, se continuar
            for n, k in ((ini, 0), (fim, -1)):
                if liga.get(n):
                    l[k:k + 1 or None] = [r.nos[n], l[k]] if k == 0 else [l[k], r.nos[n]]
        for i, l in enumerate(lados):
            a = ini if liga.get(ini) else r.novo_no(l[0])
            b = fim if liga.get(fim) else r.novo_no(l[-1])
            novas[i].append(r.nova_aresta(a, b, l[1:-1], dict(x["at"], nr_pistas="1", canteiro_divisorio=2), dict(x["fonte"]), origem="agente", visto=True, grupo=x.get("grupo"), pista=True))

        def prende(lado, p):
            """Nó da pista no ponto mais perto de p."""
            e = min(novas[lado], key=lambda e: projeta(p, r.pts(e))[0])
            n, l = r.divide(e, projeta(p, r.pts(e))[2])
            novas[lado] += [k for k in l if k not in novas[lado]]
            return n
        pontes, usadas = [tuple(z) for z in pontes], set()
        for n in nos:
            c = r.nos[n]
            perto = [k for k, z in enumerate(pontes) if math.dist(z, c) <= 60]
            usadas |= set(perto)
            chegam = {0: None, 1: None}
            for e, k in liga.get(n, []):
                if e not in r.arestas or r.arestas[e][k] != n:
                    continue
                p = r.pts(e) if k == "a" else r.pts(e)[::-1]
                g, acha = _geo(p), []
                for lado in (0, 1):
                    for z in novas[lado]:
                        y = self._linha_g(z).intersection(g)
                        if not y.isEmpty() and y.distance(QgsGeometry.fromPointXY(QgsPointXY(*c))) <= 200:
                            w = y.nearestPoint(QgsGeometry.fromPointXY(QgsPointXY(*c))).asPoint()
                            acha.append((projeta((w.x(), w.y()), p)[1], lado, (w.x(), w.y())))
                if acha:                                   # a parte entre o eixo antigo e a pista some
                    s, lado, w = max(acha)
                    resto = [z for z in p if projeta(z, p)[1] > s + .5]
                else:                                      # a rua não chega a cruzar: vai até a pista do lado dela
                    w = ponto_em(p, min(40, comprimento(p)))[0]
                    lado = min((0, 1), key=lambda i: min(projeta(w, r.pts(z))[0] for z in novas[i]))
                    w, resto = c, p[1:]
                m = prende(lado, w)
                chegam[lado] = chegam[lado] or m
                if self._outro_no(e, n) == m or not resto:
                    del r.arestas[e]
                    continue
                r.arestas[e][k] = m
                r.arestas[e]["meio"] = resto[:-1] if k == "a" else resto[:-1][::-1]
            if perto:
                a, b = (chegam[i] or prende(i, pontes[perto[0]]) for i in (0, 1))
                r.nova_aresta(a, b, [], dict(x["at"], nr_pistas="1", canteiro_divisorio=2), dict(x["fonte"]), origem="agente", visto=True, grupo=x.get("grupo"), pista=True)
        for k, z in enumerate(pontes):
            if k not in usadas:
                r.nova_aresta(prende(0, z), prende(1, z), [], dict(x["at"], nr_pistas="1", canteiro_divisorio=2), dict(x["fonte"]), origem="agente", visto=True, grupo=x.get("grupo"), pista=True)
        r.limpa_nos()
        return [e for l in novas for e in l]
