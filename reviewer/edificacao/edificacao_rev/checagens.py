# -*- coding: utf-8 -*-
"""Checagens do revisor de edificação. Cada uma só anota em self._novos; quem grava as flags é revisor.py."""
import collections
import math

from . import geometria as G
from .comum import QUADRO, RANK, _simples, dec
from .geometria import poligono, ponto


class Checagens:
    def _ap(self, cod, grav, x, desc, fs=(), campo=None):
        """x: código da feição (usa o ponto ou o contorno dela), um ponto ou um contorno."""
        if isinstance(x, str):
            f = self.f[x]
            fs = fs or [x]
            x = f["pts"][0] if f["forma"] == "p" or campo else f["pts"]
        t = "p" if isinstance(x[0], (int, float)) else "a"
        self._novos.append(dict(cod=cod, grav=grav, tipo=t, geom=list(x) if t == "p" else [list(q) for q in x] + [list(x[0])], fs=list(fs), campo=campo, desc=desc))

    # ============================================================== regras
    def _ch_geometria(self):
        c = self._area().centroid().asPoint()
        for k in self.sem_geometria:
            self._ap("G01", "erro", (c.x(), c.y()), f"Feição {k} sem geometria: apagar ou refazer (a flag está no centro da área)", [k])
        minimo, tol = self.minimo("area_min_mm2"), self.par["angulo_tolerancia_graus"]["valor"]
        por = collections.defaultdict(list)
        for k, x in self.f.items():
            por[x["uid"]].append(k)
            if x["partes"] > 1 or x["furos"]:
                self._ap("G03", "erro", k, f"Feição com {x['partes']} partes e {x['furos']} furo(s): uma feição por edificação, sem furo")
            if x["forma"] == "p":
                continue
            if not x["g"].isGeosValid():
                self._ap("G02", "erro", k, "Contorno inválido: a linha se cruza")
                continue
            p = x["pts"]
            if any(math.dist(a, b) < .01 for a, b in zip(p, p[1:] + p[:1])):
                self._ap("G06", "erro", k, "Vértice repetido no contorno")
                p = [a for a, b in zip(p, p[1:] + p[:1]) if math.dist(a, b) >= .01]
            d = self._desvio(p, self._camada(self.est["camadas"][x["cam"]]).crs())
            if d > tol:
                self._ap("G04", "erro" if d > 1 else "conferir", k, f"Canto fora de 90 graus (diferença de {dec(d)}): refazer em esquadro, se o prédio for reto")
            a = x["g"].area()
            if a < minimo * .98:
                self._ap("M01", "erro", k, f"Polígono com {a:.0f} m², menor que o mínimo de {minimo:.0f} m²: deve ser ponto")
        for u, ks in por.items():
            for k in ks if not u else ks[1:]:
                self._ap("G05", "erro", self.f[k]["pts"][0], "Campo id vazio" if not u else f"Campo id repetido com {ks[0]}", [k], campo="id")

    def _ch_topologia(self):
        ks = list(self.f)
        gs = [self.f[k]["g"] for k in ks]
        ind, agua, rep = G.indice(gs), self._hidro(), self.par["repetida_m"]["valor"]
        for i, k in enumerate(ks):
            x, g = self.f[k], gs[i]
            if x["dentro"] and x["classe"] == "E" and x["at"].get("tipo") == 0 and self.par["dentro_da_area_edificada"]["valor"] != "todas":
                self._ap("L01", "erro", k, "Edificação genérica dentro da área edificada: identificar com fonte ou excluir")
            if not agua.isEmpty() and agua.intersects(g) and x["at"].get("tipo") != 3:
                self._ap("T04", "erro", k, "Edificação dentro de massa d'água")
            if x["forma"] == "a" and g.isGeosValid() and (l := self._sobre_eixo(g)):
                self._ap("T03", "erro", k, f"Edificação em cima de {dict(R='via', F='ferrovia', H='drenagem')[l]}")
            if x["forma"] == "p" and (d := self._perto_do_eixo(g)):
                self._ap("T03", "conferir", k, f"Ponto a {dec(d[1])} m do eixo de {dict(R='via', F='ferrovia', H='drenagem')[d[0]]}")
            for j in ind.intersects(g.boundingBox().buffered(rep)):
                if j <= i:
                    continue
                y, h = self.f[ks[j]], gs[j]
                if x["forma"] == y["forma"] == "a":
                    s = g.makeValid().intersection(h.makeValid()).area()
                    if s > .5:
                        igual = s > .9 * min(g.area(), h.area())
                        self._ap("T01", "erro", k, f"{'Repetida com' if igual else 'Sobreposta a'} {ks[j]}, {s:.0f} m² em comum", [k, ks[j]])
                elif x["forma"] != y["forma"]:
                    if g.intersects(h):
                        q = x if x["forma"] == "p" else y
                        self._ap("T02", "erro", q["pts"][0], f"Ponto dentro do polígono de outra edificação ({k} e {ks[j]}): o mesmo prédio duas vezes", [k, ks[j]])
                elif (d := g.distance(h)) < rep:
                    self._ap("T02", "erro", x["pts"][0], f"Dois pontos a {dec(d)} m ({k} e {ks[j]}): o mesmo prédio duas vezes", [k, ks[j]])

    def _perto_do_eixo(self, g):
        self._eixos()
        for i in self._ivias.intersects(g.boundingBox().buffered(2)):
            if (d := self._vias[i][1].distance(g)) < 2:
                return self._vias[i][0], d

    def _ch_atributos(self):
        for k, x in self.f.items():
            for campo, texto, grau in self._erros_de_atributo(x["cam"], x["at"]):
                cod = "A03" if grau == "incomum" else "A01" if "sem preencher" in texto or "domínio" in texto else "A02"
                self._ap(cod, "erro" if grau == "erro" else "conferir", k, texto, campo=campo)

    # ============================================================== fontes
    def _ch_fontes(self):
        """Tipo e nome contra as fontes, da mais forte para a mais fraca: oficial, carta antiga, não oficial. Tudo é para conferir.

        O que uma fonte mais forte já apoia não é posto em dúvida por outra mais fraca.
        """
        raio, usados, certo = self.par["fonte_perto_m"]["valor"], set(), set()
        com_tipo = [k for k, x in self.f.items() if x["at"].get("tipo") not in (0, None, 9999) or x["at"].get("nome")]
        for s in sorted(self.est["fontes"], key=lambda s: RANK.get(s.get("origem"), 4)):
            p, dono = ponto(s["p"]), f"{self._nome_tipo(s['classe'], s['tipo'])}{', ' + s['nome'] if s['nome'] else ''}"
            so_duvida = " (fonte não oficial: é só dúvida, olhar a imagem)" if s.get("origem") == "nao_oficial" else ""
            r = raio + (math.sqrt(s["m2"]) / 2 if s["m2"] else 0)  # fonte mapeada pelo terreno: o prédio pode estar longe do centro
            perto = sorted((self.f[k]["g"].distance(p), k) for k in com_tipo if self.f[k]["g"].distance(p) < r)
            tipo = [k for _, k in perto if self.f[k]["at"].get("tipo") == s["tipo"] and self.f[k]["classe"] == s["classe"]]
            nome = [k for _, k in perto if s["nome"] and _simples(self.f[k]["at"].get("nome")) == _simples(s["nome"])]
            if nome:
                k = nome[0]
                usados.add(k)
                certo.add((k, "nome"))
                if k in tipo or s["tipo"] is None:
                    certo.add((k, "tipo"))
                elif (k, "tipo") not in certo:
                    x = self.f[k]
                    self._ap("F02", "conferir", k, f"tipo: está {self._nome_tipo(x['classe'], x['at'].get('tipo'))}, e a fonte {s['fonte']} indica {self._nome_tipo(s['classe'], s['tipo'])}{so_duvida}", campo="tipo")
                    certo.add((k, "tipo"))  # a mais forte já perguntou
            elif tipo:
                k = tipo[0]
                usados.add(k)
                certo.add((k, "tipo"))
                if s["nome"] and (k, "nome") not in certo:
                    self._ap("F03", "conferir", k, f"nome: está {self.f[k]['at'].get('nome') or 'vazio'}, e a fonte {s['fonte']} traz {s['nome']}{so_duvida}", campo="nome")
                    certo.add((k, "nome"))
            else:
                self._ap("F01", "conferir", s["p"], f"A fonte {s['fonte']} indica {dono} aqui, e não há edificação com esse tipo por perto{so_duvida}")
        for k in com_tipo:
            if k not in usados and self.f[k]["classe"] == "E" and self.est["fontes_lidas"]:
                x = self.f[k]
                self._ap("F04", "conferir", k, f"tipo: {self._nome_tipo(x['classe'], x['at'].get('tipo'))}{' (' + x['at']['nome'] + ')' if x['at'].get('nome') else ''} sem apoio em nenhuma fonte consultada; confirmar pela imagem", campo="tipo")
        self._ch_copia()

    def _ch_copia(self):
        """Geometria igual à do OpenStreetMap ou ao ponto de uma fonte: foi copiada, e não desenhada na imagem."""
        for k, x in self.f.items():
            if x["forma"] == "p":
                s = next((s for s in self.est["fontes"] if math.dist(s["p"], x["pts"][0]) < .3), None)
                if s:
                    self._ap("F05", "conferir", k, f"Ponto igual ao da fonte {s['fonte']}: a posição tem de vir da imagem")
            else:
                for c in getattr(self, "_osm_contornos", []):
                    g = poligono([c])
                    if g.boundingBox().intersects(x["g"].boundingBox()) and x["g"].hausdorffDistance(g) < .5:
                        self._ap("F05", "conferir", k, "Contorno igual ao do OpenStreetMap: a licença não permite copiar; redesenhar pela imagem")
                        break

    # ============================================================== imagem
    def _ch_imagem(self):
        """Mesma busca de telhados do extrator, com nota mais baixa para defender uma feição e mais alta para acusar falta."""
        b, fora = self._area().boundingBox(), self._area()
        if not self._edificada().isEmpty():
            fora = fora.difference(self._edificada())
        onde = []
        cs = [x["g"].centroid().asPoint() for x in self.f.values()]
        for j in range(math.ceil(b.height() / QUADRO)):
            for i in range(math.ceil(b.width() / QUADRO)):
                c = (b.xMinimum() + (i + .5) * QUADRO, b.yMinimum() + (j + .5) * QUADRO)
                q = poligono([[(c[0] + u * QUADRO / 2, c[1] + v * QUADRO / 2) for u, v in ((-1, -1), (1, -1), (1, 1), (-1, 1))]])
                if q.intersects(fora) or any(max(abs(p.x() - c[0]), abs(p.y() - c[1])) <= QUADRO / 2 for p in cs):
                    onde.append(c)
        ts = self._telhados(True, onde, self.par["nota_defesa"]["valor"])
        gt, gf, ks = [t["g"] for t in ts], [x["g"] for x in self.f.values()], list(self.f)
        it, minimo, donos = G.indice(gt), self.minimo("area_min_mm2"), collections.defaultdict(list)
        sobra = []
        for k in ks:
            x, g = self.f[k], self.f[k]["g"]
            if x["forma"] == "a" and not g.isGeosValid():
                g = g.makeValid()
            toca = [i for i in it.intersects(g.boundingBox().buffered(2)) if gt[i].distance(g) < (2 if x["forma"] == "p" else .01)]
            for i in toca:
                donos[i].append(k)
            if x["forma"] == "p":
                if not toca:
                    sobra.append(k)
                elif (m := max(gt[i].area() for i in toca)) > minimo * 1.15 and all(gt[i].area() > minimo * 1.15 for i in toca):
                    self._ap("I04", "conferir", k, f"Ponto em telhado de uns {m:.0f} m²: a partir de {minimo:.0f} m² deve ser polígono")
            else:
                u = G.une([gt[i] for i in toca]) if toca else None
                comum = u.intersection(g).area() if u else 0
                if comum < .25 * g.area() and not (u and comum > .8 * u.area()):  # telhado inteiro dentro de contorno grande demais: é tamanho, não posição
                    sobra.append(k)
                elif (q := comum / u.combine(g).area()) < self.par["contorno_igual"]["valor"]:
                    self._ap("I05", "conferir", k, f"Contorno não acompanha o telhado: só {q * 100:.0f}% em comum")
        livres = [i for i in range(len(ts)) if i not in donos]
        il = G.indice([gt[i] for i in livres])
        gasto = set()
        for k in sobra:
            g = self.f[k]["g"]
            alvo = min((gt[livres[j]].distance(g), livres[j]) for j in v) if (v := il.intersects(g.boundingBox().buffered(self.par["deslocada_m"]["valor"]))) else None
            if alvo and alvo[0] < self.par["deslocada_m"]["valor"] and ts[alvo[1]]["nota"] >= self.par["nota_min"]["valor"]:
                gasto.add(alvo[1])
                self._ap("I03", "conferir", k, f"Parece fora do lugar: há um telhado sem edificação a {alvo[0]:.0f} m")
            else:
                self._ap("I02", "conferir", k, "Não aparece telhado aqui")
        motor = fora
        for i in livres:
            t = ts[i]
            c = t["cantos"].mean(0)
            if i not in gasto and t["nota"] >= self.par["nota_acusa"]["valor"] and motor.contains(ponto(c)) and not any(gf[j].distance(gt[i]) < 2 for j in range(len(gf)) if gf[j].boundingBox().buffered(3).intersects(gt[i].boundingBox())):
                a = gt[i].area()
                self._ap("I01", "conferir", [list(q) for q in t["cantos"].tolist()] if a >= minimo else list(c), f"Telhado de uns {a:.0f} m² sem edificação, fora da área edificada")
