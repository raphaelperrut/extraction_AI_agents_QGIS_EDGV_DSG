# -*- coding: utf-8 -*-
"""Checagens do revisor. Só leem: cada uma devolve apontamentos e nunca muda uma feição.

Apontamento: cod, grav ("erro" vira flag direto; "confirmar" passa pela triagem), tipo "p"|"l"|"a", geom, fs (códigos das feições), desc, campo.
"""
import collections
import math
import re

import numpy as np
from qgis.core import QgsExpression, QgsExpressionContext, QgsExpressionContextUtils, QgsFeature, QgsGeometry, QgsPointXY, QgsRectangle, QgsSpatialIndex, NULL

from . import nomes as N
from . import relevo as T
from .insumos import COM_FLUXO, area_de, linha, partes_area, partes_linha, poligono
from .rede import comprimento, ponto_em, projeta

IGUAL = 0.02  # pontas mais próximas que isso (m) são o mesmo ponto


def ponto(p):
    return QgsGeometry.fromPointXY(QgsPointXY(*p))


def m1(x):
    return f"{x:.1f}".replace(".", ",") if x < 10 else f"{x:.0f}"


def giro(a, b, c):
    """Mudança de direção em b, em graus, com sinal."""
    x = math.degrees(math.atan2(c[1] - b[1], c[0] - b[0]) - math.atan2(b[1] - a[1], b[0] - a[0]))
    return (x + 180) % 360 - 180


def cruza_a_si(p):
    """Ponto em que a linha cruza a si mesma, ou None."""
    n = len(p)
    if n < 4:
        return None
    a, b = np.asarray(p[:-1], float), np.asarray(p[1:], float)
    fechada = math.dist(p[0], p[-1]) < 1e-6
    for i in range(n - 3):
        r, c, d = b[i] - a[i], a[i + 2:], b[i + 2:]
        s = d - c
        den = r[0] * s[:, 1] - r[1] * s[:, 0]
        w = c - a[i]
        with np.errstate(divide="ignore", invalid="ignore"):
            t, u = (w[:, 0] * s[:, 1] - w[:, 1] * s[:, 0]) / den, (w[:, 0] * r[1] - w[:, 1] * r[0]) / den
        ok = (np.abs(den) > 1e-12) & (t >= 0) & (t <= 1) & (u >= 0) & (u <= 1)
        if i == 0 and fechada:
            ok[-1] = False
        if ok.any():
            k = int(np.flatnonzero(ok)[0])
            return tuple(a[i] + t[k] * r)
    return None


class Checagens:
    """Precisa de Revisor: self.f (feições), self.par, self._dentro, self._borda."""

    def _ap(self, cod, grav, geom, fs, desc, campo=None, tipo="p"):
        self._novos.append(dict(cod=cod, grav=grav, tipo=tipo, geom=geom, fs=list(fs), desc=desc, campo=campo))

    def _de(self, letras):
        return {k: f for k, f in self.f.items() if f["letra"] in letras}

    # ========================================================== geometria
    def _ch_geometria(self):
        for k in self.sem_geometria:
            self._ap("G01", "erro", self._centro_area(), [k], f"{k}: feição sem geometria")
        ids = collections.defaultdict(list)
        for k, f in self.f.items():
            if f["id"] is not None:
                ids[str(f["id"])].append(k)
            c = self._meio(k)
            if f["partes"] > 1:
                self._ap("G01", "erro", c, [k], f"Geometria com {f['partes']} partes; deve ser uma só")
            if f["g"] == "p":
                continue
            curva = f["letra"] == "C"
            for a in f["geom"]:
                for i, (p, q) in enumerate(zip(a, a[1:])):
                    if math.dist(p, q) < 0.01:
                        self._ap("G02", "erro", q, [k], "Vértice duplicado")
                        break
                if f["g"] == "l":
                    if comprimento(a) < 1:
                        self._ap("G03", "erro", c, [k], f"Linha com {m1(comprimento(a))} m")
                        continue
                    q = cruza_a_si(a)
                    if q:
                        self._ap("G04", "erro", q, [k], "Laço: a linha cruza a si mesma")
                    b = [a[0]] + [q for p, q in zip(a, a[1:]) if math.dist(p, q) >= 0.01]
                    g = [giro(*x) for x in zip(b, b[1:], b[2:])]
                    bico = [i for i, x in enumerate(g) if abs(x) > 180 - self.par["bico_graus"]["valor"]]
                    if bico and not q:
                        self._ap("G06", "erro", b[bico[0] + 1], [k], f"Bico: a linha volta sobre si, ângulo de {180 - abs(g[bico[0]]):.0f}°")
                    z = self.par["ziguezague_graus"]["valor"]
                    if not curva and not bico:
                        for i in range(len(g) - 2):
                            x, y, w = g[i:i + 3]
                            if min(abs(x), abs(y), abs(w)) > z and x * y < 0 and y * w < 0 and math.dist(b[i], b[i + 4]) < 200:
                                self._ap("G05", "erro", b[i + 2], [k], "Ziguezague: viradas seguidas para lados opostos")
                                break
            if f["g"] == "a" and not self._geo(k).isGeosValid():
                e = self._geo(k).validateGeometry()
                q = next((x.where() for x in e if x.hasWhere()), None)
                self._ap("G04", "erro", (q.x(), q.y()) if q else c, [k], "Polígono inválido: o contorno cruza a si mesmo")
        for l in ids.values():
            for k in l[1:]:
                self._ap("G07", "erro", self._meio(k), [k, l[0]], f"id: repetido em {l[0]} e {k}; cada feição precisa do seu")
        por = collections.defaultdict(list)
        for k, f in self.f.items():
            if f["letra"] != "D":
                b = self._geo(k).boundingBox()
                por[(f["cam"], round(b.xMinimum()), round(b.yMinimum()), round(b.width()), round(b.height()))].append(k)
        for l in por.values():
            for k in l[1:]:
                if self._geo(k).hausdorffDistance(self._geo(l[0])) < 0.5:
                    self._ap("G08", "erro", self._meio(k), [k, l[0]], f"Feição repetida: igual a {l[0]}")

    # =============================================================== rede
    def _monta_nos(self):
        """self.nos: [(ponto, [(trecho, ponta)])], juntando pontas a até 2 cm."""
        D, cel, nos, self.no_de = self._de("D"), collections.defaultdict(list), [], {}
        for k, f in D.items():
            for x, p in (("a", f["geom"][0][0]), ("b", f["geom"][0][-1])):
                c = (round(p[0]), round(p[1]))
                i = next((i for dx in (-1, 0, 1) for dy in (-1, 0, 1) for i in cel[(c[0] + dx, c[1] + dy)] if math.dist(nos[i][0], p) <= IGUAL), None)
                if i is None:
                    i = len(nos)
                    nos.append((p, []))
                    cel[c].append(i)
                nos[i][1].append((k, x))
                self.no_de[(k, x)] = i
        self.nos = nos
        self.chega = {k: [e for e, x in nos[self.no_de[(k, "a")]][1] if x == "b" and e != k] for k in D}
        self.segue = {k: [e for e, x in nos[self.no_de[(k, "b")]][1] if x == "a" and e != k] for k in D}

    def _ate_confluencia(self, k):
        t, vis = 0, set()
        while k not in vis:
            vis.add(k)
            t += comprimento(self.f[k]["geom"][0])
            l = self.nos[self.no_de[(k, "b")]][1]
            if len(l) != 2 or not self.segue[k]:
                break
            k = self.segue[k][0]
        return t

    def _ch_rede(self):
        D = self._de("D")
        self._monta_nos()
        if not D:
            return
        P, par = {k: f["geom"][0] for k, f in D.items()}, self.par
        cod = {i: k for i, k in enumerate(D)}
        ix, G = QgsSpatialIndex(), {k: linha(p) for k, p in P.items()}
        for i, k in cod.items():
            q = QgsFeature(i)
            q.setGeometry(G[k])
            ix.addFeature(q)

        def perto(p, r):
            return [cod[i] for i in ix.intersects(QgsRectangle(p[0] - r, p[1] - r, p[0] + r, p[1] + r))]
        L = {k: comprimento(p) for k, p in P.items()}
        agua = {k: self._geo(k) for k in self._de("M")}
        S = [(k, f["geom"]) for k, f in self._de("S").items()]
        # sobreposição
        repetidos = set()
        for i, k in cod.items():
            for j in ix.intersects(G[k].boundingBox()):
                o = cod[j]
                if j <= i:
                    continue
                c = G[k] if L[k] <= L[o] else G[o]
                x = c.intersection((G[o] if c is G[k] else G[k]).buffer(1.5, 4))
                if x.length() > max(12, .05 * c.length()):
                    m = max(partes_linha(x), key=comprimento, default=None)
                    if m and comprimento(m) > 12:
                        a, b = (k, o) if L[k] <= L[o] else (o, k)
                        repetidos |= {(a, b), (b, a)}
                        self._ap("R01", "erro", m, [a, b], f"Trechos {a} e {b} sobrepostos em {comprimento(m):.0f} m", tipo="l")
        dupla = {a for a, _ in repetidos}
        passou, presos = set(), set()
        # pontas
        for p, l in self.nos:
            if not self._dentro(p) and self._borda(p) > IGUAL or self._borda(p) <= .5:
                continue
            if len(l) > 1:
                continue
            k, x = l[0]
            if k in dupla:
                continue
            fora = []
            for o in perto(p, 60):
                if o != k:
                    d, s, q, _ = projeta(p, P[o])
                    fora.append((d, o, s, q))
            fora.sort(key=lambda z: z[0])
            # passa do curso
            for d, o, s, q in fora:
                if G[k].distance(G[o]) < IGUAL:
                    # o encontro pode ser no meio do outro trecho ou bem na ponta dele
                    for z in self._pontos_de(G[k].intersection(G[o])) + [e for e in (P[o][0], P[o][-1]) if projeta(e, P[k])[0] <= IGUAL]:
                        t = projeta(z, P[k])[1]
                        r = t if x == "a" else L[k] - t
                        if IGUAL < r < par["passa_max_m"]["valor"] and r < .5 * L[k]:
                            passou.add((k, o))
                            self._ap("R02", "erro", z, [k, o], f"O trecho {k} passa {m1(r)} m do encontro com {o}")
                            break
                    if (k, o) in passou:
                        break
            if any(a == k for a, _ in passou):
                presos.add((k, x))
                continue
            b = self._borda(p)
            if b < par["moldura_max_m"]["valor"] and self.est["moldura"]:
                # a ponta aponta para a moldura?
                r = P[k] if x == "b" else P[k][::-1]
                an = ponto_em(r, max(0, comprimento(r) - 15))[0]
                v = (p[0] - an[0], p[1] - an[1])
                n = math.hypot(*v) or 1
                if self._borda((p[0] + v[0] / n * min(b, 5), p[1] + v[1] / n * min(b, 5))) < b - .4 * min(b, 5):
                    presos.add((k, x))
                    self._ap("R04", "erro", p, [k], f"O trecho não chega à moldura: faltam {m1(b)} m")
                    continue
            if fora and fora[0][0] <= IGUAL:
                o, s = fora[0][1:3]
                if IGUAL < s < L[o] - IGUAL:
                    presos.add((k, x))
                    self._ap("R03", "erro", p, [k, o], f"O trecho {o} não está dividido na confluência com {k}")
                    continue
            lim = par["vao_max_m"]["valor"] if x == "b" else par["vao_max_montante_m"]["valor"]
            na = [m for m, g in agua.items() if g.distance(ponto(p)) < 2]
            if fora and fora[0][0] <= lim and not (na and fora[0][0] > 15):
                presos.add((k, x))
                self._ap("R05", "erro", p, [k, fora[0][1]], f"Ponta sem ligação: faltam {m1(fora[0][0])} m para o trecho {fora[0][1]}")
            elif na and x == "b" and all(self.f[m]["at"].get("tipo") in COM_FLUXO for m in na) and any(
                    G[o].intersects(agua[na[0]]) for o in D if o != k):
                self._ap("R05", "confirmar", p, [k, na[0]], f"O trecho chega à margem de {na[0]} e não se liga ao eixo dela")
            elif x == "b" and not na and not any(math.dist(p, s) < 30 for _, s in S):
                z = self._cota([P[k][0], p])
                if len(self.nos[self.no_de[(k, "a")]][1]) > 1 and z is not None and z[1] - z[0] > 1:
                    self._ap("R09", "erro", P[k], [k], "Sentido do fluxo invertido: o trecho sai do curso principal e sobe", tipo="l")
                else:
                    self._ap("R05", "erro", p, [k], "O curso acaba no meio do terreno: ligar, ou pôr sumidouro se a água some")
            elif x == "a" and not na and not any(math.dist(p, s) < 30 for _, s in S):
                c, lim = self._ate_confluencia(k), self.minimo("ponta_solta_min_mm")
                if c < lim - 1:
                    self._ap("R08", "erro", P[k], [k], f"Nascente com {c:.0f} m, menor que 10 mm ({lim:.0f} m)", tipo="l")
        # sentido do fluxo
        def ruim(l, vira=None):
            e = [("a" if x == "b" else "b") if k == vira else x for k, x in l]
            return len(l) > 1 and len(set(e)) == 1
        maus = {i for i, (p, l) in enumerate(self.nos) if self._dentro(p) and self._borda(p) > 1 and ruim(l) and not {k for k, _ in l} & dupla}
        for k in D:
            n = {self.no_de[(k, "a")], self.no_de[(k, "b")]}
            if n & maus and not any(ruim(self.nos[i][1], k) for i in n):
                outros = [o for i in n & maus for o, _ in self.nos[i][1] if o != k]
                z = self._cota([P[k][0], P[k][-1]])
                # se inverter outro também resolve, fica o que sobe no MDT
                if len(n & maus) < 2 and z is not None and z[1] <= z[0] and any(
                        not any(ruim(self.nos[i][1], o) for i in (self.no_de[(o, "a")], self.no_de[(o, "b")])) for o in outros):
                    continue
                maus -= n
                self._ap("R09", "erro", P[k], [k], "Sentido do fluxo invertido em relação à rede", tipo="l")
        for i in maus:
            p, l = self.nos[i]
            self._ap("R09", "erro", p, [k for k, _ in l], "Sentido do fluxo: " + ("trechos chegam e nenhum sai" if l[0][1] == "b" else "trechos saem e nenhum chega"))
        # nó sem motivo e bifurcação
        M = list(agua.values())
        obras = [self._geo(k) for k in self._de("BESX")]
        campos = [a["nome"] for a in self.modelo["camadas"]["elemnat_trecho_drenagem_l"]["atributos"] if a["nome"] not in ("ordem_strahler", "largura")]
        for p, l in self.nos:
            if not self._dentro(p) or self._borda(p) < 1:
                continue
            q = ponto(p)
            if len(l) == 2 and {x for _, x in l} == {"a", "b"} and l[0][0] != l[1][0]:
                a, b = (self.f[k]["at"] for k, _ in l)
                if all(a.get(c) == b.get(c) for c in campos) and not any(g.distance(q) < 3 for g in obras) and not any(
                        abs(QgsGeometry(g.constGet().boundary()).distance(q)) < 2 for g in M):
                    self._ap("R06", "erro", p, [k for k, _ in l], f"Trechos {l[0][0]} e {l[1][0]} divididos sem motivo: atributos iguais e nada muda ali")
            if sum(x == "a" for _, x in l) > 1 and any(x == "b" for _, x in l) and not any(g.distance(q) < 5 for g in M):
                self._ap("R10", "confirmar", p, [k for k, _ in l], "O curso se divide em dois para jusante fora da água: há dois braços na imagem?")
        # cruzamento sem nó
        for i, k in cod.items():
            for j in ix.intersects(G[k].boundingBox()):
                o = cod[j]
                if j <= i or (k, o) in repetidos or (k, o) in passou or (o, k) in passou or not G[k].crosses(G[o]):
                    continue
                for z in self._pontos_de(G[k].intersection(G[o])):
                    if all(1 < projeta(z, P[t])[1] < L[t] - 1 for t in (k, o)) and self._dentro(z):
                        self._ap("R07", "erro", z, [k, o], f"Trechos {k} e {o} se cruzam sem nó")
                        break

    @staticmethod
    def _pontos_de(g):
        if g.isEmpty():
            return []
        if g.isMultipart() and g.type().value != 0:
            return [q for x in g.asGeometryCollection() for q in Checagens._pontos_de(x)]
        return [(q.x(), q.y()) for q in (g.asMultiPoint() if g.isMultipart() else [g.asPoint()])] if g.type().value == 0 else []

    # ================================================ polígonos e pontos
    def _ch_feicoes(self):
        M, D = self._de("M"), self._de("D")
        GM = {k: self._geo(k) for k in M}
        GD = {k: linha(f["geom"][0]) for k, f in D.items()}
        tudo = QgsGeometry.unaryUnion(list(GM.values())) if GM else QgsGeometry()
        chaves = list(M)
        for i, a in enumerate(chaves):
            for b in chaves[i + 1:]:
                x = GM[a].intersection(GM[b]) if GM[a].intersects(GM[b]) else None
                if x is not None and x.area() > 5 and not self._iguais(a, b):
                    q = x.pointOnSurface().asPoint()
                    self._ap("P01", "erro", (q.x(), q.y()), [a, b], f"Massas d'água {a} e {b} sobrepostas em {x.area():.0f} m²")
        for k, f in M.items():
            g, t = GM[k], f["at"].get("tipo")
            dentro = {e: h.intersection(g).length() for e, h in GD.items() if h.intersects(g)}
            passa = {e: n for e, n in dentro.items() if n > max(10, .02 * D[e]["m"])}
            cabeca = self._meio(k)
            if t in COM_FLUXO and not passa:
                self._ap("P02", "erro", cabeca, [k], "Massa d'água com fluxo sem trecho de drenagem dentro: falta o eixo, ou o tipo está errado")
            elif t not in COM_FLUXO and t not in (None, 9999) and passa:
                self._ap("P03", "erro", cabeca, [k], f"tipo: {self._v(k, 'tipo')}, mas o trecho {next(iter(passa))} passa por dentro", campo="tipo")
            b = QgsGeometry(g.constGet().boundary())
            for e in passa:
                for z in self._pontos_de(GD[e].intersection(b)):
                    s = projeta(z, D[e]["geom"][0])[1]
                    if 3 < s < D[e]["m"] - 3 and self._borda(z) > 3:
                        self._ap("P04", "erro", z, [e, k], f"O trecho {e} não está dividido na margem de {k}")
                        break
            if passa and t in COM_FLUXO and not any(D[e]["at"].get("situacao_em_poligono") in (1, 2) for e in passa):
                self._ap("P05", "confirmar", cabeca, [k], f"Nenhum trecho dentro de {k} está marcado como principal")
            m = self._minimo_de(k)
            if m:
                self._ap("P06", "erro", cabeca, [k], m)
            if t in (10, 11) and not any(self._geo(b).distance(g) < 40 for b in self._de("B")) and not any(self._borda(p) < 5 for p in f["geom"][0]):
                self._ap("P12", "confirmar", cabeca, [k], "Represa ou açude sem barragem desenhada")
            for a in f["geom"][1:]:
                h = poligono([a])
                if not any(self._geo(i).intersects(h) for i, x in self.f.items() if x["letra"] in "IEB") and area_de(a) > 50:
                    q = h.pointOnSurface().asPoint()
                    self._ap("P09", "confirmar", (q.x(), q.y()), [k], f"Buraco de {area_de(a):.0f} m² em {k} sem ilha nem outra feição")
        for e, f in D.items():
            q = ponto_em(f["geom"][0], f["m"] / 2)[0]
            k = next((k for k, g in GM.items() if g.distance(ponto(q)) == 0), None)
            s = f["at"].get("situacao_em_poligono")
            cortado = any(x["cod"] == "P04" and x["fs"][0] == e for x in self._novos)
            if s in (1, 2, 3, 4) and (k is None) != (s == 1) and not cortado:
                self._ap("P05", "erro", q, [e], f"situacao_em_poligono: {self._v(e, 'situacao_em_poligono')}, mas o trecho está " + (f"dentro de {k}" if k else "fora de massa d'água"), campo="situacao_em_poligono")
        for k, f in self._de("IBES").items():
            g, c, t = self._geo(k), self._meio(k), f["at"].get("tipo")
            m = self._minimo_de(k)
            if m:
                self._ap("P06", "erro", c, [k], m)
            da = tudo.distance(g) if GM else 1e9
            if f["letra"] == "I":
                if da > 2:
                    self._ap("P08", "erro", c, [k], "Ilha fora de massa d'água")
                elif f["g"] == "a":
                    for a, h in GM.items():
                        if h.intersection(g).area() > max(5, .02 * g.area()):
                            self._ap("P07", "erro", c, [k, a], f"A massa d'água {a} não tem furo na ilha {k}")
                    for e, h in GD.items():
                        if h.intersection(g).length() > 3:
                            self._ap("P10", "erro", c, [e, k], f"O trecho {e} passa por cima da ilha {k}")
            elif f["letra"] == "B" and da > 25:
                self._ap("P11", "confirmar", c, [k], "Barragem longe de massa d'água")
            elif f["letra"] == "E" and t in range(6, 20) and da > 15 and all(h.distance(g) > 30 for h in GD.values()):
                self._ap("P11", "erro", c, [k], f"{self._v(k, 'tipo')} longe de curso e de massa d'água")
            elif f["letra"] == "S":
                pt = [(math.dist(p, f["geom"]), x) for p, l in self.nos if len(l) == 1 for _, x in l]
                d, x = min(pt, default=(1e9, None))
                if d > 30:
                    self._ap("P13", "erro", c, [k], "Sumidouro ou vertedouro longe de ponta de trecho de drenagem")
                elif (t == 5) != (x == "a"):
                    self._ap("P13", "erro", c, [k], f"tipo: {self._v(k, 'tipo')}, mas ali o curso " + ("nasce" if x == "a" else "acaba"), campo="tipo")
        # contorno e centroide do banco de edição da DSG
        cen, deli = self.auxiliares["centroide_massa_dagua_p"], self.auxiliares["delimitador_massa_dagua_l"]
        if cen:
            for k, g in GM.items():
                l = [at for q, at in cen if g.distance(ponto(q)) == 0]
                if len(l) != 1:
                    self._ap("P14", "erro", self._meio(k), [k], f"{len(l)} centroides dentro de {k}; deve haver um")
                    continue
                d = [c for c in ("nome", "tipo") if l[0].get(c) != M[k]["at"].get(c)]
                if l[0].get("regime", N.REGIME) != N.REGIME:
                    self._ap("P14", "erro", self._meio(k), [k], f"regime: o centroide tem {l[0]['regime']}; deve ser sempre {N.REGIME} (desconhecido)", campo="regime")
                if d:
                    self._ap("P14", "erro", self._meio(k), [k], f"{d[0]}: o centroide tem {l[0].get(d[0])} e o polígono {M[k]['at'].get(d[0])}", campo=d[0])
            for q, _ in cen:
                if self._dentro(q) and tudo.distance(ponto(q)) > 0:
                    self._ap("P14", "erro", q, [], "Centroide de massa d'água fora de qualquer polígono")
        if deli:
            c = QgsGeometry.unaryUnion([linha(p).buffer(1, 4) for p in deli] + [self._geo(k).buffer(2, 4) for k in self._de("B")] + [self._borda_g.buffer(1, 4)])
            for k, g in GM.items():
                r = QgsGeometry(g.constGet().boundary()).intersection(self._area()).difference(c)
                if r.length() > 10:
                    m = max(partes_linha(r), key=comprimento)
                    self._ap("P15", "erro", ponto_em(m, comprimento(m) / 2)[0], [k], f"Contorno de {k} e delimitador não coincidem em {r.length():.0f} m")

    def _iguais(self, a, b):
        return self._geo(a).hausdorffDistance(self._geo(b)) < .5

    def _minimo_de(self, k):
        f, g = self.f[k], self._geo(k)
        if f["g"] == "p" or any(self._borda(q) < 2 for a in f["geom"] for q in a):
            return None
        t, L, A = f["at"].get("tipo"), g.length(), g.area()
        if f["letra"] == "M" and g.buffer(-self.minimo("largura_min_massa_mm") / 2, 6).isEmpty():
            return f'Massa d\'água com menos de {self.minimo("largura_min_massa_mm"):.0f} m de largura (0,8 mm): rio vira linha; lago ou açude sai'
        if f["letra"] == "I" and A < self.minimo("area_min_ilha_mm2"):
            return f'Ilha com {A:.0f} m², menor que 4 mm² ({self.minimo("area_min_ilha_mm2"):.0f} m²): vira ponto'
        if f["letra"] == "B":
            lim = self.minimo("dique_min_mm" if t == 2 else "barragem_min_mm")
            if f["g"] == "l" and L < lim:
                return f"Barragem com {L:.0f} m, menor que {lim:.0f} m"
            if f["g"] == "a" and A < self.minimo("area_min_barragem_mm2"):
                return f'Barragem com {A:.0f} m², menor que 12,5 mm² ({self.minimo("area_min_barragem_mm2"):.0f} m²): vira linha'
        if f["letra"] == "E" and f["g"] == "l" and L < self.minimo("corredeira_min_mm" if t == 12 else "queda_min_mm"):
            return f"{self._v(k, 'tipo')} com {L:.0f} m, menor que o mínimo para linha: vira ponto"
        if f["letra"] == "E" and f["g"] == "a" and t in (8, 14, 15, 16, 17, 18, 19) and A < self.minimo("area_min_ilha_mm2"):
            return f"{self._v(k, 'tipo')} com {A:.0f} m², menor que 4 mm²"
        return None

    # ========================================================== atributos
    def _ch_atributos(self):
        por = collections.defaultdict(list)
        for k, f in self.f.items():
            por[f["cam"]].append(k)
        for n, ks in por.items():
            d = self.modelo["camadas"][n]
            campos = self._campos(d)
            ctx = QgsExpressionContext()
            ctx.appendScopes(QgsExpressionContextUtils.globalProjectLayerScopes(None))
            ctx.setFields(campos)
            ex = [(r, QgsExpression(r["regra"])) for r in d["regras"] if r["atributo"] != "regime"]  # regime: vale a decisão do projeto
            for k in ks:
                at, c, ruim = self.f[k]["at"], self._meio(k), set()
                for a in d["atributos"]:
                    v, nome = at.get(a["nome"]), a["nome"]
                    if a["obrigatorio"] and v in (None, ""):
                        self._ap("A01", "erro", c, [k], f"{nome}: obrigatório e está vazio", nome)
                        ruim.add(nome)
                    elif a.get("valores") and v is not None and str(v) not in a["valores"]:
                        self._ap("A01", "erro", c, [k], f"{nome}: " + ("9999 (a preencher)" if v == 9999 else f"valor {v} fora do domínio"), nome)
                        ruim.add(nome)
                if at.get("regime", N.REGIME) != N.REGIME and "regime" not in ruim:
                    self._ap("A03", "erro", c, [k], f"regime: {self._v(k, 'regime')}; deve ser sempre Desconhecido ({N.REGIME})", "regime")
                q = QgsFeature(campos)
                for i, x in enumerate(campos):
                    q.setAttribute(i, at.get(x.name()) if at.get(x.name()) is not None else NULL)
                ctx.setFeature(q)
                for r, x in ex:
                    if r["atributo"] in ruim or "tipo" in ruim and re.search(r"\btipo\b", r["regra"]):
                        continue
                    if x.evaluate(ctx) and not x.hasEvalError():
                        raro = "incomum" in r["tipo_estilo"].lower()
                        # ilha sem nome: a regra oficial exige; sem carta nem base com o nome, o corretor justifica
                        self._ap("A02", "confirmar" if raro or self.f[k]["letra"] == "I" and r["atributo"] == "nome" else "erro", c, [k], r["descricao"].replace(" - ", ": ", 1), r["atributo"])
                m = N.forma(at.get("nome")) if "nome" in at else None
                if m:
                    self._ap("N01", "erro", c, [k], m, "nome")
        self._ch_coerencia_atributos()
        usados = collections.Counter(f["at"].get("nome") for f in self.f.values() if f["at"].get("nome"))
        for menos, mais in N.parecidos(usados):
            if N.forma(menos) is None:
                for k, f in self.f.items():
                    if f["at"].get("nome") == menos:
                        self._ap("N02", "confirmar", self._meio(k), [k], f'nome: "{menos}" ({usados[menos]}) parecido com "{mais}" ({usados[mais]}): mesmo rio com duas grafias?', "nome")

    def _de_montante(self, k):
        """O trecho e tudo o que chega nele."""
        vis, fila = {k}, [k]
        while fila:
            n = [e for e in self.chega[fila.pop()] if e not in vis]
            vis.update(n)
            fila += n
        return vis

    def _ch_coerencia_atributos(self):
        D = self._de("D")
        maus = {v for x in self._novos if x["cod"][0] == "R" and x["cod"] != "R06" for v in x["fs"]}
        diferente = {}
        for k, f in sorted(D.items(), key=lambda z: len(self._de_montante(z[0]))):
            at, c, s, a = f["at"], self._meio(k), self.segue[k], self.chega[k]
            n = at.get("nome")
            antes, depois = {D[e]["at"].get("nome") for e in a}, {D[e]["at"].get("nome") for e in s}
            entre = {x for x in antes & depois if x}
            if entre and n not in entre:
                self._ap("A04", "erro", c, [k], f'nome: {self._v(k, "nome")}, mas antes e depois o curso é {" ou ".join(sorted(entre))}', "nome")
            elif n and len(a) == 1 and len(self.nos[self.no_de[(k, "a")]][1]) == 2 and None not in antes and N.nome_proprio(n) not in {N.nome_proprio(x) for x in antes}:
                self._ap("A04", "confirmar", c, [k], f'nome: muda de {next(iter(antes))} para {n} sem confluência', "nome")
            if "ordem_strahler" in at and at["ordem_strahler"] is not None and (a or self._borda(f["geom"][0][0]) > 2):
                l = [D[e]["at"].get("ordem_strahler") or 0 for e in a]
                m = max(l, default=0)
                certo = 1 if not l else m + 1 if l.count(m) > 1 else m
                diferente[k] = at["ordem_strahler"] != certo
                if diferente[k] and not self._de_montante(k) & maus:
                    self._ap("A03", "confirmar", c, [k], f"ordem_strahler: {at['ordem_strahler']}, mas pelos trechos que chegam seria {certo}", "ordem_strahler")
        M = self._de("M")
        for k, f in M.items():
            g, t = self._geo(k), f["at"].get("tipo")
            for e, x in D.items():
                if x["at"].get("situacao_em_poligono") == 2 and g.distance(ponto(self._meio(e))) == 0:
                    if t in (1, 2) and x["at"].get("nome") != f["at"].get("nome"):
                        self._ap("A03", "erro", self._meio(k), [k], f"nome: {self._v(k, 'nome')}, mas o trecho {e} dentro dela é {self._v(e, 'nome')}", "nome")
                        break
        for k, f in self._de("C").items():
            c, at = f["at"].get("cota"), f["at"]
            eq = self.est["equidistancia"]
            if c is None or at.get("indice") not in (1, 2, 3):
                continue
            if at["indice"] != 3 and c % eq:
                self._ap("A03", "erro", self._meio(k), [k], f"cota: {c} não é múltiplo da equidistância de {eq} m", "cota")
            elif at["indice"] != 3 and (at["indice"] == 1) != (c % (5 * eq) == 0):
                self._ap("A03", "erro", self._meio(k), [k], f"indice: {self._v(k, 'indice')} na cota {c}; mestra é de {5 * eq} em {5 * eq} m", "indice")

    # ============================================================= relevo
    def _cota(self, p):
        if not self.est["mdt"]:
            return None
        z = self.grade.cota(p)
        return None if np.isnan(z).any() else z

    def _ch_curvas(self):
        C = self._de("C")
        if not C:
            return
        ks, ix = list(C), QgsSpatialIndex()
        G = {k: linha(C[k]["geom"][0]) for k in ks}
        for i, k in enumerate(ks):
            q = QgsFeature(i)
            q.setGeometry(G[k])
            ix.addFeature(q)
        pontas = collections.defaultdict(list)
        for i, k in enumerate(ks):
            p, cota = C[k]["geom"][0], C[k]["at"].get("cota")
            for j in ix.intersects(G[k].boundingBox()):
                if j > i and G[k].intersects(G[ks[j]]):
                    z = self._pontos_de(G[k].intersection(G[ks[j]]))
                    z = [q for q in z if min(math.dist(q, e) for e in (p[0], p[-1])) > 1]
                    if z:
                        self._ap("C01", "erro", z[0], [k, ks[j]], f"Curvas {k} ({cota}) e {ks[j]} ({C[ks[j]]['at'].get('cota')}) se cruzam ou se tocam")
            if math.dist(p[0], p[-1]) > .05:
                for q in (p[0], p[-1]):
                    pontas[(round(q[0]), round(q[1]))].append((k, q))
            if self.est["mdt"] and cota is not None:
                L = comprimento(p)
                z = self.grade.cota([ponto_em(p, s)[0] for s in np.linspace(0, L, max(5, int(L / 40)))])
                d = np.nanmedian(z) - cota
                if abs(d) > .7 * self.est["equidistancia"]:
                    self._ap("C02", "erro", self._meio(k), [k], f"cota: {cota}, mas o MDT ali tem cerca de {np.nanmedian(z):.0f} m", "cota")
        for (x, y), l in pontas.items():
            for k, q in l:
                viz = [o for dx in (-1, 0, 1) for dy in (-1, 0, 1) for o, r in pontas.get((x + dx, y + dy), []) if r is not q and math.dist(r, q) < 1]
                if not viz and self._borda(q) > 3 and self._dentro(q):
                    self._ap("C03", "erro", q, [k], f"A curva {k} ({C[k]['at'].get('cota')}) se interrompe dentro da área")
        for m, f in self._de("M").items():
            if f["at"].get("tipo") not in COM_FLUXO:
                g = self._geo(m)
                for i in ix.intersects(g.boundingBox()):
                    x = G[ks[i]].intersection(g)
                    if x.length() > 15 and C[ks[i]]["at"].get("dentro_massa_dagua") != 1:
                        q = max(partes_linha(x), key=comprimento)
                        self._ap("C04", "confirmar", ponto_em(q, comprimento(q) / 2)[0], [ks[i], m], f"A curva {ks[i]} ({C[ks[i]]['at'].get('cota')}) atravessa a água parada {m}")

    def _cursos_rev(self):
        """Linhas de montante para jusante, com os trechos que as formam."""
        D, usado, out = self._de("D"), set(), []
        cab = sorted(D, key=lambda k: (len(self.chega[k]) > 0, -self._ate_confluencia(k)))
        for k in cab:
            if k in usado:
                continue
            l, p = [], []
            while k and k not in usado:
                usado.add(k)
                l.append(k)
                p += D[k]["geom"][0][1:] if p else D[k]["geom"][0]
                k = next((e for e in self.segue[k] if e not in usado), None)
            out.append((l, p))
        return out

    def _ch_relevo(self):
        D, C = self._de("D"), self._de("C")
        M = {k: self._geo(k) for k in self._de("M")}
        sob, tal = self.par["subida_max_m"]["valor"], self.par["talvegue_max_m"]["valor"]
        inv = {x["fs"][0] for x in self._novos if x["cod"] == "R09"}
        for k, f in D.items():
            if f["at"].get("situacao_em_poligono") in (2, 3, 4) or any(g.distance(ponto(self._meio(k))) == 0 for g in M.values()) or not self.est["mdt"]:
                continue
            p, L = f["geom"][0], f["m"]
            am = [ponto_em(p, s) for s in np.linspace(0, L, max(3, int(L / 25) + 1))]
            z = self.grade.cota([q for q, _ in am])
            if np.isnan(z).all():
                continue
            if np.isfinite(z[[0, -1]]).all() and z[-1] - z[0] > sob and k not in inv:
                self._ap("R09", "confirmar", p, [k], f"Sentido do fluxo invertido? O trecho sobe {m1(float(z[-1] - z[0]))} m no MDT", tipo="l")
                continue
            d = z - np.fmin.accumulate(z)
            if np.nanmax(d) > sob and k not in inv:
                q = am[int(np.nanargmax(d))][0]
                self._ap("C05", "confirmar", q, [k], f"O trecho sobe {m1(float(np.nanmax(d)))} m no MDT, no sentido do fluxo")
            pior, seq = None, 0
            for (q, a), zz in zip(am, z):
                o = np.arange(-120, 121, 10.0)
                s = self.grade.cota(np.stack([q[0] - np.sin(a) * o, q[1] + np.cos(a) * o], 1))
                dz = float(np.nanmin(s[np.abs(o) <= tal]) - np.nanmin(s))
                seq = seq + 1 if dz > 2 and float(zz - np.nanmin(s)) > 3 else 0
                if seq >= 3 and (pior is None or dz > pior[0]):
                    pior = (dz, q)
            if pior:
                self._ap("C06", "confirmar", pior[1], [k], f"Trecho a mais de {tal:.0f} m do fundo do vale no MDT ({m1(pior[0])} m mais alto)")
        if not C:
            return
        cota_ruim = {x["fs"][0] for x in self._novos if x["campo"] == "cota"}  # já apontada: não repetir em cada rio que ela cruza
        G = [(k, f["at"].get("cota"), linha(f["geom"][0])) for k, f in C.items() if k not in cota_ruim]
        for l, p in self._cursos_rev():
            g, pos = linha(p), collections.defaultdict(list)
            for k, cota, h in G:
                if h.boundingBox().intersects(g.boundingBox()):
                    pos[cota] += [(projeta(z, p)[1], z, k) for z in self._pontos_de(h.intersection(g))]
            for cota, z in pos.items():
                z = sorted(z)
                if len(z) > 1 and z[-1][0] - z[0][0] > 5:
                    q = z[1][1]
                    e = min(l, key=lambda e: projeta(q, D[e]["geom"][0])[0])
                    self._ap("C07", "confirmar", q, [e, z[1][2]], f"O curso cruza a curva {cota} {len(z)} vezes: linha ou curva fora do lugar")

    # ============================================================= imagem
    def _mata_em(self, pts):
        _, m, x0, y1, mpp = self._mosaico()
        v = [m[int((y1 - y) / mpp), int((x - x0) / mpp)] for x, y in pts if 0 <= int((y1 - y) / mpp) < m.shape[0] and 0 <= int((x - x0) / mpp) < m.shape[1]]
        return float(np.mean(v)) / 2.55 if v else 0.0

    def _ch_imagem(self):
        """Linha ao lado da faixa de mata, e polígono de água que cobre terra."""
        M = {k: self._geo(k) for k in self._de("M")}
        for k, f in self._de("D").items():
            if any(g.distance(ponto(self._meio(k))) == 0 for g in M.values()):
                continue
            p, L = f["geom"][0], f["m"]
            passo, jan = 15.0, 10
            am = [ponto_em(p, s) for s in np.arange(5, L, passo)]
            O = list(range(-75, 76, 15))
            V = np.array([[self._mata_em([(q[0] - math.sin(a) * o, q[1] + math.cos(a) * o)]) for o in O] for q, a in am])
            melhor = None
            for i in range(0, max(1, len(am) - jan + 1)):
                b = V[i:i + jan]
                if len(b) < min(jan, 5):
                    break
                m = b.mean(0)
                aqui = m[4:7].max()
                j = int(m.argmax())
                if m[j] - aqui > 28 and aqui < 50 and (melhor is None or m[j] - aqui > melhor[0]):
                    melhor = (m[j] - aqui, am[min(len(am) - 1, i + jan // 2)][0], abs(O[j]))
            if melhor:
                self._ap("I01", "confirmar", melhor[1], [k], f"Linha fora da mata ciliar: a faixa de mata está a uns {melhor[2]} m")
        for k, g in M.items():
            r = self._encaixe(g)
            if r is None:
                continue
            aqui, melhor, dx, dy = r
            if aqui < 10:
                self._ap("I02", "confirmar", self._meio(k), [k], "Massa d'água com a mesma cor do entorno: há água ali?")
            elif melhor > 1.3 * aqui + 4:
                self._ap("I02", "confirmar", self._meio(k), [k], f"Contorno fora da água: encaixa melhor {math.hypot(dx, dy):.0f} m para {self._rumo(dx, dy)}")

    @staticmethod
    def _rumo(dx, dy):
        return ("leste", "nordeste", "norte", "noroeste", "oeste", "sudoeste", "sul", "sudeste")[round(math.degrees(math.atan2(dy, dx)) / 45) % 8]

    def _encaixe(self, g):
        """Contraste de cor entre dentro e fora do contorno, no lugar e deslocado em 8 direções: (no lugar, melhor, dx, dy)."""
        rgb, _, x0, y1, mpp = self._mosaico()
        b, folga = g.boundingBox(), 70.0
        n = max(1, int(max(b.width(), b.height()) / mpp / 350))
        c0, c1 = max(0, int((b.xMinimum() - folga - x0) / mpp)), min(rgb.shape[1], int((b.xMaximum() + folga - x0) / mpp))
        l0, l1 = max(0, int((y1 - b.yMaximum() - folga) / mpp)), min(rgb.shape[0], int((y1 - b.yMinimum() + folga) / mpp))
        cor = rgb[l0:l1:n, c0:c1:n].astype(np.float32)
        gt, cel = (x0 + c0 * mpp, mpp * n, 0, y1 - l0 * mpp, 0, -mpp * n), mpp * n
        if min(cor.shape[:2]) < 12:
            return None
        D, F = self._mascara([g], gt, cor.shape[:2]), self._mascara([g.buffer(4 + 14, 6).difference(g.buffer(4, 6))], gt, cor.shape[:2])
        fora_quadro = cor.sum(2) == 0

        def nota(dx, dy):
            v = []
            for m in (D, F):
                y, x = np.nonzero(m)
                y, x = y - int(round(dy / cel)), x + int(round(dx / cel))
                ok = (y >= 0) & (x >= 0) & (y < cor.shape[0]) & (x < cor.shape[1])
                y, x = y[ok], x[ok]
                ok = ~fora_quadro[y, x]
                if ok.sum() < 12:
                    return -1.0
                v.append(cor[y[ok], x[ok]].mean(0))
            return float(np.linalg.norm(v[0] - v[1]))
        aqui = nota(0, 0)
        if aqui < 0:
            return None
        r = max((nota(d * math.cos(a), d * math.sin(a)), d * math.cos(a), d * math.sin(a)) for d in (20.0, 35.0, 50.0) for a in np.arange(8) * math.pi / 4)
        return aqui, r[0], r[1], r[2]

    def _ch_vales(self):
        """Vale do MDT com faixa de mata e sem trecho de drenagem."""
        if not self.est["mdt"]:
            return
        g = self.grade
        F, R, ac = T.escoamento(np.where(np.isnan(g.z), np.nanmin(g.z) - 100, g.z))
        W = g.z.shape[1]
        nossa = QgsGeometry.unaryUnion([linha(f["geom"][0]).buffer(110, 6) for f in self._de("D").values()] + [self._geo(k).buffer(60, 6) for k in self._de("M")])
        area = self._area()
        for c in T.cadeias(R, ac, self.par["area_drenagem_ha"]["valor"] * 1e4 / g.cel ** 2):
            p = [g.xy(k // W, k % W) for k in c["cel"]]
            if len(p) < 3:
                continue
            r = linha(p).intersection(area)
            r = r.difference(nossa) if not nossa.isEmpty() else r
            for q in partes_linha(r):
                L = comprimento(q)
                if L < self.minimo("ponta_solta_min_mm"):
                    continue
                am = [ponto_em(q, s) for s in np.arange(0, L, 25.0)]
                # a mata pode estar até 60 m ao lado do vale do MDT
                fila = [max(self._mata_em([(a[0] - math.sin(t) * o, a[1] + math.cos(t) * o)]) for o in (-60, -40, -20, 0, 20, 40, 60)) for a, t in am]
                z = g.cota([a for a, _ in am])
                lado = np.minimum(g.cota([(a[0] - math.sin(t) * 90, a[1] + math.cos(t) * 90) for a, t in am]), g.cota([(a[0] + math.sin(t) * 90, a[1] - math.cos(t) * 90) for a, t in am])) - z
                if np.mean(fila) > 65 and np.nanmedian(lado) > .8:
                    self._ap("F04", "confirmar", T.alisa(q, 1), [], f"Vale no MDT com mata e sem trecho de drenagem, {L:.0f} m", tipo="l")

    # =============================================================== fonte
    def _ch_ana(self, camada, campo, fonte):
        """Rio da fonte sem trecho. Os nomes que a fonte dá ficam guardados; quem compara é _ch_nomes, com todas as fontes."""
        D = self._de("D")
        L = [(p, n) for p, n, _ in self._linhas_fonte(camada, campo) if n]
        feitos, _ = self._nome_por_perto(L, {k: f["geom"][0] for k, f in D.items()}, 150.0)
        self.est.setdefault("nomes_fontes", {})[fonte] = feitos
        dist, area = self.par["fonte_max_m"]["valor"], self._area()
        nossa = QgsGeometry.unaryUnion([linha(f["geom"][0]).buffer(dist, 6) for f in D.values()] + [self._geo(k).buffer(50, 6) for k in self._de("M")]) if D else QgsGeometry()
        for p, n, _ in self._linhas_fonte(camada, campo):
            r = linha(p).intersection(area)
            r = r.difference(nossa) if not nossa.isEmpty() else r
            for q in partes_linha(r):
                if comprimento(q) > 250:
                    self._ap("F01", "confirmar", q, [], f'Rio da fonte ({fonte}) sem trecho de drenagem: {n or "sem nome"}, {comprimento(q):.0f} m', tipo="l")

    def _ch_nomes(self):
        """Nome do banco contra o da fonte de maior prioridade que nomeia o trecho: dado oficial, carta antiga, dado não oficial."""
        fontes = sorted(self.est.get("nomes_fontes", {}).items(), key=lambda x: -N.nivel(x[0]))
        for k, f in self._de("D").items():
            ditos = [(q, d[k]) for q, d in fontes if k in d]
            tem = f["at"].get("nome")
            if not ditos or tem and N.chave(tem) == N.chave(ditos[0][1]):
                continue
            outros = [f'{q}: "{n}"' for q, n in ditos[1:] if N.chave(n) != N.chave(ditos[0][1])]
            self._ap("F02", "confirmar", self._meio(k), [k], f'nome: ' + (f'"{tem}"' if tem else "vazio") + f'; na fonte {ditos[0][0]} é "{ditos[0][1]}"' + (f' (prioridade sobre {", ".join(outros)})' if outros else ""), "nome")

    def _ch_massas_ana(self, camada):
        c = self._camada(camada)
        t, area = self._tr(c.crs(), self.est["crs"]), self._area()
        M = [self._geo(k) for k in self._de("M")]
        for f in c.getFeatures():
            g = QgsGeometry(f.geometry())
            g.transform(t)
            g = g.makeValid().intersection(area)
            if g.isEmpty() or g.area() < 400 or any(m.intersection(g).area() > .1 * min(g.area(), m.area()) for m in M):
                continue
            p = max(partes_area(g), key=lambda a: area_de(a[0]))[0]
            self._ap("F03", "confirmar", p, [], f"Massa d'água da ANA sem polígono, {g.area():.0f} m²", tipo="a")
