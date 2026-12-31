# -*- coding: utf-8 -*-
"""Do trabalho para o banco: o que cada camada recebe, validação, gravação, conferência, modo corretor e relatório."""
import collections
import datetime
import hashlib
import json
import math
import re
import uuid

from qgis.core import NULL, QgsFeature, QgsGeometry, QgsPointXY, QgsProject
from qgis.PyQt.QtCore import QMetaType

from .base import GEO, TESTE, limpo
from .comum import FECHA_SD, HOSP, NIVEL, NOME_HOSP, NOME_ORIGEM, SIGLAS, UF, dec, inteiro, r1
from .geometria import comprimento, linha, na_face, onde, partes_area, partes_linha, poligono, ponto, ponto_em, une
from .malha import Malha
from .rotinas import ancora

VAZIO = dict(limite_legal=97, limite_especial=2, em_litigio=2)     # feição que não leva limite nenhum
# valor inicial do que só serve à edição da carta
INICIAL = dict(visivel=1, justificativa_txt=2, exibir_rotulo_aproximado=1, texto_edicao=None)
DONOS = ("nome", "tipo", "geometria_aproximada", "sigla", "geocodigo_ibge", "cod_iso", "codigo_uf", "populacao", "em_litigio", "sobreposto")  # atributos que o agente mantém ao regravar


class Gravacao:
    # ============================================================= produto
    def _tipo_de(self, t):
        return t["nivel"] if t["reg"] == "legal" else t.get("tipo")

    def _linhas_de(self, reg, nivel=None, tipo=None):
        """Linhas que fecham as faces de cada construção, como no motor da DSG."""
        P = self.est["P"].values()
        if reg == "legal":
            return [p["pts"] for p in P if p["reg"] == "legal" and p["nivel"] <= nivel]
        if reg == "especial":
            return [p["pts"] for p in P if p["reg"] in ("legal", "especial")]
        return [p["pts"] for p in P if p["reg"] == "semdados"] + [v["pts"] for x in FECHA_SD for v in self.H[x].values()]

    def _faces_de(self, t):
        ch = (t["reg"], t.get("nivel"))
        if ch not in self._fs:
            self._fs[ch] = self._faces(self._linhas_de(*ch))
        return self._fs[ch]

    def _at_t(self, t, cam):
        """Atributos do território para uma camada."""
        a = dict(nome=t["nome"], geometria_aproximada=t["aprox"])
        if t["reg"] == "especial":
            a["tipo"] = t["tipo"]
        elif t["reg"] == "legal":
            sig = UF[t["uf"]][0] if t.get("uf") else None
            a.update(tipo=t["nivel"], sigla=t.get("iso") if t["nivel"] == 1 else sig if t["nivel"] == 2 else None, geocodigo_ibge=t.get("geocodigo"), cod_iso=(t.get("iso") or "BRA") if t["nivel"] == 1 else "BRA",
                     codigo_uf=str(t["uf"]) if t.get("uf") else None, populacao=t.get("populacao"))
            if cam == self._n("uf"):
                a["sigla"] = SIGLAS.index(sig) + 1 if sig else 9999
        nomes = {x["nome"] for x in self._atributos(cam)}
        return {n: v for n, v in a.items() if n in nomes}

    def _produto(self):
        """O que vai para cada camada: dict(itens=[dict(cam, g, at, t)], marcas=[dict(x, pts, at)], avisos=[...])."""
        ch = hashlib.sha1(json.dumps([self.est[k] for k in ("T", "P", "C", "modelo", "area")], sort_keys=True, default=str).encode()).hexdigest()
        if getattr(self, "_prod", None) and self._prod[0] == ch and self.H is not None:
            return self._prod[1]
        self._prepara()
        self._fs = {}
        E, itens, marcas, av = self.est, [], [], []
        T = {k: t for k, t in E["T"].items() if t["sit"] == "aceita"}
        N, tem = self._n, self.modelo["camadas"]
        # 1: territórios -> faces, centroides e polígonos
        donos = collections.defaultdict(list)
        for k, t in T.items():
            if t.get("direta") and T.get(t["direta"]):
                fs = self._faces(t.get("anel") or [])
                g = une([f for f in fs if f.intersection(self._g(t)).area() > .5 * f.area()])
                if t.get("de") == "banco":
                    g = self._g(t)
                if not g.isEmpty():
                    itens.append(dict(cam=N("area_especial"), g=g, at=self._at_t(t, N("area_especial")), t=k))
                    av.append(dict(t=k, aviso=f"{t['nome']} sobrepõe {T[t['direta']]['nome']}, do mesmo tipo: vai só como polígono em {N('area_especial')}, sem delimitador nem centroide"))
                continue
            gt, minhas = self._g(t), []
            bb = gt.boundingBox()
            for i, f in enumerate(self._faces_de(t)):
                if f.boundingBox().intersects(bb) and f.intersection(gt).area() > .5 * f.area():
                    minhas.append(f)
                    donos[t["reg"], self._tipo_de(t), i].append(k)
            if not minhas:
                av.append(dict(t=k, grave=True, aviso=f"{t['nome'] or 'área sem dados'} ({k}) ficou sem face: falta traçado que a feche"))
                continue
            a0, a1 = gt.intersection(self._area()).area(), sum(f.area() for f in minhas)
            if t["reg"] == "especial" and abs(a1 - a0) > max(.1 * a0, 2 * self._v("sobreposicao_mesmo_tipo_m2")) and t.get("de") != "banco":
                av.append(dict(t=k, aviso=f"{t['nome']} ({k}) mudou de {dec(a0 / 1e4)} para {dec(a1 / 1e4)} ha com o ajuste: olhe o traçado"))
            cc = N({"legal": "centroide_legal", "especial": "centroide_especial", "semdados": "centroide_sem_dados"}[t["reg"]])
            if cc in tem:
                for f in minhas:
                    if f.area() < self._v("face_min_m2"):
                        av.append(dict(t=k, p=r1(self._miolo(f)), aviso=f"{t['nome'] or 'área sem dados'} ({k}) tem um pedaço de {f.area():.0f} m² em {r1(self._miolo(f))}: veja se não é fresta entre duas linhas"))
                    itens.append(dict(cam=cc, g=ponto(self._miolo(f)), at=self._at_t(t, cc), t=k, face=f))
            ca = N({"especial": "area_especial", "semdados": "area_sem_dados"}[t["reg"]]) if t["reg"] != "legal" else N("area_legal") if self.novo else N({1: "pais", 2: "uf"}[t["nivel"]])
            itens.append(dict(cam=ca, g=une(minhas), at=self._at_t(t, ca), t=k))
        for (reg, tp, i), ks in donos.items():
            if len(ks) > 1:
                av.append(dict(t=ks[0], grave=True, aviso=f"A mesma face é de {' e de '.join(str(T[k]['nome'] or k) for k in ks)}: recuse um, ou trace o limite entre eles"))
        niveis = {t["nivel"] for t in T.values() if t["reg"] == "legal"}
        for n in niveis:  # dentro do Brasil, toda face tem dono no nível
            br = [self._g(t) for t in T.values() if t["reg"] == "legal" and t["nivel"] == n]
            for i, f in enumerate(self._fs.get(("legal", n), [])):
                if ("legal", n, i) not in donos and f.area() > self._v("face_min_m2"):
                    fora = any(t["reg"] == "legal" and t["nivel"] == 1 and t.get("iso") != "BRA" and self._g(t).intersection(f).area() > .5 * f.area() for t in T.values())
                    if not fora and not any(QgsGeometry.fromWkt(x["wkt"]).intersection(f).area() > .5 * f.area() for x in E["X"].values()):
                        av.append(dict(grave=True, p=r1(self._miolo(f)), aviso=f"Face de {dec(f.area() / 1e4)} ha sem {['', 'país', 'UF', 'município', 'distrito'][n]}, em {r1(self._miolo(f))}: use face() ou apagar()"))
        # 2: delimitadores
        grupos = collections.defaultdict(list)
        for p in E["P"].values():
            if p["reg"] == "legal":
                grupos[N("linha_legal"), p["nivel"], 1 if p["em"] else 2, p["lit"], p["aprox"]].append(p["pts"])
                if p["em"] is None and self.novo:
                    grupos[N("delimitador_legal"), p["nivel"], None, p["lit"], None].append(p["pts"])
            elif p["reg"] == "especial" and (p["em"] is None or not self.novo and p["em"] in HOSP):
                grupos[N("delimitador_especial"), None, None, None, None].append(p["pts"])
            elif p["reg"] == "semdados" and p["em"] is None:
                grupos[N("delimitador_sem_dados"), None, None, None, None].append(p["pts"])
            if self.novo and p["em"] in HOSP and p["reg"] != "semdados":
                marcas.append(dict(x=p["em"], pts=[tuple(q) for q in p["pts"]], at=dict(limite_legal=p["nivel"], em_litigio=p["lit"]) if p["reg"] == "legal" else dict(limite_especial=1)))
        for (cam, n, sob, lit, apr), ls in grupos.items():
            nomes = {x["nome"] for x in self._atributos(cam)}
            at = {a: v for a, v in dict(tipo=n, sobreposto=sob, em_litigio=lit, geometria_aproximada=apr).items() if v is not None and a in nomes}
            u = une([linha(q) for q in _cola_pontas(ls)])
            for q in partes_linha(u.mergeLines() if u.isMultipart() else u):
                if comprimento(q) > .02:
                    itens.append(dict(cam=cam, g=linha(q), at=at, t=None))
        for k, c in E["C"].items():
            itens.append(dict(cam=N("ponto_controle"), g=ponto(c["p"]), at=dict(c["at"]), t=k))
        r = dict(itens=itens, marcas=marcas, avisos=av)
        self._prod = (ch, r)
        return r

    # =========================================================== validação
    def _apontamentos(self):
        out, E = [], self.est

        def ap(t, d, k, texto, codigo=None):
            out.append(dict(t=t, sobre=k, texto=texto, codigo=codigo or simples_cod(texto), grave=d))
        for k, t in E["T"].items():
            if t["sit"] == "proposta":
                ap("território por decidir", True, k, f"{t['nome']}: aceitar() ou recusar()")
        for k, t in E["T"].items():
            if self.novo and t["sit"] == "aceita" and t["reg"] == "legal" and t["nivel"] == 3 and not t.get("populacao"):
                ap("população vazia", False, k, f"{t['nome']}: sem população. Chame censo() ou identificar(populacao=, fonte=)")
        for k, x in E["X"].items():
            if not x["o_que"]:
                ap("região sem definição", True, k, f"{dec(x['ha'])} ha fora de todos os territórios: exterior()")
        for k in self._por_ver():
            ap("trecho por olhar", True, k, "veja em ver_trechos() e chame marcar_vistos()")
        for a in self._produto()["avisos"]:
            ap("traçado", bool(a.get("grave")), a.get("t"), a["aviso"])
        for i in self._produto()["itens"]:
            at = dict(self._padrao(i["cam"]), **i["at"])
            for campo, texto, g in self._erros_de_atributo(i["cam"], at):
                ap("atributo", g == "erro", i["t"], f"{i['cam']}: {texto}", f"{campo} {texto}")
        for k, t in E["T"].items():
            for c in t.get("confere") or []:
                if t["sit"] == "aceita" and ((c.get("tipo_na_outra") and "tipo" not in (c.get("trocados") or {})) or (c.get("afastamento_m") or {}).get("maximo", 0) > self._v("confere_desvio_m")):
                    ap("fontes divergem", False, k, f"{t['nome']}: {c['com']} afasta até {(c.get('afastamento_m') or {}).get('maximo', 0)} m" + (f" e diz tipo {c['tipo_na_outra']}" if c.get("tipo_na_outra") else ""), "divergem")
        vistos, unicos = set(), []
        for x in out:
            ch = (x["t"], x["sobre"], x["codigo"])
            if ch not in vistos:
                vistos.add(ch)
                unicos.append(x)
        return unicos

    def justificar(self, sobre, texto, motivo):
        """Aceita um apontamento de validar() que não é erro. sobre: código T, P, X ou C (ou None); texto: parte do texto do apontamento."""
        if not str(motivo or "").strip():
            return dict(erro="Diga o motivo.")
        n = [x for x in self._apontamentos() if x["sobre"] == sobre and texto in x["texto"] and x["t"] not in ("território por decidir", "região sem definição", "trecho por olhar")]
        if not n:
            return dict(erro="Nenhum apontamento com esse texto que se possa justificar.")
        self._antes()
        self.est["justificados"] += [dict(sobre=sobre, codigo=x["codigo"], texto=x["texto"], motivo=motivo) for x in n]
        self._guardar("justificar", sobre=sobre, texto=texto, motivo=motivo)
        return dict(justificados=len(n))

    def validar(self):
        """Tudo o que falta ou está errado, antes de gravar. Zere os erros."""
        ja = {(j["sobre"], j["codigo"]) for j in self.est["justificados"]}
        l = [x for x in self._apontamentos() if (x["sobre"], x["codigo"]) not in ja]
        e = [x for x in l if x["grave"]]
        return dict(erros=dict(collections.Counter(x["t"] for x in e)), avisos=dict(collections.Counter(x["t"] for x in l if not x["grave"])), exemplos=[f"{x['sobre'] or '-'}: {x['texto']}" for x in e + [y for y in l if not y["grave"]]][:25])

    # ============================================================ gravação
    def _padrao(self, cam):
        """Valores iniciais dos atributos que o agente não decide."""
        out = {}
        for a in self._atributos(cam):
            n = a["nome"]
            if n in INICIAL:
                out[n] = INICIAL[n]
            elif n == "geometria_aproximada":
                out[n] = 1
        return out

    def _volta(self, g, c):
        """UTM -> sistema da camada: vértice que já existia volta bit a bit, ponta na moldura cai em cima dela, e os pontos postos no meio da moldura reta saem."""
        t = self._tr(self.est["crs"], c.crs())
        geo = c.crs().isGeographic()
        if geo and not hasattr(self, "_mold"):
            self._mold = une([linha(a) for p in partes_area(QgsGeometry.fromWkt(self.est["area"])) for a in p])

        def um(p):
            o = self.orig.get(tuple(p))
            if o is None:
                o = next((self.orig[q] for q in self._perto_orig(p)), None)
            if o:
                return o
            q = t.transform(QgsPointXY(*p))
            if geo:
                q0 = ponto((q.x(), q.y()))
                if self._mold.distance(q0) < 3e-7:
                    z = self._mold.nearestPoint(q0).asPoint()
                    return (z.x(), z.y())
            return (q.x(), q.y())

        def reto(l, anel):
            """Tira o ponto em linha reta que está em cima da moldura."""
            if not geo:
                return l
            n = [i for i, q in enumerate(l) if 0 < i < len(l) - 1 and self._mold.distance(ponto(q)) < 1e-9 and _alinhado(l[i - 1], q, l[i + 1]) and self._mold.distance(ponto(l[i - 1])) < 1e-9 and self._mold.distance(ponto(l[i + 1])) < 1e-9]
            tira = set(n)
            return [q for i, q in enumerate(l) if i not in tira]

        def lim(l):
            o = [l[0]]
            for q in l[1:]:
                if q != o[-1]:
                    o.append(q)
            return o
        tp = g.type().value
        if tp == 0:
            r = ponto(um((g.asPoint().x(), g.asPoint().y())))
        elif tp == 1:
            r = linha(lim([um(q) for q in partes_linha(g)[0]]))
        else:
            r = QgsGeometry.fromMultiPolygonXY([[[QgsPointXY(*q) for q in reto(lim([um(q) for q in a]), True)] for a in p] for p in partes_area(g)])
        r.convertToMultiType()
        return r

    def _perto_orig(self, p):
        """Vértice do banco a menos de 1 cm (as faces são fechadas numa malha de 1 cm)."""
        if getattr(self, "_go", (0, None))[0] != len(self.orig):
            d = collections.defaultdict(list)
            for q in self.orig:
                d[round(q[0] * 100), round(q[1] * 100)].append(q)
            self._go = (len(self.orig), d)
        i, j = round(p[0] * 100), round(p[1] * 100)
        l = [q for a in (-1, 0, 1) for b in (-1, 0, 1) for q in self._go[1].get((i + a, j + b), ()) if math.dist(q, p) < .009]
        return sorted(l, key=lambda q: math.dist(q, p))[:1]

    @staticmethod
    def _nova_feicao(c, g, at):
        f = QgsFeature(c.fields())
        f.setGeometry(g)
        nomes = c.fields().names()
        for n in ("id", "geocodigo"):
            if n in nomes:
                at = dict(at, **{n: str(uuid.uuid4())})
        for n, v in at.items():
            if n in nomes:
                f.setAttribute(n, NULL if v is None else v)
        return f

    def _casa_com_banco(self, itens, velhos):
        """Qual feição do banco é cada item: [(item, feição ou None)], e as que sobram."""
        livres, out = list(velhos), []
        for i in itens:
            g, achou = i["g"], None
            tp = g.type().value
            for f in livres:
                h = f["g"]
                if not h.boundingBox().intersects(g.boundingBox().buffered(1)) and tp:
                    continue
                if tp == 0:
                    ok = na_face(i["face"], h) and inteiro(f["at"].get("tipo")) == i["at"].get("tipo") if "face" in i else h.distance(g) < 1 and (f["at"].get("cod_ponto") or None) == (i["at"].get("cod_ponto") or None)
                elif tp == 1:
                    ok = max(h.hausdorffDistance(g), 0) < .3
                else:
                    ok = h.intersection(g).area() > .6 * max(g.area(), h.area()) and inteiro(f["at"].get("tipo")) == i["at"].get("tipo")
                if ok:
                    achou = f
                    break
            if achou is None and tp == 0 and "face" in i:  # centroide com o tipo errado, na face certa
                achou = next((f for f in livres if i["face"].contains(f["g"]) and (na_face(i["face"], f["g"]) or f["at"].get("nome") == i["at"].get("nome")) and not any(j is not i and j.get("face") is not None and j["face"].contains(f["g"]) and j["at"].get("tipo") == inteiro(f["at"].get("tipo")) for j in itens)), None)
            if achou is None and tp == 1:  # linha que mudou: fica com a que mais se parece, para não trocar o id à toa
                c = [(h["g"].intersection(g.buffer(1, 4)).length(), n) for n, h in enumerate(livres) if h["g"].boundingBox().intersects(g.boundingBox().buffered(1)) and inteiro(h["at"].get("tipo")) == i["at"].get("tipo")]
                if c and max(c)[0] > .5 * g.length():
                    achou = livres[max(c)[1]]
            if achou is not None:
                livres = [f for f in livres if f is not achou]
            out.append((i, achou))
        return out, livres

    def gravar(self, mesmo_com_pendencias=False, salvar=False, poligonos=True):
        """Escreve delimitadores, centroides, linha da carta, polígonos e pontos de controle, e marca o limite nas feições que o levam. Deixa em edição, para o operador conferir e salvar.

        Regravar só mexe no que mudou. poligonos=False não escreve as camadas de área (a DSG as constrói na validação).
        """
        self.H = None
        v = self.validar()
        pend = v["erros"]
        pend, rev = self._divide(dict(erros=pend) if pend else {})
        if pend and not mesmo_com_pendencias:
            return dict(erro="Há pendências; resolva ou chame com mesmo_com_pendencias=True e diga por quê.", pendencias=pend, para_o_revisor=rev, exemplos=v["exemplos"][:10])
        prod = self._produto()
        por = collections.defaultdict(list)
        for i in prod["itens"]:
            if poligonos or i["g"].type().value != 2:
                por[i["cam"]].append(i)
        nossas = [n for n in self._nossas() if poligonos or not n.endswith("_a")] + ([self._n("ponto_controle")] if self.est["C"] or self.est["corretor"] else [])
        falta = [n for n in por if self._id_camada(n) is None]
        if falta:
            return dict(erro=f"Não estão abertas: {', '.join(falta)}. Use criar_camadas().")
        planos, alheias = [], collections.Counter()
        for n in nossas:
            if self._id_camada(n) is None:
                continue
            pares, sobra = self._casa_com_banco(por.get(n, []), self._feicoes(n))
            if not self.est["corretor"]:
                alheias[n] = sum(f["uid"] not in self.est["gravados"] for f in sobra + [f for _, f in pares if f])
            planos.append((n, pares, sobra))
        if +alheias:
            return dict(erro="Já há feições nestas camadas que não são deste trabalho. Para corrigi-las use carregar_do_destino(), noutra pasta de trabalho.", camadas=dict(+alheias))
        M, mexe = self._marcar(prod)
        if isinstance(M, dict) and M.get("erro"):
            return M
        cont, gravados = collections.Counter(), []
        for n in [p[0] for p in planos] + [self._n(HOSP[x]) for x in mexe]:
            c = self._id_camada(n)
            if not c.isEditable() and not c.startEditing():
                return dict(erro=f"A camada {n} não aceita edição.")
        for n, pares, sobra in planos:
            c = self._id_camada(n)
            nomes = c.fields().names()
            c.beginEditCommand("Agente de limites")
            novas = []
            for i, f in pares:
                if f is None:
                    novas.append(self._nova_feicao(c, self._volta(i["g"], c), dict(self._padrao(n), **i["at"])))
                    continue
                gravados.append(f["uid"])
                tp, mudou = i["g"].type().value, False
                if tp == 0 and (not na_face(i["face"], f["g"]) if "face" in i else f["g"].distance(i["g"]) > .001) or tp == 1 and f["g"].hausdorffDistance(i["g"]) > 1.2 * self._v("vertice_junto_m") or tp == 2 and f["g"].symDifference(i["g"]).area() > 1 + .02 * i["g"].length():
                    c.changeGeometry(f["fid"], self._volta(i["g"], c))
                    mudou = True
                for a, z in i["at"].items():
                    if a in nomes and (a in DONOS or n == self._n("ponto_controle")) and f["at"].get(a) != z and not (z is None and a == "populacao"):
                        c.changeAttributeValue(f["fid"], nomes.index(a), NULL if z is None else z)
                        mudou = True
                cont[f"{n}: alteradas"] += mudou
            for f in sobra:
                c.deleteFeature(f["fid"])
            cont[f"{n}: apagadas"] += len(sobra)
            vazias = [f.id() for f in c.getFeatures() if not f.hasGeometry() or f.geometry().isEmpty()] if self.est["corretor"] else []
            for i in vazias:
                c.deleteFeature(i)
            cont[f"{n}: sem geometria, apagadas"] += len(vazias)
            ok = c.addFeatures(novas) if novas else True
            cont[f"{n}: novas"] += len(novas)
            c.endEditCommand()
            if not ok:
                return dict(erro=f"O QGIS recusou feições em {n}.")
            gravados += [str(f["id"]) for f in novas if "id" in nomes]
        for x in mexe:
            self._escreve_malha(x, M[x], cont)
        self.est["gravados"] = sorted(set(gravados))
        rot = self.rotinas_dsgtools()
        self._poe_duvidas()
        if salvar:
            for n in dict.fromkeys([p[0] for p in planos] + [self._n(a) for a in FECHA_SD.values()]):
                c = self._id_camada(n)
                if c is None:
                    continue
                if c.isEditable() and not c.commitChanges():
                    return dict(erro=f"Falha ao salvar {n}.", detalhe=c.commitErrors())
        self.H, self._prod = None, None
        self._guardar("gravar", salvo=salvar, pendencias=pend)
        return dict(**({"aviso": TESTE} if self.est.get("teste") else {}), o_que_mudou={k: n for k, n in cont.items() if n}, salvo=salvar, pendencias=pend, para_o_revisor=rev, dsgtools=rot, conferencia=self.conferir(), relatorio=self._conta_ao_revisor(self.relatorio()["arquivo"]))

    def _marcar(self, prod):
        """Divide e marca as feições que levam limite. Só mexe nas que não estão como devem. Devolve (malhas, letras mexidas)."""
        folga, M, mexe = self._v("sobre_linha_m"), {}, []
        for x in HOSP:
            M[x] = Malha(self.H[x])
            campos = {a for v in self.H[x].values() for a in v["at"]}
            if self.novo and campos and "limite_legal" not in campos and any(m["x"] == x for m in prod["marcas"]):
                return dict(erro=f"{self._n(HOSP[x])} não tem os campos limite_legal e limite_especial da Topo 2.0."), []
            if not self.novo or not campos:
                continue
            quer = collections.defaultdict(list)
            for m in prod["marcas"]:
                if m["x"] == x:
                    for a, z in m["at"].items():
                        if VAZIO[a] != z:
                            quer[a, z].append(m["pts"])
            buf = {k: une([linha(p) for p in l]).buffer(folga, 4) for k, l in quer.items()}
            ruins = []
            for k, v in self.H[x].items():  # marca que não devia estar ali
                for a, n in VAZIO.items():
                    z = inteiro(v["at"].get(a))
                    if z not in (n, None) and not ((a, z) in buf and linha(v["pts"]).intersection(buf[a, z]).length() > .98 * comprimento(v["pts"])):
                        ruins.append((k, a, n))
            for k in {r[0] for r in ruins}:
                M[x].tira([k], {a: n for j, a, n in ruins if j == k})
            for (a, z), ls in quer.items():
                tem = [linha(v["pts"]).buffer(folga, 4) for v in M[x].v.values() if inteiro(v["at"].get(a)) == z]
                tem = une(tem) if tem else None
                for p in ls:
                    if tem is not None and linha(p).intersection(tem).length() > .98 * comprimento(p):
                        continue
                    if not self._poe(M[x], p, {a: z}, folga):
                        return dict(erro=f"Não achei a feição ({NOME_HOSP[x]}) embaixo do limite perto de {r1(ponto_em(p, comprimento(p) / 2)[0])}: ela mudou depois do traçado. Rode limites(refazer=True) ou redesenhar()."), []
            for v in M[x].v.values():  # limpa vazio
                for a, n in VAZIO.items():
                    if a in v["at"] and v["at"][a] is None and v["k"] in M[x].tocadas:
                        v["at"][a] = n
        for i in prod["itens"]:  # vértice comum onde o traçado próprio encosta na feição
            if i["g"].type().value == 1:
                p = partes_linha(i["g"])[0]
                for q in (p[0], p[-1]):
                    for x in HOSP:
                        ks = M[x].em(q)
                        if ks and not any(math.dist(q, z) < .01 for k in ks for z in M[x].v[k]["pts"]):
                            M[x].vertice(ks[:1], q)
        mexe = [x for x in HOSP if M[x].tocadas or M[x].apagadas]
        return M, mexe

    def _poe(self, ma, p, at, folga):
        """Marca o trecho p nas feições da malha, uma a uma (um limite pode correr por muitas)."""
        g, feito, L = linha(p), 0.0, comprimento(p)
        bb = g.boundingBox().buffered(folga)
        for k in [k for k, v in ma.v.items() if linha(v["pts"]).boundingBox().intersects(bb)]:
            v = ma.v[k]
            c = linha(v["pts"]).intersection(g.buffer(folga, 4))
            justo = linha(v["pts"]).intersection(g.buffer(.02, 4))
            if justo.length() > c.length() - 4 * folga:  # sem isto a marca passa meio metro do nó em que o limite troca de feição
                c = justo
            for q in partes_linha(c.mergeLines() if c.isMultipart() else c):
                n = comprimento(q)
                if n < 2 * folga + .5 and n < .9 * comprimento(v["pts"]) or not L:
                    continue
                q = _no_vertice(_apara(q, p, folga), p, v["pts"])
                if comprimento(q) > .2:
                    ma.poe(q, at, folga, self._v("ponta_min_m"))
                    feito += comprimento(q)
        return feito > .9 * L - 2 * folga

    def _escreve_malha(self, x, ma, cont):
        n = self._n(HOSP[x])
        c = self._id_camada(n)
        nomes, novas = c.fields().names(), []
        c.beginEditCommand("Agente de limites")
        for fid in ma.apagadas:
            c.deleteFeature(fid)
            cont[f"{n}: unidas de volta"] += 1
        for k in sorted(ma.tocadas):
            v, velho = ma.v[k], self.H[x].get(k)
            if v["fid"] is None:
                novas.append(self._nova_feicao(c, self._volta(linha(v["pts"]), c), v["at"]))
                continue
            if velho is None or velho["pts"] != v["pts"]:
                c.changeGeometry(v["fid"], self._volta(linha(v["pts"]), c))
            for a, z in v["at"].items():
                if a in nomes and velho and velho["at"].get(a) != z:
                    c.changeAttributeValue(v["fid"], nomes.index(a), NULL if z is None else z)
            cont[f"{n}: alteradas"] += 1
        if novas:
            c.addFeatures(novas)
        cont[f"{n}: trechos novos"] += len(novas)
        c.endEditCommand()

    # ========================================================= conferência
    def conferir(self, dsgtools=False):
        """Relê o banco e confere com o trabalho: feições por camada, marcas nas feições, faces sem dono. dsgtools=True constrói as áreas com o algoritmo do DSGTools, se instalado, e compara."""
        self.H = None
        prod = self._produto()
        quer = collections.Counter(i["cam"] for i in prod["itens"])
        tem = {n: len(self._feicoes(n)) for n in self._nossas() + [self._n("ponto_controle")] if self._id_camada(n) is not None}
        difere = {n: dict(no_trabalho=quer.get(n, 0), no_banco=k) for n, k in tem.items() if quer.get(n, 0) != k}
        marcas = {}
        if self.novo:
            for x in HOSP:
                km = sum(comprimento(v["pts"]) for v in self.H[x].values() if inteiro(v["at"].get("limite_legal")) not in (97, None) or inteiro(v["at"].get("limite_especial")) == 1)
                if km:
                    marcas[self._n(HOSP[x])] = round(km / 1000, 2)
        out = dict(no_banco={k: v for k, v in tem.items() if v}, diferente_do_trabalho=difere, km_de_feicao_com_limite=marcas, ok=not difere)
        if dsgtools:
            try:
                out["dsgtools"] = self._dsgtools()
            except Exception as x:  # o algoritmo oficial para na primeira geometria inválida
                out["dsgtools"] = f"O DSGTools parou: {str(x).strip().splitlines()[-1][:300]}"
        return out

    def _dsgtools(self):
        """Fecha os polígonos com o algoritmo oficial, a partir dos nossos centroides e linhas, um tipo de cada vez, e compara a área com a nossa."""
        from qgis.core import QgsApplication, QgsProcessingContext, QgsProcessingFeedback, QgsVectorLayer
        alg = "dsgtools:buildpolygonsfromcenterpointsandboundariesalgorithm"
        if not QgsApplication.processingRegistry().algorithmById(alg):
            return "O DSGTools não está instalado ou ativo neste QGIS."
        import processing
        mold = QgsVectorLayer(f"Polygon?crs={GEO}", "moldura", "memory")
        f = QgsFeature()
        f.setGeometry(QgsGeometry.fromWkt(self.est["area"]))
        mold.dataProvider().addFeatures([f])

        def filtra(c, exp):
            return processing.run("native:extractbyexpression", dict(INPUT=c, EXPRESSION=exp, OUTPUT="memory:"))["OUTPUT"]
        N, out = self._n, {}
        H = [c for c in (self._id_camada(N(a)) for a in HOSP.values()) if c is not None and c.featureCount()]
        casos = []
        if self.novo:
            for n in (1, 2, 3):
                casos.append((f"legal {n}", N("centroide_legal"), f"tipo = {n}", N("delimitador_legal"), f"tipo <= {n}", [filtra(c, f'"limite_legal" <= {n}') for c in H], N("area_legal"), f"tipo = {n}"))
        ce = self._id_camada(N("centroide_especial"))
        tipos = sorted({inteiro(limpo(f["tipo"])) for f in ce.getFeatures()}) if ce else []
        for n in tipos:
            lim = [filtra(c, '"limite_especial" = 1 or "limite_legal" in (1,2,3,4)') for c in H] + [self._id_camada(N("delimitador_legal"))] if self.novo else [self._id_camada(N("linha_legal"))]
            casos.append((f"especial {n}", N("centroide_especial"), f"tipo = {n}", N("delimitador_especial"), "1=1", lim, N("area_especial"), f"tipo = {n}"))
        casos.append(("sem dados", N("centroide_sem_dados"), "1=1", N("delimitador_sem_dados"), "1=1", H + [c for c in [self._id_camada(N("barragem"))] if c is not None], N("area_sem_dados"), "1=1"))
        diretas = [self._g(t) for t in self.est["T"].values() if t.get("direta")]
        for nome, cent, ec, delim, ed, lim, area, ea in casos:
            c, d, a = self._id_camada(cent), self._id_camada(delim), self._id_camada(area)
            if c is None or d is None or not (cc := filtra(c, ec)).featureCount():
                continue
            linhas = [x for x in [filtra(d, ed)] + lim if x is not None and x.featureCount()]
            if not linhas:  # o território ocupa a área inteira
                continue
            nao = [x for x in c.fields().names() if x not in ("nome", "tipo")]
            if not {"nome", "tipo"} & set(c.fields().names()):  # o algoritmo precisa de um atributo para agrupar
                nao = nao[:-1]
            r = processing.run(alg, dict(INPUT_CENTER_POINTS=cc, SELECTED=False, ATTRIBUTE_BLACK_LIST=nao, IGNORE_VIRTUAL_FIELDS=True, GROUP_BY_SPATIAL_PARTITION=False, IGNORE_PK_FIELDS=True, CONSTRAINT_LINE_LAYERS=linhas,
                                         CONSTRAINT_POLYGON_LAYERS=[], GEOGRAPHIC_BOUNDARY=mold, CHECK_INVALID_ON_OUTPUT=True, CHECK_UNUSED_BOUNDARY_LINES=False, MERGE_OUTPUT_POLYGONS=True, SUPPRESS_AREA_WITHOUT_CENTROID_FLAG=True,
                                         OUTPUT_POLYGONS="memory:", UNUSED_BOUNDARY_LINES="memory:", INVALID_POLYGON_LOCATION="memory:", FLAGS="memory:"))
            t = self._tr(GEO, self.est["crs"])

            def uniao(cam, exp=None):
                gs = []
                for f in (filtra(cam, exp) if exp else cam).getFeatures():
                    g = QgsGeometry(f.geometry())
                    g.transform(t)
                    gs.append(g)
                return une(gs)
            p, q = uniao(r["OUTPUT_POLYGONS"]), uniao(a, ea) if a is not None else QgsGeometry()
            if "especial" in nome and diretas:
                p = une([p] + [g for g in diretas])
                q = une([q, p.intersection(une(diretas))])
            out[nome] = dict(poligonos=r["OUTPUT_POLYGONS"].featureCount(), flags=r["FLAGS"].featureCount(), invalidos=r["INVALID_POLYGON_LOCATION"].featureCount(), diferenca_m2=round(p.symDifference(q).area()) if not q.isEmpty() else None)
        return out

    # ============================================================ corretor
    def carregar_do_destino(self):
        """Modo corretor: traz do banco os limites, territórios e pontos de controle da área, para corrigir com as mesmas ferramentas. O que você não tocar não muda no banco."""
        self.est["so_flags"] = True
        if self.est["T"] and not self.est["corretor"]:
            return dict(erro="Esta pasta tem um trabalho de extração. Use outra pasta para corrigir.")
        self.H = None
        self._prepara()
        self._antes()
        E, N = self.est, self._n
        E.update(T={}, P={}, X={}, C={}, justificados=[], corretor=True, editou=False)

        def trecho(reg, nivel, em, pts, lit, aprox=1):
            self._novo("P", dict(reg=reg, nivel=nivel, em=em, pts=[list(q) for q in pts], lit=lit if lit in (1, 2) else 2, aprox=aprox if aprox in (1, 2) else 1, ts=[], xs=[], med=0, max=0, firme=True, visto=True, de="banco", arco=""))
        legais = N("delimitador_legal") if self.novo else N("linha_legal")
        for cam, reg in ((legais, "legal"), (N("delimitador_especial"), "especial"), (N("delimitador_sem_dados"), "semdados")):
            for f in self._feicoes(cam):
                for p in partes_linha(f["g"]):
                    n = inteiro(f["at"].get("tipo"))
                    em = next((x for x in HOSP if reg != "semdados" and self._sobre(p, x) > .98), None) if not self.novo else None  # na 1.4 a linha é própria mesmo em cima do rio
                    trecho(reg, (n if n in NIVEL else 3) if reg == "legal" else None, em, p, inteiro(f["at"].get("em_litigio")), inteiro(f["at"].get("geometria_aproximada")))
        if self.novo:
            for x in HOSP:
                for v in self.H[x].values():
                    n, e = inteiro(v["at"].get("limite_legal")), inteiro(v["at"].get("limite_especial"))
                    if n in NIVEL:
                        trecho("legal", n, x, v["pts"], inteiro(v["at"].get("em_litigio")))
                    if e == 1:
                        trecho("especial", None, x, v["pts"], 2)
        self._fs, avisos = {}, []

        def territorio(reg, at, nivel=None, tipo=None, **mais):
            uf = next((c for c, (s, n) in UF.items() if str(at.get("codigo_uf") or "").strip() == str(c) or at.get("sigla") == s), None) if reg == "legal" and nivel != 1 else None
            iso = (at.get("cod_iso") or at.get("sigla")) if nivel == 1 else None
            return dict(dict(classe={1: "pais", 2: "uf", 3: "municipio"}.get(nivel, reg), reg=reg, nivel=nivel, tipo=tipo, nome=at.get("nome"), uf=uf, iso=iso if nivel == 1 else None, geocodigo=at.get("geocodigo_ibge"), populacao=inteiro(at.get("populacao")), fonte="banco", ref="", data="",
                             situacao=None, sit="aceita", motivo=None, aprox=inteiro(at.get("geometria_aproximada")) if inteiro(at.get("geometria_aproximada")) in (1, 2) else 1, de="banco"), **mais)
        por = collections.OrderedDict()
        sds = self._feicoes(N("area_sem_dados")) if N("area_sem_dados") in self.modelo["camadas"] else []
        for cam, reg in ((N("centroide_legal"), "legal"), (N("centroide_especial"), "especial"), (N("centroide_sem_dados"), "semdados")):
            for f in self._feicoes(cam) if cam in self.modelo["camadas"] else []:
                n = inteiro(f["at"].get("tipo"))
                t = territorio(reg, f["at"], n if reg == "legal" else None, n if reg == "especial" else None)
                if reg == "legal" and n not in NIVEL:
                    avisos.append(f"centroide legal {f['fid']} com tipo {n}: não carregado")
                    continue
                q = f["g"].centroid()
                fs = [g for g in self._faces_de(t) if na_face(g, q)]
                if not fs:
                    avisos.append(f"centroide {f['fid']} de {cam} ({t['nome'] or 'área sem dados'}) em cima de uma linha ou fora de qualquer face, em {r1((q.asPoint().x(), q.asPoint().y()))}: diga a face certa com face()")
                ch = (reg, n, t["nome"], t["geocodigo"]) if reg != "semdados" else (reg, next((f"polígono {a['fid']}" for a in sds if na_face(a["g"], q)), f["fid"]))  # rios partem a área em faces, cada uma com centroide, e o polígono é um só
                x = por.setdefault(ch, [t, [], []])
                x[1].extend(fs)
                x[2].append(r1((q.asPoint().x(), q.asPoint().y())))
        for t, fs, pp in por.values():
            self._novo("T", dict(t, pontos=[list(z) for z in pp], wkt=(une(fs) if fs else QgsGeometry.fromWkt("POLYGON EMPTY")).asWkt(3)))
        if not self.novo:
            for ap, n in (("pais", 1), ("uf", 2)):
                for f in self._feicoes(N(ap)):
                    at = dict(f["at"])
                    if ap == "uf":
                        s = inteiro(at.get("sigla"))
                        at["sigla"] = SIGLAS[s - 1] if s and 1 <= s <= 27 else None
                    self._novo("T", dict(territorio("legal", at, n), wkt=f["g"].asWkt(3)))
        feitos = [self._g(t) for t in E["T"].values() if t["reg"] == "especial"]
        for f in self._feicoes(N("area_especial")):  # polígono sem centroide dentro: sobreposição do mesmo tipo, gravada direto
            n = inteiro(f["at"].get("tipo"))
            igual = [t for t in E["T"].values() if t["reg"] == "especial" and not t.get("direta") and (t["nome"] == f["at"].get("nome") or self._g(t).intersection(f["g"]).area() > .9 * max(f["g"].area(), self._g(t).area()))]
            dono = [k for k, t in E["T"].items() if t["reg"] == "especial" and t["tipo"] == n and self._g(t).intersection(f["g"]).area() > self._v("sobreposicao_mesmo_tipo_m2")]
            if not igual and dono:
                self._novo("T", dict(territorio("especial", f["at"], None, n), wkt=f["g"].asWkt(3), direta=dono[0], anel=[]))
            elif not igual:
                avisos.append(f"polígono {f['fid']} de {N('area_especial')} ({f['at'].get('nome')}) sem centroide nem face: some ao regravar, a menos que o território volte por fontes() ou face()")
        del feitos
        ats = [a["nome"] for a in self._atributos(N("ponto_controle"))]
        for f in self._feicoes(N("ponto_controle")):
            q = f["g"].centroid().asPoint()
            self._novo("C", dict(p=[q.x(), q.y()], at={a: f["at"].get(a) for a in ats}, fonte="banco", ref=str(f["fid"])))
        self._prod = None
        self._guardar("carregar_do_destino", territorios=len(E["T"]), trechos=len(E["P"]))
        return dict(territorios=[self._linha_t(k) for k in E["T"]], trechos=len(E["P"]), pontos_de_controle=len(E["C"]), avisos=avisos + [a["aviso"] for a in self._produto()["avisos"]])

    def _refaz_faces(self):
        """Modo corretor: depois de mexer nas linhas, cada território volta a ser as faces em que estão os centroides dele."""
        if not self.est["corretor"]:
            return
        self._prepara()
        self._fs = {}
        for t in self.est["T"].values():
            if t.get("pontos") and t["sit"] == "aceita":
                fs = [f for f in self._faces_de(t) if any(na_face(f, ponto(p)) for p in t["pontos"])]
                t["wkt"] = une(fs).asWkt(3) if fs else "POLYGON EMPTY"

    def flags(self):
        """Modo corretor: apontamentos do revisor ainda abertos, com a posição para ver() e o que há por perto."""
        self._prepara()
        out = []
        for s in "pla":
            for c in QgsProject.instance().mapLayersByName(f"aux_revisao_{s}"):
                t = self._tr(c.crs(), self.est["crs"])
                for x in c.getFeatures():
                    if limpo(x["corrigido"]) in (1, True) or not x.hasGeometry():
                        continue
                    g = QgsGeometry(x.geometry())
                    g.transform(t)
                    q = (g.pointOnSurface() if s != "l" else g.interpolate(g.length() / 2)).asPoint()
                    q = (q.x(), q.y())
                    d = sorted((round(onde([tuple(z) for z in p["pts"]], q)[1], 1), f"{k} {self._nome_p(p)}") for k, p in self.est["P"].items())[:3] + sorted((round(math.dist(z["p"], q), 1), k) for k, z in self.est["C"].items())[:1]
                    dentro = [f"{k} {t0['nome'] or 'sem dados'}" for k, t0 in self.est["T"].items() if t0["sit"] == "aceita" and self._g(t0).contains(ponto(q))]
                    out.append(dict(camada=c.name(), fid=x.id(), descricao=limpo(x["descricao"]), observacao=limpo(x["observacao"]), centro=r1(q), perto=[f"{k} a {dec(m)} m" for m, k in d if m < 200], dentro=dentro))
        return dict(abertos=len(out), flags=out)

    def fechar_flag(self, camada, fid, justificativa):
        """Marca o apontamento como corrigido e escreve o que foi feito. Fica em edição, sem salvar."""
        c = self._camada(camada)
        if not c.isEditable():
            c.startEditing()
        i = c.fields().indexOf("corrigido")
        c.changeAttributeValue(fid, i, True if c.fields()[i].type() == QMetaType.Type.Bool else 1)
        return dict(fechado=c.changeAttributeValue(fid, c.fields().indexOf("justificativa"), justificativa[:255]))

    # =========================================================== relatório
    def tabela_atributos(self):
        """Por camada e atributo: quantas preenchidas e com que valores. Mostre ao operador."""
        por, out = collections.defaultdict(list), []
        for i in self._produto()["itens"]:
            por[i["cam"]].append(dict(self._padrao(i["cam"]), **i["at"]))
        for m in self._produto()["marcas"]:
            por[self._n(HOSP[m["x"]])].append(m["at"])
        for cam in list(self.par["camadas"].values()):
            l = por.get(cam, [])
            ats = self._atributos(cam) if cam in self.modelo["camadas"] else [dict(nome=a) for a in ("limite_legal", "limite_especial", "em_litigio")]
            dv = {1: "Internacional", 2: "Estadual", 3: "Municipal", 4: "Distrital"}
            for a in ats if l else []:
                dom = a.get("valores") or (dv if a["nome"] == "limite_legal" else {"1": "Sim", "2": "Não"} if a["nome"] in VAZIO else {})
                v = [x[a["nome"]] for x in l if x.get(a["nome"]) is not None]
                val = collections.Counter(dom.get(str(z), dom.get(z, str(z))) for z in v)
                out.append(dict(camada=cam, atributo=a["nome"], preenchidas=len(v), vazias=len(l) - len(v), valores=", ".join(f"{x} ({q})" for x, q in val.most_common(8)) or "-"))
        return out

    def ficha(self):
        """Territórios aceitos, um a um, com a área que ocupam na carta e a origem."""
        por, faces = collections.defaultdict(float), collections.Counter()
        for i in self._produto()["itens"]:
            if i["g"].type().value == 2:
                por[i["t"]] += i["g"].area()
            elif "face" in i:
                faces[i["t"]] += 1
        return [dict(id=k, classe=self._classe(t), nome=t["nome"], ha=round(por[k] / 1e4, 1), centroides=faces[k], geocodigo=t.get("geocodigo"), populacao=t.get("populacao"), populacao_fonte=t.get("populacao_fonte") or ("banco" if t.get("populacao") else None), aproximada="Sim" if t["aprox"] == 1 else "Não", fonte=t["fonte"], motivo=t["motivo"], fase=t.get("situacao")) for k, t in self.est["T"].items() if t["sit"] == "aceita"]

    def resumo(self):
        """Medidas para o relato."""
        km2, h = self._area().area() / 1e6, [datetime.datetime.fromisoformat(x["hora"]) for x in self.est["registro"] if x.get("hora")]
        pausa = sum((b - c).total_seconds() for c, b in zip(h, h[1:]) if (b - c).total_seconds() > 900)
        tempo = (h[-1] - h[0]).total_seconds() - pausa if len(h) > 1 else 0
        T = self.est["T"].values()
        return dict(area_km2=round(km2, 2), territorios=dict(collections.Counter(self._classe(t) for t in T if t["sit"] == "aceita")), recusados=[dict(nome=t["nome"], motivo=t["motivo"]) for t in T if t["sit"] == "fora"], km=self._km(),
                    sem_dados_ha=round(sum(i["g"].area() for i in self._produto()["itens"] if i["cam"] == self._n("area_sem_dados")) / 1e4, 1), pontos_de_controle=len(self.est["C"]), fontes=self.est["fontes_lidas"], minutos=round(tempo / 60, 1))

    def relatorio(self):
        """Escreve relatorio.md na pasta de trabalho."""
        r, v = self.resumo(), self.validar()
        t = ["# Limites, áreas sem dados e pontos de controle", "", self._nota_imagem(), "", f"Área: {dec(r['area_km2'], 2)} km². Modelagem {self.modelo['modelo']} {self.modelo['versao']}. Tempo: {dec(r['minutos'])} min.", f"Fontes: {', '.join(r['fontes']) or 'nenhuma'}.", "", "## Territórios", "",
             "| Código | Classe | Nome | ha na área | Centroides | Geocódigo | População | Geometria aproximada | Fonte |", "|---|---|---|---|---|---|---|---|---|"]
        t += [f"| {x['id']} | {x['classe']} | {x['nome'] or x['motivo'] or ''} | {dec(x['ha'])} | {x['centroides']} | {x['geocodigo'] or ''} | {'%s (%s)' % (x['populacao'], x['populacao_fonte']) if x['populacao'] else ''} | {x['aproximada']} | {x['fonte']} |" for x in self.ficha()]
        t += ["", "## Quilômetros de limite", "", "| Limite | km |", "|---|---|"] + [f"| {k} | {dec(n, 2)} |" for k, n in r["km"].items()]
        t += ["", "## Trechos", "", "| Trecho | Limite | Onde | km | Afastamento da fonte, médio e máximo (m) | Entre |", "|---|---|---|---|---|---|"]
        t += [f"| {x['id']} | {x['limite']} | {x['sobre']} | {dec(x['km'], 2)} | {dec(x['desvio_m']['medio'], 0)} e {dec(x['desvio_m']['maximo'], 0)} | {', '.join(x['entre'])} |" for x in self.trechos()]
        t += ["", "## Atributos", "", "| Camada | Atributo | Preenchidas | Vazias | Valores |", "|---|---|---|---|---|"] + [f"| {x['camada']} | {x['atributo']} | {x['preenchidas']} | {x['vazias']} | {x['valores']} |" for x in self.tabela_atributos()]
        if r["recusados"]:
            t += ["", "## Ficou de fora", ""] + [f"- {x['nome']}: {x['motivo']}" for x in r["recusados"]]
        conf = [(x["nome"], c) for x in self.est["T"].values() for c in x.get("confere") or []]
        if conf:
            t += ["", "## Comparação entre fontes", "", "| Território | Outra fonte | Área em comum | Afastamento médio e máximo (m) |", "|---|---|---|---|"]
            t += [f"| {n} | {c['com']} | {dec(100 * c['iou'])}% | {c['afastamento_m']['medio']} e {c['afastamento_m']['maximo']} |" if c.get("afastamento_m") else f"| {n} | {c['com']} | {dec(100 * c['iou'])}% | sem divisa na área |" for n, c in conf]
        t += ["", "## Fonte dos atributos", "", "| Território | Atributo | Valor | Fonte | Origem |", "|---|---|---|---|---|"]
        t += [f"| {k} {x['nome']} | {a} | {x.get(a)} | {d[1]} | {NOME_ORIGEM.get(d[0], 'operador')} |" for k, x in self.est["T"].items() if x["sit"] == "aceita" for a, d in (x.get("donos") or {}).items()]
        dis = [(x["nome"], c["com"], a, d) for x in self.est["T"].values() for c in x.get("confere") or [] for z in ("trocados", "mantidos") for a, d in (c.get(z) or {}).items()]
        if dis:
            t += ["", "## Atributos em que as fontes divergem", "", "Manda a fonte oficial, depois a carta antiga, depois a não oficial.", ""]
            t += [f"- {n}, {a}: ficou {d['para']} ({d['vale']}), no lugar de {d['de'] or 'vazio'}" if "para" in d else f"- {n}, {a}: ficou {d['fica']} ({d['de']}); {com} diz {d['a_outra_diz']}" for n, com, a, d in dis]
        des = [x["nome"] for x in self.est["T"].values() if x.get("desenhado") and x["sit"] == "aceita"]
        if des:
            t += ["", f"Desenhados pelo agente sobre a imagem: {', '.join(des)}."]
        if self.est.get("osm") is not None:
            t += ["", "OpenStreetMap: só consultado, para tirar dúvida. Nenhuma geometria dele foi copiada. Registrados lá e fora do trabalho: " + (", ".join(sorted({x["nome"] or "sem nome" for x in self.est["osm"]} - {x["nome"] for x in self.est["T"].values() if x["sit"] == "aceita"})) or "nenhum") + "."]
        d = self.est.get("dsgtools")
        t += ["", "## Conferência final com o DSGTools", ""]
        if not d:
            t += ["Ainda não foi feita: ela roda em gravar()."]
        elif not d["feita"]:
            t += [d["aviso"]]
        else:
            rs = self.est["rotinas"]
            t += ["Roda de novo a cada gravação; as rodadas que não acharam nada não aparecem, menos a última.", "", "| Rodada | Geometrias inválidas, antes e depois | Vértices não compartilhados, antes e depois |", "|---|---|---|"]
            t += [f"| {i} | " + " | ".join(f"{r['antes'][k]} e {r['depois'][k]}" for k in ("geometrias_invalidas", "vertices_nao_compartilhados")) + " |" for i, r in enumerate(rs, 1)]
            feito, alheio = collections.Counter(), collections.Counter()
            for r in rs:
                feito.update(r["corrigido"])
                alheio.update(r["em_camada_de_outra_subfase"])
            t += [""] + [f"- {k}: {n}" for k, n in feito.items()]
            if alheio:
                t += ["", "Atenção: parte da correção foi em feições de outra subfase, que o limite usa ou toca. O traçado delas não mudou, só ganhou ou perdeu vértices: " + "; ".join(f"{k}, {n}" for k, n in alheio.items()) + "."]
            if d["fora_do_limite"]:
                t += ["", f"Há mais {d['fora_do_limite']} vértices não compartilhados só entre feições de outras subfases, fora do traçado dos limites. O agente não mexeu neles."]
            t += [f"- Resta em {x['centro']}: {x['motivo']} ({', '.join(x['camadas'])})" for x in d["restam"]]
        if self.est["justificados"]:
            t += ["", "## Justificados", ""] + [f"- {x['sobre'] or '-'}: {x['texto']}. {x['motivo']}" for x in self.est["justificados"]]
        t += ["", "## Pendências", ""] + ([f"- {x}" for x in v["exemplos"]] or ["Nenhuma."])
        t += ["", "Limite sem memorial descritivo fica com geometria aproximada. O traçado legal é do órgão responsável (IBGE e estados, FUNAI, ICMBio, INCRA, comissões demarcadoras)."]
        with open(self._arq("relatorio.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(t) + "\n")
        self._guardar()
        return dict(arquivo=self._arq("relatorio.md"))

    def _mostra(self):
        """Trechos e territórios numa camada temporária, para o operador acompanhar na tela."""
        if not self.est["area"] or not self.est["P"]:
            return
        self._memoria("limites_trabalho_l", "LineString", self.est["crs"], ["codigo", "limite", "sobre"], [(linha([tuple(q) for q in p["pts"]]), (k, self._nome_p(p), NOME_HOSP[p["em"]] if p["em"] else "")) for k, p in self.est["P"].items()], "#ff2fd0", .8)


def simples_cod(t):
    return re.sub(r"[\d.,\[\]]+", "", t)[:80]


def _cola_pontas(ls, folga=.03):
    """Linhas a menos de 3 cm perto das pontas passam a ter os mesmos vértices, para se unirem do mesmo jeito em toda gravação e não ficar pedaço repetido."""
    nos = []
    for l in ls:
        for q in dict.fromkeys(tuple(q) for q in l[:3] + l[-3:]):
            if not any(math.dist(q, z) < folga for z in nos):
                nos.append(q)
    out = []
    for l in ls:
        r = linha(l).boundingBox().buffered(folga)
        g = ancora(linha(l), [q for q in nos if r.xMinimum() <= q[0] <= r.xMaximum() and r.yMinimum() <= q[1] <= r.yMaximum()], folga, folga)[0]
        out += partes_linha(g)
    return out


def _alinhado(a, b, c):
    n = math.dist(a, c)
    return n > 0 and abs((c[0] - a[0]) * (a[1] - b[1]) - (a[0] - b[0]) * (c[1] - a[1])) / n < 1e-10


def _no_vertice(q, p, host):
    """Leva as pontas de q para o vértice do limite a menos de 10 cm, em cima da feição."""
    q = [tuple(z) for z in q]
    for i in (0, -1):
        z = min(p, key=lambda z: math.dist(z, q[i]))
        if .001 < math.dist(z, q[i]) < .1:
            s, d = onde(host, z)[:2]
            if d < .02:
                q[i] = tuple(ponto_em(host, s)[0])
    return q


def _apara(q, p, folga):
    """A sobreposição com folga passa da ponta do limite: corta q nas projeções das pontas de p."""
    from .geometria import corta
    L = comprimento(q)
    ss = sorted(s for s, d in (onde(q, z) for z in (p[0], p[-1])) if d < folga * 1.5)
    a, b = 0.0, L
    for s in ss:
        if s < 2 * folga + .1:
            a = max(a, s)
        elif L - s < 2 * folga + .1:
            b = min(b, s)
    return corta(q, a, b) if (a, b) != (0.0, L) and b - a > .01 else [tuple(z) for z in q]
