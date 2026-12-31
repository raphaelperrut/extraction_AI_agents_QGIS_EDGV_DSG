# -*- coding: utf-8 -*-
"""Executor da verificação final: confere todas as camadas juntas, fecha a cobertura terrestre, corrige, insere os pontos cotados e roda as rotinas do DSGTools.

Tudo o que ele muda fica em edição nas camadas do projeto. Quem salva é o operador.
"""
import collections
import math
import re
import time
import uuid

from qgis.core import QgsFeature, QgsFeatureRequest, QgsGeometry, QgsPointXY, QgsProject, QgsWkbTypes
from qgis.PyQt.QtCore import QMetaType

from . import geometria as G
from .base import leia, limpo
from .comum import AGUA, CENTRO, COTADO, CURVA, DELIM, DRE, SEM, TSI, URB, VEG, dec, inteiro, r1
from .dsg import Dsg
from .geometria import linha, partes_area, partes_linha, ponto
from .regras import ORDEM, Regras, largura, so_area, valida

ORDEM_FIX = "GACKMRP"
CLASSE_COB = {VEG: "vegetação", URB: "área edificada", AGUA: "massa d'água", SEM: "área sem dados"}


class VerificacaoFinal(Dsg, Regras):
    """Uma área de trabalho, com todas as camadas do projeto. O estado fica na pasta."""

    def __init__(self, pasta, escala=None):
        self._abre(pasta, escala)
        for k in ("mantidos", "encaminhados"):
            self.est.setdefault(k, {})
        self.est.setdefault("passos", [])
        self.est.setdefault("feito", {})

    # ============================================================== preparo
    def definir(self, imagem=None, area=None, camadas=None, mdt=None, fator=1.0, teste=False):
        """Lê o projeto aberto e diz o que há nele.

        imagem: a ortoimagem ou o WMS que está no projeto. area: a moldura (padrão: aux_moldura_a ou moldura), outra camada, [xmin, ymin, xmax, ymax] em graus ou 'tela'.
        camadas: só se o nome no projeto for outro, {"cobter_vegetacao_a": "nome no projeto"}. mdt: o raster de onde saíram as curvas (fator=0.01 se está em centímetros), para conferir rios e pontos cotados. teste=True aceita imagem do Google; na produção, nunca.
        """
        t = time.time()
        moldura = area is None or isinstance(area, str) and "moldura" in area
        r = self._definir(imagem, area, camadas, teste)
        if "erro" in r:
            return r
        self.est["moldura"] = moldura
        if mdt:
            self.est["mdt"] = dict(camada=self._camada(mdt).id(), fator=float(fator))
        self.f = None
        self._ler()
        self.est.setdefault("km2", 0)
        self.est["km2"] = round(self._area().area() / 1e6, 2)
        i = self._inventario()
        self.est["inventario"] = i
        self._registra("definir", dict(imagem=self._camada(imagem).name() if imagem else None, km2=self.est["km2"], feicoes=i["feicoes"]))
        self._grava_estado()
        r.update(area_km2=self.est["km2"], modelo=f"{self.modelo['modelo']} {self.modelo['versao']}", **i)
        r["segundos"] = round(time.time() - t, 1)
        if self.est["revisao"]:
            r["flags_abertas"] = self.flags()["abertos"]
        return r

    def _pronto(self):
        if not self.est["camadas"]:
            raise ValueError("Chame definir() antes.")
        if self.f is None:
            self._ler()

    # ========================================================== conferência
    def _problemas(self, familias=None):
        """Lista nova de problemas, sem os que você decidiu manter ou encaminhar."""
        l = self._confere(familias)
        for x in l:
            x["sit"] = "mantido" if x["chave"] in self.est["mantidos"] else "encaminhado" if x["chave"] in self.est["encaminhados"] else "aberto"
        return l

    def verificar(self, familias=None):
        """Confere todas as camadas ao mesmo tempo. Devolve a contagem; problemas() traz a lista."""
        t = time.time()
        self._pronto()
        self._ler()
        l = self._problemas(familias)
        if not familias:
            self.est["lista"] = l
            self.est.setdefault("antes", self._conta(l))
        cob = self._cobertura()["buracos"]
        r = dict(self._conta(l), buracos=dict(n=len(cob), m2=round(sum(b["g"].area() for b in cob), 2)), segundos=round(time.time() - t, 1), area_km2=self.est["km2"])
        if not familias:
            self.est.setdefault("buracos_antes", r["buracos"])
            self.est["agora"] = r
        self._grava_estado()
        if getattr(self, "regras_puladas", None):
            r["regras_puladas"] = len(self.regras_puladas)
        return r

    @staticmethod
    def _conta(l):
        a = [x for x in l if x["sit"] == "aberto"]
        return dict(erros=sum(x["grav"] == "erro" for x in a), duvidas=sum(x["grav"] != "erro" for x in a), automaticos=sum(x["auto"] for x in a),
                    por_codigo=dict(sorted(collections.Counter(x["cod"] for x in a).items())))

    def _lista(self):
        if not self.est.get("lista"):
            self._pronto()
            self.verificar()
        return self.est["lista"]

    def problemas(self, cod=None, so_abertos=True, sem_auto=False, limite=40, pagina=1):
        """A lista da última verificar(). cod: começo do código ('C', 'K01'...)."""
        l = [x for x in self._lista() if (not cod or x["cod"].startswith(cod)) and (x["sit"] == "aberto" or not so_abertos) and not (sem_auto and x["auto"])]
        out = []
        for x in l[(pagina - 1) * limite: pagina * limite]:
            y = {k: x[k] for k in ("n", "cod", "grav", "desc", "centro") if x[k]}
            y["feicoes"] = x["fs"][:4]
            if x["dica"]:
                y["dica"] = x["dica"]
            y["corrigir"] = "sozinho" if x["auto"] else self._diz(x["fix"]) if x["fix"] else "precisa de decisão"
            if x["sit"] != "aberto":
                y["situacao"] = x["sit"]
            out.append(y)
        return dict(total=len(l), pagina=pagina, problemas=out)

    @staticmethod
    def _diz(f):
        op = f["op"]
        d = dict(apaga="apaga " + ", ".join(f.get("fs", [])[:4]), une=f"une em {f.get('fica')}", corta=f"corta {f.get('f')} por {f.get('por')}", cobre="cobre com o tipo de " + str(f.get("alvo") or f.get("centro")),
                 adota=f"{f.get('f')} recebe os atributos de {f.get('de')}", atributo=f"{f.get('campo')} = {f.get('valor')} em {f.get('f')}", leva=f"leva a ponta de {f.get('f')} até a linha", encosta=f"leva o contorno de {f.get('f')} até a linha", apara=f"apara {f.get('f')}",
                 divide="divide " + " e ".join(f.get("fs", [])) + " no encontro", inverte=f"inverte {f.get('f')}", recorta=f"recorta {f.get('f')} na moldura", tira_vertice=f"tira o vértice de {f.get('f')}")
        return "proposta: " + d.get(op, op)

    def _pega(self, ns):
        por = {x["n"]: x for x in self._lista()}
        ns = [ns] if isinstance(ns, int) else list(ns)
        return [por[n] for n in ns if n in por], [n for n in ns if n not in por]

    # =============================================================== olhar
    def ver(self, janela=None, centro=None, lado=None, px=1100, vetor=True, n=None):
        """Figura para você olhar: a área toda, uma janela de janelas(), um lugar (centro em UTM, lado em metros) ou um problema (n)."""
        self._pronto()
        if n is not None:
            l, falta = self._pega(n)
            if falta:
                return dict(erro=f"Problema desconhecido: {falta}")
            b = QgsGeometry.fromWkt(l[0]["wkt"]).boundingBox()
            centro, lado = l[0]["centro"], lado or min(3000, max(150, 1.6 * max(b.width(), b.height())))
        return self._ver([x for x in self._lista() if x["sit"] == "aberto"], janela, centro, lado, px, vetor)

    def ver_problemas(self, cod=None, pagina=1, colunas=2, linhas=3, px=330):
        """Folha com os problemas que pedem decisão: à esquerda com as camadas, à direita só a imagem."""
        self._pronto()
        l = [x for x in self._lista() if x["sit"] == "aberto" and not x["auto"] and (not cod or x["cod"].startswith(cod))]
        q = colunas * linhas
        aqui = l[(pagina - 1) * q: pagina * q]
        if not aqui:
            return dict(total=len(l), aviso="Nada nesta página.")
        return dict(arquivo=self._pranchas(aqui, f"problemas_{cod or 'todos'}_{pagina}", colunas, linhas, px), total=len(l), paginas=math.ceil(len(l) / q),
                    problemas=[dict(n=x["n"], cod=x["cod"], desc=x["desc"], dica=x["dica"], corrigir=self._diz(x["fix"]) if x["fix"] else "precisa de decisão") for x in aqui])

    # ============================================================== edição
    def _edita(self, cam):
        c = self._cam(cam)
        if c is None:
            raise ValueError(f"A camada {cam} não está no projeto.")
        if not c.isEditable() and not c.startEditing():
            raise ValueError(f"A camada {cam} não aceita edição.")
        self._mexeu.add(cam)
        return c

    def _comeca(self):
        """Marca onde estava a pilha de edição de cada camada, para desfazer()."""
        self._feito0 = dict(self.est["feito"])
        self._mexeu, self._marcas = set(), {n: c.undoStack().index() if (c := self._cam(n)).isEditable() else 0 for n in self.est["camadas"]}

    def _termina(self, acao, **dados):
        p = {n: self._marcas[n] for n in self._mexeu if self._cam(n).undoStack().index() != self._marcas[n]}
        if p:
            self.est["passos"].append(dict(acao=acao, camadas=p, feito=self._feito0))
            for n in p:
                self._cam(n).triggerRepaint()
        self._registra(acao, dados)
        self._ler(set(self._mexeu) if self._mexeu else None)
        self._grava_estado()

    def desfazer(self):
        """Volta a última ação que mexeu nas camadas."""
        if not self.est["passos"]:
            return dict(erro="Nada para desfazer.")
        p = self.est["passos"].pop()
        for n, i in p["camadas"].items():
            c = self._cam(n)
            if c is None or not c.isEditable() or c.undoStack().index() < i:
                return dict(erro=f"A camada {n} já foi salva ou saiu da edição: não dá para voltar.")
            c.undoStack().setIndex(i)
        self.f = None
        self._ler()
        self.est["lista"], self.est["feito"] = None, p["feito"]
        self._registra("desfazer", dict(de=p["acao"]))
        self._grava_estado()
        return dict(desfeito=p["acao"], restam=len(self.est["passos"]))

    def _para_camada(self, g, c, exato=False):
        """Geometria (UTM ou exata) no sistema e no tipo da camada."""
        g = QgsGeometry(g)
        de = self.est["exato"] if exato else self.est["crs"]
        if c.crs().authid() != de:
            g.transform(self._tr(de, c.crs()))
        t = int(c.geometryType().value)
        if t == 2:
            g = so_area(valida(g))
        elif t == 1 and g.type().value != 1:
            g = QgsGeometry.collectGeometry([linha(p) for p in partes_linha(g)])
        if QgsWkbTypes.isMultiType(c.wkbType()):
            g.convertToMultiType()
        elif g.isMultipart():
            p = g.asGeometryCollection()
            if len(p) != 1:
                raise ValueError(f"A geometria ficou com {len(p)} partes e a camada aceita uma.")
            g = p[0]
        return g

    def _poe_geom(self, k, g, exato=False):
        x = self.f[k]
        c = self._edita(x["cam"])
        g = self._para_camada(g, c, exato)
        if g.isEmpty():
            raise ValueError("A correção esvaziaria a feição.")
        c.changeGeometry(x["fid"], g)
        self._toca.add(k)

    def _poe_atrib(self, k, campo, valor):
        x = self.f[k]
        c = self._edita(x["cam"])
        i = c.fields().indexOf(campo)
        if i < 0:
            raise ValueError(f"{x['cam']} não tem o campo {campo}.")
        c.changeAttributeValue(x["fid"], i, valor)
        self._toca.add(k)

    def _apaga(self, ks):
        for k in ks:
            cam, fid = k.rsplit("/", 1)
            self._edita(cam).deleteFeature(int(fid))
            self._toca.add(k)

    def _cria(self, cam, g, at=None, exato=False):
        """Feição nova, com os atributos comuns de at e id próprio."""
        c = self._edita(cam)
        f = QgsFeature(c.fields())
        f.setGeometry(self._para_camada(g, c, exato))
        nomes = c.fields().names()
        for n, v in (at or {}).items():
            if n in nomes and n not in ("fid", "id"):
                f[n] = v
        if "id" in nomes and c.fields().field("id").type() == QMetaType.Type.QString:
            f["id"] = str(uuid.uuid4())
        if "geocodigo" in nomes and not (at or {}).get("geocodigo"):
            g = next((x["at"].get("geocodigo") for x in self._de(cam) if x["at"].get("geocodigo")), None)
            f["geocodigo"] = g
        for n, w in self.par["valor_inicial"]["valor"].items():
            if n in nomes and limpo(f[n]) is None:
                f[n] = w
        if cam in DELIM.values():  # limite_legal, em_litigio...: o valor que todos os limites da camada têm, se for um só
            for a in self.modelo["camadas"].get(cam, dict(atributos=[]))["atributos"]:
                if not a["nulo"] and a["nome"] in nomes and a["nome"] != "id" and limpo(f[a["nome"]]) is None:
                    vs = {x["at"].get(a["nome"]) for x in self._de(cam)} - {None}
                    if len(vs) == 1:
                        f[a["nome"]] = vs.pop()
        if not c.addFeature(f):
            raise ValueError(f"{cam} recusou a feição nova.")
        return f"{cam}/{f.id()}"

    def _exato_em(self, p, ks):
        """A coordenada exata de um ponto: a do vértice que já existe ali em uma das feições, senão a do próprio ponto."""
        q = self._para_exato(ponto(p)).asPoint()
        m = self._metro()
        for k in ks:
            if k in self.f and self.f[k]["t"] != "p":
                v = self.f[k]["e"].closestVertex(q)[0]
                if math.hypot((v.x() - q.x()) * m[0], (v.y() - q.y()) * m[1]) < 0.02:
                    return v
        return q

    def _metro(self):
        """Metros por unidade do sistema exato, em x e y."""
        if getattr(self, "_m", None) is None or self._m[0] != self.est["area"]:
            c = self._area_exata().centroid().asPoint()
            d = 1e-3 if self.est["exato"] == "EPSG:4674" or abs(c.x()) <= 180 else 100
            t = self._tr(self.est["exato"], self.est["crs"])
            o, a, b = t.transform(c), t.transform(QgsPointXY(c.x() + d, c.y())), t.transform(QgsPointXY(c.x(), c.y() + d))
            self._m = (self.est["area"], (math.hypot(a.x() - o.x(), a.y() - o.y()) / d, math.hypot(b.x() - o.x(), b.y() - o.y()) / d))
        return self._m[1]

    def _com_vertice(self, g, q):
        """A geometria (exata) com um vértice em q; devolve (geometria, índice da parte, posição) para linhas."""
        m = self._metro()
        partes = [[QgsPointXY(*p) for p in l] for l in partes_linha(g)]
        melhor = None
        for a, l in enumerate(partes):
            for i, (u, v) in enumerate(zip(l, l[1:])):
                ux, uy, vx, vy, qx, qy = u.x() * m[0], u.y() * m[1], v.x() * m[0], v.y() * m[1], q.x() * m[0], q.y() * m[1]
                d = (vx - ux) ** 2 + (vy - uy) ** 2
                t = max(0, min(1, ((qx - ux) * (vx - ux) + (qy - uy) * (vy - uy)) / d)) if d else 0
                r = math.hypot(ux + t * (vx - ux) - qx, uy + t * (vy - uy) - qy)
                if melhor is None or r < melhor[0]:
                    melhor = (r, a, i, t * math.sqrt(d), (1 - t) * math.sqrt(d))
        _, a, i, du, dv = melhor
        l = partes[a]
        if du < 0.02:
            l[i], pos = q, i
        elif dv < 0.02:
            l[i + 1], pos = q, i + 1
        else:
            l.insert(i + 1, q)
            pos = i + 1
        return partes, a, pos

    # ------------------------------------------------------------ operações
    def _op_apaga(self, f):
        self._apaga(f["fs"])

    def _op_valida(self, f):
        self._poe_geom(f["f"], self.f[f["f"]]["e"].makeValid(), True)

    def _op_duplicados(self, f):
        self._poe_geom(f["f"], self._sem_repetido(self.f[f["f"]]["e"]), True)

    def _sem_repetido(self, g):
        """A geometria sem vértices seguidos a menos de 1 mm. A ponta da linha e o fecho do anel não saem do lugar."""
        m, d = self._metro(), self.par["arredondamento_m"]["valor"]

        def tira(l):
            out = [l[0]]
            for p in l[1:]:
                if math.hypot((p[0] - out[-1][0]) * m[0], (p[1] - out[-1][1]) * m[1]) >= d:
                    out.append(p)
            if tuple(out[-1]) != tuple(l[-1]):
                out = out[:-1] + [l[-1]] if len(out) > 1 else out + [l[-1]]
            return out
        if g.type().value == 1:
            return QgsGeometry.fromMultiPolylineXY([[QgsPointXY(*p) for p in tira(l)] for l in partes_linha(g)])
        ps = [[b for b in (tira(a) for a in p) if len(b) > 3] for p in partes_area(g)]
        return QgsGeometry.collectGeometry([G.poligono(p) for p in ps if p])

    def _op_separa(self, f):
        x = self.f[f["f"]]
        ps = x["e"].asGeometryCollection()
        ps.sort(key=lambda g: -(g.area() or g.length()))
        self._poe_geom(x["k"], ps[0], True)
        for p in ps[1:]:
            self._cria(x["cam"], p, x["at"], True)

    def _op_novo_id(self, f):
        c = self._cam(self.f[f["f"]]["cam"])
        if c.fields().field("id").type() != QMetaType.Type.QString:
            raise ValueError("O campo id não é texto: o banco é que numera.")
        self._poe_atrib(f["f"], "id", str(uuid.uuid4()))

    def _op_recorta(self, f):
        x = self.f[f["f"]]
        self._poe_geom(x["k"], x["e"].intersection(self._area_exata()), True)

    def _op_tira_vertice(self, f):
        x = self.f[f["f"]]
        g = QgsGeometry(x["e"])
        q = self._para_exato(ponto(f["p"])).asPoint()
        g.deleteVertex(g.closestVertex(q)[1])
        self._poe_geom(x["k"], g, True)

    def _op_corta(self, f):
        a, b = self.f[f["f"]], self.f[f["por"]]
        g = so_area(valida(a["e"]).difference(valida(b["e"])))
        self._limpa_lascas(a["k"], g)
        self._toca.add(b["k"])

    def _limpa_lascas(self, k, g):
        """Grava o polígono sem as lascas que o corte deixou; as lascas viram buraco e o próximo passo as fecha."""
        ps = [G.poligono(p) for p in partes_area(g)]
        bons = [p for p in ps if largura(self._para_utm(p)) > 0.05]
        if not bons:
            return self._apaga([k])
        self._poe_geom(k, QgsGeometry.collectGeometry(bons), True)

    def _op_une(self, f):
        x = self.f[f["fica"]]
        self._poe_geom(x["k"], self._sem_micro(G.une([valida(self.f[k]["e"]) for k in [f["fica"]] + f["saem"]])), True)
        self._apaga(f["saem"])

    def _sem_micro(self, g):
        """Tira os furos de arredondamento que a união deixa."""
        ps = []
        for p in partes_area(g):
            ps.append(G.poligono([a for i, a in enumerate(p) if not i or self._para_utm(G.poligono([a])).area() > self.par["buraco_min_m2"]["valor"]]))
        return self._sem_repetido(QgsGeometry.collectGeometry(ps))

    def _buraco_exato(self, f):
        """O buraco de agora, no sistema exato, no lugar em que ele foi apontado."""
        if f.get("exato"):
            return QgsGeometry.fromWkt(f["exato"])
        g = QgsGeometry.fromWkt(f["wkt"])
        p = g.pointOnSurface()
        b = next((b for b in self._cobertura()["buracos"] if b["g"].contains(p)), None)
        if b is None:
            return QgsGeometry()
        if g.area() > b["g"].area() * 0.995:
            return QgsGeometry(b["e"])
        return so_area(b["e"].intersection(self._para_exato(g)))

    def _op_cobre(self, f):
        e = self._buraco_exato(f)
        if e.isEmpty():
            raise ValueError("Este buraco já não existe.")
        if f.get("centro"):
            return self._cria(VEG, e, self.f[f["centro"]]["at"], True)
        x = self.f[f["alvo"]]
        g = self._para_utm(e)
        junta = f.get("junta") or f.get("estica")
        if not junta:  # sem linha entre o buraco e o vizinho, ele só cresce; com via ou rio no meio, nasce outro polígono do mesmo tipo
            c = G.contorno(x["g"]).intersection(G.contorno(g).buffer(0.05, 2))
            ls = G.une([y["g"].buffer(0.1, 2) for y in self._perto(c, 1, *[n for n in self._fecham(VEG) if n.endswith("_l")])])
            junta = (c.difference(ls) if not ls.isEmpty() else c).length() > self.par["limite_sem_linha_m"]["valor"]
        if junta:
            self._poe_geom(x["k"], self._sem_micro(self._funde(x, e)), True)
        else:
            self._poe_poligono(e, x["at"])
            self._toca.add(x["k"])

    def _funde(self, x, e):
        """Polígono mais o buraco, numa parte só. Se por arredondamento os dois não chegam a encostar, o buraco cresce um décimo de milímetro."""
        a = valida(x["e"])
        u = G.une([a, e])
        if len(partes_area(u)) > len(partes_area(a)):
            m = math.sqrt(a.area() / x["g"].area())  # um metro no sistema exato
            for d in (1e-4, 1e-3):
                w = G.une([a, e.buffer(d * m, 1)])
                if len(partes_area(w)) <= len(partes_area(a)):
                    return w
            raise ValueError("O buraco não encosta na feição escolhida.")
        return u

    def _poe_poligono(self, e, at):
        k = self._cria(VEG, e, at, True)
        if CENTRO[VEG] in self.est["camadas"]:
            self._cria(CENTRO[VEG], ponto(G.dentro(self._para_utm(e))), dict(dict(sujeito_inundacao=2), **at))
        return k

    def _op_cria(self, f):
        g = QgsGeometry.fromWkt(f["wkt"])
        at = self.f[f["de"]]["at"] if f.get("de") else f.get("at", {})
        if g.type().value == 1:  # as pontas do limite vão até a linha que está ao lado
            at = {k: v for k, v in at.items() if k in ("geocodigo",)}
            p = partes_linha(g)[0]
            fim = []
            cs = tuple(n for n in self.est["camadas"] if n in self.par["redes"]["valor"] or n.startswith(("delimitador", "infra_barragem_l", "cobter")))
            for q in (p[0], p[-1]):
                d, r = min(((y["g"] if y["t"] == "l" else G.contorno(y["g"])).distance(ponto(q)), y["k"]) for y in self._perto(ponto(q), 0.1, *cs) or [dict(g=ponto((0, 0)), t="l", k="")]) if self._perto(ponto(q), 0.1, *cs) else (9, None)
                if r and d < 0.1:
                    y = self.f[r]
                    n = (y["g"] if y["t"] == "l" else G.contorno(y["g"])).nearestPoint(ponto(q)).asPoint()
                    fim.append(self._exato_em((n.x(), n.y()), [r]))
                else:
                    fim.append(self._para_exato(ponto(q)).asPoint())
            dono = self.f[f["de"]] if f.get("de") else None
            meio = [self._exato_em(q, [dono["k"]]) if dono else self._para_exato(ponto(q)).asPoint() for q in p[1:-1]]
            return self._cria(f["cam"], QgsGeometry.fromPolylineXY([fim[0]] + meio + [fim[1]]), at, True)
        if f["cam"] == CENTRO[VEG]:
            at = dict(dict(sujeito_inundacao=2), **at)
        return self._cria(f["cam"], g, at)

    def _op_encosta(self, f):
        """Leva o contorno do polígono até a linha que corre ao lado: soma ou tira a fresta entre os dois."""
        x, d = self.f[f["f"]], self.par["fresta_m"]["valor"]
        soma, tira = [], []
        for w in f.get("todos") or [f["wkt"]]:
            g = QgsGeometry.fromWkt(w)
            perto = g.buffer(d * 1.2, 4)
            ls = [(y["g"] if y["t"] == "l" else G.contorno(y["g"])).intersection(perto) for y in self._perto(g, d, *self._fecham(x["cam"])) if y["k"] != x["k"]]
            u = G.une([h for h in ls if not h.isEmpty()])
            p = partes_linha(g)[0]
            for i in (0, -1):  # um traço de centímetros liga cada ponta do pedaço à linha: sem ele a fresta não fecha
                q = u.nearestPoint(ponto(p[i])).asPoint()
                r = math.dist(p[i], (q.x(), q.y()))
                if 0 < r <= d:  # passa 1 cm da linha, porque o ponto calculado sobre ela nunca cai exato nela
                    q = tuple(a + (b - a) * (r + 0.01) / r for a, b in zip(p[i], (q.x(), q.y())))
                    p = [q] + p if i == 0 else p + [q]
            for q in QgsGeometry.polygonize([linha(l) for l in partes_linha(G.une([u, linha(p)]))]).asGeometryCollection():
                if largura(q) < d:
                    (tira if x["g"].contains(q.pointOnSurface()) else soma).append(self._para_exato(q))
        if not soma and not tira:
            raise ValueError("Não há fresta que se feche entre o contorno e a linha.")
        e = valida(x["e"])
        if soma:
            e = G.une([e] + soma)
        if tira:
            e = e.difference(G.une(tira))
        self._limpa_lascas(x["k"], self._sem_micro(so_area(e)))

    def _op_atributo(self, f):
        self._poe_atrib(f["f"], f["campo"], f["valor"])

    def _op_adota(self, f):
        a, b = self.f[f["f"]], self.f[f["de"]]
        dif = self._compara(a, b)
        for n in dif:
            self._poe_atrib(a["k"], n, b["at"][n])
        for c in self._de(CENTRO[a["cam"]]) if a["cam"] in CENTRO else ():
            if a["g"].contains(c["g"]):
                for n in dif:
                    if n in c["at"]:
                        self._poe_atrib(c["k"], n, b["at"][n])

    def _op_tsi(self, f):
        x = self.f[f["f"]]
        ts = [y for y in self._perto(x["g"], 1, TSI) if y["g"].buffer(0.1, 2).intersects(x["g"])]
        g = valida(x["e"])
        for y in self._perto(x["g"], 0, AGUA):
            g = so_area(g.difference(valida(y["e"])))
        if ts:
            self._poe_geom(ts[0]["k"], self._sem_micro(G.une([g] + [valida(y["e"]) for y in ts])), True)
            self._apaga([y["k"] for y in ts[1:]])
        else:
            self._cria(TSI, g, dict(geocodigo=x["at"].get("geocodigo"), visivel=1, observacao="brejo ou pântano da vegetação"), True)
        self._toca.add(x["k"])

    def _op_leva(self, f):
        x = self.f[f["f"]]
        q = self._exato_em(f["p"], [f["em"]] if f.get("em") else [])
        ps = [[QgsPointXY(*p) for p in l] for l in partes_linha(x["e"])]
        l = ps[0] if f["ponta"] == 0 else ps[-1]
        l[f["ponta"]] = q
        self._poe_geom(x["k"], QgsGeometry.fromMultiPolylineXY(ps), True)
        y = self.f.get(f.get("em"))
        if y and y["t"] == "l":  # o vértice do encontro entra também na outra linha, na mesma coordenada
            ps, _, _ = self._com_vertice(y["e"], q)
            self._poe_geom(y["k"], QgsGeometry.fromMultiPolylineXY(ps), True)

    def _op_apara(self, f):
        x = self.f[f["f"]]
        q = self._exato_em(f["p"], [f["f"]])
        ps, a, i = self._com_vertice(x["e"], q)
        ps[a] = ps[a][i:] if f["ponta"] == 0 else ps[a][:i + 1]
        self._poe_geom(x["k"], QgsGeometry.fromMultiPolylineXY(ps), True)

    def _divide(self, k, pontos):
        """Divide uma linha em vários nós de uma vez: a maior parte fica com o id."""
        x = self.f[k]
        g = x["e"]
        ps = [[QgsPointXY(*p) for p in l] for l in partes_linha(g)]
        nos = []
        for p, ks in pontos:
            q = self._exato_em(p, [z for z in ks if z != k] + [k])
            ps, _, _ = self._com_vertice(QgsGeometry.fromMultiPolylineXY(ps), q)
            nos.append((q.x(), q.y()))
        out = []
        for l in ps:
            a = [l[0]]
            for i, p in enumerate(l[1:], 1):
                a.append(p)
                if (p.x(), p.y()) in nos and i < len(l) - 1:
                    out.append(a)
                    a = [p]
            out.append(a)
        gs = [QgsGeometry.fromPolylineXY(a) for a in out if len(a) > 1]
        gs = [g for g in gs if self._para_utm(g).length() > 0.02]
        gs.sort(key=lambda g: -g.length())
        self._poe_geom(k, gs[0], True)
        for g in gs[1:]:
            self._cria(x["cam"], g, x["at"], True)

    def _op_divide(self, f):
        for k in f["fs"]:
            self._divide(k, [(f["p"], f["fs"] + f.get("com", []))])

    def _op_emenda(self, f):
        a, b = self.f[f["a"]], self.f[f["b"]]
        pa, pb = partes_linha(a["e"])[0], partes_linha(b["e"])[0]
        d = lambda p, q: math.dist(p, q)
        i, j = min(((i, j) for i in (0, -1) for j in (0, -1)), key=lambda t: d(pa[t[0]], pb[t[1]]))
        if a["cam"] == DRE and i == j:
            raise ValueError("Os sentidos são contrários.")
        if a["cam"] != DRE and i == j == 0:
            pa = pa[::-1]
            i = -1
        if i == -1:
            q = pb if j == 0 else pb[::-1]
            p = pa + q[1:]
        else:
            q = pb if j == -1 else pb[::-1]
            p = q[:-1] + pa
        self._poe_geom(a["k"], linha(p), True)
        self._apaga([b["k"]])

    def _op_inverte(self, f):
        x = self.f[f["f"]]
        self._poe_geom(x["k"], QgsGeometry.fromMultiPolylineXY([[QgsPointXY(*q) for q in p[::-1]] for p in partes_linha(x["e"])]), True)

    def _aplica(self, l):
        """Aplica uma lista de problemas com proposta. Cada feição entra numa correção por passada."""
        feito, falhou = collections.Counter(), []
        self._toca = set()
        nos, ks_no = collections.defaultdict(list), {}
        for x in l:
            if x["fix"]["op"] == "divide":
                for k in x["fix"]["fs"]:
                    nos[k].append((x["fix"]["p"], x["fs"]))
                    ks_no.setdefault(k, []).append(x)
        enc = collections.defaultdict(list)
        for x in l:
            if x["fix"]["op"] == "encosta":
                enc[x["fix"]["f"]].append(x["fix"]["wkt"])
        for x in sorted((x for x in l if x["fix"]["op"] != "divide"), key=lambda x: ORDEM_FIX.index(x["cod"][0])):
            f = dict(x["fix"], todos=enc[x["fix"]["f"]]) if x["fix"]["op"] == "encosta" else x["fix"]  # os pedaços do mesmo polígono vão juntos
            ks = {k for k in list(x["fs"]) + [f.get(c) for c in ("f", "por", "fica", "alvo", "centro", "de", "em", "a", "b")] + f.get("fs", []) + f.get("saem", []) if k}
            if x["cod"] == "C01":
                ks = {k for k in (f.get("alvo"), f.get("centro")) if k}
            if f["op"] == "cria":
                ks = set()
            if ks & self._toca or any(k not in self.f and k not in self.vazias for k in ks):
                continue
            try:
                getattr(self, "_op_" + f["op"])(f)
                feito[x["cod"]] += 1
            except ValueError as e:
                falhou.append(dict(n=x["n"], cod=x["cod"], erro=str(e)))
        vistos = set()
        for k, ps in nos.items():
            if k in self._toca or k not in self.f:
                continue
            self._divide(k, ps)
            for x in ks_no[k]:
                if x["n"] not in vistos:
                    vistos.add(x["n"])
                    feito[x["cod"]] += 1
        return feito, falhou

    # ============================================================= correção
    def corrigir(self, ns=None, motivo=None, passadas=12):
        """Sem ns: faz as correções que não dependem de olhar, e confere de novo até não sobrar nenhuma.
        Com ns: aplica a proposta destes problemas. Os que não são automáticos pedem que você tenha olhado: motivo diz o que viu."""
        self._pronto()
        t = time.time()
        if ns is not None:
            l, falta = self._pega(ns)
            sem = [dict(n=x["n"], desc=x["desc"], dica=x["dica"]) for x in l if not x["fix"]]
            if not motivo and any(not x["auto"] for x in l if x["fix"]):
                return dict(erro="Diga em motivo o que você viu na imagem ou na fonte.")
            l = [x for x in l if x["fix"]]
            self._comeca()
            feito, falhou = self._aplica(l)
            self._soma(feito)
            self._termina("corrigir", ns=[x["n"] for x in l], motivo=motivo)
            v = self.verificar()
            return dict(corrigidos=dict(feito), nao_deu=falhou, sem_proposta=sem, desconhecidos=falta, agora=v)
        self._ler()
        l, tot, falhou = self._problemas(), collections.Counter(), []
        self.est.setdefault("antes", self._conta(l))
        b = self._cobertura()["buracos"]
        self.est.setdefault("buracos_antes", dict(n=len(b), m2=round(sum(x["g"].area() for x in b), 2)))
        self._comeca()
        volta, antes = 0, None
        for volta in range(1, passadas + 1):
            autos = [x for x in l if x["auto"] and x["sit"] == "aberto"]
            chaves = {x["chave"] for x in autos}
            if not autos or chaves == antes:
                break
            antes = chaves
            feito, falhou = self._aplica(autos)
            if not feito:
                break
            tot += feito
            self._ler(set(self._mexeu))
            l = self._problemas()
        self._soma(tot)
        self._termina("corrigir", automaticos=dict(tot), passadas=volta)
        v = self.verificar()
        return dict(corrigidos=dict(tot), nao_deu=falhou, passadas=volta, segundos=round(time.time() - t, 1), agora=v)

    def _soma(self, c):
        for k, n in c.items():
            self.est["feito"][k] = self.est["feito"].get(k, 0) + n

    def preencher(self, n, tipo, motivo, campos=None):
        """Cobre um buraco (C01) com vegetação do tipo que você viu na imagem: cria o polígono e o centroide."""
        self._pronto()
        l, falta = self._pega(n)
        if falta or l[0]["cod"] != "C01":
            return dict(erro="n tem de ser um buraco (C01) da última verificar().")
        dom = self.tipos()
        if tipo not in dom:
            return dict(erro=f"Tipo {tipo} não existe.", tipos=dom)
        if not motivo:
            return dict(erro="Diga em motivo o que você viu na imagem ou na fonte.")
        self._comeca()
        self._toca = set()
        e = self._buraco_exato(dict(wkt=l[0]["wkt"]))
        if e.isEmpty():
            return dict(erro="Este buraco já não existe. Chame verificar().")
        k = self._poe_poligono(e, dict(campos or {}, tipo=tipo))
        self._soma({"C01": 1})
        self._termina("preencher", n=n, tipo=tipo, motivo=motivo)
        return dict(criado=k, tipo=dom[tipo], aviso="Se o vizinho é de outro tipo, corrigir() põe o delimitador entre os dois.", agora=self.verificar())

    def prevalece(self, n, feicao, motivo):
        """Num buraco (C01), estica a feição até cobri-lo. Numa sobreposição (C02), corta a outra e deixa esta inteira."""
        self._pronto()
        l, falta = self._pega(n)
        if falta or l[0]["cod"] not in ("C01", "C02") or feicao not in self.f:
            return dict(erro="n tem de ser um buraco (C01) ou uma sobreposição (C02), e a feição tem de existir (camada/fid).")
        if not motivo:
            return dict(erro="Diga em motivo o que você viu na imagem ou na fonte.")
        x = l[0]
        self._comeca()
        self._toca = set()
        try:
            if x["cod"] == "C01":
                self._op_cobre(dict(wkt=x["wkt"], alvo=feicao, estica=True))
            else:
                outra = [k for k in x["fs"] if k != feicao]
                if len(outra) != 1:
                    return dict(erro=f"A feição tem de ser uma destas: {x['fs']}")
                self._op_corta(dict(f=outra[0], por=feicao))
        except ValueError as e:
            return dict(erro=str(e))
        self._soma({x["cod"]: 1})
        self._termina("prevalece", n=n, feicao=feicao, motivo=motivo)
        return self.verificar()

    def atributo(self, feicoes, campo, valor, motivo):
        """Muda um atributo. O valor tem de existir na lista da EDGV; motivo diz a fonte."""
        self._pronto()
        fs = [feicoes] if isinstance(feicoes, str) else list(feicoes)
        falta = [k for k in fs if k not in self.f]
        if falta or not motivo:
            return dict(erro=f"Feições desconhecidas: {falta}" if falta else "Diga em motivo de onde vem o valor.")
        for k in fs:
            d = self._dominio(self.f[k]["cam"], campo)
            if d and valor is not None and inteiro(valor) not in d:
                return dict(erro=f"{campo} não aceita {valor}.", aceita=d)
        self._comeca()
        self._toca = set()
        try:
            for k in fs:
                self._poe_atrib(k, campo, valor)
        except ValueError as e:
            return dict(erro=str(e))
        self._termina("atributo", feicoes=fs, campo=campo, valor=valor, motivo=motivo)
        return self.verificar()

    def excluir(self, feicoes, motivo):
        """Apaga feições, com motivo."""
        self._pronto()
        fs = [feicoes] if isinstance(feicoes, str) else list(feicoes)
        falta = [k for k in fs if k not in self.f and k not in self.vazias]
        if falta or not motivo:
            return dict(erro=f"Feições desconhecidas: {falta}" if falta else "Diga o motivo.")
        self._comeca()
        self._toca = set()
        self._apaga(fs)
        self._termina("excluir", feicoes=fs, motivo=motivo)
        return self.verificar()

    def desenhar(self, camada, pontos, motivo, vista=None, atributos=None):
        """Desenha uma feição pela imagem: um delimitador que falta, um limite, um ponto. pontos em pixels da vista ou em UTM. As pontas da linha grudam no que estiver a menos de 5 m."""
        self._pronto()
        c = self._cam(camada)
        if c is None or not motivo:
            return dict(erro="Camada fora do projeto." if c is None else "Diga em motivo o que você viu na imagem.")
        for a, v in (atributos or {}).items():
            d = self._dominio(camada, a)
            if d and v is not None and inteiro(v) not in d:
                return dict(erro=f"{a} não aceita {v}.", aceita=d)
        ps = [self._coord(p, vista) for p in pontos]
        t = int(c.geometryType().value)
        if t == 1:
            cs = tuple(n for n in self.est["camadas"] if n in self.par["redes"]["valor"] or n in self.par["fecha"]["valor"][VEG])
            for i in (0, -1):
                l = [(y["g"] if y["t"] == "l" else G.contorno(y["g"])) for y in self._perto(ponto(ps[i]), self.minimo("quase_toca_mm"), *cs)] + [self._borda_g]
                h = min(l, key=lambda g: g.distance(ponto(ps[i])))
                if h.distance(ponto(ps[i])) <= self.minimo("quase_toca_mm"):
                    q = h.nearestPoint(ponto(ps[i])).asPoint()
                    ps[i] = (q.x(), q.y())
            g = linha(ps)
        else:
            g = ponto(ps[0]) if t == 0 else G.poligono([ps + [ps[0]]])
        self._comeca()
        self._toca = set()
        k = self._cria(camada, g, atributos)
        self._termina("desenhar", camada=camada, motivo=motivo)
        return dict(criado=k, agora=self.verificar())

    def manter(self, ns, motivo):
        """O problema fica como está, com a razão no relatório: a imagem ou a fonte mostra que a feição está certa."""
        return self._marca_sit("mantidos", ns, motivo)

    def encaminhar(self, ns, motivo, agente=None):
        """O problema precisa do agente da subfase (ponte, nome, trecho a extrair). Vai listado no relatório."""
        return self._marca_sit("encaminhados", ns, motivo, agente)

    def _marca_sit(self, onde, ns, motivo, agente=None):
        if not motivo:
            return dict(erro="Diga o motivo.")
        l, falta = self._pega(ns)
        for x in l:
            cam = x["fs"][0].split("/")[0] if x["fs"] else ""
            a = agente or ("intersecao" if x["cod"] == "K10" else self.par["agentes"].get(cam, "planimetria"))
            self.est[onde][x["chave"]] = dict(cod=x["cod"], desc=x["desc"], centro=x["centro"], motivo=motivo, **(dict(agente=a) if onde == "encaminhados" else {}))
            x["sit"] = onde[:-1]
        self._registra(onde, dict(ns=[x["n"] for x in l], motivo=motivo))
        self._grava_estado()
        return dict(feito=len(l), desconhecidos=falta, abertos=self._conta(self.est["lista"]))

    # ============================================================== flags
    def flags(self):
        """Modo corretor: os apontamentos do revisor ainda abertos, com o lugar e a feição mais próxima."""
        out = []
        for s, i in self.est["revisao"].items():
            c = QgsProject.instance().mapLayer(i)
            if c is None:
                continue
            t = self._tr(c.crs(), self.est["crs"])
            for x in c.getFeatures():
                if limpo(x["corrigido"]) in (1, True) or not x.hasGeometry():
                    continue
                g = QgsGeometry(x.geometry())
                g.transform(t)
                if not g.intersects(self._area().buffer(2, 4)):
                    continue
                q = self._ponto_de(g, s)
                m = re.findall(r"\b([a-z]+(?:_[a-z]+)*_[pla]/\d+)", str(limpo(x["observacao"]) or ""))
                out.append(dict(camada=c.name(), fid=x.id(), descricao=limpo(x["descricao"]), observacao=limpo(x["observacao"]), centro=r1(q), feicoes=[k for k in m if self.f and k in self.f]))
        return dict(abertos=len(out), flags=out)

    def fechar_flag(self, camada, fid, justificativa):
        """Marca o apontamento como corrigido e escreve o que foi feito. Fica em edição."""
        c = self._camada(camada)
        if not c.isEditable():
            c.startEditing()
        i = c.fields().indexOf("corrigido")
        c.changeAttributeValue(fid, i, True if c.fields()[i].type() == QMetaType.Type.Bool else 1)
        return dict(fechado=c.changeAttributeValue(fid, c.fields().indexOf("justificativa"), justificativa[:255]))

    # ================================================================ fim
    def finalizar(self, salvar=False):
        """Fecha o trabalho: correções automáticas, as duas rotinas do DSGTools, conferência de novo e relatorio.md.

        salvar=True grava as camadas no banco; só quando o operador pedir."""
        self._pronto()
        r, sobra = {}, None
        for _ in range(3):  # o vértice inserido pode mudar a cobertura em milímetros: confere, corrige e roda de novo
            self.corrigir()
            d = self.conferir_dsgtools()
            if "erro" in d:
                r["dsgtools"] = d["erro"]
                break
            r["dsgtools"] = d
            v = self.verificar()
            n = sum(d["depois"].values())
            if not v["automaticos"] and (not n or n == sobra):
                break
            sobra = n
        v = self.verificar()
        r["agora"] = v
        por = self.janelas()["por_ver"]
        pend = []
        if v["buracos"]["n"]:
            pend.append(f"{v['buracos']['n']} buracos na cobertura")
        if v["erros"]:
            pend.append(f"{v['erros']} erros abertos")
        if v["duvidas"]:
            pend.append(f"{v['duvidas']} dúvidas sem decisão")
        if por:
            pend.append(f"{por} janelas sem olhar")
        dv = sum(1 for n in self.est["camadas"] if self._cam(n).fields().indexOf("observacao") >= 0 for f in self._cam(n).getFeatures(QgsFeatureRequest().setFilterExpression("\"observacao\" like '%duvida: %'")))
        if dv:
            pend.append(f"{dv} feições ainda com \"duvida: ...\" em observacao: resolva e limpe com atributo(feicao, \"observacao\", None, motivo)")
        if self._de(CURVA) and not self._de(COTADO):
            pend.append("pontos cotados não inseridos")
        if "erro" in (r["dsgtools"] if isinstance(r["dsgtools"], dict) else dict(erro=1)):
            pend.append("rotinas finais do DSGTools não rodaram")
        r["pendencias"] = pend
        r["relatorio"] = self.relatorio()["arquivo"]
        if salvar:
            r["salvas"], r["nao_salvas"] = [], []
            for n in self.est["camadas"]:
                c = self._cam(n)
                if c.isEditable():
                    (r["salvas"] if c.commitChanges() else r["nao_salvas"]).append(n if not c.commitErrors() or not c.isEditable() else f"{n}: {c.commitErrors()[-1]}")
            self.est["passos"], self.est["lista"] = [], None
            self.f = None
            self._ler()
            self._registra("salvar", dict(camadas=r["salvas"]))
            self._grava_estado()
        return r

    def situacao(self):
        """Em que pé está o trabalho."""
        self._pronto()
        j = self.janelas()
        ed = [n for n in self.est["camadas"] if self._cam(n).isEditable()]
        return dict(area_km2=self.est["km2"], feicoes=len(self.f), agora=self.est.get("agora"), em_edicao=ed, janelas=j["total"], janelas_por_ver=j["por_ver"], mantidos=len(self.est["mantidos"]), encaminhados=len(self.est["encaminhados"]),
                    pontos_cotados=len(self._de(COTADO)), dsgtools=self.est.get("dsgtools"), acoes=len(self.est["registro"]))

    def cobertura(self):
        """Área em hectares de cada classe da cobertura, e o que falta para fechar."""
        self._pronto()
        a = self._area()
        r = {CLASSE_COB[c]: round(sum(self._para_utm(so_area(valida(x["e"]).intersection(self._area_exata()))).area() for x in self._de(c)) / 1e4, 2) for c in ORDEM if c in self.est["camadas"]}
        b = self._cobertura()["buracos"]
        return dict(area_ha=round(a.area() / 1e4, 2), hectares=r, soma_ha=round(sum(r.values()), 2), buracos=len(b), buracos_m2=round(sum(x["g"].area() for x in b), 2))

    def relatorio(self):
        """relatorio.md na pasta de trabalho."""
        from . import __version__
        self._pronto()
        if not self.est.get("lista"):
            self.verificar()
        l, e = self.est["lista"], self.est
        ab = [x for x in l if x["sit"] == "aberto"]
        cob = self.cobertura()
        t = ["# Verificação final", ""]
        if e.get("teste"):
            t += ["**TESTE: imagem do Google Satellite. Não serve para produção.**", ""]
        im = self._imagem()
        t += [f"Agente executor de verificação final, versão {__version__}. {self.modelo['modelo']} {self.modelo['versao']}, 1:{self.escala}. Área: {dec(e['km2'], 2)} km². Imagem: {im.name() if im else 'nenhuma'}.", "",
              "## Cobertura terrestre", "", "| Classe | Hectares |", "|---|---|"] + [f"| {k} | {dec(v, 2)} |" for k, v in cob["hectares"].items()]
        ba = e.get("buracos_antes", {})
        t += [f"| Área de trabalho | {dec(cob['area_ha'], 2)} |", "", f"Buracos antes: {ba.get('n', '?')} ({dec(ba.get('m2', 0), 2)} m²). Buracos agora: {cob['buracos']} ({dec(cob['buracos_m2'], 2)} m²).", ""]
        c0, c1 = e.get("antes", {}).get("por_codigo", {}), collections.Counter(x["cod"] for x in ab)
        t += ["## O que foi conferido", "", "| Código | Regra | Antes | Correções feitas | Abertos |", "|---|---|---|---|---|"]
        for c in sorted(set(c0) | set(c1) | set(e["feito"])):
            t.append(f"| {c} | {CODIGOS.get(c, '')} | {c0.get(c, 0)} | {e['feito'].get(c, 0)} | {c1.get(c, 0)} |")
        t += ["", "Uma correção pode criar outra (dividir uma via, por exemplo), por isso as colunas não precisam bater.", ""]
        p = e.get("cotados")
        t += ["## Pontos cotados", ""]
        if p:
            t += [f"Rotina do DSGTools: {p['rotina']}. MDT: {p['mdt']}, fator {p['fator']}. Diferença mediana entre o MDT e as curvas: {dec(p['mdt_curvas_m'])} m.",
                  f"Criados pela rotina: {p['criados']}. Descartados na conferência: {p['descartados']}. Inseridos: {p['inseridos']}.", ""]
        else:
            t += [f"A rotina não rodou nesta área. Pontos cotados existentes: {len(self._de(COTADO))}.", ""]
        d = e.get("dsgtools")
        t += ["## Conferência final com o DSGTools", ""]
        if d and "erro" not in d:
            t += ["| Rotina | Antes | Depois |", "|---|---|---|", f"| Geometrias inválidas | {d['antes']['geometrias_invalidas']} | {d['depois']['geometrias_invalidas']} |",
                  f"| Vértices não compartilhados, cruzamentos | {d['antes']['vertices_intersecoes']} | {d['depois']['vertices_intersecoes']} |", f"| Vértices não compartilhados, bordas | {d['antes']['vertices_segmentos']} | {d['depois']['vertices_segmentos']} |", ""]
        else:
            t += ["**A conferência não foi feita.** " + (d or {}).get("erro", "Chame finalizar()."), ""]
        for tit, k in (("Mantidos, com o motivo", "mantidos"), ("Para o agente da subfase", "encaminhados")):
            if e[k]:
                t += [f"## {tit}", ""] + [f"- {x['cod']} em {x['centro']}: {x['desc']}. " + (f"Agente: {x['agente']}. " if "agente" in x else "") + f"Motivo: {x['motivo']}" for x in e[k].values()] + [""]
        t += ["## Abertos", ""] + ([f"- {x['n']}. {x['cod']} ({'erro' if x['grav'] == 'erro' else 'dúvida'}) em {x['centro']}: {x['desc']}" for x in ab] or ["Nenhum."]) + [""]
        i = self._inventario()
        t += ["## Camadas", "", "| Camada | Feições na área |", "|---|---|"] + [f"| {k} | {v} |" for k, v in sorted(collections.Counter(x["cam"] for x in self.f.values()).items())]
        t += ["", f"Vazias nesta área: {', '.join(i['vazias']) or 'nenhuma'}.", "", f"Fora do projeto: {', '.join(i['ausentes']) or 'nenhuma'}.", ""]
        if getattr(self, "regras_puladas", None):
            t += [f"Regras oficiais que não puderam ser avaliadas: {len(self.regras_puladas)}.", ""] + [f"- {x}" for x in sorted(set(self.regras_puladas))[:20]] + [""]
        j = self.janelas()
        t += ["## Janelas", "", f"Olhadas: {j['total'] - j['por_ver']} de {j['total']}."] + [f"- {k}: {v}" for k, v in e["vistas"].items() if v != "conferida"]
        t += ["", "## O que foi feito", ""] + [f"- {x['hora'][11:]} {x['acao']}: " + ", ".join(f"{k}={v}" for k, v in x.items() if k not in ("hora", "acao") and v is not None)[:400] for x in e["registro"]]
        with open(self._arq("relatorio.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(t) + "\n")
        return dict(arquivo=self._arq("relatorio.md"))


CODIGOS = leia("codigos.json")
