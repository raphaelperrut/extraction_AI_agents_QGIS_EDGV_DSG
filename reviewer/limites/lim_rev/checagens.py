# -*- coding: utf-8 -*-
"""Regras do revisor. Cada uma junta apontamentos em self._novos; nenhuma mexe no banco.

Códigos: G geometria, D linhas de limite, T territórios (faces e centroides), P polígonos, L linha da carta, S área sem dados, A atributos, K pontos de controle, F comparação com fontes.
"""
import collections
import math
import re

from qgis.core import QgsGeometry, QgsPointXY

from .base import GEO
from .comum import FECHA_SD, HOSP, NIVEL, NOME_HOSP, SIGLAS, UF, dec, inteiro, nucleo, simples, tipo_especial
from .geometria import comprimento, corta, linha, onde, partes_area, partes_linha, poligono, ponto, ponto_em, une

REG = {"DL": "legal", "DE": "especial", "DS": "semdados"}
NOME_N = {1: "país", 2: "unidade da federação", 3: "município", 4: "distrito"}


class Checagens:
    def _ap(self, cod, grav, tipo, geom, fs, desc, campo=None):
        self._novos.append(dict(cod=cod, grav=grav, tipo=tipo, geom=[tuple(q) for q in geom] if tipo != "p" else tuple(geom), fs=list(fs), desc=desc, campo=campo))

    def _ap_area(self, cod, grav, g, fs, desc, campo=None):
        """Flag de área: o contorno de fora, com menos vértices."""
        p = max(partes_area(g), key=lambda p: poligono(p).area())
        s = QgsGeometry(poligono([p[0]])).simplify(3)
        q = partes_area(s if not s.isEmpty() and s.isGeosValid() else poligono([p[0]]))[0][0]
        self._ap(cod, grav, "a", q, fs, desc, campo)

    # =========================================================== linhas
    def _monta(self):
        """Linhas de limite do banco e faces por regime. self.X: [dict(k, fs, reg, nivel, em, pts, lit)]."""
        X = []
        legais = "DL" if self.novo else "LL"
        for sig, reg in ((legais, "legal"), ("DE", "especial"), ("DS", "semdados")):
            for k, f in self.B.get(sig, {}).items():
                for p in f["partes"]:
                    n = inteiro(f["at"].get("tipo"))
                    X.append(dict(k=k, fs=[k], reg=reg, nivel=(n if n in NIVEL else 3) if reg == "legal" else None, em=None, pts=p))
        if self.novo:
            for x in HOSP:
                for k, v in self.H[x].items():
                    n = inteiro(v["at"].get("limite_legal"))
                    if n in NIVEL:
                        X.append(dict(k=k, fs=[k], reg="legal", nivel=n, em=x, pts=v["pts"]))
                    if inteiro(v["at"].get("limite_especial")) == 1:
                        X.append(dict(k=k, fs=[k], reg="especial", nivel=None, em=x, pts=v["pts"]))
        self.X = [x for x in X if comprimento(x["pts"]) > .01]
        self.faces = {}
        niveis = sorted({x["nivel"] for x in self.X if x["reg"] == "legal"} | {inteiro(f["at"].get("tipo")) for f in self.B.get("CL", {}).values()} & set(NIVEL))
        if niveis:
            niveis = sorted({1, 2, *niveis})  # país e UF têm centroide mesmo onde só passa divisa municipal
        for n in niveis if self.novo else []:
            self.faces["legal", n] = self._povoa(self._fecha("legal", n), [k for k, f in self.B.get("CL", {}).items() if inteiro(f["at"].get("tipo")) == n], [x["pts"] for x in self.X if x["reg"] == "legal" and x["nivel"] <= n])
        self.faces["especial", None] = self._povoa(self._fecha("especial"), list(self.B.get("CE", {})), [x["pts"] for x in self.X if x["reg"] != "semdados"])
        self.faces["semdados", None] = self._povoa(self._fecha("semdados"), list(self.B.get("CS", {})), [x["pts"] for x in self.X if x["reg"] == "semdados"])

    def _fecha(self, reg, n=None):
        if reg == "legal":
            return self._faces([x["pts"] for x in self.X if x["reg"] == "legal" and x["nivel"] <= n])
        if reg == "especial":
            return self._faces([x["pts"] for x in self.X if x["reg"] != "semdados"])
        return self._faces([x["pts"] for x in self.X if x["reg"] == "semdados"] + [v["pts"] for x in FECHA_SD for v in self.H[x].values()])

    def _povoa(self, faces, cs, linhas):
        """[dict(g, cs=centroides dentro)]. Centroide em cima de uma linha não é de face nenhuma."""
        out, gs = [], [linha(p) for p in linhas]
        cs = [k for k in cs if not any(g.distance(ponto(self.B[k[:2]][k]["p"])) < self._v("toca_m") for g in gs)]
        for g in faces:
            b = g.boundingBox()
            out.append(dict(g=g, b=b, cs=[k for k in cs if b.contains(QgsPointXY(*self.B[k[:2]][k]["p"])) and g.contains(ponto(self.B[k[:2]][k]["p"]))]))
        return out

    def _face_em(self, ch, p):
        q = QgsPointXY(*p)
        return next((f for f in self.faces.get(ch, []) if f["b"].contains(q) and f["g"].contains(ponto(p))), None)

    def _quem(self, k):
        a = self.B[k[:2]][k]["at"]
        n = " ".join(str(a["nome"]).split()) if a.get("nome") else None
        return (inteiro(a.get("tipo")), n[:1].upper() + n[1:] if n else None, a.get("geocodigo_ibge"))  # maiúscula errada não faz outro território

    def _donos(self, reg, p, nivel=None):
        """Quem é o dono do ponto: conjunto de (tipo, nome, geocódigo)."""
        if reg == "legal" and not self.novo:
            return frozenset(self._quem(k) for k in self.B.get({1: "PA", 2: "UF"}.get(nivel, "--"), {}) if self.B[k[:2]][k]["g"].contains(ponto(p)))
        f = self._face_em((reg, nivel), p)
        if f is None or f.get("aberta"):
            return None  # em cima de uma linha, fora da área ou numa face que não fecha
        return frozenset(self._quem(k) for k in f["cs"]) if reg != "semdados" else frozenset(["sd"] if f["cs"] else [])

    def _lados(self, x, t):
        """Os dois pontos a 1,5 m da linha, na fração t do comprimento."""
        L = comprimento(x["pts"])
        a, b = ponto_em(x["pts"], max(0, L * t - .5))[0], ponto_em(x["pts"], min(L, L * t + .5))[0]
        n = math.dist(a, b) or 1
        m, u = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), ((b[0] - a[0]) / n, (b[1] - a[1]) / n)
        return (m[0] - 1.5 * u[1], m[1] + 1.5 * u[0]), (m[0] + 1.5 * u[1], m[1] - 1.5 * u[0])

    def _diz(self, k):
        x = self.f[k]
        return f"{x['cam']} {x['fid']}"

    # ======================================================== geometria
    def _ch_geometria(self):
        c = self._miolo(self._area())
        for cam, fid, k in self.sem_geometria:
            self._ap("G01", "erro", "p", c, [k], f"{cam} {fid} sem geometria: apagar ou refazer (flag no meio da área, porque a feição não tem lugar)")
        ids = collections.defaultdict(list)
        for k, f in self.f.items():
            if f["uid"] and k[:2] in self.B:
                ids[f["cam"], f["uid"]].append(k)
        for (cam, _), ks in ids.items():
            for k in ks[1:]:
                self._ap("G02", "erro", "p", self._lugar_de(k), [k], f"Campo id repetido em {cam}: o mesmo de {self._diz(ks[0])}", "id")
        for s in ("AL", "AE", "AS", "PA", "UF"):
            for k, f in self.B.get(s, {}).items():
                if not f["valida"]:
                    self._ap("G03", "erro", "p", self._lugar_de(k), [k], "Polígono com geometria inválida (laço ou anel cruzado)")
        for s in ("DL", "DE", "DS", "LL"):
            for k, f in self.B.get(s, {}).items():
                fora = f["g"].difference(self._area().buffer(1, 4))
                if fora.length() > 5:
                    q = max(partes_linha(fora), key=comprimento)
                    self._ap("G04", "erro", "l", q, [k], f"Linha de limite passa {dec(fora.length())} m da moldura")

    def _lugar_de(self, k):
        f = self.f[k]
        if f.get("p"):
            return f["p"]
        if f.get("partes"):
            p = max(f["partes"], key=comprimento)
            return ponto_em(p, comprimento(p) / 2)[0]
        g = f["g"].intersection(self._area())
        return self._miolo(max((poligono(p) for p in partes_area(g)), key=lambda g: g.area())) if partes_area(g) else self._miolo(self._area())

    # ============================================================ linhas
    def _ch_linhas(self):
        T = self._v("toca_m")
        # pontas soltas, por regime
        soltas = []
        for reg in ("legal", "especial", "semdados"):
            X = [x for x in self.X if x["reg"] == reg]
            for i, x in enumerate(X):
                fecha = [y["pts"] for j, y in enumerate(X) if j != i and (reg != "legal" or y["nivel"] <= x["nivel"])] + ([y["pts"] for y in self.X if y["reg"] == "legal"] if reg == "especial" else []) + \
                    ([v["pts"] for z in FECHA_SD for v in self.H[z].values()] if reg == "semdados" else [])
                gs = [linha(p) for p in fecha]
                if math.dist(x["pts"][0], x["pts"][-1]) < T:
                    continue
                for q in (x["pts"][0], x["pts"][-1]):
                    if self._borda(q) <= max(T, .5) or not self._dentro(q):
                        continue
                    b = ponto(q)
                    d = min((g.distance(b) for g in gs), default=9e9)
                    if d > T:
                        # até que nível a face fica aberta: um município fecha com uma linha municipal onde a internacional parou
                        dn = {m: min((linha(y["pts"]).distance(b) for y in X if y is not x and y["nivel"] <= m), default=9e9) for m in NIVEL} if reg == "legal" else {}
                        soltas.append(dict(x=x, q=q, d=min(d, self._borda(q)), abre={m for m, e in dn.items() if m >= x["nivel"] and e > T}, todas=reg != "legal" or dn[4] > T))
        # feição sem marca entre duas pontas soltas: é ela que falta marcar
        usadas, sem_marca = set(), []
        for reg in ("legal", "especial") if self.novo else ():
            rede = [linha(x["pts"]) for x in self.X if x["reg"] == "legal" or x["reg"] == reg]
            pontas = [s for s in soltas if s["x"]["reg"] == reg and s["todas"]]
            cartas = [f["g"].buffer(.5, 2) for f in self.B.get("LL", {}).values()] if reg == "legal" else []
            cand = []
            for z in HOSP:
                for k, v in self.H[z].items():
                    n = inteiro(v["at"].get("limite_legal" if reg == "legal" else "limite_especial"))
                    if n in NIVEL if reg == "legal" else n == 1:
                        continue
                    ex = [i for i, s in enumerate(pontas) if min(math.dist(s["q"], v["pts"][0]), math.dist(s["q"], v["pts"][-1])) < T]
                    lados = {min((0, -1), key=lambda e: math.dist(pontas[i]["q"], v["pts"][e])) for i in ex}
                    borda = any(self._borda(v["pts"][e]) < .5 for e in {0, -1} - lados)
                    outra = len(lados) == 1 and any(g.distance(ponto(v["pts"][e])) < T for e in {0, -1} - lados for g in rede)
                    if len(lados) == 2 or lados and (borda or outra):
                        g = linha(v["pts"])
                        carta = any(g.intersection(c).length() > .9 * g.length() for c in cartas)
                        cand.append((len(lados) == 2, carta, -min(giro(pontas[i]["x"]["pts"], v["pts"], pontas[i]["q"]) for i in ex), k, z, ex))
            nome = "limite_legal" if reg == "legal" else "limite_especial"
            for *_, k, z, ex in sorted(cand, key=lambda c: c[:3], reverse=True):  # do mais provável ao menos: um afluente que sai do mesmo nó não é o limite
                if any(id(pontas[i]) not in usadas for i in ex):
                    sem_marca += [self.H[z][k]["pts"][0], self.H[z][k]["pts"][-1]] if reg == "legal" else []
                    self._ap("D02", "erro", "l", self.H[z][k]["pts"], [k], f"Falta marcar {nome} nesta feição ({NOME_HOSP[z]}): o limite chega à ponta dela e para", nome)
                    usadas |= {id(pontas[i]) for i in ex}
        for s in soltas:  # o que depende de uma face que não fecha não se confere agora: seria flag em cima de flag
            b, reg = ponto(s["q"]), s["x"]["reg"]
            for (rg, m), fs in self.faces.items():
                if rg == reg and (m is None or m in s["abre"]) or rg == "especial" and reg == "legal" and s["todas"]:
                    for f in fs:
                        if f["b"].buffered(1).intersects(b.boundingBox()) and f["g"].distance(b) < .5:
                            f["aberta"] = True
        for s in [s for s in soltas if s["x"]["reg"] == "legal" and self.novo]:  # um nível que não continua: qual das linhas que se encontram está errada?
            x, n = s["x"], s["x"]["nivel"]
            if id(s) in usadas or x.get("errado"):
                continue
            if any(math.dist(s["q"], q) < T for q in sem_marca):  # o nível para porque a feição seguinte está sem marca
                usadas.add(id(s))
                continue
            viz = [y for y in self.X if y["reg"] == "legal" and y["nivel"] > n and any(math.dist(s["q"], y["pts"][e]) < T for e in (0, -1))]
            fim = {id(y): [z for z in soltas if z["x"]["reg"] == "legal" and z["x"]["nivel"] == n and any(math.dist(z["q"], y["pts"][e]) < T for e in (0, -1))] for y in viz}
            certo = [y for y in viz if self._separa(y) == n]
            meu = self._separa(x)
            if not certo and meu and meu > n:
                x["errado"] = True
                usadas |= {id(z) for z in soltas if z["x"] is x}
                self._ap("D07", "erro", "l", x["pts"], x["fs"], f"O nível está errado: a linha é {NIVEL[n]} e separa territórios de nível {NIVEL[meu]}", "limite_legal" if x["em"] else "tipo")
                continue
            ponte = [y for y in viz if len(fim[id(y)]) >= 2 or any(self._borda(y["pts"][e]) < .5 for e in (0, -1))]
            if viz and not certo and not ponte:
                usadas.add(id(s))
                self._ap("D07", "erro", "l", x["pts"], x["fs"], f"O nível muda no meio do caminho: a linha é {NIVEL[n]} e continua como {NIVEL[viz[0]['nivel']]}. Uma das duas está errada", "limite_legal" if x["em"] else "tipo")
                x["errado"] = True
            for y in certo or ponte[:1]:
                if not y.get("errado"):
                    y["errado"] = True
                    self._ap("D07", "erro", "l", y["pts"], y["fs"], f"O nível está errado: a linha é {NIVEL[y['nivel']]} e continua um limite {NIVEL[n]}, que para nas pontas dela", "limite_legal" if y["em"] else "tipo")
                usadas |= {id(z) for z in fim[id(y)]}
        for s in soltas:
            if id(s) not in usadas:
                x = s["x"]
                txt = f"a {dec(s['d'], 2)} m da linha mais próxima" if s["d"] < 100 else "longe de qualquer outra linha"
                self._ap("D01", "erro", "p", s["q"], x["fs"], f"Ponta solta do limite {self._nome_x(x)}, {txt}: a face não fecha")
        # repetição
        for reg in ("legal", "especial", "semdados"):
            pr = [x for x in self.X if x["reg"] == reg and x["em"] is None]
            for i, x in enumerate(pr):
                for y in pr[:i]:
                    self._repete("D03", x, y["pts"], y["fs"], "repete outra linha de limite da mesma camada", .6)
        for x in [x for x in self.X if x["reg"] == "especial" and x["em"] is None]:
            for y in [y for y in self.X if y["reg"] == "legal" and y["em"] is None]:
                self._repete("D04", x, y["pts"], y["fs"], "corre em cima do limite legal, que já fecha o território: não repetir")
        if self.novo:
            for x in [x for x in self.X if x["em"] is None]:
                for z in HOSP:
                    for k, v in self.H[z].items():
                        self._repete("D05", x, v["pts"], [k], f"corre em cima de {NOME_HOSP[z]}: " + ("a feição já fecha a área sem dados" if x["reg"] == "semdados" else f"marque {'limite_legal' if x['reg'] == 'legal' else 'limite_especial'} na feição e apague a linha"))
        # o que cada linha separa
        inuteis = collections.defaultdict(list)
        for x in self.X:
            L = comprimento(x["pts"])
            if L < 3:
                continue
            votos = collections.Counter()
            for t in ((.5,) if L < 30 else (.2, .5, .8)):
                a, b = self._lados(x, t)
                if not (self._dentro(a) and self._dentro(b)):
                    continue
                if x["reg"] == "legal":
                    ns = [n for r, n in self.faces if r == "legal"] if self.novo else [1, 2]
                    d = {n: (self._donos("legal", a, n), self._donos("legal", b, n)) for n in ns}
                    if any(None in z for z in d.values()):
                        continue
                    v = next((n for n in ns if d[n][0] != d[n][1] and (n == 1 or all(d[n]))), 0)
                    if v == 3 and self.novo and not all(d.get(2, (1, 1))):  # sem centroide de UF de um lado, o geocódigo do município diz se a divisa é de estados
                        u = [{str(q[2] or "")[:2] for q in z} for z in d[3]]
                        v = 2 if u[0] and u[1] and not u[0] & u[1] else 3
                    if not v and any(z[0] != z[1] for z in d.values()):
                        continue  # falta um centroide: a face sem ele é que vai ser apontada
                else:
                    da, db = self._donos(x["reg"], a), self._donos(x["reg"], b)
                    if None in (da, db):
                        continue
                    v = int(da != db)
                votos[v] += 1
            if not votos:
                continue
            v, _ = votos.most_common(1)[0]
            if v == 0:
                inuteis[x["reg"]].append(x)
            elif x["reg"] == "legal" and v != x["nivel"] and not x.get("errado"):
                x["errado"] = True
                self._ap("D07", "erro", "l", x["pts"], x["fs"], f"O nível está errado: a linha é {NIVEL[x['nivel']]} e separa territórios de nível {NIVEL[v]}", "limite_legal" if x["em"] else "tipo")
        self.inuteis = inuteis

    def _separa(self, x):
        """Nível da divisa pelos municípios dos dois lados: 1 se um lado não tem município, 2 se são de UF diferentes. None se não dá para saber."""
        if ("legal", 3) not in self.faces:
            return None
        a, b = (self._donos("legal", q, 3) for q in self._lados(x, .5))
        if a is None or b is None or a == b:
            return None
        if not a or not b:
            return 1
        u = [{str(q[2] or "")[:2] for q in z} for z in (a, b)]
        return 2 if not u[0] & u[1] else 3

    def _nome_x(self, x):
        return NIVEL[x["nivel"]] if x["reg"] == "legal" else "especial" if x["reg"] == "especial" else "da área sem dados"

    def _repete(self, cod, x, pts, fs, texto, fim=.5):
        a, b = linha(x["pts"]), linha(pts)
        if not a.boundingBox().buffered(1).intersects(b.boundingBox()):
            return
        c = a.intersection(b.buffer(.5, 4))
        n = c.length()
        if n > (10 if cod != "D05" else self._v("acompanha_min_m")) or n > fim * a.length() and n > (5 if cod != "D05" else 20):
            q = max(partes_linha(c.mergeLines() if c.isMultipart() else c), key=comprimento)
            if comprimento(q) > 1:
                self._ap(cod, "erro", "l", q, x["fs"] + fs, f"O limite {self._nome_x(x)} {texto} ({dec(n, 0)} m)")

    # ======================================================= territórios
    def _ch_faces(self):
        cam = {"legal": "CL", "especial": "CE", "semdados": "CS"}
        self.cegas, self.soltos = [], []
        ditas = []  # faces já apontadas como sem centroide
        for (reg, n), faces in self.faces.items():
            tudo = self.B.get(cam[reg], {})
            sozinho = [k for k in tudo if (inteiro(tudo[k]["at"].get("tipo")) == n or reg != "legal") and not any(k in f["cs"] for f in faces)]
            for f in faces:
                if f.get("aberta"):
                    continue
                grupo = collections.defaultdict(list)
                for k in f["cs"]:
                    grupo[self._quem(k)[0] if reg == "especial" else 0].append(k)
                for ks in grupo.values():
                    dif = {self._quem(k) for k in ks}
                    if len(dif) > 1:
                        self._ap("T02", "erro", "p", self.B[ks[1][:2]][ks[1]]["p"], ks, "Dois centroides diferentes na mesma face: " + " e ".join(str(q[1] or "sem nome") for q in sorted(dif, key=str)[:3]) + ". Falta uma linha entre eles ou sobra um")
                    elif len(ks) > 1:
                        self._ap("T03", "erro", "p", self.B[ks[1][:2]][ks[1]]["p"], ks[1:] + ks[:1], "Centroide repetido na mesma face")
                if f["g"].area() < self._v("face_min_m2") and (f["cs"] or reg != "semdados"):
                    self._ap("T04", "duvida", "p", self._miolo(f["g"]), f["cs"], f"Face de {f['g'].area():.0f} m² no limite {'especial' if reg == 'especial' else 'legal' if reg == 'legal' else 'da área sem dados'}: fresta entre duas linhas?")
                if f["cs"] or f["g"].area() < 5:
                    continue
                if any(f["g"].distance(ponto(tudo[k]["p"])) < .5 for k in sozinho):  # o centroide dela está em cima da linha
                    self.cegas.append((reg, f["g"]))
                    continue
                if reg == "legal":
                    if comprimento_borda(f["g"], [x for x in self.X if x.get("errado")]) > 5:
                        continue
                    c = self._miolo(f["g"])
                    pais = self._donos("legal", c, 1)
                    if n == 1:
                        self._ap_area("T01", "duvida", f["g"], [], "Face do limite internacional sem centroide de país: é mar?")
                    elif not pais or any(simples(q[1]) == "brasil" for q in pais):
                        self._ap_area("T01", "erro", f["g"], [], f"Face sem centroide de {NOME_N[n]} ({dec(f['g'].area() / 1e4)} ha)")
                        ditas.append((reg, f["g"]))
                else:
                    meu = [x for x in self.inuteis[reg] if f["g"].buffer(.6, 2).contains(linha(x["pts"]).interpolate(comprimento(x["pts"]) / 2))]
                    if not meu:
                        continue
                    todos = [x for x in self.X if x["reg"] == reg and f["g"].buffer(.6, 2).contains(linha(x["pts"]).interpolate(comprimento(x["pts"]) / 2))]
                    if sum(comprimento(x["pts"]) for x in meu) < .7 * sum(comprimento(x["pts"]) for x in todos):
                        continue
                    # a linha sem dono tem dois lados vazios: a face que falta é a menor
                    f["cand"] = meu
            for k in sozinho:
                self.soltos.append(k)
                self._ap("T05", "erro", "p", tudo[k]["p"], [k], "Centroide em cima de uma linha de limite: não se sabe de que face é")
        self.ditas = ditas
        # hierarquia: município dentro da UF, UF dentro do país
        for k, f in self.B.get("CL", {}).items():
            a, n = f["at"], inteiro(f["at"].get("tipo"))
            if n not in (2, 3):
                continue
            uf = self._uf(a)
            geo = str(a.get("geocodigo_ibge") or "")
            if geo and n == 3 and not re.fullmatch(r"\d{7}", geo) or geo and n == 2 and not re.fullmatch(r"\d{2}", geo):
                self._ap("A04", "erro", "p", f["p"], [k], f"geocodigo_ibge {geo} não tem {7 if n == 3 else 2} algarismos", "geocodigo_ibge")
            elif geo and int(geo[:2]) not in UF:
                self._ap("A04", "erro", "p", f["p"], [k], f"geocodigo_ibge {geo}: {geo[:2]} não é código de UF", "geocodigo_ibge")
            elif geo and str(a.get("codigo_uf") or geo[:2]) != geo[:2]:
                self._ap("A04", "erro", "p", f["p"], [k], f"codigo_uf {a['codigo_uf']} não combina com geocodigo_ibge {geo}", "codigo_uf")
            elif n == 2 and uf and simples(a.get("nome")) != simples(UF[uf][1]):
                self._ap("A04", "erro", "p", f["p"], [k], f"UF {a.get('nome')} com sigla ou código de {UF[uf][1]}", "nome")
            elif n == 3 and uf:
                acima = [self.B["CL"][c]["at"] for c in (self._face_em(("legal", 2), f["p"]) or dict(cs=[]))["cs"]]
                if acima and self._uf(acima[0]) not in (uf, None):
                    self._ap("T06", "erro", "p", f["p"], [k], f"Município com código de {UF[uf][1]} dentro da face de {acima[0].get('nome')}")

    def _ditas(self, reg, cegas=True):
        """Faces deste regime já apontadas como sem centroide."""
        return [g for z, g in self.ditas + (self.cegas if cegas else []) if z == reg]

    def _ch_sobras(self):
        """Linhas que não separam nada. Vem depois dos polígonos: a face a que falta o centroide explica a linha."""
        bordas = {z: une([linha(a) for g in self._ditas(z) for p in partes_area(g) for a in p]).buffer(.5, 2) if self._ditas(z) else QgsGeometry() for z in ("legal", "especial", "semdados")}

        def dita(x):
            borda = bordas[x["reg"]]
            return x.get("dita") or not borda.isEmpty() and linha(x["pts"]).intersection(borda).length() > 5
        for reg in ("especial", "semdados"):
            for f in sorted((f for f in self.faces[reg, None] if f.get("cand") and not any(g.intersection(f["g"]).area() > .5 * f["g"].area() for g in self._ditas(reg))), key=lambda f: f["g"].area()):
                novas, todas = [x for x in f["cand"] if not dita(x)], sum(comprimento(x["pts"]) for x in f["cand"])  # a linha sem dono tem dois lados vazios: a face que falta é a menor
                soma = sum(comprimento(x["pts"]) for x in novas)
                if soma < .6 * todas or comprimento_borda(f["g"], novas) < .3 * min(soma, f["g"].length()):
                    continue
                self._ap_area("T01", "erro", f["g"], list(dict.fromkeys(k for x in novas for k in x["fs"]))[:4], f"Face fechada por limite {'especial' if reg == 'especial' else 'de área sem dados'} sem centroide ({dec(f['g'].area() / 1e4)} ha): falta o centroide ou sobra a linha")
                self.ditas.append((reg, f["g"]))
                for x in novas:
                    x["dita"] = True
        for l in self.inuteis.values():
            for x in l:
                if not dita(x):
                    self._ap("D06", "erro", "l", x["pts"], x["fs"], f"Limite {self._nome_x(x)} com o mesmo território dos dois lados: " + ("a feição não devia estar marcada, ou falta um centroide" if x["em"] else "a linha sobra, ou falta um centroide"))
        # feição com limite legal onde o especial troca de dono, sem marca
        if self.novo:
            sp = {x["k"] for x in self.X if x["reg"] == "especial"}
            for x in self.X:
                if x["reg"] == "legal" and x["em"] and x["k"] not in sp and comprimento(x["pts"]) > 30 and not dita(x):
                    v = [self._donos("especial", q) for t in (.2, .5, .8) for q in self._lados(x, t)]
                    if None not in v and sum(a != b for a, b in zip(v[::2], v[1::2])) >= 2:
                        self._ap("D08", "duvida", "l", x["pts"], x["fs"], "O território especial muda de um lado para o outro desta feição, que só tem limite_legal: falta limite_especial = 1, ou falta um centroide", "limite_especial")

    def _uf(self, a):
        s = str(a.get("sigla") or "").strip()
        c = str(a.get("codigo_uf") or a.get("geocodigo_ibge") or "")[:2]
        return next((u for u, (sg, _) in UF.items() if str(u) == c or not c and sg == s), None)

    def _ch_tipos(self):
        """O mesmo território especial com dois tipos."""
        por = collections.defaultdict(list)
        for k, f in self.B.get("CE", {}).items():
            if f["at"].get("nome"):
                por[self._quem(k)[1]].append(k)
        for nome, ks in por.items():
            tipos = collections.Counter(self._quem(k)[0] for k in ks)
            if len(tipos) > 1:
                certo = max(tipos, key=lambda n: (n == tipo_especial(nome), tipos[n]))
                for n in tipos:
                    if n != certo and str(n) in self._dom_tipo():
                        l = [k for k in ks if self._quem(k)[0] == n]
                        self._ap("T07", "erro", "p", self.f[l[0]]["p"], l, f"{nome} tem centroides de dois tipos: este é {self._dom_tipo()[str(n)]} e os outros {self._dom_tipo().get(str(certo), certo)}", "tipo")

    # ========================================================= polígonos
    def _ch_poligonos(self):
        pares = [("especial", None, "CE", "AE"), ("semdados", None, "CS", "AS")] + ([("legal", n, "CL", "AL") for r, n in self.faces if r == "legal"] if self.novo else [])
        for reg, n, cc, ca in pares:
            pol = {k: f for k, f in self.B.get(ca, {}).items() if reg != "legal" or inteiro(f["at"].get("tipo")) == n}
            if not self.B.get(ca):
                continue  # a DSG constrói os polígonos na validação: camada vazia não é erro
            por = collections.defaultdict(list)
            for f in self.faces[reg, n]:
                for k in f["cs"]:
                    por[self._quem(k)[:2] if reg != "semdados" else 0].append((f["g"], k))
            tem = collections.defaultdict(list)
            for k in pol:
                tem[self._quem(k)[:2] if reg != "semdados" else 0].append(k)
            G = {ch: une([g for g, _ in l]) for ch, l in por.items()}
            soltos = []
            for ch, ks in tem.items():
                if ch not in G:
                    soltos += ks
                    continue
                if reg == "especial" and any(q != ch and q[1] == ch[1] for q in G):
                    continue
                if any(f.get("aberta") for f in self.faces[reg, n] if any(k in f["cs"] for _, k in por[ch])):
                    continue
                g = une([pol[k]["g"].intersection(self._area()) for k in ks])
                self._compara_poligono(g, G[ch], ks, [k for _, k in por[ch]], ch)
                if reg != "semdados":
                    c0 = self.B[cc][por[ch][0][1]]["at"]
                    for k in ks:
                        for a in ("geometria_aproximada", "sigla", "geocodigo_ibge", "cod_iso", "codigo_uf", "populacao"):
                            if a in c0 and a in pol[k]["at"] and pol[k]["at"][a] != c0[a]:
                                self._ap("P04", "erro", "p", self._lugar_de(k), [k, por[ch][0][1]], f"{a} do polígono ({pol[k]['at'][a]}) diferente do centroide ({c0[a]})", a)
            for k in soltos:
                if any(d.intersection(pol[k]["g"]).area() > .8 * pol[k]["g"].area() for z, d in self.cegas if z == reg):
                    continue
                igual = next((ch for ch, g in G.items() if ch not in tem and g.intersection(pol[k]["g"]).area() > .8 * max(g.area(), pol[k]["g"].area())), None)
                if igual:
                    a, b = self._quem(k)[:2], igual
                    campo = "nome" if a[1] != b[1] else "tipo"
                    self._ap("P04", "erro", "p", self._lugar_de(k), [k, por[igual][0][1]], f"{campo} do polígono ({a[campo == 'nome']}) diferente do centroide ({b[campo == 'nome']})", campo)
                    tem[igual] = [k]
                elif reg == "especial" and any(j != k and inteiro(pol[j]["at"].get("tipo")) == inteiro(pol[k]["at"].get("tipo")) and pol[j]["g"].intersection(pol[k]["g"]).area() > self._v("sobreposicao_mesmo_tipo_m2") for j in pol) or \
                        reg == "especial" and any(ch[0] == inteiro(pol[k]["at"].get("tipo")) and g.intersection(pol[k]["g"]).area() > self._v("sobreposicao_mesmo_tipo_m2") for ch, g in G.items()):
                    continue  # sobreposição do mesmo tipo: vai direto como polígono
                elif not any(d.intersection(pol[k]["g"]).area() > .8 * pol[k]["g"].area() for d in self._ditas(reg, False)):
                    self._ap("P02", "erro", "p", self._lugar_de(k), [k], f"Polígono de {pol[k]['at'].get('nome') or 'área sem dados'} sem centroide nem face que o gere")
            for ch, g in G.items():
                if ch not in tem and not (reg == "especial" and any(q and q[1] == ch[1] for q in tem)):  # mesmo nome com outro tipo: o erro é do tipo
                    self._ap("P01", "erro", "p", self.f[por[ch][0][1]]["p"], [por[ch][0][1]], f"Falta o polígono de {ch[1] if ch else 'área sem dados'} em {self.par['camadas'][self.sig[ca]]}")
        if not self.novo:  # 1.4: país e UF não têm centroide; o contorno deles tem de estar na linha de limite legal
            ll = une([linha(x["pts"]) for x in self.X if x["reg"] == "legal"] + [self._moldura()]).buffer(1, 4)
            for s in ("PA", "UF"):
                for k, f in self.B.get(s, {}).items():
                    c = une([linha(a) for p in partes_area(f["g"].intersection(self._area())) for a in p]).difference(ll)
                    if c.length() > 10:
                        self._ap("P03", "erro", "l", max(partes_linha(c.mergeLines() if c.isMultipart() else c), key=comprimento), [k], f"O contorno de {f['at'].get('nome')} não corre no limite legal ({dec(c.length(), 0)} m)")

    def _compara_poligono(self, g, q, ks, cs, ch):
        d = g.symDifference(q)
        ps = [poligono(p) for p in partes_area(d)]
        ps = [p for p in ps if p.area() > max(10, .03 * p.length()) and p.buffer(-.2, 1).area() > 10]
        if not ps:
            return
        m = max(ps, key=lambda p: p.area())
        reg = {"E": "especial", "S": "semdados", "L": "legal"}[ks[0][1]]
        if any(m.intersection(x).area() > .7 * m.area() for x in self._ditas(reg)):
            return
        no = g.intersection(m).area() > .5 * m.area()
        sem = [f for f in self.faces[reg, ch[0] if reg == "legal" else None] if no and not f.get("aberta") and f["g"].area() > 100 and f["g"].intersection(d).area() > .9 * f["g"].area() and not any(self._quem(c)[1] == (ch[1] if ch else None) for c in f["cs"])]
        todas = sem
        sem = [f for f in sem if not any(self._quem(k)[1] == (ch[1] if ch else None) and f["g"].distance(ponto(self.f[k]["p"])) < .5 for k in self.soltos)] or (sem and [None])
        if sem == [None]:
            self.cegas += [(reg, f["g"]) for f in todas]
            return  # o centroide está em cima da linha, e isso já foi dito
        if sem and sum(f["g"].area() for f in sem) > .8 * m.area():
            for f in sem:
                self.ditas.append((reg, f["g"]))
                self._ap_area("T01", "erro", f["g"], ks[:1], f"Face sem centroide de {ch[1] if ch else 'área sem dados'}, que o polígono cobre ({dec(f['g'].area() / 1e4)} ha)")
            return
        self._ap_area("P03", "erro", m, ks[:2] + cs[:1], f"O polígono de {ch[1] if ch else 'área sem dados'} {'cobre' if no else 'deixa de fora'} {dec(m.area() / 1e4, 2)} ha que as linhas e os centroides {'não dão' if no else 'dão'} a ele")

    # ==================================================== linha da carta
    def _ch_linha_carta(self):
        """llp_limite_legal_l é o que a carta desenha: tem de repetir os delimitadores e as feições marcadas."""
        LL = self.B.get("LL", {})
        legal = [x for x in self.X if x["reg"] == "legal"]
        if not self.novo or "LL" not in self.B or not legal:
            return
        if not LL:
            x = max(legal, key=lambda x: comprimento(x["pts"]))
            self._ap("L01", "duvida", "l", x["pts"], x["fs"], "llp_limite_legal_l está vazia: faltam as linhas de limite que a carta desenha")
            return
        for x in legal:
            g = linha(x["pts"])
            perto = [(k, f) for k, f in LL.items() if f["g"].boundingBox().intersects(g.boundingBox().buffered(1))]
            falta = g.difference(une([f["g"].buffer(.5, 4) for _, f in perto])) if perto else g
            if falta.length() > max(3, .02 * g.length()):
                self._ap("L01", "erro", "l", max(partes_linha(falta.mergeLines() if falta.isMultipart() else falta), key=comprimento), x["fs"], f"Limite {self._nome_x(x)} sem a linha em llp_limite_legal_l ({dec(falta.length(), 0)} m)")
        for k, f in LL.items():
            m = [(f["g"].intersection(linha(x["pts"]).buffer(.5, 4)).length(), x) for x in legal if linha(x["pts"]).boundingBox().buffered(1).intersects(f["g"].boundingBox())]
            soma, L = sum(a for a, _ in m), f["g"].length()
            if soma < .97 * L and L - soma > 3:
                fora = f["g"].difference(une([linha(x["pts"]).buffer(.5, 4) for _, x in m])) if m else f["g"]
                self._ap("L02", "erro", "l", max(partes_linha(fora.mergeLines() if fora.isMultipart() else fora), key=comprimento), [k], f"llp_limite_legal_l sem delimitador nem feição marcada embaixo ({dec(L - soma, 0)} m)")
            if not m or soma < .5 * L:
                continue
            niv, em = collections.Counter(), collections.Counter()
            for a, x in m:
                niv[x["nivel"]] += a
                em[1 if x["em"] else 2] += a
            n, s = niv.most_common(1)[0][0], 1 if em[1] > .9 * L else 2  # o delimitador repetido em cima do rio não muda a resposta
            if inteiro(f["at"].get("tipo")) not in (n, 9999, None):
                self._ap("L03", "erro", "p", self._lugar_de(k), [k], f"tipo {inteiro(f['at'].get('tipo'))} em llp_limite_legal_l, mas o limite embaixo é {NIVEL[n]} ({n})", "tipo")
            if inteiro(f["at"].get("sobreposto")) in (1, 2) and inteiro(f["at"]["sobreposto"]) != s and (s == 1 or em[2] > .9 * soma):
                self._ap("L04", "erro", "p", self._lugar_de(k), [k], f"sobreposto deveria ser {'Sim: a linha corre sobre outra feição' if s == 1 else 'Não: a linha tem traçado próprio'}", "sobreposto")

    # ===================================================== área sem dados
    def _ch_sem_dados(self):
        sd = [f["g"] for f in self.faces["semdados", None] if f["cs"] and not f.get("aberta")]
        incerto = [f["g"] for f in self.faces["semdados", None] if f.get("aberta")] + self._ditas("semdados")
        S = une(sd) if sd else QgsGeometry()
        if sd:
            d = S.buffer(-2, 2)
            for z in FECHA_SD:
                for k, v in self.H[z].items():
                    c = linha(v["pts"]).intersection(d)
                    if c.length() > 20:
                        self._ap("S01", "duvida", "l", max(partes_linha(c), key=comprimento), [k], f"{NOME_HOSP[z].capitalize()} mapeada dentro da área sem dados ({dec(c.length(), 0)} m)")
        fora = [(k, f) for k, f in self.B.get("CL" if self.novo else "PA", {}).items() if (inteiro(f["at"].get("tipo")) == 1 or not self.novo) and simples(f["at"].get("nome")) != "brasil"]
        for k, f in fora:
            face = self._face_em(("legal", 1), f["p"]) if self.novo else None
            g = (None if not face or face.get("aberta") else face["g"]) if self.novo else f["g"].intersection(self._area())
            if g is None:
                continue
            falta = g.difference(S) if sd else g
            if any(x.intersection(falta).area() > .3 * falta.area() for x in incerto):
                continue
            if falta.area() > .5 * g.area() and falta.area() > self._v("exterior_min_m2"):
                self._ap_area("S02", "duvida", falta, [k], f"{f['at'].get('nome')}: {dec(falta.area() / 1e4)} ha fora do Brasil sem área sem dados. Se a carta não mapeia o lado de lá, falta delimitar")

    # ========================================================= atributos
    def _ch_atributos(self):
        ditos = set()
        for k, f in self.f.items():
            if k[:2] in self.B:
                if not self._atributos(f["cam"]):
                    continue
                erros = self._erros_de_atributo(f["cam"], f["at"])
                n = str(f["at"].get("nome") or "")
                if n[:1].islower() and not any(c == "nome" for c, _, _ in erros):  # a regra oficial não vê letra acentuada
                    erros.append(("nome", f"nome começa com minúscula: {n}", "erro"))
                for campo, texto, g in erros:
                    self._ap("A03" if g != "erro" else "A02" if "sem preencher" not in texto and "domínio" not in texto and "não cabe" not in texto else "A01", "erro" if g == "erro" else "duvida", "p", self._lugar_de(k), [k], f"{texto}", campo)
                if k[:2] in ("CE", "AE"):
                    n, t = inteiro(f["at"].get("tipo")), tipo_especial(f["at"].get("nome"))
                    if t and n not in (None, 9999) and t != n and str(t) in self._dom_tipo() and self._quem(k)[:2] not in ditos:  # um por território, não um por centroide
                        ditos.add(self._quem(k)[:2])
                        self._ap("A05", "duvida", "p", self._lugar_de(k), [k], f"O nome diz {self._dom_tipo()[str(t)]} e o tipo é {self._dom_tipo().get(str(n), n)}", "tipo")
        for z in HOSP if self.novo else ():
            for k, v in self.H[z].items():
                a, m = v["at"], lambda: ponto_em(v["pts"], comprimento(v["pts"]) / 2)[0]
                for campo, dom in (("limite_legal", {1, 2, 3, 4, 97}), ("limite_especial", {1, 2}), ("em_litigio", {1, 2})):
                    if campo in a and a[campo] is not None and inteiro(a[campo]) not in dom:
                        self._ap("A01", "erro", "p", m(), [k], f"{campo} = {a[campo]} não existe no domínio", campo)
                if inteiro(a.get("em_litigio")) == 1 and inteiro(a.get("limite_legal")) == 97:
                    self._ap("A02", "erro", "p", m(), [k], "em_litigio Sim numa feição que não é limite legal", "em_litigio")

    def _dom_tipo(self):
        return next(a for a in self._atributos("centroide_limite_especial_p") if a["nome"] == "tipo")["valores"]

    # ================================================= pontos de controle
    def _ch_pontos(self):
        t, vistos = self._tr(self.est["crs"], GEO), []
        for k, f in self.B.get("PC", {}).items():
            q, a = t.transform(QgsPointXY(*f["p"])), f["at"]
            for campo, v in (("latitude", q.y()), ("longitude", q.x())):
                n = graus(a.get(campo))
                if a.get(campo) not in (None, "", "9999") and n is None:
                    self._ap("K01", "erro", "p", f["p"], [k], f"{campo} ilegível: {a[campo]}", campo)
                elif n is not None and abs(n - v) * 111000 > 2.5:
                    self._ap("K01", "erro", "p", f["p"], [k], f"{campo} escrita ({a[campo]}) está a {dec(abs(n - v) * 111000, 0)} m do ponto", campo)
            for j, g in vistos:
                d = math.dist(f["p"], g["p"])
                if a.get("cod_ponto") and a["cod_ponto"] == g["at"].get("cod_ponto"):
                    self._ap("K02", "erro", "p", f["p"], [k, j], f"cod_ponto {a['cod_ponto']} repetido", "cod_ponto")
                elif d < 1:
                    self._ap("K02", "duvida", "p", f["p"], [k, j], "Dois pontos de controle no mesmo lugar")
            vistos.append((k, f))

    # ============================================================ fontes
    def _meus(self):
        """Territórios do banco, para comparar com as fontes: [dict(ch, ks, g, at, reg, nivel)]."""
        out = []
        for reg, n, cc in [("legal", n, "CL") for r, n in self.faces if r == "legal"] + [("especial", None, "CE")]:
            por = collections.defaultdict(list)
            for f in self.faces[reg, n]:
                for k in f["cs"]:
                    por[self._quem(k)].append((f["g"], k))
            out += [dict(ks=[k for _, k in l], g=une([g for g, _ in l]), at=self.B[cc][l[0][1]]["at"], reg=reg, nivel=n, tipo=ch[0]) for ch, l in por.items()]
        for s, n in (("PA", 1), ("UF", 2)) if not self.novo else ():
            for k, f in self.B.get(s, {}).items():
                a = dict(f["at"])
                if s == "UF":
                    i = inteiro(a.get("sigla"))
                    a["geocodigo_ibge"] = next((str(c) for c, (sg, _) in UF.items() if i and 1 <= i <= 27 and SIGLAS[i - 1] == sg), None)
                out.append(dict(ks=[k], g=f["g"], at=a, reg="legal", nivel=n, tipo=n))
        ja = {m["at"].get("nome") for m in out}
        for k, f in self.B.get("AE", {}).items():  # os que só têm polígono
            if f["at"].get("nome") not in ja:
                out.append(dict(ks=[k], g=f["g"], at=f["at"], reg="especial", nivel=None, tipo=inteiro(f["at"].get("tipo"))))
        return out

    def _ch_fontes(self):
        A, meus, LIM = self._area(), self._meus(), self._v("deslocado_mm") * self.escala / 1000
        br = [f["g"] for f in self.faces.get(("legal", 1), []) if any(simples(self._quem(k)[1]) == "brasil" for k in f["cs"])] if self.novo else [f["g"] for f in self.B.get("PA", {}).values() if simples(f["at"].get("nome")) == "brasil"]
        if any(f.get("aberta") for f in self.faces.get(("legal", 1), [])) or not br:  # o limite internacional não fecha: vale o polígono, se houver
            br = [f["g"] for f in self.B.get("AL", {}).values() if inteiro(f["at"].get("tipo")) == 1 and simples(f["at"].get("nome")) == "brasil"]
            if not br and any(inteiro(f["at"].get("tipo")) == 1 and simples(f["at"].get("nome")) != "brasil" for f in self.B.get("CL", {}).values()):
                br = [QgsGeometry.fromWkt(t["wkt"]) for t in self.est["fontes"] if t["reg"] == "legal"]
        br = une(br) if br else A
        por = collections.defaultdict(list)
        for t in sorted(self.est["fontes"], key=lambda t: t.get("ordem", 1)):  # a que manda mais fala primeiro
            por[t["fonte"], t["reg"], t.get("nivel"), t["classe"]].append(t)
        ditos, achados = set(), set()
        ruim = {z: une(self._ditas(z)) if self._ditas(z) else QgsGeometry() for z in ("legal", "especial")}
        for m in meus:
            m["aberto"] = any(f.get("aberta") and any(k in f["cs"] for k in m["ks"]) for fs in self.faces.values() for f in fs) or not ruim[m["reg"]].isEmpty() and ruim[m["reg"]].distance(m["g"]) < 1 or any(o is not m and o["reg"] == m["reg"] == "especial" and o["at"].get("nome") == m["at"].get("nome") for o in meus)
        falou = {}  # (feição, atributo) -> ordem da fonte que já disse o valor

        def fala(m, campo, t):
            """Só a fonte que manda mais aponta o atributo; a de ordem abaixo cala."""
            o = t.get("ordem", 1)
            return falou.setdefault((m["ks"][0], campo), o) == o
        for (fonte, reg, n, classe), ts in por.items():
            for t in ts:
                so_consulta = "" if t.get("ordem", 1) < 3 else " (fonte não oficial: só consulta, confira na oficial)"
                g = QgsGeometry.fromWkt(t["wkt"]).intersection(A).intersection(br)
                if g.area() < self._v("exterior_min_m2"):
                    continue
                if reg == "legal" and n == 3 and not self.novo:
                    continue
                viz = [m for m in meus if m["reg"] == reg and m["nivel"] == n]
                m = next((m for m in viz if t.get("geocodigo") and m["at"].get("geocodigo_ibge") == t["geocodigo"]), None) or next((m for m in viz if nucleo(m["at"].get("nome")) == nucleo(t["nome"])), None)
                pela_area = m is None
                if m is None:
                    m = max(viz, key=lambda m: m["g"].intersection(g).area() / max(1, une([m["g"], g]).area()), default=None)
                    if m is None or m["g"].intersection(g).area() < .6 * une([m["g"].intersection(A), g]).area() and not (reg == "especial" and m["tipo"] == t.get("tipo") and m["g"].intersection(g).area() > .7 * min(m["g"].intersection(A).area(), g.area())):
                        if not ruim[reg].isEmpty() and g.intersection(ruim[reg]).area() > .8 * g.area():
                            continue
                        if ("F01", nucleo(t["nome"])) not in ditos:
                            ditos.add(("F01", nucleo(t["nome"])))
                            self._ap_area("F01", "duvida", g, [], f"{t['nome']} está em {fonte} ({dec(g.area() / 1e4)} ha na área) e não no banco{so_consulta}")
                        continue
                achados |= {id(m)} | {id(o) for o in viz if nucleo(o["at"].get("nome")) == nucleo(m["at"].get("nome"))}
                p = self._lugar_de(m["ks"][0])
                if t["nome"] and fala(m, "nome", t) and (pela_area or simples(t["nome"]) != simples(m["at"].get("nome"))):
                    self._um(ditos, "F03", p, m, f"nome é {m['at'].get('nome')} no banco e {t['nome']} em {fonte}{so_consulta}", "nome")
                if reg == "especial" and t.get("tipo") and fala(m, "tipo", t) and m["tipo"] not in (t["tipo"], None):
                    self._um(ditos, "F04", p, m, f"tipo é {self._dom_tipo().get(str(m['tipo']), m['tipo'])} no banco e {self._dom_tipo().get(str(t['tipo']), t['tipo'])} em {fonte}", "tipo")
                if t.get("geocodigo") and reg == "legal" and n > 1 and fala(m, "geocodigo", t) and m["at"].get("geocodigo_ibge") != t["geocodigo"] and reg == "legal" and n > 1:
                    self._um(ditos, "F05", p, m, f"geocodigo_ibge é {m['at'].get('geocodigo_ibge')} no banco e {t['geocodigo']} em {fonte}", "geocodigo_ibge")
                if reg == "legal" and n == 3 and t.get("populacao") and t.get("geocodigo") == m["at"].get("geocodigo_ibge") and inteiro(m["at"].get("populacao")) != t["populacao"]:
                    self._um(ditos, "F07", p, m, f"populacao é {inteiro(m['at'].get('populacao')) or 'vazia'} no banco e {t['populacao']} em {t['populacao_fonte']}", "populacao")
                if not m["aberto"] and t.get("ordem", 1) < 3:  # traçado de fonte não oficial não acusa ninguém
                    self._deslocado(m, g, fonte, LIM, ditos)
        for fonte, classe in self.est["consultas"]:  # classe consultada e vazia também conta
            reg, n = ("legal", {"pais": 1, "uf": 2, "municipio": 3}[classe]) if classe in ("pais", "uf", "municipio") else ("especial", None)
            if fonte.startswith("ANA") and classe == "uc":
                continue  # a ANA não publica APA
            if fonte == "OpenStreetMap":
                continue  # não estar no OSM não quer dizer nada
            for m in meus:
                if m["reg"] != reg or m["nivel"] != n or id(m) in achados or simples(m["at"].get("nome")) == "brasil" or m["g"].area() < self._v("exterior_min_m2"):
                    continue
                if reg == "especial" and ((m["tipo"] == 2) != (classe == "ti") or classe == "especial"):
                    continue
                if reg == "legal" and n == 1:
                    continue
                self._um(ditos, "F02", self._lugar_de(m["ks"][0]), m, f"{m['at'].get('nome')} está no banco e não em {fonte}", None)

    def _um(self, ditos, cod, p, m, texto, campo):
        """Um apontamento por território e atributo, e não um por centroide."""
        if (cod, m["ks"][0]) in ditos:
            return
        ditos.add((cod, m["ks"][0]))
        self._ap(cod, "duvida", "p", p, m["ks"][:1], texto, campo)

    def _deslocado(self, m, g, fonte, lim, ditos):
        """Trechos do contorno do banco a mais de 5 mm da carta do contorno da fonte."""
        fora = self._moldura().buffer(.5, 4)
        a = une([linha(r) for p in partes_area(m["g"].intersection(self._area())) for r in p]).difference(fora)
        b = une([linha(r) for p in partes_area(g) for r in p]).difference(fora)
        if a.isEmpty() or b.isEmpty():
            return
        for p in partes_linha(a.mergeLines() if a.isMultipart() else a):
            L = comprimento(p)
            n = max(2, math.ceil(L / 40))
            d = [b.distance(ponto(ponto_em(p, L * i / n)[0])) for i in range(n + 1)]
            i = 0
            while i <= n:
                if d[i] <= lim:
                    i += 1
                    continue
                j = i
                while j < n and max(d[j + 1:j + 1 + max(1, round(300 * n / L))]) > lim:  # trechos a menos de 300 m um do outro são um só
                    j += 1
                if j > i:
                    q = corta(p, L * i / n, L * j / n)
                    c = ponto_em(q, comprimento(q) / 2)[0]
                    mar = une([linha(x["pts"]).buffer(1, 4) for x in self.X if x["em"] and linha(x["pts"]).boundingBox().intersects(linha(q).boundingBox())])
                    if max(d[i:j + 1]) <= 2 * lim and not mar.isEmpty() and linha(q).intersection(mar).length() > .9 * comprimento(q):
                        i = j + 1  # corre num rio ou via: foi ajustado à feição, e a fonte pública é que é grosseira
                        continue
                    ch = ("F06", round(c[0] / 200), round(c[1] / 200))
                    if comprimento(q) > 60 and ch not in ditos:
                        ditos.add(ch)
                        self._ap("F06", "duvida", "l", q, m["ks"][:1], f"Limite de {m['at'].get('nome')} a até {dec(max(d[i:j + 1]), 0)} m da linha de {fonte}, em {dec(comprimento(q) / 1000)} km")
                i = j + 1


def giro(a, b, q):
    """Quanto a direção muda (graus) ao passar da linha a para a linha b no ponto q. 0 é seguir reto."""
    def rumo(p):
        p = p if math.dist(p[0], q) < math.dist(p[-1], q) else p[::-1]
        z = ponto_em(p, min(50.0, comprimento(p)))[0]
        return math.atan2(z[1] - p[0][1], z[0] - p[0][0])
    d = abs(rumo(a) - rumo(b)) % (2 * math.pi)
    return abs(180 - math.degrees(min(d, 2 * math.pi - d)))


def comprimento_borda(g, xs):
    """Quanto das linhas corre no contorno da face."""
    b = une([linha(r) for p in partes_area(g) for r in p]).buffer(.3, 2)
    return sum(linha(x["pts"]).intersection(b).length() for x in xs)


def graus(v):
    """Latitude ou longitude escrita como texto, em graus decimais ou em graus, minutos e segundos."""
    s = str(v or "").strip().replace(",", ".")
    n = re.findall(r"\d+(?:\.\d+)?", s)
    if not n or len(n) > 3 or s == "9999":
        return None
    x = sum(float(a) / 60 ** i for i, a in enumerate(n))
    return -x if s.startswith("-") or re.search(r"[SWOswo]\s*$", s) else x
