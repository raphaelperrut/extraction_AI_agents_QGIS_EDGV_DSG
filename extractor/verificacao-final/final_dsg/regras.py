# -*- coding: utf-8 -*-
"""As regras da verificação final. Cada uma aponta problemas; nenhuma altera nada.

Um problema: cod, grav ('erro' ou 'duvida'), desc, fs (feições camada/fid), wkt (UTM), centro, tipo ('p', 'l' ou 'a').
O executor usa mais três: fix (a proposta de correção), auto (pode ser aplicada sem olhar a imagem) e dica.
"""
import collections
import math

from qgis.core import QgsExpression, QgsExpressionContext, QgsExpressionContextUtils, QgsFeature, QgsGeometry, QgsPointXY

from . import geometria as G
from .comum import (AGUA, CENTRO, COTADO, CURVA, DELIM, DRE, FER, FORA, OBRA, SEM, TSI, URB, VEG, VIA, Comum, dec, inteiro, r1)
from .geometria import linha, partes_area, partes_linha, ponto

FAMILIAS = ("geometria", "cobertura", "minimos", "conectividade", "relacoes", "atributos", "cotados")
ORDEM = (VEG, URB, AGUA, SEM)  # numa sobreposição estreita, cede a que vem antes
NOME = {VEG: "vegetação", URB: "área edificada", AGUA: "massa d'água", SEM: "área sem dados"}
PONTES, VAUS, TUNEIS, VIADUTOS, BUEIRO, BARRAGENS = (201, 202, 203, 204, 205), (401, 402), (101, 102), (301, 302), 501, (601, 602)
TOCA = 0.01  # m: até aqui a ponta está na linha; o resto é arredondamento


def largura(g):
    """Largura média de uma mancha: 2A/P."""
    return 2 * g.area() / g.length() if g.length() else 0.0


def so_area(g):
    p = partes_area(g)
    return QgsGeometry.collectGeometry([G.poligono(a) for a in p]) if p else QgsGeometry()


def so_linha(g):
    p = partes_linha(g)
    if len(p) > 1:
        m = QgsGeometry.fromMultiPolylineXY([[QgsPointXY(*q) for q in a] for a in p]).mergeLines()
        p = partes_linha(m)
    return p


def valida(g):
    return g if g.isGeosValid() else so_area(g.makeValid())


class Regras(Comum):
    # ============================================================== registro
    def _ap(self, cod, desc, fs=(), g=None, grav="erro", campo=None, fix=None, auto=False, dica=None):
        """Guarda um problema. g em UTM; sem g, vale a primeira feição."""
        fs = [x["k"] if isinstance(x, dict) else x for x in ([fs] if isinstance(fs, (str, dict)) else fs)]
        if g is None:
            g = self.f[fs[0]]["g"] if fs and fs[0] in self.f else self._area().pointOnSurface()
        if isinstance(g, (tuple, list)):
            g = ponto(g)
        if g.isEmpty():
            return
        t = "pla"[int(g.type().value)]
        c = self._ponto_de(g, t)
        self.achados.append(dict(cod=cod, grav=grav, desc=desc, fs=fs, wkt=g.asWkt(2), tipo=t, centro=r1(c), campo=campo, fix=fix, auto=bool(auto and fix), dica=dica))

    @staticmethod
    def _ponto_de(g, t):
        if t == "a":
            c = g.pointOnSurface().asPoint()
        elif t == "l":
            p = max(partes_linha(g), key=G.comprimento)
            return G.ponto_em(p, G.comprimento(p) / 2)[0]
        else:
            c = (g.asMultiPoint() if g.isMultipart() else [g.asPoint()])[0]
        return (c.x(), c.y())

    @staticmethod
    def _chave(x):
        """Identidade de um problema de uma conferência para a outra."""
        return f'{x["cod"]}|{",".join(sorted(x["fs"])[:4])}|{x["campo"] or ""}|{round(x["centro"][0] / 5)}_{round(x["centro"][1] / 5)}'

    def _confere(self, familias=None):
        """Roda as famílias de regras sobre o que está lido e devolve a lista, com número fixo por problema."""
        self.achados = []
        for f in familias or FAMILIAS:
            getattr(self, "_r_" + f)()
        num, vistos, out = self.est.setdefault("numeros", {}), set(), []
        perto = self._area().buffer(1, 4)
        for x in self.achados:
            if x["cod"] != "G07" and not perto.intersects(QgsGeometry.fromWkt(x["wkt"])):
                continue  # a feição entra na área, o problema dela não
            k = self._chave(x)
            if k in vistos:
                continue
            vistos.add(k)
            x["n"] = num.setdefault(k, len(num) + 1)
            x["chave"] = k
            out.append(x)
        return out

    def _nome(self, x):
        n = x["at"].get("nome")
        return f'{x["k"]}' + (f' ({n})' if n else "")

    def _compara(self, a, b, so=None):
        """Campos em que duas feições diferem, fora os de edição e os de identidade."""
        fora = set(self.par["campos_de_edicao"]) | set(self.par["nao_compara"])
        comuns = [c for c in a["at"] if c in b["at"] and c not in fora and (so is None or c in so)]
        return [c for c in comuns if a["at"][c] != b["at"][c]]

    def _na_borda(self, g, d=1.0):
        self._area()
        return self._borda_g.distance(g) < d

    # ============================================================== geometria
    def _r_geometria(self):
        for k in self.vazias:
            self._ap("G01", f"{k} não tem geometria", [k], grav="erro", fix=dict(op="apaga", fs=[k]), dica="Sem geometria não há como achar a feição na imagem.")
        ids, iguais = collections.defaultdict(list), collections.defaultdict(list)
        for x in self.f.values():
            g = x["e"]
            if x["t"] != "p":
                if not g.isGeosValid():
                    e = g.validateGeometry()
                    p = self._para_utm(QgsGeometry.fromPointXY(e[0].where())) if e and e[0].hasWhere() else None
                    self._ap("G02", f"{x['k']} tem geometria inválida: {g.lastError() or (e[0].what() if e else 'erro de topologia')}", x, p, fix=dict(op="valida", f=x["k"]), auto=True)
                p = self._micro(x)
                if p:
                    self._ap("G03", f"{x['k']} tem vértice duplicado", x, p, fix=dict(op="duplicados", f=x["k"]), auto=True)
                self._angulos(x)
            if g.isMultipart() and not x["cam"].startswith("llp_") and len(g.asGeometryCollection()) > 1:
                n = len(g.asGeometryCollection())
                self._ap("G05", f"{x['k']} é uma feição com {n} partes; o padrão é uma parte por feição", x, fix=dict(op="separa", f=x["k"]), auto=True)
            if x["at"].get("id"):
                ids[x["cam"], str(x["at"]["id"])].append(x)
            n = QgsGeometry(g)
            n.normalize()
            iguais[x["cam"], n.asWkt(8)].append(x)
        for (c, i), l in ids.items():
            for x in l[1:]:
                self._ap("G06", f"{x['k']} repete o id de {l[0]['k']}", [x, l[0]], x["g"], fix=dict(op="novo_id", f=x["k"]), auto=True)
        self._iguais = set()
        for l in iguais.values():
            for x in l[1:]:
                dif = self._compara(l[0], x)
                self._iguais |= {frozenset((l[0]["k"], x["k"]))}
                self._ap("G04", f"{x['k']} repete a geometria de {l[0]['k']}" + (f"; muda em {', '.join(dif)}" if dif else ", com os mesmos atributos"), [x, l[0]], x["g"], fix=dict(op="apaga", fs=[x["k"]]), auto=not dif)
        if self.est.get("moldura"):
            fora_ = self._area().buffer(1.0, 4)
            m = QgsGeometry.createGeometryEngine(fora_.constGet())
            m.prepareGeometry()
            for x in self.f.values():
                if not m.contains(x["g"].constGet()):
                    s = x["g"].difference(fora_)
                    if x["t"] == "l" and s.length() < 1:
                        continue
                    self._ap("G07", f"{x['k']} sai da moldura", x, s, fix=dict(op="recorta", f=x["k"]) if x["t"] != "p" else dict(op="apaga", fs=[x["k"]]), auto=False)

    def _micro(self, x):
        """Primeiro par de vértices seguidos no mesmo lugar, a menos de 1 mm."""
        d = self.par["arredondamento_m"]["valor"]
        for a in partes_linha(x["g"]) if x["t"] == "l" else [a for p in partes_area(x["g"]) for a in p]:
            for p, q in zip(a, a[1:]):
                if math.dist(p, q) < d:
                    return p
        return None

    def _angulos(self, x):
        """Ângulo de menos de 10° dentro da própria feição: em geral é bico de digitalização."""
        aneis = [(p, False) for p in partes_linha(x["g"])] if x["t"] == "l" else [(a, True) for p in partes_area(x["g"]) for a in p]
        for p, fechado in aneis:
            q = [a for i, a in enumerate(p) if not i or math.dist(a, p[i - 1]) > 1e-3]
            if fechado and len(q) > 3:
                q = q + [q[1]]
            for a, b, c in zip(q, q[1:], q[2:]):
                u, v = (a[0] - b[0], a[1] - b[1]), (c[0] - b[0], c[1] - b[1])
                m = math.hypot(*u) * math.hypot(*v)
                if m and (u[0] * v[0] + u[1] * v[1]) / m > 0.98481:
                    self._ap("G08", f"{x['k']} volta sobre si em ângulo menor que 10°", x, b, "duvida", fix=dict(op="tira_vertice", f=x["k"], p=list(b)))

    # ============================================================== cobertura
    def _classes(self):
        return [c for c in ORDEM if c in self.est["camadas"]]

    def _cobertura(self):
        """União da cobertura no sistema exato e os buracos (geometria exata)."""
        if self._cob is None:
            l = [x for x in self._de(*ORDEM)]
            u = G.une([valida(x["e"]) for x in l])
            b = self._area_exata().difference(u) if not u.isEmpty() else self._area_exata()
            bur = []
            for p in partes_area(b):
                e = G.poligono(p)
                g = self._para_utm(e)
                if not g.area():
                    continue
                m = self.par["arredondamento_m"]["valor"]
                # um fio de menos de 2 cm que liga dois buracos, ou que sai de um, conta à parte
                u1 = 0.02 * math.sqrt(e.area() / g.area())  # 2 cm na unidade do sistema exato
                ps = [G.poligono(q) for q in partes_area(e.buffer(-u1 / 2, 1))]
                fio = len(ps) > 1 or ps and e.length() > 50 * u1 + 1.01 * sum(q.length() for q in ps)
                hs = [q.buffer(0.75 * u1, 2) for q in ps] if fio else [None]
                if fio:
                    hs += [G.poligono(q) for q in partes_area(e.difference(G.une(hs)))]
                for h in hs:
                    ge = so_area(e.intersection(h)) if h else e
                    gg = self._para_utm(ge) if h else g
                    if gg.area() >= self.par["buraco_min_m2"]["valor"] and largura(gg) >= m:
                        bur.append(dict(e=ge, g=gg))
            self._cob = dict(uniao=u, buracos=bur)
        return self._cob

    def _fecham(self, cam):
        """Linhas (UTM) que podem fechar os polígonos de uma classe, em índice: (lista de feições, índice)."""
        cs = tuple(c for c in self.par["fecha"]["valor"][cam] if c in self.est["camadas"])
        return cs

    def _sem_linha(self, x, d=0.05, fora=()):
        """Pedaços do contorno (UTM) que não têm por baixo linha que feche a classe nem a moldura."""
        b = G.contorno(x["g"])
        if not self._inteira(x):
            b = b.intersection(self._area())
        apoio = [self._faixa_borda()]
        for y in self._perto(x["g"], 1, *self._fecham(x["cam"])):
            if y["k"] == x["k"] or y["k"] in fora:
                continue
            h = y["g"] if y["t"] == "l" else G.contorno(y["g"])
            apoio.append(h.intersection(QgsGeometry.fromRect(x["g"].boundingBox().buffered(2))).buffer(d, 4))
        return so_linha(b.difference(G.une(apoio)))

    def _inteira(self, x):
        """A feição cabe na área de trabalho? Se não cabe, o resto dela não foi lido e não se cobra o conjunto."""
        self._area()
        return x["g"].difference(self._area().buffer(1, 4)).isEmpty()

    def _faixa_borda(self):
        if getattr(self, "_fb", None) is None or self._fb[0] != self.est["area"]:
            self._area()
            self._fb = (self.est["area"], self._borda_g.buffer(0.05, 4))
        return self._fb[1]

    def _vizinhos(self, g, *cams, folga=0.05):
        """[(contato em metros, feição, linha de contato)], do maior contato para o menor."""
        b, out = G.contorno(g).buffer(folga, 2), []
        for y in self._perto(g, 1, *cams):
            if not y["g"].intersects(b):
                continue
            c = G.contorno(y["g"]).intersection(b)
            if c.length() > 0.3:
                out.append((c.length(), y, c))
        return sorted(out, key=lambda t: -t[0])

    def _r_cobertura(self):
        cams = self._classes()
        falta = [NOME[c] for c in (VEG, URB, AGUA) if c not in cams]
        if falta:
            self._ap("C00", f"Camada de {', '.join(falta)} não está no projeto: a cobertura terrestre não pode ser fechada por completo", grav="erro")
        self._sobreposicoes(cams)
        self._buracos()
        n = len(self.achados)
        self._contornos(cams)
        ab = [QgsGeometry.fromWkt(x["wkt"]).buffer(1, 2) for x in self.achados[:n] if x["cod"] in ("C01", "C02")]
        for x in self.achados[n:]:  # ao lado de um buraco ou de uma sobreposição, o contorno ainda vai mudar
            if x["cod"] == "C06" and any(b.intersects(QgsGeometry.fromWkt(x["wkt"])) for b in ab):
                x.update(auto=False, dica="Resolva antes o buraco ou a sobreposição ao lado; depois o limite se cria sozinho.")
        self._centroides(cams)

    def _sobreposicoes(self, cams):
        fina = self.par["fresta_m"]["valor"]
        l, s = self._indice(*cams)
        for i, a in enumerate(l):
            for j in s.intersects(a["g"].boundingBox()):
                b = l[j]
                if j <= i or frozenset((a["k"], b["k"])) in getattr(self, "_iguais", ()) or not a["e"].intersects(b["e"]):
                    continue
                e = so_area(valida(a["e"]).intersection(valida(b["e"])))
                if e.isEmpty():
                    continue
                g = self._para_utm(e)
                if g.area() < self.par["buraco_min_m2"]["valor"]:
                    continue
                ia, ib = ORDEM.index(a["cam"]), ORDEM.index(b["cam"])
                cede, fica = (a, b) if ia < ib or ia == ib and a["g"].area() >= b["g"].area() else (b, a)
                # o arredondamento ao longo do contorno não conta nem dilui a largura do pedaço de verdade
                ps = [q for q in (G.poligono(p) for p in partes_area(g)) if largura(q) >= self.par["arredondamento_m"]["valor"]]
                g = QgsGeometry.collectGeometry(ps) if ps else None
                if g is None or g.area() < self.par["buraco_min_m2"]["valor"]:
                    continue
                w = max(largura(q) for q in ps)
                igual = a["cam"] == b["cam"] and not self._compara(a, b)
                passou = self._invasor(a, b, g) if w >= 0.25 else None
                if passou:
                    cede, fica = passou, b if passou is a else a
                d = f"{cede['k']} e {fica['k']} se sobrepõem em {dec(g.area())} m² (largura {dec(w, 2)} m)"
                if passou:
                    self._ap("C02", d + f": {cede['k']} passa da linha que separa as duas", [cede, fica], g, fix=dict(op="corta", f=cede["k"], por=fica["k"]), auto=True)
                elif igual and w >= fina:
                    self._ap("C02", d + ", com os mesmos atributos", [cede, fica], g, fix=dict(op="une", fica=fica["k"], saem=[cede["k"]]), auto=False)
                else:
                    self._ap("C02", d, [cede, fica], g, fix=dict(op="corta", f=cede["k"], por=fica["k"]), auto=w < fina, dica=None if w < fina else f"A proposta corta {cede['k']}. Olhe na imagem qual das duas está certa.")

    def _invasor(self, a, b, g):
        """Quem avançou, quando há uma linha (delimitador, via, rio) no limite certo: o contorno da outra segue a linha, o dela não."""
        c = G.contorno(g)
        cs = {n for x in (a, b) for n in self._fecham(x["cam"]) if n.endswith("_l")}
        ls = G.une([y["g"].intersection(c.buffer(2, 2)).buffer(0.1, 2) for y in self._perto(c, 0.1, *cs)])
        if ls.isEmpty():
            return None

        def segue(x):
            p = c.intersection(G.contorno(x["g"]).buffer(0.05, 2))
            return p.intersection(ls).length() / p.length() if p.length() > 1 else 0
        fa, fb = segue(a), segue(b)
        return a if fb > .9 and fa < .5 else b if fa > .9 and fb < .5 else None

    def _pedacos(self, b):
        """Um buraco largo dividido pelas linhas que já passam nele (via, rio, delimitador...)."""
        cs = tuple(c for c in self.par["fecha"]["valor"][VEG] if c in self.est["camadas"] and c.endswith("_l"))
        ls = []
        for y in self._perto(b["g"], 1, *cs):
            c = y["g"].intersection(b["g"].buffer(1, 2))
            ls += partes_linha(c)
        if not ls:
            return [b["g"]]
        fs = [f for f in G.monta(ls, b["g"], 0.5) if largura(f) > 0.5]
        return fs if len(fs) > 1 else [b["g"]]

    def _buracos(self):
        fina, minimo = self.par["fresta_m"]["valor"], self.minimo_de(VEG)
        ce = self._de(CENTRO[VEG]) if CENTRO[VEG] in self.est["camadas"] else []
        for b in self._cobertura()["buracos"]:
            w = largura(b["g"])
            for g in self._pedacos(b) if w >= fina else [b["g"]]:
                viz = self._vizinhos(g, *ORDEM)
                t = f"Buraco de {dec(g.area())} m² na cobertura terrestre"
                da_veg = [v for v in viz if v[1]["cam"] == VEG]
                if largura(g) < fina and len(da_veg) > 1:  # a fresta é de quem ainda não chega à linha que passa do outro lado dela
                    ls = G.une([y["g"].buffer(0.1, 2) for y in self._perto(g, 0.1, *[n for n in self._fecham(VEG) if n.endswith("_l")])])
                    if not ls.isEmpty():
                        da_veg.sort(key=lambda v: (v[2].intersection(ls).length() > 0.5 * v[2].length(), -v[0]))
                alvo = (da_veg or viz or [None])[0]
                fix, auto, dica = None, False, None
                dentro = [c for c in ce if g.contains(c["g"])]
                e = b["e"].asWkt(12) if w < fina else None  # o pedaço exato é recalculado na hora de corrigir
                if largura(g) < fina:
                    t = f"Fresta de {dec(g.area())} m² e {dec(w, 2)} m de largura média na cobertura terrestre"
                    if alvo:
                        fix, auto = dict(op="cobre", wkt=g.asWkt(6), exato=e, alvo=alvo[1]["k"], junta=True), True
                elif len(dentro) == 1:
                    fix, auto = dict(op="cobre", wkt=g.asWkt(6), centro=dentro[0]["k"]), True
                    t += f", com o centroide {dentro[0]['k']} dentro: falta construir o polígono"
                elif len(dentro) > 1:
                    t += f", com {len(dentro)} centroides dentro: falta delimitador entre eles"
                elif da_veg:
                    fix = dict(op="cobre", wkt=g.asWkt(6), alvo=alvo[1]["k"])
                    auto = g.area() < minimo
                    tipo = alvo[1]["at"].get("tipo")
                    d = (self._dominio(VEG, "tipo") or {}).get(inteiro(tipo), tipo)
                    dica = f"O maior contato é com {alvo[1]['k']}, tipo {tipo} ({d})." + ("" if auto else " Olhe a imagem: corrigir(n) aceita este tipo; preencher(n, tipo) usa outro; se for água ou área edificada, prevalece(n, feição) estica a vizinha.")
                else:
                    dica = "Nenhuma vegetação encosta neste buraco. Olhe a imagem e use preencher(n, tipo)."
                self._ap("C01", t, [v[1] for v in viz[:4]], g, fix=fix, auto=auto, dica=dica)

    def minimo_de(self, cam, tipo=None):
        """Área mínima em m² no terreno, ou None."""
        k = (self.escala / 1000.0) ** 2
        v = self.par["area_min_mm2"]["valor"].get(cam)
        if v is None:
            v = self.par["area_min_tipo_mm2"]["valor"].get(cam, {}).get(str(inteiro(tipo)))
        return v * k if v is not None else None

    def _contornos(self, cams):
        """Contorno sem linha, linha sem contorno e vizinhos iguais sem limite entre eles."""
        lim = self.par["limite_sem_linha_m"]["valor"]
        juntos = {}
        for cam in cams:
            l = self._de(cam)
            # vizinhos de mesmos atributos sem linha entre eles
            for x in l:
                if cam not in (VEG, URB, AGUA):
                    break
                for m, y, c in self._vizinhos(x["g"], cam):
                    if y["k"] <= x["k"] or self._compara(x, y) or m < lim:
                        continue
                    ls = G.une([z["g"].buffer(0.1, 2) for z in self._perto(c, 1, *[q for q in self._fecham(cam) if q.endswith("_l") and q != "delimitador_vegetacao_l"])])
                    nu = c.difference(ls) if not ls.isEmpty() else c
                    if nu.length() < lim:
                        continue
                    juntos.setdefault(x["k"], []).append(nu.buffer(0.2, 2))
                    juntos.setdefault(y["k"], []).append(nu.buffer(0.2, 2))
                    self._ap("C08", f"{x['k']} e {y['k']} são vizinhas, têm os mesmos atributos e não têm limite entre elas em {dec(nu.length())} m: deviam ser uma só", [x, y], nu, fix=dict(op="une", fica=x["k"], saem=[y["k"]]), auto=cam == VEG)
        feito = []
        for cam in reversed(cams):  # água e área edificada primeiro: o contorno delas também fecha a vegetação
            de = DELIM[cam]
            if de not in self.est["camadas"]:
                continue
            for x in self._de(cam):
                for p in self._sem_linha(x):
                    g = linha(p)
                    if juntos.get(x["k"]):
                        g = g.difference(G.une(juntos[x["k"]]))
                    if feito and not g.isEmpty():
                        g = g.difference(G.une([q for q in feito if q.boundingBoxIntersects(g)] or [ponto((0, 0))]))
                    for q in so_linha(g):
                        longe, perto = self._separa_contorno(x, q, lim)
                        for g in longe:
                            feito.append(g.buffer(0.1, 2))
                            self._ap("C06", f"O contorno de {x['k']} não tem linha que o feche em {dec(g.length())} m", x, g, fix=dict(op="cria", cam=de, wkt=g.asWkt(6), de=x["k"]), auto=True)
                        for g, d in perto:
                            feito.append(g.buffer(0.1, 2))
                            self._ap("C07", f"O contorno de {x['k']} corre a até {dec(d, 2)} m da linha que o fecha, sem coincidir, por {dec(g.length())} m", x, g, "duvida", fix=dict(op="encosta", f=x["k"], wkt=g.asWkt(6)), dica="A proposta leva o contorno até a linha. Se há duas linhas a centímetros uma da outra (via e delimitador), apague antes a que sobra.")
            # delimitador que não contorna nada
            for y in self._de(de):
                ps = self._perto(y["g"], 1, cam)
                b = G.une([G.contorno(z["g"]).buffer(0.1, 2) for z in ps])
                for q in so_linha(y["g"].difference(b) if not b.isEmpty() else y["g"]):
                    g = linha(q)
                    if g.length() < lim:
                        continue
                    toda = g.length() > y["g"].length() - lim
                    self._ap("C09", f"{y['k']} não limita polígono de {NOME[cam]}" + ("" if toda else f" em {dec(g.length())} m"), y, g, "duvida", fix=dict(op="apaga", fs=[y["k"]]) if toda else None)

    def _separa_contorno(self, x, q, lim):
        """Um pedaço de contorno sem linha por baixo: o que está longe de qualquer linha (falta limite) e o que corre ao lado de uma (não coincide)."""
        g = linha(q)
        if g.length() < lim:
            return [], []
        ls = [y["g"] if y["t"] == "l" else G.contorno(y["g"]) for y in self._perto(g, 1, *self._fecham(x["cam"])) if y["k"] != x["k"]]
        ls = [h.intersection(QgsGeometry.fromRect(g.boundingBox().buffered(3))) for h in ls]
        faixa = G.une([h.buffer(1, 4) for h in ls if not h.isEmpty()])
        longe = [p for p in so_linha(g.difference(faixa) if not faixa.isEmpty() else g) if G.comprimento(p) > lim]
        if not longe:
            u = G.une(ls)
            return [], [(g, max(u.distance(ponto(v)) for v in G.vertices(g.densifyByDistance(5))))] if not u.isEmpty() else []
        perto = []  # as pontas curtas do lado da linha acompanham o pedaço longe, para o delimitador chegar até ela
        resto = [p for p in so_linha(g.difference(G.une([linha(p).buffer(0.01, 2) for p in longe])))]
        junto = list(longe)
        for p in resto:
            if G.comprimento(p) < 4:
                junto.append(p)
            elif G.comprimento(p) > lim:
                perto.append((linha(p), max(G.une(ls).distance(ponto(v)) for v in p)))
        faixa_l = G.une([linha(p).buffer(0.02, 2) for p in junto])
        partes = [linha(p) for p in so_linha(g.intersection(faixa_l))]
        return partes or [linha(p) for p in longe], perto

    def _centroides(self, cams):
        for cam in cams:
            ce = CENTRO[cam]
            if ce not in self.est["camadas"]:
                continue
            usados = set()
            for x in self._de(cam):
                l = [c for c in self._perto(x["g"], 0, ce) if x["g"].contains(c["g"])]
                usados |= {c["k"] for c in l}
                if not l and not self._inteira(x):
                    continue
                if not l:
                    self._ap("C03", f"{x['k']} não tem centroide", x, ponto(G.dentro(x["g"])), fix=dict(op="cria", cam=ce, wkt=ponto(G.dentro(x["g"])).asWkt(3), de=x["k"]), auto=True)
                    continue
                base = l[0]
                for c in l[1:]:
                    dif = self._compara(base, c)
                    self._ap("C04", f"{x['k']} tem {len(l)} centroides" + (f", diferentes em {', '.join(dif)}: falta delimitador ou um está errado" if dif else " iguais"), [x, base, c], c["g"], fix=None if dif else dict(op="apaga", fs=[c["k"]]), auto=not dif)
                for a in self._compara(x, base):
                    v, w = x["at"][a], base["at"][a]
                    vazio = lambda u: u is None or inteiro(u) == 9999
                    fix = dict(op="atributo", f=x["k"], campo=a, valor=w) if vazio(v) or not vazio(w) else dict(op="atributo", f=base["k"], campo=a, valor=v)
                    self._ap("C05", f"{x['k']} e o centroide {base['k']} diferem em {a}: {v} e {w}", [x, base], base["g"], campo=a, fix=fix, auto=vazio(v) != vazio(w), dica="A proposta segue o centroide, que é de onde o DSGTools constrói o polígono.")
            for c in self._de(ce):
                if c["k"] not in usados and not any(b["g"].contains(c["g"]) for b in self._cobertura()["buracos"]):
                    em = [y["k"] for y in self._perto(c["g"], 0, *ORDEM) if y["g"].contains(c["g"])]
                    self._ap("C03", f"{c['k']} está fora de polígono de {NOME[cam]}" + (f", dentro de {em[0]}" if em else ""), c, grav="duvida", fix=dict(op="apaga", fs=[c["k"]]))

    # ============================================================== mínimos
    def _r_minimos(self):
        k = self.escala / 1000.0
        # cobertura: soma as partes vizinhas de mesmos atributos
        for cam in (VEG, URB):
            l = self._de(cam)
            pai = {x["k"]: x["k"] for x in l}

            def raiz(a):
                while pai[a] != a:
                    a = pai[a]
                return a
            for x in l:
                if x["g"].area() < self.minimo_de(cam):
                    for _, y, _ in self._vizinhos(x["g"], cam):
                        if not self._compara(x, y):
                            pai[raiz(x["k"])] = raiz(y["k"])
            soma, borda = collections.Counter(), set()
            for x in l:
                soma[raiz(x["k"])] += x["g"].area()
                if self._na_borda(x["g"]):
                    borda.add(raiz(x["k"]))
            for x in l:
                r = raiz(x["k"])
                if soma[r] >= self.minimo_de(cam) or r in borda:
                    continue
                viz = [v for v in self._vizinhos(x["g"], cam if cam == URB else VEG) if raiz(v[1]["k"]) != r]
                de = DELIM[cam]
                com_linha = any(y["g"].intersection(G.contorno(x["g"]).buffer(0.1, 2)).length() > 1 for y in self._perto(x["g"], 1, de)) if de in self.est["camadas"] else True
                a = f"{x['k']} soma {dec(soma[r], 0)} m², abaixo dos {dec(self.minimo_de(cam), 0)} m² da ADGV"
                self._ap("M01", a + ("" if com_linha else "; é fechada só por via, rio ou outra classe"), x, grav="erro" if com_linha else "duvida",
                         fix=dict(op="adota", f=x["k"], de=viz[0][1]["k"]) if viz else None, dica=f"A proposta dá a ela os atributos de {viz[0][1]['k']}, que tem o maior contato." if viz else None)
        for x in self.f.values():
            if x["t"] != "a" or x["cam"] in ORDEM or self._na_borda(x["g"]):
                continue
            m = self.minimo_de(x["cam"], x["at"].get("tipo"))
            if m and x["g"].area() < m * 0.995:
                self._ap("M02", f"{self._nome(x)} tem {dec(x['g'].area(), 0)} m², abaixo dos {dec(m, 0)} m² da ADGV para a classe", x, grav="duvida" if x["cam"].startswith("constr_edif") else "erro",
                         fix=dict(op="apaga", fs=[x["k"]]), dica="Se a classe existe como ponto, a feição vira ponto em vez de sair.")
        d = self.par["largura_min_agua_mm"]["valor"] * k
        for x in self._de(AGUA):
            r = x["g"].poleOfInaccessibility(1.0)[1] * 2
            if r < d * 0.98 and not self._na_borda(x["g"]):
                self._ap("M03", f"{self._nome(x)} tem {dec(r)} m na maior largura, abaixo dos {dec(d, 0)} m da ADGV", x, dica="Rio mais estreito que isto fica só com o trecho de drenagem.")
        for cam, v in self.par["linha_min_mm"]["valor"].items():
            if cam not in self.est["camadas"]:
                continue
            if cam in self.par["redes"]["valor"]:
                for ks, L in self._ramos(cam):
                    if L < v * k:
                        self._ap("M04", f"Ramo de ponta solta com {dec(L, 0)} m, abaixo dos {dec(v * k, 0)} m da ADGV: {', '.join(ks[:4])}", ks, self.f[ks[0]]["g"], "duvida", fix=dict(op="apaga", fs=ks))
            else:
                for x in self._de(cam):
                    if x["g"].length() < v * k * 0.995 and not self._na_borda(x["g"]) and not self._emenda(x):
                        self._ap("M05", f"{self._nome(x)} tem {dec(x['g'].length())} m, abaixo dos {dec(v * k)} m da ADGV", x, grav="duvida", fix=dict(op="apaga", fs=[x["k"]]))
        for cam, t in self.par["linha_min_tipo_mm"]["valor"].items():
            for x in self._de(cam) if cam in self.est["camadas"] and cam not in self.par["linha_min_mm"]["valor"] else ():
                v = t.get(str(inteiro(x["at"].get("tipo"))))
                if v and x["g"].length() < v * k * 0.995 and not self._na_borda(x["g"]) and not self._emenda(x):
                    self._ap("M05", f"{self._nome(x)} tem {dec(x['g'].length())} m, abaixo dos {dec(v * k)} m da ADGV para o tipo", x, grav="duvida", fix=dict(op="apaga", fs=[x["k"]]))

    def _emenda(self, x):
        """A linha continua em outra da mesma classe? Aí o mínimo é do conjunto."""
        ps = partes_linha(x["g"])
        return any(y["k"] != x["k"] and any(y["g"].distance(ponto(p[i])) < TOCA for p in ps for i in (0, -1)) for y in self._perto(x["g"], 1, x["cam"]))

    # ========================================================== conectividade
    def _rede(self, cam):
        """Nós de uma rede: (nos {ponto: [(k, ponta)]}, pontas soltas [(k, ponta, ponto)])."""
        ck = ("rede", cam)
        if ck not in self._ind:
            nos = collections.defaultdict(list)
            for x in self._de(cam):
                for p in partes_linha(x["g"])[:1] if len(partes_linha(x["g"])) == 1 else partes_linha(x["g"]):
                    for i in (0, -1):
                        nos[round(p[i][0], 2), round(p[i][1], 2)].append((x["k"], i, p[i]))
            # quem ficou em células vizinhas do arredondamento é o mesmo nó
            for q in list(nos):
                if q not in nos:
                    continue
                for dx in (-.01, 0, .01):
                    for dy in (-.01, 0, .01):
                        o = (round(q[0] + dx, 2), round(q[1] + dy, 2))
                        if o != q and o in nos:
                            nos[q] += nos.pop(o)
            self._ind[ck] = nos
        return self._ind[ck]

    def _toca_algo(self, cam, k, p, d):
        """[(distância, feição, ponto na feição)] de linhas da rede e das que valem como apoio, a até d metros da ponta."""
        cs = [cam] + [c for c in self.par["toca_tambem"]["valor"].get(cam, []) if c in self.est["camadas"]]
        g, out = ponto(p), []
        for y in self._perto(g, d, *cs):
            if y["k"] == k:
                continue
            h = y["g"] if y["t"] == "l" else G.contorno(y["g"]) if y["t"] == "a" else y["g"]
            r = 0.0 if y["t"] == "a" and y["g"].contains(g) else g.distance(h)
            if r <= d:
                q = h.nearestPoint(g).asPoint()
                out.append((r, y, (q.x(), q.y())))
        return sorted(out, key=lambda t: t[0])

    def _soltas(self, cam):
        """Pontas soltas: [(k, ponta, ponto)]; não contam as que tocam a moldura, outra linha da rede ou uma de apoio."""
        ck = ("soltas", cam)
        if ck not in self._ind:
            out = []
            for l in self._rede(cam).values():
                if len(l) == 1:
                    k, i, p = l[0]
                    if self._dentro(p) and self._borda(p) > 0.05 and not [t for t in self._toca_algo(cam, k, p, TOCA)]:
                        out.append((k, i, p))
            self._ind[ck] = out
        return self._ind[ck]

    def _ramos(self, cam):
        """Ramos de ponta solta: da ponta até o primeiro encontro. [(feições, comprimento)]"""
        nos, no_de = self._rede(cam), {}
        for q, l in nos.items():
            for k, i, _ in l:
                no_de[k, i] = q
        out, vistos = [], set()
        for k, i, p in self._soltas(cam):
            ks, L, ponta = [], 0.0, i
            while k not in ks:
                ks.append(k)
                L += self.f[k]["g"].length()
                q = no_de.get((k, -1 if ponta == 0 else 0))
                l = [a for a in nos.get(q, []) if a[0] != k]
                if len(l) != 1 or self._borda(q) < 0.05:
                    break
                if [t for t in self._toca_algo(cam, k, q, TOCA) if t[1]["k"] != l[0][0]]:
                    break
                k, ponta = l[0][0], l[0][1]
            fim = no_de.get((ks[-1], -1 if ponta == 0 else 0))
            t = tuple(sorted(ks))
            if t in vistos or fim is None or self._borda(fim) < 0.05 or len(nos.get(fim, [])) == 1 and not self._toca_algo(cam, ks[-1], fim, TOCA):
                continue  # isolado ou vindo da moldura: tem regra própria
            vistos.add(t)
            out.append((ks, L))
        return out

    def _r_conectividade(self):
        lig, olha = self.par["fresta_m"]["valor"], self.minimo("quase_toca_mm")
        outras = [c for c in self.par["toca_tambem"]["valor"] if c not in self.par["redes"]["valor"]]
        for cam in self.par["redes"]["valor"] + outras:
            if cam not in self.est["camadas"] or not self._de(cam):
                continue
            for k, i, p in self._soltas(cam):
                self._ponta(cam, k, i, p, lig, olha)
        for cam in self.par["redes"]["valor"]:
            if cam in self.est["camadas"] and self._de(cam):
                self._cruzam(cam)
                self._emendas(cam)
                self._isoladas(cam)
        if DRE in self.est["camadas"]:
            self._fluxo()
        self._agua_transporte()

    def _ponta(self, cam, k, i, p, lig, olha):
        x = self.f[k]
        b = self._borda(p)
        l = [t for t in self._toca_algo(cam, k, p, olha)]
        # passou do ponto: a linha cruza outra e termina logo depois
        pl = partes_linha(x["g"])
        pl = pl[0] if i == 0 else pl[-1]
        L = G.comprimento(pl)
        if L > 0.02:
            cauda = G.recorta(pl, 0, min(olha, L * .9)) if i == 0 else G.recorta(pl, max(L - olha, L * .1), L)
            for _, y, _ in l:
                if y["t"] != "l" or y["cam"] != cam:
                    continue
                c = linha(cauda).intersection(y["g"])
                if not c.isEmpty() and c.type().value == 0:
                    qs = [(a.x(), a.y()) for a in (c.asMultiPoint() if c.isMultipart() else [c.asPoint()])]
                    q = min(qs, key=lambda a: math.dist(a, p))
                    self._ap("K02", f"{k} passa {dec(math.dist(p, q), 2)} m de {y['k']} e termina", [k, y["k"]], p, "erro" if math.dist(p, q) <= lig else "duvida", fix=dict(op="apara", f=k, ponta=i, p=list(q)), auto=math.dist(p, q) <= lig)
                    return
        if l and l[0][0] <= olha and (b > l[0][0]):
            d, y, q = l[0]
            if cam in self.par["redes"]["valor"] and y["cam"] == cam and self._mesmo_no(cam, k, y["k"]) and x["g"].length() < 4 * olha:
                return
            self._ap("K01", f"{k} termina a {dec(d, 2)} m de {y['k']} sem tocar", [k, y["k"]], p, "erro" if d <= lig else "duvida", fix=dict(op="leva", f=k, ponta=i, p=list(q), em=y["k"]), auto=d <= lig)
        elif 0.05 < b <= olha:
            q = self._borda_g.nearestPoint(ponto(p)).asPoint()
            self._ap("K03", f"{k} termina a {dec(b, 2)} m da moldura", k, p, "erro" if b <= lig else "duvida", fix=dict(op="leva", f=k, ponta=i, p=[q.x(), q.y()]), auto=b <= lig)

    def _mesmo_no(self, cam, a, b):
        return any({a, b} <= {k for k, _, _ in l} for l in self._rede(cam).values())

    def _obra(self, x):
        return inteiro(x["at"].get("tipo_elemento_viario")) or 97

    def _cruzam(self, cam):
        """T sem nó, cruzamento sem nó e trechos sobrepostos na mesma camada."""
        l, s = self._indice(cam)
        for i, a in enumerate(l):
            bg = a["g"].boundingBox().buffered(0.01)
            for j in s.intersects(bg):
                b = l[j]
                if j <= i or a["g"].distance(b["g"]) > TOCA or frozenset((a["k"], b["k"])) in getattr(self, "_iguais", ()):
                    continue
                c = a["g"].intersection(b["g"].buffer(TOCA, 2))
                com = sum(G.comprimento(p) for p in partes_linha(c) if G.comprimento(p) > 0.5)
                if com > 1:
                    ab = com > a["g"].length() - .5
                    bb = com > b["g"].length() - .5
                    fix = dict(op="apaga", fs=[a["k"] if ab else b["k"]]) if ab or bb else None
                    self._ap("K06", f"{a['k']} e {b['k']} correm uma sobre a outra por {dec(com)} m", [a, b], c, fix=fix)
                    continue
                x = a["g"].intersection(b["g"])
                ps = []
                if not x.isEmpty() and x.type().value == 0:
                    ps = [(q.x(), q.y()) for q in (x.asMultiPoint() if x.isMultipart() else [x.asPoint()])]
                fim = {y["k"]: [p[t] for p in partes_linha(y["g"]) for t in (0, -1)] for y in (a, b)}
                for y, z in ((a, b), (b, a)):
                    for p in fim[y["k"]]:
                        if z["g"].distance(ponto(p)) < TOCA and not any(math.dist(p, q) < 0.02 for q in ps):
                            ps.append(p)
                for p in ps:
                    pa, pb = (min(math.dist(p, q) for q in fim[y["k"]]) < 0.02 for y in (a, b))
                    if pa and pb:
                        continue
                    if pa or pb:
                        y, z = (a, b) if pa else (b, a)
                        if any(k == z["k"] and math.dist(p, q) <= self.minimo("quase_toca_mm") for k, _, q in self._soltas(cam)):
                            continue  # a linha passou do encontro: K02 diz o que sobra
                        self._ap("K04", f"{z['k']} não está dividida no encontro com {y['k']}", [z, y], p, fix=dict(op="divide", fs=[z["k"]], p=list(p)), auto=True)
                    elif cam != DRE and ({self._obra(a), self._obra(b)} & set(VIADUTOS + TUNEIS) or any(inteiro(y["at"].get("posicao_relativa")) in (3, 6) for y in (a, b))):
                        continue  # um passa por cima do outro
                    else:
                        self._ap("K05", f"{a['k']} e {b['k']} se cruzam sem nó", [a, b], p, grav="erro" if cam == DRE else "duvida", fix=dict(op="divide", fs=[a["k"], b["k"]], p=list(p)), dica="Se um passa por cima do outro, falta o viaduto ou o túnel no atributo; se é no mesmo nível, corrija.")

    def _emendas(self, cam):
        """Dois trechos de mesmos atributos ligados só um ao outro: deviam ser um."""
        for l in self._rede(cam).values():
            if len(l) != 2 or l[0][0] == l[1][0]:
                continue
            (a, i, p), (b, j, _) = l
            if cam == DRE and i == j or self._compara(self.f[a], self.f[b]) or self._borda(p) < 0.05:
                continue
            if [t for t in self._toca_algo(cam, a, p, TOCA) if t[1]["k"] != b and t[1]["cam"] != AGUA]:
                continue
            if any(k not in (a, b) and math.dist(p, q) <= self.minimo("quase_toca_mm") for k, _, q in self._soltas(cam)):
                continue  # há uma terceira ponta quase chegando a este nó
            self._ap("K07", f"{a} e {b} têm os mesmos atributos e só se ligam uma à outra: é um trecho só", [a, b], p, fix=dict(op="emenda", a=a, b=b), auto=True)

    def _isoladas(self, cam):
        """Conjuntos sem ligação com a moldura nem com o resto."""
        pai = {x["k"]: x["k"] for x in self._de(cam)}

        def raiz(a):
            while pai[a] != a:
                pai[a] = pai[pai[a]]
                a = pai[a]
            return a
        lig = set()
        for l in self._rede(cam).values():
            for k, i, p in l:
                pai[raiz(k)] = raiz(l[0][0])
                if self._borda(p) < 1:
                    lig.add(k)
            if len(l) == 1:
                k, i, p = l[0]
                for _, y, _ in self._toca_algo(cam, k, p, TOCA):
                    if y["cam"] == cam:
                        pai[raiz(k)] = raiz(y["k"])
                    else:
                        lig.add(k)
        gr = collections.defaultdict(list)
        for k in pai:
            gr[raiz(k)].append(k)
        ok = {raiz(k) for k in lig}
        maior = max(gr, key=lambda r: sum(self.f[k]["g"].length() for k in gr[r]))
        for r, ks in gr.items():
            if r in ok or r == maior:
                continue
            L = sum(self.f[k]["g"].length() for k in ks)
            g = QgsGeometry.collectGeometry([linha(p) for k in ks for p in partes_linha(self.f[k]["g"])])
            nome = dict(zip((VIA, FER, DRE), ("de vias", "de ferrovia", "de drenagem"))).get(cam, "")
            self._ap("K08", f"Trecho {nome} isolado, sem ligação com o resto da rede ({len(ks)} feições, {dec(L, 0)} m)", ks[:20], g, "duvida")

    def _fluxo(self):
        """Sentido da drenagem: num nó interno, a água que chega tem de sair."""
        for q, l in self._rede(DRE).items():
            if len(l) < 2 or self._borda(q) < 1:
                continue
            ent = [k for k, i, _ in l if i == -1]
            sai = [k for k, i, _ in l if i == 0]
            if ent and sai:
                continue
            p = l[0][2]
            if not sai and self._perto(ponto(p), 1, *[c for c in ("elemnat_sumidouro_vertedouro_p",) if c in self.est["camadas"]]):
                continue
            na_agua = AGUA in self.est["camadas"] and any(y["g"].distance(ponto(p)) < 1 for y in self._perto(ponto(p), 1, AGUA))
            # inverte o que sobe, se há MDT; senão o trecho que não estraga o nó da outra ponta; entre iguais, o mais curto
            curto = min(l, key=lambda t: (-max(0, self._sobe(self.f[t[0]]) - self._eq() / 2), not self._inverte_bem(t[0], q), self.f[t[0]]["g"].length()))[0]
            self._ap("K09", f"A drenagem {'só chega' if not sai else 'só sai'} no nó de {', '.join(k for k, _, _ in l)}: um trecho está com o sentido trocado", [k for k, _, _ in l], p, "erro" if not sai and not na_agua else "duvida",
                     fix=dict(op="inverte", f=curto), dica="Confira pelas curvas de nível qual trecho está trocado; a proposta inverte o que deixa os dois nós em ordem.")

        d = self._eq() / 2
        for x in self._de(DRE) if self._mdt() is not None else ():  # com o MDT: trecho que termina bem mais alto do que começa
            if self._sobe(x) > d:
                self._ap("K09", f"{self._nome(x)} sobe {dec(self._sobe(x))} m do começo ao fim, pelo MDT", x, grav="duvida", fix=dict(op="inverte", f=x["k"]), dica="Copa de árvore engana o MDT: confira pelas curvas de nível.")

    def _sobe(self, x):
        """Quanto o trecho sobe do começo ao fim, pelo MDT; zero sem MDT."""
        ps = partes_linha(x["g"])
        a, b = (self._cota_mdt(ps[0][0]), self._cota_mdt(ps[-1][-1])) if self._mdt() is not None else (None, None)
        return b - a if a is not None and b is not None else 0

    def _inverte_bem(self, k, q):
        """Invertido o trecho k, o nó da outra ponta continua com água que chega e que sai?"""
        for o, l in self._rede(DRE).items():
            if o != q and len(l) > 1 and self._borda(o) >= 1 and any(t[0] == k for t in l):
                v = [i if t != k else -1 - i for t, i, _ in l]
                if len(set(v)) < 2:
                    return False
        return True

    def _agua_transporte(self):
        """Via ou ferrovia sobre água sem ponte, bueiro, vau ou túnel."""
        perto = self.par["obra_perto_m"]["valor"]
        for cam in (VIA, FER):
            if cam not in self.est["camadas"] or not self._campo(cam, "tipo_elemento_viario"):
                continue
            for x in self._de(cam):
                t = self._obra(x)
                if t in PONTES + VAUS + TUNEIS + BARRAGENS + (BUEIRO,):
                    continue
                ps = []
                for y in self._perto(x["g"], 0, DRE) if DRE in self.est["camadas"] else ():
                    if inteiro(y["at"].get("em_galeria_bueiro")) == 1 or inteiro(y["at"].get("tipo")) == 4 or not x["g"].intersects(y["g"]):
                        continue
                    c = x["g"].intersection(y["g"])
                    if c.type().value == 0:
                        ps += [((q.x(), q.y()), y) for q in (c.asMultiPoint() if c.isMultipart() else [c.asPoint()])]
                for y in self._perto(x["g"], 0, AGUA) if AGUA in self.est["camadas"] else ():
                    c = x["g"].intersection(y["g"])
                    for p in partes_linha(c):
                        if G.comprimento(p) > self.par["agua_min_m"]["valor"]:
                            ps.append((G.ponto_em(p, G.comprimento(p) / 2)[0], y))
                for p, y in ps:
                    if [o for o in (self._perto(ponto(p), perto, OBRA) if OBRA in self.est["camadas"] else ()) if o["g"].distance(ponto(p)) <= perto and inteiro(o["at"].get("tipo")) in PONTES + VAUS + TUNEIS + BARRAGENS + (BUEIRO,)]:
                        continue
                    if [o for o in self._perto(ponto(p), 5, "infra_barragem_l", "infra_barragem_a") if o["g"].distance(ponto(p)) <= 5]:
                        continue
                    outro = [z for z in self._perto(ponto(p), 0.1, cam) if z["k"] != x["k"] and z["g"].distance(ponto(p)) < .1 and self._obra(z) in PONTES + VAUS + (BUEIRO,)]
                    if outro:
                        continue
                    self._ap("K10", f"{self._nome(x)} cruza {self._nome(y)} sem ponte, bueiro, vau nem túnel", [x, y], p, dica="É do agente intersecao: ele cria a obra e divide o trecho.")

    # ============================================================== relações
    def _r_relacoes(self):
        tem = lambda *c: all(n in self.est["camadas"] for n in c)
        if tem(VIA, FER):
            for x in self._de(FER):
                for y in self._perto(x["g"], 1, VIA):
                    c = y["g"].intersection(x["g"].buffer(0.5, 2))
                    L = sum(G.comprimento(p) for p in partes_linha(c))
                    if L > 10 and inteiro(x["at"].get("em_arruamento")) != 1:
                        self._ap("R01", f"{self._nome(y)} corre sobre {self._nome(x)} por {dec(L, 0)} m", [y, x], c, "duvida", dica="Se o trilho está na rua, em_arruamento é Sim; se não, uma das duas está deslocada.")
        agua = [AGUA] if tem(AGUA) else []
        edif = [c for c in self.est["camadas"] if c.startswith(("constr_edificacao", "constr_deposito"))]
        for x in self._de(*edif, "llp_localidade_p"):
            p = x["g"]
            for y in self._perto(p, 0, *agua):
                c = p.intersection(y["g"])
                if not c.isEmpty() and (x["t"] == "p" or c.area() > 0.2 * p.area()) and inteiro(x["at"].get("tipo")) != 3:
                    self._ap("R06" if x["cam"].startswith("llp") else "R02", f"{self._nome(x)} está dentro de {self._nome(y)}", [x, y], x["g"], dica="Um dos dois está fora do lugar: olhe a imagem.")
            if x["t"] == "a":
                for y in self._perto(p, 0, *[c for c in (VIA, FER) if tem(c)]):
                    c = p.intersection(y["g"])
                    if c.length() > 2 and self._obra(y) not in TUNEIS + VIADUTOS:
                        self._ap("R03", f"{self._nome(y)} atravessa {self._nome(x)} por {dec(c.length())} m", [x, y], c)
            if x["cam"].startswith("constr_edificacao") and inteiro(x["at"].get("tipo")) == 0 and tem(URB):
                for y in self._perto(p, 0, URB):
                    if y["g"].contains(x["g"].pointOnSurface()):
                        self._ap("R04", f"{x['k']} é edificação genérica dentro da área edificada {y['k']}", [x, y], x["g"], fix=dict(op="apaga", fs=[x["k"]]), dica="Decisão do projeto: dentro da área edificada só entram as edificações com destaque.")
        if tem(CURVA):
            self._curvas()
        if tem(VEG, TSI):
            brejo = [x for x in self._de(VEG) if inteiro(x["at"].get("tipo")) == 301]
            ts = G.une([valida(x["g"]) for x in self._de(TSI)])
            for x in brejo:
                g = so_area(valida(x["g"]).difference(ts)) if not ts.isEmpty() else x["g"]
                if not g.isEmpty() and g.area() > 25 and largura(g) > 1:
                    self._ap("R07", f"{x['k']} é brejo ou pântano e {dec(g.area() / 1e4, 2)} ha dele não estão no terreno sujeito a inundação", x, g, fix=dict(op="tsi", f=x["k"]), auto=True)
            for x in self._de(VEG) if self._de(TSI) else ():
                if inteiro(x["at"].get("tipo")) == 301 or not x["g"].boundingBoxIntersects(ts):
                    continue
                g = valida(x["g"]).intersection(ts)
                if g.area() > x["g"].area() / 2 and not any(x["g"].contains(c["g"]) and inteiro(c["at"].get("sujeito_inundacao")) == 1 for c in (self._perto(x["g"], 0, CENTRO[VEG]) if tem(CENTRO[VEG]) else ())):
                    self._ap("R07", f"{x['k']} está debaixo de terreno sujeito a inundação, mas é do tipo {x['at'].get('tipo')} e não diz sujeito_inundacao Sim", x, grav="duvida", dica="Olhe a imagem: ou é brejo, ou falta o Sim no centroide, ou o terreno está demais.")
            for x in self._de(TSI):
                for y in self._perto(x["g"], 0, *agua):
                    g = so_area(valida(x["g"]).intersection(valida(y["g"])))
                    if not g.isEmpty() and g.area() > 1:
                        self._ap("R08", f"{x['k']} entra {dec(g.area(), 0)} m² em {self._nome(y)}, que é água permanente", [x, y], g, fix=dict(op="corta", f=x["k"], por=y["k"]), auto=largura(g) < self.par["fresta_m"]["valor"])
        d = self.par["repetida_m"]["valor"]
        for cam in self.est["camadas"]:
            if not cam.endswith("_p") or cam.startswith(FORA + ("centroide",)):
                continue
            l, s = self._indice(cam)
            for i, x in enumerate(l):
                for j in s.intersects(x["g"].boundingBox().buffered(d)):
                    if j > i and x["g"].distance(l[j]["g"]) < d and frozenset((x["k"], l[j]["k"])) not in getattr(self, "_iguais", ()):
                        self._ap("R09", f"{x['k']} e {l[j]['k']} são da mesma classe e estão a {dec(x['g'].distance(l[j]['g']))} m uma da outra", [x, l[j]], x["g"], "duvida", fix=dict(op="apaga", fs=[l[j]["k"]]))
        if tem("infra_elemento_energia_p", "infra_elemento_energia_l"):
            for x in self._de("infra_elemento_energia_p"):
                if inteiro(x["at"].get("tipo")) == 1401:
                    r = min((y["g"].distance(x["g"]) for y in self._de("infra_elemento_energia_l")), default=None)
                    if r is None or r > 5:
                        self._ap("R10", f"{x['k']} é torre de energia " + ("sem linha de transmissão na área" if r is None else f"a {dec(r, 0)} m da linha de transmissão"), x, grav="duvida")

    def _eq(self):
        return self.par["equidistancia_m"]["valor"].get(str(self.escala), 10)

    def _curvas(self):
        eq = self._eq()
        l, s = self._indice(CURVA)
        for i, x in enumerate(l):
            c = x["at"].get("cota")
            if c is None:
                continue  # atributo vazio já é apontado pelos atributos
            if inteiro(x["at"].get("indice")) != 3 and float(c) % eq:
                self._ap("R05", f"{x['k']} tem cota {c}, que não é múltipla da equidistância de {eq} m, e não é curva auxiliar", x, campo="cota")
            elif inteiro(x["at"].get("indice")) in (1, 2) and (float(c) % (5 * eq) == 0) != (inteiro(x["at"].get("indice")) == 1):
                v = 1 if float(c) % (5 * eq) == 0 else 2
                self._ap("R05", f"{x['k']}, de cota {c}, devia ser curva {'mestra' if v == 1 else 'normal'}", x, campo="indice", fix=dict(op="atributo", f=x["k"], campo="indice", valor=v), auto=True)
            for j in s.intersects(x["g"].boundingBox()):
                if j > i and x["g"].intersects(l[j]["g"]) and l[j]["at"].get("cota") != c:
                    g = x["g"].intersection(l[j]["g"])
                    self._ap("R05", f"As curvas {x['k']} ({c} m) e {l[j]['k']} ({l[j]['at'].get('cota')} m) se cruzam", [x, l[j]], g if g.type().value == 0 else None)

    # ============================================================== atributos
    def _r_atributos(self):
        """Obrigatório vazio, 'a ser preenchido', valor fora da lista e as regras oficiais da DSG."""
        ap = []  # (cam, campo, desc, k, grav, fix, auto)
        for cam, m in self.modelo["camadas"].items():
            if cam not in self.est["camadas"] or cam.startswith(FORA):
                continue
            l = self._de(cam)
            if not l:
                continue
            campos = set(self._cam(cam).fields().names())
            edicao = set(self.par["campos_de_edicao"])
            for a in m["atributos"]:
                n = a["nome"]
                if n in edicao and n not in self.par["valor_inicial"]["valor"]:
                    continue  # é da fase de edição da carta
                if n not in campos:
                    if not a["nulo"]:
                        self._ap("A05", f"A camada {cam} não tem o campo obrigatório {n}", l[0], campo=n)
                    continue
                dom = self._dominio(cam, n)
                for x in l:
                    v = x["at"][n]
                    if isinstance(v, str) and v != " ".join(v.split()):
                        w = " ".join(v.split()) or None
                        ap.append((cam, n, "A03", f"{n} vazio por dentro ou com espaço a mais", x["k"], "erro", dict(op="atributo", f=x["k"], campo=n, valor=w), True))
                    elif v == "":
                        ap.append((cam, n, "A03", f"{n} é texto vazio em vez de nulo", x["k"], "erro", dict(op="atributo", f=x["k"], campo=n, valor=None), True))
                    if v is None and n in edicao:
                        w = self.par["valor_inicial"]["valor"][n]
                        ap.append((cam, n, "A01", f"{n} é obrigatório e está vazio; o valor inicial é {w}", x["k"], "erro", dict(op="atributo", f=x["k"], campo=n, valor=w), True))
                    elif v is None:
                        if not a["nulo"]:
                            ap.append((cam, n, "A01", f"{n} é obrigatório e está vazio", x["k"], "erro", None, False))
                    elif dom and inteiro(v) == 9999:
                        ap.append((cam, n, "A01", f"{n} está 'a ser preenchido'", x["k"], "erro", None, False))
                    elif dom and inteiro(v) not in dom:
                        ap.append((cam, n, "A02", f"{n} = {v}, que não existe na lista da EDGV", x["k"], "erro", None, False))
        ap += self._oficiais({(k, c) for _, c, cod, _, k, *_ in ap if cod in ("A01", "A02")})
        gr = collections.defaultdict(list)
        for t in ap:
            gr[t[0], t[1], t[2], t[3], t[5]].append(t)
        teto = self.par["resumir_a_partir_de"]["valor"]
        for (cam, n, cod, desc, grav), l in gr.items():
            tot = len(self._de(cam))
            if (len(l) > teto and len(l) > tot / 2 or len(l) == tot and tot > 4) and not l[0][7]:
                self._ap(cod, f"{cam}: {desc} em {len(l)} de {tot} feições", [t[4] for t in l], grav=grav, campo=n, dica=f"Um apontamento para todas; as feições estão na lista. Agente: {self.par['agentes'].get(cam, 'planimetria')}.")
                continue
            for t in l:
                self._ap(cod, f"{self._nome(self.f[t[4]])}: {desc}", [t[4]], grav=grav, campo=n, fix=t[6], auto=t[7])

    def _oficiais(self, ja):
        """Regras de atributo da DSG (195 na Topo 2.0), escritas em expressão do QGIS."""
        out = []
        por = collections.defaultdict(list)
        for r in self.modelo["regras"]:
            if "9999" in r["expr"] and "Preencher" in r["desc"]:
                continue  # já coberta por A01
            for cam in self.est["camadas"]:
                if any(c == "*" or c.endswith("*") and cam.startswith(c[:-1]) or c == cam for c in r["camadas"]) and not cam.startswith(FORA):
                    por[cam].append(r)
        self.regras_puladas = []
        for cam, rs in por.items():
            l = self._de(cam)
            if not l:
                continue
            c = self._cam(cam)
            ct = QgsExpressionContext([QgsExpressionContextUtils.layerScope(c)])
            ex = []
            for r in rs:
                e = QgsExpression(r["expr"])
                usa, do_modelo = set(e.referencedColumns()), {a["nome"] for a in self.modelo["camadas"].get(cam, dict(atributos=[]))["atributos"]}
                if not e.hasParserError() and not usa <= set(c.fields().names()) | do_modelo:
                    continue  # regra geral que fala de um campo que esta classe não tem
                if e.hasParserError() or not usa <= set(c.fields().names()):
                    self.regras_puladas.append(f"{cam}: {r['desc']}")
                    continue
                if e.needsGeometry():
                    self.regras_puladas.append(f"{cam}: {r['desc']} (geometria)")
                    continue
                e.prepare(ct)
                ex.append((r, e, set(e.referencedColumns())))
            for x in l:
                f = QgsFeature(c.fields())
                f.setAttributes([x["at"][n] for n in c.fields().names()])
                f.setId(x["fid"])
                ct.setFeature(f)
                for r, e, cs in ex:
                    if any((x["k"], n) in ja for n in cs):
                        continue
                    v = e.evaluate(ct)
                    if not e.hasEvalError() and v not in (None, 0, False) and bool(v):
                        out.append((cam, r["campo"], "A04", r["desc"], x["k"], "erro" if r["grav"] == "erro" else "duvida", None, False))
        return out

    # ========================================================== pontos cotados
    def _mdt(self):
        i = self.est.get("mdt")
        try:
            return self._camada(i["camada"]) if i else None
        except ValueError:
            return None

    def _cota_mdt(self, p):
        """Altitude do MDT num ponto (UTM), em metros, ou None."""
        c = self._mdt()
        if c is None:
            return None
        q = self._tr(self.est["crs"], c.crs()).transform(QgsPointXY(*p))
        v, ok = c.dataProvider().sample(q, 1)
        return v * self.est["mdt"]["fator"] if ok and v == v else None

    def _faces_curvas(self):
        """Faixas entre curvas de nível, com as cotas que as limitam."""
        ck = ("faces",)
        if ck not in self._ind:
            ls = [(x, p) for x in self._de(CURVA) if x["at"].get("cota") is not None for p in partes_linha(x["g"])]
            fs = G.monta([p for _, p in ls], self._area(), 1.0) if ls else []
            s = G.indice([linha(p) for _, p in ls])
            out = []
            for f in fs:
                b, cs = G.contorno(f).buffer(0.2, 2), set()
                for i in s.intersects(f.boundingBox().buffered(1)):
                    if linha(ls[i][1]).intersection(b).length() > 2:
                        cs.add(float(ls[i][0]["at"]["cota"]))
                out.append((f, sorted(cs)))
            self._ind[ck] = (out, G.indice([f for f, _ in out]))
        return self._ind[ck]

    def _r_cotados(self):
        if COTADO not in self.est["camadas"]:
            return
        l = self._de(COTADO)
        eq, k = self._eq(), self.escala / 1000.0
        if not l:
            if self._de(CURVA):
                self._ap("P01", "Há curvas de nível e nenhum ponto cotado na área", grav="erro", dica="pontos_cotados(mdt) insere pela rotina do DSGTools.")
            elif CURVA in self.est["camadas"]:
                self._ap("P01", "Não há curva de nível nem ponto cotado na área", grav="duvida")
            return
        faces, s = self._faces_curvas()
        altos = [x for x in l if inteiro(x["at"].get("cota_mais_alta")) == 1]
        if len(altos) > 1:
            m = max(altos, key=lambda x: float(x["at"].get("cota") or -9e9))
            for x in altos:
                if x is not m:
                    self._ap("P04", f"{x['k']} está marcado como cota mais alta, e {m['k']} também", [x, m], x["g"], fix=dict(op="atributo", f=x["k"], campo="cota_mais_alta", valor=2), auto=True)
        elif self.est.get("moldura") and not altos:
            m = max(l, key=lambda x: float(x["at"].get("cota") or -9e9))
            self._ap("P04", "Nenhum ponto cotado está marcado como cota mais alta da folha", m, grav="duvida", fix=dict(op="atributo", f=m["k"], campo="cota_mais_alta", valor=1))
        elif altos and max(float(x["at"].get("cota") or -9e9) for x in l) > float(altos[0]["at"].get("cota") or -9e9):
            m = max(l, key=lambda x: float(x["at"].get("cota") or -9e9))
            self._ap("P04", f"{altos[0]['k']} está marcado como cota mais alta, mas {m['k']} é mais alto", [altos[0], m], altos[0]["g"])
        for i, x in enumerate(l):
            c = x["at"].get("cota")
            if c is None:
                continue
            c = float(c)
            q = x["g"].centroid().asPoint()
            p = (q.x(), q.y())
            if c % eq == 0:
                self._ap("P02", f"{x['k']} tem cota {c:.0f}, múltipla da equidistância: seria a própria curva de nível", x, campo="cota", fix=dict(op="apaga", fs=[x["k"]]))
            for j in s.intersects(x["g"].boundingBox()):
                f, cs = faces[j]
                if not f.contains(x["g"]) or not cs:
                    continue
                a, b = (cs[0] - eq, cs[0] + eq) if len(cs) == 1 else (cs[0] - 1e-9, cs[-1] + 1e-9)
                if not a < c < b:
                    self._ap("P03", f"{x['k']} tem cota {c:.0f} entre curvas de {', '.join(f'{v:.0f}' for v in cs)} m", x, campo="cota", fix=dict(op="apaga", fs=[x["k"]]))
            if [y for y in self._perto(x["g"], 0, AGUA) if y["g"].contains(x["g"])] if AGUA in self.est["camadas"] else []:
                self._ap("P05", f"{x['k']} está dentro d'água", x, fix=dict(op="apaga", fs=[x["k"]]))
            v = self._cota_mdt(p)
            if v is not None and abs(v - c) > eq / 2:
                self._ap("P06", f"{x['k']} tem cota {c:.0f} e o MDT dá {dec(v)} m", x, grav="duvida", campo="cota")
        d = self.par["cotado_perto_mm"]["valor"] * k * .1  # um décimo do espaçamento da rotina: pontos quase juntos
        for i, x in enumerate(l):
            for y in l[i + 1:]:
                r = x["g"].distance(y["g"])
                if r < d and r >= self.par["repetida_m"]["valor"]:
                    self._ap("P07", f"{x['k']} e {y['k']} estão a {dec(r, 0)} m: os números se sobrepõem na carta", [x, y], x["g"], "duvida", fix=dict(op="apaga", fs=[y["k"]]))
