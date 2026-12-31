# -*- coding: utf-8 -*-
"""Revisor de limites: confere delimitadores, centroides, polígonos, linha da carta, áreas sem dados, pontos de controle, atributos e fontes, e só escreve flags em aux_revisao_p, _l e _a.

As camadas de limite, hidrografia, vias e cercas são abertas apenas para leitura. Nada aqui chama startEditing() nelas.
"""
import collections
import hashlib
import json
import math
import os
import re
import uuid

from qgis.core import (
    QgsCoordinateReferenceSystem, QgsFeature, QgsField, QgsFields, QgsGeometry, QgsPointXY, QgsProject, QgsVectorFileWriter, QgsVectorLayer, QgsWkbTypes)
from qgis.PyQt.QtCore import QMetaType

from .base import GEO, leia, limpo
from .checagens import Checagens
from .comum import OFICIAL, OUTRA, e_osm, FECHA_SD, NOME_HOSP, UF, Comum, dec
from .geometria import comprimento, linha, partes_area, partes_linha, poligono, ponto_em, une
from .duvidas import Duvidas

MARCA = "lim_rev"
SIG = dict(DL="delimitador_legal", CL="centroide_legal", DE="delimitador_especial", CE="centroide_especial", DS="delimitador_sem_dados", CS="centroide_sem_dados", LL="linha_legal", AL="area_legal", AE="area_especial", AS="area_sem_dados", PA="pais", UF="uf", PC="ponto_controle")


class Revisor(Duvidas, Checagens, Comum):
    """Uma revisão: uma área, uma imagem, um banco. O estado fica na pasta.

    Código da feição: sigla e fid. DL, DE e DS delimitadores legal, especial e de área sem dados; CL, CE e CS centroides; AL, AE e AS polígonos; LL llp_limite_legal_l; PA e UF, na 1.4; PC ponto de controle; H drenagem, M margem, R via, F ferrovia, C cerca, B barragem.
    """
    ESTADO = "revisao.json"

    def __init__(self, pasta, escala=None):
        self.pasta = os.path.abspath(pasta)
        os.makedirs(self.pasta, exist_ok=True)
        self.par, self.modelos = leia("parametros.json"), leia("modelo_limites.json")
        self.escala = escala or self.par["escala_padrao"]
        self.est = dict(area=None, crs=None, imagem=None, camadas={}, revisao={}, modelo="2.0", fontes=[], fontes_lidas=[], consultas=[], subfase=None, impressao=None, ap=[], prox=1, vistas={}, registro=[], feitas=[])
        self.f, self.sem_geometria, self._novos, self.X, self.H, self.B, self.orig, self.sig = {}, [], [], [], {}, {}, {}, SIG
        if os.path.exists(self._arq(self.ESTADO)):
            with open(self._arq(self.ESTADO), encoding="utf-8") as f:
                self.est.update(json.load(f))
            self.escala = escala or self.est.get("escala", self.escala)
            if self.est["camadas"] and all(QgsProject.instance().mapLayer(i) for i in self.est["camadas"].values()):
                self._carrega()

    # ============================================================== estado
    def _guardar(self, acao=None, **dados):
        if acao:
            self._registra(acao, dados)
        self._grava_estado()

    def _geo(self, k):
        return self.f[k]["g"]

    # ============================================================ preparo
    def definir(self, imagem=None, area=None, camadas=None, subfase_id=None):
        """Diz o que revisar.

        imagem: nome ou id da camada. area: camada de moldura (usa a seleção, se houver), [xmin, ymin, xmax, ymax] em graus, ou "tela".
        camadas: só se o nome no projeto não for o da EDGV ou se houver duas com o mesmo nome. Exemplo: {"drenagem": "meus_rios"}; os apelidos estão em dados/parametros.json.
        """
        if imagem:
            r = self._usa_imagem(imagem)
            if r:
                return r
        for n, ref in (camadas or {}).items():
            if n not in self.par["camadas"]:
                return dict(erro=f"Classe desconhecida: {n}.", classes=list(self.par["camadas"]))
            self.est["camadas"][self._n(n)] = self._camada(ref).id()
        for n in self.par["camadas"].values():
            c = self._id_camada(n)
            if c is not None:
                self.est["camadas"][n] = c.id()
        ref = next((c for s in ("DE", "CE", "LL", "DS", "AE") if (c := self._id_camada(self._n(SIG[s]))) is not None), None)
        if ref is None:
            return dict(erro="Não há camada de limite aberta no projeto.")
        self.est["modelo"] = "2.0" if "geocodigo" in ref.fields().names() else "1.4"
        if subfase_id is not None:
            self.est["subfase"] = int(subfase_id)
        if area is not None and not self._le_area(area):
            return dict(erro="Área vazia.")
        if not self.est["area"]:
            return dict(erro="Informe a area.")
        p, dono = QgsProject.instance(), ref.source().split("|")[0]
        self.est["revisao"] = {}
        for s in "pla":
            l = sorted(p.mapLayersByName(f"aux_revisao_{s}"), key=lambda c: c.source().split("|")[0] != dono)  # de preferência, a do mesmo banco
            if l:
                self.est["revisao"][s] = l[0].id()
        self._carrega()
        self.est["impressao"] = self._impressao()
        self._guardar("definir", modelo=self.est["modelo"], feicoes=len(self.f))
        return self.situacao()

    def criar_camadas_revisao(self, caminho):
        """Só para banco sem as camadas de revisão: cria aux_revisao_p, _l e _a num GeoPackage novo, à parte."""
        if os.path.exists(caminho):
            return dict(erro="O arquivo já existe.")
        T, campos = QMetaType.Type, QgsFields()
        for n, t in (("id", T.QString), ("geocodigo", T.QString), ("descricao", T.QString), ("subfase_id", T.Int), ("corrigido", T.Int), ("justificativa", T.QString), ("observacao", T.QString)):
            f = QgsField(n, t)
            if t == T.QString:
                f.setLength(255)
            campos.append(f)
        for i, (s, g) in enumerate((("p", QgsWkbTypes.Type.MultiPoint), ("l", QgsWkbTypes.Type.MultiLineString), ("a", QgsWkbTypes.Type.MultiPolygon))):
            o = QgsVectorFileWriter.SaveVectorOptions()
            o.driverName, o.layerName, o.layerOptions = "GPKG", f"aux_revisao_{s}", ["GEOMETRY_NAME=geom", "FID=fid"]
            if i:
                o.actionOnExistingFile = QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
            w = QgsVectorFileWriter.create(caminho, campos, g, QgsCoordinateReferenceSystem(GEO), QgsProject.instance().transformContext(), o)
            if w.hasError() != QgsVectorFileWriter.WriterError.NoError:
                raise RuntimeError(w.errorMessage())
            del w
            c = QgsVectorLayer(f"{caminho}|layername=aux_revisao_{s}", f"aux_revisao_{s}", "ogr")
            QgsProject.instance().addMapLayer(c)
            self.est["revisao"][s] = c.id()
        self._guardar("criar_camadas_revisao", caminho=caminho)
        return dict(caminho=caminho)

    def _carrega(self):
        """Lê as feições vizinhas e as de limite, e monta as faces."""
        self._ler_hospedeiras()
        self.B, self.f, self.sem_geometria = {}, {}, []
        for s, ap in SIG.items():
            n = self._n(ap)
            c = self._id_camada(n)
            if c is None or n not in self.modelo["camadas"]:
                continue
            d = self.B[s] = {}
            for f in self._feicoes(n):
                k, tp = f"{s}{f['fid']}", f["g"].type().value
                x = dict(f, k=k, cam=n, partes=[[tuple(q) for q in p] for p in partes_linha(f["g"])] if tp == 1 else [], valida=f["g"].isGeosValid())
                if tp == 0:
                    q = f["g"].centroid().asPoint()
                    x["p"] = (q.x(), q.y())
                    if not self._dentro(x["p"]) and self._borda(x["p"]) > .5:
                        continue
                elif tp == 2 and not x["valida"]:
                    x["g"] = f["g"].makeValid()
                d[k] = x
            self.sem_geometria += [(n, f.id(), f"{s}{f.id()}") for f in c.getFeatures() if not f.hasGeometry() or f.geometry().isEmpty()]
        self.f = {k: v for d in self.B.values() for k, v in d.items()}
        for x in FECHA_SD:
            self.f |= {k: dict(v, cam=self._n(FECHA_SD[x]), g=linha(v["pts"])) for k, v in self.H[x].items()}
        self._monta()

    def _impressao(self):
        """Impressão digital das camadas inteiras (geometria e atributos), para provar que nada mudou."""
        h = hashlib.sha256()
        for n in sorted(self.par["camadas"].values()):
            c = self._id_camada(n)
            if c is None:
                continue
            h.update(n.encode())
            for f in sorted(c.getFeatures(), key=lambda f: f.id()):
                h.update(repr((f.id(), [None if limpo(x) is None else str(x) for x in f.attributes()])).encode("utf-8"))
                h.update(bytes(f.geometry().asWkb()))
        return h.hexdigest()

    @staticmethod
    def _lugar(x):
        m = ponto_em(x["pts"], comprimento(x["pts"]) / 2)[0]
        return f'{x["reg"]} {m[0]:.0f} {m[1]:.0f}'

    def _por_ver(self):
        return [x for x in self.X if self._lugar(x) not in self.est["vistas"] and not (x["reg"] == "especial" and x["em"] and any(y["k"] == x["k"] and y["reg"] == "legal" for y in self.X))]

    def situacao(self):
        """Onde a revisão está e o que falta."""
        ap, km = self.est["ap"], collections.Counter()
        for x in self.X:
            km[f"{self._nome_x(x)} {'sobre ' + NOME_HOSP[x['em']] if x['em'] else 'com traçado próprio'}"] += comprimento(x["pts"]) / 1000
        s = dict(modelo=f'{self.modelo["modelo"]} {self.modelo["versao"]}', escala=self.escala, feicoes={self._n(SIG[k]): len(d) for k, d in self.B.items() if d}, km={k: round(v, 2) for k, v in km.items()}, fontes_lidas=self.est["fontes_lidas"],
                 camadas_revisao=sorted(self.est["revisao"]), flags=sum(x["sit"] == "flag" for x in ap), a_triar=len(self._abertos()), descartados=sum(x["sit"] == "descartado" for x in ap), limites_por_ver=len(self._por_ver()), checagens_feitas=self.est["feitas"])
        f = self.prerequisitos()["faltam"]
        if f:
            s["aviso_camadas"] = f"Não abertas: {', '.join(f)}. Se existem no banco e têm feições nesta área, abra-as: sem elas o limite que corre sobre a feição parece faltar."
        nao = [n for n in self._nossas() if self._id_camada(n) is None]
        if nao:
            s["aviso_limites"] = f"Camadas de limite que não estão abertas: {', '.join(nao)}."
        vazio = [self._n(SIG[k]) for k in ("AL", "AE", "AS") if k in self.B and not self.B[k]]
        if vazio:
            s["poligonos_vazios"] = f"{', '.join(vazio)}: sem polígonos na área. A DSG os constrói na validação, então isso não vira flag."
        if len(self.est["revisao"]) < 3:
            s["aviso"] = "Faltam camadas aux_revisao no projeto; veja criar_camadas_revisao(caminho)."
        return s

    # ======================================================= apontamentos
    @staticmethod
    def _centro(x):
        if x["tipo"] == "p":
            return tuple(x["geom"])
        if x["tipo"] == "l":
            return ponto_em(x["geom"], comprimento(x["geom"]) / 2)[0]
        return Comum._miolo(poligono([[tuple(q) for q in x["geom"]]]))

    def _entra(self, familia):
        """Troca os apontamentos da família de códigos, mantendo o que já foi decidido na triagem."""
        def ch(x):
            c = self._centro(x)
            return (x["cod"], tuple(sorted(x["fs"])), x.get("campo"), round(c[0] / 3), round(c[1] / 3))
        novos = [x for x in self._novos if x["tipo"] != "p" or self._dentro(x["geom"]) or self._borda(x["geom"]) <= 30]
        velhos = {ch(x): x for x in self.est["ap"] if x["cod"] in familia and x["origem"] == "regra"}
        self.est["ap"] = [x for x in self.est["ap"] if x["cod"] not in familia or x["origem"] != "regra"]
        for x in novos:
            v = velhos.get(ch(x))
            x = dict(x, geom=[list(q) for q in x["geom"]] if x["tipo"] != "p" else list(x["geom"]), origem="regra")
            if v:
                x.update(n=v["n"], sit=v["sit"], motivo=v.get("motivo"))
            else:
                x.update(n=self.est["prox"], sit="flag" if x["grav"] == "erro" else "triar")
                self.est["prox"] += 1
            self.est["ap"].append(x)
        c = collections.Counter((x["cod"], x["grav"]) for x in novos)
        self._novos = []
        return dict(erros=sum(x["grav"] == "erro" for x in novos), a_confirmar=sum(x["grav"] != "erro" for x in novos), por_codigo={f"{k} {g}": n for (k, g), n in sorted(c.items())})

    def _codigos(self, *letras):
        return {f"{l}{i:02d}" for l in letras for i in range(1, 20)}

    def _feito(self, n):
        if n not in self.est["feitas"]:
            self.est["feitas"].append(n)

    def verificar(self):
        """Tudo o que não depende de imagem nem de rede: linhas, faces, centroides, polígonos, linha da carta, área sem dados, atributos e pontos de controle."""
        self._carrega()
        self._novos = []
        self._ch_geometria()
        self._ch_linhas()
        self._ch_faces()
        self._ch_tipos()
        self._ch_poligonos()
        self._ch_sobras()
        self._ch_linha_carta()
        self._ch_sem_dados()
        self._ch_atributos()
        self._ch_pontos()
        self._ch_duvidas()
        r = self._entra(self._codigos("G", "D", "T", "P", "L", "S", "A", "K") | {"Q01"})
        self._feito("regras")
        self._guardar("verificar", **{k: r[k] for k in ("erros", "a_confirmar")})
        return r

    def conferir_fontes(self, fonte="ana", classe=None, camada=None, origem=None, rotulo=None, campos=None, tipo=None, url=None):
        """Compara territórios, nomes, tipos, geocódigos, população (Censo 2022) e traçado com uma fonte: "ana" (IBGE, ICMBio e FUNAI pela ANA), "osm", uma camada do projeto (camada= e classe=) ou um serviço WFS (url= e camada=). Chame uma vez por fonte. Tudo vai para a triagem.

        Com camada=, diga origem= "oficial", "carta" (carta antiga do Exército) ou "outra". No atributo em que duas fontes discordam, só a que manda mais aponta: oficial, carta antiga, não oficial. "osm" é só consulta: aponta território e atributo como dúvida, nunca o traçado."""
        try:
            if camada:
                if classe not in ("municipio", "uf", "pais", "ti", "uc", "especial"):
                    return dict(erro='Diga a classe: "municipio", "uf", "pais", "ti", "uc" ou "especial".')
                ordem = self._origem(origem)
                if ordem is None:
                    return dict(erro='Diga a origem da camada: "oficial", "carta" (carta antiga do Exército) ou "outra".')
                c = self._wfs(url, camada) if url else self._camada(camada)
                if e_osm(rotulo, c.name(), c.source()):
                    ordem = OUTRA
                rot = rotulo or c.name()
                novos = self._da_camada(c, classe, rot, campos, tipo)
            elif fonte == "ana":
                novos, rot, ordem = self._ana(), "ANA/SNIRH", OFICIAL
            elif fonte == "osm":
                (novos, _), rot, ordem = self._osm(), "OpenStreetMap", OUTRA
            else:
                return dict(erro='Fonte desconhecida. Use "ana", "osm" ou camada=.')
        except RuntimeError as x:
            return dict(erro=str(x), dica="Sem internet, abra a camada no projeto e use camada=.")
        sem_pop = self._poe_censo(novos)
        l = [dict({k: v for k, v in t.items() if k != "g"}, wkt=t["g"].asWkt(2)) for t in novos]
        ufs = {t["uf"] for t in l if t["reg"] == "legal" and t["nivel"] == 3 and t.get("uf")}
        if ufs and not any(t["reg"] == "legal" and t["nivel"] == 2 for t in l):  # a malha municipal também dá as UFs
            l += [dict(reg="legal", nivel=2, classe="uf", nome=UF[u][1], uf=u, geocodigo=str(u), fonte=rot, wkt=une([t["g"] for t in novos if t.get("uf") == u and t["reg"] == "legal"]).asWkt(2)) for u in sorted(ufs)]
        self.est["fontes"] = [x for x in self.est["fontes"] if (x["fonte"], x["classe"]) not in {(t["fonte"], t["classe"]) for t in l}] + l
        for t in l:
            t["ordem"] = ordem
        cl = [classe] if camada else ["municipio", "uf", "uc", "ti"]
        self.est["consultas"] += [[rot, c] for c in cl if [rot, c] not in self.est["consultas"]]
        if rot not in self.est["fontes_lidas"]:
            self.est["fontes_lidas"].append(rot)
        self._novos = []
        if not hasattr(self, "ditas"):
            self.verificar()
            self._novos = []
        self._ch_fontes()
        r = self._entra(self._codigos("F"))
        self._feito("fontes")
        self._guardar("conferir_fontes", fonte=rot, territorios=len(novos), **{k: r[k] for k in ("erros", "a_confirmar")})
        return dict(territorios_na_fonte=[t["nome"] for t in novos], **r, **({"populacao": sem_pop.replace("Fica vazia", "Não foi conferida")} if sem_pop else {}))

    # ============================================================ triagem
    @staticmethod
    def _chave(x):
        """Apontamentos sobre o mesmo atributo da mesma feição são uma pergunta só."""
        return f'{x["fs"][0]}/{x["campo"]}' if x.get("campo") and x["fs"] else x["n"]

    def _abertos(self):
        ja, out = {self._chave(x) for x in self.est["ap"] if x["sit"] == "flag"}, collections.OrderedDict()
        for x in self.est["ap"]:
            if x["sit"] == "triar" and self._chave(x) not in ja:
                out.setdefault(self._chave(x), []).append(x)
        return list(out.values())

    def _tracos(self):
        cor = dict(legal={1: "#ff2020", 2: "#ff2fd0", 3: "#ffd400", 4: "#ffffff"}, especial="#30ff60", semdados="#ff8c00")
        out = []
        for t in self.est["fontes"]:  # linha da fonte, fina
            g = QgsGeometry.fromWkt(t["wkt"])
            out += [(a, "#ffffff", 1.0, False) for p in partes_area(g) for a in p]
        for x in sorted(self.X, key=lambda x: ("semdados", "legal", "especial").index(x["reg"])):
            out.append((x["pts"], cor["legal"][x["nivel"]] if x["reg"] == "legal" else cor[x["reg"]], 5.0 if x["reg"] == "semdados" else 3.0, x["em"] is not None))
        return out

    def _placas(self):
        out = []
        for s, c in (("CL", "#ffb0ff"), ("CE", "#60ff90"), ("CS", "#ffa040"), ("PC", "#40c8ff")):
            out += [(f["p"], f"{k} {(f['at'].get('nome') or f['at'].get('cod_ponto') or '')[:34]}", c) for k, f in self.B.get(s, {}).items()]
        return out

    def triagem(self, pagina=1, ns=None, colunas=3, linhas=4, px=300):
        """Painel com os apontamentos a confirmar: à esquerda a imagem limpa, à direita com os limites (vermelho internacional, rosa estadual, amarelo municipal, verde especial, laranja área sem dados), a linha da fonte (branca fina) e o alvo em azul-claro grosso. Olhe e chame confirmar() ou descartar()."""
        l = [[x] for x in self.est["ap"] if x["n"] in ns] if ns else self._abertos()
        if not l:
            return dict(a_triar=0)
        casos, base = [], self._tracos()
        for g in l:
            x = g[0]
            pts = [tuple(x["geom"])] if x["tipo"] == "p" else [tuple(q) for q in x["geom"]]
            c, lado = self._quadro(pts, 500, 12000)
            r = lado / 40
            alvo = pts if len(pts) > 1 else [(pts[0][0] + r * math.cos(a / 10 * math.pi), pts[0][1] + r * math.sin(a / 10 * math.pi)) for a in range(21)]
            casos.append((f"n {x['n']}  {x['cod']}", c, lado, alvo))
        arq, _ = self._folha(casos, "triagem", pagina, lambda a: base + [(a, "#40e0ff", 5.0, False)], colunas, linhas, px)
        k = colunas * linhas
        return dict(arquivo=arq, paginas=math.ceil(len(l) / k), a_triar=len(l), itens=[dict(n=g[0]["n"], cod=g[0]["cod"], feicoes=g[0]["fs"][:4], desc="; ".join(dict.fromkeys(y["desc"] for y in g))) for g in l[(pagina - 1) * k:pagina * k]])

    def _decide(self, ns, sit, motivo):
        ns = {ns} if isinstance(ns, int) else set(ns)
        ch = {self._chave(x) for x in self.est["ap"] if x["n"] in ns}
        ach = [x for x in self.est["ap"] if x["n"] in ns or x["sit"] == "triar" and self._chave(x) in ch]
        for x in ach:
            x.update(sit=sit, motivo=motivo)
        self._guardar("confirmar" if sit == "flag" else "descartar", numeros=sorted(x["n"] for x in ach), motivo=motivo)
        return dict(alterados=len(ach), nao_achados=sorted(ns - {x["n"] for x in ach}), a_triar=len(self._abertos()))

    def confirmar(self, ns, descricao=None):
        """É erro: vira flag. descricao troca o texto, se você souber dizer melhor o que o corretor deve fazer."""
        r = self._decide(ns, "flag", "conferido na imagem")
        if descricao:
            for x in self.est["ap"]:
                if x["n"] in ({ns} if isinstance(ns, int) else set(ns)):
                    x["desc"] = descricao
            self._guardar()
        return r

    def descartar(self, ns, motivo):
        """Não é erro. O motivo vai para o relatório. Serve também para uma flag de regra que a imagem desmente."""
        if not str(motivo or "").strip():
            return dict(erro="Diga o motivo.")
        return self._decide(ns, "descartado", motivo)

    def apontar(self, descricao, ponto=None, linha=None, area=None, vista=None, feicoes=(), campo=None):
        """Flag do que você viu na imagem e nenhuma regra pegou. Use um de: ponto, linha ou area.

        Com vista, as coordenadas são pixels do arquivo de ver(); sem vista, são UTM.
        """
        dado = [(t, g) for t, g in (("p", ponto), ("l", linha), ("a", area)) if g is not None]
        if len(dado) != 1:
            return dict(erro="Informe só um: ponto, linha ou area.")
        t, g = dado[0]
        g = [self._coord(g, vista)] if t == "p" else [self._coord(q, vista) for q in g]
        if t == "l" and len(g) < 2 or t == "a" and len(g) < 3:
            return dict(erro="Pontos de menos.")
        if t == "a" and g[0] != g[-1]:
            g.append(g[0])
        if not any(self._dentro(q) or self._borda(q) < 1 for q in g):
            return dict(erro="Fora da área de revisão.")
        onde = QgsGeometry.fromPointXY(QgsPointXY(*g[0])) if t == "p" else QgsGeometry.fromPolylineXY([QgsPointXY(*q) for q in g]) if t == "l" else poligono([g])
        longe = {k: round(self._geo(k).distance(onde)) for k in feicoes if k in self.f and self._geo(k).distance(onde) > 150}
        if longe:
            return dict(erro="A feição citada está longe do lugar apontado; confira a vista usada.", distancia_m=longe)
        n = self.est["prox"]
        self.est["prox"] += 1
        self.est["ap"].append(dict(n=n, cod="V01", grav="erro", tipo=t, geom=list(g[0]) if t == "p" else [list(q) for q in g], fs=list(feicoes), campo=campo, desc=descricao, sit="flag",
                                   origem="olho", motivo="visto na imagem"))
        self._guardar("apontar", n=n, descricao=descricao)
        return dict(n=n)

    # ============================================================== visão
    def ver_limites(self, pagina=1, passo=1500.0, colunas=3, linhas=3, px=330, tudo=False):
        """Folha dos limites que faltam ver, em quadros de até 1,5 km: à esquerda a imagem limpa, à direita com os limites; tracejado corre sobre uma feição. Olhe se a linha acompanha o que devia (meio do rio, eixo da via, cerca). Depois de olhar todas as páginas, chame marcar_vistos(). O que estiver errado e nenhuma regra pegou, aponte com apontar()."""
        casos, base = [], self._tracos()
        for x in self.X if tudo else self._por_ver():
            L = comprimento(x["pts"])
            n = max(1, math.ceil(L / passo))
            for i in range(n):
                c, lado = self._quadro([ponto_em(x["pts"], L * (i + j / 8) / n)[0] for j in range(9)], 300, 2500)
                casos.append((f"{x['k']}{f' {i + 1}/{n}' if n > 1 else ''} {self._nome_x(x)}, {NOME_HOSP[x['em']] if x['em'] else 'próprio'}", c, lado, None))
        arq, lote = self._folha(casos, "limites", pagina, lambda _: base, colunas, linhas, px)
        return dict(arquivo=arq, paginas=math.ceil(len(casos) / (colunas * linhas)), quadros=[x[0] for x in lote])

    def marcar_vistos(self, ks="todos", observacao=""):
        """Registra os limites que você olhou de verdade: "todos" ou os códigos das feições, como ["DL3", "H12"]."""
        for x in self.X:
            if ks == "todos" or x["k"] in ([ks] if isinstance(ks, str) else ks):
                self.est["vistas"][self._lugar(x)] = observacao or "conferido"
        self._guardar("marcar_vistos", limites=ks, observacao=observacao)
        return dict(por_ver=[x["k"] for x in self._por_ver()][:30])

    def ver(self, x=None, janela=None, centro=None, lado=None, vetor=True, px=1000):
        """Imagem de uma feição (x="DL7"), de um apontamento (x=12), de uma janela, de um centro em metros ou da área inteira. Os pixels do arquivo servem de ponto=, linha= ou area=, com vista=, em apontar().

        Placa branca: flag já feita. vetor=False dá a imagem limpa.
        """
        if isinstance(x, int):
            a = next((a for a in self.est["ap"] if a["n"] == x), None)
            if not a:
                return dict(erro=f"Apontamento {x} não existe.")
            centro, l = self._quadro([tuple(a["geom"])] if a["tipo"] == "p" else a["geom"], 500, 30000)
            lado = lado or l * 1.1
        elif x:
            if x not in self.f:
                return dict(erro=f"{x} não existe.")
            b = self.f[x]["g"].intersection(self._area()).boundingBox()
            centro, lado = (b.center().x(), b.center().y()), lado or max(500.0, 1.15 * max(b.width(), b.height()))
        flags = [(self._centro(a), f"{a['n']} {a['cod']}", "#ffffff") for a in self.est["ap"] if a["sit"] == "flag"]
        return self._vista(janela, centro, lado, vetor, px, self._tracos(), self._placas() + flags)

    # ============================================================ gravação
    def _montar(self):
        """Apontamentos aceitos -> flags. Os de atributo da mesma feição viram um ponto só."""
        out, por = [], collections.OrderedDict()
        ja = {self._chave(x) for x in self.est["ap"] if x["sit"] == "flag"}
        for x in self.est["ap"]:
            if x["sit"] == "descartado" or x["sit"] == "triar" and self._chave(x) in ja:
                continue
            duvida = x["sit"] == "triar"
            if x.get("campo") and x["fs"] and x["tipo"] == "p":
                por.setdefault((x["fs"][0], duvida), []).append(x)
            else:
                out.append((x["tipo"], x["geom"], [x], duvida))
        for (_, duvida), l in por.items():
            l.sort(key=lambda x: (x["cod"] == "A03", x["cod"]))  # o "incomum" por último: a fonte explica melhor
            campos, ficam = set(), []
            for x in l:  # um texto por atributo: a regra vem antes da comparação
                if x["campo"] not in campos or x["origem"] == "olho":
                    campos.add(x["campo"])
                    ficam.append(x)
            lote, tam = [], 0
            for x in ficam:
                if lote and tam + len(x["desc"]) > 190:
                    out.append(("p", lote[0]["geom"], lote, duvida))
                    lote, tam = [], 0
                lote.append(x)
                tam += len(x["desc"]) + 3
            out.append(("p", lote[0]["geom"], lote, duvida))
        return out

    def _nome_pasta(self):
        return os.path.basename(self.pasta).replace(" ", "_")[:40]

    def gravar_flags(self, mesmo_com_pendencias=False, salvar=False):
        """Escreve as flags em aux_revisao_p, _l e _a, em edição, para o operador conferir e salvar.

        Regravar troca só as flags deste agente que o corretor ainda não tocou. Não mexe em flag de outra pessoa.
        """
        s = self.situacao()
        pend = {k: s[k] for k in ("a_triar", "limites_por_ver") if s[k]}
        falta = [x for x in ("regras", "fontes") if x not in self.est["feitas"]]
        if falta:
            pend["checagens_por_fazer"] = falta
        if pend and not mesmo_com_pendencias:
            return dict(erro="A revisão não terminou; conclua ou chame com mesmo_com_pendencias=True e explique ao operador.", pendencias=pend)
        if len(self.est["revisao"]) < 3:
            return dict(erro="Faltam camadas aux_revisao_p, _l ou _a.")
        antes = self._impressao()
        feitas, novas, tirou, tratadas = collections.Counter(), collections.defaultdict(list), 0, set()
        cams = {t: self._camada(i) for t, i in self.est["revisao"].items()}
        for t, c in cams.items():
            if not c.isEditable() and not c.startEditing():
                return dict(erro=f"A camada {c.name()} não aceita edição.")
        for t, c in cams.items():
            sai = []
            for f in c.getFeatures():
                m = re.match(rf"{MARCA} \[(.*?)\]", str(limpo(f["observacao"]) or ""))
                if m and m.group(1) == self._nome_pasta():
                    if limpo(f["corrigido"]) in (1, True) or limpo(f["justificativa"]):
                        tratadas.add((t, str(f["descricao"])))
                    else:
                        sai.append(f.id())
            c.beginEditCommand("Agente revisor de limites")
            c.deleteFeatures(sai)
            tirou += len(sai)
        for t, geom, l, duvida in self._montar():
            c, fs = cams[t], list(dict.fromkeys(v for x in l for v in x["fs"]))
            desc = ("Confirmar: " if duvida else "") + "; ".join(x["desc"] for x in l)
            desc = desc if len(desc) <= 255 else desc[:252] + "..."
            if (t, desc) in tratadas:
                continue
            g = QgsGeometry.fromPointXY(QgsPointXY(*geom)) if t == "p" else linha(geom) if t == "l" else poligono([geom])
            g.transform(self._tr(self.est["crs"], c.crs()))
            if QgsWkbTypes.isMultiType(c.wkbType()):
                g.convertToMultiType()
            f = QgsFeature(c.fields())
            f.setGeometry(g)
            u = str(uuid.uuid4())
            onde = ", ".join(f'{self.f[v]["cam"]} {self.f[v]["fid"]}' if v in self.f else v for v in fs[:4])
            vals = dict(id=u, geocodigo=u, descricao=desc, subfase_id=self.est["subfase"], corrigido=2,
                        observacao=(f"{MARCA} [{self._nome_pasta()}] {'+'.join(sorted({x['cod'] for x in l}))}" + (f" em {onde}" if fs else ""))[:255])
            for k, v in vals.items():
                i = c.fields().indexOf(k)
                if i >= 0 and v is not None:
                    f.setAttribute(i, False if k == "corrigido" and c.fields()[i].type() == QMetaType.Type.Bool else v)
            novas[t].append(f)
            feitas[c.name()] += 1
        for t, c in cams.items():
            ok = c.addFeatures(novas[t]) if novas[t] else True
            c.endEditCommand()
            if not ok:
                return dict(erro=f"O QGIS recusou as flags em {c.name()}.")
            if salvar and not c.commitChanges():
                return dict(erro=f"Falha ao salvar {c.name()}.", detalhe=c.commitErrors())
            c.triggerRepaint()
        intacta = self._impressao() == antes
        self._guardar("gravar_flags", flags=dict(feitas), salvo=salvar, pendencias=pend, camadas_intactas=intacta)
        return dict(flags=dict(feitas), total=sum(feitas.values()), substituidas=tirou, salvo=salvar, pendencias=pend, vetores_intactos=intacta,
                    mudou_desde_o_inicio=antes != self.est["impressao"], relatorio=self.relatorio())

    def relatorio(self):
        """relatorio_revisao.md na pasta de trabalho."""
        s, ap = self.situacao(), self.est["ap"]
        t = ["# Relatório da revisão de limites, áreas sem dados e pontos de controle", "", f'Modelo: {s["modelo"]}. Escala: 1:{self.escala:,}'.replace(",", ".") + f'. Sistema de trabalho: {self.est["crs"]}. Área: {dec(self._area().area() / 1e6, 2)} km².',
             self._nota_imagem(), "Feições: " + ", ".join(f"{k} {n}" for k, n in s["feicoes"].items()) + ".", "Limites, em km: " + (", ".join(f"{k} {dec(n, 2)}" for k, n in s["km"].items()) or "nenhum") + ".",
             f'Fontes consultadas: {", ".join(s["fontes_lidas"]) or "nenhuma"}. Limites por olhar: {s["limites_por_ver"]}. Checagens feitas: {", ".join(s["checagens_feitas"]) or "nenhuma"}.']
        t += [s[k] for k in ("aviso_camadas", "aviso_limites", "poligonos_vazios") if k in s]
        t += ["As camadas de limite, hidrografia, vias e cercas não foram alteradas pelo revisor.", "", "## Flags", "", "| Nº | Camada | Código | Feição | O que está errado | Como foi achado |", "|---|---|---|---|---|---|"]

        def como(x):
            return "visto na imagem" if x["origem"] == "olho" else "regra" if x["grav"] == "erro" else "indicado por regra, conferido" if x["sit"] == "flag" else "regra, sem conferência"
        for x in ap:
            if x["sit"] != "descartado":
                t.append(f'| {x["n"]} | aux_revisao_{x["tipo"]} | {x["cod"]} | {", ".join(x["fs"][:8])} | {"Confirmar: " if x["sit"] == "triar" else ""}{x["desc"].replace("|", "/")} | {como(x)} |')
        fora = [x for x in ap if x["sit"] == "descartado"]
        t += ["", "Código da feição: DL, DE e DS delimitadores legal, especial e de área sem dados; CL, CE e CS centroides; AL, AE e AS polígonos; LL llp_limite_legal_l; PA país e UF, na 1.4; PC ponto de controle; H drenagem, M margem, R via, F ferrovia, C cerca, B barragem; depois o fid.",
              "Erros de atributo da mesma feição ficam juntos num ponto só na camada.", "", "## Indicações descartadas", ""]
        t += [f'- {x["cod"]}, {", ".join(x["fs"][:4]) or "-"}: {x["desc"]}. Motivo: {x["motivo"]}' for x in fora] or ["Nenhuma."]
        with open(self._arq("relatorio_revisao.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(t) + "\n")
        return self._arq("relatorio_revisao.md")
