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
    QgsCoordinateReferenceSystem, QgsEditorWidgetSetup, QgsFeature, QgsFeatureRequest, QgsField, QgsFields, QgsGeometry, QgsPointXY, QgsProject,
    QgsVectorFileWriter, QgsVectorLayer, QgsWkbTypes, NULL)
from qgis.PyQt.QtCore import QMetaType, QRectF
from qgis.PyQt.QtGui import QColor, QFont, QImage, QPainter, QPen

from . import geometria as G
from .base import GEO, caixa_texto, leia, limpo
from .comum import ANTROPICO, ENERGIA, MINERAL, NAO_OFICIAL, NO_DA_REDE, NOME_FORMA, NOME_ORIGEM, OCUPACAO, ORDEM, POUSO, SUBESTACAO, TIPO, VERTICAL, Comum, dec, geom, grande, meio, r1
from .geometria import linha, partes_area, poligono, ponto
from .contrato import Contrato

# valor inicial do que só serve à edição da carta, e do que a imagem não diz
INICIAL = dict(situacao_fisica=3, visivel=1, justificativa_txt=2, exibir_linha_rotulo=2, tipo_produto=0, forma_extracao=5, revestimento=0, uso_pista=0, posicao_relativa=0, simb_ponto=2,
               material_construcao=0, sobreposto_transportes=2, exibir_lado_simbologia=1)
PROPOSTA = dict(campo=(OCUPACAO, 298), solar=(ENERGIA, 406), solo=(MINERAL, 4))


class Planimetria(Contrato, Comum):
    """Uma tarefa: uma área, uma imagem e um banco. O estado fica na pasta de trabalho.

    Códigos: uma letra por classe e um número (O12 ocupação do solo, X mineral, E energia, I infraestrutura, P pista de pouso, D duto, H hidrovia, N fisiográfico, A corte e aterro,
    C cerca e muro, U área de uso, V obstáculo vertical); Q é proposta do programa; F é feição de uma fonte externa.
    """
    TRAVA = ("erros", "janelas_por_ver", "fontes_nao_consultadas")
    GUARDA = ("fe",)

    TRABALHO = ("fe", "prox", "prop", "fontes", "justificados", "anotacoes", "fora", "apaga", "declarados", "abaixo", "divergencias")

    def __init__(self, pasta, escala=None):
        self.pasta = os.path.abspath(pasta)
        os.makedirs(self.pasta, exist_ok=True)
        self.par, self.modelos = leia("parametros.json"), leia("modelo_planimetria.json")
        self.escala = escala or self.par["escala_padrao"]
        self.est = dict(area=None, crs=None, imagem=None, mde=None, destino={}, modelo="2.0", camadas_limite=None, sem_prerequisitos=None, vistas={}, registro=[], fe={}, prox=1, prop={}, fontes={}, fontes_lidas=[],
                        justificados=[], anotacoes=[], fora=[], apaga=[], declarados={}, abaixo=[], inicio=None, ja_havia=0, teste=False, origens={}, consultas={}, divergencias=[], fontes_olhadas=[], sem_fontes=None)
        if os.path.exists(self._arq("estado.json")):
            with open(self._arq("estado.json"), encoding="utf-8") as f:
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
        return dict(feicoes=len(self.est["fe"]), restam=len(fila) - 1)

    def catalogo(self, busca=""):
        """O que esta subfase extrai: grupo, classe, códigos, mínimos em metros nesta escala e como aparece na imagem. busca filtra por palavra."""
        out = []
        for r in self.par["tipos"]:
            ts = {str(t): self._nome_tipo(r["classe"], t) for t in r["tipos"] if self._formas(r["classe"], t)}
            if not ts or busca.lower() not in json.dumps([r, ts, self.par["grupos"][r["grupo"]]], ensure_ascii=False).lower():
                continue
            m = "não entra: " + r["fora"] if r.get("fora") else "; ".join(x for x in (f"polígono a partir de {self._m2(r):.0f} m²" if r["area_mm2"] else "", f"linha a partir de {self._m(r):.0f} m" if r["linha_mm"] else "", "ponto" if r["ponto"] else "") if x)
            out.append(dict(classe=self._letra(r["classe"]), camada=r["classe"], tipos=ts, minimo=m, grupo=r["grupo"], **{k: r[k] for k in ("como", "opcional", "nota") if r.get(k)}, **({"so_com_fonte": True} if r.get("so_fonte") else {})))
        return out

    # ============================================================= preparo
    def criar_banco(self, caminho, modelo="2.0"):
        """Cria um GeoPackage de teste com as camadas de planimetria, moldura e revisão, na EDGV Topo, e carrega no projeto."""
        if os.path.exists(caminho):
            return dict(erro="O arquivo já existe; use definir() com as camadas dele ou outro nome.", caminho=caminho)
        m, txt = self.modelos[modelo], "varchar(255)"
        ident = [("id", txt)] + ([("geocodigo", txt)] if modelo == "2.0" else [])
        W = dict(p=QgsWkbTypes.Type.MultiPoint, l=QgsWkbTypes.Type.MultiLineString, a=QgsWkbTypes.Type.MultiPolygon)
        planos = [(n, W[c["geom"]], ident + [(a["nome"], a["tipo"]) for a in c["atributos"]] + [("observacao", txt)]) for n, c in m["camadas"].items()]
        planos.append(("aux_moldura_a", W["a"], ident + [("nome", txt), ("mi", txt), ("inom", txt), ("observacao", txt)]))
        planos += [(f"aux_revisao_{s}", W[s], ident + [("descricao", txt), ("subfase_id", "integer"), ("corrigido", "smallint"), ("justificativa", txt), ("observacao", txt)]) for s in "pla"]
        for i, (nome, g, cs) in enumerate(planos):
            fs = QgsFields()
            for n, t in cs:
                c = QgsField(n, TIPO[t.split("(")[0]])
                if t.startswith("varchar"):
                    c.setLength(255)
                fs.append(c)
            o = QgsVectorFileWriter.SaveVectorOptions()
            o.driverName, o.layerName, o.fileEncoding, o.layerOptions = "GPKG", nome, "UTF-8", ["GEOMETRY_NAME=geom", "FID=fid"]
            if i:
                o.actionOnExistingFile = QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
            w = QgsVectorFileWriter.create(caminho, fs, g, QgsCoordinateReferenceSystem(GEO), QgsProject.instance().transformContext(), o)
            if w.hasError() != QgsVectorFileWriter.WriterError.NoError:
                raise RuntimeError(w.errorMessage())
            del w
        self.est["modelo"] = modelo
        for nome, _, _ in planos:
            c = QgsVectorLayer(f"{caminho}|layername={nome}", nome, "ogr")
            d = m["camadas"].get(nome)
            if d:
                for a in d["atributos"]:
                    if a.get("valores"):
                        c.setEditorWidgetSetup(c.fields().indexOf(a["nome"]), QgsEditorWidgetSetup("ValueMap", {"map": [{f"{n} ({k})": k} for k, n in a["valores"].items()]}))
                c.saveStyleToDatabase("dominios", "Nomes dos domínios da EDGV Topo na tabela", True, "")
                self.est["destino"][nome] = c.id()
            QgsProject.instance().addMapLayer(c)
        self._guardar("criar_banco", caminho=caminho, modelo=f'{m["modelo"]} {m["versao"]}')
        return dict(caminho=caminho, modelo=f'{m["modelo"]} {m["versao"]}', camadas=[p[0] for p in planos])

    @staticmethod
    def _fonte(c):
        if c.providerType() == "ogr":
            return c.source().split("|")[0]
        return re.sub(r"\s*(table|key|estimatedmetadata|srid|type|checkPrimaryKeyUnicity|sql)=.*", "", c.source())

    def definir(self, imagem=None, area=None, banco=None, linhas=None, mde=None, sem_prerequisitos=None, sem_fontes=None, teste=False):
        """Diz com que imagem, área e banco trabalhar.

        imagem: nome ou id da camada aberta no projeto: ortoimagem local ou serviço WMS. Google Satellite é recusado; teste=True o aceita, só para teste que o operador pediu, e o relatório sai marcado. area: [xmin, ymin, xmax, ymax] em graus, camada de moldura (usa a seleção) ou "tela".
        banco: qualquer camada de planimetria do banco de destino (por exemplo infra_elemento_energia_p); as outras são achadas pelo nome.
        O que outro agente já gravou nessas camadas (dutos, pista de pouso, comporta...) é lido e aproveitado, para não repetir.
        linhas: camadas com outro nome: {"R": vias, "F": ferrovia, "H": drenagem, "agua": massa d'água, "area_edificada": ..., "edificacao": ...}, cada uma uma lista.
        mde: camada raster de elevação, para a altitude do obstáculo vertical. sem_prerequisitos: motivo, dito pelo operador, para trabalhar sem as vias.
        sem_fontes: motivo, dito pelo operador, para trabalhar sem nenhum dado oficial nem carta antiga aberta no projeto.
        """
        if imagem:
            e = self._usa_imagem(imagem, teste)
            if e:
                return dict(erro=e)
        if sem_fontes:
            self.est["sem_fontes"] = sem_fontes
        if mde:
            self.est["mde"] = self._camada(mde).id()
        if area is not None:
            velha = self.est["area"]
            if not self._le_area(area):
                return dict(erro="Área vazia.")
            if velha and velha != self.est["area"] and (self.est["fe"] or self.est["prop"]):
                self.est["area"], self._a = velha, None
                return dict(erro="Esta pasta já tem trabalho de outra área: use outra pasta.")
        if sem_prerequisitos:
            self.est["sem_prerequisitos"] = sem_prerequisitos
        if linhas is not None:
            self.est["camadas_limite"] = linhas
        if banco:
            ref = self._camada(banco)
            nomes, dest = dict.fromkeys(list(self.modelos["2.0"]["camadas"]) + list(self.modelos["1.4"]["camadas"])), {}
            for n in nomes:
                c = next((c for c in QgsProject.instance().mapLayersByName(n) if self._fonte(c) == self._fonte(ref)), None)
                if not c and ref.providerType() == "ogr":
                    c = QgsVectorLayer(f"{self._fonte(ref)}|layername={n}", n, "ogr")
                    if c.isValid():
                        QgsProject.instance().addMapLayer(c)
                    else:
                        c = None
                if c:
                    dest[n] = c.id()
            if not dest:
                return dict(erro="Essa camada não é de um banco com camadas de planimetria da EDGV Topo.")
            self.est.update(destino=dest, modelo="2.0" if "geocodigo" in ref.fields().names() else "1.4")
        self._ae = self._agua = self._vias = self._edif = None
        self.est["inicio"] = self.est["inicio"] or datetime.datetime.now().isoformat(timespec="seconds")
        if self.est["area"] and self.est["destino"] and not self.est["fe"] and not self.est["apaga"]:
            self._traz()
        self._guardar("definir", imagem=imagem, banco=banco)
        return self.situacao()

    def situacao(self):
        """Onde a tarefa está e o que falta."""
        d = dict(modelo=f'{self.modelo["modelo"]} {self.modelo["versao"]}', escala=self.escala, sistema=self.est["crs"], imagem=self.est["imagem"], camadas_destino=len(self.est["destino"]))
        falta = [n for n in self._camadas() if self.est["destino"] and n not in self.est["destino"]]
        if falta:
            d["camadas_que_o_banco_nao_tem"] = falta
        if self._imagem_proibida():
            d["erro_imagem"] = "A imagem é do Google, que não se usa em produção: chame definir(imagem=...) com a ortoimagem local ou o WMS."
        elif self._imagem_google():
            d["teste"] = "Imagem do Google: este trabalho é só teste, não é produção."
        if self.est["area"]:
            j, p = self.janelas(), self.prerequisitos()
            d.update(prerequisitos=p, janelas=j["total"], janelas_por_ver=j["por_ver"], feicoes=len(self.est["fe"]), ja_estavam_no_banco=self.est["ja_havia"], por_grupo=self._por_grupo(), grupos_sem_resposta=self._sem_resposta(),
                     propostas_abertas=len(self._abertas()), fontes_por_resolver=sum(x["sit"] is None for x in self.est["fontes"].values()), fontes_lidas=self.est["fontes_lidas"])
            if p["faltam"]:
                d["aviso"] = f"Não estão abertas: {', '.join(p['faltam'])}. No fluxo da DSG vêm antes da planimetria; sem elas ficam de fora as checagens de via por cima, água, ferrovia e edificação."
        return d

    def _grupo(self, x):
        r = self._regra(x["classe"], x["at"].get("tipo"))
        return r["grupo"] if r else None

    def _por_grupo(self):
        return dict(collections.Counter(self._grupo(x) for x in self.est["fe"].values()))

    def _sem_resposta(self):
        """Grupos do catálogo que não têm feição e que você ainda não disse que não existem na área."""
        tem = self._por_grupo()
        return [g for g in self.par["grupos"] if not tem.get(g) and g not in self.est["declarados"]]

    def declarar(self, grupos, motivo):
        """Diz que um grupo do catálogo não tem feição nesta área, e com base em quê. É o que garante que toda classe foi procurada."""
        gs = [grupos] if isinstance(grupos, str) else list(grupos)
        ruim = [g for g in gs if g not in self.par["grupos"]]
        if ruim or not motivo:
            return dict(erro="Grupo inexistente ou sem motivo.", grupos=self.par["grupos"])
        self._antes()
        self.est["declarados"].update({g: motivo for g in gs})
        self._guardar("declarar", grupos=gs, motivo=motivo)
        return dict(faltam=self._sem_resposta())

    # ============================================================ propostas
    def _abertas(self):
        return [k for k, x in self.est["prop"].items() if x["sit"] is None]

    @staticmethod
    def _numeros(ids):
        """Aceita 4, "O4", uma lista deles, ou "F10-F25" para uma faixa."""
        out = []
        for i in [ids] if isinstance(ids, (int, str)) else ids or []:
            p = [re.sub(r"\D", "", x) for x in str(i).split("-")]
            out += [str(k) for k in range(int(p[0]), int(p[-1]) + 1)] if len(p) == 2 else [str(int(p[0]))]
        return out

    def _g(self, x):
        return geom(x["forma"], x["pts"], x.get("furos"))

    def propor(self, tipos=("campo", "solar", "solo")):
        """Procura na imagem campo e quadra, painel solar e solo escavado, e numera como propostas (Q). Não grava nada: você olha e decide cada uma.

        É só ajuda para o olho: conte com muita sugestão errada, e com muita feição que ele não vê.
        """
        self._antes()
        achados = self._procura(tipos)
        feitos = [self._g(x) for x in self.est["fe"].values()] + [poligono([x["pts"]]) for x in self.est["prop"].values()] + [geom(x["forma"], x["pts"]) for x in self.est["fontes"].values() if x["forma"] == "a"]
        ind, agua, novos = G.indice(feitos), self._hidro(), 0
        solos = G.une([g if g.isGeosValid() else g.makeValid() for g in (poligono([r["cantos"].tolist()]) for t, r in achados if t == "solo")])
        l = [(t, r["cantos"].tolist(), r["nota"]) for t, r in achados if t != "solo"]
        l += [("solo", [list(q) for q in a[0][:-1]], 1.0) for a in G.partes_area(solos.simplify(2.0) if not solos.isEmpty() else solos)]
        self._predios()
        for t, pts, nota in sorted(l, key=lambda z: -z[2]):
            g = poligono([pts])
            g = g if g.isGeosValid() else g.makeValid()
            c = g.centroid().asPoint()
            if not self._dentro((c.x(), c.y())) or not agua.isEmpty() and agua.intersection(g).area() > .5 * g.area() or t == "campo" and (self._sobre_eixo(g) or nota < .55):
                continue
            if t == "campo" and any(self._edif[k].intersection(g).area() > .3 * g.area() for k in self._iedif.intersects(g.boundingBox())):
                continue
            if any(feitos[k].type().value == 2 and feitos[k].makeValid().intersection(g).area() > .5 * g.area() for k in ind.intersects(g.boundingBox())):
                continue
            k = str(max(map(int, self.est["prop"]), default=0) + 1)
            self.est["prop"][k] = dict(sugere=t, forma="a", pts=[[round(a, 2), round(o, 2)] for a, o in pts], nota=nota, m2=round(g.area()), sit=None)
            novos += 1
        self._guardar("propor", novas=novos)
        ab = [self.est["prop"][k]["sugere"] for k in self._abertas()]
        return dict(novas=novos, abertas=len(ab), por_tipo=dict(collections.Counter(ab)), veja="ver_propostas()")

    def aceitar(self, ids, tipo=None, classe=None, motivo="visto na imagem", **atributos):
        """Transforma propostas em feição. Sem tipo: campo vira 298 (outras quadras), solar vira 406, solo vira 4 (mina ou pedreira). Diga o tipo certo sempre que a imagem mostrar."""
        ns = self._numeros(ids)
        ruim = [k for k in ns if k not in self.est["prop"] or self.est["prop"][k]["sit"]]
        if ruim:
            return dict(erro="Proposta inexistente ou já decidida.", propostas=ruim)
        novas, nao = [], {}
        for k in ns:
            x = self.est["prop"][k]
            c, t = PROPOSTA[x["sugere"]]
            c = self._classe(classe) if classe else c
            r = self._entra(c, t if tipo is None else tipo, "a", x["pts"], "imagem", "proposta", motivo, atributos)
            if "erro" in r:
                nao[f"Q{k}"] = r["erro"]
            else:
                x["sit"] = r["id"]
                novas.append(r["id"])
        self._guardar("aceitar", quantas=len(novas), motivo=motivo)
        return dict(novas=novas, nao_aceitas=nao, abertas=len(self._abertas()))

    def recusar(self, ids, motivo):
        """A proposta não é da planimetria. O motivo (terreno vazio, lavoura, telhado, piscina, pátio pequeno...) vai para o relatório."""
        ns = self._numeros(ids)
        ruim = [k for k in ns if k not in self.est["prop"] or self.est["prop"][k]["sit"]]
        if ruim or not motivo:
            return dict(erro="Proposta inexistente, já decidida, ou sem motivo.", propostas=ruim)
        self._antes()
        for k in ns:
            self.est["prop"][k]["sit"] = f"recusada: {motivo}"
        self._guardar("recusar", quantas=len(ns), motivo=motivo)
        return dict(recusadas=len(ns), abertas=len(self._abertas()))

    # ============================================================= desenho
    def _crs_destino(self, cam):
        i = self.est["destino"].get(cam) or next(iter(self.est["destino"].values()), None)
        return self._camada(i).crs() if i else QgsCoordinateReferenceSystem(GEO)

    def _iniciais(self, classe, forma, tipo, g):
        """Valores iniciais dos atributos, com o que a posição já diz."""
        v = {a["nome"]: INICIAL.get(a["nome"]) for a in self._atributos(f"{classe}_{forma}")}
        if classe == ANTROPICO:
            v["sobreposto_transportes"] = 1 if self._perto_de_eixo(g, "RF", self.par["via_no_corte_m"]["valor"]) is not None else 2
        if classe == POUSO and "altitude" in v:
            v["altitude"] = self._altitude(meio(forma, self._pontos_de(g, forma)))
        if classe == MINERAL and tipo == 1:
            v.update(tipo_produto=48 if "48" in self._dominio(f"{classe}_{forma}", "tipo_produto") else 0, forma_extracao=6)
        if classe == MINERAL and tipo == 8:
            v.update(tipo_produto=3, forma_extracao=6)
        if classe == MINERAL and tipo == 6:
            v["tipo_produto"] = 34
        return v

    def _entra(self, classe, tipo, forma, pts, fonte, origem, motivo, at, reto=None, registra=True):
        """Põe uma feição no trabalho, com corte na moldura, forma pelo mínimo, atributos iniciais e ligação de torre com linha."""
        at = {k: v for k, v in at.items() if v is not None}
        r = self._regra(classe, tipo)
        if r and r.get("so_fonte") and fonte == "imagem":
            return dict(erro=f"{r['nome']}: a imagem não basta, diga a fonte.")
        partes = self._recorta(forma, pts)
        if not partes:
            return dict(erro="Fora da área de trabalho.")
        ids, erros = [], []
        if registra:
            self._antes()
        for p in partes:
            f, q, med = self._forma(classe, tipo, forma, p)
            if not f:
                erros.append(q)
                if "abaixo do mínimo" in q:
                    self.est["abaixo"].append(dict(p=r1(meio(forma, p)), motivo=q))
                continue
            if f == "p" and r.get("ponto_na_area_edificada") == "so_com_nome" and not at.get("nome") and self._na_edificada(ponto(q[0])):
                erros.append(f"{r['nome']} menor que {self._m2(r):.0f} m² dentro da área edificada só entra se for referência, com nome (ET-RDG 2025).")
                continue
            cam = f"{classe}_{f}"
            q = [[round(a, 3), round(b, 3)] for a, b in q]
            if f == "a" and reto is not False and r.get("reto") and len(partes) == 1 and (reto or len(q) == 4 and G.desvio(q) < 12):
                q = self._reto(q, self._crs_destino(cam))
            g = geom(f, q)
            if origem != "fonte" and self._copia(f, q, self._referencias()):
                erros.append("Geometria igual à de dado não oficial (OpenStreetMap ou semelhante). Ele é só referência: desenhe pela imagem.")
                continue
            dup = [k for k, x in self.est["fe"].items() if x["classe"] == classe and x["at"].get("tipo") == tipo and x["forma"] == f and
                   (self._g(x).distance(g) < (1 if tipo == 1401 else self.par["repetida_m"]["valor"]) if f == "p" else self._parecidas(self._g(x), g, f))]
            if dup:
                erros.append(f"Já existe {self._rot(dup[0])} ali.")
                continue
            v = self._iniciais(classe, f, tipo, g)
            if "tipo" in v:
                v["tipo"] = tipo
            v["observacao"] = None
            ruim = [k for k in at if k not in v]
            v.update({k: z for k, z in at.items() if k in v})
            if v.get("nome"):
                v["nome"] = grande(v["nome"])
            k = str(self.est["prox"])
            self.est["prox"] += 1
            self.est["fe"][k] = dict(classe=classe, forma=f, pts=q, furos=[], medida=med, at=v, de=dict({a: fonte for a in at if a in v}, tipo=fonte), origem=origem, motivo=motivo, uid=str(uuid.uuid4()), db=None, mudou=True)
            ids.append(self._rot(k))
            if ruim:
                erros.append(f"Atributo que não existe em {cam}: {', '.join(ruim)}.")
            if classe == ENERGIA:
                self._liga(k)
            if classe == ENERGIA and f == "a" and tipo in SUBESTACAO:  # regra oficial: subestação em polígono leva o ponto dentro
                ids += self._ponto_da_subestacao(k, fonte, origem)
        for i in ids:
            self._consulta_fontes(i[1:])
        if not ids:
            return dict(erro=erros[0])
        x = self.est["fe"][ids[0][1:]]
        return dict(id=ids[0], ids=ids, forma=NOME_FORMA[x["forma"]], medida=x["medida"], **(dict(avisos=erros) if erros else {}))

    # ------------------------------------------------------ rede de energia
    def _liga(self, k):
        """Linha de energia e torre têm de coincidir: leva o vértice da linha até a torre vizinha, ou cria o vértice."""
        x, perto = self.est["fe"][k], self.par["torre_perto_m"]["valor"]
        nos = [(i, y) for i, y in self.est["fe"].items() if y["classe"] == ENERGIA and y["forma"] == "p" and y["at"].get("tipo") in NO_DA_REDE]
        lin = [(i, y) for i, y in self.est["fe"].items() if y["classe"] == ENERGIA and y["forma"] == "l" and y["at"].get("tipo") in (302, 303)]
        if x["forma"] == "l":
            for i, y in nos:
                self._encosta(x, y["pts"][0], perto)
        elif x["forma"] == "p" and x["at"].get("tipo") in NO_DA_REDE:
            d = sorted((linha(y["pts"]).distance(ponto(x["pts"][0])), i) for i, y in lin)
            for m, i in d:
                if m < perto:
                    self._encosta(self.est["fe"][i], x["pts"][0], perto)

    @staticmethod
    def _encosta(x, p, perto):
        """Faz a linha x passar exatamente por p, se passa a menos de perto metros."""
        pts = x["pts"]
        i = min(range(len(pts)), key=lambda j: math.dist(pts[j], p))
        if math.dist(pts[i], p) < perto:
            if math.dist(pts[i], p) > 1e-6:
                pts[i] = list(p)
                x.update(mudou=True, geom_igual=False)
            return True
        g = linha(pts)
        if g.distance(ponto(p)) < perto:
            _, _, depois, _ = g.closestSegmentWithContext(QgsPointXY(*p))
            pts.insert(depois, list(p))
            x.update(mudou=True, geom_igual=False)
            return True
        return False

    def _ponto_da_subestacao(self, k, fonte, origem):
        x = self.est["fe"][k]
        g = self._g(x)
        if any(y["classe"] == ENERGIA and y["forma"] == "p" and y["at"].get("tipo") in SUBESTACAO and g.contains(self._g(y)) for y in self.est["fe"].values()):
            return []
        pontas = [q for y in self.est["fe"].values() if y["classe"] == ENERGIA and y["forma"] == "l" for q in (y["pts"][0], y["pts"][-1]) if g.contains(ponto(q))]
        q = [round(v, 3) for v in (pontas[0] if pontas else meio("a", x["pts"]))]
        v = self._iniciais(ENERGIA, "p", x["at"]["tipo"], ponto(q))
        v.update(tipo=x["at"]["tipo"], nome=x["at"].get("nome"), observacao=None)
        n = str(self.est["prox"])
        self.est["prox"] += 1
        self.est["fe"][n] = dict(classe=ENERGIA, forma="p", pts=[q], furos=[], medida=0, at=v, de=dict(x["de"]), origem=origem, motivo="ponto exigido dentro da subestação em polígono", uid=str(uuid.uuid4()), db=None, mudou=True)
        self._liga(n)
        return [self._rot(n)]

    def desenhar(self, classe, tipo, pontos, vista=None, forma=None, fonte="imagem", reto=None, redondo=False, motivo="visto na imagem", **atributos):
        """Uma feição, pelos cantos ou vértices em ordem. classe: letra ou nome da camada. Com vista, os pontos são pixels do arquivo de ver().

        forma: "a" contorno, "l" linha. Sem ela: três pontos ou mais são contorno, se o tipo aceita; senão, linha. O programa troca para ponto, ou recusa, conforme o mínimo da norma.
        reto: campo, quadra, subestação e painel com quatro cantos saem em esquadro; três cantos bastam para um retângulo. reto=False mantém o contorno. redondo=True: centro e um ponto da borda.
        """
        c = self._classe(classe)
        if not c:
            return dict(erro="Classe inexistente.", classes={v: k for k, v in self.par["letras"].items()})
        p = [list(self._coord(q, vista)) for q in ([pontos] if isinstance(pontos[0], (int, float)) else pontos)]
        fs, r = self._formas(c, tipo), self._regra(c, tipo) or {}
        if not fs:
            return dict(erro=f"O tipo {tipo} não existe em {c} na {self.modelo['modelo']}. Veja catalogo().")
        if len(p) == 1:
            return self.marcar(c, tipo, p, fonte=fonte, motivo=motivo, **atributos)
        if redondo:
            if len(p) != 2:
                return dict(erro="Redondo: dê o centro e um ponto da borda.")
            p, forma, reto = G.circulo(p[0], math.dist(*p)), "a", False
        forma = forma or ("a" if len(p) > 2 and "a" in fs else "l")
        if forma == "a" and len(p) == 3 and r.get("reto") and reto is not False:
            p.append([p[0][0] + p[2][0] - p[1][0], p[0][1] + p[2][1] - p[1][1]])
        x = self._entra(c, tipo, forma, p, fonte, "desenho", motivo, atributos, reto)
        self._guardar("desenhar", classe=c, tipo=tipo, resultado=x.get("id") or x["erro"], motivo=motivo)
        return x

    def marcar(self, classe, tipo, pontos, vista=None, fonte="imagem", motivo="visto na imagem", **atributos):
        """Um ou vários pontos do mesmo tipo: [x, y] ou [[x, y], ...]. Torre: na base, não na ponta da sombra."""
        c = self._classe(classe)
        if not c or c == VERTICAL:
            return dict(erro="Obstáculo vertical sai de obstaculo()." if c else "Classe inexistente.")
        l = [pontos] if isinstance(pontos[0], (int, float)) else pontos
        novas, nao = [], []
        for q in l:
            x = self._entra(c, tipo, "p", [list(self._coord(q, vista))], fonte, "ponto", motivo, atributos, registra=not novas)
            novas += x.get("ids", [])
            nao += [x["erro"]] if "erro" in x else []
        self._guardar("marcar", classe=c, tipo=tipo, novas=len(novas), motivo=motivo)
        return dict(novas=novas, **(dict(nao_entraram=nao) if nao else {})) if novas else dict(erro=nao[0])

    def linha_de_energia(self, torres, vista=None, tipo=303, fonte="imagem", torres_nas_pontas=True, **atributos):
        """Linha de transmissão inteira de uma vez: dê as torres em ordem. Cria a linha e uma torre em cada vértice.

        Ponta na moldura ou na subestação não é torre: torres_nas_pontas=False cria só as do meio. Vértice fora da área serve para dar o rumo; a linha é cortada na moldura.
        """
        p = [list(self._coord(q, vista)) for q in torres]
        if len(p) < 2:
            return dict(erro="Dê ao menos dois pontos.")
        l = self._entra(ENERGIA, tipo, "l", p, fonte, "desenho", "torres vistas na imagem", atributos)
        if "erro" in l:
            return l
        t = [self._entra(ENERGIA, 1401, "p", [q], fonte, "ponto", "torre da linha", {}, registra=False) for q in (p if torres_nas_pontas else p[1:-1])]
        self._guardar("linha_de_energia", vertices=len(p))
        return dict(linha=l["ids"], torres=[i for x in t for i in x.get("ids", [])], fora_ou_repetidas=sum("erro" in x for x in t))

    def _rot(self, k):
        return f'{self._letra(self.est["fe"][k]["classe"])}{k}'

    def _pega(self, ids):
        ns = self._numeros(ids)
        ruim = [k for k in ns if k not in self.est["fe"]]
        return (ns, None) if not ruim else (ns, dict(erro="Não existe.", ids=ruim))

    def corrigir(self, id, pontos, vista=None, forma=None, reto=None, redondo=False, motivo="refeito na imagem"):
        """Refaz a posição ou o traçado; os atributos ficam. Um ponto [x, y] só move. Mover uma torre leva junto o vértice das linhas ligadas a ela."""
        ns, ruim = self._pega(id)
        if ruim:
            return ruim
        k = ns[0]
        v = self.est["fe"][k]
        p = [list(self._coord(q, vista)) for q in ([pontos] if isinstance(pontos[0], (int, float)) else pontos)]
        r = self._regra(v["classe"], v["at"].get("tipo")) or {}
        if redondo:
            if len(p) != 2:
                return dict(erro="Redondo: dê o centro e um ponto da borda.")
            p, forma, reto = G.circulo(p[0], math.dist(*p)), "a", False
        if len(p) == 1 and v["forma"] != "p":
            return dict(erro="Não é ponto: dê todos os vértices.")
        forma = forma or ("p" if len(p) == 1 else v["forma"] if v["forma"] != "p" else "a" if len(p) > 2 and "a" in self._formas(v["classe"], v["at"].get("tipo")) else "l")
        if forma == "a" and len(p) == 3 and r.get("reto") and reto is not False:
            p.append([p[0][0] + p[2][0] - p[1][0], p[0][1] + p[2][1] - p[1][1]])
        if len(p) < dict(p=1, l=2, a=3)[forma]:
            return dict(erro="Pontos de menos.")
        partes = self._recorta(forma, p)
        if not partes:
            return dict(erro="Fora da área de trabalho.")
        f, q, med = self._forma(v["classe"], v["at"].get("tipo"), forma, max(partes, key=len))
        if not f:
            return dict(erro=q)
        self._antes()
        q = [[round(a, 3), round(b, 3)] for a, b in q]
        cam = f"{v['classe']}_{f}"
        if f == "a" and reto is not False and r.get("reto") and (reto or len(q) == 4 and G.desvio(q) < 12):
            q = self._reto(q, self._crs_destino(cam))
        if self._copia(f, q, self._referencias()):
            return dict(erro="Geometria igual à de dado não oficial (OpenStreetMap ou semelhante). Ele é só referência: desenhe pela imagem.")
        velho = v["pts"][0] if v["forma"] == "p" else None
        if f != v["forma"]:
            ini = self._iniciais(v["classe"], f, v["at"].get("tipo"), geom(f, q))
            v["at"] = dict({a: v["at"].get(a, z) if v["at"].get(a) is not None else z for a, z in ini.items()}, observacao=v["at"].get("observacao"))
        v.update(pts=q, furos=[], forma=f, medida=med, mudou=True, geom_igual=False)
        if v["classe"] == ENERGIA:
            if velho and f == "p":
                for y in self.est["fe"].values():
                    if y["classe"] == ENERGIA and y["forma"] == "l":
                        for i, z in enumerate(y["pts"]):
                            if math.dist(z, velho) < .06:
                                y["pts"][i] = list(q[0])
                                y.update(mudou=True, geom_igual=False)
            self._liga(k)
        for y in self.est["fe"].values():  # obstáculo vertical anda com a torre
            if velho and f == "p" and y["classe"] == VERTICAL and v["classe"] != VERTICAL and math.dist(y["pts"][0], velho) < .06:
                y.update(pts=[list(q[0])], mudou=True, geom_igual=False)
        self._guardar("corrigir", id=self._rot(k), motivo=motivo)
        return dict(id=self._rot(k), forma=NOME_FORMA[f], medida=v["medida"], vertices=len(q))

    def excluir(self, ids, motivo):
        """Tira feições. O motivo vai para o relatório."""
        ns, ruim = self._pega(ids)
        if ruim or not motivo:
            return ruim or dict(erro="Diga o motivo.")
        self._antes()
        for k in ns:
            r, x = self._rot(k), self.est["fe"].pop(k)
            self.est["fora"].append(dict(id=r, tipo=self._nome_tipo(x["classe"], x["at"].get("tipo")), p=r1(meio(x["forma"], x["pts"])), motivo=motivo))
            if x["db"]:
                self.est["apaga"].append(x["db"])
        self._guardar("excluir", quantas=len(ns), motivo=motivo)
        return dict(excluidas=len(ns), restam=len(self.est["fe"]))

    # =========================================================== atributos
    def atributos(self, ids, fonte="", origem=None, mesmo_assim=None, **valores):
        """Muda atributos (tipo, nome, situacao_fisica, tipo_produto...). fonte é obrigatória: de onde você soube. nome="" apaga o nome.

        Prioridade: operador, dado oficial (IBGE, DNIT, ANA, ANEEL...), carta antiga do Exército, dado não oficial (OSM...), imagem. Valor de fonte melhor não é trocado por um de fonte pior, a não ser com o motivo em mesmo_assim.
        origem: 'oficial', 'carta' ou 'nao_oficial', quando o nome da fonte não deixa claro.
        """
        ns, ruim = self._pega(ids)
        if ruim or not fonte or not valores:
            return ruim or dict(erro="Diga a fonte ('imagem', 'operador', 'IBGE', 'carta MI 1644-1'...) e os valores.")
        e = self._registra_origem(fonte, origem)
        if e:
            return dict(erro=e)
        if not mesmo_assim:
            presos = {self._rot(k): f'{a}: vale {self.est["fe"][k]["at"].get(a)}, de {self.est["fe"][k]["de"][a]} ({NOME_ORIGEM[self._origem(self.est["fe"][k]["de"][a])]})' for k in ns for a, v in valores.items()
                      if self._ordem_de(self.est["fe"][k], a) < ORDEM[self._origem(fonte)] and self.est["fe"][k]["at"].get(a) not in (None, v)}
            if presos:
                return dict(erro=f"{fonte} ({NOME_ORIGEM[self._origem(fonte)]}) não troca valor de fonte com mais prioridade. Se tiver certeza, diga o motivo em mesmo_assim.", presos=presos)
        for k in ns:
            x = self.est["fe"][k]
            cam = {a["nome"]: a for a in self._atributos(f"{x['classe']}_{x['forma']}")}
            for a, v in valores.items():
                if a != "observacao" and (a not in cam or v is not None and cam[a].get("valores") and str(v) not in cam[a]["valores"]):
                    return dict(erro=f"{a} = {v}: atributo ou valor que não existe em {x['classe']}_{x['forma']}.", valores=cam.get(a, {}).get("valores"), atributos=None if a in cam else list(cam))
        self._antes()
        for k in ns:
            x = self.est["fe"][k]
            for a, v in valores.items():
                x["at"][a] = grande(v) if a == "nome" else v
                x["de"][a] = fonte
            x["mudou"] = True
        self._guardar("atributos", ids=[self._rot(k) for k in ns], fonte=fonte, mesmo_assim=mesmo_assim, **{f"at_{a}": v for a, v in valores.items()})
        e = [f"{self._rot(k)}: {t}" for k in ns for _, t, _ in self._erros_de_atributo(f'{self.est["fe"][k]["classe"]}_{self.est["fe"][k]["forma"]}', self.est["fe"][k]["at"])]
        return dict(alteradas=len(ns), **(dict(regras_a_conferir=sorted(set(e))[:12]) if e else {}))

    def obstaculo(self, id=None, altura=None, fonte="", altitude=None, ponto_=None, vista=None, nome=None, multiplo=False):
        """Obstáculo vertical (artificial, 46 m ou mais) sobre uma torre, antena ou aerogerador já extraído, ou num ponto (chaminé, prédio).

        altura precisa de fonte: DECEA, ANATEL, operador, projeto. altitude sai do MDE de definir(mde=...), ou informe.
        """
        if not altura or not fonte:
            return dict(erro="Diga a altura e a fonte dela. Sem fonte de altura não há obstáculo vertical: a sombra dá só ideia.")
        m = self.par["obstaculo_altura_m"]["valor"]
        if altura < m:
            return dict(erro=f"Com {altura} m não é obstáculo vertical: a regra oficial pede {m} m ou mais.")
        if id:
            ns, ruim = self._pega(id)
            if ruim:
                return ruim
            q = list(meio(self.est["fe"][ns[0]]["forma"], self.est["fe"][ns[0]]["pts"]))
        elif ponto_:
            q = list(self._coord(ponto_, vista))
        else:
            return dict(erro="Diga a feição ou o ponto.")
        z = altitude if altitude is not None else self._altitude(q)
        if z is None:
            return dict(erro="Falta a altitude: informe altitude ou abra um modelo de elevação e use definir(mde=...).")
        x = self._entra(VERTICAL, 2 if multiplo else 1, "p", [q], fonte, "derivado", "altura informada", dict(altura=float(altura), altitude=float(z), nome=nome))
        self._guardar("obstaculo", base=id, altura=altura, altitude=z, fonte=fonte)
        return x

    # ============================================================== fontes
    def _ordem_de(self, x, a):
        """Prioridade da fonte que deu o atributo a da feição x. Valor inicial do programa perde de todos."""
        f = x["de"].get(a)
        return ORDEM.get(self._origem(f), 5) if f else 9

    def _referencias(self):
        """Geometria de dado não oficial já consultado: serve só para impedir a cópia."""
        return [r for c in self.est["consultas"].values() for r in c["ref"]] + [(x["forma"], x["pts"]) for x in self.est["fontes"].values() if self._origem(x["fonte"]) == "nao_oficial"]

    def _consulta_fontes(self, k):
        """Feição nova: as fontes abertas que falam dela passam os atributos, pela ordem de prioridade."""
        for x in self.est["fontes"].values():
            if not x["sit"] and k in self._casadas(x):
                x["sit"] = f"já no trabalho: {self._rot(k)}"
                self._herda(k, x)

    def _herda(self, k, s):
        """Atributos da fonte s para a feição k. Vale a fonte de maior prioridade; a diferença fica anotada. Dado não oficial não passa sozinho."""
        x, origem = self.est["fe"][k], self._origem(s["fonte"])
        if origem == "nao_oficial":
            return
        cam = {a["nome"]: a for a in self._atributos(f"{x['classe']}_{x['forma']}")}
        for a, v in dict(s["at"], tipo=s["tipo"]).items():
            if a not in cam or v is None or v == x["at"].get(a) and self._ordem_de(x, a) <= ORDEM[origem]:
                continue
            nome = (cam[a].get("valores") or {}).get(str(v))
            if cam[a].get("valores") and nome is None or str(nome).lower().startswith("desconhecid"):
                continue
            v, atual, do_banco = grande(v) if a == "nome" else v, x["at"].get(a), x["origem"] == "banco" and a not in x["de"]
            troca = atual is None or not do_banco and ORDEM[origem] < self._ordem_de(x, a)
            if atual not in (None, v) and (a in x["de"] or do_banco):
                self.est["divergencias"].append(dict(id=self._rot(k), atributo=a, valeu=v if troca else atual, de=s["fonte"] if troca else x["de"].get(a, "banco"), perdeu=atual if troca else v, perdeu_de=x["de"].get(a, "banco") if troca else s["fonte"]))
            if troca:
                x["at"][a], x["de"][a], x["mudou"] = v, s["fonte"], x["mudou"] or atual != v

    def fontes(self, camada, classe=None, tipo=None, rotulo=None, campo_tipo=None, campo_nome=None, mapa=None, atributos=None, campos=None, origem=None):
        """Lê feições de planimetria de uma camada aberta no projeto e numera como F.

        origem: 'oficial' (ANEEL, ANM, ANAC, ANP, IPHAN, IBGE, DNIT, ANA...), 'carta' (carta antiga do Exército) ou 'nao_oficial' (OSM, Google Buildings...). É obrigatória quando o nome da camada não diz.
        Nos atributos vale essa ordem, e a diferença entre fontes vai para o relatório. Na geometria vale a imagem. De dado não oficial não se aproveita geometria nem atributo automático: serve de referência para você desenhar.
        Diga classe e tipo, ou campo_tipo com mapa={"valor": codigo}. campos: {"atributo": "campo"} ou {"atributo": ("campo", {"valor": codigo})}.
        O que está abaixo do mínimo, ou já está no trabalho, sai da lista sozinho, com o motivo. O resto precisa de decisão: usar_fonte() ou descartar_fonte().
        """
        if not (c := self._classe(classe)):
            return dict(erro="Diga a classe das feições dessa camada.", classes={v: k for k, v in self.par["letras"].items()})
        cam = self._camada(camada)
        rot = rotulo or cam.name()
        if re.search(NAO_OFICIAL, f"{cam.name()} {cam.source()}", re.I) and origem != "nao_oficial":
            return dict(erro="Esta camada parece ser do OpenStreetMap ou de outro dado não oficial: use origem='nao_oficial'.")
        e = self._registra_origem(rot, origem)
        if e:
            return dict(erro=e)
        self._antes()
        lidas = self._da_camada(cam, rot, c, tipo, campo_tipo, campo_nome, mapa, atributos, campos)
        vistos, n = {(x["fonte"], x["ref"]) for x in self.est["fontes"].values()}, 0
        for x in lidas:
            if (x["fonte"], x["ref"]) in vistos or not self._recorta(x["forma"], x["pts"]):
                continue
            x["sit"] = self._ja_resolvida(x)
            for k in self._casadas(x):
                self._herda(k, x)
            self.est["fontes"][str(len(self.est["fontes"]) + 1)] = x
            n += 1
        if rot not in self.est["fontes_lidas"]:
            self.est["fontes_lidas"].append(rot)
        self._guardar("fontes", fonte=rot, novas=n)
        return self.lista_fontes()

    def _ja_resolvida(self, x):
        """Motivo pelo qual a fonte nem precisa de decisão, ou None."""
        r, partes = self._regra(x["classe"], x["tipo"]), self._recorta(x["forma"], x["pts"])
        if r.get("fora"):
            return f"descartada: não entra em 1:{self.escala}"
        fs = [self._forma(x["classe"], x["tipo"], x["forma"], p) for p in partes]
        if all(f[0] is None for f in fs):
            return "descartada: " + ("abaixo do mínimo" if "abaixo" in fs[0][1] else "forma que a classe não tem")
        if x["classe"] == ENERGIA and x["tipo"] == 406 and fs[0][0] == "p" and x["forma"] == "a" and fs[0][2] < self.par["solar_ponto_m2"]["valor"]:
            return "descartada: painel de telhado pequeno"
        if all(f[0] == "p" and r.get("ponto_na_area_edificada") == "so_com_nome" and self._na_edificada(ponto(f[1][0])) for f in fs) and not x["at"].get("nome"):
            return "descartada: menor que 1 mm² e sem nome, dentro da área edificada"
        ja = self._casadas(x)
        return f"já no trabalho: {self._rot(ja[0])}" if ja else None

    def _casadas(self, x):
        """Feições do trabalho que são a mesma coisa que a fonte x."""
        out = []
        for p in self._recorta(x["forma"], x["pts"]):
            f, q, _ = self._forma(x["classe"], x["tipo"], x["forma"], p)
            if not f:
                continue
            g = geom(f, q)
            for k, y in self.est["fe"].items():
                if y["classe"] != x["classe"] or k in out:
                    continue
                h, t = self._g(y), y["at"].get("tipo")
                igual = x["tipo"] == t or x["classe"] == ENERGIA and x["tipo"] in SUBESTACAO and t in SUBESTACAO
                if f == y["forma"] == "p" and igual and h.distance(g) < self.par["repetida_m"]["valor"] or f == y["forma"] != "p" and self._parecidas(h, g, f) or f != y["forma"] and "l" not in (f, y["forma"]) and h.intersects(g) and igual:
                    out.append(k)
        return out

    def lista_fontes(self, todas=False, classe=None):
        """Fontes por resolver, com classe, tipo, forma, tamanho e nome sugeridos."""
        c, out = self._classe(classe) if classe else None, []
        for k, x in self.est["fontes"].items():
            if x["sit"] and not todas or c and x["classe"] != c:
                continue
            g = geom(x["forma"], x["pts"])
            out.append(dict(id=f"F{k}", classe=self._letra(x["classe"]), tipo=x["tipo"], tipo_nome=self._nome_tipo(x["classe"], x["tipo"]), forma=NOME_FORMA[x["forma"]], medida=round(g.area() if x["forma"] == "a" else g.length()), nome=x["at"].get("nome"), centro=r1(meio(x["forma"], x["pts"])),
                            fonte=x["fonte"], texto=x["texto"][:120], sit=x["sit"]))
        s = collections.Counter(re.sub(r": [A-Z]\d+$", "", x["sit"]) for x in self.est["fontes"].values() if x["sit"])
        ab = collections.Counter(f"{self._letra(x['classe'])}{x['tipo']} {self._nome_tipo(x['classe'], x['tipo'])}" for x in self.est["fontes"].values() if x["sit"] is None)
        return dict(por_resolver=sum(ab.values()), por_tipo=dict(ab), resolvidas=dict(s), fontes=out if len(out) <= 60 or classe else out[:60], **(dict(nota="mostradas 60; filtre com lista_fontes(classe='E')") if len(out) > 60 and not classe else {}))

    def usar_fonte(self, ids, pontos=None, vista=None, forma=None, tipo=None, classe=None, reto=None, **atributos):
        """Leva fontes para o trabalho, com os atributos delas. A geometria tem de casar com a imagem: veja antes em ver_fontes(). Se casa, use como está; se não casa, dê em pontos o traçado visto na imagem (pixels, com vista). tipo e atributos trocam a sugestão.

        Fonte não oficial só entra com pontos: a geometria e os atributos dela não são copiados. Contorno de fonte que é linha, como pista de pouso larga: junte forma="a". Para linha e torres juntas, use a faixa inteira, "F10-F60".
        """
        ns = self._numeros(ids)
        ruim = [k for k in ns if k not in self.est["fontes"] or self.est["fontes"][k]["sit"]]
        if ruim or pontos and len(ns) > 1:
            return dict(erro="Fonte inexistente ou já resolvida; ou pontos para mais de uma.", fontes=ruim)
        nof = [f"F{k}" for k in ns if self._origem(self.est["fontes"][k]["fonte"]) == "nao_oficial"]
        if nof and not pontos:
            return dict(erro="Geometria de dado não oficial não se copia. Desenhe pela imagem: usar_fonte('F..', pontos=[...], vista='...').", fontes=nof)
        cegas = [f"F{k}" for k in ns if not pontos and k not in self.est["fontes_olhadas"]]
        if cegas:
            return dict(erro="Olhe antes em ver_fontes() se a posição casa com a imagem.", fontes=cegas[:40])
        novas, nao = [], {}
        ns.sort(key=lambda k: "lpa".index(self.est["fontes"][k]["forma"]))  # linha antes da torre, torre antes da subestação: a ligação sai certa
        for k in ns:
            x = self.est["fontes"][k]
            p = [list(self._coord(q, vista)) for q in ([pontos] if isinstance(pontos[0], (int, float)) else pontos)] if pontos else [list(q) for q in x["pts"]]
            f = forma or (x["forma"] if not pontos else "p" if len(p) == 1 else "l" if len(p) == 2 or x["forma"] == "l" else "a")
            c, t = self._classe(classe) if classe else x["classe"], x["tipo"] if tipo is None else tipo
            if not pontos and f != "p" and len(p) > 4 and t not in (302, 303):
                p = self._limpa(p, f)
            livre = self._origem(x["fonte"]) != "nao_oficial"
            x["sit"] = "em uso"  # para não casar consigo mesma
            r = self._entra(c, t, f, p, x["fonte"] if livre else "imagem", "fonte" if not pontos else "desenho", f"F{k}" if livre else f"visto na imagem; {x['fonte']} só como referência (F{k})", {**(x["at"] if livre else {}), **atributos}, reto, registra=not novas)
            x["sit"] = None
            if "erro" in r:
                nao[f"F{k}"] = r["erro"]
                if r["erro"].startswith("Já existe"):
                    x["sit"] = "já no trabalho: " + r["erro"].split()[2]
                continue
            x["sit"] = r["id"]
            novas += r["ids"]
        self._guardar("usar_fonte", quantas=len(novas))
        formas = collections.Counter(NOME_FORMA[self.est["fe"][self._numeros(i)[0]]["forma"]] for i in novas)
        return dict(novas=len(novas), ids=novas[:40], formas=dict(formas), nao_entraram=nao, por_resolver=sum(x["sit"] is None for x in self.est["fontes"].values()))

    def _limpa(self, p, f):
        """Douglas-Peucker leve: tira vértice que não muda o desenho na carta."""
        g = geom(f, p)
        s = g.simplify(self.par["simplifica_m"]["valor"])
        if s.isEmpty() or f == "a" and not s.isGeosValid():
            return p
        return self._pontos_de(s, f)

    def descartar_fonte(self, ids, motivo):
        """A fonte não vira feição: já não existe, a imagem desmente, é de outra subfase..."""
        ns = self._numeros(ids)
        if not motivo or any(k not in self.est["fontes"] for k in ns):
            return dict(erro="Fonte inexistente ou sem motivo.")
        self._antes()
        for k in ns:
            self.est["fontes"][k]["sit"] = f"descartada: {motivo}"
        self._guardar("descartar_fonte", fontes=ns, motivo=motivo)
        return dict(por_resolver=sum(x["sit"] is None for x in self.est["fontes"].values()))

    def anotar(self, classe, ponto_, vista=None, descricao=""):
        """Registra o que você viu e é de outra subfase (edificação, barragem, viaduto, localidade...). Não grava no banco; sai no relatório."""
        self._antes()
        self.est["anotacoes"].append(dict(classe=classe, p=r1(self._coord(ponto_, vista)), descricao=descricao))
        self._guardar("anotar", classe=classe)
        return dict(anotacoes=len(self.est["anotacoes"]))

    # =============================================================== visão
    def _itens(self):
        l = [(self._rot(k), self._letra(x["classe"]), x["forma"], x["pts"]) for k, x in self.est["fe"].items()]
        l += [(f"Q{k}", "Q", "a", self.est["prop"][k]["pts"]) for k in self._abertas()]
        return l + [(f"F{k}", "#ffff80", x["forma"], x["pts"]) for k, x in self.est["fontes"].items() if x["sit"] is None]

    def ver(self, janela=None, centro=None, lado=None, vetor=True, ids=True, px=1200):
        """Imagem com o que já foi feito. janela: código de janelas(); sem nada, a área inteira. Olhe o arquivo devolvido.

        Cor por classe: verde ocupação do solo, laranja mineral, rosa energia, azul-claro infraestrutura, branco pista de pouso, salmão corte e aterro, vermelho obstáculo vertical. Amarelo: proposta (Q) ou fonte (F) por decidir. vetor=False dá a imagem limpa.
        """
        if janela:
            j = self.janelas()
            if janela not in j["centros"]:
                return dict(erro="Janela inexistente.", janelas=list(j["centros"]))
            centro, lado = j["centros"][janela], j["lado_m"] * 1.06
            self._abriu(janela)
        elif not centro:
            b = self._area().boundingBox()
            centro, lado = (b.center().x(), b.center().y()), lado or max(b.width(), b.height()) * 1.04
        lado = lado or 300
        im = self._render(centro[0], centro[1], lado, px, [self._camada(self.est["imagem"])])
        nome = (f"vista_{janela}" if janela else f"vista_{int(centro[0])}_{int(centro[1])}_{int(lado)}") + ("" if vetor else "_limpa")
        vis = []
        if vetor:
            P = QPainter(im)
            P.setRenderHint(QPainter.RenderHint.Antialiasing)
            self._desenha(P, self._fundo(), centro, lado, px, ids=False)
            vis = self._pinta(P, self._itens(), centro, lado, px, ids=ids)
            P.end()
        png, _ = self._tela(im, [], centro, lado, px, nome, False)
        return dict(arquivo=png, vista=nome, metros_por_pixel=round(lado / px, 3), visiveis=vis if len(vis) < 60 else len(vis))

    def janelas(self, lado=None):
        """Quadros de 24 mm na carta (600 m em 1:25.000) que cobrem a área. Olhe todos."""
        return super().janelas(lado or self.est.get("lado") or 0.024 * self.escala)

    def ver_propostas(self, ids=None, pagina=1, colunas=5, linhas=4, px=270):
        """Folha com as propostas abertas, uma por quadro."""
        l = self._numeros(ids) if ids else sorted(self._abertas(), key=lambda k: (self.est["prop"][k]["sugere"], -self.est["prop"][k]["nota"]))
        return self._folha([(f"Q{k}", self.est["prop"][k], self.est["prop"][k]["sugere"]) for k in l if k in self.est["prop"]], "propostas", pagina, colunas, linhas, px)

    def ver_fontes(self, ids=None, pagina=1, colunas=5, linhas=4, px=270):
        """Folha com as fontes por resolver."""
        l = self._numeros(ids) if ids else [k for k, x in self.est["fontes"].items() if x["sit"] is None]
        r = self._folha([(f"F{k}", x, self._nome_tipo(x["classe"], x["tipo"])) for k in l if (x := self.est["fontes"].get(k))], "fontes", pagina, colunas, linhas, px)
        self.est["fontes_olhadas"] = list(dict.fromkeys(self.est["fontes_olhadas"] + [q[1:] for q in r.get("quadros", [])]))
        self._grava_estado()
        return r

    def ver_feicoes(self, ids=None, pagina=1, colunas=5, linhas=4, px=270, limpa=False):
        """Folha com as feições do trabalho, uma por quadro: posição, contorno e tipo. limpa=True só marca com uma cruz fina ao lado, para ver a torre embaixo."""
        l = self._numeros(ids) if ids else list(self.est["fe"])
        return self._folha([(self._rot(k), x, self._nome_tipo(x["classe"], x["at"].get("tipo"))) for k in l if (x := self.est["fe"].get(k))], "feicoes", pagina, colunas, linhas, px, limpa)

    def _folha(self, l, nome, pagina, colunas, linhas, px, limpa=False):
        n = colunas * linhas
        parte = l[(pagina - 1) * n:pagina * n]
        if not parte:
            return dict(arquivo=None, paginas=math.ceil(len(l) / n))
        im = QImage(colunas * px, math.ceil(len(parte) / colunas) * (px + 18), QImage.Format.Format_RGB32)
        im.fill(QColor("black"))
        P, base, todos = QPainter(im), self._camada(self.est["imagem"]), self._itens()
        P.setRenderHint(QPainter.RenderHint.Antialiasing)
        for i, (r, x, t) in enumerate(parte):
            ox, oy = (i % colunas) * px, (i // colunas) * (px + 18) + 18
            xs, ys = [p[0] for p in x["pts"]], [p[1] for p in x["pts"]]
            c, lado = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2), max(80.0, 1.5 * max(max(xs) - min(xs), max(ys) - min(ys)))
            P.drawImage(QRectF(ox, oy, px, px), self._render(c[0], c[1], lado, px, [base]))
            if limpa and x["forma"] == "p":
                P.setPen(QPen(QColor("#ffff00"), 1))
                for a, b in ((-16, -8), (8, 16)):
                    P.drawLine(int(ox + px / 2 + a), int(oy + px / 2), int(ox + px / 2 + b), int(oy + px / 2))
            else:
                self._pinta(P, [z for z in todos if z[0] != r], c, lado, px, ox, oy, ids=False, grosso=1)
                self._pinta(P, [z for z in todos if z[0] == r] or [(r, "Q", x["forma"], x["pts"])], c, lado, px, ox, oy, ids=False, grosso=2.2)
            P.setFont(QFont("Arial", 8, QFont.Weight.Bold))
            caixa_texto(P, ox, oy - 18, px, 18, f'{r} {t[:26]} {lado:.0f} m', "#ffe600", 255)
            P.setPen(QPen(QColor("black"), 3))
            P.drawRect(ox, oy, px, px)
        P.end()
        arq = self._arq(f"{nome}_{pagina}.jpg")
        im.save(arq, "JPG", 88)
        return dict(arquivo=arq, quadros=[r for r, _, _ in parte], paginas=math.ceil(len(l) / n))

    # =========================================================== validação
    def _apontamentos(self):
        """[(código, grau, descrição, [ids], ponto)]."""
        fe, just = self.est["fe"], {(x["id"], x["tipo"]) for x in self.est["justificados"]}
        xs, out = {k: dict(x, g=self._g(x)) for k, x in fe.items()}, []
        for k, x in xs.items():
            if x["forma"] == "a" and not x["g"].isGeosValid():
                out.append(("G02", "erro", "Contorno que se cruza", [k], None))
            for campo, texto, grau in self._erros_de_atributo(f"{x['classe']}_{x['forma']}", x["at"]):
                out.append((campo, "incomum" if grau == "incomum" else "erro", texto, [k], None))
        out += [(*a, None) for a in self._minimos(xs)] + self._espaciais(xs)
        r = [(c, "erro" if g == "erro" else "incomum", t, [self._rot(k) for k in ks], p or meio(fe[ks[0]]["forma"], fe[ks[0]]["pts"])) for c, g, t, ks, p in out if not any((k, c) in just for k in ks)]
        r += [("proposta", "erro", "Proposta por decidir", [f"Q{k}"], self.est["prop"][k]["pts"][0]) for k in self._abertas()]
        r += [("fonte", "erro", f"Fonte por resolver: {x['at'].get('nome') or self._nome_tipo(x['classe'], x['tipo'])}", [f"F{k}"], meio(x["forma"], x["pts"])) for k, x in self.est["fontes"].items() if x["sit"] is None]
        return r

    def justificar(self, ids, codigo, motivo):
        """Registra por que um apontamento não é erro. codigo é o do apontamento (T01, M04, L02...); em atributo incomum, o nome do atributo."""
        ns, ruim = self._pega(ids)
        if ruim or not motivo:
            return ruim or dict(erro="Diga o motivo.")
        if codigo in ("G02", "M01", "M02", "M03", "E01", "E02", "proposta", "fonte"):
            return dict(erro="Este apontamento se corrige, não se justifica.")
        self._antes()
        self.est["justificados"] += [dict(id=k, tipo=codigo, motivo=motivo) for k in ns]
        self._guardar("justificar", id=ids, codigo=codigo, motivo=motivo)
        return dict(justificados=len(self.est["justificados"]))

    def validar(self, camada=True):
        """Mínimos, regras espaciais oficiais, repetição, atributos, propostas e fontes por decidir."""
        e = self._apontamentos()
        if camada:
            self._memoria("Planimetria: apontamentos", "Point", self.est["crs"], ["codigo", "grau", "descricao", "id"], [(ponto(q), [c, g, t, " ".join(k)]) for c, g, t, k, q in e], "#ff0000", 2.5)
        s = collections.Counter(c for c, _, _, _, _ in e)
        return dict(erros=sum(g == "erro" for _, g, _, _, _ in e), incomuns=sum(g != "erro" for _, g, _, _, _ in e), resumo=dict(s), grupos_sem_resposta=self._sem_resposta(),
                    exemplos=[dict(codigo=c, grau=g, descricao=t, ids=k, centro=r1(q)) for c, g, t, k, q in sorted(e, key=lambda x: x[1] != "erro")][:40])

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

    def gravar(self, mesmo_com_pendencias=False, salvar=False):
        """Põe as feições nas camadas da planimetria. Deixa em edição, para o operador conferir e salvar.

        No fim roda as rotinas do DSGTools e corrige o que elas acham; veja rotinas_dsgtools(). Regravar só mexe no que mudou. Feição que já estava no banco e você não tocou fica como estava, com todos os atributos.
        """
        if self._imagem_proibida():
            return dict(erro="A imagem é do Google, que não se usa em produção: refaça a conferência com a ortoimagem local ou o WMS.")
        if not self.est["destino"]:
            return dict(erro="Diga o banco em definir(banco=...) ou use criar_banco().")
        v, s = self.validar(), self.situacao()
        pend = {k: x for k, x in dict(erros=v["erros"], janelas_por_ver=s["janelas_por_ver"], grupos_sem_resposta=s["grupos_sem_resposta"], fontes_nao_consultadas=not self.est["fontes_lidas"] and not self.est["sem_fontes"]).items() if x}
        pend, rev = self._divide(pend)
        if pend and not mesmo_com_pendencias:
            return dict(erro="Há pendências; resolva ou chame com mesmo_com_pendencias=True e diga por quê.", pendencias=pend, para_o_revisor=rev, exemplos=v["exemplos"][:8])
        w = self._escreve()
        if "erro" in w:
            return w
        rot = self.rotinas_dsgtools()
        por, cont = collections.Counter(f"{x['classe']}_{x['forma']}" for x in self.est["fe"].values()), w["cont"]
        self._poe_duvidas()
        if salvar:
            for n in self.est["destino"]:
                c = self._camada(self.est["destino"][n])
                if c.isEditable() and not c.commitChanges():
                    return dict(erro=f"Falha ao salvar {n}.", detalhe=c.commitErrors())
        self._guardar("gravar", feicoes=dict(por), salvo=salvar, pendencias=pend)
        return dict(feicoes=dict(sorted(por.items())), o_que_mudou={k: v for k, v in cont.items() if v}, salvo=salvar, pendencias=pend, para_o_revisor=rev, dsgtools=rot, conferencia=self.conferir(), relatorio=self._conta_ao_revisor(self.relatorio()["arquivo"]))

    def _escreve(self):
        """Leva para as camadas o que mudou no trabalho, em edição."""
        por = collections.defaultdict(list)
        for x in self.est["fe"].values():
            por[f"{x['classe']}_{x['forma']}"].append(x)
        falta = [n for n in por if n not in self.est["destino"]]
        if falta:
            return dict(erro=f"O banco não tem {', '.join(falta)}.")
        cont, sai = collections.Counter(), collections.defaultdict(list)
        for db in self.est["apaga"]:
            sai[db["cam"]].append(db)
        for x in self.est["fe"].values():  # mudou de primitiva: sai de uma camada e entra em outra
            if x["db"] and x["db"]["cam"] != f"{x['classe']}_{x['forma']}":
                sai[x["db"]["cam"]].append(x["db"])
                x["db"] = None
        mexe = [n for n in dict.fromkeys(list(por) + list(sai)) if sai[n] or any(x["mudou"] for x in por[n])]
        cont["sem mudança"] = sum(not x["mudou"] and x["db"] is not None for x in self.est["fe"].values())
        for n in mexe:
            c = self._camada(self.est["destino"][n])
            if not c.isEditable() and not c.startEditing():
                return dict(erro=f"A camada {n} não aceita edição.")
            c.beginEditCommand("Agente de planimetria")
            t, nomes, multi, novas = self._tr(self.est["crs"], c.crs()), c.fields().names(), QgsWkbTypes.isMultiType(c.wkbType()), []
            for db in sai[n]:
                fid = self._acha_no_banco(c, db)
                if fid is not None:
                    c.deleteFeature(fid)
                    cont["apagadas"] += 1
            for x in por[n]:
                if not x["mudou"]:
                    continue
                fid = self._acha_no_banco(c, x["db"]) if x["db"] else None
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
            c.triggerRepaint()
            if not ok:
                return dict(erro=f"O QGIS recusou as feições em {n}.")
        for x in self.est["fe"].values():
            x.update(mudou=False, geom_igual=True)
        self.est["apaga"] = []
        return dict(cont=cont)

    def rotinas_dsgtools(self):
        """As duas verificações finais do DSGTools, só nas feições de planimetria da área de trabalho, com a correção do que elas acham.

        1. Geometria inválida e vértice duplicado: tira o vértice repetido e refaz o contorno inválido.
        2. Vértice não compartilhado, em cruzamento e em borda comum: insere o vértice que falta, no mesmo lugar nas duas feições.
        Corrige, regrava e roda de novo, até cinco vezes. O que restar vem em por_resolver, com a posição: olhe e resolva com corrigir(). Chamada por gravar(); as camadas ficam em edição.
        """
        from qgis.core import QgsApplication
        reg = QgsApplication.processingRegistry()
        falta = [a for a in ("identifyandfixinvalidgeometries", "identifyduplicatedvertexesalgorithm", "identifyunsharedvertexonintersectionsalgorithm", "identifyunsharedvertexonsharededgesalgorithm") if not reg.algorithmById("dsgtools:" + a)]
        if falta:
            self.est["dsgtools"] = dict(erro="O DSGTools não está instalado ou ativo neste QGIS. As rotinas finais são obrigatórias: instale o complemento e chame gravar() de novo.")
            self._grava_estado()
            return self.est["dsgtools"]
        achados, corrigidos, ja = {}, collections.Counter(), set()
        for volta in range(6):
            ap = self._roda_dsgtools()
            for t, _, _ in ap:
                if t not in ja and t != "arredondamento":
                    achados[t] = sum(z[0] == t for z in ap)
            ja |= {t for t, _, _ in ap}
            if not ap or volta == 5:
                break
            c = self._corrige_dsgtools(ap)
            if not sum(c.values()):
                break
            corrigidos.update(c)
            w = self._escreve()
            if "erro" in w:
                return w
        falso = [z for z in ap if z[0] == "geometria inválida" and z[1] and all(self._g(self.est["fe"][k]).isGeosValid() and not self._g(self.est["fe"][k]).validateGeometry() for k in z[1])]
        ap = [("arredondamento", ks, q) if (t, ks, q) in falso else (t, ks, q) for t, ks, q in ap]  # certo em metros: laço que só o validador vê em graus
        resta = [dict(problema=t, feicao=[self._rot(k) for k in ks], centro=r1(p)) for t, ks, p in ap if t != "arredondamento"]
        self.est["dsgtools"] = dict(achados=dict(achados), corrigidos=dict(corrigidos), por_resolver=resta, so_arredondamento=sum(t == "arredondamento" for t, _, _ in ap), feicoes=len(self.est["fe"]))
        self._guardar("rotinas_dsgtools", achados=dict(achados), corrigidos=dict(corrigidos), por_resolver=len(resta))
        return self.est["dsgtools"]

    def _roda_dsgtools(self):
        """[(problema, [feições], ponto em metros)] dos algoritmos do DSGTools, só nas feições do trabalho."""
        import processing
        cams, por_fid = {}, {}
        for k, x in self.est["fe"].items():
            n = f"{x['classe']}_{x['forma']}"
            c = self._camada(self.est["destino"][n])
            fid = self._acha_no_banco(c, x["db"]) if x["db"] else None
            if fid is not None:
                cams[n] = c
                por_fid[n, fid] = k
        out, g = [], {k: self._g(x) for k, x in self.est["fe"].items()}
        for n, c in cams.items():  # cópia temporária só com as feições da área: o que é de outra área não entra na conta
            m = QgsVectorLayer(f"{dict(p='MultiPoint', l='MultiLineString', a='MultiPolygon')[n[-1]]}?crs={c.crs().authid()}&field=nome:string", n, "memory")
            fs = []
            for fid in (f for z, f in por_fid if z == n):
                f = QgsFeature(m.fields())
                h = QgsGeometry(c.getFeature(fid).geometry())
                h.convertToMultiType()
                f.setGeometry(h)
                fs.append(f)
            m.dataProvider().addFeatures(fs)
            cams[n] = m

        def roda(alg, **p):
            r = processing.run(f"dsgtools:{alg}", dict(p, SELECTED=False, FLAGS="memory:"))["FLAGS"]
            t = self._tr(r.crs(), self.est["crs"])
            for f in r.getFeatures():
                q = QgsGeometry(f.geometry())
                q.transform(t)
                yield (q.asMultiPoint()[0] if q.isMultipart() else q.asPoint())
        for n, c in cams.items():
            meus = [k for (m, _), k in por_fid.items() if m == n]
            for alg, nome in (("identifyandfixinvalidgeometries", "geometria inválida"), ("identifyduplicatedvertexesalgorithm", "vértice duplicado")):
                if n.endswith("_p"):
                    continue
                for q in roda(alg, INPUT=c, **(dict(IGNORE_CLOSED=False, TYPE=False) if "invalid" in alg else {})):
                    out.append((nome, [k for k in meus if g[k].distance(ponto((q.x(), q.y()))) < .01], (q.x(), q.y())))
        if out:  # a rotina de vértices para se receber geometria inválida: primeiro corrige isto
            return out
        pl = {s: [c for n, c in cams.items() if n.endswith("_" + s)] for s in "pla"}
        if pl["l"] or pl["a"]:
            raio = 1e-7 if (pl["l"] + pl["a"])[0].crs().isGeographic() else .01  # 1 cm: mais longe que isso não é borda comum
            pts = list(roda("identifyunsharedvertexonintersectionsalgorithm", INPUT_POINTS=pl["p"], INPUT_LINES=pl["l"], INPUT_POLYGONS=pl["a"]))
            pts += list(roda("identifyunsharedvertexonsharededgesalgorithm", INPUT_LINES=pl["l"], INPUT_POLYGONS=pl["a"], SEARCH_RADIUS=raio))
            for q in pts:
                p = (q.x(), q.y())
                ks = [k for k, h in g.items() if self.est["fe"][k]["forma"] != "p" and self._contorno(h).distance(ponto(p)) < .03]
                tem = [k for k in ks if min(math.dist(p, v) for a in self._aneis(self.est["fe"][k]) for v in a) < 1e-4]
                out.append(("arredondamento" if ks and len(tem) == len(ks) else "vértice não compartilhado", ks, p))
        return out

    @staticmethod
    def _aneis(x):
        return [x["pts"]] + list(x.get("furos") or [])

    @staticmethod
    def _contorno(g):
        return QgsGeometry(g.constGet().boundary()) if g.type().value == 2 else g

    def _corrige_dsgtools(self, ap):
        """Corrige no trabalho o que as rotinas acharam. Só mexe nas feições apontadas."""
        c = collections.Counter()
        for t, ks, p in ap:
            for k in ks:
                x, feito = self.est["fe"][k], False
                if t == "vértice não compartilhado":
                    for a in self._aneis(x):
                        h = linha(a + a[:1]) if x["forma"] == "a" else linha(a)
                        if h.distance(ponto(p)) < .03 and min(math.dist(p, v) for v in a) >= 1e-4:
                            i = min(range(len(a)), key=lambda j: math.dist(p, a[j]))
                            if math.dist(p, a[i]) < .05:  # já há vértice, a menos de 5 cm: encosta, porque dois tão juntos viram ponta inválida
                                a[i] = list(p)
                            else:
                                a.insert(h.closestSegmentWithContext(QgsPointXY(*p))[2], list(p))
                            feito = True
                elif t != "arredondamento":
                    fecha = x["forma"] == "a"
                    for a in self._aneis(x):
                        q = [v for i, v in enumerate(a) if (i or fecha) and math.dist(v, a[i - 1]) >= .05 or not i and not fecha]
                        if len(q) != len(a) and len(q) >= (3 if fecha else 2):
                            a[:] = q
                            feito = True
                    if fecha and not self._g(x).isGeosValid():
                        ps = [z for z in partes_area(self._g(x).makeValid())]
                        ps.sort(key=lambda z: -poligono(z).area())
                        if ps and sum(poligono(z).area() for z in ps[1:]) < .05 * poligono(ps[0]).area():  # sobra pequena: fica a parte principal; senão, decide quem olha
                            x["pts"], x["furos"] = [list(v) for v in ps[0][0][:-1]], [[list(v) for v in z[:-1]] for z in ps[0][1:]]
                            feito = True
                    if not feito and self._encurta(k, p):
                        feito = True
                if feito:
                    x.update(mudou=True, geom_igual=False)
                    c[t] += 1
        return c

    def _encurta(self, k, p):
        """Lado curto perto do apontamento: em graus, o validador do QGIS o toma por laço, embora o contorno esteja certo. Sai o vértice alinhado que não é de mais ninguém; se não há, uma das pontas de um lado de menos de 1 m."""
        x = self.est["fe"][k]
        fecha = x["forma"] == "a"
        outras = [self._contorno(self._g(y)) for m, y in self.est["fe"].items() if m != k]
        for a in self._aneis(x):
            for j in range(0 if fecha else 1, len(a) if fecha else len(a) - 1):
                v, u, w = a[j], a[j - 1], a[(j + 1) % len(a)]
                if len(a) > (4 if fecha else 2) and math.dist(v, p) < 5 and linha([u, w]).distance(ponto(v)) < .05 and all(o.distance(ponto(v)) > .05 for o in outras):
                    del a[j]
                    return True
            lados = [(math.dist(a[i - 1], a[i]), i) for i in range(0 if fecha else 1, len(a)) if linha([a[i - 1], a[i]]).distance(ponto(p)) < 1]
            if not lados or min(lados)[0] >= 1 or len(a) <= (4 if fecha else 2):
                continue
            i = min(lados)[1]
            pontas = [j % len(a) for j in (i - 1, i) if fecha or 0 < j < len(a) - 1]

            def custo(j):
                de_outra = any(math.dist(a[j], v) < .05 for m, y in self.est["fe"].items() if m != k and y["forma"] != "p" for b in self._aneis(y) for v in b)
                return de_outra, poligono([[a[j - 1], a[j], a[(j + 1) % len(a)]]]).area()
            if pontas:
                del a[min(pontas, key=custo)]
                return True
        return False

    def conferir(self):
        """Relê o banco e compara com o trabalho: quantidade, mínimos, regras e atributos."""
        r, xs, ruins = {}, {}, collections.Counter()
        for n, i in self.est["destino"].items():
            l = [x for x in self._le(n, self._camada(i)) if x["g"] is not None]
            if l:
                r[n] = len(l)
            for x in l:
                xs[f"{n} {x['fid']}"] = x
                ruins["atributo_errado"] += any(g == "erro" for _, _, g in self._erros_de_atributo(n, x["at"]))
        ruins["abaixo_do_minimo"] = sum(g == "erro" for _, g, _, _ in self._minimos(xs))
        ruins["regra_espacial"] = sum(a[1] == "erro" for a in self._espaciais(xs))
        out = dict(no_banco=r, total=sum(r.values()), no_trabalho=len(self.est["fe"]), **ruins)
        out["ok"] = out["total"] == out["no_trabalho"] and not any(ruins.values())
        return out

    # ============================================================= corretor
    def _traz(self):
        varias, vistos, repetidos = [], set(), []
        for n, i in self.est["destino"].items():
            if n not in self.modelo["camadas"]:
                continue
            for x in self._le(n, self._camada(i)):
                if x["g"] is None:
                    self.est["apaga"].append(dict(cam=n, uid="", fid=x["fid"]))
                    continue
                k = str(self.est["prox"])
                self.est["prox"] += 1
                self.est["fe"][k] = dict(classe=x["classe"], forma=x["forma"], pts=x["pts"], furos=x["furos"], medida=round(x["g"].area() if x["forma"] == "a" else x["g"].length()), at=x["at"], de={}, origem="banco", motivo="já estava no banco",
                                         uid=x["uid"] or str(uuid.uuid4()), db=dict(cam=n, uid=x["uid"], fid=x["fid"]), mudou=not x["uid"], geom_igual=True, **({} if x["uid"] else {"id_novo": True}))
                if x["partes"] > 1:
                    varias.append(self._rot(k))
                if x["uid"] and x["uid"] in vistos:  # cópia de outra feição: ganha id próprio ao gravar
                    self.est["fe"][k].update(uid=str(uuid.uuid4()), id_novo=True, mudou=True)
                    repetidos.append(self._rot(k))
                vistos.add(x["uid"])
        self.est["ja_havia"] = len(self.est["fe"])
        return dict(**(dict(com_varias_partes=varias) if varias else {}), **(dict(id_repetido_recebe_novo=repetidos) if repetidos else {}))

    def carregar_do_destino(self):
        """Modo corretor: traz do banco as feições da área, para corrigir com as mesmas ferramentas. O que você não tocar não muda no banco."""
        self.est["so_flags"] = True
        if not self.est.get("crs") or not self.est["destino"]:
            return dict(erro="Chame antes definir(imagem=..., area=..., banco=...).")
        self._antes()
        self.est.update(fe={}, prox=1, prop={}, apaga=[], justificados=[], fora=[], abaixo=[])
        r = self._traz()
        self._guardar("carregar_do_destino", feicoes=len(self.est["fe"]))
        return dict(self.situacao(), **r)

    def flags(self):
        """Modo corretor: apontamentos do revisor ainda abertos, com a posição para ver() e as feições mais próximas."""
        out, gs = [], {k: self._g(x) for k, x in self.est["fe"].items()}
        por_fid = {f"{x['db']['cam']} {x['db']['fid']}": k for k, x in self.est["fe"].items() if x["db"]}
        for s in "pla":
            for c in QgsProject.instance().mapLayersByName(f"aux_revisao_{s}"):
                t = self._tr(c.crs(), self.est["crs"])
                for x in c.getFeatures():
                    if limpo(x["corrigido"]) in (1, True) or not x.hasGeometry():
                        continue
                    g = QgsGeometry(x.geometry())
                    g.transform(t)
                    q = (g.pointOnSurface() if s != "l" else g.interpolate(g.length() / 2)).asPoint()
                    d = sorted((round(h.distance(ponto((q.x(), q.y()))), 1), k) for k, h in gs.items())[:3]
                    cit = [self._rot(por_fid[m]) for m in re.findall(r"[a-z_]+_[pla] \d+", str(limpo(x["observacao"]) or "")) if m in por_fid]
                    out.append(dict(camada=c.name(), fid=x.id(), descricao=limpo(x["descricao"]), observacao=limpo(x["observacao"]), centro=r1((q.x(), q.y())), feicao=cit, perto=[f"{self._rot(k)} a {dec(m)} m" for m, k in d if m < 60]))
        return dict(abertos=len(out), flags=out)

    def fechar_flag(self, camada, fid, justificativa):
        """Marca o apontamento como corrigido e escreve o que foi feito. Fica em edição, sem salvar."""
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
        for x in self.est["fe"].values():
            por[f"{x['classe']}_{x['forma']}"].append(x)
        for n in self._camadas():
            for a in self._atributos(n) if por[n] else []:
                k, l = a["nome"], por[n]
                v = [x for x in l if x["at"].get(k) is not None]
                val = collections.Counter(a["valores"].get(str(x["at"][k]), str(x["at"][k])) if a.get("valores") else str(x["at"][k]) for x in v)
                fon = collections.Counter(x["de"].get(k) or ("banco" if x["origem"] == "banco" else "MDE" if k == "altitude" else "valor inicial") for x in v)
                mais = val.most_common(8)
                out.append(dict(camada=n, atributo=k, preenchidas=len(v), vazias=len(l) - len(v), valores=(", ".join(f"{x} ({q})" for x, q in mais) + (f" e mais {len(val) - 8}" if len(val) > 8 else "")) or "-", fontes=", ".join(f"{x}: {q}" for x, q in fon.most_common()) or "-"))
        return out

    def ficha(self, agrupar=True):
        """As feições, uma a uma: é a tabela para mostrar ao operador. Torres de energia ficam numa linha só, com agrupar=True."""
        out, torres = [], collections.defaultdict(int)
        for k, x in self.est["fe"].items():
            if agrupar and x["classe"] == ENERGIA and x["at"].get("tipo") == 1401:
                torres[x["de"].get("tipo") or "banco"] += 1
                continue
            extra = {a: (next(z for z in self._atributos(f"{x['classe']}_{x['forma']}") if z["nome"] == a).get("valores") or {}).get(str(v), v) for a, v in x["at"].items()
                     if v is not None and a in ("tipo_produto", "forma_extracao", "revestimento", "uso_pista", "posicao_relativa", "sobreposto_transportes", "material_construcao", "altitude", "altura", "situacao_fisica")}
            out.append(dict(id=self._rot(k), camada=f"{x['classe']}_{x['forma']}", tipo=f"{x['at'].get('tipo')} {self._nome_tipo(x['classe'], x['at'].get('tipo'))}" if x["at"].get("tipo") is not None else "-", nome=x["at"].get("nome"), medida=f"{x['medida']} m²" if x["forma"] == "a" else f"{x['medida']} m" if x["forma"] == "l" else "-",
                            outros=", ".join(f"{a}: {v}" for a, v in extra.items()), fonte=x["de"].get("tipo") or x["origem"], centro=r1(meio(x["forma"], x["pts"]))))
        return out + [dict(id="-", camada="infra_elemento_energia_p", tipo="1401 Torre de energia", nome=None, medida=f"{n} torres", outros="situacao_fisica: Construída", fonte=f, centro="-") for f, n in torres.items()]

    def resumo(self):
        """Medidas para o relato."""
        e, a, u = list(self.est["fe"].values()), self._area(), self._edificada()
        km2, d = a.area() / 1e6, (a.intersection(u).area() / 1e6 if not u.isEmpty() else 0.0)
        h = [datetime.datetime.fromisoformat(x["hora"]) for x in self.est["registro"] if x.get("hora")]
        pausa = sum((b - c).total_seconds() for c, b in zip(h, h[1:]) if (b - c).total_seconds() > 900)
        tempo = (h[-1] - h[0]).total_seconds() - pausa if len(h) > 1 else 0
        ps = [x["sit"] for x in self.est["prop"].values()]
        tipos = collections.Counter(f"{self._nome_tipo(x['classe'], x['at'].get('tipo'))} ({NOME_FORMA[x['forma']]})" for x in e)
        return dict(area_km2=round(km2, 2), edificada_km2=round(d, 2), total=len(e), por_tipo=dict(tipos.most_common()), com_nome=sum(bool(x["at"].get("nome")) for x in e), origem=dict(collections.Counter(x["origem"] for x in e)),
                    propostas=len(ps), propostas_aceitas=sum(bool(p) and p[0] != "r" for p in ps), recusadas=dict(collections.Counter(p.split(": ", 1)[1] for p in ps if p and p[0] == "r").most_common()),
                    minutos=round(tempo / 60, 1), minutos_por_km2=round(tempo / 60 / km2, 2) if km2 else None)

    def relatorio(self):
        """relatorio.md na pasta de trabalho."""
        v, r, s = self.validar(False), self.resumo(), self.situacao()
        p = s["prerequisitos"]
        t = ["# Relatório da extração de planimetria", "", f'Modelo: {s["modelo"]}. Escala: 1:{self.escala:,}'.replace(",", ".") + f'. Sistema de trabalho: {self.est["crs"]}. Janelas conferidas: {s["janelas"] - s["janelas_por_ver"]} de {s["janelas"]}.', "",
             "## Área e pré-requisitos", "", f'- Área: {dec(r["area_km2"], 2)} km², dos quais {dec(r["edificada_km2"], 2)} km² de área edificada.',
             "- Camadas anteriores no fluxo que não estavam abertas: " + (", ".join(p["faltam"]) or "nenhuma") + (f' ({self.est["sem_prerequisitos"]})' if self.est["sem_prerequisitos"] else "") + ".",
             f'- Já estavam no banco e foram aproveitadas: {self.est["ja_havia"]}.', "- Fontes: " + (", ".join(f'{n} ({NOME_ORIGEM.get(self._origem(n), "origem não informada")})' for n in self.est["fontes_lidas"]) or f'nenhuma ({self.est["sem_fontes"] or "sem motivo informado"})') + ".",
             f'- Imagem: {self._nome_imagem()}.',
             "- Prioridade dos atributos: operador, dado oficial, carta antiga do Exército, dado não oficial, imagem. A geometria segue a imagem.",
             f'- Tempo do primeiro ao último passo, sem pausas de mais de 15 minutos: {dec(r["minutos"])} min para {dec(r["area_km2"], 2)} km² ({dec(r["minutos_por_km2"] or 0, 2)} min por km²).',
             "", "## Resultado por grupo", "", "| Grupo | Feições | Observação |", "|---|---|---|"]
        g = self._por_grupo()
        t += [f'| {n} | {g.get(k, 0)} | {"" if g.get(k) else self.est["declarados"].get(k, "SEM RESPOSTA: não se sabe se existe")} |' for k, n in self.par["grupos"].items()]
        t += ["", f'Total: {r["total"]}. Com nome: {r["com_nome"]}. Origem: ' + ", ".join(f"{k} {n}" for k, n in r["origem"].items()) + f'. Propostas do programa: {r["propostas"]}; aceitas: {r["propostas_aceitas"]}.',
              "", "## Feições", "", "| Id | Camada | Tipo | Nome | Tamanho | Outros atributos | Fonte |", "|---|---|---|---|---|---|---|"]
        t += [f'| {x["id"]} | {x["camada"]} | {x["tipo"]} | {x["nome"] or "-"} | {x["medida"]} | {x["outros"]} | {x["fonte"]} |' for x in self.ficha()]
        t += ["", "## Atributos", "", "| Camada | Atributo | Preenchidas | Vazias | Valores | De onde veio |", "|---|---|---|---|---|---|"]
        t += [f'| {x["camada"]} | {x["atributo"]} | {x["preenchidas"]} | {x["vazias"]} | {x["valores"]} | {x["fontes"]} |' for x in self.tabela_atributos()]
        t += ["", "## Fontes que discordam", ""] + ([f'- {x["id"]}, {x["atributo"]}: valeu {x["valeu"]} ({x["de"]}); {x["perdeu_de"]} dizia {x["perdeu"]}.' for x in self.est["divergencias"]] or ["Nenhuma diferença."])
        t += ["", "## Consultas ao OpenStreetMap", "", "Só para tirar dúvida. Nenhuma geometria foi copiada: o que entrou foi desenhado sobre a imagem.", ""]
        t += [f'- {n}. Em {c["centro"]}, {c["lado"]:.0f} m: {c["duvida"]} Resposta: {", ".join(c["achou"]) or "nada ali"}.' for n, c in self.est["consultas"].items()] or ["Nenhuma."]
        t += ["", "## O que ficou de fora", ""]
        t += [f"- {n} proposta(s) recusada(s): {m}." for m, n in r["recusadas"].items()] + [f'- {x["id"]}, {x["tipo"]}, excluída em {x["p"]}: {x["motivo"]}.' for x in self.est["fora"]] + [f'- Em {x["p"]}: {x["motivo"]}' for x in self.est["abaixo"]]
        f = collections.Counter((self._nome_tipo(x["classe"], x["tipo"]), x["sit"].split(": ", 1)[1]) for x in self.est["fontes"].values() if x["sit"] and x["sit"].startswith("descartada"))
        t += [f"- {n} de fonte, {a}: {m}." for (a, m), n in f.most_common()]
        t += ["", "## Visto e deixado para outra subfase", ""] + ([f'- {x["classe"]} em {x["p"]}: {x["descricao"]}' for x in self.est["anotacoes"]] or ["Nada anotado."])
        t += ["", "## Validação", "", f'Erros: {v["erros"]}. A confirmar: {v["incomuns"]}.', ""] + [f'- {x["codigo"]}: {x["descricao"]} ({", ".join(x["ids"])}, {x["centro"]})' for x in v["exemplos"]]
        t += [f'- Justificado, {x["id"]}, {x["tipo"]}: {x["motivo"]}' for x in self.est["justificados"]]
        d = self.est.get("dsgtools")
        t += ["", "## Rotinas finais do DSGTools", ""]
        if not d or "erro" in d:
            t += [d["erro"] if d else "Ainda não rodadas: saem de gravar()."]
        else:
            junta = lambda y: ", ".join(f"{k}: {n}" for k, n in y.items() if k != "arredondamento") or "nada"  # noqa: E731
            t += [f'Nas {d["feicoes"]} feições da área: geometria inválida, vértice duplicado e vértice não compartilhado (cruzamento e borda comum).', "", f'- Achado: {junta(d["achados"])}.', f'- Corrigido, por feição: {junta(d["corrigidos"])}.', f'- Por resolver: {len(d["por_resolver"])}.']
            t += [f'  - {y["problema"]} em {y["centro"]}: {", ".join(y["feicao"])}.' for y in d["por_resolver"]]
            t += [f'- {d["so_arredondamento"]} apontamento(s) sem erro de fato: vértice que já existe nas duas feições, ou contorno certo que o validador do QGIS toma por laço em coordenadas geográficas, por ter lados curtos. O DSGTools continua mostrando esses pontos.'] if d["so_arredondamento"] else []
        t += ["", "## Observações das janelas", ""] + ([f"- {k}: {x}" for k, x in self.est["vistas"].items() if x != "conferida"] or ["Nenhuma."])
        t += ["", "## Passos", ""] + [f'- {x.get("hora", "")} {x["acao"]}: ' + ", ".join(f"{k}={str(z)[:120]}" for k, z in x.items() if k not in ("hora", "acao")) for x in self.est["registro"]]
        with open(self._arq("relatorio.md"), "w", encoding="utf-8") as h:
            h.write("\n".join(t) + "\n")
        return dict(arquivo=self._arq("relatorio.md"), erros=v["erros"])

    def _mostra(self):
        """Espelho do trabalho, para o operador acompanhar na tela."""
        if not self.est["crs"]:
            return
        for f, tipo, tam in (("p", "Point", 2.0), ("l", "LineString", 0.6), ("a", "Polygon", 0.4)):
            self._memoria(f"Planimetria: {NOME_FORMA[f]}s em trabalho", tipo, self.est["crs"], ["id", "tipo", "nome"],
                          [(self._g(x), [self._rot(k), self._nome_tipo(x["classe"], x["at"].get("tipo")), x["at"].get("nome")]) for k, x in self.est["fe"].items() if x["forma"] == f], "#ff50ff", tam)
