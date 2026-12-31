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
from .comum import CAMADAS, DE_QUEM, ORIGEM, RANK, TIPO, Comum, dec, grande, r1
from .conferencia import Conferencia, lugar
from .geometria import poligono, ponto
from .contrato import Contrato

NOME = dict(E="edificação", D="depósito")
# valor inicial do que só serve à edição da carta, e do que a imagem não diz
INICIAL = dict(situacao_fisica=3, material_construcao=0, visivel=1, justificativa_txt=2, exibir_linha_rotulo=2, suprimir_bandeira=2, tipo_exposicao=3, finalidade=0)


def pelo_tipo(classe, tipo):
    """Valores iniciais que a regra oficial amarra ao tipo."""
    if classe == "E":
        return dict(material_construcao=97 if tipo // 100 == 14 else 0)  # 14xx só aceita 'Não aplicável'
    return dict(material_construcao=0, finalidade={1: 8, 2: 4}.get(tipo // 100, 0))  # 1xx armazenamento, 2xx distribuição de água


class Edificacao(Contrato, Conferencia, Comum):
    """Uma tarefa: uma área, uma imagem e um banco. O estado fica na pasta de trabalho.

    Códigos: Q é proposta do programa (telhado sugerido); E é edificação; D é depósito; F é ponto de uma fonte de nomes (OSM, IBGE...).
    """
    TRAVA = ("erros", "janelas_por_ver", "fonte_oficial_nao_consultada")
    GUARDA = ("ed",)

    TRABALHO = ("ed", "prox", "prop", "fontes", "justificados", "anotacoes", "fora", "apaga")

    def __init__(self, pasta, escala=None):
        self.pasta = os.path.abspath(pasta)
        os.makedirs(self.pasta, exist_ok=True)
        self.par, self.modelos = leia("parametros.json"), leia("modelo_edificacao.json")
        self.escala = escala or self.par["escala_padrao"]
        self.est = dict(area=None, crs=None, imagem=None, destino={}, modelo="2.0", area_edificada=None, sem_area_edificada=None, camadas_limite=None, vistas={}, registro=[], sombra=None,
                        ed={}, prox=1, prop={}, fontes={}, fontes_lidas=[], justificados=[], anotacoes=[], fora=[], apaga=[], inicio=None)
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
        return dict(edificacoes=len(self.est["ed"]), propostas_abertas=len(self._abertas()), restam=len(fila) - 1)

    def tipos(self, busca="", classe="E"):
        """Códigos do atributo tipo com o nome e a definição da EDGV Topo. busca filtra por palavra. classe: E edificação, D depósito."""
        d = self.modelos["descricao_tipos"] if classe == "E" else {}
        return {int(k): f"{n}. {d.get(k, '')}".strip() for k, n in self._dominio(CAMADAS[classe, "p"]).items() if busca.lower() in (n + d.get(k, "")).lower()}

    # ============================================================= preparo
    def criar_banco(self, caminho, modelo="2.0"):
        """Cria um GeoPackage de teste com as camadas de edificação e depósito, moldura e revisão, na EDGV Topo, e carrega no projeto."""
        if os.path.exists(caminho):
            return dict(erro="O arquivo já existe; use definir() com as camadas dele ou outro nome.", caminho=caminho)
        m, txt = self.modelos[modelo], "varchar(255)"
        ident = [("id", txt)] + ([("geocodigo", txt)] if modelo == "2.0" else [])
        W = dict(p=QgsWkbTypes.Type.MultiPoint, l=QgsWkbTypes.Type.MultiLineString, a=QgsWkbTypes.Type.MultiPolygon)
        planos = [(n, W[c["geom"]], ident + [(a["nome"], a["tipo"]) for a in c["atributos"]] + [("observacao", txt)]) for n, c in m["camadas"].items()]
        planos.append(("aux_moldura_a", W["a"], ident + [("nome", txt), ("mi", txt), ("inom", txt), ("observacao", txt)]))
        planos += [(f"aux_revisao_{s}", W[s], ident + [("descricao", txt), ("subfase_id", "integer"), ("corrigido", "smallint"), ("justificativa", txt), ("observacao", txt)]) for s in "pla"]
        for i, (nome, geom, cs) in enumerate(planos):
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
            w = QgsVectorFileWriter.create(caminho, fs, geom, QgsCoordinateReferenceSystem(GEO), QgsProject.instance().transformContext(), o)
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

    def definir(self, imagem=None, area=None, banco=None, area_edificada=None, linhas=None, sem_area_edificada=None, teste=False):
        """Diz com que imagem, área, banco e área edificada trabalhar.

        imagem: nome ou id da camada, aberta no QGIS: arquivo local ou WMS/WMTS. Mapa público da internet (Google e outros) é recusado; teste=True aceita, só para teste ou exemplo. area: [xmin, ymin, xmax, ymax] em graus, camada de moldura (usa a seleção) ou "tela".
        banco: camada constr_edificacao_p do banco de destino; as outras três são achadas pelo nome.
        area_edificada: camada de polígonos da área edificada, se não for cobter_area_edificada_a.
        sem_area_edificada: motivo, dito pelo operador, para trabalhar sem ela (por exemplo, "folha rural, não há").
        linhas: vias, ferrovias e drenagem com outro nome. Exemplo: {"R": ["minhas_vias"]}.
        """
        if imagem:
            if r := self._usa_imagem(imagem, teste):
                return r
        if area is not None:
            velha = self.est["area"]
            if not self._le_area(area):
                return dict(erro="Área vazia.")
            if velha and velha != self.est["area"] and (self.est["ed"] or self.est["prop"]):
                self.est["area"], self._a = velha, None
                return dict(erro="Esta pasta já tem trabalho de outra área: use outra pasta.")
        if area_edificada:
            self.est["area_edificada"] = self._camada(area_edificada).id()
        if sem_area_edificada:
            self.est["sem_area_edificada"] = sem_area_edificada
        if linhas is not None:
            self.est["camadas_limite"] = linhas
        if banco:
            ref = self._camada(banco)
            dest = {n: next((c.id() for c in QgsProject.instance().mapLayersByName(n) if self._fonte(c) == self._fonte(ref)), None) for n in DE_QUEM}
            for n in [n for n, i in dest.items() if not i and ref.providerType() == "ogr"]:
                c = QgsVectorLayer(f"{self._fonte(ref)}|layername={n}", n, "ogr")
                if c.isValid():
                    QgsProject.instance().addMapLayer(c)
                    dest[n] = c.id()
            falta = [n for n in ("constr_edificacao_p", "constr_edificacao_a") if not dest[n]]
            if falta:
                return dict(erro=f"Abra no projeto, do mesmo banco: {', '.join(falta)}.")
            self.est.update(destino={n: i for n, i in dest.items() if i}, modelo="2.0" if "geocodigo" in self._camada(dest["constr_edificacao_p"]).fields().names() else "1.4")
        self._ae = self._agua = self._vias = None
        self.est["inicio"] = self.est["inicio"] or datetime.datetime.now().isoformat(timespec="seconds")
        self._guardar("definir", imagem=imagem, banco=banco, sem_area_edificada=sem_area_edificada)
        return self.situacao()

    def _sem_edificada(self):
        if not self._camadas_edificada() and not self.est["sem_area_edificada"]:
            return dict(erro="A área edificada não está aberta no projeto. No fluxo da DSG ela vem antes da edificação e muda o que se extrai: abra cobter_area_edificada_a, "
                             "ou, se o operador disser que não há, use definir(sem_area_edificada=\"motivo\").")

    def situacao(self):
        """Onde a tarefa está e o que falta."""
        e = self.est["ed"].values()
        d = dict(modelo=f'{self.modelo["modelo"]} {self.modelo["versao"]}', escala=self.escala, sistema=self.est["crs"], imagem=self.est["imagem"], camadas_destino=sorted(self.est["destino"]))
        if self.est["area"]:
            j = self.janelas()
            d.update(prerequisitos=self.prerequisitos(), janelas=j["total"], janelas_por_ver=j["por_ver"])
            d.update(edificacoes=sum(x["classe"] == "E" for x in e), depositos=sum(x["classe"] == "D" for x in e), poligonos=sum(x["forma"] == "a" for x in e), pontos=sum(x["forma"] == "p" for x in e),
                     dentro_da_area_edificada=sum(x["dentro"] for x in e), propostas_abertas=len(self._abertas()), fontes_por_resolver=sum(x["sit"] is None for x in self.est["fontes"].values()), fontes_lidas=self.est["fontes_lidas"])
            if self.est.get("imagem_de_teste"):
                d["imagem_de_teste"] = f'{self.est["imagem_de_teste"]}: só para teste ou exemplo, não serve para produção'
            s = self._sem_edificada()
            if s:
                d["aviso"] = s["erro"]
            elif d["prerequisitos"]["faltam"]:
                d["aviso"] = f"Não estão abertas: {', '.join(d['prerequisitos']['faltam'])}. No fluxo da DSG vêm antes da edificação; sem elas o programa propõe pista e pátio como telhado."
        return d

    # ============================================================ propostas
    def _abertas(self):
        return [k for k, x in self.est["prop"].items() if x["sit"] is None]

    @staticmethod
    def _numeros(ids, letras="QqEeDdFf"):
        """Aceita 4, "4", "E4" ou uma lista deles, e "Q10-Q25" para uma faixa."""
        out = []
        for i in [ids] if isinstance(ids, (int, str)) else ids or []:
            p = [x.strip().lstrip(letras) for x in str(i).split("-")]
            out += [str(k) for k in range(int(p[0]), int(p[-1]) + 1)] if len(p) == 2 else [str(int(p[0]))]
        return out

    def propor(self, centro=None, lado=None):
        """Procura telhados na imagem, fora da área edificada, e numera como propostas (Q). Não grava nada: você olha e decide cada uma.

        Com centro e lado (UTM, metros), procura ali também dentro da área edificada, para achar o prédio de uma escola, por exemplo.
        """
        if (s := self._sem_edificada()):
            return s
        self._antes()
        quadros = None
        if centro:
            n = max(1, math.ceil((lado or 200) / 300))
            quadros = [(centro[0] + (i - (n - 1) / 2) * 300, centro[1] + (j - (n - 1) / 2) * 300) for i in range(n) for j in range(n)]
        novos, feitos = 0, [self._g(x) for x in self.est["ed"].values()] + [poligono([x["pts"]]) for x in self.est["prop"].values()]
        ind = G.indice(feitos)
        crs = self._crs_destino("a", "E")
        for r in self._telhados(bool(centro), quadros):
            if centro and max(abs(r["cantos"].mean(0) - centro)) > (lado or 200) / 2:
                continue
            if any(feitos[i].distance(r["g"]) < 1 for i in ind.intersects(r["g"].boundingBox().buffered(1))):
                continue
            pts = r["cantos"].tolist()
            if r.get("anel") is not None and r["cheio"] < .86 and r["comp"] * r["larg"] >= self.minimo("area_min_mm2"):
                q = self._reto(r["anel"].tolist(), crs)  # prédio grande em L ou U: o contorno da mancha, em esquadro
                a = poligono([q])
                if len(q) <= 14 and a.isGeosValid() and a.intersection(poligono([r["anel"].tolist()])).area() > .9 * a.area():
                    pts = q
            k = str(max(map(int, self.est["prop"]), default=0) + 1)
            self.est["prop"][k] = dict(pts=pts, nota=round(float(r["nota"]), 2), m2=round(poligono([pts]).area()), sit=None)
            novos += 1
        ordem = sorted((k for k in self._abertas()), key=int)
        s = self.est["sombra"]
        self._guardar("propor", novas=novos, onde="toda a área" if not centro else r1(centro))
        return dict(novas=novos, abertas=len(ordem), poligonos=sum(self.est["prop"][k]["m2"] >= self.minimo("area_min_mm2") for k in ordem), sombra=dict(usada=s["destaque"] >= 1.12, destaque=s["destaque"]),
                    veja="ver_propostas() ou ver(janela)")

    def _g(self, x):
        return poligono([x["pts"]]) if x["forma"] == "a" or len(x["pts"]) > 2 else ponto(x["pts"][0])

    def _crs_destino(self, forma, classe):
        i = self.est["destino"].get(CAMADAS[classe, forma]) or next(iter(self.est["destino"].values()), None)
        return self._camada(i).crs() if i else QgsCoordinateReferenceSystem(GEO)

    def _novo(self, pts, classe="E", tipo=None, origem="", m2=None, reto=True, **at):
        """Cria a edificação. Escolhe polígono ou ponto pelo mínimo da norma, acerta o esquadro e aplica a regra de dentro e fora da área edificada."""
        tipo = 0 if tipo is None and classe == "E" else tipo
        if str(tipo) not in self._dominio(CAMADAS[classe, "p"]):
            return dict(erro=f"O tipo {tipo} não existe em {NOME[classe]} na {self.modelo['modelo']}. Veja tipos().")
        g = poligono([pts]) if len(pts) > 2 else ponto(pts[0])
        if len(pts) > 2 and not g.isGeosValid():
            return dict(erro="O contorno se cruza: dê os cantos em ordem.")
        c = g.centroid().asPoint()
        if not self._dentro((c.x(), c.y())):
            return dict(erro="Fora da área de trabalho.")
        dentro = self._na_edificada(g)
        if dentro and (r := self._regra_dentro(classe, tipo)):
            return r
        m2 = round(g.area()) if len(pts) > 2 else m2
        if m2 and len(pts) > 2 and m2 >= self.minimo("area_min_mm2"):
            forma = "a"
            pts = self._reto(pts, self._crs_destino("a", classe)) if reto else [list(p) for p in pts]
            m2 = round(poligono([pts]).area())
        else:
            forma, pts = "p", [[c.x(), c.y()]]
        cam = CAMADAS[classe, forma]
        v = {a["nome"]: INICIAL.get(a["nome"]) for a in self._atributos(cam)}
        v.update(tipo=int(tipo), observacao=None, **pelo_tipo(classe, int(tipo)))
        v.update({k: z for k, z in at.items() if z is not None and k in v})
        k = str(self.est["prox"])
        self.est["prox"] += 1
        self.est["ed"][k] = dict(classe=classe, forma=forma, pts=pts, m2=m2, dentro=dentro, at=v, de={}, origem=origem, uid=str(uuid.uuid4()), db=None, mudou=True)
        return dict(id=k)

    def _regra_dentro(self, classe, tipo):
        if self.par["dentro_da_area_edificada"]["valor"] != "todas" and classe == "E" and int(tipo) == 0:
            return dict(erro="Dentro da área edificada só entra edificação identificada: informe o tipo e a fonte. A genérica já é representada pela mancha.")

    def aceitar(self, ids, motivo="telhado visto na imagem"):
        """Transforma propostas em edificação genérica (tipo 0). O tipo certo, quando se sabe, entra depois com identificar()."""
        ns = self._numeros(ids)
        ruim = [k for k in ns if k not in self.est["prop"] or self.est["prop"][k]["sit"]]
        if ruim:
            return dict(erro="Proposta inexistente ou já decidida.", propostas=ruim)
        self._antes()
        novos, nao = [], {}
        for k in ns:
            r = self._novo(self.est["prop"][k]["pts"], origem="proposta")
            if "erro" in r:
                nao[f"Q{k}"] = r["erro"]
                continue
            self.est["prop"][k]["sit"] = f"E{r['id']}"
            novos.append(r["id"])
        self._guardar("aceitar", quantas=len(novos), motivo=motivo)
        return dict(aceitas=len(novos), edificacoes=f"E{novos[0]} a E{novos[-1]}" if novos else None, nao_aceitas=nao, abertas=len(self._abertas()))

    def recusar(self, ids, motivo):
        """A proposta não é edificação. O motivo (pátio, solo exposto, caminhão, piscina, estufa...) vai para o relatório."""
        if not motivo:
            return dict(erro="Diga o motivo.")
        ns = self._numeros(ids)
        ruim = [k for k in ns if k not in self.est["prop"] or self.est["prop"][k]["sit"]]
        if ruim:
            return dict(erro="Proposta inexistente ou já decidida.", propostas=ruim)
        self._antes()
        for k in ns:
            self.est["prop"][k]["sit"] = f"recusada: {motivo}"
        self._guardar("recusar", quantas=len(ns), motivo=motivo)
        return dict(recusadas=len(ns), abertas=len(self._abertas()))

    # ============================================================= desenho
    def desenhar(self, pontos, vista=None, tipo=None, nome=None, fonte=None, classe="E", reto=True, redondo=False, motivo="visto na imagem", apoio=None, **atributos):
        """Uma edificação que faltava, pelos cantos do telhado, em ordem. Com vista, os pontos são pixels do arquivo de ver().

        Três cantos bastam para um retângulo; dois ou mais lados viram L ou U. Com menos de 625 m² vira ponto no centro. reto=False mantém o contorno (prédio que não é em esquadro), com motivo.
        redondo=True: tanque ou silo, por dois pontos, o centro e um da borda.
        """
        if (s := self._sem_edificada()):
            return s
        p = [self._coord(q, vista) for q in pontos]
        if redondo:
            if len(p) != 2:
                return dict(erro="Redondo: dê o centro e um ponto da borda.")
            p, reto = G.circulo(p[0], math.dist(*p)), False
        if len(p) == 3 and reto:
            p.append((p[0][0] + p[2][0] - p[1][0], p[0][1] + p[2][1] - p[1][1]))
        if len(p) < 3:
            return dict(erro="Dê ao menos três cantos, ou use marcar() para um ponto.")
        return self._entra([p], "desenho", tipo, nome, fonte, classe, motivo, reto=reto, apoio=apoio, **atributos)

    def marcar(self, pontos, vista=None, tipo=None, nome=None, fonte=None, classe="E", motivo="visto na imagem", apoio=None, **atributos):
        """Uma ou várias edificações pequenas, por ponto no centro do telhado: [x, y] ou [[x, y], ...]. Prédio de 625 m² ou mais vai por desenhar()."""
        if (s := self._sem_edificada()):
            return s
        l = [pontos] if isinstance(pontos[0], (int, float)) else pontos
        return self._entra([[self._coord(q, vista)] for q in l], "ponto", tipo, nome, fonte, classe, motivo, apoio=apoio, **atributos)

    def _entra(self, lista, origem, tipo, nome, fonte, classe, motivo, reto=True, apoio=None, **at):
        if tipo and not fonte:
            return dict(erro="Todo tipo precisa de fonte: dado oficial (CNEFE, INEP, CNES...), carta antiga, operador, ou 'imagem' quando a forma não deixa dúvida (silo, posto de combustível, aviário).")
        if fonte and (s := self._checa_fonte(fonte, apoio)):
            return s
        ruim = [k for k in at if k not in {a["nome"] for a in self._atributos(CAMADAS[classe, "p"])} | {"observacao"}]
        if ruim:
            return dict(erro=f"Atributo inexistente: {', '.join(ruim)}.")
        self._antes()
        novos, nao = [], []
        for p in lista:
            perto = [k for k, x in self.est["ed"].items() if self._g(x).distance(ponto(p[0]) if len(p) < 3 else poligono([p])) < (self.par["repetida_m"]["valor"] if len(p) < 3 else 0.01)]
            if perto:
                nao.append(dict(centro=r1(p[0]), erro=f"Já existe {self._rot(perto[0])} ali."))
                continue
            r = self._novo(p, classe, tipo, origem, reto=reto, nome=grande(nome), **at)
            if "erro" in r:
                nao.append(dict(centro=r1(p[0]), **r))
                continue
            x = self.est["ed"][r["id"]]
            x["de"] = {k: fonte or "imagem" for k in ["tipo"] * bool(tipo) + ["nome"] * bool(nome) + list(at)}
            if apoio:
                x["apoio"] = apoio
            if not reto and not G.redondo(p):
                self.est["justificados"].append(dict(id=r["id"], tipo="angulo", motivo=motivo))
            novos.append(self._rot(r["id"]))
        for q in [q for q in self._abertas() if any(poligono([self.est["prop"][q]["pts"]]).intersects(self._g(self.est["ed"][n[1:]])) for n in novos)]:
            self.est["prop"][q]["sit"] = "recusada: substituída por desenho"
        self._guardar("desenhar" if origem == "desenho" else "marcar", novas=novos, tipo=tipo, motivo=motivo)
        x = self.est["ed"][novos[0][1:]] if len(novos) == 1 else None
        return dict(novas=novos, **(dict(forma="polígono" if x["forma"] == "a" else "ponto", m2=x["m2"], cantos=len(x["pts"])) if x else {}), **(dict(nao_entraram=nao) if nao else {}))

    def _rot(self, k):
        return f'{self.est["ed"][k]["classe"]}{k}'

    def _pega(self, ids):
        ns = self._numeros(ids)
        ruim = [k for k in ns if k not in self.est["ed"]]
        return (ns, None) if not ruim else (ns, dict(erro="Não existe.", ids=ruim))

    def juntar(self, ids, motivo="mesmo prédio"):
        """Vários telhados do mesmo prédio viram um só, com o contorno do conjunto. Aceita Q e E misturados."""
        ids = [str(i) for i in ids]
        gs = [poligono([self.est["prop"][i[1:]]["pts"]]) if i[0] in "Qq" else self._g(self.est["ed"][i[1:]]) for i in ids]
        if len(gs) < 2 or any(g.type().value != 2 for g in gs):
            return dict(erro="Junte dois ou mais contornos; ponto não tem contorno: use desenhar() com o prédio inteiro.")
        u = G.une([g.buffer(self.par["mesmo_predio_m"]["valor"], 1, QgsGeometry.EndCapStyle.Square, QgsGeometry.JoinStyle.Miter, 5) for g in gs]).buffer(-self.par["mesmo_predio_m"]["valor"], 1, QgsGeometry.EndCapStyle.Square, QgsGeometry.JoinStyle.Miter, 5)
        p = G.partes_area(u)
        if len(p) != 1:
            return dict(erro="Os telhados estão separados: não parecem o mesmo prédio.")
        velhos = [i[1:] for i in ids if i[0] not in "Qq"]
        self._antes()
        at = dict(self.est["ed"][velhos[0]]["at"]) if velhos else {}
        guarda = {k: self.est["ed"].pop(k) for k in velhos}
        r = self._novo([list(q) for q in p[0][0][:-1]], tipo=at.pop("tipo", None), origem="junção", **at)
        if "erro" in r:
            self.est["ed"].update(guarda)
            return r
        x = self.est["ed"][r["id"]]
        for g in guarda.values():
            x["de"].update(g["de"])
            if g["db"]:
                self.est["apaga"].append(g["db"])
        for i in ids:
            if i[0] in "Qq":
                self.est["prop"][i[1:]]["sit"] = f"E{r['id']}"
        self._guardar("juntar", de=ids, motivo=motivo)
        return dict(id=self._rot(r["id"]), forma="polígono" if x["forma"] == "a" else "ponto", m2=x["m2"])

    def corrigir(self, id, pontos, vista=None, reto=True, redondo=False, motivo="contorno refeito na imagem"):
        """Refaz a posição ou o contorno; os atributos ficam. Um ponto [x, y] só move; três ou mais cantos redesenham e a forma (ponto ou polígono) sai do tamanho. redondo=True: tanque ou silo, pelo centro e um ponto da borda."""
        ns, ruim = self._pega(id)
        if ruim:
            return ruim
        l = [pontos] if isinstance(pontos[0], (int, float)) else pontos
        p = [self._coord(q, vista) for q in l]
        if redondo:
            if len(p) != 2:
                return dict(erro="Redondo: dê o centro e um ponto da borda.")
            p, reto = G.circulo(p[0], math.dist(*p)), False
        if len(p) == 3 and reto:
            p.append((p[0][0] + p[2][0] - p[1][0], p[0][1] + p[2][1] - p[1][1]))
        if len(p) == 2:
            return dict(erro="Dê um ponto ou ao menos três cantos.")
        v = self.est["ed"][ns[0]]
        if len(p) == 1 and v["forma"] == "a":
            return dict(erro="É polígono: dê os cantos.")
        self._antes()
        prox = self.est["prox"]
        r = self._novo(p, v["classe"], v["at"]["tipo"], v["origem"], m2=v["m2"], reto=reto)
        if "erro" in r:
            return r
        n = self.est["ed"].pop(r["id"])
        self.est["prox"] = prox
        at = {a["nome"]: v["at"].get(a["nome"], n["at"].get(a["nome"])) for a in self._atributos(CAMADAS[n["classe"], n["forma"]])}
        v.update(pts=n["pts"], forma=n["forma"], m2=n["m2"], dentro=n["dentro"], at=dict(at, observacao=v["at"].get("observacao")), mudou=True, geom_igual=False)
        if not reto and not G.redondo(p):
            self.est["justificados"].append(dict(id=ns[0], tipo="angulo", motivo=motivo))
        self._guardar("corrigir", id=self._rot(ns[0]), motivo=motivo)
        return dict(id=self._rot(ns[0]), forma="polígono" if v["forma"] == "a" else "ponto", m2=v["m2"], cantos=len(v["pts"]))

    def excluir(self, ids, motivo):
        """Tira edificações. O motivo vai para o relatório."""
        ns, ruim = self._pega(ids)
        if ruim or not motivo:
            return ruim or dict(erro="Diga o motivo.")
        self._antes()
        for k in ns:
            x = self.est["ed"].pop(k)
            self.est["fora"].append(dict(p=r1(x["pts"][0]), motivo=motivo))
            if x["db"]:
                self.est["apaga"].append(x["db"])
        self._guardar("excluir", quantas=len(ns), motivo=motivo)
        return dict(excluidas=len(ns), restam=len(self.est["ed"]))

    # =========================================================== atributos
    def _checa_fonte(self, fonte, apoio):
        o = self._origem(fonte)
        if o is None:
            return dict(erro=f'Não sei a origem de "{fonte}". Leia a camada com fontes(origem=...) ou comece o nome por "oficial:", "carta:", "operador" ou "imagem:".')
        if o == "nao_oficial" and not apoio:
            return dict(erro="Fonte não oficial só tira dúvida e não basta sozinha: diga em apoio= o que a imagem mostra que combina com ela.")

    def _cede(self, x, a, valor, fonte):
        """O atributo já tem valor de fonte mais forte? Ordem: operador, oficial, carta antiga, imagem, não oficial."""
        v = x["at"].get(a)
        if v in (None, "", 9999) or a == "tipo" and v == 0 or v == valor or x["de"].get(a) is None and x["origem"] != "banco":
            return False
        return RANK[self._origem(fonte)] > RANK.get(self._origem(x["de"].get(a) or ""), 3)

    def identificar(self, ids, tipo=None, nome=None, fonte="", classe=None, apoio=None, trocar=None, **atributos):
        """Diz o tipo, o nome e outros atributos de edificações já extraídas. fonte é obrigatória: de onde você soube.

        classe="D" passa para depósito (galpão, silo, tanque, caixa d'água); classe="E" volta para edificação. nome="" apaga o nome.
        Dado oficial vence carta antiga, que vence fonte não oficial: o que vem de fonte mais fraca não troca o que já está e volta em "mantidos". trocar="motivo" força, por decisão do operador.
        apoio: obrigatório com fonte não oficial (OSM, Google Buildings): o que a imagem mostra que combina.
        Num conjunto (escola, hospital), só o prédio principal leva o tipo e o nome; os outros ficam genéricos, ou nem entram, se dentro da área edificada.
        """
        ns, ruim = self._pega(ids)
        if ruim:
            return ruim
        if not fonte:
            return dict(erro="Diga a fonte: dado oficial (CNEFE, INEP, CNES...), carta antiga, operador, ou 'imagem' quando a forma não deixa dúvida.")
        if s := self._checa_fonte(fonte, apoio):
            return s
        if nome and len(ns) > 1:
            return dict(erro="O nome é de um prédio só: identifique o principal.")
        for k in ns:
            c = classe or self.est["ed"][k]["classe"]
            t = self.est["ed"][k]["at"]["tipo"] if tipo is None else tipo
            if classe and classe != self.est["ed"][k]["classe"] and tipo is None or str(t) not in self._dominio(CAMADAS[c, "p"]):
                return dict(erro=f"O tipo {t} não existe em {NOME[c]}. Veja tipos(classe='{c}').")
            if self.est["ed"][k]["dentro"] and (r := self._regra_dentro(c, t)):
                return r
            x = {a["nome"]: a for a in self._atributos(CAMADAS[c, self.est["ed"][k]["forma"]])}
            for a, v in atributos.items():
                if a != "observacao" and (a not in x or x[a].get("valores") and str(v) not in x[a]["valores"]):
                    return dict(erro=f"{a} = {v}: atributo ou valor que não existe.", valores=x.get(a, {}).get("valores"))
        self._antes()
        mantidos, pedido = [], dict(tipo=tipo, nome=nome, classe=classe, at=atributos)
        for k in ns:
            x = self.est["ed"][k]
            tipo, nome, classe, atributos = pedido["tipo"], pedido["nome"], pedido["classe"], dict(pedido["at"])
            if not trocar:
                for a, v in dict(({"tipo": int(tipo)} if tipo is not None else {}), **({"nome": grande(nome)} if nome is not None else {}), **atributos).items():
                    if a != "situacao_fisica" and self._cede(x, a, v, fonte):
                        mantidos.append(f'{self._rot(k)}: {a} = {x["at"][a]} ({x["de"].get(a) or "já no banco"}); {fonte} diz {v}')
                        if a == "tipo":
                            tipo = classe = None
                        elif a == "nome":
                            nome = None
                        else:
                            atributos.pop(a)
            if apoio:
                x["apoio"] = apoio
            if classe and classe != x["classe"]:
                v = {a["nome"]: x["at"].get(a["nome"], INICIAL.get(a["nome"])) for a in self._atributos(CAMADAS[classe, x["forma"]])}
                x.update(classe=classe, at=dict(v, observacao=x["at"].get("observacao")))
            if tipo is not None:
                x["at"].update(tipo=int(tipo))
                x["at"].update({a: v for a, v in pelo_tipo(x["classe"], int(tipo)).items() if a not in x["de"] and (x["origem"] != "banco" or x["at"].get(a) in (None, 9999) or classe)})
                x["de"]["tipo"] = fonte
            if nome is not None:
                x["at"]["nome"] = grande(nome)
                x["de"]["nome"] = fonte
            for a, v in atributos.items():
                x["at"][a] = v
                x["de"][a] = fonte
            x["mudou"] = True
        self._guardar("identificar", ids=[self._rot(k) for k in ns], tipo=pedido["tipo"], nome=pedido["nome"], fonte=fonte, **{a: v for a, v in dict(pedido["at"], trocar=trocar, mantidos=mantidos).items() if v})
        e = [f"{self._rot(k)}: {t}" for k in ns for _, t, g in self._erros_de_atributo(CAMADAS[self.est["ed"][k]["classe"], self.est["ed"][k]["forma"]], self.est["ed"][k]["at"])]
        return dict(alteradas=len(ns), **(dict(mantidos=mantidos) if mantidos else {}), **(dict(regras_a_conferir=sorted(set(e))[:12]) if e else {}))

    # ============================================================== fontes
    def fontes(self, camada=None, origem=None, rotulo=None, campo_tipo=None, campo_nome=None, mapa=None):
        """Lê onde há escola, saúde, igreja, órgão público, indústria... e numera como F. Leia todas as oficiais, depois as cartas antigas.

        camada: já aberta no projeto. origem: "oficial" (IBGE, INEP, CNES, prefeitura), "carta" (carta antiga do Exército) ou "nao_oficial" (Google Buildings...). O OpenStreetMap é à parte: consultar_osm(). O CNEFE do IBGE é reconhecido sozinho; nas outras, diga campo_tipo, campo_nome e, se os valores não são os da EDGV, mapa={"valor": codigo}.
        O tipo é sugestão. Cada F precisa de decisão: identificar o prédio com da_fonte(), ou descartar_fonte() com motivo.
        """
        rot, novos = self._le_fonte(camada, rotulo, origem, campo_tipo, campo_nome, mapa)
        return self._poe_fontes(rot, novos) if rot else novos

    def consultar_osm(self, duvida):
        """OpenStreetMap, só para tirar dúvida, depois das fontes oficiais e das cartas antigas. duvida: o que você quer saber.

        Dá um ponto de referência com nome e tipo. Não dá contorno: a edificação é sempre desenhada na imagem.
        """
        if r := self._pode_osm(duvida):
            return r
        self._guardar("consultar_osm", duvida=duvida)
        return self._poe_fontes("OSM", self._osm())

    def _poe_fontes(self, rot, novos):
        self._antes()
        vistos, n = {(x["fonte"], x["ref"]) for x in self.est["fontes"].values()}, 0
        for x in novos:
            if (x["fonte"], x["ref"]) not in vistos:
                x.update(dentro=self._na_edificada(ponto(x["p"])), sit=None)
                self.est["fontes"][str(len(self.est["fontes"]) + 1)] = x
                n += 1
        if rot not in self.est["fontes_lidas"]:
            self.est["fontes_lidas"].append(rot)
        self._guardar("fontes", fonte=rot, novos=n)
        return self.lista_fontes()

    def lista_fontes(self, todas=False):
        """Fontes por resolver, com tipo sugerido e as edificações já extraídas por perto."""
        out, raio = [], self.par["fonte_perto_m"]["valor"]
        for k, x in sorted(self.est["fontes"].items(), key=lambda z: RANK.get(z[1].get("origem"), 4)):
            if x["sit"] and not todas:
                continue
            d = sorted((round(self._g(e).distance(ponto(x["p"]))), self._rot(i)) for i, e in self.est["ed"].items() if self._g(e).distance(ponto(x["p"])) < raio)
            out.append(dict(id=f"F{k}", nome=x["nome"], tipo=x["tipo"], tipo_nome=self._nome_tipo(x["classe"], x["tipo"]), classe=x["classe"], dentro_da_area_edificada=x["dentro"], centro=r1(x["p"]), fonte=x["fonte"], origem=x.get("origem"), texto=x["texto"],
                            perto=[f"{i} a {m} m" for m, i in d[:4]], sit=x["sit"]))
        return dict(por_resolver=sum(x["sit"] is None for x in self.est["fontes"].values()), fontes=out)

    def da_fonte(self, f, predio=None, pontos=None, vista=None, tipo=None, nome=None, apoio=None, **atributos):
        """Resolve uma fonte: leva tipo, nome e endereço para o prédio certo, visto na imagem.

        predio: uma E já extraída ou uma proposta Q. pontos: os cantos do prédio, se ele ainda não existe (dentro da área edificada, em geral). tipo e nome trocam a sugestão.
        A posição e o contorno são os da imagem, nunca os da fonte. Se a fonte não é oficial, apoio= diz o que a imagem mostra que combina com ela.
        """
        k = self._numeros(f)[0]
        if k not in self.est["fontes"]:
            return dict(erro="Fonte inexistente.")
        x = self.est["fontes"][k]
        t, nm = x["tipo"] if tipo is None else tipo, x["nome"] if nome is None else nome
        if t is None:
            return dict(erro="A fonte não diz o tipo: informe tipo.")
        if x.get("origem") == "nao_oficial" and not apoio:
            return self._checa_fonte(x["fonte"], apoio) or dict(erro="Fonte não oficial: diga o apoio.")
        if pontos and isinstance(pontos[0], (int, float)) and math.dist(self._coord(pontos, vista), x["p"]) < .5:
            return dict(erro="Este é o ponto da própria fonte. Olhe a imagem e marque o centro do telhado.")
        if x.get("origem") != "nao_oficial" and x["endereco"] and "endereco" not in atributos and any(a["nome"] == "endereco" for a in self._atributos(CAMADAS[x["classe"], "p"])):
            atributos["endereco"] = x["endereco"]
        if predio and str(predio)[0] in "Qq":
            pontos, vista = self.est["prop"][str(predio)[1:]]["pts"], None
            predio = None
        if predio:
            r = self.identificar(predio, t, nm, x["fonte"], classe=x["classe"] if tipo is None else None, apoio=apoio, **atributos)
            id_ = str(predio)
        elif pontos:
            fn = self.marcar if isinstance(pontos[0], (int, float)) else self.desenhar
            r = fn(pontos, vista, t, nm, x["fonte"], x["classe"], motivo=f"F{k}", apoio=apoio, **atributos)
            id_ = (r.get("novas") or [None])[0]
        else:
            return dict(erro="Diga o predio ou os pontos.")
        if "erro" in r or not id_:
            return r
        self.est["fontes"][k]["sit"] = id_
        self._guardar("da_fonte", fonte=f"F{k}", predio=id_)
        return dict(fonte=f"F{k}", predio=id_, **{a: v for a, v in r.items() if a in ("forma", "m2", "mantidos", "regras_a_conferir")})

    def descartar_fonte(self, f, motivo):
        """A fonte não gera edificação: já não existe, é ponto comum de comércio, é o terreno de outra já resolvida..."""
        if not motivo:
            return dict(erro="Diga o motivo.")
        ns = self._numeros(f)
        if any(k not in self.est["fontes"] for k in ns):
            return dict(erro="Fonte inexistente.")
        self._antes()
        for k in ns:
            self.est["fontes"][k]["sit"] = f"descartada: {motivo}"
        self._guardar("descartar_fonte", fontes=ns, motivo=motivo)
        return dict(por_resolver=sum(x["sit"] is None for x in self.est["fontes"].values()))

    def anotar(self, classe, ponto_, vista=None, descricao=""):
        """Registra, para a subfase certa, o que você viu e não é edificação nem depósito: campo ou quadra, pista, subestação, ruína... Não grava no banco; sai no relatório."""
        self._antes()
        self.est["anotacoes"].append(dict(classe=classe, p=r1(self._coord(ponto_, vista)), descricao=descricao))
        self._guardar("anotar", classe=classe)
        return dict(anotacoes=len(self.est["anotacoes"]))

    # =============================================================== visão
    def _itens(self, propostas=True, fontes=True):
        l = [(self._rot(k), "D" if x["classe"] == "D" else "P" if x["at"].get("tipo") else "E", x["forma"], x["pts"]) for k, x in self.est["ed"].items()]
        if propostas:
            l += [(f"Q{k}", "Q", "a", self.est["prop"][k]["pts"]) for k in self._abertas()]
        if fontes:
            l += [(f"F{k}", "N", "p", [x["p"]]) for k, x in self.est["fontes"].items() if x["sit"] is None]
        return l

    def ver(self, janela=None, centro=None, lado=None, vetor=True, ids=True, px=1200):
        """Imagem com o que já foi feito. janela: código de janelas(); sem nada, a área inteira. Olhe o arquivo devolvido.

        Verde: edificação genérica; rosa: com tipo; azul-claro: depósito; amarelo: proposta por decidir; branco: fonte por resolver. Linha laranja: limite da área edificada; amarela fina: via.
        vetor=False dá a imagem limpa.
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
            vis = self._pinta(P, self._itens(), centro, lado, px, ids=ids and lado < 1500)
            P.end()
        png, _ = self._tela(im, [], centro, lado, px, nome, False)
        return dict(arquivo=png, vista=nome, metros_por_pixel=round(lado / px, 3), propostas=[v for v in vis if v[0] == "Q"], fontes=[v for v in vis if v[0] == "F"], edificacoes=sum(v[0] in "ED" for v in vis))

    def janelas(self, lado=None):
        """Quadros de 16 mm na carta (400 m em 1:25.000) que cobrem a área. Olhe todos."""
        return super().janelas(lado or self.est.get("lado") or 0.016 * self.escala)

    def ver_propostas(self, ids=None, pagina=1, colunas=5, linhas=4, px=270):
        """Folha com as propostas abertas, uma por quadro, da melhor nota para a pior."""
        return self._folha([(f"Q{k}", self.est["prop"][k]) for k in (self._numeros(ids) if ids else sorted(self._abertas(), key=lambda k: -self.est["prop"][k]["nota"])) if k in self.est["prop"]], "propostas", pagina, colunas, linhas, px)

    def ver_edificacoes(self, ids=None, pagina=1, colunas=5, linhas=4, px=270):
        """Folha com as edificações já aceitas: sem ids, as com tipo e os polígonos, que são os que mais pedem conferência."""
        l = self._numeros(ids) if ids else [k for k, x in self.est["ed"].items() if x["forma"] == "a" or x["at"].get("tipo")]
        return self._folha([(self._rot(k), self.est["ed"][k]) for k in l if k in self.est["ed"]], "edificacoes", pagina, colunas, linhas, px)

    def _folha(self, l, nome, pagina, colunas, linhas, px):
        n = colunas * linhas
        parte = l[(pagina - 1) * n:pagina * n]
        if not parte:
            return dict(arquivo=None, paginas=math.ceil(len(l) / n))
        im = QImage(colunas * px, math.ceil(len(parte) / colunas) * (px + 18), QImage.Format.Format_RGB32)
        im.fill(QColor("black"))
        P, base, todos = QPainter(im), self._camada(self.est["imagem"]), self._itens()
        P.setRenderHint(QPainter.RenderHint.Antialiasing)
        for i, (r, x) in enumerate(parte):
            ox, oy = (i % colunas) * px, (i // colunas) * (px + 18) + 18
            xs, ys = [p[0] for p in x["pts"]], [p[1] for p in x["pts"]]
            c, lado = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2), max(50.0, 2.1 * max(max(xs) - min(xs), max(ys) - min(ys)))
            P.drawImage(QRectF(ox, oy, px, px), self._render(c[0], c[1], lado, min(px, int(lado / 0.25)), [base]))  # 25 cm: usa os quadros que propor() já baixou
            self._pinta(P, [t for t in todos if t[0] != r], c, lado, px, ox, oy, ids=False, grosso=1)
            self._pinta(P, [t for t in todos if t[0] == r] or [(r, "Q", "a", x["pts"])], c, lado, px, ox, oy, ids=False, grosso=2.5)
            P.setFont(QFont("Arial", 9, QFont.Weight.Bold))
            caixa_texto(P, ox, oy - 18, px, 18, f'{r}  {x["m2"] or "?"} m2  quadro {lado:.0f} m', "#ffe600", 255)
            P.setPen(QPen(QColor("black"), 3))
            P.drawRect(ox, oy, px, px)
        P.end()
        arq = self._arq(f"{nome}_{pagina}.jpg")
        im.save(arq, "JPG", 88)
        return dict(arquivo=arq, quadros=[r for r, _ in parte], paginas=math.ceil(len(l) / n))

    # =========================================================== validação
    def _apontamentos(self):
        """[(tipo, descrição, id, ponto)]. 'incomum' é para conferir, o resto é erro."""
        out, ed, minimo = [], self.est["ed"], self.minimo("area_min_mm2")
        ks = list(ed)
        gs = [self._g(ed[k]) for k in ks]
        ind, just = G.indice(gs), {(x["id"], x["tipo"]) for x in self.est["justificados"]}

        def ap(t, d, k, p=None, codigo=None):
            if (k, codigo or t) not in just:
                out.append((t, d, self._rot(k), p or ed[k]["pts"][0]))
        agua = self._hidro()
        for i, k in enumerate(ks):
            x, g = ed[k], gs[i]
            cam = CAMADAS[x["classe"], x["forma"]]
            if x["dentro"] and self._regra_dentro(x["classe"], x["at"].get("tipo") or 0):
                ap("dentro", "Edificação genérica dentro da área edificada: identifique com fonte ou exclua", k)
            if x["forma"] == "a":
                if g.area() < minimo * .98:
                    ap("minimo", f"Polígono com {g.area():.0f} m², menor que {minimo:.0f} m²: deve ser ponto", k)
                d = self._desvio(x["pts"], self._crs_destino("a", x["classe"]))
                if d > self.par["angulo_tolerancia_graus"]["valor"]:
                    ap("angulo", f"Canto fora de 90 graus ({dec(d)} de diferença): refaça com corrigir()", k)
                if (l := self._sobre_eixo(g)):
                    ap("sobre", f"Edificação em cima de {dict(R='via', F='ferrovia', H='drenagem')[l]}: uma das duas está fora do lugar", k)
            elif x["m2"] and x["m2"] >= minimo * 1.02:
                ap("minimo", f"Ponto com telhado de {x['m2']} m²: deve ser polígono", k)
            if not agua.isEmpty() and agua.intersects(g) and x["at"].get("tipo") != 3:
                ap("sobre", "Edificação dentro de massa d'água", k)
            for j in ind.intersects(g.boundingBox().buffered(self.par["repetida_m"]["valor"])):
                if j <= i:
                    continue
                h, y = gs[j], ed[ks[j]]
                if x["forma"] == y["forma"] == "a":
                    s = g.intersection(h).area()
                    if s > .5:
                        ap("sobreposta", f"Sobreposta a {self._rot(ks[j])} em {s:.0f} m²", k)
                elif x["forma"] != y["forma"] and g.intersects(h) or x["forma"] == y["forma"] and g.distance(h) < self.par["repetida_m"]["valor"]:
                    ap("repetida", f"Repetida com {self._rot(ks[j])}: ponto e polígono, ou dois pontos, do mesmo prédio", k)
            for campo, texto, grau in self._erros_de_atributo(cam, x["at"]):
                ap("incomum" if grau == "incomum" else "atributo", texto, k, codigo=campo)
            if x["at"].get("tipo") and not x["de"].get("tipo") and x["origem"] != "banco":
                ap("fonte", "Tipo sem fonte", k)
        for k in self._abertas():
            out.append(("proposta", "Proposta por decidir", f"Q{k}", self.est["prop"][k]["pts"][0]))
        for k, x in self.est["fontes"].items():
            if x["sit"] is None:
                out.append(("fonte", f"Fonte por resolver: {x['nome'] or self._nome_tipo(x['classe'], x['tipo'])}", f"F{k}", x["p"]))
        return out

    def justificar(self, id, tipo, motivo):
        """Registra por que um apontamento não é erro. tipo é o do apontamento (angulo, sobre, minimo...); em 'incomum', o nome do atributo."""
        ns, ruim = self._pega(id)
        if ruim or not motivo:
            return ruim or dict(erro="Diga o motivo.")
        if tipo in ("dentro", "atributo", "proposta"):
            return dict(erro="Este apontamento se corrige, não se justifica.")
        self._antes()
        self.est["justificados"] += [dict(id=k, tipo=tipo, motivo=motivo) for k in ns]
        self._guardar("justificar", id=id, tipo=tipo, motivo=motivo)
        return dict(justificados=len(self.est["justificados"]))

    def validar(self, camada=True):
        """Regra de dentro e fora, mínimos, cantos, sobreposição, repetição, atributos, propostas e fontes por decidir."""
        e = self._apontamentos()
        if camada:
            self._memoria("Edificação: apontamentos", "Point", self.est["crs"], ["tipo", "descricao", "id"], [(ponto(q), [t, d, k]) for t, d, k, q in e], "#ff0000", 2.5)
        s = collections.Counter(t for t, _, _, _ in e)
        return dict(erros=sum(v for t, v in s.items() if t != "incomum"), incomuns=s["incomum"], resumo=dict(s),
                    exemplos=[dict(tipo=t, descricao=d, id=k, centro=r1(q)) for t, d, k, q in sorted(e, key=lambda x: x[0] == "incomum")][:40])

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
        """Põe pontos e polígonos em constr_edificacao e constr_deposito. Deixa em edição, para o operador conferir e salvar.

        Regravar só mexe no que mudou. Feição que já estava no banco e você não tocou fica como estava, com todos os atributos.
        """
        if not self.est["destino"]:
            return dict(erro="Diga o banco em definir(banco=...) ou use criar_banco().")
        v, s = self.validar(), self.situacao()
        pend = {k: x for k, x in dict(erros=v["erros"], janelas_por_ver=s["janelas_por_ver"], fonte_oficial_nao_consultada=not self.est.get("sem_oficial") and not any(self._origem(f) in ("operador", "oficial", "carta") for f in self.est["fontes_lidas"])).items() if x}
        pend, rev = self._divide(pend)
        if pend and not mesmo_com_pendencias:
            return dict(erro="Há pendências; resolva ou chame com mesmo_com_pendencias=True e diga por quê.", pendencias=pend, para_o_revisor=rev, exemplos=v["exemplos"][:8])
        por = collections.defaultdict(list)
        for k, x in self.est["ed"].items():
            por[CAMADAS[x["classe"], x["forma"]]].append(x)
        falta = [n for n in por if n not in self.est["destino"]]
        if falta:
            return dict(erro=f"O banco não tem {', '.join(falta)}.")
        cont, sai = collections.Counter(), collections.defaultdict(list)
        for db in self.est["apaga"]:
            sai[db["cam"]].append(db)
        for x in self.est["ed"].values():  # mudou de ponto para polígono, ou de classe: sai de uma camada e entra em outra
            if x["db"] and x["db"]["cam"] != CAMADAS[x["classe"], x["forma"]]:
                sai[x["db"]["cam"]].append(x["db"])
                x["db"] = None
        for n in set(por) | set(sai):
            c = self._camada(self.est["destino"][n])
            if not c.isEditable() and not c.startEditing():
                return dict(erro=f"A camada {n} não aceita edição.")
            c.beginEditCommand("Agente de edificação")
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
        for x in self.est["ed"].values():
            x["mudou"] = False
        self.est["apaga"] = []
        if any(k != "sem mudança" for k in cont):
            self.est["final"] = None
        self._poe_duvidas()
        if salvar:
            for n in set(por) | set(sai):
                c = self._camada(self.est["destino"][n])
                if c.isEditable() and not c.commitChanges():
                    return dict(erro=f"Falha ao salvar {n}.", detalhe=c.commitErrors())
        self._guardar("gravar", feicoes={n: len(l) for n, l in por.items()}, salvo=salvar, pendencias=pend)
        return dict(feicoes={n: len(l) for n, l in sorted(por.items())}, o_que_mudou=dict(cont), salvo=salvar, pendencias=pend, para_o_revisor=rev, conferencia=self.conferir(), relatorio=self._conta_ao_revisor(self.relatorio()["arquivo"]), **({} if self.est.get("final") else dict(falta="conferencia_final(): sem ela o trabalho não está pronto")))

    def conferir(self, dsgtools=False):
        """Relê o banco e compara com o trabalho: quantidade, genérica dentro da área edificada, mínimos e atributos. dsgtools=True roda os algoritmos oficiais, se o complemento estiver instalado."""
        r, tot, ruins = {}, 0, collections.Counter()
        for n, i in self.est["destino"].items():
            l = [x for x in self._le(n, self._camada(i)) if x["g"] is not None and self._dentro((lambda p: (p.x(), p.y()))(x["g"].centroid().asPoint()))]
            r[n] = len(l)
            tot += len(l)
            for x in l:
                ruins["generica_dentro"] += bool(self._na_edificada(x["g"]) and self._regra_dentro(x["classe"], x["at"].get("tipo") or 0))
                ruins["poligono_menor_que_o_minimo"] += x["forma"] == "a" and x["g"].area() < self.minimo("area_min_mm2") * .98
                ruins["atributo_errado"] += any(g == "erro" for _, _, g in self._erros_de_atributo(n, x["at"]))
        out = dict(no_banco=r, no_trabalho=len(self.est["ed"]), **ruins)
        out["ok"] = tot == len(self.est["ed"]) and not any(ruins.values())
        if dsgtools:
            try:
                out["dsgtools"] = self._dsgtools()
            except Exception as x:  # o algoritmo oficial para na primeira geometria inválida
                out["dsgtools"] = f"O DSGTools parou: {str(x).strip().splitlines()[-1][:300]}"
        return out

    @staticmethod
    def _no_lado(c, marca):
        """O vértice apontado está no meio de um lado reto?"""
        g = min((f.geometry() for f in c.getFeatures(QgsFeatureRequest().setFilterRect(marca.boundingBox().buffered(1e-7)))), key=lambda h: h.distance(marca), default=None)
        if g is None:
            return False
        q = marca.vertexAt(0)
        i = lugar(g, QgsPointXY(q))[3]
        a, b = g.adjacentVertices(i)
        if a < 0 or b < 0:
            return False
        a, v, b = g.vertexAt(a), g.vertexAt(i), g.vertexAt(b)
        giro = math.degrees(math.atan2(b.y() - v.y(), b.x() - v.x()) - math.atan2(v.y() - a.y(), v.x() - a.x()))
        return abs((giro + 180) % 360 - 180) < 1

    def _dsgtools(self):
        from qgis.core import QgsApplication
        if not QgsApplication.processingRegistry().algorithmById("dsgtools:identifywrongbuildinganglesalgorithm"):
            return "O DSGTools não está instalado ou ativo neste QGIS."
        import processing
        out = {}
        for n, i in self.est["destino"].items():
            c = self._camada(i)
            if not c.featureCount():
                continue
            d = dict(INPUT=c, SELECTED=False, FLAGS="memory:")
            if n == "constr_edificacao_a":
                l = [f.geometry() for f in processing.run("dsgtools:identifywrongbuildinganglesalgorithm", dict(d, TOLERANCE=self.par["angulo_tolerancia_graus"]["valor"], IGNORE_CIRCLES=True))["FLAGS"].getFeatures()]
                no_lado = sum(self._no_lado(c, g) for g in l)  # vértice compartilhado no meio de um lado reto: 180 graus, que a rotina também aponta
                out.update(angulos_de_construcao_incorretos=len(l) - no_lado, vertices_compartilhados_no_meio_do_lado=no_lado)
            out.setdefault("geometrias_repetidas", 0)
            out["geometrias_repetidas"] += processing.run("dsgtools:identifyduplicatedgeometries", d)["FLAGS"].featureCount()
            if n.endswith("_a"):
                out.setdefault("geometrias_invalidas", 0)
                out["geometrias_invalidas"] += processing.run("dsgtools:identifyandfixinvalidgeometries", dict(d, IGNORE_CLOSED=False, TYPE=False))["FLAGS"].featureCount()
        return out

    # ============================================================= corretor
    def carregar_do_destino(self):
        """Modo corretor: traz do banco as edificações e os depósitos da área, para corrigir com as mesmas ferramentas. O que você não tocar não muda no banco."""
        self.est["so_flags"] = True
        if (s := self._sem_edificada()):
            return s
        self._antes()
        self.est.update(ed={}, prox=1, prop={}, apaga=[], justificados=[], fora=[])
        varias, vistos, repetidos = [], set(), []
        for n, i in self.est["destino"].items():
            for x in self._le(n, self._camada(i)):
                if x["g"] is None:
                    self.est["apaga"].append(dict(cam=n, uid="", fid=x["fid"]))
                    continue
                k = str(self.est["prox"])
                self.est["prox"] += 1
                self.est["ed"][k] = dict(classe=x["classe"], forma=x["forma"], pts=x["pts"], m2=round(x["g"].area()) if x["forma"] == "a" else None, dentro=self._na_edificada(x["g"]), at=x["at"], de={}, origem="banco", uid=x["uid"] or str(uuid.uuid4()),
                                         db=dict(cam=n, uid=x["uid"], fid=x["fid"]), mudou=False, geom_igual=True)
                if x["partes"] > 1 or x["furos"]:
                    varias.append(self._rot(k))
                if x["uid"] and x["uid"] in vistos:  # cópia de outra feição: ganha id próprio ao gravar
                    self.est["ed"][k].update(uid=str(uuid.uuid4()), id_novo=True, mudou=True)
                    repetidos.append(self._rot(k))
                vistos.add(x["uid"])
        self._guardar("carregar_do_destino", feicoes=len(self.est["ed"]))
        return dict(self.situacao(), **(dict(com_partes_ou_furos=varias) if varias else {}), **(dict(id_repetido_recebe_novo=repetidos) if repetidos else {}))

    def flags(self):
        """Modo corretor: apontamentos do revisor ainda abertos, com a posição para ver() e a edificação mais próxima."""
        out = []
        gs = {k: self._g(x) for k, x in self.est["ed"].items()}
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
                    out.append(dict(camada=c.name(), fid=x.id(), descricao=limpo(x["descricao"]), observacao=limpo(x["observacao"]), centro=r1((q.x(), q.y())), perto=[f"{self._rot(k)} a {dec(m)} m" for m, k in d if m < 60]))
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
        for x in self.est["ed"].values():
            por[CAMADAS[x["classe"], x["forma"]]].append(x)
        for n in CAMADAS.values():
            for a in self._atributos(n) if por[n] else []:
                k, l = a["nome"], por[n]
                v = [x for x in l if x["at"].get(k) is not None]
                val = collections.Counter(a["valores"].get(str(x["at"][k]), str(x["at"][k])) if a.get("valores") else str(x["at"][k]) for x in v)
                fon = collections.Counter(x["de"].get(k) or ("banco" if x["origem"] == "banco" else "imagem" if k == "tipo" else "valor inicial") for x in v)
                mais = val.most_common(8)
                out.append(dict(camada=n, atributo=k, preenchidas=len(v), vazias=len(l) - len(v), valores=(", ".join(f"{x} ({q})" for x, q in mais) + (f" e mais {len(val) - 8}" if len(val) > 8 else "")) or "-", fontes=", ".join(f"{x}: {q}" for x, q in fon.most_common()) or "-"))
        return out

    def ficha(self):
        """As edificações com tipo ou nome, uma a uma: é a tabela para mostrar ao operador."""
        return [dict(id=self._rot(k), camada=CAMADAS[x["classe"], x["forma"]], tipo=f'{x["at"]["tipo"]} {self._nome_tipo(x["classe"], x["at"]["tipo"])}', nome=x["at"].get("nome"), endereco=x["at"].get("endereco"), dentro_da_area_edificada=x["dentro"], fonte=x["de"].get("tipo"), centro=r1(x["pts"][0]))
                for k, x in self.est["ed"].items() if x["at"].get("tipo") or x["at"].get("nome")]

    def resumo(self):
        """Medidas para o relato."""
        e, a, u = list(self.est["ed"].values()), self._area(), self._edificada()
        km2, d = a.area() / 1e6, (a.intersection(u).area() / 1e6 if not u.isEmpty() else 0.0)
        h = [datetime.datetime.fromisoformat(x["hora"]) for x in self.est["registro"] if x.get("hora")]
        pausa = sum((b - c).total_seconds() for c, b in zip(h, h[1:]) if (b - c).total_seconds() > 900)
        tempo = (h[-1] - h[0]).total_seconds() - pausa if len(h) > 1 else 0
        ps = [x["sit"] for x in self.est["prop"].values()]
        return dict(area_km2=round(km2, 2), edificada_km2=round(d, 2), fora_km2=round(km2 - d, 2), total=len(e), fora=sum(not x["dentro"] for x in e), dentro=sum(x["dentro"] for x in e),
                    pontos=sum(x["forma"] == "p" for x in e), poligonos=sum(x["forma"] == "a" for x in e), com_tipo=sum(bool(x["at"].get("tipo")) for x in e), com_nome=sum(bool(x["at"].get("nome")) for x in e), depositos=sum(x["classe"] == "D" for x in e),
                    origem=dict(collections.Counter(x["origem"] for x in e)), propostas=len(ps), propostas_aceitas=sum(bool(p) and p[0] == "E" for p in ps),
                    recusadas=dict(collections.Counter(p.split(": ", 1)[1] for p in ps if p and p[0] == "r").most_common()), minutos=round(tempo / 60, 1), minutos_por_km2=round(tempo / 60 / km2, 1) if km2 else None)

    def relatorio(self):
        """relatorio.md na pasta de trabalho."""
        v, r, s = self.validar(False), self.resumo(), self.situacao()
        p = s["prerequisitos"]
        t = ["# Relatório da extração de edificação", "", f'Modelo: {s["modelo"]}. Escala: 1:{self.escala:,}'.replace(",", ".") + f'. Sistema de trabalho: {self.est["crs"]}. Janelas conferidas: {s["janelas"] - s["janelas_por_ver"]} de {s["janelas"]}.', "",
             "## Área e pré-requisitos", "", f'- Área: {dec(r["area_km2"], 2)} km², dos quais {dec(r["edificada_km2"], 2)} km² de área edificada e {dec(r["fora_km2"], 2)} km² fora dela.',
             "- Área edificada: " + (f'{", ".join(p["area_edificada"])}, {p["poligonos_na_area"]} polígono(s) na área.' if p["area_edificada"] else f'não consultada. Motivo: {self.est["sem_area_edificada"]}.'),
             "- Camadas anteriores no fluxo que não estavam abertas: " + (", ".join(p["faltam"]) or "nenhuma") + ".", "- Fontes de nome e tipo: " + (", ".join(f'{f} ({ORIGEM.get(self._origem(f), "?")})' for f in self.est["fontes_lidas"]) or "nenhuma") + ".",
             *([f'- Sem dado oficial nem carta antiga: {self.est["sem_oficial"]}.'] if self.est.get("sem_oficial") else []),
             *([f'- **Imagem de teste ({self.est["imagem_de_teste"]}): resultado só para teste ou exemplo, não serve para produção.**'] if self.est.get("imagem_de_teste") else []), "",
             "## Resultado", "", "| | Fora da área edificada | Dentro | Total |", "|---|---|---|---|"]
        e = self.est["ed"].values()
        for nome, cond in (("Edificação, ponto", ("E", "p")), ("Edificação, polígono", ("E", "a")), ("Depósito, ponto", ("D", "p")), ("Depósito, polígono", ("D", "a"))):
            l = [x["dentro"] for x in e if (x["classe"], x["forma"]) == cond]
            t.append(f"| {nome} | {len(l) - sum(l)} | {sum(l)} | {len(l)} |")
        t += ["", f'- Com tipo: {r["com_tipo"]}. Com nome: {r["com_nome"]}. Genéricas: {r["total"] - r["com_tipo"]}.', f'- Tempo do primeiro ao último passo, sem pausas de mais de 15 minutos: {dec(r["minutos"])} min para {dec(r["area_km2"], 2)} km² ({dec(r["minutos_por_km2"] or 0)} min por km²).',
              f'- Propostas do programa: {r["propostas"]}; aceitas: {r["propostas_aceitas"]}. Origem do que entrou: ' + ", ".join(f"{k} {n}" for k, n in r["origem"].items()) + ".",
              "", "## Edificações com tipo ou nome", "", "| Id | Camada | Tipo | Nome | Endereço | Onde | Fonte |", "|---|---|---|---|---|---|---|"]
        t += [f'| {x["id"]} | {x["camada"]} | {x["tipo"]} | {x["nome"] or "-"} | {x["endereco"] or "-"} | {"dentro" if x["dentro_da_area_edificada"] else "fora"} | {x["fonte"] or "-"} |' for x in self.ficha()]
        fr = [(self._rot(k), x) for k, x in self.est["ed"].items() if any(self._origem(f) == "nao_oficial" for f in x["de"].values() if f)]
        if fr:
            t += ["", "### Só com fonte não oficial: confirmar", "", "| Id | Atributos | Fonte | O que a imagem mostra |", "|---|---|---|---|"]
            for i, x in fr:
                a = [n for n, f in x["de"].items() if f and self._origem(f) == "nao_oficial"]
                t.append(f'| {i} | {", ".join(a)} | {x["de"][a[0]]} | {x.get("apoio") or "-"} |')
        t += ["", "## Atributos", "", "| Camada | Atributo | Preenchidas | Vazias | Valores | De onde veio |", "|---|---|---|---|---|---|"]
        t += [f'| {x["camada"]} | {x["atributo"]} | {x["preenchidas"]} | {x["vazias"]} | {x["valores"]} | {x["fontes"]} |' for x in self.tabela_atributos()]
        t += ["", "## O que ficou de fora", "", "- Dentro da área edificada, as edificações sem identificação: já são representadas pela mancha."]
        t += [f"- {n} proposta(s) recusada(s): {m}." for m, n in r["recusadas"].items()] + [f'- Excluída em {x["p"]}: {x["motivo"]}.' for x in self.est["fora"]]
        t += [f'- Fonte F{k}, {x["nome"] or x["texto"]}: {x["sit"]}.' for k, x in self.est["fontes"].items() if x["sit"] and x["sit"].startswith("descartada")]
        t += ["", "## Visto e deixado para outra subfase", ""] + ([f'- {x["classe"]} em {x["p"]}: {x["descricao"]}' for x in self.est["anotacoes"]] or ["Nada anotado."])
        t += ["", "## Validação", "", f'Erros: {v["erros"]}. A confirmar: {v["incomuns"]}.', ""] + [f'- {x["tipo"]}: {x["descricao"]} ({x["id"]}, {x["centro"]})' for x in v["exemplos"]]
        t += [f'- Justificado, {x["id"]}, {x["tipo"]}: {x["motivo"]}' for x in self.est["justificados"]]
        f = self.est.get("final")
        t += ["", "## Conferência final com o DSGTools", ""]
        if not f or not f["feita"]:
            t.append("**Não foi feita" + (": o DSGTools não está instalado ou ativo." if f else ".") + "** Sem ela o trabalho não está pronto.")
        else:
            t += [f'{f["feicoes"]} feições da área de trabalho.', "", "| Rotina | Antes | Corrigido | Depois |", "|---|---|---|---|",
                  f'| Geometrias inválidas | {f["antes"]["geometrias_invalidas"]} | {f["geometrias_consertadas"]} | {f["depois"]["geometrias_invalidas"]} |',
                  f'| Vértices não compartilhados | {f["antes"]["vertices_nao_compartilhados"]} | {f["vertices_postos"]} | {"não conferido" if f["depois"]["vertices_nao_compartilhados"] is None else f["depois"]["vertices_nao_compartilhados"]} |', ""]
            t += [f'- Falta corrigir: {x["id"]}, {x["problema"]}.' for x in f["resta"]]
            if f["falsos_alarmes"]:
                t.append(f'- Alarme falso: a rotina de geometria inválida ainda aponta {len(f["falsos_alarmes"])} feição(ões) que está(ão) certa(s). O validador do QGIS perde precisão em graus quando há dois vértices no mesmo lado; em metros, ele e o GEOS aceitam. São: {", ".join(f["falsos_alarmes"])}.')
            t += [f"- Vértices postos em {n}, de outra subfase, sem mudar a forma: {q}. A camada ficou em edição." for n, q in f["postos_em_outra_subfase"].items()]
            t += [f"- Faltam {q} vértice(s) em {n}, que é de outra subfase e não foi alterada." for n, q in f["falta_em_outra_subfase"].items()]
        t += ["", "## Observações das janelas", ""] + ([f"- {k}: {x}" for k, x in self.est["vistas"].items() if x != "conferida"] or ["Nenhuma."])
        t += ["", "## Passos", ""] + [f'- {x.get("hora", "")} {x["acao"]}: ' + ", ".join(f"{k}={str(z)[:120]}" for k, z in x.items() if k not in ("hora", "acao")) for x in self.est["registro"]]
        with open(self._arq("relatorio.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(t) + "\n")
        return dict(arquivo=self._arq("relatorio.md"), erros=v["erros"])

    def _mostra(self):
        """Espelho do trabalho, para o operador acompanhar na tela."""
        if not self.est["crs"]:
            return
        for f, tipo, cor, tam in (("p", "Point", "#30ff60", 2.0), ("a", "Polygon", "#30ff60", 0.4)):
            self._memoria(f"Edificação: {'pontos' if f == 'p' else 'polígonos'} em trabalho", tipo, self.est["crs"], ["id", "tipo", "nome"],
                          [(self._g(x), [self._rot(k), self._nome_tipo(x["classe"], x["at"].get("tipo")), x["at"].get("nome")]) for k, x in self.est["ed"].items() if x["forma"] == f], cor, tam)
