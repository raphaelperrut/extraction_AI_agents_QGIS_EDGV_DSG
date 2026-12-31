# -*- coding: utf-8 -*-
"""Operações que o agente chama no QGIS. Toda função devolve um dicionário curto."""
import collections
import datetime
import json
import math
import os
import re
import uuid

from qgis.core import (
    NULL, QgsCoordinateReferenceSystem, QgsEditorWidgetSetup, QgsFeature, QgsFeatureRequest, QgsField, QgsFields, QgsGeometry, QgsPointXY, QgsProject, QgsVectorFileWriter, QgsVectorLayer, QgsWkbTypes)
from qgis.PyQt.QtCore import QMetaType

from . import nomes as N
from .base import GEO, leia, limpo
from .comum import CAMADAS, CLASSE, DE_QUEM, SERRA, TIPO, Comum, dec, r1
from .geometria import insere_vertice, linha, partes_area, poligono, ponto, une
from .contrato import Contrato

# valor inicial do que só serve à edição da carta
INICIAL = dict(visivel=1, justificativa_txt=2)
TXT = "varchar(255)"
ROTINAS = {  # as do DSGTools que rodam no fim, sobre o que ficou no banco
    "geometria inválida": "dsgtools:identifyandfixinvalidgeometries",
    "vértice duplicado": "dsgtools:identifyduplicatedvertexesalgorithm",
    "vértice não compartilhado em interseção": "dsgtools:identifyunsharedvertexonintersectionsalgorithm",
    "vértice não compartilhado em lado comum": "dsgtools:identifyunsharedvertexonsharededgesalgorithm",
}


class Toponimos(Contrato, Comum):
    """Uma tarefa: uma área e um banco. O estado fica na pasta de trabalho.

    Códigos: F é nome dado por uma fonte (IBGE, carta antiga...); T é topônimo aceito, que vai para o banco.
    """
    TRAVA = ("erros", "nomes_por_decidir", "quadros_da_carta_por_ler", "nenhuma_fonte_lida")
    GUARDA = ("topo",)

    def _abriu(self, janela):
        v = self.est["quadros"]["carta" if janela.startswith("C-") else "imagem"]["vistas"]
        if janela not in v:
            v[janela] = "aberta"
            self._guardar()

    TRABALHO = ("topo", "prox", "fontes", "nomear", "justificados", "fora", "apaga")

    def __init__(self, pasta, escala=None):
        self.pasta = os.path.abspath(pasta)
        os.makedirs(self.pasta, exist_ok=True)
        self.par, self.modelos = leia("parametros.json"), leia("modelo_toponimos.json")
        self.escala = escala or self.par["escala_padrao"]
        self.est = dict(area=None, crs=None, imagem=None, carta=None, mdt=None, destino={}, modelo="2.0", quadros={}, registro=[], topo={}, prox=1, fontes={}, fontes_lidas=[], nomear={}, justificados=[], fora=[], apaga=[], inicio=None)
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
        """Volta um passo. Depois de gravar(), não desfaz o que já foi para o banco: use o desfazer do QGIS."""
        d = self._arq("desfazer")
        fila = sorted(x for x in os.listdir(d) if x.endswith(".json")) if os.path.isdir(d) else []
        if not fila:
            return dict(erro="Nada para desfazer.")
        a = os.path.join(d, fila[-1])
        with open(a, encoding="utf-8") as f:
            self.est.update(json.load(f))
        os.remove(a)
        self._guardar("desfazer")
        return dict(toponimos=len(self.est["topo"]), fontes_por_decidir=len(self._abertas()), restam=len(fila) - 1)

    # ============================================================= preparo
    def criar_banco(self, caminho, modelo="2.0"):
        """Cria, num GeoPackage novo ou já existente, as camadas de localidade, topônimo fisiográfico, moldura e revisão que faltam, e carrega no projeto."""
        m = self.modelos[modelo]
        ident = [("id", TXT)] + ([("geocodigo", TXT)] if modelo == "2.0" else [])
        W = dict(p=QgsWkbTypes.Type.MultiPoint, l=QgsWkbTypes.Type.MultiLineString, a=QgsWkbTypes.Type.MultiPolygon)
        planos = [(n, W[c["geom"]], ident + [(a["nome"], a["tipo"]) for a in c["atributos"]] + [("observacao", TXT)]) for n, c in m["camadas"].items()]
        planos.append(("aux_moldura_a", W["a"], ident + [("nome", TXT), ("mi", TXT), ("inom", TXT), ("observacao", TXT)]))
        planos += [(f"aux_revisao_{s}", W[s], ident + [("descricao", TXT), ("subfase_id", "integer"), ("corrigido", "smallint"), ("justificativa", TXT), ("observacao", TXT)]) for s in "pla"]
        feitas = []
        for nome, geom, cs in planos:
            u = f"{caminho}|layername={nome}"
            nova = not (os.path.exists(caminho) and QgsVectorLayer(u, nome, "ogr").isValid())
            if nova:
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
            c = next((x for x in QgsProject.instance().mapLayersByName(nome) if self._fonte(x) == caminho), None)
            if c is None:
                c = QgsVectorLayer(u, nome, "ogr")
                QgsProject.instance().addMapLayer(c)
            if nome in m["camadas"]:
                if nova:
                    for a in self.modelos[modelo]["camadas"][nome]["atributos"]:
                        if a.get("valores"):
                            c.setEditorWidgetSetup(c.fields().indexOf(a["nome"]), QgsEditorWidgetSetup("ValueMap", {"map": [{f"{n} ({k})": k} for k, n in a["valores"].items()]}))
                    c.saveStyleToDatabase("dominios", "Nomes dos domínios da EDGV Topo na tabela", True, "")
                self.est["destino"][nome] = c.id()
        self.est["modelo"] = modelo
        self._guardar("criar_banco", caminho=caminho, modelo=f'{m["modelo"]} {m["versao"]}', novas=feitas)
        return dict(caminho=caminho, modelo=f'{m["modelo"]} {m["versao"]}', criadas=feitas, abertas=[p[0] for p in planos])

    @staticmethod
    def _fonte(c):
        if c.providerType() == "ogr":
            return c.source().split("|")[0]
        return re.sub(r"\s*(table|key|estimatedmetadata|srid|type|checkPrimaryKeyUnicity|sql)=.*", "", c.source())

    def definir(self, imagem=None, area=None, banco=None, carta=None, carta_rotulo=None, mdt=None, mdt_fator=1.0, teste=False):
        """Diz com que imagem, área, banco, carta antiga e relevo trabalhar.

        imagem: nome ou id da camada que o operador abriu no QGIS, arquivo ou WMS. A do Google é recusada, salvo teste=True. area: [xmin, ymin, xmax, ymax] em graus, camada de moldura (usa a seleção) ou "tela".
        banco: camada llp_localidade_p do banco de destino; as outras três são achadas pelo nome.
        carta: carta antiga georreferenciada, em raster; carta_rotulo diz escala e ano e vai para a fonte de cada nome lido.
        mdt: modelo do terreno, em raster; mdt_fator=0.01 se as altitudes estão em centímetros (FathomDEM).
        """
        if imagem:
            ruim = self._define_imagem(imagem, teste)
            if ruim:
                return ruim
        if area is not None:
            velha = self.est["area"]
            if not self._le_area(area):
                return dict(erro="Área vazia.")
            if velha and velha != self.est["area"] and (self.est["topo"] or self.est["fontes"]):
                self.est["area"], self._a = velha, None
                return dict(erro="Esta pasta já tem trabalho de outra área: use outra pasta.")
        if carta:
            c = self._camada(carta)
            if not c.crs().isValid():
                return dict(erro="A carta não tem sistema de coordenadas: georreferencie antes.")
            self.est["carta"] = dict(id=c.id(), rotulo=carta_rotulo or c.name())
        if mdt:
            self.est["mdt"] = dict(id=self._camada(mdt).id(), fator=mdt_fator)
        if banco:
            ref = self._camada(banco)
            dest = {n: next((c.id() for c in QgsProject.instance().mapLayersByName(n) if self._fonte(c) == self._fonte(ref)), None) for n in DE_QUEM}
            for n in [n for n, i in dest.items() if not i and ref.providerType() == "ogr"]:
                c = QgsVectorLayer(f"{self._fonte(ref)}|layername={n}", n, "ogr")
                if c.isValid():
                    QgsProject.instance().addMapLayer(c)
                    dest[n] = c.id()
            falta = [n for n, i in dest.items() if not i and n != "llp_localidade_a"]
            if falta:
                return dict(erro=f"Abra no projeto, do mesmo banco: {', '.join(falta)}. Em GeoPackage, criar_banco(caminho) cria as que faltam.")
            self.est.update(destino={n: i for n, i in dest.items() if i}, modelo="2.0" if "geocodigo" in self._camada(dest["llp_localidade_p"]).fields().names() else "1.4")
        self._ae = self._agua = None
        self.est["inicio"] = self.est["inicio"] or datetime.datetime.now().isoformat(timespec="seconds")
        self._guardar("definir", imagem=imagem, banco=banco, carta=self.est["carta"] and self.est["carta"]["rotulo"])
        return self.situacao()

    def situacao(self):
        """Onde a tarefa está e o que falta."""
        t = self.est["topo"].values()
        d = dict(modelo=f'{self.modelo["modelo"]} {self.modelo["versao"]}', escala=self.escala, sistema=self.est["crs"], imagem=self.est["imagem"], carta=self.est["carta"] and self.est["carta"]["rotulo"], mdt=bool(self.est["mdt"]), camadas_destino=sorted(self.est["destino"]))
        if self.est["area"]:
            d.update(area_km2=round(self._area().area() / 1e6, 2), localidades=sum(x["classe"] == "L" for x in t), fisiograficos=sum(x["classe"] == "R" for x in t), por_conferir_na_imagem=sum(not x["conferido"] for x in t),
                     fontes_lidas=self.est["fontes_lidas"], nomes_por_decidir=len(self._abertas()), nomes_para_outras_feicoes=len(self.est["nomear"]))
            if self.est["carta"]:
                j = self.janelas("carta")
                d.update(quadros_da_carta=j["total"], quadros_por_ler=j["por_ver"])
            falta = [n for n, x in dict(area_edificada=self._acha(self.par["camadas"]["area_edificada"]), agua=self._acha(self.par["camadas"]["agua"])).items() if not x]
            av = []
            if falta:
                av.append(f"Não abertas: {', '.join(falta)}. Sem elas o programa não acusa área edificada sem nome, localidade na água nem praia longe da água.")
            if not self.est["carta"]:
                av.append("Sem carta antiga: peça ao operador. No teste em Palmas, o IBGE trouxe 3 lugares numa folha em que a carta oficial tem 53 nomes.")
            if self.est.get("teste"):
                av.append("Imagem do Google ao fundo: só vale como teste do agente.")
            if av:
                d["avisos"] = av
        return d

    # ============================================================== decisão
    def _abertas(self):
        return [k for k, x in self.est["fontes"].items() if x["sit"] is None]

    @staticmethod
    def _numeros(ids, letras="FfTt"):
        """Aceita 4, "4", "F4" ou uma lista deles, e "F10-F25" para uma faixa."""
        out = []
        for i in [ids] if isinstance(ids, (int, str)) else ids or []:
            p = [x.strip().lstrip(letras) for x in str(i).split("-")]
            out += [str(k) for k in range(int(p[0]), int(p[-1]) + 1)] if len(p) == 2 else [str(int(p[0]))]
        return out

    def _pega(self, ids, de="topo"):
        ns = self._numeros(ids)
        ruim = [k for k in ns if k not in self.est[de]]
        return (ns, None) if ns and not ruim else (ns, dict(erro="Não existe.", ids=ruim))

    def _depois_da_fonte(self, rot):
        """Nome novo igual a um topônimo já aceito só soma a fonte; o resto fica por decidir."""
        somou = {}
        for k in self._abertas():
            x = self.est["fontes"][k]
            t = next((i for i, y in self.est["topo"].items() if self._casa(x, y) == "igual"), None)
            if t:
                x["sit"] = f"T{t}"
                self._soma_fonte(self.est["topo"][t], x)
                somou[f"F{k}"] = f"T{t} {x['nome']}"
        self._guardar()
        return dict(por_decidir=len(self._abertas()), **(dict(confirmam_o_que_ja_havia=somou) if somou else {}), veja="lista_fontes() e ver_fontes()")

    def _soma_fonte(self, t, x):
        l = t["de"].get("nome", "").split("; ") if t["de"].get("nome") else []
        if x["fonte"] not in l:
            t["de"]["nome"] = "; ".join(l + [x["fonte"]])
            if self._v("fonte_em_observacao") and (not t["at"].get("observacao") or str(t["at"]["observacao"]).startswith("Fonte do nome: ")):
                t["at"]["observacao"] = f"Fonte do nome: {t['de']['nome']}"[:255]
                t["mudou"] = True
        if x.get("populacao") and t["at"].get("tipo") in (1, 2, 3) and not t["at"].get("populacao"):
            t["at"]["populacao"], t["de"]["populacao"], t["mudou"] = x["populacao"], x["fonte"], True

    def _outro_da_mesma_fonte(self, k, g):
        """A mesma fonte escreve o nome duas vezes, longe um do outro: podem ser dois pedaços do lugar, e quem decide é o agente."""
        x = self.est["fontes"][k]
        return any(y["fonte"] == x["fonte"] and math.dist(x["p"], y["p"]) > 300 for y in (self.est["fontes"][i] for i in g))

    def _grupos(self):
        """Fontes abertas reunidas por lugar: [[k, k, ...]], a primeira é a que manda na posição."""
        ks, out = sorted(self._abertas(), key=int), []
        peso = {}
        for k in ks:
            x = self.est["fontes"][k]
            peso[k] = 0 if self.est["carta"] and x["fonte"] == self.est["carta"]["rotulo"] else 1  # o ponto do IBGE pode estar a quilômetros
        for k in ks:
            g = next((g for g in out if self._casa(self.est["fontes"][k], self.est["fontes"][g[0]]) == "igual" and not self._outro_da_mesma_fonte(k, g)), None)
            g.append(k) if g else out.append([k])
        return [sorted(g, key=lambda k: (peso[k], int(k))) for g in out]

    def _sugestao(self, g):
        """[classe, tipo] do lugar: manda a fonte oficial que informa o tipo, depois a carta, depois as outras; o palpite pelo nome fica por último."""
        fs = [self.est["fontes"][k] for k in g]
        com = [y for y in fs if self._diz_tipo(y) and fs[0]["classe"] in ("L", "O")]
        y = min(com, key=self._ordem) if com else fs[0]
        return y["classe"], y["tipo"]

    def _nome_que_vale(self, g):
        """A fonte que manda na grafia: a oficial, depois a carta, depois as outras."""
        return min((self.est["fontes"][k] for k in g), key=self._ordem)

    def _meus_nomes(self):
        return [(f"T{k}", x["at"].get("nome"), self._meio(x)) for k, x in self.est["topo"].items()] + [(f"F{k}", x["nome"], x["p"]) for k, x in self.est["fontes"].items() if not str(x["sit"]).startswith("T")]

    def lista_fontes(self, classe=None):
        """Nomes por decidir, um por lugar, com o que cada fonte diz, a sugestão e os nomes parecidos por perto. classe: "L", "R" ou "O" para ver só esses."""
        out = []
        for g in self._grupos():
            x = self.est["fontes"][g[0]]
            if classe and x["classe"] != classe:
                continue
            fs, (cl, ti) = [self.est["fontes"][k] for k in g], self._sugestao(g)
            par = [f"F{k} {y['nome']} ({y['fonte']}) a {math.dist(x['p'], y['p']):.0f} m" for k, y in self.est["fontes"].items() if k not in g and y["sit"] is None and self._casa(x, y) in ("parecido", "contido")]
            par += [f"F{k} {y['nome']} (outra vez na mesma fonte) a {math.dist(x['p'], y['p']):.0f} m" for k, y in self.est["fontes"].items() if k not in g and y["sit"] is None and self._casa(x, y) == "igual"]
            par += [f"T{k} {y['at']['nome']} a {math.dist(x['p'], self._meio(y)):.0f} m" for k, y in self.est["topo"].items() if self._casa(x, y) in ("parecido", "contido")]
            longe = [(math.dist(x["p"], self._meio(y)), k, y["at"]["nome"]) for k, y in self.est["topo"].items() if y["classe"] == cl and N.igual(x["nome"], y["at"].get("nome"), self.par["genericos"])]
            par += [f"T{k} {n} a {m:.0f} m: longe, mas pode ser o mesmo lugar com o ponto da fonte impreciso" for m, k, n in sorted(longe) if self._v("mesmo_lugar_m") < m < self._v("mesmo_nome_longe_m")]
            tipos = {(y["classe"], y["tipo"]) for y in fs}
            out.append({a: b for a, b in dict(id=f"F{g[0]}", nome=self._nome_que_vale(g)["nome"], sugere=f'{CLASSE[cl]}: {self._nome_tipo(cl, ti) if cl != "O" else ti}', tipo=ti if cl != "O" else None, precisa_linha=(cl, ti) == ("R", SERRA) and not x["linha"] or None,
                                              fontes=[f'{y["fonte"]}{" (" + y["texto"] + ")" if y["texto"] and y["texto"] != "lido na carta" else ""}' for y in fs], tambem=[f"F{k}" for k in g[1:]], grafias=sorted({y["nome"] for y in fs}) if len({y["nome"] for y in fs}) > 1 else None, distancia_entre_fontes_m=round(max(math.dist(x["p"], y["p"]) for y in fs)) if len(fs) > 1 else None,
                                              tipos_diferentes=[f"{CLASSE[c]} {t}" for c, t in tipos] if len(tipos) > 1 else None, bruto=x["bruto"] if N.chave(x["bruto"]) != N.chave(x["nome"]) else None, populacao=x["populacao"], parecidos=par, centro=r1(x["p"])).items() if b not in (None, [], "")})
        return dict(lugares=len(out), nomes=out)

    def ver_fontes(self, ids=None, pagina=1, colunas=4, linhas=3, px=300, lado=700.0):
        """Folha com os nomes por decidir, cada um no centro de um quadro da imagem, para ver se há um lugar ali e onde é o meio dele."""
        l = [g[0] for g in self._grupos()] if ids is None else self._numeros(ids)
        return self._painel([(f"F{k} {self.est['fontes'][k]['nome']}", self._item_f(k)) for k in l if k in self.est["fontes"]], "fontes", pagina, colunas, linhas, px, lado)

    def _item_f(self, k):
        x = self.est["fontes"][k]
        return (f"F{k} {x['nome']}", "O" if x["classe"] == "O" else "F", "l" if x["linha"] else "p", x["linha"] or [x["p"]])

    def _itens(self):
        l = [(f"T{k} {x['at'].get('nome')}", x["classe"], x["forma"], x["pts"]) for k, x in self.est["topo"].items()]
        return l + [self._item_f(g[0]) for g in self._grupos()]

    def _novo(self, classe, tipo, nome, pts, forma=None, fonte="", populacao=None, wkt=None):
        """Cria o topônimo, conferindo classe, tipo e primitiva. Devolve dict(id) ou dict(erro)."""
        nome = N.nome_proprio(nome)
        if not nome:
            return dict(erro="Falta o nome: topônimo sem nome não existe.")
        if classe not in ("L", "R"):
            return dict(erro="classe é L (localidade) ou R (topônimo fisiográfico). O resto é de outra subfase: use nomear() se a feição já existe, ou recusar() com o motivo.")
        forma = forma or ("l" if len(pts) > 1 else "p")
        cam = CAMADAS.get((classe, forma))
        if not cam:
            return dict(erro="Localidade não é linha.")
        if str(tipo) not in self._dominio(cam):
            outras = [f for (c, f), n in CAMADAS.items() if c == classe and str(tipo) in self._dominio(n)]
            if outras:
                return dict(erro=f"{self._nome_tipo(classe, tipo)} não existe como {dict(p='ponto', l='linha', a='polígono')[forma]} na EDGV Topo: dê {'a linha, do começo ao fim do nome, pela crista (ver com fundo=relevo)' if 'l' in outras else 'um ponto'}.")
            return dict(erro=f"O tipo {tipo} não existe. Veja tipos('{classe}').")
        if classe == "L" and tipo in (1, 2, 3) and not populacao:
            return dict(erro="Cidade e capital exigem população (regra oficial R142): informe populacao, com a fonte (Censo do IBGE).")
        if classe == "L" and tipo not in (1, 2, 3):
            populacao = None  # a mesma regra: nos outros tipos fica vazia
        if forma == "l":
            pts = [[p.x(), p.y()] for p in linha(pts).simplify(self._v("simplifica_m") / 4).asPolyline()]
        x = dict(classe=classe, forma=forma, pts=[list(p) for p in pts], wkt=wkt)
        g = self._g(x)
        if not g.within(self._area().buffer(1, 4)):
            return dict(erro="Fora da moldura, no todo ou em parte. Se o nome continua na carta vizinha, traga só o pedaço daqui.")
        v = {a["nome"]: INICIAL.get(a["nome"]) for a in self._atributos(cam)}
        v.update(nome=nome, tipo=int(tipo), observacao=f"Fonte do nome: {fonte}"[:255] if fonte and self._v("fonte_em_observacao") else None)
        if populacao:
            v["populacao"] = int(populacao)
        k = str(self.est["prox"])
        self.est["prox"] += 1
        self.est["topo"][k] = dict(x, at=v, de={a: fonte for a in ("nome", "tipo") + (("populacao",) if populacao else ())}, origem="extração", uid=str(uuid.uuid4()), db=None, mudou=True, conferido=False)
        return dict(id=k)

    def _ja_ha(self, classe, nome, pts):
        """Topônimo da mesma classe com o mesmo nome por perto."""
        x = dict(classe=classe, nome=nome, p=pts[len(pts) // 2])
        return next((k for k, y in self.est["topo"].items() if y["classe"] == classe and y["forma"] != "a" and self._casa(x, y) == "igual"), None)

    def aceitar(self, ids, classe=None, tipo=None, nome=None, populacao=None, posicao=None, vista=None, repetido=False):
        """Transforma nomes de fonte em topônimos. As outras fontes do mesmo lugar entram juntas.

        classe e tipo trocam a sugestão; nome corrige a grafia (só com um id). posicao: [x, y], ou a linha da serra [[x, y], ...], em pixels da vista ou em UTM.
        repetido=True: o mesmo nome já existe por perto e são mesmo dois lugares.
        """
        ns, ruim = self._pega(ids, "fontes")
        if ruim:
            return ruim
        if len(ns) > 1 and (nome or posicao or populacao):
            return dict(erro="Nome, posição e população são de um lugar só.")
        self._antes()
        grupos, novos, nao = {k: g for g in self._grupos() for k in g}, [], {}
        for k in ns:
            x = self.est["fontes"][k]
            if x["sit"]:
                if k not in grupos or x["sit"].startswith("recusada"):
                    nao[f"F{k}"] = f"Já decidida: {x['sit']}."
                continue
            g = grupos[k]
            cs, ts = self._sugestao(g)
            c = classe or cs
            t = tipo if tipo is not None else ts if c == cs else None
            if c == "O":
                nao[f"F{k}"] = f"{x['nome']}: {x['tipo']}. Se a feição já está no banco, use nomear(); se é localidade ou topônimo fisiográfico, diga classe e tipo."
                continue
            pts = None
            if posicao:
                pts = [self._coord(q, vista) for q in ([posicao] if isinstance(posicao[0], (int, float)) else posicao)]
            pts = pts or (x["linha"] if (c, t) == ("R", SERRA) and x["linha"] else [x["p"]])
            pop = populacao or next((self.est["fontes"][i]["populacao"] for i in g if self.est["fontes"][i]["populacao"]), None)
            vale = self._nome_que_vale(g)
            nm = nome or vale["nome"]
            ja = None if repetido else self._ja_ha(c, nm, pts)
            if ja:
                nao[f"F{k}"] = f"Já existe T{ja} {self.est['topo'][ja]['at']['nome']} a menos de {self._v('mesmo_lugar_m')} m. São dois lugares? repetido=True."
                continue
            r = self._novo(c, t, nm, pts, fonte=vale["fonte"], populacao=pop)
            if "erro" in r:
                nao[f"F{k}"] = f"{nm}: {r['erro']}"
                continue
            for i in sorted(g, key=lambda i: self._ordem(self.est["fontes"][i])):
                self.est["fontes"][i]["sit"] = f"T{r['id']}"
                self._soma_fonte(self.est["topo"][r["id"]], self.est["fontes"][i])
            novos.append(f"T{r['id']} {self.est['topo'][r['id']]['at']['nome']}")
        self._guardar("aceitar", quantos=len(novos), classe=classe, tipo=tipo)
        return dict(novos=novos, **(dict(nao_entraram=nao) if nao else {}), por_decidir=len(self._abertas()))

    def juntar(self, ids, id):
        """Estas fontes falam do mesmo lugar que o topônimo já aceito, com outra grafia ou sem o termo genérico: somam a fonte e saem da lista."""
        ns, ruim = self._pega(ids, "fontes")
        t, r2 = self._pega(id)
        if ruim or r2:
            return ruim or r2
        self._antes()
        for k in ns:
            self.est["fontes"][k]["sit"] = f"T{t[0]}"
            self._soma_fonte(self.est["topo"][t[0]], self.est["fontes"][k])
        self._guardar("juntar", fontes=[f"F{k}" for k in ns], id=f"T{t[0]}")
        return dict(juntadas=len(ns), fonte=self.est["topo"][t[0]]["de"]["nome"], por_decidir=len(self._abertas()))

    def recusar(self, ids, motivo):
        """O nome não entra: é de outra subfase, é endereço, não existe mais, é grafia errada de outro... O motivo vai para o relatório."""
        ns, ruim = self._pega(ids, "fontes")
        if ruim or not str(motivo or "").strip():
            return ruim or dict(erro="Diga o motivo.")
        ja = [f"F{k}" for k in ns if str(self.est["fontes"][k]["sit"]).startswith("T")]
        if ja:
            return dict(erro="Já aceitos: use excluir() no topônimo.", ids=ja)
        self._antes()
        for k in ns:
            self.est["fontes"][k]["sit"] = f"recusada: {motivo}"
        self._guardar("recusar", quantos=len(ns), motivo=motivo)
        return dict(recusados=len(ns), por_decidir=len(self._abertas()))

    def criar(self, nome, posicao, classe, tipo, fonte, vista=None, populacao=None, repetido=False):
        """Topônimo que nenhuma fonte lida trouxe com posição: informação do operador, reambulação, placa, site oficial. fonte é obrigatória e diz de onde veio o nome."""
        if not str(fonte or "").strip() or str(fonte).strip().lower() == "imagem":
            return dict(erro="Diga a fonte do nome. A imagem mostra que há um lugar, mas não diz como ele se chama.")
        if self._proibida(fonte):
            return dict(erro=self._proibida(fonte))
        pts = [self._coord(q, vista) for q in ([posicao] if isinstance(posicao[0], (int, float)) else posicao)]
        ja = None if repetido else self._ja_ha(classe, nome, pts)
        if ja:
            return dict(erro=f"Já existe T{ja} {self.est['topo'][ja]['at']['nome']} por perto. São dois lugares? repetido=True.")
        self._antes()
        r = self._novo(classe, tipo, nome, pts, fonte=fonte, populacao=populacao)
        if "erro" in r:
            return r
        self._guardar("criar", id=f"T{r['id']}", nome=nome, fonte=fonte)
        return dict(id=f"T{r['id']}", nome=self.est["topo"][r["id"]]["at"]["nome"], camada=CAMADAS[classe, self.est["topo"][r["id"]]["forma"]])

    # ============================================================== acerto
    def mover(self, id, posicao, vista=None, motivo="centro do lugar, visto na imagem"):
        """Leva o ponto para o lugar certo, ou refaz a linha da serra. Em pixels da vista ou em UTM."""
        ns, ruim = self._pega(id)
        if ruim:
            return ruim
        x, pts = self.est["topo"][ns[0]], [self._coord(q, vista) for q in ([posicao] if isinstance(posicao[0], (int, float)) else posicao)]
        if x["forma"] == "a":
            return dict(erro="É polígono: exclua e refaça com poligono().")
        forma = "l" if len(pts) > 1 else "p"
        if str(x["at"]["tipo"]) not in self._dominio(CAMADAS.get((x["classe"], forma), "llp_localidade_p")) or (x["classe"], forma) not in CAMADAS:
            return dict(erro=f"{self._nome_tipo(x['classe'], x['at']['tipo'])} não pode ser {'linha' if forma == 'l' else 'ponto'} na EDGV Topo.")
        g = linha(pts) if forma == "l" else ponto(pts[0])
        if not g.within(self._area().buffer(1, 4)):
            return dict(erro="Fora da moldura.")
        self._antes()
        d = self._g(x).distance(g)
        x.update(pts=[list(p) for p in pts], forma=forma, mudou=True, geom_igual=False)
        self._guardar("mover", id=f"T{ns[0]}", metros=round(d), motivo=motivo)
        return dict(id=f"T{ns[0]}", andou_m=round(d))

    def ao_cume(self, ids, raio=None):
        """Leva morro, montanha ou pico ao ponto mais alto do MDT em volta. Olhe o resultado com ver(fundo="relevo")."""
        ns, ruim = self._pega(ids)
        if ruim or not self.est["mdt"]:
            return ruim or dict(erro="Defina o MDT: definir(mdt=...).")
        self._antes()
        out = []
        for k in ns:
            x = self.est["topo"][k]
            c = self._cume(self._meio(x), raio or self._v("cume_m")) if x["forma"] == "p" and x["classe"] == "R" else None
            if not c or not self._dentro(c[0]):
                out.append(dict(id=f"T{k}", erro="não é ponto de relevo, ou o MDT não cobre o lugar"))
                continue
            d = math.dist(c[0], self._meio(x))
            x.update(pts=[list(c[0])], mudou=True, geom_igual=False)
            out.append(dict(id=f"T{k}", andou_m=round(d), altitude=round(c[1]), antes=round(c[2])))
        self._guardar("ao_cume", ids=[f"T{k}" for k in ns])
        return dict(movidos=out)

    def identificar(self, ids, nome=None, tipo=None, classe=None, populacao=None, fonte="", observacao=None):
        """Corrige nome, tipo, classe ou população de topônimos já aceitos. fonte é obrigatória."""
        ns, ruim = self._pega(ids)
        if ruim or not fonte:
            return ruim or dict(erro="Diga a fonte.")
        if self._proibida(fonte):
            return dict(erro=self._proibida(fonte))
        if len(ns) > 1 and (nome or populacao):
            return dict(erro="Nome e população são de um lugar só.")
        for k in ns:
            x = self.est["topo"][k]
            c, t = classe or x["classe"], x["at"].get("tipo") if tipo is None else tipo
            if classe and classe != x["classe"] and tipo is None:
                return dict(erro="Mudou a classe: diga também o tipo.")
            cam = CAMADAS.get((c, x["forma"]))
            if not cam or str(t) not in self._dominio(cam):
                return dict(erro=f"O tipo {t} não cabe em {CLASSE[c]} como {dict(p='ponto', l='linha', a='polígono')[x['forma']]}. Se é serra, dê a linha com mover() depois de escolher um tipo que aceite as duas formas, ou exclua e crie de novo.")
            if c == "L" and t in (1, 2, 3) and not (populacao or x["at"].get("populacao")):
                return dict(erro="Cidade e capital exigem população (regra oficial R142).")
        if nome is not None and not N.nome_proprio(nome):
            return dict(erro="Nome vazio não serve: se não há nome, exclua.")
        self._antes()
        for k in ns:
            x = self.est["topo"][k]
            if classe and classe != x["classe"]:
                x["at"] = {a["nome"]: x["at"].get(a["nome"], INICIAL.get(a["nome"])) for a in self._atributos(CAMADAS[classe, x["forma"]])} | dict(observacao=x["at"].get("observacao"))
                x["classe"] = classe
            if tipo is not None:
                x["at"]["tipo"], x["de"]["tipo"] = int(tipo), fonte
            if nome is not None:
                x["at"]["nome"], x["de"]["nome"] = N.nome_proprio(nome), fonte
                if self._v("fonte_em_observacao") and (not x["at"].get("observacao") or str(x["at"]["observacao"]).startswith("Fonte do nome: ")):
                    x["at"]["observacao"] = f"Fonte do nome: {fonte}"[:255]
            if populacao is not None:
                x["at"]["populacao"], x["de"]["populacao"] = int(populacao), fonte
            if x["classe"] == "L" and x["at"]["tipo"] not in (1, 2, 3):
                x["at"]["populacao"] = None
            if observacao is not None:
                x["at"]["observacao"] = observacao[:255] or None
            x["mudou"] = True
        self._guardar("identificar", ids=[f"T{k}" for k in ns], nome=nome, tipo=tipo, classe=classe, populacao=populacao, fonte=fonte)
        return dict(alterados=len(ns))

    def excluir(self, ids, motivo):
        """Tira topônimos. O motivo vai para o relatório."""
        ns, ruim = self._pega(ids)
        if ruim or not str(motivo or "").strip():
            return ruim or dict(erro="Diga o motivo.")
        self._antes()
        for k in ns:
            x = self.est["topo"].pop(k)
            self.est["fora"].append(dict(nome=x["at"].get("nome"), p=r1(self._meio(x)), motivo=motivo))
            if x["db"]:
                self.est["apaga"].append(x["db"])
            for f in self.est["fontes"].values():
                if f["sit"] == f"T{k}":
                    f["sit"] = f"recusada: {motivo}"
        self._guardar("excluir", ids=[f"T{k}" for k in ns], motivo=motivo)
        return dict(excluidos=len(ns), restam=len(self.est["topo"]))

    def poligono(self, id, camada="cobter_area_edificada_a", pontos=None, vista=None):
        """Localidade em área (llp_localidade_a), além do ponto. Só se o operador pedir.

        Sem pontos: usa os polígonos de camada que contêm a localidade. Com um ou mais pontos: os polígonos que contêm cada um. camada=None e três ou mais pontos: o contorno dado.
        """
        ns, ruim = self._pega(id)
        if ruim:
            return ruim
        x = self.est["topo"][ns[0]]
        if x["classe"] != "L" or x["forma"] != "p":
            return dict(erro="Só localidade em ponto.")
        ps = [self._coord(q, vista) for q in pontos or []]
        if camada is None:
            if len(ps) < 3:
                return dict(erro="Dê três ou mais pontos do contorno.")
            u = poligono([ps + [ps[0]]])
        else:
            alvo = [ponto(p) for p in ps] or [ponto(x["pts"][0])]
            u = une([g for g in self._geoms([self._camada(camada)]) if any(g.distance(p) < 1 for p in alvo)])
        u = u.intersection(self._area()) if not u.isEmpty() else u
        if u.isEmpty() or not u.isGeosValid():
            return dict(erro="Nenhum polígono ali, ou contorno inválido.")
        if str(x["at"]["tipo"]) not in self._dominio("llp_localidade_a"):
            return dict(erro=f"{self._nome_tipo('L', x['at']['tipo'])} não pode ser polígono neste modelo.")
        if "llp_localidade_a" not in self.est["destino"]:
            return dict(erro="O banco não tem llp_localidade_a.")
        self._antes()
        q = u.pointOnSurface().asPoint()
        r = self._novo("L", x["at"]["tipo"], x["at"]["nome"], [[q.x(), q.y()]], "a", x["de"].get("nome", ""), x["at"].get("populacao"), wkt=u.asWkt(4))
        if "erro" not in r:
            self._guardar("poligono", id=f"T{r['id']}", de=f"T{ns[0]}")
            return dict(id=f"T{r['id']}", hectares=round(u.area() / 1e4, 1))
        return r

    # ================================================== nomes de outras feições
    def sem_nome(self, todas=False):
        """Ilhas, rios, lagos, elementos fisiográficos e outras feições já extraídas sem nome, com o nome de fonte por decidir que está mais perto.

        Sem todas=True, só as que a regra oficial obriga a ter nome e as que têm um candidato a menos de 300 m.
        """
        out = []
        ab = {g[0]: self.est["fontes"][g[0]] for g in self._grupos()}
        for x in self._nomeaveis():
            if x["nome"] or x["id"] in self.est["nomear"]:
                continue
            d = sorted((round(x["g"].distance(ponto(f["p"]))), k) for k, f in ab.items() if f["classe"] == "O")
            d = [(m, k) for m, k in d if m < 300][:3]
            if todas or x["exige"] or d:
                q = x["g"].pointOnSurface().asPoint()
                out.append(dict(id=x["id"], nome_obrigatorio=x["exige"], candidatos=[f"F{k} {ab[k]['nome']} a {m} m" for m, k in d], centro=r1((q.x(), q.y()))))
        return dict(feicoes=len(out), lista=out[:60])

    def nomear(self, id, nome=None, fonte=None, f=None):
        """Dá nome a uma feição de outra subfase que está sem nome. id: o de sem_nome(), como "elemnat_ilha_a 3". f: a fonte F de onde vem o nome.

        Só preenche campo vazio. Nome que já existe e parece errado se aponta ao operador, não se troca aqui.
        """
        x = next((y for y in self._nomeaveis() if y["id"] == id), None)
        if x is None:
            return dict(erro="Feição não encontrada. Veja sem_nome(todas=True).")
        if x["nome"]:
            return dict(erro=f"Já tem nome: {x['nome']}. Este agente não troca nome de outra subfase.")
        ns = []
        if f:
            ns, ruim = self._pega(f, "fontes")
            if ruim:
                return ruim
            nome, fonte = nome or self.est["fontes"][ns[0]]["nome"], fonte or self.est["fontes"][ns[0]]["fonte"]
        if not N.nome_proprio(nome) or not fonte:
            return dict(erro="Diga nome e fonte.")
        if self._proibida(fonte):
            return dict(erro=self._proibida(fonte))
        self._antes()
        self.est["nomear"][id] = dict(nome=N.nome_proprio(nome), fonte=fonte, lid=x["lid"], fid=x["fid"], feito=False)
        for k in ns:
            for i in next((g for g in self._grupos() if k in g), [k]):
                self.est["fontes"][i]["sit"] = f"nome de {id}"
        self._guardar("nomear", id=id, nome=nome, fonte=fonte)
        return dict(id=id, nome=self.est["nomear"][id]["nome"])

    # =============================================================== visão
    def ver_toponimos(self, ids=None, pagina=1, colunas=4, linhas=3, px=300, lado=700.0):
        """Folha com os topônimos aceitos, cada um no centro de um quadro da imagem. Sem ids, os que você ainda não conferiu."""
        l = self._numeros(ids) if ids else [k for k, x in self.est["topo"].items() if not x["conferido"]]
        return self._painel([(f"T{k} {self.est['topo'][k]['at'].get('nome')} [{self._nome_tipo(self.est['topo'][k]['classe'], self.est['topo'][k]['at'].get('tipo'))}]",
                              (f"T{k} {self.est['topo'][k]['at'].get('nome')}", self.est["topo"][k]["classe"], self.est["topo"][k]["forma"], self.est["topo"][k]["pts"])) for k in l if k in self.est["topo"]], "toponimos", pagina, colunas, linhas, px, lado)

    def conferidos(self, ids):
        """A posição destes foi olhada na imagem e está boa."""
        ns, ruim = self._pega(ids)
        if ruim:
            return ruim
        for k in ns:
            self.est["topo"][k]["conferido"] = True
        self._guardar("conferidos", quantos=len(ns))
        return dict(por_conferir=sum(not x["conferido"] for x in self.est["topo"].values()))

    # =========================================================== validação
    def _apontamentos(self):
        d = {f"T{k}": dict(x, cam=CAMADAS[x["classe"], x["forma"]], g=self._g(x)) for k, x in self.est["topo"].items()}
        just = {(j["id"], j["codigo"]) for j in self.est["justificados"]}
        out = []
        for cod, grau, fs, p, texto, campo in self._regras_do_conjunto(d):
            alvo = fs or [f"S {round(p[0], -1):.0f} {round(p[1], -1):.0f}"]
            if grau == "erro" or not any((f, cod) in just for f in alvo):
                out.append((cod, grau, alvo, p, texto))
        for k, x in d.items():
            if x["origem"] != "banco" and not x["de"].get("nome"):
                out.append(("F00", "erro", [k], self._meio(x), "Nome sem fonte"))
            if self._proibida(f'{x["de"].get("nome") or ""} {x["at"].get("observacao") or ""}'):
                out.append(("A04", "conferir", [k], self._meio(x), "A fonte anotada é só de consulta (OpenStreetMap ou Google): trocar por fonte oficial, carta antiga ou campo"))
        for i, y in self.est["fontes"].items():  # quem manda no nome e no tipo é a fonte oficial
            k = str(y["sit"])
            if k in d and self._ordem(y) == 0:
                x, t = d[k], d[k]["at"].get("tipo")
                if self._diz_tipo(y) and x["classe"] == "L" and y["tipo"] != t:
                    out.append(("F03", "conferir", [k], self._meio(x), f"tipo: {self._nome_tipo('L', t)}, e a fonte oficial ({y['fonte']}) diz {self._nome_tipo('L', y['tipo'])}"))
                if N.outra_grafia(x["at"].get("nome"), y["nome"], self.par["genericos"]):
                    out.append(("F02", "conferir", [k], self._meio(x), f"nome: {x['at'].get('nome')}, e a fonte oficial ({y['fonte']}) escreve {y['nome']}"))
        return out

    def justificar(self, id, codigo, motivo):
        """Registra por que um apontamento 'conferir' não é erro. id e codigo são os do apontamento."""
        if not str(motivo or "").strip():
            return dict(erro="Diga o motivo.")
        achou = [c for c, g, fs, _, _ in self._apontamentos() if g != "erro" and c == codigo and id in fs]
        if not achou:
            return dict(erro="Não há apontamento desses para conferir. Erro se corrige, não se justifica.")
        self._antes()
        self.est["justificados"].append(dict(id=id, codigo=codigo, motivo=motivo))
        self._guardar("justificar", id=id, codigo=codigo, motivo=motivo)
        return dict(justificados=len(self.est["justificados"]))

    def validar(self, camada=True):
        """Regras oficiais, forma do nome, tipo contra o nome, primitiva, moldura, repetição, sobreposição, água, relevo e área edificada sem nome."""
        e = self._apontamentos()
        if camada:
            self._memoria("Topônimos: apontamentos", "Point", self.est["crs"], ["codigo", "descricao", "id"], [(ponto(q), [c, t, ", ".join(fs)]) for c, _, fs, q, t in e], "#ff0000", 2.5)
        return dict(erros=sum(g == "erro" for _, g, _, _, _ in e), a_conferir=sum(g != "erro" for _, g, _, _, _ in e), resumo=dict(collections.Counter(c for c, *_ in e)),
                    exemplos=[dict(codigo=c, grau=g, id=fs, descricao=t, centro=r1(q)) for c, g, fs, q, t in sorted(e, key=lambda x: x[1] != "erro")][:60])

    # ============================================================ gravação
    def _acha_no_banco(self, c, db):
        """fid atual da feição: pelo id, que não muda ao salvar; pelo fid se o id está vazio ou repetido."""
        if db["uid"]:
            l = [f.id() for f in c.getFeatures(QgsFeatureRequest().setFlags(QgsFeatureRequest.Flag.NoGeometry).setSubsetOfAttributes([c.fields().indexOf("id")])) if str(f["id"]) == db["uid"]]
            if len(l) == 1:
                return l[0]
            if db["fid"] not in l:
                return None
        return db["fid"] if db["fid"] is not None and c.getFeature(db["fid"]).isValid() else None

    def pendencias(self):
        """O que falta antes de gravar."""
        s, v = self.situacao(), self.validar(False)
        d = dict(erros=v["erros"], a_conferir=v["a_conferir"], nomes_por_decidir=s["nomes_por_decidir"], quadros_da_carta_por_ler=s.get("quadros_por_ler", 0), por_conferir_na_imagem=s["por_conferir_na_imagem"] if self.est["imagem"] else 0, nenhuma_fonte_lida=not self.est["fontes_lidas"])
        return {k: x for k, x in d.items() if x}

    def gravar(self, mesmo_com_pendencias=False, salvar=False):
        """Põe os topônimos no banco e o nome nas feições de nomear(). Deixa em edição, para o operador conferir e salvar.

        Regravar só mexe no que mudou. Feição que já estava no banco e você não tocou fica como estava, com todos os atributos.
        """
        if not self.est["destino"]:
            return dict(erro="Diga o banco em definir(banco=...) ou use criar_banco().")
        pend = self.pendencias()
        pend, rev = self._divide(pend)
        if pend and not mesmo_com_pendencias:
            return dict(erro="Há pendências; resolva ou chame com mesmo_com_pendencias=True e diga por quê.", pendencias=pend, para_o_revisor=rev, exemplos=self.validar(False)["exemplos"][:10])
        por = collections.defaultdict(list)
        for x in self.est["topo"].values():
            por[CAMADAS[x["classe"], x["forma"]]].append(x)
        falta = [n for n in por if n not in self.est["destino"]]
        if falta:
            return dict(erro=f"O banco não tem {', '.join(falta)}.")
        cont, sai = collections.Counter(), collections.defaultdict(list)
        for db in self.est["apaga"]:
            sai[db["cam"]].append(db)
        for x in self.est["topo"].values():  # mudou de ponto para linha, ou de classe: sai de uma camada e entra em outra
            if x["db"] and x["db"]["cam"] != CAMADAS[x["classe"], x["forma"]]:
                sai[x["db"]["cam"]].append(x["db"])
                x["db"] = None
        tocadas = {n: self._camada(self.est["destino"][n]) for n in set(por) | set(sai)}
        dar = {i: v for i, v in self.est["nomear"].items() if not v["feito"]}
        outras = {v["lid"]: self._camada(v["lid"]) for v in dar.values()}
        for c in list(tocadas.values()) + list(outras.values()):
            if not c.isEditable() and not c.startEditing():
                return dict(erro=f"A camada {c.name()} não aceita edição.")
        for n, c in tocadas.items():
            c.beginEditCommand("Agente de topônimos")
            t, nomes, multi, novas = self._tr(self.est["crs"], c.crs()), c.fields().names(), QgsWkbTypes.isMultiType(c.wkbType()), []
            for db in sai[n]:
                fid = self._acha_no_banco(c, db)
                if fid is not None:
                    c.deleteFeature(fid)
                    cont["apagadas"] += 1
            for x in por[n]:
                fid = self._acha_no_banco(c, x["db"]) if x["db"] else None
                if fid is not None and not x["mudou"]:
                    cont["sem mudança"] += 1
                    continue
                g = self._g(x)
                g.transform(t)
                if multi:
                    g.convertToMultiType()
                if fid is not None:
                    if not x.get("geom_igual"):
                        c.changeGeometry(fid, g)
                    f = c.getFeature(fid)
                    if x.pop("id_novo", None):
                        c.changeAttributeValue(fid, nomes.index("id"), x["uid"])
                        x["db"] = dict(cam=n, uid=x["uid"], fid=fid)
                    for a, z in x["at"].items():
                        if a in nomes and limpo(f[a]) != z:
                            c.changeAttributeValue(fid, nomes.index(a), NULL if z is None else z)
                    cont["alteradas"] += 1
                else:
                    f = QgsFeature(c.fields())
                    f.setGeometry(g)
                    for a, z in dict(x["at"], id=x["uid"], geocodigo=x["uid"]).items():
                        if a in nomes:
                            f.setAttribute(a, NULL if z is None else z)
                    novas.append(f)
                    x["db"] = dict(cam=n, uid=x["uid"], fid=None)
                    cont["novas"] += 1
            ok = c.addFeatures(novas) if novas else True
            c.endEditCommand()
            if not ok:
                return dict(erro=f"O QGIS recusou as feições em {n}.")
        ocupadas = []
        for i, v in dar.items():
            c = outras[v["lid"]]
            f = c.getFeature(v["fid"])
            if not f.isValid() or limpo(f["nome"]):  # alguém nomeou ou apagou nesse meio-tempo
                ocupadas.append(i)
                continue
            c.changeAttributeValue(v["fid"], c.fields().indexOf("nome"), v["nome"])
            v["feito"] = True
            cont["nomes em outras camadas"] += 1
        for x in self.est["topo"].values():
            x["mudou"] = False
        self.est["apaga"] = []
        try:
            fim = self.dsgtools()
        except Exception as x:  # um defeito do complemento não pode perder a gravação
            fim = self.est["dsgtools"] = dict(rodou=False, aviso=f"O DSGTools parou: {(str(x).strip().splitlines() or [type(x).__name__])[-1][:300]}")
        self._poe_duvidas()
        if salvar:
            todas = {**{n: self._camada(i) for n, i in self.est["destino"].items()}, **{v["lid"]: self._camada(v["lid"]) for v in self.est["nomear"].values()}}  # inclui o que uma gravação anterior deixou em edição
            for c in todas.values():
                if c.isEditable() and not c.commitChanges():
                    return dict(erro=f"Falha ao salvar {c.name()}.", detalhe=c.commitErrors())
        self._guardar("gravar", feicoes={n: len(l) for n, l in por.items()}, salvo=salvar, pendencias=pend)
        return dict(feicoes={n: len(l) for n, l in sorted(por.items())}, o_que_mudou=dict(cont), **(dict(nao_nomeadas=ocupadas) if ocupadas else {}), salvo=salvar, pendencias=pend, para_o_revisor=rev, dsgtools=fim, conferencia=self.conferir(), relatorio=self._conta_ao_revisor(self.relatorio()["arquivo"]))

    def conferir(self):
        """Relê o banco e compara com o trabalho: quantidade, nome vazio, atributos e regras."""
        d, n = {}, {}
        for cam, i in self.est["destino"].items():
            l = [x for x in self._le(cam, self._camada(i)) if x["g"] is not None]
            n[cam] = len(l)
            d.update({f"{cam} {x['fid']}": x for x in l})
        e = [x for x in self._regras_do_conjunto(d) if x[1] == "erro"]
        return dict(no_banco=n, no_trabalho=len(self.est["topo"]), erros=len(e), exemplos=[f"{', '.join(x[2])}: {x[4]}" for x in e[:10]], ok=len(d) == len(self.est["topo"]) and not e)

    # ============================================================= DSGTools
    def dsgtools(self, corrigir=True):
        """Passo final, que gravar() já chama: roda no que está no banco, só na área de trabalho, as rotinas do DSGTools de geometria inválida e de vértice não compartilhado, e corrige.

        Corrige: tira vértice repetido, conserta polígono inválido e insere o vértice que falta onde as feições se encontram. Roda de novo para conferir. O que não dá para corrigir sozinho volta em 'sobrou'.
        Só mexe nas camadas de localidade e topônimo. Serra é apoio de texto e não divide vértice com rio nem estrada.
        """
        from qgis.core import QgsApplication
        faltam = [a for a in ROTINAS.values() if not QgsApplication.processingRegistry().algorithmById(a)]
        if faltam:
            r = dict(rodou=False, aviso="O DSGTools não está instalado ou ativo neste QGIS: peça ao operador para ativar o complemento e chame dsgtools() de novo.", faltam=faltam)
            self.est["dsgtools"] = r
            self._guardar("dsgtools", rodou=False)
            return r
        antes, onde = self._roda_dsgtools()
        depois, feitos = dict(antes), collections.Counter()
        for _ in range(4 if corrigir else 0):  # a geometria inválida trava as rotinas de vértice: conserta, roda de novo e só então vê o resto
            f = self._corrige_dsgtools(onde) if onde else None
            if not f:
                break
            feitos += f
            depois, onde = self._roda_dsgtools()
            antes = {k: depois[k] if n is None else n for k, n in antes.items()}
        r = dict(rodou=True, achados=antes, corrigidos=dict(feitos), depois=depois, ok=all(n == 0 for n in depois.values()), sobrou=[f"{rot}: {txt} em {self._em_trabalho(p)}" for rot, p, txt in onde[:20]])
        self.est["dsgtools"] = r
        self._guardar("dsgtools", achados=sum(n or 0 for n in antes.values()), corrigidos=sum(feitos.values()), depois=sum(n or 0 for n in depois.values()))
        return r

    def _em_trabalho(self, p):
        """Ponto do banco no sistema de trabalho, o que ver(centro=...) aceita."""
        q = self._tr(self._camada(self.est["destino"]["llp_localidade_p"]).crs(), self.est["crs"]).transform(QgsPointXY(*p))
        return r1((q.x(), q.y()))

    def _linhas_dsgtools(self):
        r = self.est.get("dsgtools")
        if not r or not r["rodou"]:
            return ["**As rotinas do DSGTools não rodaram.** " + (r["aviso"] if r else "O trabalho ainda não foi gravado.")]
        return ["| Rotina | Antes | Depois |", "|---|---|---|"] + [f"| {k} | {'não rodou' if n is None else n} | {'não rodou' if r['depois'][k] is None else r['depois'][k]} |" for k, n in r["achados"].items()] + ["", "Corrigido: " + (", ".join(f"{k} {n}" for k, n in r["corrigidos"].items()) or "nada a corrigir") + "."] + [f"- Sobrou, {x}." for x in r["sobrou"]]

    def _na_area(self):
        """{camada: [feições que tocam a área de trabalho, da camada do banco]}."""
        out = {}
        for n, i in self.est["destino"].items():
            c = self._camada(i)
            a = QgsGeometry(self._area())
            a.transform(self._tr(self.est["crs"], c.crs()))
            out[n] = [f for f in c.getFeatures(QgsFeatureRequest().setFilterRect(a.boundingBox())) if f.hasGeometry() and f.geometry().intersects(a)] + [f for f in c.getFeatures() if not f.hasGeometry()]
        return out

    def _roda_dsgtools(self):
        """Roda as rotinas em cópias na memória, para não olhar outras folhas nem mexer na seleção do operador: ({rotina: apontamentos}, [(rotina, ponto em coordenadas do banco, texto)])."""
        import processing
        cop = {}
        for n, fs in self._na_area().items():
            if fs:
                c = self._camada(self.est["destino"][n])
                m = QgsVectorLayer(f"{QgsWkbTypes.displayString(c.wkbType())}?crs={c.crs().authid()}&field=origem:integer", n, "memory")
                l = []
                for f in fs:
                    g = QgsFeature(m.fields())
                    g.setAttributes([int(f.id())])
                    g.setGeometry(f.geometry())
                    l.append(g)
                m.dataProvider().addFeatures(l)
                cop[n] = m
        cont, onde = {k: 0 for k in ROTINAS}, []

        def roda(rot, **d):
            try:
                fs = list(processing.run(ROTINAS[rot], dict(d, SELECTED=False, FLAGS="memory:"))["FLAGS"].getFeatures())
            except Exception:
                if not cont["geometria inválida"]:
                    raise
                cont[rot] = None  # parou por causa da geometria inválida
                return
            for f in fs:
                if cont[rot] is None:
                    return
                cont[rot] += 1
                p = f.geometry().centroid().asPoint() if f.hasGeometry() and not f.geometry().isEmpty() else QgsPointXY(0, 0)
                onde.append((rot, (p.x(), p.y()), str(f["reason"]) if "reason" in f.fields().names() else ""))
        for n, m in cop.items():
            roda("geometria inválida", INPUT=m, IGNORE_CLOSED=False, TYPE=False)
        for n, m in cop.items():
            if DE_QUEM[n][1] != "p":
                roda("vértice duplicado", INPUT=m)
        ps, ls, as_ = ([m for n, m in cop.items() if DE_QUEM[n][1] == f] for f in "pla")
        if ls or as_:  # só pontos não têm vértice a compartilhar
            graus = next(iter(cop.values())).crs().isGeographic()
            roda("vértice não compartilhado em interseção", INPUT_POINTS=ps, INPUT_LINES=ls, INPUT_POLYGONS=as_)
            roda("vértice não compartilhado em lado comum", INPUT_LINES=ls, INPUT_POLYGONS=as_, SEARCH_RADIUS=1e-6 if graus else .1)
        return cont, onde

    def _corrige_dsgtools(self, onde):
        """Corrige no banco, em edição, e traz a geometria corrigida para o trabalho."""
        feitos, mexidos = collections.Counter(), collections.defaultdict(dict)
        faltam = [p for rot, p, _ in onde if rot.startswith("vértice não")]
        for n, fs in self._na_area().items():
            forma, c = DE_QUEM[n][1], self._camada(self.est["destino"][n])
            perto = 1e-6 if c.crs().isGeographic() else .1
            for f in fs:
                if forma == "p" or not f.hasGeometry():
                    continue
                g = QgsGeometry(f.geometry())
                k = g.constGet().nCoordinates()
                g.removeDuplicateNodes(perto / 100)
                tirou = k - g.constGet().nCoordinates()
                if forma == "a" and not g.isGeosValid():
                    v = g.makeValid()
                    ps = sorted((poligono(a) for a in partes_area(v)), key=lambda q: -q.area())
                    if ps and ps[0].isGeosValid() and sum(q.area() for q in ps[1:]) < .05 * ps[0].area():  # laço pequeno na borda. Se o contorno se cruza ao meio, só refazendo
                        g = ps[0]
                        feitos["polígono inválido consertado"] += 1
                        mexidos[n][f.id()] = g
                if tirou > 0:
                    feitos["vértice duplicado retirado"] += tirou
                    mexidos[n][f.id()] = g
                for p in faltam:
                    q = QgsPointXY(*p)
                    if g.closestVertex(q)[4] <= (perto / 100) ** 2:
                        continue
                    if insere_vertice(g, q, perto):
                        feitos["vértice inserido"] += 1
                        mexidos[n][f.id()] = g
        for n, l in mexidos.items():
            c = self._camada(self.est["destino"][n])
            if not c.isEditable():
                c.startEditing()
            c.beginEditCommand("Agente de topônimos: DSGTools")
            for fid, g in l.items():
                if QgsWkbTypes.isMultiType(c.wkbType()):
                    g.convertToMultiType()
                c.changeGeometry(fid, g)
            c.endEditCommand()
            for y in self._le(n, c):  # o trabalho fica igual ao banco
                x = next((x for x in self.est["topo"].values() if y["fid"] in l and x["db"] and x["db"]["cam"] == n and x["uid"] == y["uid"]), None)
                if x:
                    x.update(pts=y["pts"], wkt=y["g"].asWkt(4) if y["forma"] == "a" else None)
        return feitos

    # ============================================================= corretor
    def carregar_do_destino(self):
        """Modo corretor: traz do banco os topônimos da área, para corrigir com as mesmas ferramentas. O que você não tocar não muda no banco."""
        self.est["so_flags"] = True
        if not self.est["destino"] or not self.est["area"]:
            return dict(erro="Defina a área e o banco antes.")
        self._antes()
        self.est.update(topo={}, prox=1, apaga=[], justificados=[], fora=[], nomear={})
        varias, vistos, repetidos, vazias = [], set(), [], 0
        for n, i in self.est["destino"].items():
            for x in self._le(n, self._camada(i)):
                if x["g"] is None:
                    self.est["apaga"].append(dict(cam=n, uid="", fid=x["fid"]))
                    vazias += 1
                    continue
                k = str(self.est["prox"])
                self.est["prox"] += 1
                self.est["topo"][k] = dict(classe=x["classe"], forma=x["forma"], pts=x["pts"], wkt=x["g"].asWkt(4) if x["forma"] == "a" else None, at=x["at"], de={}, origem="banco", uid=x["uid"] or str(uuid.uuid4()),
                                           db=dict(cam=n, uid=x["uid"], fid=x["fid"]), mudou=False, geom_igual=True, conferido=True)
                if x["partes"] > 1 and x["forma"] != "a":
                    varias.append(f"T{k}")
                if not x["uid"] or x["uid"] in vistos:  # sem id, ou cópia de outra feição: ganha id próprio ao gravar
                    self.est["topo"][k].update(uid=str(uuid.uuid4()), id_novo=True, mudou=True)
                    repetidos.append(f"T{k}")
                vistos.add(x["uid"])
        self._guardar("carregar_do_destino", feicoes=len(self.est["topo"]))
        return dict(self.situacao(), **(dict(com_mais_de_uma_parte=varias) if varias else {}), **(dict(id_novo_ao_gravar=repetidos) if repetidos else {}), **(dict(sem_geometria_serao_apagadas=vazias) if vazias else {}))

    def flags(self):
        """Modo corretor: apontamentos do revisor ainda abertos, com a posição para ver() e o topônimo mais próximo."""
        out, gs = [], {k: self._g(x) for k, x in self.est["topo"].items()}
        for s in "pla":
            for c in QgsProject.instance().mapLayersByName(f"aux_revisao_{s}"):
                t = self._tr(c.crs(), self.est["crs"])
                for x in c.getFeatures():
                    if limpo(x["corrigido"]) in (1, True) or not x.hasGeometry():
                        continue
                    g = QgsGeometry(x.geometry())
                    g.transform(t)
                    q = (g.pointOnSurface() if s != "l" else g.interpolate(g.length() / 2)).asPoint()
                    d = sorted((round(h.distance(ponto((q.x(), q.y())))), k) for k, h in gs.items())[:3]
                    db = re.search(r" em (.+)$", str(limpo(x["observacao"]) or ""))
                    alvo = [f"T{k}" for k, y in self.est["topo"].items() if y["db"] and db and f"{y['db']['cam']} {y['db']['fid']}" in db.group(1).split(", ")]
                    out.append(dict(camada=c.name(), fid=x.id(), descricao=limpo(x["descricao"]), alvo=alvo, centro=r1((q.x(), q.y())), perto=[f"T{k} {self.est['topo'][k]['at'].get('nome')} a {m} m" for m, k in d if m < 500]))
        return dict(abertos=len(out), flags=out)

    def fechar_flag(self, camada, fid, justificativa):
        """Marca o apontamento como corrigido e escreve o que foi feito. Fica em edição, sem salvar."""
        if not str(justificativa or "").strip():
            return dict(erro="Diga o que foi feito.")
        c = self._camada(camada)
        if not c.isEditable():
            c.startEditing()
        i = c.fields().indexOf("corrigido")
        c.changeAttributeValue(fid, i, True if c.fields()[i].type() == QMetaType.Type.Bool else 1)
        return dict(fechado=c.changeAttributeValue(fid, c.fields().indexOf("justificativa"), justificativa[:255]))

    # ============================================================ relatório
    def tabela_atributos(self):
        """Por camada e atributo: quantas preenchidas, valores e de onde vieram."""
        por, out = collections.defaultdict(list), []
        for x in self.est["topo"].values():
            por[CAMADAS[x["classe"], x["forma"]]].append(x)
        for n in CAMADAS.values():
            for a in self._atributos(n) + [dict(nome="observacao")] if por[n] else []:
                k, l = a["nome"], por[n]
                v = [x for x in l if x["at"].get(k) is not None]
                val = collections.Counter(a["valores"].get(str(x["at"][k]), str(x["at"][k])) if a.get("valores") else str(x["at"][k]) for x in v)
                fon = collections.Counter(x["de"].get(k) or ("banco" if x["origem"] == "banco" else "o agente" if k == "observacao" else "valor inicial") for x in v)
                mais = val.most_common(6)
                out.append(dict(camada=n, atributo=k, preenchidas=len(v), vazias=len(l) - len(v), valores=(", ".join(f"{x} ({q})" if q > 1 else x for x, q in mais) + (f" e mais {len(val) - 6}" if len(val) > 6 else "")) or "-", fontes=", ".join(f"{x}: {q}" for x, q in fon.most_common(6)) or "-"))
        return out

    def ficha(self):
        """Os topônimos, um a um: é a tabela para mostrar ao operador."""
        l = [dict(id=f"T{k}", camada=CAMADAS[x["classe"], x["forma"]], nome=x["at"].get("nome"), tipo=f'{x["at"].get("tipo")} {self._nome_tipo(x["classe"], x["at"].get("tipo"))}', populacao=x["at"].get("populacao"), fonte=x["de"].get("nome") or x["origem"], centro=r1(self._meio(x))) for k, x in self.est["topo"].items()]
        return sorted(l, key=lambda x: (x["camada"], x["tipo"], str(x["nome"])))

    def resumo(self):
        """Medidas para o relato."""
        t, km2 = list(self.est["topo"].values()), self._area().area() / 1e6
        h = [datetime.datetime.fromisoformat(x["hora"]) for x in self.est["registro"] if x.get("hora")]
        pausa = sum((b - c).total_seconds() for c, b in zip(h, h[1:]) if (b - c).total_seconds() > 900)
        tempo = (h[-1] - h[0]).total_seconds() - pausa if len(h) > 1 else 0
        f = self.est["fontes"].values()
        return dict(area_km2=round(km2, 2), total=len(t), por_tipo=dict(collections.Counter(f'{CLASSE[x["classe"]]}: {self._nome_tipo(x["classe"], x["at"].get("tipo"))}' for x in t)), com_mais_de_uma_fonte=sum("; " in x["de"].get("nome", "") for x in t),
                    nomes_lidos=dict(collections.Counter(x["fonte"] for x in f)), recusados=dict(collections.Counter(x["sit"].split(": ", 1)[1] for x in f if x["sit"] and x["sit"].startswith("recusada")).most_common()),
                    nomes_em_outras_feicoes=len(self.est["nomear"]), minutos=round(tempo / 60, 1), minutos_por_km2=round(tempo / 60 / km2, 2) if km2 else None)

    def relatorio(self):
        """relatorio.md na pasta de trabalho."""
        v, r, s = self.validar(False), self.resumo(), self.situacao()
        t = ["# Relatório da extração de topônimos", ""] + (["**TESTE: imagem do Google ao fundo. Não serve de produto.**", ""] if self.est.get("teste") else []) + [f'Modelo: {s["modelo"]}. Escala: 1:{self.escala:,}'.replace(",", ".") + f'. Sistema de trabalho: {self.est["crs"]}. Área: {dec(r["area_km2"], 2)} km².', "",
             f'- Topônimos: {r["total"]} ({s["localidades"]} localidades e {s["fisiograficos"]} fisiográficos). Com mais de uma fonte: {r["com_mais_de_uma_fonte"]}.',
             "- Nomes lidos: " + (", ".join(f"{k} {n}" for k, n in r["nomes_lidos"].items()) or "nenhum") + ".",
             f'- Carta antiga: {s["carta"] or "não usada"}' + (f'; {s["quadros_da_carta"] - s["quadros_por_ler"]} de {s["quadros_da_carta"]} quadros lidos' if s["carta"] else "") + ".",
             f'- Tempo do primeiro ao último passo, sem pausas de mais de 15 minutos: {dec(r["minutos"])} min para {dec(r["area_km2"], 2)} km².', "", "## Topônimos", "", "| Id | Camada | Nome | Tipo | População | Fonte do nome |", "|---|---|---|---|---|---|"]
        t += [f'| {x["id"]} | {x["camada"]} | {x["nome"]} | {x["tipo"]} | {x["populacao"] or "-"} | {x["fonte"]} |' for x in self.ficha()]
        t += ["", "## Nomes dados a feições de outras subfases", ""] + ([f'- {i}: {x["nome"]} ({x["fonte"]}).' for i, x in self.est["nomear"].items()] or ["Nenhum."])
        t += ["", "## Atributos", "", "| Camada | Atributo | Preenchidas | Vazias | Valores | De onde veio |", "|---|---|---|---|---|---|"]
        t += [f'| {x["camada"]} | {x["atributo"]} | {x["preenchidas"]} | {x["vazias"]} | {x["valores"]} | {x["fontes"]} |' for x in self.tabela_atributos()]
        t += ["", "## O que ficou de fora", ""]
        t += [f'- {x["nome"]} ({x["fonte"]}): {x["sit"].split(": ", 1)[1]}.' for x in self.est["fontes"].values() if x["sit"] and x["sit"].startswith("recusada")]
        t += [f'- Excluído, {x["nome"]} em {x["p"]}: {x["motivo"]}.' for x in self.est["fora"]] + [f'- Por decidir: F{g[0]} {self.est["fontes"][g[0]]["nome"]}.' for g in self._grupos()]
        t += ["", "## DSGTools", ""] + self._linhas_dsgtools()
        t += ["", "## Consultas ao OpenStreetMap", ""] + self._linhas_osm()
        t += ["", "## Validação", "", f'Erros: {v["erros"]}. A conferir: {v["a_conferir"]}.', ""] + [f'- {x["codigo"]} {", ".join(x["id"])}: {x["descricao"]}' for x in v["exemplos"]]
        t += [f'- Justificado, {x["id"]}, {x["codigo"]}: {x["motivo"]}' for x in self.est["justificados"]]
        t += ["", "## Observações dos quadros", ""] + ([f"- {k}: {x}" for q in self.est["quadros"].values() for k, x in q["vistas"].items() if x != "conferida"] or ["Nenhuma."])
        t += ["", "## Passos", ""] + [f'- {x.get("hora", "")} {x["acao"]}: ' + ", ".join(f"{k}={str(z)[:120]}" for k, z in x.items() if k not in ("hora", "acao") and z is not None) for x in self.est["registro"]]
        with open(self._arq("relatorio.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(t) + "\n")
        return dict(arquivo=self._arq("relatorio.md"), erros=v["erros"])

    def _mostra(self):
        """Espelho do trabalho, para o operador acompanhar na tela."""
        if not self.est["crs"]:
            return
        for f, tipo, tam in (("p", "Point", 2.4), ("l", "LineString", 0.8)):
            self._memoria(f"Topônimos: {'pontos' if f == 'p' else 'linhas'} em trabalho", tipo, self.est["crs"], ["id", "nome", "tipo"],
                          [(self._g(x), [f"T{k}", x["at"].get("nome"), self._nome_tipo(x["classe"], x["at"].get("tipo"))]) for k, x in self.est["topo"].items() if x["forma"] == f], "#ffe600", tam)
