# -*- coding: utf-8 -*-
"""Área urbana a partir das ruas do IBGE. O programa monta e liga a malha; o modelo confere na imagem, corrige e diz os atributos.

Método padrão da área urbana e mista. Etapas: urbano_partida() -> pergunta 1 -> urbano_corrigir(resposta) -> pergunta 2 -> urbano_fechar(resposta) -> gravar(salvar=True).
"""
import collections
import heapq
import json
import math
import os

import numpy as np
from qgis.core import QgsGeometry, QgsPointXY, QgsWkbTypes
from qgis.PyQt.QtCore import QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QColor, QImage, QPainter, QPen, QPolygonF

from . import atributos as A
from .rede import comprimento, ponto_em, projeta, recorta, simplifica
from .rural import FACES
from . import tracado as T

PX, ZOOM, MEIO = 1.5, 1.7, 690          # metros por unidade da grade; ampliação; lado máximo do quadro, em unidades
CAMADA_FACES = "IBGE faces de logradouros 2022"
CAMPOS_NOME = ["NM_TIP_LOG", "NM_TIT_LOG", "NM_LOG"]
MAIOR_AREA = 7e6                         # m²: acima disso as figuras de uma pergunta seriam demais; blocos maiores se dividem em quartos
RAIO_PAR, MAX_PAR = 100.0, 45.0          # m: alcance de um par de correção e maior correção aceita


def _dir(l, s, h=6):
    L = comprimento(l)
    p, q = ponto_em(l, max(0, s - h))[0], ponto_em(l, min(L, s + h))[0]
    d = math.dist(p, q) or 1
    return (q[0] - p[0]) / d, (q[1] - p[1]) / d


class Urbano:
    # ====================================================== partida, só programa
    def _faces_por_nome(self):
        por = collections.defaultdict(list)
        for f, l in self._linhas_ibge(CAMADA_FACES):
            if comprimento(l) > 8:
                por[self._valor_fonte(f, CAMPOS_NOME, "nome")].append(l)
        return por

    def _eixos_curvos(self, L):
        """Eixo da rua curva: ponto a ponto, o meio entre uma face e a face em frente."""
        caixas = [(min(p[0] for p in l), min(p[1] for p in l), max(p[0] for p in l), max(p[1] for p in l)) for l in L]
        feitas = []
        for i in sorted(range(len(L)), key=lambda i: -comprimento(L[i])):
            f, run, runs = L[i], [], []
            for s in np.arange(2, comprimento(f), 8):
                m, u, best = ponto_em(f, s)[0], _dir(f, s), None
                for j, o in enumerate(L):
                    c = caixas[j]
                    if j == i or not (c[0] - 70 <= m[0] <= c[2] + 70 and c[1] - 70 <= m[1] <= c[3] + 70):
                        continue
                    d, w, q, _ = projeta(m, o)
                    if not 5 <= d <= 70 or w < .5 or w > comprimento(o) - .5:
                        continue
                    v, t = ((q[0] - m[0]) / d, (q[1] - m[1]) / d), _dir(o, w)
                    if abs(t[0] * u[0] + t[1] * u[1]) > .85 and abs(v[0] * u[0] + v[1] * u[1]) < .35 and (best is None or d < best[0]):
                        best = (d, ((m[0] + q[0]) / 2, (m[1] + q[1]) / 2))
                if best and not any(projeta(best[1], e)[0] < 8 for e in feitas):
                    run.append(best[1])
                elif run:
                    runs.append(run)
                    run = []
            feitas += [simplifica(r, 1.5) for r in runs + [run] if len(r) >= 3]
        junta = True
        while junta:                                       # emenda os pedaços da mesma rua através dos cruzamentos
            junta, best = False, None
            for i in range(len(feitas)):
                for j in range(i):
                    for a in (0, 1):
                        for b in (0, 1):
                            x, y = feitas[i][::-1] if a else feitas[i], feitas[j][::-1] if b else feitas[j]
                            d = math.dist(x[-1], y[0])
                            if d > 75 or (best and d >= best[0]):
                                continue
                            va, vb = (x[-1][0] - x[-2][0], x[-1][1] - x[-2][1]), (y[1][0] - y[0][0], y[1][1] - y[0][1])
                            g = (y[0][0] - x[-1][0], y[0][1] - x[-1][1])
                            if d > 10 and min(g[0] * v[0] + g[1] * v[1] for v in ((va[0] / (math.hypot(*va) or 1), va[1] / (math.hypot(*va) or 1)), (vb[0] / (math.hypot(*vb) or 1), vb[1] / (math.hypot(*vb) or 1)))) < .6 * d:
                                continue                   # pulo para a rua paralela
                            if (va[0] * vb[0] + va[1] * vb[1]) / ((math.hypot(*va) * math.hypot(*vb)) or 1) > .6:
                                best = (d, i, j, x + y)
            if best:
                feitas = [l for k, l in enumerate(feitas) if k not in best[1:3]] + [best[3]]
                junta = True
        out = []                                           # volta brusca é emenda de ruas paralelas, não curva
        for l in feitas:
            l, i = simplifica(l, 1.5), 0
            for j in range(1, len(l) - 1):
                u, v = (l[j][0] - l[j - 1][0], l[j][1] - l[j - 1][1]), (l[j + 1][0] - l[j][0], l[j + 1][1] - l[j][1])
                if u[0] * v[0] + u[1] * v[1] < 0:
                    out.append(l[i:j + 1])
                    i = j
            out.append(l[i:])
        return [l for l in out if comprimento(l) >= 40]

    def _corta_sem_face(self, por, maior=70.0, passo=8.0):
        """Tira o trecho em que o eixo atravessou, reto, um vazio das faces da rua: ali ela pode fazer curva. Cruzamento não conta."""
        tiradas, self._vazios = 0, []
        for e in list(self.rede.arestas):
            p, F = self.rede.pts(e), por.get(self.rede.arestas[e]["at"].get("nome")) or []
            L, run, runs = comprimento(p), [], []
            for k in np.append(np.arange(0, L, passo), L):
                c, a = ponto_em(p, k)
                lados = {}
                for f in F:
                    d, w, q, _ = projeta(c, f)
                    if d <= 45 and .5 < w < comprimento(f) - .5:
                        z = (q[0] - c[0]) * -math.sin(a) + (q[1] - c[1]) * math.cos(a)
                        lados[z > 0] = min(lados.get(z > 0, 99), d)
                # dois lados, e a linha no meio deles; ou um lado só, a uma distância de meia rua
                if (abs(lados[True] - lados[False]) <= 16 if len(lados) == 2 else any(3 <= d <= 16 for d in lados.values())):
                    run = []
                else:
                    if not run:
                        runs.append(run)
                    run.append(k)
            fora = [(r[0], r[-1]) for r in runs if r[-1] - r[0] > maior]
            if not fora:
                continue
            x, ini = self.rede.arestas.pop(e), 0.0
            tiradas += len(fora)
            self._vazios += [(x["at"].get("nome"), ponto_em(p, a)[0], ponto_em(p, b)[0]) for a, b in fora if a > 15 and b < L - 15]
            for a, b in fora + [(L, L)]:
                if a - ini > 15:
                    l = recorta(p, ini, a)
                    na = x["a"] if ini == 0 else self.rede.novo_no(l[0])
                    nb = x["b"] if a >= L else self.rede.novo_no(l[-1])
                    self.rede.nova_aresta(na, nb, l[1:-1], dict(x["at"]), dict(x["fonte"]), origem=x.get("origem"), visto=False)
                ini = b
        self.rede.limpa_nos()
        return tiradas

    def _preenche_vazios(self, por):
        """Onde a avenida ficou interrompida, procura a pista na imagem, guiada pelas faces dela. Sem apoio das faces, fica para o modelo."""
        q, k, feitas = self._base_rural(), 3, 0            # de 3 em 3: 4,5 m, a resolução em que o traçado foi testado
        for nome, a, b in self._vazios:
            F = por.get(nome) or []
            m = .5 * math.dist(a, b) + 120
            pa, pb = self._ao_quadro(a), self._ao_quadro(b)
            f = m / self.est["rural"]["p"]
            H, W = q["val"].shape
            c0, c1, l0, l1 = (int(min(max(v, 0), t)) for v, t in ((min(pa[0], pb[0]) - f, W), (max(pa[0], pb[0]) + f, W), (min(pa[1], pb[1]) - f, H), (max(pa[1], pb[1]) + f, H)))
            val = q["val"][l0:l1:k, c0:c1:k]
            if min(val.shape) < 30:
                continue
            la = lambda z: ((z[0] - c0) / k, (z[1] - l0) / k)
            pix = k * self.est["rural"]["p"]
            tr = T.tracar(T.respostas(q["a"][:, l0:l1:k, c0:c1:k], val, pix), pix, [dict(pontos=[la(pa), la(pb)])], [[la(self._ao_quadro(z)) for z in l] for l in F], [la(pa), la(pb)])
            if not tr:
                continue
            l = [a] + simplifica([self._do_quadro((x * k + c0, y * k + l0)) for x, y in tr[0][1]], 2.0)[1:-1] + [b]
            L = comprimento(l)
            junto = np.mean([min((projeta(ponto_em(l, z)[0], g)[0] for g in F), default=99) <= 40 for z in np.arange(0, L, 8)])
            if junto >= .8 and L <= 1.6 * math.dist(a, b):
                e = self._poe(l, nome, 3.0)
                feitas += e is not None
        return feitas

    def _troca_antiga(self, e):
        """A via desenhada pelo modelo toma o lugar do trecho antigo da mesma rua que corre ao lado dela."""
        novo, nome = self.rede.pts(e), self.rede.arestas[e]["at"].get("nome")
        soltos = []
        for v in [k for k, x in self.rede.arestas.items() if nome and k != e and x["at"].get("nome") == nome and x.get("origem") != "agente"]:
            p = self.rede.pts(v)
            L = comprimento(p)
            z = [projeta(ponto_em(p, L * t)[0], novo) for t in (.15, .5, .85)]
            if L < 15 or not all(12 < d[0] < 45 and .5 < d[1] < comprimento(novo) - .5 for d in z):
                continue
            x = self.rede.arestas.pop(v)
            soltos += [x["a"], x["b"]]
            self.est["excluidas"].append(dict(id=v, nome=nome, origem=x.get("origem"), motivo="trocada pelo traçado do modelo na imagem", linha=[[round(c, 2) for c in q] for q in p]))
        for n in soltos:                                   # a transversal que chegava na linha antiga vai até a nova
            l = self.rede.liga().get(n, [])
            if len(l) == 1 and l[0][0] != e:
                k = "a" if self.rede.arestas[l[0][0]]["a"] == n else "b"
                y = self._raio(l[0][0], k, 60.0, 45.0)
                if y:
                    self._estende(l[0][0], k, y[2])
        return bool(soltos)

    def _osm_viadutos(self):
        """Onde o OpenStreetMap marca viaduto sobre outra via: [nome, x, y], só para o modelo olhar na imagem."""
        out = []
        if not os.path.exists(self._arq("osm.json")):
            return out
        ruas = [(tg, l, {(round(x, 1), round(y, 1)) for x, y in l}) for _, tg, l in self._osm_linhas() if tg.get("highway") not in ("footway", "path", "cycleway", "steps", "service", "pedestrian")]
        for tg, l, _ in ruas:
            if tg.get("bridge") not in ("yes", "viaduct"):
                continue
            c, g = ponto_em(l, comprimento(l) / 2)[0], self._geo(l)
            # passa por cima de outra rua: cruza sem ponto em comum. Se só cruza o córrego, é ponte, de outro agente
            for t2, l2, nos in ruas:
                h = self._geo(l2)
                if l2 is l or t2.get("bridge") or not g.intersects(h):
                    continue
                q = g.intersection(h).pointOnSurface().asPoint()
                if any(math.dist((q.x(), q.y()), n) < 1 for n in nos):
                    continue
                if self._area().contains(QgsPointXY(*c)) and all(math.dist(c, z[3]) > 60 for z in out):
                    out.append([tg.get("name"), *(round(v) for v in self._ao_quadro(c)), c])
                break
        return [z[:3] for z in out]

    def _fora_da_rede(self, l, dist=18.0, minimo=60, passo=5):
        """Pedaços da linha que ainda não correm junto de uma via da rede (só cruzar não conta)."""
        L, cx = comprimento(l), (min(p[0] for p in l) - dist, min(p[1] for p in l) - dist, max(p[0] for p in l) + dist, max(p[1] for p in l) + dist)
        perto = [o for o in (self.rede.pts(e) for e in self.rede.arestas) if min(p[0] for p in o) <= cx[2] and max(p[0] for p in o) >= cx[0] and min(p[1] for p in o) <= cx[3] and max(p[1] for p in o) >= cx[1]]
        ks, em = np.append(np.arange(0, L, passo), L), []
        for k in ks:
            q, ang = ponto_em(l, k)
            em.append(any(d <= dist and abs(math.sin(a - ang)) < .35 for d, _, _, a in (projeta(q, o) for o in perto)))
        out, i = [], 0
        blocos = []
        while i < len(ks):
            j = i
            while j + 1 < len(ks) and em[j + 1] == em[i]:
                j += 1
            blocos.append([em[i] and ks[j] - ks[i] >= 40, ks[i], ks[min(j + 1, len(ks) - 1)]])
            i = j + 1
        for tira, a, b in blocos:
            if not tira and out and out[-1][1] == a:
                out[-1][1] = b
            elif not tira:
                out.append([a, b])
        return [recorta(l, a, b) if (a, b) != (0, L) else l for a, b in out if b - a >= minimo]

    def _poe(self, l, nome=None, tol=1.0, fonte="oficial:faces", **at):
        a = dict(A.padrao(self.modelo, 5), **at)
        n = []
        for q in (l[0], l[-1]):
            i = self.rede.conecta(q, tol) if self.rede.arestas else None
            n.append(i if i is not None else self.rede.novo_no(q))
        if n[0] == n[1] and comprimento(l) < 60:
            return None
        fo = {k: "padrao" for k in a}
        if nome:
            a["nome"], fo["nome"] = nome, FACES
        fo["tipo"] = FACES if fonte.startswith("oficial") else "imagem"
        return self.rede.nova_aresta(n[0], n[1], l[1:-1], a, fo, origem=fonte, visto=True)

    def _numera(self):
        """Um número por rua: trechos seguidos de mesmo nome. Quem já tem número o mantém."""
        r = self.rede
        prox = max([x.get("grupo") or 0 for x in r.arestas.values()] + [0]) + 1
        liga = r.liga()
        for e in sorted(r.arestas, key=lambda e: (-r.pts(e)[0][1], e)):
            if r.arestas[e].get("grupo"):
                continue
            fila, nome = [e], r.arestas[e]["at"].get("nome")
            while fila:
                k = fila.pop()
                x = r.arestas[k]
                if x.get("grupo"):
                    continue
                x["grupo"] = prox
                if nome:
                    fila += [j for n in (x["a"], x["b"]) for j, _ in liga[n] if not r.arestas[j].get("grupo") and r.arestas[j]["at"].get("nome") == nome]
            prox += 1

    def _raio(self, e, k, alcance, lado=0.0):
        """Primeira via em frente à ponta k ("a" ou "b") de e, até alcance; se não houver, a mais próxima ao lado. (distância, via, ponto)."""
        r, x = self.rede, self.rede.arestas[e]
        p = r.pts(e) if k == "b" else r.pts(e)[::-1]
        c = p[-1]
        u = next((q for q in reversed(p[:-1]) if math.dist(q, c) > 12), p[0])
        d = math.dist(u, c) or 1
        raio = self._geo([c, (c[0] + (c[0] - u[0]) / d * alcance, c[1] + (c[1] - u[1]) / d * alcance)])
        eu, melhor = QgsGeometry.fromPointXY(QgsPointXY(*c)), None
        for f in r.arestas:
            if f == e or x[k] in (r.arestas[f]["a"], r.arestas[f]["b"]):
                continue
            g = self._linha_g(f)
            if g.distance(eu) > alcance:
                continue
            i = raio.intersection(g)
            frente = not i.isEmpty()
            q = (i if frente else g).nearestPoint(eu).asPoint()
            m = q.distance(QgsPointXY(*c))
            if not frente and ((q.x() - c[0]) * (c[0] - u[0]) + (q.y() - c[1]) * (c[1] - u[1])) < -.3 * m * d:
                continue                                   # ao lado, mas voltando: faria um zigue-zague
            if (frente or m <= lado) and (melhor is None or (not frente, m) < melhor[0]):
                melhor = ((not frente, m), f, (q.x(), q.y()))
        return melhor and (melhor[0][1], melhor[1], melhor[2])

    def _ate_a_moldura(self, e, k, alcance):
        """(distância, ponto logo depois da moldura) em frente à ponta k de e, ou None."""
        p = self.rede.pts(e) if k == "b" else self.rede.pts(e)[::-1]
        c = p[-1]
        u = next((q for q in reversed(p[:-1]) if math.dist(q, c) > 12), p[0])
        d = math.dist(u, c) or 1
        v = ((c[0] - u[0]) / d, (c[1] - u[1]) / d)
        i = self._geo([c, (c[0] + v[0] * alcance, c[1] + v[1] * alcance)]).intersection(QgsGeometry(self._area()).convertToType(QgsWkbTypes.GeometryType.LineGeometry, True))
        if i.isEmpty():
            return None
        m = i.distance(QgsGeometry.fromPointXY(QgsPointXY(*c)))
        return m, (c[0] + v[0] * (m + 5), c[1] + v[1] * (m + 5))

    def _vem_de_fora(self):
        """Vias que entram pela moldura e acabam dentro: o comprimento todo não se conhece, então o mínimo não as tira."""
        for n, e, _, b in self._pontas():                  # a face do IBGE para alguns metros antes da moldura
            m = None if b or e not in self.rede.arestas else self._ate_a_moldura(e, "a" if self.rede.arestas[e]["a"] == n else "b", 20.0)
            if m:
                r, k = self.rede.arestas[e], "a" if self.rede.arestas[e]["a"] == n else "b"
                r["meio"] = [self.rede.nos[n]] + list(r["meio"]) if k == "a" else list(r["meio"]) + [self.rede.nos[n]]
                r[k] = self.rede.novo_no(m[1])
        self.rede.limpa_nos()
        self._corte_final()                                # a poda também corta: os números das vias mudam aqui, não depois
        self._unir()
        p = self._pontas()
        return {e for _, e, _, b in p if b} & {e for _, e, _, b in p if not b}

    def _estende(self, e, k, q):
        """Leva a ponta k de e até q, em cima de outra via, com nó."""
        r = self.rede.arestas.pop(e)
        m = self.rede.conecta(q, 1.0)
        self.rede.arestas[e] = r
        if m is None or m in (r["a"], r["b"]):
            return False
        velho = self.rede.nos[r[k]]
        r["meio"] = [velho] + list(r["meio"]) if k == "a" else list(r["meio"]) + [velho]
        r[k] = m
        return True

    def _liga_claras(self, alcance):
        """Ponta que para pouco antes de outra via, em frente ou encostada: liga. Devolve quantas."""
        feitas = 0
        for n, e, _, borda in self._pontas():
            if borda or e not in self.rede.arestas or n not in (self.rede.arestas[e]["a"], self.rede.arestas[e]["b"]) or len(self.rede.liga().get(n, [])) != 1:
                continue
            k = "a" if self.rede.arestas[e]["a"] == n else "b"
            x = self._raio(e, k, alcance, 12.0)
            feitas += bool(x and self._estende(e, k, x[2]))
        self._noda()
        self.rede.limpa_nos()
        return feitas

    def urbano_partida(self, ajuste=True):
        """Malha inicial, sem o modelo: ruas do IBGE, retas e curvas, ligadas entre si e ajustadas à imagem. Volta o pedido 1."""
        if self._sem_fonte():
            return self._sem_fonte()
        if self._area().area() > MAIOR_AREA:
            return dict(erro=f"Área de {self._area().area() / 1e6:.0f} km², grande demais para as perguntas do método urbano. Divida em quartos: padrao.py classificar faz isso sozinho (BLOCOS.md).")
        self.est["metodo"] = "urbano"
        self.est.setdefault("classe", "escolhida pelo operador")
        b = self._area().boundingBox().buffered(40)
        self.est["rural"] = dict(x0=b.xMinimum(), y1=b.yMaximum(), p=PX, W=math.ceil(b.width() / PX), H=math.ceil(b.height() / PX), itens={})
        self._rural = self._pistas = None
        self._abre_urbano()
        if self._base_rural()["val"].mean() < .5:
            return dict(erro="A imagem não cobre a área.")
        r = self.ruas_das_faces()
        if "erro" in r:
            return r
        por, curvas = self._faces_por_nome(), 0
        cortadas = self._corta_sem_face(por)
        for nome in sorted({d["nome"] for d in r["desenhar"] if d["nome"] and "curva" in d["motivo"]}):
            for l in self._eixos_curvos(por.get(nome, [])):
                for p in self._fora_da_rede(l):
                    curvas += self._poe(p, nome) is not None
        vazios = self._preenche_vazios(por)
        self._noda()
        self._apara(35.0)
        self._funde_cruzamentos()
        self.rede.limpa_nos()
        ligadas = self._liga_claras(45.0)
        fino = self.ajuste_fino() if ajuste else {}
        self._corte_final()
        self._liga_claras(20.0)
        self.rede.remove_minimas(8)
        self.rede.limpa_nos()
        self._numera()
        n = len(self._grupos())
        self._guardar("urbano_partida", vias=len(self.rede.arestas), ruas=n, curvas=curvas, ligadas=ligadas)
        m = self._pergunta(1)
        return dict(m, vias=len(self.rede.arestas), ruas=n, curvas=curvas, pontas_ligadas=ligadas, trechos_sem_face=cortadas, preenchidos=vazios, ajuste={k: fino.get(k) for k in ("antes", "depois")}, km=self._km())

    def _km(self):
        return round(sum(comprimento(self.rede.pts(e)) for e in self.rede.arestas) / 1000, 2)

    def _abre_urbano(self):
        if not getattr(self, "_pistas", None):
            self._pistas = dict(enderecos=[], gps=[], ferrovia=[], vizinhos=[])

    # ============================================================ figuras e texto
    def _faces_orfas(self):
        """Faces do IBGE sem via da rede ao lado: rua que o programa não soube montar."""
        out, area = [], self._area()
        eixos = [self.rede.pts(e) for e in self.rede.arestas]
        for nome, L in self._faces_por_nome().items():
            for l in L:
                c = ponto_em(l, comprimento(l) / 2)[0]
                if comprimento(l) < 40 or not area.contains(QgsPointXY(*c)):
                    continue
                perto = [o for o in eixos if min(p[0] for p in o) - 60 <= c[0] <= max(p[0] for p in o) + 60 and min(p[1] for p in o) - 60 <= c[1] <= max(p[1] for p in o) + 60]
                if self._junto(l, perto, 45) < .5:
                    out.append((nome, l))
        return out

    def _soltas(self):
        """Pontas soltas dentro da área, numeradas: {número: (nó, via)}. A ordem é fixa, de cima para baixo."""
        l = sorted(((-self.rede.nos[n][1], self.rede.nos[n][0], n, e) for n, e, _, b in self._pontas() if not b))
        return {i: (n, e) for i, (_, _, n, e) in enumerate(l, 1)}

    def _quadros_urbanos(self, nome, limpos):
        r, im, (lo, hi) = self.est["rural"], self._imagem_lisa(), self._base_rural()["corte"]
        p, W, H, M, out = r["p"], r["W"], r["H"], 34, []
        tab = np.clip((np.arange(256) - lo) / max(hi - lo, 1) * 255, 0, 255).astype(np.uint8)
        nx, ny = max(1, math.ceil((W - 40) / MEIO)), max(1, math.ceil((H - 40) / MEIO))
        borda = self._area()
        contorno = [[(q.x(), q.y()) for q in anel] for pol in (borda.asMultiPolygon() if borda.isMultipart() else [borda.asPolygon()]) for anel in pol]
        orfas, soltas = self._faces_orfas(), self._soltas()
        vias = [(x.get("grupo"), self.rede.pts(e)) for e, x in self.rede.arestas.items()]
        for j in range(ny):
            for i in range(nx):
                x0, x1, y0, y1 = max(0, W * i // nx - 20), min(W, W * (i + 1) // nx + 20), max(0, H * j // ny - 20), min(H, H * (j + 1) // ny + 20)
                w, h, n = int((x1 - x0) * ZOOM), int((y1 - y0) * ZOOM), max(x1 - x0, y1 - y0)
                q = self._render(r["x0"] + (x0 + n / 2) * p, r["y1"] - (y0 + n / 2) * p, n * p, min(int(n * ZOOM), math.ceil(n * p / self._pixel())), [im])
                b = tab[self._rgb(q.scaled(int(n * ZOOM), int(n * ZOOM), Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation))[:h, :w]]
                fundo = np.full((h, w, 4), 255, np.uint8)
                fundo[..., :3] = b[..., ::-1]
                dados = np.ascontiguousarray(fundo).tobytes()
                tela = lambda q: QPointF((self._ao_quadro(q)[0] + .5 - x0) * ZOOM, (self._ao_quadro(q)[1] + .5 - y0) * ZOOM)
                for com in ((False, True) if limpos else (True,)):
                    tot = QImage(w + M, h + M, QImage.Format.Format_RGB32)
                    tot.fill(QColor("black"))
                    P = QPainter(tot)
                    try:
                        P.setRenderHint(QPainter.RenderHint.Antialiasing)
                        P.translate(M, M)
                        P.save()
                        P.setClipRect(QRectF(0, 0, w, h))
                        P.drawImage(0, 0, QImage(dados, w, h, 4 * w, QImage.Format.Format_RGB32))

                        def linha(l, cor, larg, traco=None):
                            c = QPen(QColor(*cor), larg)
                            c.setCapStyle(Qt.PenCapStyle.FlatCap)
                            if traco:
                                c.setDashPattern(traco)
                            P.setPen(c)
                            P.drawPolyline(QPolygonF([tela(q) for q in l]))

                        def escreve(q, texto, cor, tam):
                            P.setFont(self._fonte(tam))
                            for dx, dy, c in [(a_, b_, (0, 0, 0)) for a_ in (-2, 0, 2) for b_ in (-2, 0, 2) if a_ or b_] + [(0, 0, cor)]:
                                P.setPen(QColor(*c))
                                P.drawText(QPointF(q.x() + dx, q.y() + dy), texto)
                        for l in contorno:
                            linha(l, (255, 40, 40), 2)
                        if com:
                            for _, l in orfas:
                                linha(l, (255, 150, 0), 2)
                            for _, l in vias:
                                linha(l, (255, 0, 255), 2, [5, 6])
                            for g in {g for g, _ in vias}:   # número da rua, repetido a cada tanto dentro do quadro
                                postos = []
                                for l in sorted((l for k, l in vias if k == g), key=comprimento, reverse=True):
                                    L = comprimento(l)
                                    for s in np.arange(min(60, L / 2), L, 120):
                                        q = tela(ponto_em(l, s)[0])
                                        if 15 < q.x() < w - 45 and 20 < q.y() < h - 10 and all(math.hypot(q.x() - z.x(), q.y() - z.y()) > 300 for z in postos):
                                            postos.append(q)
                                            escreve(QPointF(q.x() + 5, q.y() - 5), str(g), (255, 255, 0), 17)
                            for k, (no, _) in soltas.items():
                                q = tela(self.rede.nos[no])
                                P.setPen(QPen(QColor(0, 255, 255), 2))
                                P.drawEllipse(q, 9, 9)
                                escreve(QPointF(q.x() + 11, q.y() + 14), f"P{k}", (0, 255, 255), 17)
                        c = QPen(QColor(255, 255, 255), 1)
                        c.setDashPattern([2, 22])
                        P.setPen(c)
                        for k in range(0, max(W, H), 50):
                            if x0 <= k < x1:
                                P.drawLine(QPointF((k + .5 - x0) * ZOOM, 0), QPointF((k + .5 - x0) * ZOOM, h))
                            if y0 <= k < y1:
                                P.drawLine(QPointF(0, (k + .5 - y0) * ZOOM), QPointF(w, (k + .5 - y0) * ZOOM))
                        P.restore()
                        P.setPen(QColor("white"))
                        P.setFont(self._fonte(15))
                        for k in range(0, max(W, H), 50):
                            if x0 <= k < x1:
                                P.drawText(QRectF((k + .5 - x0) * ZOOM - 25, -26, 50, 20), int(Qt.AlignmentFlag.AlignCenter), str(k))
                            if y0 <= k < y1:
                                P.drawText(QRectF(-M, (k + .5 - y0) * ZOOM - 10, M - 3, 20), int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter), str(k))
                    finally:
                        P.end()
                    arq = self._arq(f"{nome}_{j + 1}{i + 1}_{'vias' if com else 'limpo'}.png")
                    tot.save(arq)
                    out.append(arq)
        return out

    def _pixel(self):
        """Tamanho do ponto da imagem, em metros."""
        im = self._imagem()
        x = im.rasterUnitsPerPixelX() if im.providerType() == "gdal" else 0
        return max(.3, x * (111320 if im.crs().isGeographic() else math.cos(math.radians(self._centro_graus()[1])) if im.crs().authid() == "EPSG:3857" else 1))

    def _medidas(self, larguras):
        """Onde o perfil da imagem discorda da linha: [via, x, y, metros, lado]. É palpite do programa, para o modelo conferir."""
        por, out = collections.defaultdict(list), []
        for e, x, y, nx, ny, o, nota, _ in self._perfis():
            if nota >= .8 and larguras.get(self.rede.arestas[e]["grupo"], 0) < 28:   # na avenida o perfil gruda numa pista só
                s = 1 if (nx, ny) > (0, 0) or nx > .05 else -1
                por[self.rede.arestas[e]["grupo"]].append((x, y, nx * s, ny * s, o * s))
        for g, l in por.items():
            for x, y, nx, ny, o in l:
                v = [z[4] for z in l if math.hypot(z[0] - x, z[1] - y) <= 200]
                m = float(np.median(v))
                if len(v) >= 3 and abs(m) >= 5 and not any(k[0] == g and math.hypot(k[5] - x, k[6] - y) < 300 for k in out):
                    q = self._ao_quadro((x, y))
                    dx, dy = nx * m, ny * m
                    out.append([g, round(q[0]), round(q[1]), round(abs(m)), "leste" if abs(dx) >= abs(dy) and dx > 0 else "oeste" if abs(dx) >= abs(dy) else "norte" if dy > 0 else "sul", x, y])
        return [k[:5] for k in out]

    def _roteiro_u(self, nome):
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), nome), encoding="utf-8") as f:
            return f.read().replace("{escala}", f"{self.escala:,}".replace(",", ".")).replace("{pixel}", str(PX).replace(".", ","))

    def _lista(self, larguras):
        g, out = self._grupos(), []
        for k, l in sorted(g.items()):
            nome = self.rede.arestas[l[0]]["at"].get("nome")
            t = f"{k}: {nome or 'sem nome'}, {sum(comprimento(self.rede.pts(e)) for e in l):.0f} m"
            if larguras.get(k):
                t += f", {larguras[k]} m entre quadras"
            out.append(t)
        return "\n".join(out)

    def _larguras(self):
        """Distância entre as faces dos dois lados, por rua: rua comum tem de 10 a 20 m; avenida, bem mais."""
        por, out = self._faces_por_nome(), {}
        for k, l in self._grupos().items():
            F, v = por.get(self.rede.arestas[l[0]]["at"].get("nome")) or [], []
            for e in l:
                p = self.rede.pts(e)
                L = comprimento(p)
                for s in np.arange(min(30, L / 2), L, 60):
                    c, a = ponto_em(p, s)
                    lados = {}
                    for f in F:
                        d, w, q, _ = projeta(c, f)
                        if d <= 70 and .5 < w < comprimento(f) - .5:
                            z = (q[0] - c[0]) * -math.sin(a) + (q[1] - c[1]) * math.cos(a)
                            lados[z > 0] = min(lados.get(z > 0, 99), d)
                    if len(lados) == 2:
                        v.append(sum(lados.values()))
            if v:
                out[k] = round(float(np.median(v)))
        return out

    def _pergunta(self, n):
        soltas = self._soltas()
        self.est["soltas"] = {str(k): list(v) for k, v in soltas.items()}
        figs = self._quadros_urbanos("conferir" if n == 1 else "atributos", n == 1)
        texto = self._roteiro_u("urbano_conferir.md" if n == 1 else "urbano_atributos.md")
        px = lambda p: [round(z) for z in self._ao_quadro(p)]
        larg = self._larguras()
        texto += "\n\nPontas soltas [número, x, y, via]: " + json.dumps([[f"P{k}", *px(self.rede.nos[no]), self.rede.arestas[e]["grupo"]] for k, (no, e) in soltas.items()])
        texto += "\nPalpites do programa sobre deslocamento [via, x, y, metros, para onde a rua parece estar]: " + json.dumps(self._medidas(larg), ensure_ascii=False)
        iso = [sorted({self.rede.arestas[e]["grupo"] for e in c}) for c in self._grupos_isolados()]
        if iso:
            texto += "\nGrupos de vias sem ligação com o resto da malha [números]: " + json.dumps(iso[:20]) + ". Procure na imagem por onde se entra em cada um e desenhe a ligação em novas."
        texto += "\nLados de quadra do IBGE sem via, em laranja [nome, início, fim]: " + json.dumps([[a, px(l[0]), px(l[-1])] for a, l in self._faces_orfas()], ensure_ascii=False)
        if n == 1:
            texto += "\nConsulta ao OpenStreetMap, lugares onde ele tem via e a malha não [metros, classe, x, y]: " + json.dumps(self._osm_lugares([self.rede.pts(e) for e in self.rede.arestas], 25.0, 60.0, fora=("service",))) + ". É só onde olhar: desenhe em novas o que a imagem mostra; se ela não mostra, ignore."
            v = self._osm_viadutos()
            if v:
                texto += "\nConsulta ao OpenStreetMap, lugares onde ele marca viaduto [nome, x, y]: " + json.dumps(v, ensure_ascii=False) + ". Confira ali, um por um, se a linha da via de cima segue o viaduto da imagem e se cada alça tem linha; o que faltar entra em novas, e a linha que passa reto por fora do viaduto entra em tirar."
        if n == 2:
            texto += "\nConsulta ao OpenStreetMap, lugares onde ele marca viaduto [nome, x, y]: " + json.dumps(self._osm_viadutos(), ensure_ascii=False) + ". Olhe cada um e ponha em obras os que a imagem confirma."
        texto += "\nVias:\n" + self._lista(larg)
        r = self._pedido(f"pedido_{n}", texto, figs)
        self._guardar("pergunta", n=n, soltas=len(soltas))
        return dict(r, pontas=len(soltas))

    # ================================================================ correções
    def _xy(self, q):
        r = self.est["rural"]
        x, y = float(q[0]), float(q[1])
        if not (-40 <= x <= r["W"] + 40 and -40 <= y <= r["H"] + 40):
            raise ValueError(f"ponto {q} fora da grade")
        return self._do_quadro((x, y))

    def _trecho(self, g, p, q):
        """Divide a rua g nos dois pontos e devolve os trechos entre eles."""
        nos = []
        for c in (p, q):
            l = self._grupos().get(g)
            e = min(l, key=lambda e: projeta(c, self.rede.pts(e))[0])
            if projeta(c, self.rede.pts(e))[0] > 40:
                return None
            pt = projeta(c, self.rede.pts(e))[2]
            perto = min((self.rede.arestas[e][k] for k in "ab"), key=lambda n: math.dist(self.rede.nos[n], pt))
            nos.append(perto if math.dist(self.rede.nos[perto], pt) <= 25 else self.rede.divide(e, pt)[0])
        if nos[0] == nos[1]:
            return None
        l, fila, vem = set(self._grupos()[g]), collections.deque([nos[0]]), {nos[0]: None}
        liga = self.rede.liga()
        while fila:
            n = fila.popleft()
            for e, _ in liga.get(n, []):
                m = self._outro_no(e, n)
                if e in l and m not in vem:
                    vem[m] = (n, e)
                    fila.append(m)
        if nos[1] not in vem:
            return None
        out, n = [], nos[1]
        while vem[n]:
            out.append(vem[n][1])
            n = vem[n][0]
        return out

    def _aplica(self, j):
        """Aplica as correções da resposta. Devolve o que entrou e o que não deu para aplicar."""
        g, feito, nao = self._grupos(), collections.Counter(), []
        soltas = {int(k): v for k, v in self.est.get("soltas", {}).items()}
        por = collections.defaultdict(list)
        for x in j.get("pares") or []:
            try:
                k, a, b = int(x[0]), self._xy(x[1]), self._xy(x[2])
                perto = min((projeta(a, self.rede.pts(e)) for e in g[k]), key=lambda z: z[0])
                n = (-math.sin(perto[3]), math.cos(perto[3]))
                a = perto[2]                               # o ponto "de" vale na própria linha; só conta o que é para o lado
                v = (b[0] - a[0]) * n[0] + (b[1] - a[1]) * n[1]
                if perto[0] > 40 or abs(v) > MAX_PAR:
                    raise ValueError("par longe demais")
                por[k].append((a[0], a[1], n[0], n[1], v, 1.0))
            except (KeyError, ValueError, TypeError, IndexError) as e:
                nao.append(f"par {x}: {e}")
        for k, m in por.items():
            ids = [e for e in g[k] if min(math.dist(ponto_em(self.rede.pts(e), comprimento(self.rede.pts(e)) * t)[0], z[:2]) for z in m for t in (0, .5, 1)) < 3 * RAIO_PAR]
            for e in ids:                                  # vértices no meio, para a correção valer só perto do par
                p = self.rede.pts(e)
                L = comprimento(p)
                self.rede.arestas[e]["meio"] = [ponto_em(p, s)[0] for s in sorted(set(np.arange(40, L - 20, 40)) | {projeta(q, p)[1] for q in p[1:-1]})]
            self.rede.desloca(m, RAIO_PAR, .05, ids)
            for e in ids:
                self.rede.arestas[e]["meio"] = simplifica(self.rede.pts(e), 1.0)[1:-1]
            feito["ruas_deslocadas"] += 1
            feito["pares"] += len(m)
        for x in j.get("duas_pistas") or []:               # avenida com córrego no meio: uma linha em cada pista
            try:
                k, p = int(x[0]), []
                for c in (self._xy(x[1]), self._xy(x[2])):   # o ponto pode estar na pista e a linha no córrego
                    perto = [projeta(c, self.rede.pts(e)) for e in g.get(k, []) if e in self.rede.arestas] + [(z[0] + 40, *z[1:]) for z in (projeta(c, self.rede.pts(e)) for e in self.rede.arestas)]
                    p.append(min(perto, key=lambda z: z[0])[2])
                l = self._caminho(k, *p, fora=3.0)
                if not l:
                    raise ValueError("trecho não achado")
                self._divide_avenida(l[::-1], [self._xy(q) for q in (x[3] if len(x) > 3 else [])])
                feito["avenidas_em_duas_pistas"] += 1
            except (ValueError, TypeError, IndexError, KeyError) as e:
                nao.append(f"duas_pistas {x}: {e}")
        # primeiro o que sai e o que entra; as pontas por último, para ligar também nas vias novas
        for x in j.get("tirar") or []:
            try:
                k = int(x[0] if isinstance(x, list) else x)
                l = self._grupos().get(k)
                if not l:
                    raise ValueError("via não existe")
                if isinstance(x, list) and len(x) == 3:
                    l = self._trecho(k, self._xy(x[1]), self._xy(x[2]))
                    if not l:
                        raise ValueError("trecho não achado")
                for e in l:
                    self.est["excluidas"].append(dict(id=e, nome=self.rede.arestas[e]["at"].get("nome"), origem=self.rede.arestas[e].get("origem"), motivo="o modelo não viu a via na imagem", linha=self._linha(e)))
                    del self.rede.arestas[e]
                feito["tiradas"] += 1
            except (ValueError, TypeError, IndexError) as e:
                nao.append(f"tirar {x}: {e}")
        for x in j.get("novas") or []:
            try:
                l = [self._xy(q) for q in (x["pontos"] if isinstance(x, dict) else x)]
                if len(l) < 2 or comprimento(l) < 25:
                    raise ValueError("curta demais")
                for p in self._fora_da_rede(l, 12.0, 25):
                    nome = self._nome_da_face(p)
                    e = self._poe(p, nome, 15.0, "agente")
                    if e:
                        feito["novas"] += 1
                        feito["trocadas"] += self._troca_antiga(e)
            except (KeyError, ValueError, TypeError) as e:
                nao.append(f"nova {str(x)[:60]}: {e}")
        self._noda()
        for k, c in (j.get("pontas") or {}).items():
            try:
                n, e = soltas[int(str(k).lstrip("Pp"))]
                l = self.rede.liga().get(n, [])
                if len(l) != 1:                            # uma via nova já chegou nela, ou a via dela saiu
                    continue
                e = l[0][0]
                x = self.rede.arestas[e]
                if c == "acaba":
                    self.est.setdefault("pontas_certas", []).append(self.rede.nos[n])
                    feito["pontas_que_acabam"] += 1
                elif c == "liga":
                    z = "a" if x["a"] == n else "b"
                    if x[z] != n:
                        raise ValueError("ponta mudou")
                    y, m = self._raio(e, z, 130.0, 30.0), self._ate_a_moldura(e, z, 130.0)
                    if m and (not y or m[0] < y[0]):       # a rua segue para fora da área
                        x["meio"] = [self.rede.nos[n]] + list(x["meio"]) if z == "a" else list(x["meio"]) + [self.rede.nos[n]]
                        x[z] = self.rede.novo_no(m[1])
                        feito["pontas_levadas_a_moldura"] += 1
                        continue
                    if not y or not self._estende(e, z, y[2]):
                        raise ValueError("sem via em frente")
                    feito["pontas_ligadas"] += 1
            except (KeyError, ValueError, TypeError) as e:
                nao.append(f"ponta {k}: {e}")
        self.rede.limpa_nos()
        self._noda()
        self._funde_cruzamentos()
        self.rede.remove_minimas(8)
        self.rede.limpa_nos()
        feito["ligadas_pelo_programa"] = self._liga_claras(20.0)
        self._numera()
        for k, t in (j.get("duvidas") or {}).items():
            for e in self._grupos().get(int(k), []) if str(k).isdigit() else []:
                self._anota(e, " ".join(str(t).split())[:80])
        return dict(feito), nao

    def _caminho(self, via, p, q, fora=1.0):
        """Trechos entre dois pontos pelo caminho mais curto da malha, seja qual for o número da via (fora: peso de quem não é dela). Nenhum, se a malha não passa pelos dois."""
        nos = []
        for c in (p, q):
            l = []
            for e, r in self.rede.arestas.items():
                d, w, _, _ = projeta(c, self.rede.pts(e))  # ao lado da via vale mais que depois da ponta dela: a cabeceira fica além do cruzamento
                l.append((d - (8 if r.get("grupo") == via else 0) + (0 if .5 < w < comprimento(self.rede.pts(e)) - .5 else 15), e))
            e = min(l)[1]
            pt = projeta(c, self.rede.pts(e))[2]
            if math.dist(c, pt) > 20:
                return None
            perto = min((self.rede.arestas[e][k] for k in "ab"), key=lambda n: math.dist(self.rede.nos[n], pt))
            nos.append(perto if math.dist(self.rede.nos[perto], pt) <= 8 else self.rede.divide(e, pt)[0])
        if nos[0] == nos[1]:
            return None
        liga, fila, vem = self.rede.liga(), [(0.0, nos[0], None)], {}
        while fila:
            d, n, de = heapq.heappop(fila)
            if n in vem or d > fora * (1.5 * math.dist(p, q) + 30):
                continue
            vem[n] = de
            if n == nos[1]:
                out = []
                while vem[n]:
                    out.append(vem[n][1])
                    n = vem[n][0]
                return out
            for e, _ in liga.get(n, []):
                heapq.heappush(fila, (d + comprimento(self.rede.pts(e)) * (1 if self.rede.arestas[e].get("grupo") == via else fora), self._outro_no(e, n), (n, e)))
        return None

    def _obras(self, l, nao):
        """Viaduto e túnel: junta num trecho só o pedaço entre as cabeceiras, sem nó com o que passa por baixo. {via: tipo}."""
        out = {}
        for x in l:
            try:
                t = {"viaduto": 302, "tunel": 101, "túnel": 101}[str(x[0]).lower()]
                T = self._caminho(int(x[1]), self._xy(x[2]), self._xy(x[3]))
                if not T:
                    raise ValueError("trecho não achado")
                liga = collections.Counter(n for e in T for n in (self.rede.arestas[e]["a"], self.rede.arestas[e]["b"]))
                n = next(k for k in (self.rede.arestas[T[0]]["a"], self.rede.arestas[T[0]]["b"]) if liga[k] == 1)
                ini, pts, r = n, [self.rede.nos[n]], self.rede.arestas[T[0]]
                # a malha pode dar um passo pela via de baixo, onde a de cima foi cortada: esse pedaço fica
                nome = lambda e: self.rede.arestas[e]["at"].get("nome")
                baixo = {e for e in T[1:-1] if nome(e) not in (nome(T[0]), nome(T[-1]))}
                for e in T:
                    p = self.rede.pts(e)
                    pts += (p if self.rede.arestas[e]["a"] == n else p[::-1])[1:]
                    n = self._outro_no(e, n)
                if baixo:                                  # de cabeceira a cabeceira em linha reta, sem o degrau
                    pts = [pts[0], pts[-1]]
                for e in set(T) - baixo:
                    del self.rede.arestas[e]
                e = self.rede.nova_aresta(ini, n, pts[1:-1], dict(r["at"]), dict(r["fonte"]), origem=r.get("origem"), visto=True)
                y = self.rede.arestas[e]
                y["grupo"], y["at"]["tipo_elemento_viario"] = r.get("grupo"), t
                if "lido" in r:
                    y["lido"] = r["lido"]
                out[e] = t
            except (KeyError, ValueError, TypeError, IndexError, StopIteration) as e:
                nao.append(f"obra {x}: {e}")
        return out

    def _nome_da_face(self, l):
        F = self._linhas_ibge(CAMADA_FACES)
        n = collections.Counter()
        for u, w, j in self._casar(l, [x for _, x in F], 35, minimo=40):
            if j is not None:
                n[self._valor_fonte(F[j][0], CAMPOS_NOME, "nome")] += w - u
        x = n.most_common(1)
        return x[0][0] if x and x[0][0] and x[0][1] > .4 * comprimento(l) else None

    def _lida(self, resposta):
        try:
            return self._json_da(resposta)
        except ValueError as x:
            return dict(erro=f"Resposta fora do formato: {x}. Mande só o JSON.")

    def urbano_corrigir(self, resposta):
        """Aplica a conferência do modelo e devolve o pedido 2: segunda olhada e atributos."""
        j = self._lida(resposta)
        if "erro" in j:
            return j
        self._abre_urbano()
        feito, nao = self._aplica(j)
        self._guardar("urbano_corrigir", feito=feito, nao=nao[:20])
        return dict(self._pergunta(2), feito=feito, nao_aplicado=nao, km=self._km())

    def urbano_fechar(self, resposta):
        """Últimas correções, atributos e fechamento da geometria. Depois, gravar(salvar=True), que roda as duas rotinas do DSGTools."""
        j = self._lida(resposta)
        if "erro" in j:
            return j
        try:
            pad = self._codigos(j["padrao"])
        except (KeyError, ValueError, TypeError) as x:
            return dict(erro=f"Falta o padrao no formato [tipo, revestimento, faixas, pistas, canteiro]: {x}")
        self._abre_urbano()
        nao, visto = [], {}
        for x in [[k, v] for k, v in (j.get("vias") or {}).items()] + list(j.get("trechos") or []):
            try:                                           # antes das correções: os números ainda são os da figura
                k, at = int(x[0]), x[-1]
                l = self._trecho(k, self._xy(x[1]), self._xy(x[2])) if len(x) == 4 else self._grupos().get(k)
                if not l:
                    raise ValueError("via ou trecho não achado")
                for e in l:
                    self.rede.arestas[e]["lido"] = visto[e] = self._codigos(at)
            except (ValueError, TypeError, IndexError) as e:
                nao.append(f"atributo {x}: {e}")
        falta = []
        obras = self._obras(j.get("obras") or [], falta)
        feito, n2 = self._aplica(j)
        nao += n2
        for x in [x for x in j.get("obras") or [] if any(str(x) in f for f in falta)]:  # viaduto desenhado agora, em novas: acha pelo lugar
            try:
                obras.update(self._obras([x], nao))
            except (ValueError, TypeError, IndexError) as e:
                nao.append(f"obra {x}: {e}")
        for e, r in self.rede.arestas.items():
            t, rv, nf, np_, c = r.pop("lido", None) or pad
            self._atribui(e, dict(tipo=t, revestimento=rv, nr_faixas=str(nf), nr_pistas=str(np_), canteiro_divisorio=c, trafego=2 if t == 3 else 1), "imagem")
            if r.get("pista"):                             # cada linha é uma pista só
                self._atribui(e, dict(nr_faixas=str(max(1, int(nf) // 2 if np_ == 2 or nf >= 4 else nf)), nr_pistas="1", canteiro_divisorio=2), "imagem")
        for e, t in obras.items():
            if e in self.rede.arestas:
                self._atribui(e, dict(tipo_elemento_viario=t, material_construcao_elemento_viario=0, posicao_pista_elemento_viario=12), "imagem")
                c = ponto_em(self.rede.pts(e), comprimento(self.rede.pts(e)) / 2)[0]
                o = [n for n, x, y in self._osm_viadutos() if n and math.dist(self._xy([x, y]), c) <= 60]
                if o:                                      # o lado de quadra ao pé do viaduto dá o nome da via de baixo
                    k = "nome_elemento_viario" if o[0].lower().startswith(("viaduto", "túnel")) else "nome"
                    self.rede.arestas[e]["at"][k], self.rede.arestas[e]["fonte"][k] = A.nome_proprio(o[0]), "OpenStreetMap, consulta"
        rot = rep = 0
        poda, div = 0, self.casar_divisa()
        for _ in range(2):
            self._conserta()
            poda += self.podar(self._vem_de_fora())["retiradas"]
            self._conserta()
            self._noda()
            self.rede.limpa_nos()
            rot, rep = (x + y for x, y in zip((rot, rep), (self._rotatorias()["viraram_cruzamento"], self._linhas_repetidas())))
            fim = self.finalizar_geometria()
        soltos = self._avisa_isolados()
        for n, e, dist, _ in self._encontros():
            self._anota(e, f"para a {dist:.0f} m de outra via: conferir se liga")
            self.rede.arestas[e]["manter"] = True
            self.est.setdefault("pontas_certas", []).append(self.rede.nos[n])
        self.est["vistas"] = {n: "urbano" for n in self.janelas(self._lado())["centros"]}
        self.est["varrida"] = True
        self._guardar("urbano_fechar", feito=feito, nao=nao[:20])
        return dict(vias=fim["vias"], km=self._km(), osm=self._osm_viraram(), feito=feito, nao_aplicado=nao, divisa=dict(casadas=div["casadas"], sem_par=len(div.get("sem_par") or [])), pontas_curtas_tiradas=poda, atributos_diferentes_do_padrao=len(visto), obras=len(obras), rotatorias_em_cruzamento=rot, repetidas_tiradas=rep, grupos_isolados=soltos)

    @staticmethod
    def _codigos(x):
        t, rv, nf, np_, c = (int(z) for z in x[:5])
        if not (t in (2, 3, 5) and rv in (1, 2, 3, 4) and 1 <= nf <= 8 and np_ in (1, 2) and c in (1, 2)):
            raise ValueError(f"código fora do domínio: {x}")
        return [t, 3 if rv == 4 and t != 5 else rv, nf, 2 if c == 1 else 1, c]
