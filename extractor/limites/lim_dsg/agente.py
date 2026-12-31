# -*- coding: utf-8 -*-
"""Operações que o agente chama no QGIS. Toda função devolve um dicionário curto."""
import collections
import datetime
import json
import math
import os
import re
import uuid

import numpy as np
from qgis.core import QgsCoordinateReferenceSystem, QgsEditorWidgetSetup, QgsField, QgsFields, QgsGeometry, QgsPointXY, QgsProject, QgsVectorFileWriter, QgsVectorLayer, QgsWkbTypes
from qgis.PyQt.QtCore import QMetaType

from .base import GEO, TESTE, leia, matriz
from .casar import Casador, casa, medida
from .comum import DISPUTADOS, HOSP, NIVEL, NOME_HOSP, NOME_ORIGEM, NOME_T, OFICIAL, OUTRA, PAISES, TIPO, UF, Comum, dec, e_osm, grande, inteiro, nucleo, r1, simples
from .geometria import comprimento, indice, linha, partes_area, partes_linha, poligono, ponto, ponto_em, une
from .gravacao import Gravacao
from .rotinas import Rotinas
from .contrato import Contrato

SEM_OSM = "O OpenStreetMap não é fonte do banco, por causa da licença: a geometria dele não é copiada. Use consultar_osm() para tirar dúvida, peça a fonte oficial ou desenhe pela imagem."
COPIA = "Os pontos repetem os vértices do OpenStreetMap. Desenhe pelo que a imagem mostra: o OSM é só referência."


class Limites(Contrato, Gravacao, Rotinas, Comum):
    """Uma tarefa: uma área, uma imagem e um banco. O estado fica na pasta de trabalho.

    Códigos: T é território (país, UF, município, terra indígena, unidade de conservação, área militar, área sem dados); P é trecho de limite; X é região fora de todos os territórios legais (outro país ou mar); C é ponto de controle.
    """
    def _onde(self, k):
        if k in self.est["T"]:
            q = self._g(self.est["T"][k]).intersection(self._area()).pointOnSurface().asPoint()
            return (q.x(), q.y())
        x = self.est["P"].get(k) or self.est["C"].get(k)
        return x and self._meio_de(x.get("pts") or x.get("p"))

    def _camadas_gravadas(self):
        return [self._id_camada(n) for n in self._nossas() + [self._n("ponto_controle")]]

    TRABALHO = ("T", "P", "X", "C", "ordens", "prox", "justificados", "editou")

    def __init__(self, pasta, escala=None):
        self.pasta = os.path.abspath(pasta)
        os.makedirs(self.pasta, exist_ok=True)
        self.par, self.modelos = leia("parametros.json"), leia("modelo_limites.json")
        self.escala = escala or self.par["escala_padrao"]
        self.est = dict(area=None, crs=None, imagem=None, camadas={}, modelo="2.0", vistas={}, registro=[], T={}, P={}, X={}, C={}, ordens={}, prox=dict(T=1, P=1, X=1, C=1), fontes_lidas=[], avisos_fonte={}, justificados=[], editou=False,
                        gravados=[], corretor=False, inicio=None)
        self.H, self.orig = None, {}
        if os.path.exists(self._arq(self.ESTADO)):
            with open(self._arq(self.ESTADO), encoding="utf-8") as f:
                self.est.update(json.load(f))
            self.escala = escala or self.est.get("escala", self.escala)

    # ============================================================== estado
    def _guardar(self, acao=None, **dados):
        if acao:
            self._registra(acao, dados)
        self._grava_estado()
        self._mostra()

    def _antes(self):
        """Guarda o trabalho para desfazer(). Chame antes de mudar."""
        d = self._arq("desfazer")
        os.makedirs(d, exist_ok=True)
        fila = sorted(x for x in os.listdir(d) if x.endswith(".json"))
        for v in fila[:-19]:
            os.remove(os.path.join(d, v))
        n = f"{int(fila[-1][:6]) + 1 if fila else 1:06d}.json"
        with open(os.path.join(d, n), "w", encoding="utf-8") as f:
            json.dump({k: self.est[k] for k in self.TRABALHO}, f, ensure_ascii=False)

    def desfazer(self):
        """Volta um passo de decisão. Não desfaz gravar(): para isso use o desfazer do QGIS, camada por camada, antes de salvar."""
        d = self._arq("desfazer")
        fila = sorted(x for x in os.listdir(d) if x.endswith(".json")) if os.path.isdir(d) else []
        if not fila:
            return dict(erro="Nada para desfazer.")
        a = os.path.join(d, fila[-1])
        with open(a, encoding="utf-8") as f:
            self.est.update(json.load(f))
        os.remove(a)
        self._guardar("desfazer")
        return dict(territorios=len(self.est["T"]), trechos=len(self.est["P"]), restam=len(fila) - 1)

    def _novo(self, letra, x):
        k = f"{letra}{self.est['prox'][letra]}"
        self.est["prox"][letra] += 1
        self.est[letra][k] = x
        return k

    def _g(self, t):
        return QgsGeometry.fromWkt(t["wkt"])

    def _prepara(self):
        """Relê as feições vizinhas (o operador pode tê-las mudado entre uma chamada e outra)."""
        if self.H is None:
            self._ler_hospedeiras()

    def tipos(self):
        """Domínios desta subfase, com o nome da EDGV Topo."""
        d = {}
        for cam, campo in (("centroide_limite_especial_p", "tipo"), ("llp_limite_legal_l", "tipo"), ("llp_ponto_controle_p", "tipo"), ("llp_ponto_controle_p", "tipo_ref"), ("llp_ponto_controle_p", "situacao_marco"), ("llp_ponto_controle_p", "sistema_geodesico"), ("llp_ponto_controle_p", "referencial_altim")):
            d[f"{cam}.{campo}"] = next(a for a in self._atributos(cam) if a["nome"] == campo)["valores"]
        return d

    # ============================================================= preparo
    def definir(self, imagem=None, area=None, camadas=None, modelo=None):
        """Diz com que imagem, área e camadas trabalhar.

        imagem: nome ou id da camada. area: [xmin, ymin, xmax, ymax] em graus, camada de moldura (usa a seleção) ou "tela".
        camadas: só se o nome no projeto não for o da EDGV ou se houver duas com o mesmo nome. Exemplo: {"drenagem": "meus_rios"}; os apelidos estão em dados/parametros.json.
        modelo: "2.0" ou "1.4", só se nenhuma camada da EDGV estiver aberta.
        """
        if imagem:
            r = self._usa_imagem(imagem)
            if r:
                return r
        if area is not None:
            velha = self.est["area"]
            if not self._le_area(area):
                return dict(erro="Área vazia.")
            if velha and velha != self.est["area"] and self.est["T"]:
                self.est["area"], self._a = velha, None
                return dict(erro="Esta pasta já tem trabalho de outra área: use outra pasta.")
        for n, ref in (camadas or {}).items():
            if n not in self.par["camadas"]:
                return dict(erro=f"Classe desconhecida: {n}.", classes=list(self.par["camadas"]))
            self.est["camadas"][self._n(n)] = self._camada(ref).id()
        ref = None
        for n in self.par["camadas"].values():  # fixa a camada, para não trocar se outra de mesmo nome abrir depois
            c = self._id_camada(n)
            if c is not None:
                self.est["camadas"][n] = c.id()
                ref = ref or c
        if modelo or ref is not None:
            self.est["modelo"] = modelo or ("2.0" if "geocodigo" in ref.fields().names() else "1.4")
        self.H = None
        self.est["inicio"] = self.est["inicio"] or datetime.datetime.now().isoformat(timespec="seconds")
        self._guardar("definir", imagem=imagem, camadas=camadas)
        return self.situacao()

    def criar_camadas(self, caminho=None):
        """Cria as camadas de limite que faltam e as de aux_revisao. Sem caminho, no mesmo GeoPackage da drenagem ou das vias; num banco do servidor, só as que ele já tem servem."""
        ref = next((c for c in (self._id_camada(self._n(n)) for n in HOSP.values()) if c is not None), None)
        if not caminho:
            if ref is None or ref.providerType() != "ogr":
                return dict(erro="Dê o caminho de um .gpkg para as camadas novas.")
            caminho = ref.source().split("|")[0]
        txt = "varchar(255)"
        ident = [("id", txt)] + ([("geocodigo", txt)] if self.novo else [])
        W = dict(p=QgsWkbTypes.Type.MultiPoint, l=QgsWkbTypes.Type.MultiLineString, a=QgsWkbTypes.Type.MultiPolygon)
        planos = [(n, W[c["geom"]], ident + [(a["nome"], a["tipo"]) for a in c["atributos"]] + [("observacao", txt)]) for n, c in self.modelo["camadas"].items()]
        planos += [(f"aux_revisao_{s}", W[s], ident + [("descricao", txt), ("subfase_id", "integer"), ("corrigido", "smallint"), ("justificativa", txt), ("observacao", txt)]) for s in "pla"]
        feitas = []
        for nome, geom, cs in planos:
            if self._id_camada(nome) is not None:
                continue
            u = f"{caminho}|layername={nome}"
            if not (os.path.exists(caminho) and QgsVectorLayer(u, nome, "ogr").isValid()):
                fs = QgsFields()
                for n, t in cs:
                    c = QgsField(n, TIPO[t.split("(")[0]])
                    if t.startswith("varchar"):
                        c.setLength(255)
                    fs.append(c)
                o = QgsVectorFileWriter.SaveVectorOptions()
                o.driverName, o.layerName, o.fileEncoding, o.layerOptions = "GPKG", nome, "UTF-8", ["GEOMETRY_NAME=geom", "FID=fid"]
                if os.path.exists(caminho):
                    o.actionOnExistingFile = QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
                w = QgsVectorFileWriter.create(caminho, fs, geom, QgsCoordinateReferenceSystem(GEO), QgsProject.instance().transformContext(), o)
                if w.hasError() != QgsVectorFileWriter.WriterError.NoError:
                    raise RuntimeError(w.errorMessage())
                del w
                feitas.append(nome)
            c = QgsVectorLayer(u, nome, "ogr")
            if nome in self.modelo["camadas"]:
                com = [a for a in self._atributos(nome) if a.get("valores")]
                for a in com:
                    c.setEditorWidgetSetup(c.fields().indexOf(a["nome"]), QgsEditorWidgetSetup("ValueMap", {"map": [{f"{n} ({k})": k} for k, n in a["valores"].items()]}))
                if com and nome in feitas:
                    c.saveStyleToDatabase("dominios", "Nomes dos domínios da EDGV Topo na tabela", True, "")
            QgsProject.instance().addMapLayer(c)
            self.est["camadas"][nome] = c.id()
        self._guardar("criar_camadas", caminho=caminho, novas=feitas)
        return dict(caminho=caminho, criadas=feitas, abertas=[p[0] for p in planos])

    def situacao(self):
        """Onde a tarefa está e o que falta."""
        d = dict(modelo=f'{self.modelo["modelo"]} {self.modelo["versao"]}', escala=self.escala, sistema=self.est["crs"], imagem=self.est["imagem"] or "falta: abra no projeto a imagem local ou o WMS e chame definir(imagem=...)", **({"aviso_imagem": TESTE} if self.est.get("teste") else {}), camadas={k: bool(v) for k, v in self.prerequisitos().items() if k != "faltam"})
        if not self.est["area"]:
            return d
        T = self.est["T"]
        d.update(fontes_lidas=self.est["fontes_lidas"], territorios=dict(collections.Counter(self._classe(t) for t in T.values() if t["sit"] == "aceita")), por_decidir=[k for k, t in T.items() if t["sit"] == "proposta"],
                 fora_de_tudo_por_decidir=[k for k, x in self.est["X"].items() if not x["o_que"]], trechos=len(self.est["P"]), trechos_por_ver=len(self._por_ver()), pontos_de_controle=len(self.est["C"]))
        f = self.prerequisitos()["faltam"]
        if f:
            d["aviso"] = f"Não estão abertas: {', '.join(f)}. O limite que corre sobre uma feição fica gravado nela; sem a camada ele é traçado à parte, repetindo a feição. Se não existem na área, siga e diga isso no relatório."
        return d

    def _classe(self, t):
        if t["reg"] == "legal":
            return NOME_T[t["nivel"]]
        if t["reg"] == "semdados":
            return "área sem dados"
        return self._dominio(t["tipo"])

    def _dominio(self, n):
        return next(a for a in self._atributos("centroide_limite_especial_p") if a["nome"] == "tipo")["valores"].get(str(n), f"tipo {n}")

    # ============================================================= fontes
    def fontes(self, fonte="ana", classe=None, camada=None, origem=None, rotulo=None, campos=None, tipo=None, url=None):
        """Lê territórios de uma fonte. Pode chamar várias vezes: o que se repete vira conferência entre fontes.

        fonte="ana": municípios do IBGE, UCs do ICMBio (sem APA) e terras indígenas da FUNAI, publicados pela ANA.
        Nos atributos manda a fonte oficial, depois a carta antiga do Exército, depois as não oficiais, seja qual for a ordem de leitura. O OpenStreetMap não entra aqui: veja consultar_osm().
        camada="nome": camada de polígonos do projeto, com origem= "oficial" (IBGE, ICMBio, FUNAI, INCRA, órgão estadual), "carta" (carta antiga do Exército) ou "outra", e classe= "municipio", "uf", "pais", "ti", "uc" ou "especial"; campos={"nome": "campo", "geocodigo": ..., "uf": ..., "categoria": ...} só se o programa não achar; tipo= código da EDGV se todas são do mesmo tipo.
        url="https://.../ows", camada="Espaco:camada": abre do serviço WFS, só na área.
        """
        if not self.est["area"]:
            return dict(erro="Chame definir() com a área antes.")
        self._area()
        try:
            if camada:
                if classe not in ("municipio", "uf", "pais", "ti", "uc", "especial"):
                    return dict(erro='Diga a classe: "municipio", "uf", "pais", "ti", "uc" ou "especial".')
                ordem = self._origem(origem)
                if ordem is None:
                    return dict(erro='Diga a origem da camada: "oficial", "carta" (carta antiga do Exército) ou "outra".')
                c = self._wfs(url, camada) if url else self._camada(camada)
                fonte = rotulo or c.name()
                if e_osm(fonte, c.name(), c.source()):
                    return dict(erro=SEM_OSM)
                novos = self._da_camada(c, classe, fonte, campos, tipo)
            elif fonte == "ana":
                novos, fonte, ordem = self._ana(), "ANA/SNIRH", OFICIAL
            elif fonte == "osm":
                return dict(erro=SEM_OSM)
            else:
                return dict(erro='Fonte desconhecida. Use "ana" ou camada=.')
        except RuntimeError as x:
            return dict(erro=str(x), dica="Sem internet, abra a camada no projeto e use camada=.")
        sem_pop = self._poe_censo(novos)
        self._antes()
        entram, conferem, fora = [], [], []
        for t in novos:
            g = t.pop("g")
            t.update(wkt=g.asWkt(3), sit="proposta", motivo=None, aprox=1, ordem=ordem)
            t["donos"] = {a: [OFICIAL, t["populacao_fonte"]] if a == "populacao" and str(t.get("populacao_fonte")).startswith("Censo") else [ordem, fonte] for a in DISPUTADOS if t.get(a)}
            if t["reg"] == "legal" and t["nivel"] == 3 and not self.novo:
                t = dict(t, classe="uf", nivel=2, nome=UF[t["uf"]][1] if t["uf"] else t["nome"], geocodigo=str(t["uf"] or ""), populacao=None, da_malha=True)
                igual = next((k for k, o in self.est["T"].items() if o["reg"] == "legal" and o["nivel"] == 2 and o["uf"] == t["uf"]), None)
                if igual:  # na 1.4 não há município: os municípios da mesma UF viram a UF
                    o = self.est["T"][igual]
                    if o.get("da_malha") and o["fonte"] == t["fonte"]:
                        o["wkt"] = une([self._g(o), g]).asWkt(3)
                    continue
            r = self._confere(t, g)
            if r:
                conferem.append(r)
                continue
            if t["reg"] == "especial":
                fora_br = self._fora_do_brasil(g)
                if fora_br:
                    fora.append(t["nome"])
                    continue
                ok = next(a for a in self._atributos("centroide_limite_especial_p") if a["nome"] == "tipo")["valores"]
                if t["tipo"] and str(t["tipo"]) not in ok:
                    t.update(sit="fora", motivo=f"tipo {t['tipo']} não existe na EDGV Topo {self.est['modelo']}")
            entram.append(self._novo("T", t))
        if fonte not in self.est["fontes_lidas"]:
            self.est["fontes_lidas"].append(fonte)
        self._acha_exteriores()
        self._guardar("fontes", fonte=fonte, origem=NOME_ORIGEM[ordem], lidos=len(novos), novos=len(entram))
        r = dict(lidos=len(novos), novos=[self._linha_t(k) for k in entram], conferem=conferem, fora_do_brasil=fora, fora_de_tudo={k: dict(ha=x["ha"], sugestao=x["sugere"], o_que=x["o_que"]) for k, x in self.est["X"].items()})
        if sem_pop:
            r["populacao"] = sem_pop + ". Tente depois com censo()."
        return r

    def consultar_osm(self):
        """OpenStreetMap, SÓ PARA TIRAR DÚVIDA: que territórios, países vizinhos, costa e marcos ele registra na área. Nada entra no banco e a geometria dele não é copiada (licença ODbL).

        ver(osm=True) mostra os contornos em cinza, como referência. Se o território existe, peça a fonte oficial; sem ela, desenhe você, pelo que a imagem mostra, em novo_territorio().
        """
        if not self.est["area"]:
            return dict(erro="Chame definir() com a área antes.")
        self._area()
        try:
            l, av = self._osm()
        except RuntimeError as x:
            return dict(erro=str(x))
        self.est["avisos_fonte"]["OSM"] = av
        self.est["osm"] = [dict(nome=t["nome"], classe=t["classe"], tipo=t.get("tipo"), ref=t["ref"], wkt=t["g"].asWkt(1)) for t in l]
        self._acha_exteriores()
        self._guardar("consultar_osm", territorios=len(l))
        out = []
        for t in l:
            g = t["g"].intersection(self._area())
            ja = next((k for k, o in self.est["T"].items() if o["reg"] == t["reg"] and nucleo(o["nome"]) == nucleo(t["nome"])), None)
            out.append(dict(nome=t["nome"], classe=t["classe"], tipo_sugerido=self._dominio(t["tipo"]) if t.get("tipo") else None, ha_na_area=round(g.area() / 1e4, 1), onde=r1(self._miolo(g)), no_trabalho=ja))
        return dict(so_consulta=out, falta_no_trabalho=[x["nome"] for x in out if not x["no_trabalho"]], paises=av["paises"], costa=av["costa"], marcos_vistos=av["marcos"], falhas=av.get("falhas", []), fora_de_tudo={k: x["sugere"] for k, x in self.est["X"].items()}, aviso="Consulta. Nada foi copiado. Peça a fonte oficial do que falta.")

    def _copiou_osm(self, pontos):
        """O desenho repete os vértices do OpenStreetMap?"""
        if len(pontos) < 3 or not self.est.get("osm"):
            return False
        v = [(q.x(), q.y()) for t in self.est["osm"] for q in QgsGeometry.fromWkt(t["wkt"]).vertices()]
        perto = sum(any(abs(q[0] - p[0]) < .5 and abs(q[1] - p[1]) < .5 for q in v) for p in pontos)
        return perto > .3 * len(pontos)

    def censo(self):
        """População dos municípios aceitos pelo Censo 2022 do IBGE. fontes() já a busca; use se a rede falhou ou, no modo corretor, para acertar a do banco. Não troca a que o operador informou."""
        if not self.novo:
            return dict(erro="A EDGV Topo 1.4 não tem município.")
        ks = [k for k, t in self.est["T"].items() if t["reg"] == "legal" and t["nivel"] == 3 and t["sit"] == "aceita" and t.get("populacao_fonte") in (None, "Censo 2022, IBGE")]
        novos = {k: dict(self.est["T"][k], populacao_fonte=None) for k in ks}
        aviso = self._poe_censo(novos.values())
        self._antes()
        mudou = {}
        for k, t in novos.items():
            if t["populacao"]:
                if t["populacao"] != self.est["T"][k]["populacao"]:
                    mudou[k] = dict(nome=t["nome"], de=self.est["T"][k]["populacao"], para=t["populacao"])
                self.est["T"][k].update(populacao=t["populacao"], populacao_fonte=t["populacao_fonte"])
        self._guardar("censo", mudou=len(mudou))
        return dict(mudou=mudou, aviso=aviso)

    def _fora_do_brasil(self, g):
        b = [self._g(t) for t in self.est["T"].values() if t["reg"] == "legal" and t["sit"] != "fora" and not (t["nivel"] == 1 and t.get("iso") not in (None, "BRA"))]
        if not b:
            return False
        a = g.intersection(self._area())
        return a.intersection(une(b)).area() < .1 * a.area()

    def _confere(self, t, g):
        """O mesmo território já lido de outra fonte? Compara e não repete."""
        a = self._area()
        for k, o in self.est["T"].items():
            if o["reg"] != t["reg"] or o["fonte"] == t["fonte"] and o["ref"] != t["ref"] or o["reg"] == "semdados" or o.get("nivel") != t.get("nivel"):
                continue
            mesmo = o["geocodigo"] == t["geocodigo"] if t.get("geocodigo") and o.get("geocodigo") else nucleo(o["nome"]) == nucleo(t["nome"])
            x, y = self._g(o).intersection(a), g.intersection(a)
            if not mesmo and t["reg"] == "especial" and o.get("tipo") == t.get("tipo"):  # outro nome, mas o mesmo lugar: a carta antiga pode trazer o nome velho
                mesmo = not self._contorno_dentro(x).isEmpty() and not self._contorno_dentro(y).isEmpty() and x.intersection(y).area() > self._v("mesmo_territorio_iou") * une([x, y]).area()
            if not mesmo:
                continue
            dif = x.symDifference(y)
            if o["fonte"] == t["fonte"]:  # relida
                return dict(territorio=k, ja_lido=True)
            # maior afastamento entre as duas linhas, medido dentro da área
            lx, ly = self._contorno_dentro(x), self._contorno_dentro(y)
            d = [min(3000.0, ponto(ponto_em(p, comprimento(p) * i / 30)[0]).distance(ly)) for p in partes_linha(lx) for i in range(31)] if not lx.isEmpty() and not ly.isEmpty() else []
            r = dict(territorio=k, nome=o["nome"], com=t["fonte"], iou=round(x.intersection(y).area() / max(1, une([x, y]).area()), 3), afastamento_m=dict(medio=round(sum(d) / len(d)), maximo=round(max(d))) if d else None, diferenca_ha=round(dif.area() / 1e4, 1))
            if simples(o["nome"]) != simples(t["nome"]):
                r["nome_na_outra"] = t["nome"]
            if o.get("tipo") != t.get("tipo"):
                r["tipo_na_outra"] = t.get("tipo")
            o.setdefault("confere", [])
            o["confere"] = [c for c in o["confere"] if c["com"] != t["fonte"]] + [r]
            self._disputa(k, o, t, r)
            return r
        return None

    def _disputa(self, k, o, t, r):
        """Dois territórios iguais de fontes diferentes: em cada atributo fica o da fonte que manda mais. O que o operador ou o banco já diz não é trocado, só apontado."""
        donos = o.setdefault("donos", {})
        for a in DISPUTADOS:
            novo, dono = t.get(a), t["donos"].get(a)
            if not novo or a == "nome" and simples(novo) == simples(o.get(a)) or novo == o.get(a):
                if novo and dono and dono[0] < donos.get(a, [9])[0] and donos.get(a, [9])[0]:
                    donos[a] = dono
                continue
            velho = donos.get(a, [0 if o.get("de") == "banco" else 9, "banco"])
            if not o.get(a) or dono[0] < velho[0]:
                r.setdefault("trocados", {})[a] = dict(de=o.get(a), para=novo, vale=dono[1])
                o[a], donos[a] = novo, dono
                if a == "populacao":
                    o["populacao_fonte"] = t.get("populacao_fonte")
            else:
                r.setdefault("mantidos", {})[a] = dict(fica=o.get(a), de=velho[1], a_outra_diz=novo)
        if t["ordem"] < o.get("ordem", 0) and not any(k in p["ts"] for p in self.est["P"].values()):
            o.update(wkt=t["wkt"], ordem=t["ordem"], fonte=t["fonte"], ref=t["ref"], data=t["data"])
            o["confere"] = []
            r["traçado"] = f"passou a ser o de {t['fonte']}"
        elif t["ordem"] < o.get("ordem", 0):
            r["traçado"] = f"continua o de {o['fonte']}, já ajustado; o de {t['fonte']} manda mais: recuse {k}, leia a fonte de novo e refaça limites()"

    def _contorno_dentro(self, g):
        b = une([linha(a) for p in partes_area(g) for a in p])
        return b.difference(self._moldura().buffer(.5, 4)) if not b.isEmpty() else b

    def _malha_legal(self):
        """Territórios legais aceitos ou propostos do nível mais fino que há."""
        L = {k: t for k, t in self.est["T"].items() if t["reg"] == "legal" and t["sit"] != "fora" and not t.get("derivado") and not (t["nivel"] == 1 and t.get("iso") not in (None, "BRA"))}
        n = max((t["nivel"] for t in L.values()), default=None)
        return {k: t for k, t in L.items() if t["nivel"] == n}

    def _acha_exteriores(self):
        """Regiões da área fora de todos os territórios legais: outro país, mar ou fresta da fonte."""
        U = self._malha_legal()
        velhos = dict(self.est["X"])
        self.est["X"] = {}
        if not U:
            return
        r = self._area().difference(une([self._g(t) for t in U.values()]).buffer(.01, 2))
        self._prepara()
        av = {}
        for v in self.est["avisos_fonte"].values():
            av.update(v)
        for p in partes_area(r.buffer(-2, 2).buffer(2, 2)):
            g = poligono(p).intersection(self._area())
            if g.area() < self._v("exterior_min_m2"):
                continue
            c = g.pointOnSurface().asPoint()
            kv, velho = next(((k, x) for k, x in velhos.items() if k not in self.est["X"] and QgsGeometry.fromWkt(x["wkt"]).contains(ponto((c.x(), c.y())))), (None, None))
            viz = [i for i in av.get("paises", []) if i != "BRA"]
            sug = f"país vizinho: {PAISES.get(viz[0], viz[0])} ({viz[0]})" if len(viz) == 1 else f"país vizinho, um destes: {', '.join(viz)}" if viz else "mar" if av.get("costa") else "olhe a imagem ou chame consultar_osm()"
            x = dict(wkt=g.asWkt(3), ha=round(g.area() / 1e4, 1), sugere=sug, o_que=velho["o_que"] if velho else None, sem_dados=velho["sem_dados"] if velho else None)
            if kv:
                self.est["X"][kv] = x
            else:
                self._novo("X", x)

    def exterior(self, x, pais=None, mar=False, fresta=False, sem_dados=None):
        """Diz o que é uma região fora de todos os territórios legais.

        pais="ARG": outro país; vira área sem dados (sem_dados=False se a carta mapeia o lado de lá; sem_dados="margem" se ela mapeia o rio da fronteira inteiro e a área sem dados só começa na margem de lá). mar=True: mar territorial, continua com dados. fresta=True: erro da fonte; a região fica com o território vizinho.
        """
        if x not in self.est["X"]:
            return dict(erro=f"{x} não existe.", existem=list(self.est["X"]))
        if pais and pais not in PAISES or pais == "BRA" or bool(pais) + bool(mar) + bool(fresta) != 1:
            return dict(erro="Informe só um: pais, mar ou fresta.", paises=PAISES)
        self._antes()
        self.est["X"][x].update(o_que=pais or ("mar" if mar else "fresta"), sem_dados=bool(pais) if sem_dados is None else sem_dados if sem_dados == "margem" else bool(sem_dados))
        self._guardar("exterior", regiao=x, o_que=self.est["X"][x]["o_que"], sem_dados=self.est["X"][x]["sem_dados"])
        r = dict(regiao=x, **{k: self.est["X"][x][k] for k in ("ha", "o_que", "sem_dados")})
        self._prepara()
        g = QgsGeometry.fromWkt(self.est["X"][x]["wkt"])
        km = sum(linha(v["pts"]).intersection(g).length() for l in "HM" for v in self.H[l].values()) / 1000
        if r["sem_dados"] is True and km > .5:
            r["aviso"] = f'O banco tem {dec(km)} km de drenagem e margem do lado de lá. Se o rio da fronteira foi mapeado inteiro, use sem_dados="margem".'
        return r

    def _linha_t(self, k):
        t = self.est["T"][k]
        d = dict(id=k, classe=self._classe(t), nome=t["nome"], fonte=t["fonte"], data=t.get("data"), ha_na_area=round(self._g(t).intersection(self._area()).area() / 1e4, 1), sit=t["sit"])
        if t.get("situacao"):
            d["fase"] = t["situacao"]
        if t["reg"] == "especial" and not t["tipo"]:
            d["aviso"] = "tipo não reconhecido: identificar(..., tipo=)"
        return d

    def territorios(self):
        """Todos os territórios, com a decisão e a comparação entre fontes."""
        return [dict(self._linha_t(k), motivo=t["motivo"], confere=t.get("confere")) for k, t in self.est["T"].items()]

    def _lista(self, ks, onde="T"):
        ks = [ks] if isinstance(ks, str) else list(ks)
        falta = [k for k in ks if k not in self.est[onde]]
        return ks, (dict(erro=f"Não existem: {', '.join(falta)}.", existem=list(self.est[onde])[:60]) if falta else None)

    def aceitar(self, ks="todos"):
        """O território entra. Aceite só o que você conferiu: nome, tipo e se a fonte serve."""
        if ks == "todos":
            ks = [k for k, t in self.est["T"].items() if t["sit"] == "proposta"]
        ks, e = self._lista(ks)
        if e:
            return e
        sem = [k for k in ks if self.est["T"][k]["reg"] == "especial" and not self.est["T"][k]["tipo"] or not self.est["T"][k]["nome"] and self.est["T"][k]["reg"] != "semdados"]
        if sem:
            return dict(erro=f"Sem tipo ou sem nome: {', '.join(sem)}. Use identificar() antes, com a fonte.")
        self._antes()
        for k in ks:
            self.est["T"][k].update(sit="aceita", motivo=None)
        self._acha_exteriores()
        self._guardar("aceitar", territorios=ks)
        return dict(aceitos=ks, por_decidir=[k for k, t in self.est["T"].items() if t["sit"] == "proposta"])

    def recusar(self, ks, motivo):
        """O território não entra. O motivo vai para o relatório."""
        ks, e = self._lista(ks)
        if e or not str(motivo or "").strip():
            return e or dict(erro="Diga o motivo.")
        self._antes()
        for k in ks:
            self.est["T"][k].update(sit="fora", motivo=motivo)
        self._acha_exteriores()
        self._guardar("recusar", territorios=ks, motivo=motivo)
        return dict(recusados=ks)

    def identificar(self, k, nome=None, tipo=None, aprox=None, fonte=None, geocodigo=None, uf=None, populacao=None, em_litigio=None, nivel=None, origem=None):
        """Corrige atributos de um território (T) ou de um trecho (P: em_litigio, aprox e, no limite legal, nivel 1 internacional, 2 estadual, 3 municipal). nome, tipo, geocódigo e população pedem fonte e origem: "oficial", "carta" (carta antiga do Exército), "outra" ou "operador" (decisão expressa dele). Origem que manda menos não troca atributo de origem que manda mais. aprox=2 só quando o traçado veio do memorial descritivo. geocodigo é o do IBGE."""
        if k in self.est["P"]:
            if nivel is not None and (self.est["P"][k]["reg"] != "legal" or nivel not in ((1, 2, 3, 4) if self.novo else (1, 2))):
                return dict(erro="nivel só vale para limite legal: 1 internacional, 2 estadual, 3 municipal, 4 distrital.")
            self._antes()
            if nivel is not None:
                self.est["P"][k]["nivel"] = nivel
                self._refaz_faces()
            if em_litigio is not None:
                self.est["P"][k]["lit"] = int(em_litigio)
            if aprox is not None:
                self.est["P"][k]["aprox"] = int(aprox)
            self._guardar("identificar", trecho=k, em_litigio=em_litigio, aprox=aprox, nivel=nivel, fonte=fonte)
            return self._linha_p(k)
        ks, e = self._lista(k)
        if e:
            return e
        t = self.est["T"][k]
        if (nome or tipo or populacao or aprox == 2) and not fonte:
            return dict(erro="Diga a fonte do nome, do tipo, da população (com o ano) ou do memorial descritivo.")
        if tipo is not None and (t["reg"] != "especial" or str(tipo) not in next(a for a in self._atributos("centroide_limite_especial_p") if a["nome"] == "tipo")["valores"]):
            return dict(erro=f"Tipo {tipo} não serve aqui.", tipos=self.tipos()["centroide_limite_especial_p.tipo"])
        quer = [a for a, v in (("nome", nome), ("tipo", tipo), ("geocodigo", geocodigo), ("populacao", populacao)) if v is not None]
        ordem = 0 if origem == "operador" else self._origem(origem)
        if quer and (not fonte or ordem is None):
            return dict(erro='Diga fonte= e origem=: "oficial", "carta" (carta antiga do Exército), "outra" ou "operador" (decisão expressa dele).')
        if quer and ordem and e_osm(fonte):
            ordem = OUTRA
        manda = {a: d for a in quer if t.get(a) and ordem > (d := (t.get("donos") or {}).get(a, [9, ""]))[0]}
        if manda:
            return dict(erro="A fonte que já está manda mais: " + "; ".join(f"{a} é de {d[1]}" for a, d in manda.items()) + '. Só troque com a decisão do operador: origem="operador".')
        self._antes()
        for a in quer:
            t.setdefault("donos", {})[a] = [ordem, fonte]
        for a, v in (("nome", grande(nome) if nome else None), ("tipo", tipo), ("aprox", aprox), ("geocodigo", str(geocodigo) if geocodigo else None), ("uf", uf), ("populacao", populacao)):
            if v is not None:
                t[a] = v
        if fonte:
            t["fonte_atributo"] = fonte
        if populacao is not None:
            t["populacao_fonte"] = fonte
        igual = next((j for j, o in self.est["T"].items() if j != k and o["sit"] == "aceita" and t.get("de") == o.get("de") == "banco" and t["nome"] and all(o.get(a) == t.get(a) for a in ("reg", "nivel", "tipo", "nome", "geocodigo"))), None)
        if igual:  # com o atributo certo é o mesmo território de outro centroide
            o = self.est["T"][igual]
            o.update(wkt=une([self._g(o), self._g(t)]).asWkt(3), pontos=(o.get("pontos") or []) + (t.get("pontos") or []))
            del self.est["T"][k]
            k = igual
        self._guardar("identificar", territorio=k, nome=nome, tipo=tipo, aprox=aprox, fonte=fonte)
        return self._linha_t(k)

    def _pontos(self, pontos, vista):
        p = [self._coord(q, vista) for q in pontos]
        return p + [p[0]] if math.dist(p[0], p[-1]) > .01 else p

    def novo_territorio(self, tipo, nome, fonte, pontos, vista=None, origem=None):
        """Território especial que nenhuma fonte digital tem, desenhado por você sobre a imagem: tipo da EDGV, nome e polígono em pixels da vista ou em UTM. fonte e origem dizem de onde se sabe que ele existe: "oficial" (portaria, memorial), "carta" (carta antiga do Exército), "outra" ou "operador"."""
        if not nome or not fonte or len(pontos) < 3:
            return dict(erro="Informe nome, fonte e pelo menos três pontos.")
        ordem = 0 if origem == "operador" else self._origem(origem)
        if ordem is None:
            return dict(erro='Diga a origem: "oficial", "carta", "outra" ou "operador".')
        if self._copiou_osm([self._coord(q, vista) for q in pontos]):
            return dict(erro=COPIA)
        if str(tipo) not in self.tipos()["centroide_limite_especial_p.tipo"]:
            return dict(erro=f"Tipo {tipo} não existe.", tipos=self.tipos()["centroide_limite_especial_p.tipo"])
        g = poligono([self._pontos(pontos, vista)]).makeValid()
        if g.intersection(self._area()).area() < 1:
            return dict(erro="Fora da área.")
        self._antes()
        k = self._novo("T", dict(classe="especial", reg="especial", tipo=int(tipo), nome=grande(nome), fonte=fonte, ref="", data="", wkt=g.asWkt(3), sit="aceita", motivo=None, aprox=1, situacao=None, categoria=None, ordem=ordem, desenhado=True, donos=dict(nome=[ordem, fonte], tipo=[ordem, fonte])))
        self._guardar("novo_territorio", territorio=k, nome=nome, tipo=tipo, fonte=fonte)
        return self._linha_t(k)

    # ===================================================== área sem dados
    def area_sem_dados(self, motivo, pontos=None, vista=None, camada=None, ajustar=True):
        """Área sem dados que o operador delimita (sem imagem, nuvem, área que não foi mapeada, acesso proibido...). O exterior do Brasil entra por exterior().

        pontos: polígono em pixels da vista ou em UTM. camada: polígonos do projeto (usa a seleção). ajustar: leva o contorno para o rio, a via ou a cerca que ele acompanha.
        """
        if not str(motivo or "").strip() or (pontos is None) == (camada is None):
            return dict(erro="Informe o motivo e um de: pontos ou camada.")
        if pontos and self._copiou_osm([self._coord(q, vista) for q in pontos]):
            return dict(erro=COPIA)
        if camada:
            c = self._camada(camada)
            if e_osm(c.name(), c.source()):
                return dict(erro=SEM_OSM)
            t, gs = self._tr(c.crs(), self.est["crs"]), []
            for f in list(c.selectedFeatures()) or list(c.getFeatures()):
                g = QgsGeometry(f.geometry())
                g.transform(t)
                gs.append(g)
        else:
            gs = [poligono([self._pontos(pontos, vista)]).makeValid()]
        novos = []
        self._antes()
        for g in gs:
            if g.intersection(self._area()).area() < 1:
                continue
            novos.append(self._novo("T", dict(classe="semdados", reg="semdados", nome=None, fonte="operador", ref="", data="", wkt=g.asWkt(3), sit="aceita", motivo=motivo, aprox=1, ajustar=bool(ajustar))))
        self._guardar("area_sem_dados", territorios=novos, motivo=motivo)
        return dict(territorios=[self._linha_t(k) for k in novos]) if novos else dict(erro="Nenhum polígono dentro da área.")

    def procurar_sem_imagem(self, px=1600):
        """Sugere ao operador manchas sem imagem (cor única: preto, branco ou fundo). Não decide nada. Nuvem e sombra você vê nas janelas."""
        b = self._area().boundingBox()
        lado = max(b.width(), b.height())
        c = b.center()
        m = matriz(self._render(c.x(), c.y(), lado, px, [self._camada(self.est["imagem"])])).astype(np.int16)
        n = 8
        q = m[:px // n * n, :px // n * n].reshape(px // n, n, px // n, n, 3)
        liso = ((q.max(axis=(1, 3)) - q.min(axis=(1, 3))).max(axis=2) == 0)
        d, gs = lado * n / px, []
        for i, j in zip(*np.nonzero(liso)):
            x, y = c.x() - lado / 2 + j * d, c.y() + lado / 2 - i * d
            gs.append(poligono([[(x, y), (x + d, y), (x + d, y - d), (x, y - d), (x, y)]]))
        out = []
        for p in partes_area(une(gs).buffer(d / 100, 1) if gs else None):
            g = poligono(p).intersection(self._area())
            if g.area() >= self._v("sem_imagem_min_m2"):
                z = g.pointOnSurface().asPoint()
                out.append(dict(ha=round(g.area() / 1e4, 1), centro=r1((z.x(), z.y())), caixa=[round(v) for v in (g.boundingBox().xMinimum(), g.boundingBox().yMinimum(), g.boundingBox().xMaximum(), g.boundingBox().yMaximum())]))
        return dict(manchas=sorted(out, key=lambda x: -x["ha"])[:20], quadricula_m=round(d, 1))

    # ============================================================= traçado
    def _casador(self, mais=(), fator=None, alcance=60.0):
        """Casador com as feições do banco e os limites já traçados. alcance: desvio aceito para rio e margem, em metros."""
        ls = [(x, v["pts"]) for x in HOSP for v in self.H[x].values()] + list(mais) + [("#", p) for p in partes_linha(self._moldura())]  # a moldura só põe nó onde a feição sai da área; nenhum limite corre por ela
        al = {x: alcance * (self._v("via_fator") if x in "RFC" else 1.0) for x in HOSP}
        al.update(L=max(alcance, self._v("desvio_fonte_m")["municipio"]), E=alcance)  # o limite legal já saiu do lugar da fonte: aceita mais desvio até ele
        return Casador(ls, self._v("peso_feicao"), al, self._v("troca_m"), passo=max(5.0, min(12.0, alcance / 6)))

    @staticmethod
    def _chave_arco(p):
        m = ponto_em(p, comprimento(p) / 2)[0]
        return f"{round(m[0] / 5)} {round(m[1] / 5)}"

    def _desvio(self, ts):
        d = self._v("desvio_fonte_m")
        return max((d.get(t["classe"], d["outra"]) for t in ts), default=d["outra"])

    def _poe_arcos(self, arcos, reg, alcance, mais=()):
        """arcos: [dict(pts, nivel, ts, xs)]. Casa com as feições e cria os trechos P."""
        if not arcos:
            return []
        cas = self._casador(mais, alcance=alcance)
        ordens = {i: (a["letras"], 1.0) for i, a in enumerate(arcos) if a.get("letras")}
        for i, a in enumerate(arcos):
            o = self.est["ordens"].get(self._chave_arco(a["pts"]))
            if o is not None:
                ordens[i] = (set(o[0]), o[1])
        r, novos = casa(cas, [a["pts"] for a in arcos], self._na_borda, self._v("acompanha_min_m"), ordens), []
        for a, ped in zip(arcos, r):
            for x, q in ped:
                if x is None and all(self._borda(z) < 1 for z in [*q, ponto_em(q, comprimento(q) / 2)[0]]):
                    continue  # a feição sai da moldura num lugar e a fonte noutro: a moldura já fecha
                med, mx = medida(q, a["pts"])
                firme = x is None or med <= self._v("firme_m") * cas.alcance[x]
                novos.append(self._novo("P", dict(reg=reg, nivel=a.get("nivel"), em=x, pts=[[round(c[0], 4), round(c[1], 4)] for c in q], lit=2, aprox=1, ts=a["ts"], xs=a.get("xs", []), med=round(med, 1), max=round(mx, 1), firme=firme, visto=False, de="fonte", arco=self._chave_arco(a["pts"]))))
        return novos

    def limites(self, refazer=False):
        """Traça os limites dos territórios aceitos: acha as divisas, dá a cada trecho o nível mais alto, leva para cima do rio, margem, via ou cerca que ele acompanha e fecha a área sem dados do exterior.

        No modo corretor só acrescenta os territórios aceitos que ainda não têm traçado. refazer=True joga fora o que foi redesenhado à mão.
        """
        E = self.est
        aceitos = {k: t for k, t in E["T"].items() if t["sit"] == "aceita"}
        pend = [k for k, t in E["T"].items() if t["sit"] == "proposta"]
        if pend:
            return dict(erro=f"Decida antes: aceitar() ou recusar() {', '.join(pend)}.")
        if [k for k, x in E["X"].items() if not x["o_que"]]:
            return dict(erro="Há regiões fora de todos os territórios: diga o que são com exterior().", regioes={k: x["sugere"] for k, x in E["X"].items() if not x["o_que"]})
        if E["editou"] and not refazer and not E["corretor"]:
            return dict(erro="Há trechos redesenhados à mão, que se perderiam. Use refazer=True para começar de novo, ou acerte os trechos um a um.")
        self.H = None
        self._prepara()
        self._antes()
        if E["corretor"]:
            novos = [k for k, t in aceitos.items() if t["reg"] in ("especial", "semdados") and t.get("de") != "banco" and not t.get("tracado")]
        else:
            E.update(P={}, editou=False)
            E["T"] = {k: t for k, t in E["T"].items() if not t.get("derivado")}
            aceitos = {k: t for k, t in E["T"].items() if t["sit"] == "aceita"}
            self._legal()
            novos = [k for k, t in aceitos.items() if t["reg"] == "especial"] + [k for k, t in E["T"].items() if t["reg"] == "semdados" and t["sit"] == "aceita"]
        self._brasil = None
        esp = sorted((k for k in novos if E["T"][k]["reg"] == "especial"), key=lambda k: -self._g(E["T"][k]).intersection(self._area()).area())
        for k in esp:
            self._especial(k)
        for k in novos:
            if E["T"][k]["reg"] == "semdados":
                self._sem_dados(k)
        self._guardar("limites", trechos=len(E["P"]), territorios=len([t for t in E["T"].values() if t["sit"] == "aceita"]))
        av = self._produto()["avisos"]
        return dict(trechos=len(E["P"]), km=self._km(), por_olhar=len(self._por_ver()), duvidosos=[k for k, p in E["P"].items() if not p["firme"]], avisos=av[:20])

    def _km(self):
        d = collections.Counter()
        for p in self.est["P"].values():
            d[f"{self._nome_p(p)} {'sobre ' + NOME_HOSP[p['em']] if p['em'] else 'com traçado próprio'}"] += comprimento(p["pts"]) / 1000
        return {k: round(v, 2) for k, v in sorted(d.items())}

    @staticmethod
    def _nome_p(p):
        return NIVEL[p["nivel"]] if p["reg"] == "legal" else "especial" if p["reg"] == "especial" else "área sem dados"

    def _legal(self):
        """Divisas entre unidades vizinhas, com o nível mais alto, e os territórios que saem delas (UF e país)."""
        U = self._malha_legal()
        if not U:
            return
        a, xs = self._area(), {k: x for k, x in self.est["X"].items() if x["o_que"] != "fresta"}
        gx = {k: QgsGeometry.fromWkt(x["wkt"]) for k, x in xs.items()}
        gu = {k: self._g(t).intersection(a) for k, t in U.items()}
        # partição exata da área: cada pedaço é de quem tem a maior parte dele; fresta e sobreposição entre municípios somem
        tudo = une([linha(r) for g in list(gu.values()) + list(gx.values()) for p in partes_area(g) for r in p] + [self._moldura()])
        dono = collections.defaultdict(list)
        soltas = []
        for p in partes_area(QgsGeometry.polygonize([tudo])):
            f = poligono(p)
            c = f.pointOnSurface()
            if not a.contains(c):
                continue
            k = next((k for k, g in {**gu, **gx}.items() if g.contains(c)), None)
            dono[k].append(f) if k else soltas.append(f)
        for f in soltas:
            viz = {k: une(l).intersection(f.buffer(.02, 2)).area() for k, l in dono.items()}
            if viz:
                dono[max(viz, key=viz.get)].append(f)
        part = {k: une(l) for k, l in dono.items()}
        bordas = une([linha(r) for g in part.values() for p in partes_area(g) for r in p])
        bordas = bordas.difference(self._moldura().buffer(.05, 4))
        arcos = []
        ks = list(part)
        ls = [p for p in partes_linha(bordas.mergeLines() if bordas.isMultipart() else bordas) if comprimento(p) > .5] if not bordas.isEmpty() else []
        for p in self._une_arcos(ls):
            m = ponto(ponto_em(p, comprimento(p) / 2)[0]).buffer(.3, 4)
            lados = [k for k in ks if part[k].intersects(m)]
            if len(lados) < 2:
                continue
            x = [k for k in lados if k in xs]
            n = 1 if x else 2 if len({U[k]["uf"] for k in lados}) > 1 else 3
            arcos.append(dict(pts=self._ate_a_moldura(p), nivel=n, ts=[k for k in lados if k in U], xs=x, letras={"M"} if x and xs[x[0]]["o_que"] == "mar" else {"H", "R", "F", "C"}))  # divisa em terra não corre pela margem; a costa, sim
        self._poe_arcos(arcos, "legal", self._desvio(U.values()))
        # territórios que saem da malha
        iso = {k: x["o_que"] for k, x in xs.items() if x["o_que"] != "mar"}
        base = dict(fonte="derivado da malha de " + ", ".join(sorted({t["fonte"] for t in U.values()})), ref="", data="", sit="aceita", motivo=None, aprox=1, derivado=True, populacao=None)
        nivel = next(iter(U.values()))["nivel"]
        for k, i in iso.items():
            self._novo("T", dict(base, classe="pais", reg="legal", nivel=1, nome=PAISES[i], iso=i, uf=None, geocodigo=None, wkt=part.get(k, gx[k]).asWkt(3), fonte="exterior() decidido pelo operador"))
            if xs[k]["sem_dados"]:
                g, margem = part.get(k, gx[k]), xs[k]["sem_dados"] == "margem"
                if margem:  # o rio da fronteira tem dados: sai a água que o limite atravessa
                    div = une([linha(p["pts"]) for p in self.est["P"].values() if p["reg"] == "legal" and k in p["xs"]])
                    g = une([f for f in self._faces([v["pts"] for v in self.H["M"].values()])  # e as ilhas dele, que não chegam à moldura
                             if f.intersection(div).length() <= 10 and f.intersection(g).area() > .5 * f.area() and f.buffer(.1, 2).intersection(self._moldura()).length() > 10])
                if not g.isEmpty():
                    self._novo("T", dict(base, classe="semdados", reg="semdados", nome=None, wkt=g.asWkt(3), motivo=f"fora do Brasil ({PAISES[i]})" + (", a partir da margem" if margem else ""), regiao=k, margem=margem, fonte="exterior() decidido pelo operador"))
        if nivel >= 3:
            for u in sorted({t["uf"] for t in U.values() if t["uf"]}):
                self._novo("T", dict(base, classe="uf", reg="legal", nivel=2, nome=UF[u][1], uf=u, geocodigo=str(u), wkt=une([part[k] for k in U if U[k]["uf"] == u and k in part]).asWkt(3)))
        if nivel >= 2:
            self._novo("T", dict(base, classe="pais", reg="legal", nivel=1, nome="Brasil", iso="BRA", uf=None, geocodigo=None, wkt=une([part[k] for k in U if k in part]).asWkt(3)))

    @staticmethod
    def _une_arcos(ls):
        """Fecha num arco só as partes que se encontram em nó de duas linhas (mergeLines às vezes deixa partidas)."""
        g = une([linha(p) for p in ls]) if ls else None
        if g is None:
            return []
        if g.isMultipart():
            g = g.mergeLines()
        out = []
        for p in partes_linha(g):
            if math.dist(p[0], p[-1]) < .01 and len(p) > 3:  # anel: dois arcos, para o caminho ter começo e fim
                m = len(p) // 2
                out += [p[:m + 1], p[m:]]
            else:
                out.append(p)
        return out

    def _poligono_nivel(self, n=1, so_brasil=True):
        """Território do Brasil depois do ajuste às feições, dentro da área."""
        if getattr(self, "_brasil", None) is not None:
            return self._brasil
        ls = [p["pts"] for p in self.est["P"].values() if p["reg"] == "legal" and p["nivel"] == 1]
        fora = [self._g(t) for t in self.est["T"].values() if t["reg"] == "legal" and t["nivel"] == 1 and t.get("iso") not in (None, "BRA") and t["sit"] == "aceita"]
        if not fora:
            self._brasil = self._area()
            return self._brasil
        f = une(fora)
        self._brasil = une([g for g in self._faces(ls) if g.intersection(f).area() < .5 * g.area()])
        return self._brasil

    def _aneis(self, g):
        """Contorno dentro da área, sem a moldura, partido em arcos."""
        b = self._contorno_dentro(g)
        if b.isEmpty():
            return []
        ls = [p for p in partes_linha(b.mergeLines() if b.isMultipart() else b) if comprimento(p) > 1]
        return [self._ate_a_moldura(p) for p in self._une_arcos(ls)]

    def _ate_a_moldura(self, p):
        """O corte da moldura parou a meio metro dela: leva a ponta até lá."""
        p = list(p)
        for i in (0, -1):
            if self._borda(p[i]) < 1.5:
                q = self._borda_g.nearestPoint(ponto(p[i])).asPoint()
                p[i] = (q.x(), q.y())
        return p

    def _outros(self, menos=()):
        """Limites já traçados à parte, para o próximo se apoiar neles."""
        return [("L" if p["reg"] == "legal" else "E", p["pts"]) for k, p in self.est["P"].items() if (p["em"] is None or p["reg"] == "legal") and p["reg"] != "semdados" and k not in menos]

    def _especial(self, k):
        t = self.est["T"][k]
        g = self._g(t).intersection(self._area())
        br = self._poligono_nivel()
        if g.intersection(br).area() < 1:
            t.update(sit="fora", motivo="fica fora do Brasil")
            return
        g = so_maior(g.intersection(br))
        t["tracado"] = True
        a = g.area()
        for j, o in self.est["T"].items():  # mesmo tipo por cima: o menor vai direto para o polígono, como no motor da DSG
            if j != k and o["reg"] == "especial" and o["sit"] == "aceita" and o.get("tracado") and o["tipo"] == t["tipo"] and not o.get("direta"):
                if self._g(o).intersection(g).area() > self._v("sobreposicao_mesmo_tipo_m2"):
                    t["direta"] = j
        arcos = [dict(pts=p, ts=[k]) for p in self._aneis(g)]
        if not arcos:
            t["anel"] = []
            return
        antes = self._outros()
        novos = self._poe_arcos(arcos, "especial", self._desvio([t]), antes)
        t["anel"] = [self.est["P"][n]["pts"] for n in novos]
        for n in novos:  # em cima de limite já traçado não se repete; se o território é direto, as linhas dele não cortam os outros
            p = self.est["P"][n]
            if t.get("direta"):
                del self.est["P"][n]
            elif p["em"] in ("L", "E"):
                del self.est["P"][n]
                self._sobre_legal(p)
        t["area_ajustada"] = round(a)

    def _sobre_legal(self, p):
        """Limite especial em cima do legal: onde o legal corre numa feição, a feição leva os dois. Na 1.4 a linha legal já fecha o território."""
        if not self.novo:
            return
        g = linha(p["pts"])
        for q in [q for q in self.est["P"].values() if q["reg"] == "legal" and q["em"]]:
            c = g.intersection(linha(q["pts"]).buffer(.05, 4))
            for z in partes_linha(c.mergeLines() if c.isMultipart() else c):
                if comprimento(z) > 1:
                    self._novo("P", dict(p, em=q["em"], pts=[list(w) for w in z], firme=True))

    def _sem_dados(self, k):
        t = self.est["T"][k]
        if t.get("regiao"):  # exterior: o limite internacional que não corre sobre feição ganha o delimitador próprio, por cima
            for p in [p for p in self.est["P"].values() if not t.get("margem") and p["reg"] == "legal" and t["regiao"] in p["xs"] and p["em"] is None]:
                self._novo("P", dict(p, reg="semdados", nivel=None, ts=[k], xs=[], visto=True, firme=True))
            t["tracado"] = True
            return
        g = self._g(t).intersection(self._area())
        arcos = [dict(pts=p, ts=[k]) for p in self._aneis(g)]
        if t.get("ajustar"):
            novos = self._poe_arcos(arcos, "semdados", self._v("desvio_fonte_m")["outra"], self._outros())
            for n in novos:
                p = self.est["P"][n]
                if p["em"] in HOSP:
                    del self.est["P"][n]  # rio, via e cerca já fecham a área sem dados
                elif p["em"]:
                    p["em"] = None        # em cima de outro limite o delimitador se repete: a regra da DSG não fecha com ele
        else:
            for a in arcos:
                self._novo("P", dict(reg="semdados", nivel=None, em=None, pts=[list(q) for q in a["pts"]], lit=2, aprox=1, ts=[k], xs=[], med=0, max=0, firme=True, visto=True, de="operador", arco=""))
        t["tracado"] = True

    # ============================================== olhar e corrigir trechos
    def _por_ver(self):
        return [k for k, p in self.est["P"].items() if not p["visto"]]

    def _linha_p(self, k):
        p = self.est["P"][k]
        T = self.est["T"]
        return dict(id=k, limite=self._nome_p(p), sobre=NOME_HOSP[p["em"]] if p["em"] else "traçado próprio", km=round(comprimento(p["pts"]) / 1000, 2), entre=[T[t]["nome"] or self._classe(T[t]) for t in p["ts"] if t in T] + [self.est["X"][x]["o_que"] for x in p["xs"] if x in self.est["X"]],
                    desvio_m=dict(medio=p["med"], maximo=p["max"]), firme=p["firme"], visto=p["visto"], em_litigio=p["lit"] == 1)

    def trechos(self, ks=None):
        """Trechos de limite, com a feição que os leva e quanto se afastaram da linha da fonte."""
        return [self._linha_p(k) for k in (ks or self.est["P"])]

    @staticmethod
    def _cor(p):
        return "#ff8c00" if p["reg"] == "semdados" else "#30ff60" if p["reg"] == "especial" else {1: "#ff2020", 2: "#ff2fd0", 3: "#ffd400"}.get(p["nivel"], "#ffffff")

    def _tracos(self, ks=None):
        out = []
        for k, t in self.est["T"].items():  # linha da fonte, fina
            if t["sit"] != "fora" and not t.get("derivado") and t.get("de") != "banco":
                out += [(p, "#ffffff", 1.0, False) for p in partes_linha(self._contorno_dentro(self._g(t).intersection(self._area())))]
        P = [(k, p) for k, p in self.est["P"].items() if ks is None or k in ks]
        P.sort(key=lambda x: x[1]["reg"] != "semdados")
        return out + [(p["pts"], self._cor(p), 5.0 if p["reg"] == "semdados" else 3.0, p["em"] is not None) for _, p in P]

    def ver_trechos(self, ks=None, pagina=1, passo=1500.0, colunas=3, linhas=3, px=330):
        """Folha de trechos, em quadros de até 1,5 km: à esquerda a imagem limpa, à direita a linha da fonte (branca fina) e o limite escolhido: vermelho internacional, rosa estadual, amarelo municipal, verde especial, laranja área sem dados. Tracejado: corre sobre uma feição e não é redesenhado.

        Sem ks, mostra os que faltam ver. Depois de olhar todas as páginas, chame marcar_vistos().
        """
        self._prepara()
        casos, lin = [], self._tracos()
        for k in ([ks] if isinstance(ks, str) else ks) or self._por_ver():
            p = self.est["P"][k]
            L = comprimento(p["pts"])
            n = max(1, math.ceil(L / passo))
            for i in range(n):
                am = [ponto_em(p["pts"], L * (i + j / 8) / n)[0] for j in range(9)]
                c, lado = self._quadro(am, 300, 2500)
                casos.append((f"{k}{f' {i + 1}/{n}' if n > 1 else ''} {self._nome_p(p)}, {NOME_HOSP[p['em']] if p['em'] else 'próprio'}, desvio {p['med']:.0f} m{'' if p['firme'] else ' DÚVIDA'}", c, lado, None))
        arq, lote = self._folha(casos, "trechos", pagina, lambda _: lin, colunas, linhas, px)
        return dict(arquivo=arq, paginas=math.ceil(len(casos) / (colunas * linhas)), quadros=[x[0] for x in lote])

    def marcar_vistos(self, ks, observacao=""):
        """Registra os trechos que você olhou de verdade."""
        ks, e = self._lista(ks, "P")
        if e:
            return e
        for k in ks:
            self.est["P"][k].update(visto=True, obs=observacao)
        self._guardar("marcar_vistos", trechos=ks, observacao=observacao)
        return dict(por_ver=self._por_ver()[:30])

    def ver(self, k=None, janela=None, centro=None, lado=None, vetor=True, px=1000, osm=False):
        """Imagem da área inteira, de um território ou trecho (k="T3" ou "P5"), de uma janela ou de um centro em UTM. Os pixels do arquivo servem de pontos, com vista=, em redesenhar(), tracar(), area_sem_dados() e novo_territorio(). vetor=False dá a imagem limpa. osm=True mostra em cinza tracejado o que consultar_osm() achou, só como referência."""
        if k:
            if k in self.est["P"]:
                pts = self.est["P"][k]["pts"]
            elif k in self.est["T"]:
                pts = [q for p in partes_area(self._g(self.est["T"][k]).intersection(self._area())) for q in p[0]]
            else:
                return dict(erro=f"{k} não existe.")
            c, l = self._quadro(pts, 300, 30000)
            centro, lado = centro or c, lado or l * 1.1
        self._prepara()
        ref = [(p, "#b0b0b0", 1.5, True) for t in self.est.get("osm") or [] for p in partes_linha(self._contorno_dentro(QgsGeometry.fromWkt(t["wkt"]).intersection(self._area())))] if osm else []
        return self._vista(janela, centro, lado, vetor, px, ref + self._tracos(), self._placas())

    def _placas(self):
        out = []
        for i in self._produto()["itens"]:
            if i["g"].type().value == 0 and i["cam"].startswith("centroide"):
                q = i["g"].asPoint()
                out.append(((q.x(), q.y()), f"{i['t']} {(self.est['T'][i['t']]['nome'] or 'sem dados')[:34]}", "#ffa040" if "sem_dados" in i["cam"] else "#60ff90" if "especial" in i["cam"] else "#ffb0ff"))
        out += [(ponto_em(p["pts"], comprimento(p["pts"]) / 2)[0], k, "#ffff00") for k, p in self.est["P"].items() if p["reg"] != "semdados"]
        out += [(tuple(c["p"]), f"{k} {c['at'].get('cod_ponto') or ''}", "#40c8ff") for k, c in self.est["C"].items()]
        return out

    def so(self, k, letras, alcance=1.0):
        """O trecho só pode se apoiar nestas feições: "H" drenagem, "M" margem, "R" via, "F" ferrovia, "C" cerca, "HM"...; "" deixa a linha da fonte como está. alcance=2 aceita o dobro do desvio, para fonte grosseira. Vale para a divisa inteira de que o trecho faz parte. Refaz o traçado todo; use antes de redesenhar()."""
        ks, e = self._lista(k, "P")
        if e or set(letras) - set(HOSP):
            return e or dict(erro="Letras: " + ", ".join(f"{a} {NOME_HOSP[a]}" for a in HOSP))
        arcos = {self.est["P"][x]["arco"] for x in ks}
        if "" in arcos:
            return dict(erro="Este trecho não veio de uma fonte: use redesenhar().")
        if self.est["editou"]:
            return dict(erro="Já há trechos redesenhados à mão: use redesenhar() neste também.")
        for a in arcos:
            self.est["ordens"][a] = [sorted(set(letras) | {"L", "E"}), float(alcance)]
        self._registra("so", dict(trechos=ks, letras=letras, alcance=alcance))
        return self.limites()

    def redesenhar(self, k, pontos, vista=None, sobre=None, motivo="imagem"):
        """Troca o traçado de um trecho. pontos: por onde ele passa, em pixels da vista ou em UTM; as duas pontas do trecho ficam onde estão. sobre="H", "M", "R", "F" ou "C": o novo traçado corre em cima dessa feição (dê pontos ao longo dela); sobre="L": em cima do limite legal já traçado."""
        if k not in self.est["P"]:
            return dict(erro=f"{k} não existe.")
        if sobre and sobre not in HOSP and sobre != "L":
            return dict(erro="sobre: " + ", ".join(f"{a} {NOME_HOSP[a]}" for a in [*HOSP, "L"]))
        self._prepara()
        p = self.est["P"][k]
        q = [tuple(p["pts"][0])] + [self._coord(z, vista) for z in pontos] + [tuple(p["pts"][-1])]
        if comprimento(q) < 1:
            return dict(erro="Pontos de menos.")
        if not sobre and self._copiou_osm(q[1:-1]):
            return dict(erro=COPIA)
        self._antes()
        novo = [(None, q)]
        if sobre:
            novo = casa(self._casador([x for x in self._outros([k]) if x[0] == "L"] if sobre == "L" else (), alcance=60), [q], lambda z: False, 5.0, {0: ({sobre}, 1.0)})[0]
            a, b = q[0], q[-1]
            if math.dist(novo[0][1][0], a) > .01:
                novo.insert(0, (None, [a, novo[0][1][0]]))
            if math.dist(novo[-1][1][-1], b) > .01:
                novo.append((None, [novo[-1][1][-1], b]))
            if not any(x == sobre for x, _ in novo):
                return dict(erro=f"Não achei {NOME_HOSP[sobre]} ao longo desses pontos.")
        del self.est["P"][k]
        ids = [self._novo("P", dict(p, em=x, pts=[[round(c[0], 4), round(c[1], 4)] for c in z], visto=True, firme=True, de="operador", med=0, max=0)) for x, z in novo]
        for i in [i for i in ids if self.est["P"][i]["em"] == "L"]:
            self._sobre_legal(self.est["P"].pop(i))
            ids.remove(i)
        self._refaz_apoio(p, ids)
        self.est["editou"] = True
        self._refaz_faces()
        self._guardar("redesenhar", trecho=k, novos=ids, motivo=motivo)
        if not ids:
            return dict(trechos=[], nota="Corre todo em cima do limite legal: não precisa de delimitador próprio.", avisos=self._produto()["avisos"][:10])
        return dict(trechos=[self._linha_p(i) for i in ids], avisos=self._produto()["avisos"][:10])

    def _refaz_apoio(self, p, ids):
        """Trecho internacional redesenhado: a área sem dados que se apoiava nele vai junto."""
        if p["reg"] != "legal" or not any(t.get("regiao") in p["xs"] for t in self.est["T"].values() if t["reg"] == "semdados"):
            return
        for k in [k for k, x in self.est["P"].items() if x["reg"] == "semdados" and [tuple(z) for z in x["pts"]] == [tuple(z) for z in p["pts"]]]:
            velho = self.est["P"].pop(k)
            for i in ids:
                if self.est["P"][i]["em"] is None:
                    self._novo("P", dict(velho, pts=self.est["P"][i]["pts"], de="operador"))

    def tracar(self, pontos, limite, nivel=None, vista=None, sobre=None, motivo="imagem"):
        """Trecho novo. limite: "legal" (com nivel 1 internacional, 2 estadual, 3 municipal), "especial" ou "semdados". Pontas a menos de 15 m de outra linha ou da moldura encostam nela. sobre: como em redesenhar()."""
        if limite not in ("legal", "especial", "semdados") or limite == "legal" and nivel not in ((1, 2, 3, 4) if self.novo else (1, 2)):
            return dict(erro='limite: "legal" (com nivel), "especial" ou "semdados".')
        self._prepara()
        q = [self._coord(z, vista) for z in pontos]
        if len(q) < 2:
            return dict(erro="Pontos de menos.")
        if not sobre and self._copiou_osm(q):
            return dict(erro=COPIA)
        alvo = une([self._moldura()] + [linha(p["pts"]) for p in self.est["P"].values()] + [linha(v["pts"]) for x in HOSP for v in self.H[x].values()])
        for i in (0, -1):
            z = alvo.nearestPoint(ponto(q[i])).asPoint()
            if math.dist((z.x(), z.y()), q[i]) <= 15:
                q[i] = (z.x(), z.y())
        self._antes()
        ped = casa(self._casador(alcance=60), [q], self._na_borda, 5.0, {0: ({sobre}, 1.0)})[0] if sobre else [(None, q)]
        ids = [self._novo("P", dict(reg=limite, nivel=nivel if limite == "legal" else None, em=x, pts=[list(c) for c in z], lit=2, aprox=1, ts=[], xs=[], med=0, max=0, firme=True, visto=True, de="operador", arco="")) for x, z in ped]
        self.est["editou"] = True
        self._refaz_faces()
        self._guardar("tracar", trechos=ids, limite=limite, nivel=nivel, motivo=motivo)
        return dict(trechos=[self._linha_p(i) for i in ids], avisos=self._produto()["avisos"][:10])

    def apagar(self, ks, motivo):
        """Tira trechos de limite que não existem. O motivo vai para o relatório."""
        ks, e = self._lista(ks, "P")
        if e or not str(motivo or "").strip():
            return e or dict(erro="Diga o motivo.")
        self._antes()
        for k in ks:
            del self.est["P"][k]
        self.est["editou"] = True
        self._refaz_faces()
        self._guardar("apagar", trechos=ks, motivo=motivo)
        return dict(apagados=ks, avisos=self._produto()["avisos"][:10])

    def face(self, pontos, k, vista=None):
        """Modo corretor: diz de que território é a face em que está o ponto (falta de centroide ou centroide trocado). pontos: um ponto por face."""
        if k not in self.est["T"]:
            return dict(erro=f"{k} não existe.", territorios={a: t["nome"] for a, t in self.est["T"].items()})
        t, soma = self.est["T"][k], []
        fs = self._faces_de(t)
        for p in pontos:
            q = ponto(self._coord(p, vista))
            soma += [f for f in fs if f.contains(q)]
        if not soma:
            return dict(erro="Nenhuma face nesse ponto.")
        self._antes()
        if self.est["corretor"]:
            t["pontos"] = (t.get("pontos") or []) + [list(r1(self._coord(p, vista))) for p in pontos]
            for o in self.est["T"].values():
                if o is not t and o.get("pontos") and o["reg"] == t["reg"] and o.get("nivel") == t.get("nivel") and o.get("tipo") == t.get("tipo"):
                    o["pontos"] = [q for q in o["pontos"] if not any(f.contains(ponto(q)) for f in soma)]
        g = une(soma)
        for o in self.est["T"].values():  # a face é de um só, entre os do mesmo nível ou tipo
            if o is not t and o["reg"] == t["reg"] and o.get("nivel") == t.get("nivel") and o.get("tipo") == t.get("tipo") and o["sit"] == "aceita" and not o.get("direta"):
                o["wkt"] = self._g(o).difference(g.buffer(.02, 2)).asWkt(3)
        t.update(wkt=une([self._g(t), g]).asWkt(3), sit="aceita")
        self._guardar("face", territorio=k, faces=len(soma))
        return dict(territorio=k, faces=len(soma), avisos=self._produto()["avisos"][:10])

    # =================================================== pontos de controle
    def pontos_controle(self, camada, campos=None, fixos=None, mapa=None, rotulo=None):
        """Traz marcos e pontos de controle de uma camada de pontos do projeto (Banco de Dados Geodésicos do IBGE, comissão demarcadora de limites, levantamento de campo). Nunca se inventa ponto.

        campos: {"cod_ponto": "campo da camada", "altitude_ortometrica": ...}, com os nomes da EDGV. fixos: {"sistema_geodesico": 2, "orgao_responsavel": "IBGE"}, igual em todos. mapa: {"tipo": {"RN": 2, "SAT": 8}}, para traduzir valores.
        O que a tabela não diz fica 9999 e aparece em validar().
        """
        c = self._camada(camada)
        if e_osm(rotulo, c.name(), c.source()):
            return dict(erro=SEM_OSM)
        ats = {a["nome"]: a for a in self._atributos("llp_ponto_controle_p")}
        ruim = [n for n in {**(campos or {}), **(fixos or {})} if n not in ats] + [v for v in (campos or {}).values() if v not in c.fields().names()]
        if ruim:
            return dict(erro=f"Campos desconhecidos: {', '.join(map(str, ruim))}.", da_edgv=list(ats), da_camada=c.fields().names())
        t, tg, novos = self._tr(c.crs(), self.est["crs"]), self._tr(c.crs(), GEO), []
        self._antes()
        ja = {(x["fonte"], x["ref"]) for x in self.est["C"].values()}
        for f in c.getFeatures():
            if not f.hasGeometry():
                continue
            g0 = f.geometry().centroid().asPoint()
            q, z = t.transform(g0), tg.transform(g0)
            if not self._dentro((q.x(), q.y())) or (rotulo or c.name(), str(f.id())) in ja:
                continue
            at = {}
            for n, a in ats.items():
                v = f[campos[n]] if n in (campos or {}) else (fixos or {}).get(n)
                v = None if v is None or str(v) in ("NULL", "") else v
                if mapa and n in mapa and v is not None:
                    v = mapa[n].get(str(v), v)
                if a.get("valores") or a["tipo"] == "smallint":
                    v = inteiro(v)
                    if v is None and a["obrigatorio"] and n != "justificativa_txt":
                        v = 9999
                elif a["tipo"].startswith("varchar"):
                    v = None if v is None else str(v)
                at[n] = v
            n = at["tipo"]
            deduz = dict(tipo_ref={3: 4, 2: 1, 6: 1}.get(n), referencial_grav=97 if n not in (3, 9999) else None, situacao_marco=97 if n in (14, 15, 16) else None)
            for a, v in deduz.items():  # o que a regra oficial determina pelo tipo
                if v is not None and at[a] in (None, 9999):
                    at[a] = v
            at.update(latitude=at["latitude"] or f"{z.y():.8f}", longitude=at["longitude"] or f"{z.x():.8f}", justificativa_txt=2)
            novos.append(self._novo("C", dict(p=[q.x(), q.y()], at=at, fonte=rotulo or c.name(), ref=str(f.id()))))
        self._guardar("pontos_controle", camada=c.name(), novos=len(novos))
        return dict(novos=[dict(id=k, cod=self.est["C"][k]["at"]["cod_ponto"], tipo=self.est["C"][k]["at"]["tipo"], falta=[a for a, v in self.est["C"][k]["at"].items() if v == 9999]) for k in novos])

    def identificar_ponto(self, k, fonte, **atributos):
        """Preenche atributos de um ponto de controle, com os nomes da EDGV: identificar_ponto("C2", fonte="monografia", situacao_marco=1). mover=[x, y] em UTM muda o lugar; excluir=True tira."""
        if k not in self.est["C"]:
            return dict(erro=f"{k} não existe.")
        if not fonte:
            return dict(erro="Diga a fonte.")
        self._antes()
        if atributos.pop("excluir", False):
            del self.est["C"][k]
            self._guardar("identificar_ponto", ponto=k, excluido=True, fonte=fonte)
            return dict(excluido=k)
        m = atributos.pop("mover", None)
        ruim = [a for a in atributos if a not in self.est["C"][k]["at"]]
        if ruim:
            return dict(erro=f"Atributos desconhecidos: {', '.join(ruim)}.")
        if m:
            self.est["C"][k]["p"] = [float(m[0]), float(m[1])]
            z = self._tr(self.est["crs"], GEO).transform(QgsPointXY(*m))
            atributos = dict(dict(latitude=f"{z.y():.8f}", longitude=f"{z.x():.8f}"), **atributos)
        self.est["C"][k]["at"].update(atributos)
        self._guardar("identificar_ponto", ponto=k, fonte=fonte, **atributos)
        return dict(ponto=k, at=self.est["C"][k]["at"])


def so_maior(g, minimo=1.0):
    """Só os polígonos, sem farelo de recorte."""
    return une([poligono(p) for p in partes_area(g) if poligono(p).area() > minimo])
