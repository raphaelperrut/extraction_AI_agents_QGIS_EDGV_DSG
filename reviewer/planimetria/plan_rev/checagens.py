# -*- coding: utf-8 -*-
"""Checagens do revisor de planimetria. Cada uma só anota em self._novos; quem grava as flags é revisor.py."""
import collections
import math
import re
import unicodedata

import numpy as np

from . import geometria as G
from . import imagem as V
from .base import matriz
from .comum import ENERGIA, INFRA, MINERAL, NO_DA_REDE, OCUPACAO, ORDEM, dec, geom, meio
from .geometria import linha, poligono, ponto

PONTUAIS = {(ENERGIA, 1401), (ENERGIA, 1701), (INFRA, 1201), (INFRA, 1301)}


def _simples(s):
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _dobra(p, graus=30):
    """Vértice em que a linha volta quase por cima de si mesma, ou None."""
    for a, b, c in zip(p, p[1:], p[2:]):
        d = abs(math.remainder(math.atan2(a[1] - b[1], a[0] - b[0]) - math.atan2(c[1] - b[1], c[0] - b[0]), 2 * math.pi))
        if d < math.radians(graus):
            return list(b)


class Checagens:
    def _ap(self, cod, grav, x, desc, fs=(), campo=None, forma=None):
        """x: código da feição (usa a geometria dela), um ponto, ou uma lista de pontos com forma "l" ou "a"."""
        if isinstance(x, str):
            f = self.f[x]
            fs = fs or [x]
            x, forma = (list(meio(f["forma"], f["pts"])), "p") if campo and f["forma"] != "p" else (f["pts"][0], "p") if f["forma"] == "p" else (f["pts"], f["forma"])
        elif isinstance(x[0], (int, float)):
            forma = "p"
        self._novos.append(dict(cod=cod, grav=grav, tipo=forma, geom=list(x) if forma == "p" else [list(q) for q in x] + ([list(x[0])] if forma == "a" else []), fs=list(fs), campo=campo, desc=desc))

    def _nt(self, k):
        return self._nome_tipo(self.f[k]["classe"], self.f[k]["at"].get("tipo"))

    # ============================================================== regras
    def _ch_geometria(self):
        c = self._area().centroid().asPoint()
        for k in self.sem_geometria:
            self._ap("G01", "erro", (c.x(), c.y()), f"Feição {k} sem geometria: apagar ou refazer (a flag está no centro da área)", [k])
        tol, por = self.par["angulo_tolerancia_graus"]["valor"], collections.defaultdict(list)
        for k, x in self.f.items():
            por[x["uid"]].append(k)
            if x["partes"] > 1:
                self._ap("G03", "erro", k, f"Uma feição com {x['partes']} partes: separar, uma feição por elemento")
            if x["forma"] == "p":
                continue
            p = x["pts"]
            pares = list(zip(p, p[1:] + (p[:1] if x["forma"] == "a" else [])))
            if any(math.dist(a, b) < .01 for a, b in pares):
                self._ap("G06", "erro", k, "Vértice repetido" + (" no contorno" if x["forma"] == "a" else " na linha"))
                p = [a for a, b in pares if math.dist(a, b) >= .01] + (p[-1:] if x["forma"] == "l" else [])
            if x["forma"] == "l":
                if len(p) > 1 and not linha(p).isSimple():
                    self._ap("G07", "erro", k, "A linha se cruza ou volta sobre si mesma")
                elif x["classe"] == ENERGIA and (q := _dobra(p)):
                    self._ap("G07", "erro", q, "A linha dobra sobre si mesma: vértices fora de ordem", [k])
                continue
            if not x["g"].isGeosValid():
                self._ap("G02", "erro", k, "Contorno inválido: a linha se cruza")
                continue
            r = self._regra(x["classe"], x["at"].get("tipo")) or {}
            if r.get("reto") and len(p) == 4:
                d = G.desvio(self._na_camada(p, self._camada(self.est["camadas"][x["cam"]]).crs())[0])
                if d > tol:
                    self._ap("G04", "erro" if 1 < d < 12 else "conferir", k, f"Canto fora de 90 graus (diferença de {dec(d)}): refazer em esquadro, se a feição for retangular")
        for u, ks in por.items():
            for k in ks if not u else ks[1:]:
                self._ap("G05", "erro", list(meio(self.f[k]["forma"], self.f[k]["pts"])), "Campo id vazio" if not u else f"Campo id repetido com {ks[0]}", [k], campo="id")

    def _ch_regras(self):
        """Mínimos e regras espaciais, as mesmas que o executor usa, e vértice de linha de energia sem torre."""
        for c, g, t, ks in self._minimos(self.f):
            self._ap(c, g, ks[0], t, ks)
        for c, g, t, ks, p in self._espaciais(self.f):
            x = list(p) if p else ks[0]
            self._ap(c, g, x, t + (f" ({', '.join(ks)})" if len(ks) > 1 else ""), ks)
        nos = [x["g"] for x in self.f.values() if x["classe"] == ENERGIA and x["forma"] == "p" and x["at"].get("tipo") in NO_DA_REDE]
        nos += [x["g"].makeValid() for x in self.f.values() if x["classe"] == ENERGIA and x["forma"] == "a"]
        ind = G.indice(nos)
        for k, x in self.f.items():
            if x["classe"] == ENERGIA and x["forma"] == "l" and x["at"].get("tipo") == 303 and any(n.distance(x["g"]) < 1 for n in nos):
                for i, q in enumerate(x["pts"]):
                    g = ponto(q)
                    if 0 < i < len(x["pts"]) - 1 and linha([x["pts"][i - 1], x["pts"][i + 1]]).distance(g) < .5:  # vértice inserido num cruzamento, sem mudar o rumo: não é torre
                        continue
                    if self._dentro(q) and self._borda(q) > 5 and not any(nos[i].distance(g) < 30 for i in ind.intersects(g.boundingBox().buffered(30))):
                        self._ap("E04", "conferir", list(q), "Vértice da linha de transmissão sem torre", [k])

    def _ch_atributos(self):
        for k, x in self.f.items():
            for campo, texto, grau in self._erros_de_atributo(x["cam"], x["at"]):
                cod = "A03" if grau == "incomum" else "A01" if "sem preencher" in texto or "domínio" in texto else "A02"
                self._ap(cod, "erro" if grau == "erro" else "conferir", k, texto, campo=campo)

    # ============================================================== fontes
    def _da_fonte(self, s):
        """Partes da feição da fonte que deveriam estar no banco: [(forma, pontos)]. Vazia se a norma ou a escala a deixam de fora."""
        r, out = self._regra(s["classe"], s["tipo"]), []
        if not r or r.get("fora"):
            return out
        for p in self._recorta(s["forma"], s["pts"]):
            f, q, m = self._forma(s["classe"], s["tipo"], s["forma"], p)
            if not f or f == "p" and s["forma"] == "a" and s["tipo"] == 406 and s["classe"] == ENERGIA and m < self.par["solar_ponto_m2"]["valor"]:
                continue
            if f == "p" and r.get("ponto_na_area_edificada") == "so_com_nome" and not s["at"].get("nome") and self._na_edificada(ponto(q[0])):
                continue
            out.append((f, q))
        return out

    def _ch_fontes(self):
        """Presença, posição, tipo e nome contra as fontes, da maior para a menor prioridade. Fonte não é verdade: tudo é para conferir, e na posição quem manda é a imagem."""
        usados, com_fonte, dono = set(), set(), {}

        def vale(k, fonte):  # só a fonte de maior prioridade que fala da feição a questiona
            return dono.setdefault(k, ORDEM[self._origem(fonte)]) >= ORDEM[self._origem(fonte)]
        gs = {k: x["g"] if x["forma"] != "a" or x["g"].isGeosValid() else x["g"].makeValid() for k, x in self.f.items()}
        for s in sorted(self.est["fontes"], key=lambda s: ORDEM[self._origem(s["fonte"])]):
            cl, t, nome = s["classe"], s["tipo"], s["at"].get("nome")
            so_duvida = self._origem(s["fonte"]) == "nao_oficial"
            traz = f"Dúvida, olhar na imagem: {s['fonte']}, não oficial, traz" if so_duvida else f"{s['fonte']} traz"
            if not so_duvida:
                com_fonte.add((cl, t))
            rot = f"{self._nome_tipo(cl, t)}{', ' + nome if nome else ''}"
            for f, q in self._da_fonte(s):
                g = geom(f, q)
                raio = 40.0 if (cl, t) in PONTUAIS else 30.0
                perto = sorted((gs[k].distance(g), k) for k, x in self.f.items() if x["classe"] == cl and gs[k].boundingBox().intersects(g.boundingBox().buffered(raio)) and gs[k].distance(g) < raio)
                igual = [(d, k) for d, k in perto if self.f[k]["at"].get("tipo") == t]
                if f == "l":
                    linhas = [gs[k] for _, k in igual if self.f[k]["forma"] == "l"]
                    usados.update(k for _, k in igual)
                    falta = g.difference(G.une([h.buffer(12, 6) for h in linhas])) if linhas else g
                    if falta.length() > max(30, .1 * g.length()) and not any(self.f[k]["forma"] == "a" for _, k in igual):
                        for p in G.partes_linha(falta):
                            if G.comprimento(p) > 25:
                                outro = [k for _, k in perto if self.f[k]["forma"] == "l" and k not in {k for _, k in igual}]
                                if outro and not linhas:
                                    usados.add(outro[0])
                                    if so_duvida or not vale(outro[0], s["fonte"]):
                                        break
                                    self._ap("S02", "conferir", outro[0], f"tipo: está {self._nt(outro[0])}, e {s['fonte']} indica {self._nome_tipo(cl, t)}", campo="tipo")
                                    break
                                self._ap("S01", "conferir", p, f"{traz} {rot} aqui, e o banco não tem" + (" esse trecho ou o tem fora do lugar" if linhas else ""), forma="l")
                    continue
                if igual:
                    d, k = igual[0]
                    if nome:
                        k = next((j for _, j in igual if _simples(self.f[j]["at"].get("nome")) == _simples(nome)), k)
                    usados.update(j for e, j in igual if e < 3 or j == k)
                    if so_duvida or not vale(k, s["fonte"]):
                        continue
                    x = self.f[k]
                    if f == "a" and x["forma"] == "a":
                        i = gs[k].intersection(g).area() / gs[k].combine(g).area()
                        if i < .5:
                            self._ap("S05", "conferir", k, f"Contorno ou posição não bate com {s['fonte']}: {i * 100:.0f}% em comum. Vale o que a imagem mostra")
                    elif d > (4 if (cl, t) in PONTUAIS else 15):
                        self._ap("S05", "conferir", k, f"{self._nt(k)} a {d:.0f} m do lugar indicado por {s['fonte']}. Vale o que a imagem mostra")
                    if nome and _simples(x["at"].get("nome")) != _simples(nome):
                        self._ap("S03", "conferir", k, f"nome: está {x['at'].get('nome') or 'vazio'}, e {s['fonte']} traz {nome}", campo="nome")
                    continue
                outro = [k for d, k in perto if self.f[k]["forma"] != "l" and d < 5 and (cl, self.f[k]["at"].get("tipo")) not in PONTUAIS - {(cl, t)} or (cl, t) in PONTUAIS and self.f[k]["forma"] == "p" and d < 5]
                if outro:
                    usados.add(outro[0])
                    if so_duvida or not vale(outro[0], s["fonte"]):
                        continue
                    self._ap("S02", "conferir", outro[0], f"tipo: está {self._nt(outro[0])}, e {s['fonte']} indica {self._nome_tipo(cl, t)}", campo="tipo")
                else:
                    self._ap("S01", "conferir", q[0] if f == "p" else q, f"{traz} {rot} aqui, e o banco não tem", forma=f)
        for k, x in self.f.items():
            t = x["at"].get("tipo")
            r = self._regra(x["classe"], t) or {}
            if k not in usados and any(self._origem(n) != "nao_oficial" for n in self.est["fontes_lidas"]) and (r.get("so_fonte") or x["at"].get("nome") or (x["classe"], t) in com_fonte & PONTUAIS):
                self._ap("S04", "conferir", k, f"tipo: {self._nt(k)}{' (' + x['at']['nome'] + ')' if x['at'].get('nome') else ''} sem apoio em nenhuma fonte consultada; confirmar pela imagem", campo="tipo")

    # ============================================================== imagem
    def _ch_imagem(self):
        """Falta: o que a busca do executor acha com nota alta e o banco não tem. Presença: cor e textura por dentro do contorno. Posição: o contorno desenhado contra as bordas da imagem."""
        im, gs = self._camada(self.est["imagem"]), [x["g"].makeValid() if x["forma"] == "a" else x["g"] for x in self.f.values()]
        ind, agua, par = G.indice(gs), self._hidro(), self.par["proposta"]
        self._predios()
        self._eixos()
        livres = []
        for t, r in self._procura(("campo", "solar", "solo")):
            g = poligono([r["cantos"].tolist()])
            g = g if g.isGeosValid() else g.makeValid()
            c = g.centroid().asPoint()
            if not self._dentro((c.x(), c.y())) or any(gs[i].distance(g) < 3 for i in ind.intersects(g.boundingBox().buffered(3))) or not agua.isEmpty() and agua.intersection(g).area() > .3 * g.area():
                continue
            if t != "solo" and (self._sobre_eixo(g) or any(self._edif[i].intersection(g).area() > .2 * g.area() for i in self._iedif.intersects(g.boundingBox()))):
                continue
            livres.append((t, r, g))
        gasto = set()
        for k, x in self.f.items():
            tipo, alvo = x["at"].get("tipo") or 0, None
            if x["classe"] == ENERGIA and tipo == 406:
                alvo = "solar"
            elif x["classe"] == OCUPACAO and tipo // 100 == 2 and x["forma"] == "a":
                alvo = "campo"
            elif x["classe"] == MINERAL and tipo in (4, 5) and x["forma"] == "a":
                alvo = "solo"
            if not alvo or x["forma"] == "a" and not x["g"].isGeosValid():
                continue
            ruim = self._nao_parece(x, alvo, im)
            if ruim:
                viz = [i for i, (t, _, h) in enumerate(livres) if t == alvo and i not in gasto and h.distance(x["g"]) < 40]
                gasto.update(viz[:1])
                self._ap("I03" if viz else "I02", "conferir", k, f"{self._nt(k)}: {ruim}" + (". Há um sinal parecido, sem feição, ao lado" if viz else ""))
        u = self._edificada()
        for i, (t, r, g) in enumerate(livres):
            if i in gasto:
                continue
            a, p = g.area(), r["cantos"].tolist()
            if t == "solar" and (r["nota"] < par["solar_acusa"] or a < par["solar_acusa_m2"]) or t == "campo" and (r["nota"] < par["campo_acusa"] or a < 625 and self._na_edificada(g)) or t == "solo" and (a < 15625 or not u.isEmpty() and u.intersection(g).area() > .3 * a):
                continue
            nome = dict(campo="um campo ou quadra", solar="um conjunto de painéis solares", solo="solo escavado")[t]
            self._ap("I01", "conferir", p, f"Parece haver {nome} de uns {a:.0f} m² sem feição no banco", forma="a")

    def _nao_parece(self, x, alvo, im):
        """O que há de errado com a feição na imagem, ou None."""
        c, xs, ys = meio(x["forma"], x["pts"]), [p[0] for p in x["pts"]], [p[1] for p in x["pts"]]
        if x["forma"] == "a":
            c = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2)
        lado = min(1200.0, max(max(xs) - min(xs), max(ys) - min(ys)) + 100)
        n = int(min(900, lado / .5))
        gt = (c[0] - lado / 2, lado / n, 0, c[1] + lado / 2, 0, -lado / n)
        k = V.canais(matriz(self._render(c[0], c[1], lado, n, [im])))
        H = k["brilho"].shape
        solar = V.painel(k)
        if x["forma"] == "p":
            i, j = V._pixels(np.array([(c[0] + a, c[1] + b) for a in range(-14, 15, 2) for b in range(-14, 15, 2)], float), gt, H)
            f = float(solar[i, j].mean())
            return f"só {f * 100:.0f}% de painel em volta do ponto" if f < .25 else None
        g, b = x["g"], x["g"].boundingBox()
        m = max(1.0, math.sqrt(g.area() / 900))
        pts = [(b.xMinimum() + a * m, b.yMinimum() + o * m) for a in range(int(b.width() / m) + 1) for o in range(int(b.height() / m) + 1)]
        den = np.array([q for q in pts if g.contains(ponto(q))] or [c], float)
        i, j = V._pixels(den, gt, H)
        if alvo == "solar":
            f = float(solar[i, j].mean())
            if f < .3:
                return f"só {f * 100:.0f}% do contorno tem cara de painel"
        if alvo == "solo":
            f = float(((k["verde"] < .06) & (k["brilho"] > 95) & (k["vermelho"] > 4))[i, j].mean())
            if f < .4:
                return f"só {f * 100:.0f}% do contorno é solo exposto"
            return None
        if alvo == "campo":
            liso = float((k["textura"][i, j] < 14).mean())
            if liso < .55:
                return f"só {liso * 100:.0f}% do contorno é liso; há árvore, telhado ou outra coisa dentro"
        # posição: a nota do contorno no lugar contra a do mesmo contorno deslocado
        p = np.array(x["pts"] + x["pts"][:1], float)
        borda = np.vstack([p[a] + (p[a + 1] - p[a]) * np.linspace(0, 1, 30)[:, None] for a in range(len(p) - 1)])
        bom = V.dilata(k["borda"] > 5 * (gt[1] / .5) ** .5, 2)

        def nota(dx, dy):
            i, j = V._pixels(borda + (dx, dy), gt, H)
            a, o = V._pixels(den + (dx, dy), gt, H)
            return float(bom[i, j].mean()) + (float(solar[a, o].mean()) if alvo == "solar" else float((k["textura"][a, o] < 14).mean()) + 1.5 * min(1.0, float(abs(self._contraste(k, a, o, i, j)))) / 1)
        aqui = nota(0, 0)
        d, melhor = max(((nota(dx, dy), (dx, dy)) for dx in range(-32, 33, 4) for dy in range(-32, 33, 4)), key=lambda z: z[0])[::-1]
        longe = math.hypot(*d)
        if longe > 9 and melhor > aqui + .35:
            return f"parece deslocada uns {longe:.0f} m"
        return None

    @staticmethod
    def _contraste(k, a, o, i, j):
        """Diferença de cor entre o miolo e a borda, de 0 a 1."""
        return max(abs(k[n][a, o].mean() - k[n][i, j].mean()) / e for n, e in (("brilho", 60), ("vermelho", 40), ("azulado", 40)))
