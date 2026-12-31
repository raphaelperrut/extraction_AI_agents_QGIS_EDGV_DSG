# -*- coding: utf-8 -*-
"""Operações que o agente chama no QGIS. Toda função devolve um dicionário curto."""
import collections
import json
import math
import os
import re
import uuid

import numpy as np
from qgis.core import (
    QgsCoordinateReferenceSystem, QgsEditorWidgetSetup, QgsExpression, QgsExpressionContext, QgsExpressionContextUtils, QgsFeature,
    QgsFeatureRequest, QgsField, QgsFields, QgsGeometry, QgsPoint, QgsPointXY, QgsProject, QgsRectangle, QgsSpatialIndex, QgsVectorFileWriter, QgsVectorLayer, QgsWkbTypes, NULL)
from qgis.PyQt.QtCore import QMetaType
from qgis.PyQt.QtGui import QColor, QFont, QImage, QPainter

from . import faces as G
from . import imagem as V
from .base import GEO, caixa_texto, imagem_de, leia, limpo, matriz
from .comum import ESTRUTURA, NOMES, TIPO, TSI, Comum, cor_tipo, dec, r1
from .faces import comprimento, contorno, dentro, linha, partes_area, partes_linha, poligono, ponto, ponto_em, recorta, vertices
from .contrato import Contrato

SIM, NAO = 1, 2
DELIM, CENTRO, POLIG = "delimitador_vegetacao_l", "centroide_vegetacao_p", "cobter_vegetacao_a"
SEM_INUNDACAO = (301, 150, 201)  # a regra oficial não aceita sujeito_inundacao Sim nesses tipos
BREJO = "Brejo/pântano"           # origem escrita em observacao no terreno sujeito a inundação
GR = 10.0                        # metros por célula da grade de regiões


class Vegetacao(Contrato, Comum):
    """Uma tarefa: uma área, uma imagem e um banco. O estado fica na pasta de trabalho.

    Região é um pedaço da imagem de aspecto parecido (R1, R2...); serve para dizer o tipo e tirar dali o delimitador.
    Face é cada pedaço do terreno fechado por via, ferrovia, hidrografia, área edificada, delimitador ou moldura; cada face recebe um centroide, com um tipo só.
    """
    GUARDA = ("delim",)

    def _onde(self, k):
        if isinstance(k, int) or str(k).isdigit():
            f = self._faces().get(int(k))
            return f and dentro(f["g"])
        if str(k)[:1] in "Tt":
            t = next((x for x in self._tsi() if str(k)[1:] in map(str, x["t"])), None)
            return t and dentro(t["g"])
        return super()._onde(k)

    def __init__(self, pasta, escala=None):
        self.pasta = os.path.abspath(pasta)
        os.makedirs(self.pasta, exist_ok=True)
        self.par, self.modelos = leia("parametros.json"), leia("modelo_vegetacao.json")
        self.escala = escala or self.par["escala_padrao"]
        self.est = dict(area=None, crs=None, imagem=None, destino={}, modelo="2.0", bioma=None, limiares={}, vistas={}, registro=[], regioes={}, prox_regiao=1, delim={}, prox=1, decisoes=[], faces={},
                        prox_face=1, excluidos=[], justificados=[], gravadas={}, exclui_ids={}, camadas_limite=None, tsi={}, prox_tsi=1)
        if os.path.exists(self._arq("estado.json")):
            with open(self._arq("estado.json"), encoding="utf-8") as f:
                self.est.update(json.load(f))
            self.escala = escala or self.est.get("escala", self.escala)
        self._lim = self._fa = self._ts = None

    # ============================================================== estado
    TRABALHO = ("delim", "prox", "decisoes", "faces", "prox_face", "excluidos", "justificados", "regioes", "prox_regiao", "tsi", "prox_tsi")

    def _guardar(self, acao=None, **dados):
        if acao:
            self._registra(acao, dados)
        self._fa = self._ts = None
        self._grava_estado()
        self._mostra()
    def _antes(self):
        """Guarda o trabalho para desfazer(). Chame antes de mudar."""
        d = self._arq("desfazer")
        os.makedirs(d, exist_ok=True)
        fila = sorted(x for x in os.listdir(d) if x.endswith(".json"))
        for v in fila[:-14]:
            for x in (v, v[:-5] + ".npy"):
                if os.path.exists(os.path.join(d, x)):
                    os.remove(os.path.join(d, x))
        n = f"{int(fila[-1][:6]) + 1 if fila else 1:06d}"
        with open(os.path.join(d, n + ".json"), "w", encoding="utf-8") as f:
            json.dump({k: self.est[k] for k in self.TRABALHO}, f, ensure_ascii=False)
        if os.path.exists(self._arq("regioes.npy")):
            np.save(os.path.join(d, n + ".npy"), np.load(self._arq("regioes.npy")))

    def desfazer(self):
        """Volta um passo."""
        d = self._arq("desfazer")
        fila = sorted(x for x in os.listdir(d) if x.endswith(".json")) if os.path.isdir(d) else []
        if not fila:
            return dict(erro="Nada para desfazer.")
        a = os.path.join(d, fila[-1])
        with open(a, encoding="utf-8") as f:
            self.est.update(json.load(f))
        os.remove(a)
        if os.path.exists(a[:-5] + ".npy"):
            os.replace(a[:-5] + ".npy", self._arq("regioes.npy"))
        self._guardar("desfazer")
        return dict(regioes=len(self.est["regioes"]), delimitadores=len(self.est["delim"]), decisoes=len(self.est["decisoes"]), restam=len(fila) - 1)

    @property
    def modelo(self):
        return self.modelos[self.est["modelo"]]

    @property
    def _dominio(self):
        return self.modelo["camadas"][CENTRO]["atributos"][0]["valores"]

    def tipos(self):
        """Tipos de vegetação e de terreno exposto da modelagem em uso, com a definição da EDGV Topo."""
        return {int(k): f"{n}. {self.modelos['descricao_tipos'].get(k, '')}" for k, n in self._dominio.items()}

    # ============================================================= preparo
    def criar_banco(self, caminho, modelo="2.0"):
        """Cria um GeoPackage de teste com as camadas da subfase, moldura e revisão, na EDGV Topo, e carrega no projeto."""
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
            if d and d["atributos"]:
                for a in d["atributos"]:
                    if a.get("valores"):
                        c.setEditorWidgetSetup(c.fields().indexOf(a["nome"]), QgsEditorWidgetSetup("ValueMap", {"map": [{f"{n} ({k})": k} for k, n in a["valores"].items()]}))
                c.saveStyleToDatabase("dominios", "Nomes dos domínios da EDGV Topo na tabela", True, "")
            QgsProject.instance().addMapLayer(c)
            if d:
                self.est["destino"][nome] = c.id()
        self._guardar("criar_banco", caminho=caminho, modelo=f'{m["modelo"]} {m["versao"]}')
        return dict(caminho=caminho, modelo=f'{m["modelo"]} {m["versao"]}', camadas=[p[0] for p in planos])
    @staticmethod
    def _fonte(c):
        if c.providerType() == "ogr":
            return c.source().split("|")[0]
        return re.sub(r"\s*(table|key|estimatedmetadata|srid|type|checkPrimaryKeyUnicity|sql)=.*", "", c.source())
    def definir(self, imagem=None, area=None, banco=None, linhas=None, bioma=None, teste=False):
        """Diz com que imagem, área, banco, linhas e bioma trabalhar.

        imagem: nome ou id da ortoimagem local ou do WMS abertos no QGIS; teste=True aceita mosaico da internet, só para experimentar. area: [xmin, ymin, xmax, ymax] em graus, camada de moldura (usa a seleção) ou "tela".
        banco: camada delimitador_vegetacao_l do banco de destino; o centroide e o polígono são achados pelo nome.
        linhas: nomes das camadas que fecham os polígonos, se não forem as da EDGV Topo já abertas no projeto. Exemplo: {"R": ["minhas_vias"]}.
        bioma: cerrado, mata_atlantica, caatinga, amazonia, pampa ou pantanal. Só muda a sugestão de tipo para a vegetação aberta.
        """
        if imagem and (e := self._usa_imagem(imagem, teste or self.est.get("teste"))):
            return e
        if bioma is not None:
            if bioma not in self.par["biomas"]["valor"]:
                return dict(erro="Bioma desconhecido.", biomas=list(self.par["biomas"]["valor"]))
            self.est["bioma"] = bioma
        if area is not None:
            velha = self.est["area"]
            if not self._le_area(area):
                return dict(erro="Área vazia.")
            if velha and velha != self.est["area"] and (self.est["regioes"] or self.est["delim"]):
                self.est["area"] = velha
                self._a = None
                return dict(erro="Esta pasta já tem trabalho de outra área: use outra pasta.")
        velhas = self.est["camadas_limite"]
        if linhas is not None:
            self.est["camadas_limite"] = linhas
        if (cur := self._curvas_no_limite()):
            self.est["camadas_limite"] = velhas
            return dict(erro=f"Curva de nível não fecha polígono: {', '.join(cur)}. É relevo, não é linha no terreno. Tire-a de linhas; onde só ela passa, desenhe o delimitador.")
        if (osm := self._limites_de_osm()):
            self.est["camadas_limite"] = velhas
            return dict(erro=f"Geometria não oficial não fecha polígono: {', '.join(osm)}. O OSM e parecidos só servem de consulta. Use as vias, a hidrografia e a área edificada extraídas pela imagem.")
        if banco:
            ref = self._camada(banco)
            dest = {n: next((c.id() for c in QgsProject.instance().mapLayersByName(n) if self._fonte(c) == self._fonte(ref)), None) for n in self.modelos["2.0"]["camadas"]}
            for n in [n for n, i in dest.items() if not i and ref.providerType() == "ogr"]:  # as outras do mesmo arquivo entram sozinhas
                c = QgsVectorLayer(f"{self._fonte(ref)}|layername={n}", n, "ogr")
                if c.isValid():
                    QgsProject.instance().addMapLayer(c)
                    dest[n] = c.id()
            dest = {n: i for n, i in dest.items() if i}
            falta = {DELIM, CENTRO} - set(dest)
            if falta:
                return dict(erro=f"Abra no projeto, do mesmo banco: {', '.join(sorted(falta))}.")
            self.est.update(destino=dest, modelo="2.0" if "geocodigo" in self._camada(dest[CENTRO]).fields().names() else "1.4")
        self._lim = None
        self._guardar("definir", imagem=imagem, banco=banco, bioma=bioma)
        return self.situacao()

    def situacao(self):
        """Onde a tarefa está e o que falta."""
        r = self.est["regioes"]
        d = dict(modelo=f'{self.modelo["modelo"]} {self.modelo["versao"]}', escala=self.escala, sistema=self.est["crs"], imagem=self.est["imagem"], bioma=self.est["bioma"], camadas_destino=len(self.est["destino"]),
                 regioes=len(r), regioes_sem_tipo=sum(x["tipo"] is None for x in r.values()), delimitadores=len(self.est["delim"]),
                 km_delimitador=round(sum(comprimento(x["pts"]) for x in self.est["delim"].values()) / 1000, 2))
        if self.est["area"]:
            j, f = self.janelas(), self._faces()
            d.update(faces=sum(x["v"] != "mascara" for x in f.values()), por_decidir=sum(x["v"] is None for x in f.values()), agua_edificada_ou_sem_dados=sum(x["v"] == "mascara" for x in f.values()),
                     janelas=j["total"], janelas_por_ver=j["por_ver"], terrenos_sujeitos_a_inundacao=len(self._tsi()))
            if self.est["destino"] and TSI not in self.est["destino"] and self._tsi():
                d["aviso_tsi"] = f"O banco não tem a camada {TSI}: o terreno sujeito a inundação não será gravado."
            if not (self.est["bioma"] or r):
                d["aviso"] = "Informe o bioma em definir(bioma=...): a imagem não diz se a vegetação aberta é cerrado, caatinga ou capoeira."
        return d

    # ======================================================== linhas e faces
    def linhas(self):
        """O que há para fechar os polígonos: camadas usadas, quilômetros e pontas soltas que ficam perto de outra linha."""
        l = self._limites()
        km = collections.Counter()
        for letra, p in l:
            km[NOMES[letra]] += comprimento(p) / 1000
        falta = [n for x in "RFHA" for n in self.par["linhas"][x][:1] if not self._camadas_de(x)]
        return dict(camadas=sorted({c.name() for x in "RFHAO" for c in self._camadas_de(x)}), km={k: round(v, 2) for k, v in km.items()}, mascaras=len(self._masc), camadas_de_mascara=[c.name() for c, _ in self._mascaras_abertas()],
                    camadas_que_faltam=falta, quase_ligadas=self._quase()[:20],
                    curvas_de_nivel_ignoradas=sorted({c.name() for c in QgsProject.instance().mapLayers().values() if isinstance(c, QgsVectorLayer) and self._curva(c)}),
                    aviso="Sem estas camadas a vegetação invade o que é delas, ou ganha delimitador onde já há limite. Extraia-as antes, ou confirme que não existem na área." if falta else None)

    def fechar_linhas(self, ate=5.0):
        """Encosta na linha vizinha a ponta de via, ferrovia ou rio que para a menos de `ate` metros dela. Muda as camadas dessas subfases (ficam em edição): só com a concordância do operador."""
        quase = [(q["p"], q["falta_m"]) for q in self._quase(True) if q["falta_m"] <= ate]
        feitas, camadas = [], [c for x in "RFHAO" for c in self._camadas_de(x)]
        for p, falta in quase:
            r, dono, alvo = QgsRectangle(p[0] - ate - 1, p[1] - ate - 1, p[0] + ate + 1, p[1] + ate + 1), None, None
            for c in camadas:
                ida, volta = self._tr(self.est["crs"], c.crs()), self._tr(c.crs(), self.est["crs"])
                for f in c.getFeatures(QgsFeatureRequest().setFilterRect(ida.transformBoundingBox(r))):
                    g = f.geometry()
                    n = g.constGet().nCoordinates()
                    ini = [i for i in range(n) if (g.vertexIdFromVertexNr(i)[1].vertex == 0 or i == n - 1 or g.vertexIdFromVertexNr(i + 1)[1].vertex == 0)
                           and math.dist(p, (lambda m: (m.x(), m.y()))(volta.transform(QgsPointXY(g.vertexAt(i))))) < .02]
                    if ini and dono is None:
                        dono = (c, f.id(), ini[0], ida)
                        continue
                    _, na, dep, _ = g.closestSegmentWithContext(ida.transform(QgsPointXY(*p)), 0.0)
                    m = volta.transform(na)
                    d = math.dist(p, (m.x(), m.y()))
                    if d <= ate and (alvo is None or d < alvo[0]):
                        vi = min((g.vertexAt(dep - 1), g.vertexAt(dep)), key=lambda z: z.distance(na.x(), na.y()))
                        w = volta.transform(QgsPointXY(vi))
                        perto = math.dist((w.x(), w.y()), (m.x(), m.y())) < .5
                        alvo = (d, c, f.id(), QgsPointXY(vi) if perto else na, None if perto else dep)
            if dono is None or alvo is None or not all(c.isEditable() or c.startEditing() for c in (dono[0], alvo[1])):
                continue
            _, c2, f2, q, dep = alvo
            c, fid, i, _ = dono
            if dep is not None:
                c2.insertVertex(q.x(), q.y(), f2, dep)
            z = self._tr(c2.crs(), c.crs()).transform(q) if c2.crs() != c.crs() else q
            c.moveVertex(z.x(), z.y(), fid, i)
            feitas.append(dict(camada=c.name(), fid=fid, andou_m=falta, centro=r1(p)))
        self._lim = self._fa = self._ts = None
        self._limites()
        for k, _, _ in self._pontas_soltas():  # a linha andou: a ponta do delimitador que estava nela vai junto
            for i in (0, -1):
                pts = self.est["delim"][str(k).lstrip("L")]["pts"]
                q, nome, d = self._prende(pts[i], k, ate)
                if nome and d > 1e-6:
                    pts[i] = list(q)
        self._fa = self._ts = None
        self._guardar("fechar_linhas", pontas=len(feitas))
        return dict(pontas=len(feitas), feitas=feitas[:30], restam=len(self._quase()))

    def _faces(self):
        """{id: dict(g, v, inund, ...)}. v: código do tipo, None por decidir, 'mascara' água, área edificada ou área sem dados."""
        if self._fa is not None:
            return self._fa
        gs = G.monta([p for _, p in self._limites()] + [x["pts"] for x in self.est["delim"].values()], self._area())
        velhas = {int(k): v for k, v in self.est["faces"].items()}
        ind, ids, usados = G.indice(gs), {}, set()

        def onde(p):
            q = ponto(p)
            return next((i for i in ind.intersects(q.boundingBox()) if gs[i].contains(q)), None)
        for k in sorted(velhas):  # a face guarda o número enquanto contiver o mesmo ponto interior
            i = onde(velhas[k])
            if i is not None and i not in ids:
                ids[i] = k
                usados.add(k)
        out = {}
        for i, g in enumerate(gs):
            if i not in ids:
                ids[i] = self.est["prox_face"]
                self.est["prox_face"] += 1
            out[ids[i]] = dict(g=g, v=None, m2=g.area())
        self.est["faces"] = {k: tuple(dentro(x["g"])) if k not in usados else velhas[k] for k, x in out.items()}
        for x in out.values():
            c = x["g"].pointOnSurface()
            if any(m.contains(c) for m in self._masc):
                x["v"] = "mascara"
        por = collections.defaultdict(list)
        for d in self.est["decisoes"]:
            i = onde(d["p"])
            if i is not None:
                por[ids[i]].append(d)
        for k, l in por.items():
            if out[k]["v"] == "mascara":
                continue
            if len({(d["v"], d.get("inund")) for d in l}) == 1:
                out[k].update(l[-1])
            else:
                out[k]["conflito"] = sorted({d["v"] for d in l if d["v"] is not None})
        self._fa = out
        return out

    def _viz_da_face(self, k):
        """[(id, metros de limite comum)] das faces ao lado, sem água nem área edificada, da mais encostada para a menos."""
        f, b = self._faces(), contorno(self._faces()[k]["g"]).buffer(.05, 2)
        out = [(j, contorno(x["g"]).intersection(b).length()) for j, x in f.items() if j != k and x["v"] != "mascara" and x["g"].boundingBox().buffered(1).intersects(b.boundingBox())]
        return sorted([x for x in out if x[1] > .5], key=lambda x: -x[1])

    def _confere_tipo(self, tipo, inund):
        if str(tipo) not in self._dominio:
            return dict(erro=f"O tipo {tipo} não existe na {self.modelo['modelo']} {self.modelo['versao']}.", tipos=self._dominio)
        if inund not in (None, SIM, NAO):
            return dict(erro="inundacao: 1 (Sim) ou 2 (Não).")
        if inund == SIM and int(tipo) in SEM_INUNDACAO:
            return dict(erro="A regra oficial não aceita sujeito_inundacao Sim em brejo, mangue e arroz de inundação.")

    @staticmethod
    def _numeros(ids, letra="RrLl"):
        """Aceita 4, "4", "R4" ou uma lista deles."""
        return [int(str(i).strip().lstrip(letra)) for i in ([ids] if isinstance(ids, (int, str)) else ids or [])]

    def _decide(self, ids, v, inund=NAO, **extra):
        f = self._faces()
        ruim = [i for i in ids if i not in f or f[i]["v"] == "mascara"]
        if ruim:
            return dict(erro="Face inexistente, ou de água ou área edificada: veja os números em ver().", faces=ruim)
        alvo = [f[i]["g"] for i in ids]
        ind = G.indice(alvo) if alvo else None
        self.est["decisoes"] = [d for d in self.est["decisoes"] if not any(alvo[i].contains(ponto(d["p"])) for i in ind.intersects(ponto(d["p"]).boundingBox()))] if alvo else self.est["decisoes"]
        for g in alvo:
            self.est["decisoes"].append(dict(p=list(dentro(g)), v=v, inund=inund, **extra))
        return dict(faces=len(ids))

    def _pior_fonte(self, fonte, atuais, tipo):
        """Fonte mais fraca não troca o que uma mais forte disse: oficial, depois carta antiga, depois não oficial. A imagem e o operador não entram na fila."""
        n = self.ordem_da_fonte(fonte)
        ruim = [f"{k} ({f})" for k, f, v in atuais if n and v is not None and v != tipo and (self.ordem_da_fonte(f) or 9) < n]
        if ruim:
            return dict(erro=f"{fonte} vem depois da fonte que já decidiu: {', '.join(ruim[:8])}. Dado oficial vale mais que carta antiga, e carta antiga mais que dado não oficial. Se a imagem desmente a fonte, use fonte=\"imagem\" e diga o que se vê.")

    def tipo(self, ids, tipo, motivo, inundacao=None, fonte="imagem"):
        """Diz o tipo de faces inteiras. motivo: o que se vê na imagem, ou o que a fonte diz. inundacao=1 só com fonte."""
        x = self._confere_tipo(tipo, inundacao)
        if x or not motivo:
            return x or dict(erro="Diga o motivo.")
        ids = self._numeros(ids)
        f = self._faces()
        if (e := self._pior_fonte(fonte, [(i, f[i].get("fonte"), f[i]["v"]) for i in ids if i in f], int(tipo))):
            return e
        self._antes()
        r = self._decide(ids, int(tipo), inundacao or NAO, motivo=motivo, fonte=fonte)
        if "erro" not in r:
            self._guardar("tipo", faces=ids, tipo=int(tipo), motivo=motivo)
            r["por_decidir"] = [k for k, x in self._faces().items() if x["v"] is None][:30]
        return r

    def inundacao_da_fonte(self, camada, fonte):
        """Traz para o terreno sujeito a inundação os polígonos de uma camada oficial ou de carta antiga (várzea, mancha de cheia da ANA) e marca sujeito_inundacao Sim nas faces cobertas em mais da metade.

        O contorno da fonte é um começo: confira na imagem em uso e chame conferir_tsi(), ou exclua e desenhe. OSM e outras fontes não oficiais não entram: consulte e desenhe com desenhar_tsi().
        """
        c, gs, area = self._camada(camada), [], self._area()
        if not fonte:
            return dict(erro="Diga a fonte: nome e data.")
        if 3 in (self.ordem_da_fonte(fonte), self._origem_da_camada(c)):
            return dict(erro="Geometria de fonte não oficial (OSM e parecidos) não é copiada. Veja a camada só como referência e desenhe pela imagem com desenhar_tsi().")
        t = self._tr(c.crs(), self.est["crs"])
        for f in c.getFeatures():
            g = QgsGeometry(f.geometry())
            g.transform(t)
            if g.intersects(area):
                gs.append((g if g.isGeosValid() else g.makeValid()).intersection(area))
        self._antes()
        novos, resto = [], self._descobre(gs)
        for g in resto:
            novos.append(self._novo_tsi(partes_area(g)[0], "da fonte", fonte, "fonte"))
        ids, _ = self._alinha_inundacao()
        self._guardar("inundacao_da_fonte", novos=novos, faces=ids, fonte=fonte)
        fora = [k for k, x in self._faces().items() if x["v"] in SEM_INUNDACAO and self._coberta(x["g"])]
        return dict(novos=[f"T{n}" for n in novos], faces_que_passaram_a_sim=ids, ficam_nao_pela_regra_oficial=fora, terrenos=len(self._tsi()),
                    proximo="ver(centro=...) em cada um: o contorno casa com a imagem? conferir_tsi([ids]) ou excluir_tsi() e desenhar_tsi()" if novos else None)

    # ============================================ terreno sujeito a inundação
    def _novo_tsi(self, aneis, motivo, fonte, origem):
        n = self.est["prox_tsi"]
        self.est["prox_tsi"] += 1
        self.est["tsi"][str(n)] = dict(aneis=[[list(q) for q in a] for a in aneis], motivo=motivo, fonte=fonte, origem=origem)
        self._ts = None
        return n

    def _descobre(self, gs, largura=5.0):
        """Partes de gs que o terreno sujeito a inundação de agora ainda não cobre, sem as sobras finas de arredondamento."""
        u = G.une(gs)
        ja = G.une([x["g"] for x in self._tsi(True)])
        if not ja.isEmpty() and not u.isEmpty():
            u = u.difference(ja)
        return [g for p in partes_area(u) if not (g := poligono(p)).buffer(-largura / 2, 4).isEmpty()]

    def _tsi(self, todos=False):
        """[dict(g, m2, fontes, borda, faces, t)], um por área contínua: brejo e pântano, polígonos T e faces com sujeito_inundacao Sim que eles não cobrem.

        Os menores que o mínimo, longe da moldura, só saem com todos=True.
        """
        if self._ts is None:
            fs, pares = self._faces(), []
            for k, x in fs.items():
                if x["v"] in self.par["tsi"]["valor"]["tipos"]:
                    pares.append((x["g"], BREJO if x["v"] == 301 else self._dominio[str(x["v"])], k, None))
            for n, x in self.est["tsi"].items():
                g = poligono(x["aneis"])
                g = (g if g.isGeosValid() else g.makeValid()).intersection(self._area())
                pares += [(poligono(p), f"imagem: {x['motivo']}" if x["fonte"] == "imagem" else x["fonte"], None, n) for p in partes_area(g)]
            u = G.une([p[0] for p in pares])
            for k, x in fs.items():  # Sim dito pelo operador, sem polígono: a face inteira
                if x.get("inund") == SIM and x["v"] not in SEM_INUNDACAO + (None, "mascara") and (u.isEmpty() or x["g"].intersection(u).area() <= self.par["tsi"]["valor"]["cobre"] * x["m2"]):
                    pares.append((x["g"], x.get("fonte_inund") or x.get("fonte") or "operador", k, None))
            self._ts, minimo = [], self.minimo("area_min_mm2")
            for g in self._junta_tsi([p[0] for p in pares]):
                meus = [p for p in pares if p[0].boundingBoxIntersects(g) and p[0].intersection(g).area() > 1]
                b = contorno(g).distance(self._borda_g) < .5
                self._ts.append(dict(g=g, m2=g.area(), borda=b, pequeno=g.area() < minimo and not b, fontes=list(dict.fromkeys(p[1] for p in meus)), faces=[p[2] for p in meus if p[2] is not None], t=[p[3] for p in meus if p[3] is not None]))
        return [x for x in self._ts if todos or not x["pequeno"]]

    def _coberta(self, g):
        return sum(x["g"].intersection(g).area() for x in self._tsi() if x["g"].boundingBoxIntersects(g)) > self.par["tsi"]["valor"]["cobre"] * g.area()

    def _alinha_inundacao(self):
        """sujeito_inundacao acompanha o terreno sujeito a inundação: Sim na face coberta em mais da metade; volta a Não a que tinha virado Sim por isso. Brejo, arroz e mangue ficam Não, pela regra oficial."""
        fs, sim, nao = self._faces(), [], []
        us = [(n, g) for n, x in self.est["tsi"].items() for g in [poligono(x["aneis"])]]
        u = G.une([g if g.isGeosValid() else g.makeValid() for _, g in us])
        for k, x in fs.items():
            if x["v"] in SEM_INUNDACAO + (None, "mascara"):
                continue
            cobre = not u.isEmpty() and x["g"].intersection(u).area() > self.par["tsi"]["valor"]["cobre"] * x["m2"]
            if cobre == (x.get("inund") == SIM) or not cobre and not x.get("pelo_tsi"):
                continue
            fonte = min((self.est["tsi"][n]["fonte"] for n, g in us if g.intersects(x["g"])), key=lambda t: self.ordem_da_fonte(t) or 9, default=None) if cobre else None
            for d in self.est["decisoes"]:
                if x["g"].contains(ponto(d["p"])):
                    d.update(inund=SIM if cobre else NAO, fonte_inund=fonte, pelo_tsi=cobre)
            (sim if cobre else nao).append(k)
        self._fa = self._ts = None
        return sim, nao

    def tsi(self):
        """Terreno sujeito a inundação como vai para o banco. Brejo e pântano entram sozinhos; os T são os da fonte, do banco ou desenhados."""
        l = self._tsi(True)
        return dict(terrenos=[dict(ha=round(x["m2"] / 1e4, 2), origem=x["fontes"], faces=x["faces"], desenhados=[f"T{n}" for n in x["t"]], centro=r1(dentro(x["g"])), toca_a_moldura=x["borda"],
                                   metros_da_agua=round(d) if (d := self._longe_da_agua(x["g"])) else "junto") for x in l if not x["pequeno"]],
                    menores_que_o_minimo=[dict(m2=round(x["m2"]), centro=r1(dentro(x["g"]))) for x in l if x["pequeno"]],
                    desenhados={f"T{n}": dict(fonte=x["fonte"], motivo=x["motivo"], ha=round(poligono(x["aneis"]).area() / 1e4, 2)) for n, x in self.est["tsi"].items()})

    def desenhar_tsi(self, pontos, motivo, fonte="imagem", vista=None):
        """Terreno sujeito a inundação fora de brejo e pântano: várzea, baixada que alaga. pontos: contorno, em pixels da vista ou em metros. Não precisa seguir o limite da vegetação."""
        if not motivo:
            return dict(erro="Diga o motivo: o que mostra que o terreno alaga.")
        p = [self._coord(q, vista) for q in pontos]
        p += [p[0]] if p[0] != p[-1] else []
        g = poligono([p])
        if len(p) < 4 or not g.isGeosValid():
            return dict(erro="O contorno cruza a si mesmo ou tem menos de 3 pontos.")
        if g.intersection(self._area()).area() < 1:
            return dict(erro="Fora da área.")
        self._antes()
        n = self._novo_tsi([p], motivo, fonte, "desenho")
        sim, nao = self._alinha_inundacao()
        self._guardar("desenhar_tsi", id=n, motivo=motivo, fonte=fonte)
        meu = next((x for x in self._tsi(True) if str(n) in x["t"]), None)
        return dict(id=f"T{n}", ha=round(meu["m2"] / 1e4, 2) if meu else 0, unido_a=[f"T{i}" for i in meu["t"] if i != str(n)] + meu["faces"] if meu else [], menor_que_o_minimo=bool(meu and meu["pequeno"]), faces_que_passaram_a_sim=sim, faces_que_voltaram_a_nao=nao)

    def conferir_tsi(self, ids):
        """Diz que o contorno T, vindo de fonte, foi visto e casa com a imagem em uso."""
        ids = [str(i) for i in self._numeros(ids, "Tt")]
        ruim = [f"T{i}" for i in ids if i not in self.est["tsi"]]
        if ruim:
            return dict(erro=f"Não existe: {', '.join(ruim)}.")
        self._antes()
        for i in ids:
            self.est["tsi"][i]["conferido"] = True
        self._guardar("conferir_tsi", ids=ids)
        return dict(conferidos=len(ids))

    def excluir_tsi(self, ids, motivo):
        """Apaga polígonos T. O terreno que vem de brejo ou pântano só sai mudando o tipo da face."""
        ids = [str(i) for i in self._numeros(ids, "Tt")]
        ruim = [i for i in ids if i not in self.est["tsi"]]
        if ruim or not motivo:
            return dict(erro=f"Não existe: {', '.join('T' + i for i in ruim)}." if ruim else "Diga o motivo.", desenhados=[f"T{n}" for n in self.est["tsi"]])
        self._antes()
        for i in ids:
            del self.est["tsi"][i]
        _, nao = self._alinha_inundacao()
        self._guardar("excluir_tsi", ids=ids, motivo=motivo)
        return dict(apagados=len(ids), faces_que_voltaram_a_nao=nao, terrenos=len(self._tsi()))

    def _tsi_do_banco(self):
        """Terreno sujeito a inundação que já está no banco e não é nosso (hidrografia, operador): a parte que brejo e T não cobrem vira T, e o conjunto é regravado unido."""
        if TSI not in self.est["destino"]:
            return [], []
        meus = set(self.est["gravadas"].get(TSI, []))
        exc = self.est["exclui_ids"].setdefault(TSI, [])
        dentro_, fora_ = self._poligonos_do_banco(TSI)
        novos = [(f, i) for f, i in dentro_ if i not in meus and [f, i] not in exc]
        c, ts = self._camada(self.est["destino"][TSI]), []
        t = self._tr(c.crs(), self.est["crs"])
        for f, i in novos:
            q = c.getFeature(f)
            g = QgsGeometry(q.geometry())
            g.transform(t)
            obs = str(limpo(q["observacao"]) or "") if "observacao" in c.fields().names() else ""
            obs = "; ".join(x for x in obs.split("; ") if x and x != BREJO)
            for p in self._descobre([(g if g.isGeosValid() else g.makeValid()).intersection(self._area())]):
                ts.append(self._novo_tsi(partes_area(p)[0], "já estava no banco", obs or "banco", "banco"))
            exc.append([f, i])
        if ts:
            self._alinha_inundacao()
        return ts, fora_

    # ============================================================= regiões
    def _grade(self):
        """Regiões em grade de 10 m; a mesma origem da imagem."""
        return np.load(self._arq("regioes.npy")) if os.path.exists(self._arq("regioes.npy")) else None

    def limiares(self, **novos):
        """Mostra ou muda os limites que separam mata fechada, vegetação aberta, terreno liso e solo exposto. Confira com ver(estrutura=True). limiares(padrao=True) volta ao começo."""
        if novos.pop("padrao", False):
            self.est["limiares"] = {}
        ruim = [k for k in novos if k not in self.par["limiares"]["valor"]]
        if ruim:
            return dict(erro=f"Não existe: {', '.join(ruim)}.", limiares=self._limiares())
        self.est["limiares"].update({k: float(v) for k, v in novos.items()})
        self._guardar("limiares", **novos)
        e, _, _ = self._estrutura()
        c = np.bincount(e.ravel(), minlength=5)
        return dict(limiares=self._limiares(), parte={ESTRUTURA[i]: round(float(c[i] / c.sum()), 2) for i in ESTRUTURA})

    def _validas(self, forma, x0, y1):
        """Células de 10 m que são desta subfase: dentro da área, fora de água, área edificada e área sem dados."""
        a = self._carimba({1: dict(g=self._area())}, forma, x0, y1, GR) == 1
        self._limites()
        return a & (self._carimba({1: dict(g=G.une(self._masc))}, forma, x0, y1, GR) != 1) if self._masc else a

    def _na_via(self, forma, x0, y1):
        l = [linha(p).buffer(8, 3) for z, p in self._limites() if z in "RF"]
        return self._carimba({i + 1: dict(g=g) for i, g in enumerate(l)}, forma, x0, y1, GR) > 0 if l else np.zeros(forma, bool)

    def segmentar(self, escala=None):
        """Parte a imagem em regiões de aspecto parecido (brilho, cor e textura) e sugere o tipo de cada uma. Recomeça as regiões e os delimitadores.

        escala: maior junta mais; menor separa mais. O padrão é 3.
        """
        if self._area().area() > 40e6:
            return dict(erro="Área grande demais para uma vez só: divida em blocos de até 40 km² e use uma pasta para cada um.")
        self._antes()
        f, x0, y1 = self._celulas()
        k = int(GR / V.CELULA)
        c = V.por_celula(f, k)
        bom = self._validas(c.shape[:2], x0, y1)
        if not bom.any():
            return dict(erro="Não sobra terreno para vegetação nesta área.")
        via = self._na_via(c.shape[:2], x0, y1) & bom
        c = V.espalha(c, bom & ~via)  # a pista não é um terreno à parte: recebe as medidas do que há ao lado
        esc = float(escala or self.par["escala_regioes"]["valor"])
        g = V.regioes(c * np.array(self.par["pesos"]["valor"], np.float32), bom, esc, int(self.minimo("area_min_mm2") / GR ** 2))
        np.save(self._arq("regioes.npy"), g)
        self.est.update(regioes={}, prox_regiao=int(g.max()) + 1, delim={}, decisoes=[], faces={}, justificados=[])
        self._mede_regioes(range(1, int(g.max()) + 1))
        self._guardar("segmentar", escala=esc, regioes=int(g.max()))
        return dict(self._conta_regioes(), proximo="ver(regioes=True), depois ver(janela=..., regioes=True) uma a uma, e classificar() o que estiver errado ou sem tipo")

    def _conta_regioes(self):
        r = self.est["regioes"]
        c = collections.Counter(x["tipo"] for x in r.values())
        return dict(regioes=len(r), por_tipo={(self._dominio[str(t)] if t else "sem tipo"): n for t, n in c.most_common()}, sem_tipo=[f"R{k}" for k, x in r.items() if x["tipo"] is None],
                    olhar_primeiro=[f"R{k}" for k, x in r.items() if x["fonte"] == "indicio" and x["olhar"]])

    def _mede_regioes(self, ids):
        """Medidas e tipo sugerido, por regra escrita em parametros.json. Nada é aprendido de exemplo."""
        g, (f, x0, y1), (e, _, _), (m, _, _) = self._grade(), self._celulas(), self._estrutura(), self._mosaico()
        k, par = int(GR / V.CELULA), self.par
        c = V.por_celula(f, k)
        e10 = np.stack([V.por_celula((e == s)[:, :, None], k)[:, :, 0] for s in (1, 2, 3, 4)], 2)
        via = self._na_via(g.shape, x0, y1)
        rng, aberta = np.random.default_rng(0), par["biomas"]["valor"].get(self.est["bioma"])
        for i in ids:
            z = g == i
            q = z & ~via if (z & ~via).sum() > 20 else z
            y, x = np.nonzero(q)
            if not len(y):
                continue
            med, parte = c[q].mean(0), e10[q].mean(0)
            s = rng.choice(len(y), min(12, len(y)), replace=False)
            fil = [V.fileiras(np.asarray(m[max(0, int(y[j] * GR) - 27):int(y[j] * GR) + 37, max(0, int(x[j] * GR) - 27):int(x[j] * GR) + 37])) for j in s]
            fil = float(np.median([v for v in fil if v is not None] or [0]))
            ret = V.retangular(z)
            maior = int(parte.argmax()) + 1
            plantado = fil >= par["fileiras"]["valor"]
            if maior == 1:
                t, olhar = (1296, True) if plantado else (601, False)
            elif maior == 2:
                t, olhar = aberta, plantado
            elif maior == 3:
                t, olhar = ((195 if "195" in self._dominio else 197) if plantado or ret >= par["retangular"]["valor"] else 901), True
            else:
                t, olhar = 1000, True
            d = np.hypot(y - y.mean(), x - x.mean())
            j = int(d.argmin())
            self.est["regioes"][str(i)] = dict(tipo=t, inund=NAO, fonte="indicio", motivo=f"{ESTRUTURA[maior]} em {parte.max():.0%} da região" + (", plantada em linha" if plantado else ""), olhar=bool(olhar or parte.max() < .7),
                                               ha=round(float(z.sum() * GR * GR / 1e4), 1), brilho=round(float(np.exp(med[0]) - 10)), verde=round(float(med[1]), 2), vermelho=round(float(med[2]), 2), textura=round(float(med[3]), 1),
                                               fileiras=round(fil, 2), retangular=round(ret, 2), centro=r1((x0 + (x[j] + .5) * GR, y1 - (y[j] + .5) * GR)))

    def regioes(self, ids=None):
        """Medidas das regiões: hectares, brilho, verde, vermelho, textura, fileiras (0 a 1), retangular (0 a 1) e o tipo de agora."""
        r = self.est["regioes"]
        return {f"R{k}": {a: b for a, b in r[str(k)].items() if a not in ("olhar", "inund")} for k in (self._numeros(ids) or map(int, r)) if str(k) in r}

    def classificar(self, ids, tipo, motivo, inundacao=None, fonte="imagem"):
        """Diz o tipo de uma ou mais regiões (R12 ou 12), pelo que você viu na imagem."""
        x = self._confere_tipo(tipo, inundacao)
        if x or not motivo:
            return x or dict(erro="Diga o motivo.")
        ids = self._numeros(ids)
        falta = [k for k in ids if str(k) not in self.est["regioes"]]
        if falta:
            return dict(erro="Região inexistente.", regioes=falta)
        if (e := self._pior_fonte(fonte, [(f"R{k}", (x := self.est["regioes"][str(k)]).get("fonte"), x["tipo"]) for k in ids], int(tipo))):
            return e
        self._antes()
        for k in ids:
            self.est["regioes"][str(k)].update(tipo=int(tipo), inund=inundacao or NAO, motivo=motivo, fonte=fonte, olhar=False)
        self._guardar("classificar", regioes=ids, tipo=int(tipo), motivo=motivo)
        return dict(alteradas=len(ids), sem_tipo=[f"R{k}" for k, x in self.est["regioes"].items() if x["tipo"] is None])

    def dividir(self, id, escala=None):
        """Parte de novo uma região que mistura tipos, com escala menor (padrão: um quarto da usada). As partes novas voltam com tipo sugerido."""
        k = self._numeros(id)[0]
        g = self._grade()
        if str(k) not in self.est["regioes"]:
            return dict(erro="Região inexistente.")
        self._antes()
        f, _, _ = self._celulas()
        c = V.por_celula(f, int(GR / V.CELULA)) * np.array(self.par["pesos"]["valor"], np.float32)
        z = g == k
        n = V.regioes(c, z, float(escala or self.par["escala_regioes"]["valor"] / 4), int(self.minimo("area_min_mm2") / GR ** 2 / 2))
        if n.max() < 2:
            self.desfazer()
            return dict(erro="Não se dividiu: use escala menor, ou desenhe com nova_regiao().")
        novas = list(range(self.est["prox_regiao"], self.est["prox_regiao"] + int(n.max())))
        g[z] = n[z] + self.est["prox_regiao"] - 1
        np.save(self._arq("regioes.npy"), g)
        self.est["regioes"].pop(str(k))
        self.est["prox_regiao"] = novas[-1] + 1
        self._mede_regioes(novas)
        self._guardar("dividir", regiao=k, novas=novas)
        return dict(novas=self.regioes(novas))

    def nova_regiao(self, pontos, tipo, motivo, vista=None, inundacao=None):
        """Desenha uma região por cima das outras, quando a divisão automática não serve. pontos: contorno, em pixels da vista ou em metros."""
        x = self._confere_tipo(tipo, inundacao)
        g = self._grade()
        if x or g is None or len(pontos) < 3 or not motivo:
            return x or dict(erro="Rode segmentar() antes, e dê ao menos três pontos e o motivo.")
        p = [self._coord(q, vista) for q in pontos]
        _, x0, y1 = self._mosaico()
        z = (self._carimba({1: dict(g=poligono([p + [p[0]]]).buffer(0, 4))}, g.shape, x0, y1, GR) == 1) & (g > 0)
        if z.sum() < 5:
            return dict(erro="O contorno não pegou terreno de vegetação.")
        self._antes()
        n = self.est["prox_regiao"]
        velhas = np.unique(g[z]).tolist()
        g[z] = n
        np.save(self._arq("regioes.npy"), g)
        self.est["prox_regiao"] = n + 1
        self._mede_regioes([n])
        self.est["regioes"][str(n)].update(tipo=int(tipo), inund=inundacao or NAO, motivo=motivo, fonte="imagem", olhar=False)
        for k in velhas:
            if not (g == k).any():
                self.est["regioes"].pop(str(k), None)
        self._guardar("nova_regiao", regiao=n, tipo=int(tipo), motivo=motivo)
        ha = float(z.sum() * GR * GR)
        return dict(regiao=f"R{n}", ha=round(ha / 1e4, 1), aviso=f"Menor que o mínimo de {self.minimo('area_min_mm2'):.0f} m²: só vira polígono se encostar em outra do mesmo tipo." if ha < self.minimo("area_min_mm2") else None)

    def delimitar_regioes(self):
        """Tira das regiões os delimitadores: só onde o tipo muda e nenhuma linha existente já separa. O limite é ajustado ao contraste da imagem. Recomeça delimitadores e faces."""
        g, r = self._grade(), self.est["regioes"]
        if g is None:
            return dict(erro="Rode segmentar() antes.")
        falta = [f"R{k}" for k, x in r.items() if x["tipo"] is None]
        if falta:
            return dict(erro="Há regiões sem tipo: use classificar().", regioes=falta)
        self._antes()
        self.est.update(delim={}, prox=1, decisoes=[], justificados=[], faces={}, prox_face=1)
        self._fa = self._ts = None
        chaves = sorted({(x["tipo"], x["inund"]) for x in r.values()})
        tab = np.zeros(int(g.max()) + 1, np.int32)
        for k, x in r.items():
            tab[int(k)] = chaves.index((x["tipo"], x["inund"])) + 1
        kk = int(GR / V.CELULA)
        T = np.kron(tab[g], np.ones((kk, kk), np.int32))
        fs = {k: x for k, x in self._faces().items() if x["v"] != "mascara"}
        m, x0, y1 = self._mosaico()
        c = self._carimba(fs, T.shape, x0, y1)
        T = V.espalha(T, T > 0)
        raio, minimo = max(1, int(self.minimo("largura_min_mm") / V.CELULA / 2)), int(self.minimo("area_min_mm2") / V.CELULA ** 2)
        caixa = {}
        for k in fs:
            y, x = np.nonzero(c == k)
            if len(y):
                caixa[k] = (slice(max(0, y.min() - 8), y.max() + 9), slice(max(0, x.min() - 8), x.max() + 9))
        for k, cx in caixa.items():  # faixa estreita ao lado de uma linha não é polígono: vai para o vizinho da mesma face
            sel, t = c[cx] == k, T[cx]
            v = np.unique(t[sel])
            if len(v) > 1:
                fica = np.zeros(sel.shape, bool)
                for i in v:
                    fica |= V.abre(sel & (t == i), raio)
                if fica.any():
                    t[sel] = V.espalha(t, fica)[sel]
                else:
                    t[sel] = np.bincount(t[sel]).argmax()
        for _ in range(3):  # mancha menor que o mínimo, somada através das linhas, some; pedaço muito pequeno dentro da face também
            z = np.where(c > 0, T, 0)
            num, val, tam = V.partes(z)
            beira = np.zeros(len(tam), bool)
            fora = V.dilata(self._carimba({1: dict(g=self._area())}, T.shape, x0, y1) != 1, 1)
            beira[np.unique(num[fora & (c > 0)])] = True
            some, mudou = (val > 0) & (tam < minimo) & ~beira, False
            for k, cx in caixa.items():
                sel, t = c[cx] == k, T[cx]
                if len(np.unique(t[sel])) < 2:
                    continue
                n2, _, t2 = V.partes(np.where(sel, t, 0))
                tira = sel & (some[num[cx]] | (t2[n2] < minimo * .5))
                if tira.any() and (sel & ~tira).any():
                    t[tira] = V.espalha(t, sel & ~tira)[tira]
                    mudou = True
            if not mudou:
                break
        f = V.medidas(np.asarray(m)) * np.array(self.par["pesos"]["valor"], np.float32)
        feitas = 0
        for k, cx in caixa.items():
            sel, t = c[cx] == k, T[cx]
            if len(np.unique(t[sel])) < 2:
                continue
            ex, ey = x0 + cx[1].start * V.CELULA, y1 - cx[0].start * V.CELULA
            face = fs[k]["g"]
            t = V.espalha(t, sel)
            for p, *lados in V.fronteiras(t):
                feito = any(chaves[i - 1][0] < 200 or chaves[i - 1][0] >= 1000 for i in lados if i > 0)  # lavoura, pasto plantado, terreno mexido: a beira costuma ser reta
                cru = [(ex + a * V.CELULA, ey - b * V.CELULA) for a, b in p]
                q = V.alisa(np.array(cru))
                tenta = ([V.alisa(V.ajusta(q, f, x0, y1), 1)] if len(q) > 12 else []) + [q, partes_linha(linha(cru).simplify(6))[0], cru]
                q = np.array(next((z for z in tenta if linha([tuple(a) for a in z]).isSimple()), cru))  # em linha curta, alisar ou ajustar pode dar laço
                inteiro = face.contains(linha([tuple(z) for z in q]))  # curto, mas liga dois encontros: sem ele a face vaza
                for h in partes_linha(linha([tuple(z) for z in q]).intersection(face)):
                    h = self._chega(h, face)
                    h = V.retifica(h) if feito else h
                    h = partes_linha(linha([tuple(z) for z in h]).simplify(self.par["simplificacao_m"]["valor"]))
                    if h and (inteiro or comprimento(h[0]) > 8):
                        self._poe(h[0], "regioes", "limite entre tipos, ajustado à imagem")
                        feitas += 1
        self._fa = self._ts = None
        mistura = self._decide_pela_grade(np.where(T > 0, T, 0), chaves, x0, y1, minimo)
        n = self._absorve()
        self._limpa_sem_uso()
        self._guardar("delimitar_regioes", delimitadores=len(self.est["delim"]))
        fa = self._faces()
        return dict(delimitadores=len(self.est["delim"]), km=round(sum(comprimento(x["pts"]) for x in self.est["delim"].values()) / 1000, 2), faces=sum(x["v"] != "mascara" for x in fa.values()), pequenas_absorvidas=n,
                    por_decidir=[k for k, x in fa.items() if x["v"] is None], conferir_mistura_em=mistura, proximo="ver(janela=...) uma a uma: corrigir(), delimitar(), excluir(), tipo(); depois validar()")

    def _chega(self, p, face):
        """A ponta que encosta na beira da face chega na direção que a linha vinha: junto da pista a grade a entorta."""
        b = contorno(face)
        for _ in range(2):
            p = p[::-1]
            L = comprimento(p)
            if L < 120 or b.distance(ponto(p[-1])) > .5 or math.dist(p[0], p[-1]) < 1:
                continue
            a, c = ponto_em(p, L - 60)[0], ponto_em(p, L - 22)[0]
            n = math.dist(a, c)
            r = linha([c, (c[0] + (c[0] - a[0]) / n * 60, c[1] + (c[1] - a[1]) / n * 60)]).intersection(face)
            r = next((q for q in partes_linha(r) if min(math.dist(q[0], c), math.dist(q[-1], c)) < .01), None)
            if r:
                fim = max(r, key=lambda q: math.dist(q, c))
                if b.distance(ponto(fim)) < .01 and math.dist(fim, p[-1]) < 30:
                    p = recorta(p, 0, L - 22) + [fim]
        return p

    def _poe(self, pts, origem, motivo):
        """Delimitador que já nasce no lugar: só as pontas na beira da face são presas à linha."""
        k = str(self.est["prox"])
        self.est["prox"] += 1
        pts = [tuple(q) for q in pts]
        if math.dist(pts[0], pts[-1]) > .001:
            for i in (0, -1):
                q, nome, _ = self._prende(pts[i], k, .3)
                if nome and not nome.startswith("delimitador"):
                    pts[i] = q
        self.est["delim"][k] = dict(pts=[list(q) for q in pts], origem=origem, motivo=motivo)
        return k

    def _origem_da_decisao(self, p):
        """(motivo, fonte) da região onde está o ponto."""
        g = self._grade()
        _, x0, y1 = self._mosaico()
        i, j = int((y1 - p[1]) / GR), int((p[0] - x0) / GR)
        x = self.est["regioes"].get(str(int(g[i, j]))) if g is not None and 0 <= i < g.shape[0] and 0 <= j < g.shape[1] else None
        return (x["motivo"], x["fonte"], x["tipo"]) if x else ("igual ao terreno em volta", "vizinhança", None)

    def _decide_pela_grade(self, T, chaves, x0, y1, minimo):
        """Tipo da maioria das células de cada face. Devolve os pontos das faces em que sobra outro tipo em área maior que o mínimo: ali um delimitador falhou."""
        mistura = []
        fa = {k: x for k, x in self._faces().items() if x["v"] is None}
        c = self._carimba(fa, T.shape, x0, y1)
        ordem = np.argsort(c.ravel(), kind="stable")
        cc, tt = c.ravel()[ordem], T.ravel()[ordem]
        ini = {int(k): i for k, i in zip(*np.unique(cc, return_index=True))}
        fim = dict(zip(list(ini), list(ini.values())[1:] + [len(cc)]))
        for k, x in fa.items():
            p = dentro(x["g"])
            t = tt[ini[k]:fim[k]] if k in ini else np.array([T[min(T.shape[0] - 1, int((y1 - p[1]) / V.CELULA)), min(T.shape[1] - 1, int((p[0] - x0) / V.CELULA))]])
            t = t[t > 0]
            if len(t):
                q = np.bincount(t)
                v, inund = chaves[q.argmax() - 1]
                if q.sum() - q.max() > minimo:
                    mistura.append(r1(p))
                mot, fonte, tr = self._origem_da_decisao(p)
                if tr != v:
                    mot, fonte = "igual ao terreno em volta", "vizinhança"
                self.est["decisoes"].append(dict(p=list(p), v=v, inund=inund, motivo=mot, fonte=fonte))
        self._fa = self._ts = None
        return mistura

    def _manchas(self):
        """Terreno contínuo de mesmo tipo, somado através de vias, ferrovias e rios: é o que se compara com o mínimo da norma. [dict(v, faces, m2, borda)]"""
        f = {k: x for k, x in self._faces().items() if x["v"] not in (None, "mascara")}
        ks = list(f)
        ind = G.indice([f[k]["g"] for k in ks])
        pai = {k: k for k in ks}

        def raiz(k):
            while pai[k] != k:
                k = pai[k]
            return k
        for k in ks:
            for i in ind.intersects(f[k]["g"].boundingBox()):
                j = ks[i]
                if j > k and f[j]["v"] == f[k]["v"] and raiz(j) != raiz(k) and f[k]["g"].distance(f[j]["g"]) < .01:
                    pai[raiz(j)] = raiz(k)
        gr = collections.defaultdict(list)
        for k in ks:
            gr[raiz(k)].append(k)
        return [dict(v=f[l[0]]["v"], faces=l, m2=sum(f[k]["m2"] for k in l), borda=any(contorno(f[k]["g"]).distance(self._borda_g) < .5 for k in l)) for l in gr.values()]

    def _com_delim(self, k):
        """A face tem delimitador de vegetação no contorno?"""
        b = contorno(self._faces()[k]["g"]).buffer(.05, 2)
        return any(linha(x["pts"]).intersection(b).length() > 1 for x in self.est["delim"].values() if linha(x["pts"]).boundingBoxIntersects(b))

    def _absorve(self):
        """Mancha menor que o mínimo que só existe por causa de delimitador nosso passa ao tipo vizinho. A que já vem fechada por linhas fica."""
        n, minimo = 0, self.minimo("area_min_mm2")
        for _ in range(4):
            mudou = False
            for m in self._manchas():
                if m["m2"] >= minimo or m["borda"]:
                    continue
                for k in m["faces"]:
                    viz = [j for j, _ in self._viz_da_face(k) if self._faces()[j]["v"] not in (None, m["v"])] if self._com_delim(k) else []
                    if viz:
                        x = self._faces()[viz[0]]
                        self._decide([k], x["v"], x.get("inund") or NAO, motivo=f"menor que o mínimo de {minimo:.0f} m²: segue o vizinho", fonte="vizinhança")
                        self._fa = self._ts = None
                        n, mudou = n + 1, True
                if mudou:
                    break
            if not mudou:
                break
            self._limpa_sem_uso()
        return n

    def absorver_pequenas(self):
        """Junta ao vizinho as manchas menores que o mínimo que só existem por causa de um delimitador, e limpa o delimitador que sobra."""
        self._antes()
        t = 0
        while n := self._absorve():
            t += n
        self._limpa_sem_uso()
        self._guardar("absorver_pequenas", faces=t)
        return dict(faces=t, delimitadores=len(self.est["delim"]))

    # ======================================================= delimitadores
    def _prende(self, p, sem=None, tol=None):
        """Leva a ponta para a linha vizinha: vértice existente se houver um perto, senão o ponto da linha. Devolve (ponto, em que tocou, distância)."""
        tol = tol or self.par["prender_m"]["valor"]
        g = ponto(p)
        self._limites()
        cand = [(self._lim[i][1], NOMES[self._lim[i][0]]) for i in self._ilim.intersects(g.buffer(tol, 6).boundingBox())]
        cand += [(x["pts"], f"delimitador {k}") for k, x in self.est["delim"].items() if k != str(sem)]
        cand += [(q, "moldura") for q in partes_linha(self._borda_g)]
        melhor = None
        for pts, nome in cand:
            d = linha(pts).distance(g)
            if d <= tol and (melhor is None or d < melhor[0]):
                melhor = (d, pts, nome)
        if melhor is None:
            return tuple(p), None, None
        d, pts, nome = melhor
        v = min(pts, key=lambda q: math.dist(p, q))
        if nome != "moldura" and math.dist(p, v) <= d + self.par["vertice_m"]["valor"] and self._borda(v) > -1:
            return tuple(v), nome, d
        q = linha(pts).nearestPoint(g).asPoint()
        q = (q.x(), q.y())
        if nome.startswith("delimitador"):  # o outro delimitador é nosso: ganha o vértice já
            self._poe_vertice(nome.split()[1], q)
        return q, nome, d
    def _poe_vertice(self, k, q):
        pts = self.est["delim"][k]["pts"]
        i = min(range(len(pts) - 1), key=lambda i: linha(pts[i:i + 2]).distance(ponto(q)))
        if math.dist(pts[i], q) > 1e-6 and math.dist(pts[i + 1], q) > 1e-6:
            pts.insert(i + 1, list(q))
    def _novo(self, pts, origem, motivo):
        k = str(self.est["prox"])
        self.est["prox"] += 1
        fechado = math.dist(pts[0], pts[-1]) < self.par["prender_m"]["valor"] and len(pts) > 3
        if fechado and self._prende(pts[0])[1] is None:
            pts = list(pts[:-1]) + [pts[0]]
            toca = ["fechado em si mesmo"] * 2
        else:
            a, ta, _ = self._prende(pts[0], k)
            b, tb, _ = self._prende(pts[-1], k)
            pts, toca = [a] + list(pts[1:-1]) + [b], [ta, tb]
        # tira o vértice colado na ponta que foi puxada, para não sobrar um cotovelo
        while len(pts) > 3 and math.dist(pts[0], pts[1]) < 2:
            pts.pop(1)
        while len(pts) > 3 and math.dist(pts[-1], pts[-2]) < 2:
            pts.pop(-2)
        pts = self._corta_na_area(pts)
        if not pts:
            return None, None
        self.est["delim"][k] = dict(pts=[list(q) for q in pts], origem=origem, motivo=motivo)
        return k, toca
    def _corta_na_area(self, pts):
        g = linha(pts)
        if self._motor.contains(g.constGet()) or self._area().buffer(.01, 4).contains(g):
            return pts
        p = partes_linha(g.intersection(self._area()))
        return max(p, key=comprimento) if p else None
    def _toca(self, k):
        """Faces que têm o delimitador k no contorno."""
        g = linha(self.est["delim"][k]["pts"])
        return [i for i, x in self._faces().items() if x["g"].boundingBox().buffered(1).intersects(g.boundingBox()) and x["g"].distance(g) < .01 and contorno(x["g"]).buffer(.05, 2).intersection(g).length() > 2]

    def _ao_lado(self, k):
        f = self._faces()
        return {i: dict(ha=round(f[i]["m2"] / 1e4, 2), tipo=f[i]["v"]) for i in self._toca(k)}

    def delimitar(self, pontos, vista=None, motivo="limite visto na imagem"):
        """Novo delimitador. pontos: pixels da vista, ou metros se vista=None. As pontas vão sozinhas para a linha, a moldura ou o delimitador mais próximo. Para fechar um anel, repita o primeiro ponto no fim."""
        p = [self._coord(q, vista) for q in pontos]
        if len(p) < 2:
            return dict(erro="São precisos ao menos dois pontos.")
        antes = {k: x["v"] for k, x in self._faces().items()}
        self._antes()
        k, toca = self._novo(p, "agente", motivo)
        if k is None:
            return dict(erro="A linha ficou fora da área.")
        self._reabre(k)
        self._guardar("delimitar", id=k)
        f = self._ao_lado(k)
        return dict(id=int(k), m=round(comprimento(self.est["delim"][k]["pts"])), pontas=toca, faces_ao_lado=f, faces_novas=[i for i in self._faces() if i not in antes],
                    aviso="Ponta solta: a linha não chegou a nada. Refaça com o ponto final mais perto da via, do rio ou da moldura." if None in toca else
                    "Não dividiu nenhuma face." if len(f) < 2 else None, proximo="tipo(ids, tipo, motivo) nas faces por decidir")

    def _reabre(self, k):
        """As faces cortadas por um delimitador novo voltam a ficar por decidir."""
        self._fa = self._ts = None
        alvo = [self._faces()[i]["g"] for i in self._toca(k)]
        self.est["decisoes"] = [d for d in self.est["decisoes"] if not any(a.contains(ponto(d["p"])) for a in alvo)]
        self._fa = self._ts = None

    def corrigir(self, id, pontos, vista=None):
        """Troca o trecho do delimitador entre o primeiro e o último ponto dados; o resto fica. Ponto perto da ponta troca a ponta também."""
        k = str(self._numeros(id)[0])
        if k not in self.est["delim"]:
            return dict(erro="Delimitador inexistente.")
        p = [self._coord(q, vista) for q in pontos]
        old = [tuple(q) for q in self.est["delim"][k]["pts"]]
        L, g = comprimento(old), linha(old)
        s = [g.lineLocatePoint(ponto(q)) for q in (p[0], p[-1])]
        if s[0] > s[1]:
            p, s = p[::-1], s[::-1]
        m = [0.0]
        for a, b in zip(old, old[1:]):
            m.append(m[-1] + math.dist(a, b))
        ini = [q for q, d in zip(old, m) if d < s[0] - 1] if s[0] > 15 else []
        fim = [q for q, d in zip(old, m) if d > s[1] + 1] if s[1] < L - 15 else []
        lados = {i: self._faces()[i]["v"] for i in self._toca(k)}
        dec_ = {i: x["v"] for i, x in self._faces().items()}
        self._antes()
        velho = self.est["delim"].pop(k)
        novo, toca = self._novo(ini + p + fim, "agente", velho["motivo"])
        if novo is None:
            self.desfazer()
            return dict(erro="A linha ficou fora da área.")
        self.est["delim"][k] = self.est["delim"].pop(novo)
        self._guardar("corrigir", id=k)
        return dict(id=int(k), m=round(comprimento(self.est["delim"][k]["pts"])), pontas=toca, faces_ao_lado=self._ao_lado(k), antes=lados,
                    decisao_mudou=[i for i, x in self._faces().items() if i in dec_ and x["v"] != dec_[i]], por_decidir=[i for i, x in self._faces().items() if x["v"] is None])

    def excluir(self, ids, motivo):
        """Retira delimitadores. As faces que se juntam com tipos diferentes voltam a ficar por decidir."""
        ids = [str(k) for k in self._numeros(ids)]
        falta = [k for k in ids if k not in self.est["delim"]]
        if falta or not motivo:
            return dict(erro=f"Delimitador inexistente: {', '.join(falta)}." if falta else "Diga o motivo.")
        self._antes()
        for k in ids:
            fs = [self._faces()[i] for i in self._toca(k)]
            if len({x["v"] for x in fs}) > 1:
                self.est["decisoes"] = [d for d in self.est["decisoes"] if not any(y["g"].contains(ponto(d["p"])) for y in fs)]
            x = self.est["delim"].pop(k)
            self._fa = self._ts = None
            self.est["excluidos"].append(dict(id=int(k), motivo=motivo, m=round(comprimento(x["pts"])), centro=r1(ponto_em(x["pts"], comprimento(x["pts"]) / 2)[0])))
        self._guardar("excluir", ids=ids, motivo=motivo)
        return dict(restam=len(self.est["delim"]), por_decidir=[k for k, x in self._faces().items() if x["v"] is None])

    def _limpa_sem_uso(self):
        tirados = []
        for k, fora in self._sem_uso(True):
            old = self.est["delim"].pop(k)
            tirados.append(int(k))
            s, L = 0.0, comprimento(old["pts"])
            for a, b in fora + [(L, L)]:  # guarda o que sobra entre os pedaços retirados, com as pontas exatas nos encontros
                q, s = recorta(old["pts"], s, a) if a - s > 1 else None, b
                if q:
                    n = str(self.est["prox"])
                    self.est["prox"] += 1
                    self.est["delim"][n] = dict(old, pts=[list(z) for z in q])
        self._fa = self._ts = None
        return tirados

    def limpar(self):
        """Retira o delimitador, ou o pedaço dele, que tem o mesmo tipo dos dois lados: não separa nada e o DSGTools o acusa."""
        self._antes()
        t = self._limpa_sem_uso()
        self._guardar("limpar", ids=t)
        return dict(mexidos=t, restam=len(self.est["delim"]))

    def _nos_do_delim(self, k):
        """Pedaços do delimitador k entre os pontos em que outra linha o toca ou cruza."""
        pts = [tuple(q) for q in self.est["delim"][k]["pts"]]
        g = linha(pts)
        outras = [linha(self._lim[i][1]) for i in self._ilim.intersects(g.boundingBox().buffered(1))] + [linha(x["pts"]) for j, x in self.est["delim"].items() if j != k]
        s = {0.0, comprimento(pts)}
        for o in outras:
            if o.distance(g) < .01:
                for q in o.buffer(.01, 1).intersection(g).asGeometryCollection() if not o.intersects(g) else o.intersection(g).asGeometryCollection():
                    for v in vertices(q):
                        s.add(g.lineLocatePoint(ponto(v)))
        s = sorted(s)
        return pts, [(a, b) for a, b in zip(s, s[1:]) if b - a > .5]
    def _sem_uso(self, medidas=False):
        """[(id, [pedaços que não separam nada])]; com medidas=True, cada pedaço é (metro inicial, metro final)."""
        l, out = list(self._faces().values()), []
        ind = G.indice([x["g"] for x in l])

        def lado(p):
            q = ponto(p)
            x = next((l[i] for i in ind.intersects(q.boundingBox()) if l[i]["g"].contains(q)), None)
            return None if x is None else "por decidir" if x["v"] is None else (x["v"], x.get("inund"))
        for k in self.est["delim"]:
            pts, trechos = self._nos_do_delim(k)
            ruim = []
            for a, b in trechos:
                p, an = ponto_em(pts, (a + b) / 2)
                d = [lado((p[0] + s * .4 * math.sin(an), p[1] - s * .4 * math.cos(an))) for s in (1, -1)]
                if d[0] == d[1] and d[0] != "por decidir":  # sem decisão ainda não se sabe se separa
                    ruim.append((a, b) if medidas else recorta(pts, a, b))
            if ruim:
                out.append((k, ruim))
        return out

    # ================================================================ telas
    def _feicoes(self):
        l = [("", letra, "l", [p]) for letra, p in self._limites()]
        l += [("TSI", "T", "a", a) for x in self._tsi() for a in partes_area(x["g"])] + [(f"T{n}", "T", "a", x["aneis"]) for n, x in self.est["tsi"].items()]
        return l + [(f"L{k}", "L", "l", [x["pts"]]) for k, x in self.est["delim"].items()]

    def _tela_grade(self, im, centro, lado, px, regioes):
        """Regiões (limite amarelo) ou estrutura (cores) por cima da imagem."""
        _, x0, y1 = self._mosaico()
        cel = GR if regioes else V.CELULA
        g = self._grade() if regioes else self._estrutura()[0]
        q = np.arange(px) + .5
        i = np.clip(((y1 - (centro[1] + lado / 2 - q * lado / px)) / cel).astype(int), 0, g.shape[0] - 1)
        j = np.clip((((centro[0] - lado / 2 + q * lado / px) - x0) / cel).astype(int), 0, g.shape[1] - 1)
        z, m = g[np.ix_(i, j)], matriz(im)
        if regioes:
            tab = np.full((int(g.max()) + 1, 3), 255, np.float32)
            for k, x in self.est["regioes"].items():
                tab[int(k)] = cor_tipo(x["tipo"])
            m = np.where(z[..., None] > 0, m * .82 + tab[z] * .18, m)
            b = np.zeros(z.shape, bool)
            b[:, 1:] |= z[:, 1:] != z[:, :-1]
            b[1:] |= z[1:] != z[:-1]
            m[b] = (255, 255, 0)
        else:
            m = m * .55 + np.array([(0, 0, 0), (0, 160, 60), (255, 150, 0), (240, 240, 80), (255, 40, 40)], np.float32)[z] * .45
        return imagem_de(m.astype(np.uint8)), z

    def ver(self, janela=None, centro=None, lado=None, vetor=True, ids=True, regioes=False, estrutura=False, px=1200):
        """Imagem com faces e linhas. janela: código de janelas(); sem nada, a área inteira.

        Linhas: amarelo via, branco ferrovia, azul água, laranja área edificada, rosa delimitador (L e número). Cada tipo tem uma cor; branco é face por decidir. Hachura azul: terreno sujeito a inundação (TSI; T e número, o que foi desenhado ou veio de fonte).
        regioes=True mostra as regiões de segmentar() (R e tipo); estrutura=True, o que a imagem parece ser; vetor=False, a imagem limpa.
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
        lado = lado or 400
        if regioes and self._grade() is None:
            return dict(erro="Rode segmentar() antes.")
        im = self._render(centro[0], centro[1], lado, px, [self._camada(self.est["imagem"])])
        vis, rot = {}, []
        if regioes or estrutura:
            im, z = self._tela_grade(im, centro, lado, px, regioes)
            if regioes:
                num, val, tam = V.partes(z[::4, ::4])
                for n in np.argsort(-tam):
                    k = int(val[n])
                    if k and f"R{k}" not in vis:
                        y, x = np.nonzero(num == n)
                        i = int((np.abs(y - np.median(y)) + np.abs(x - np.median(x))).argmin())
                        vis[f"R{k}"] = self.est["regioes"][str(k)]["tipo"]
                        rot.append((f"R{k}: {vis[f'R{k}'] or '?'}", x[i] * 4, y[i] * 4, tam[n]))
        elif vetor:
            P = QPainter(im)
            P.setRenderHint(QPainter.RenderHint.Antialiasing)
            vis = self._pinta_faces(P, [(k, x["g"], x["v"]) for k, x in self._faces().items()], centro, lado, px, ids=ids)
            self._pinta_tsi(P, [x["g"] for x in self._tsi()], centro, lado, px)
            P.end()
        nome = (f"vista_{janela}" if janela else f"vista_{int(centro[0])}_{int(centro[1])}_{int(lado)}") + ("_regioes" if regioes else "_estrutura" if estrutura else "" if vetor else "_limpa")
        png, _ = self._tela(im, self._feicoes() if vetor and not (regioes or estrutura) else [], centro, lado, px, nome, ids and vetor)
        if rot and ids:
            im = QImage(png)
            P = QPainter(im)
            P.setFont(QFont("Arial", 9))
            for s, x, y, n in rot:
                if n > 60:
                    caixa_texto(P, x - 3.5 * len(s), y - 7, 7 * len(s) + 6, 14, s, "#ffffff", 170)
            P.end()
            im.save(png, "JPG", 88)
        por = collections.defaultdict(list)
        for k, t in vis.items():
            por[t if t is not None else "sem tipo"].append(k)
        return dict(arquivo=png, vista=nome, metros_por_pixel=round(lado / px, 3), por_tipo=dict(por))

    def _folha(self, itens, nome, pagina, colunas, linhas, px):
        """Folha de quadros: itens = [(rótulo, centro, lado)]. Cada quadro mostra a imagem limpa e, ao lado, com as linhas."""
        n = colunas * linhas
        parte = itens[(pagina - 1) * n:pagina * n]
        if not parte:
            return dict(erro="Página vazia.", paginas=math.ceil(len(itens) / n))
        im = QImage(colunas * px * 2, linhas * (px + 18), QImage.Format.Format_RGB32)
        im.fill(QColor("black"))
        P, base = QPainter(im), self._camada(self.est["imagem"])
        P.setRenderHint(QPainter.RenderHint.Antialiasing)
        fs = [(k, x["g"], x["v"]) for k, x in self._faces().items()]
        for i, (t, c, lado) in enumerate(parte):
            ox, oy = (i % colunas) * px * 2, (i // colunas) * (px + 18) + 18
            q = self._render(c[0], c[1], lado, px, [base])
            P.drawImage(ox, oy, q)
            P.drawImage(ox + px, oy, q)
            self._pinta_faces(P, fs, c, lado, px, ox + px, oy, True, 60)
            self._desenha(P, self._feicoes(), c, lado, px, ox + px, oy, ids=False)
            P.setFont(QFont("Arial", 9, QFont.Weight.Bold))
            caixa_texto(P, ox, oy - 18, px * 2 - 4, 18, t, "#ffe600", 255)
        P.end()
        arq = self._arq(f"{nome}_{pagina}.jpg")
        im.save(arq, "JPG", 88)
        return dict(arquivo=arq, quadros=[t for t, _, _ in parte], paginas=math.ceil(len(itens) / n))

    def ver_faces(self, ids=None, pagina=1, colunas=2, linhas=3, px=380):
        """Quadros ampliados das faces; sem ids, as que faltam decidir."""
        f = self._faces()
        it = []
        for k in self._numeros(ids) or [k for k, x in f.items() if x["v"] is None]:
            if k not in f:
                return dict(erro=f"Face {k} inexistente.")
            b = f[k]["g"].boundingBox()
            it.append((f'face {k}: {dec(f[k]["m2"] / 1e4, 2)} ha', (b.center().x(), b.center().y()), max(80, 1.25 * max(b.width(), b.height()))))
        return self._folha(it, "faces", pagina, colunas, linhas, px)

    def ver_delimitadores(self, ids=None, pagina=1, lado=300.0, colunas=2, linhas=3, px=380):
        """Percorre os delimitadores em quadros de `lado` metros: a linha tem de passar onde a vegetação muda."""
        it = []
        for k in [str(i) for i in self._numeros(ids)] or list(self.est["delim"]):
            p = self.est["delim"][k]["pts"]
            L = comprimento(p)
            n = max(1, math.ceil(L / (lado * .8)))
            for i in range(n):
                s = (i + .5) * L / n
                it.append((f"L{k} a {s:.0f} m", ponto_em(p, s)[0], lado))
        return self._folha(it, "delimitadores", pagina, colunas, linhas, px) if it else dict(erro="Não há delimitador.")

    # =========================================================== validação
    def _pontas_soltas(self):
        out = []
        for k, x in self.est["delim"].items():
            p = x["pts"]
            if math.dist(p[0], p[-1]) < .001:
                continue
            for q in (p[0], p[-1]):
                g = ponto(q)
                d = [linha(self._lim[i][1]).distance(g) for i in self._ilim.intersects(g.buffer(30, 4).boundingBox())]
                d += [linha(y["pts"]).distance(g) for j, y in self.est["delim"].items() if j != k] + [self._borda(q)]
                if min(d) > .02:
                    out.append((k, q, min(d)))
        return out
    def _paralelos(self):
        """Trechos de delimitador que repetem uma linha existente: vão ao lado dela, a poucos metros."""
        out, d = [], self.minimo("paralelo_mm")
        for k, x in self.est["delim"].items():
            p, L, junto, q = x["pts"], comprimento(x["pts"]), 0, None
            for s in np.arange(d * 1.5, L - d * 1.5, 5.0):
                a = ponto_em(p, s)[0]
                g = ponto(a)
                if min((linha(self._lim[i][1]).distance(g) for i in self._ilim.intersects(g.buffer(d, 4).boundingBox())), default=99) < d:
                    junto += 5
                    q = a
            if junto > 4 * d:
                out.append((k, q, junto))
        return out
    def _apontamentos(self):
        """[(tipo, descrição, id, ponto)]"""
        e, f, minimo = [], self._faces(), self.minimo("area_min_mm2")
        for k, x in f.items():
            if x["v"] is None:
                c = x.get("conflito")
                e.append(("face", f"Face com mais de um tipo ({', '.join(map(str, c))}): falta delimitador entre eles, ou um está errado" if c and len(c) > 1 else "Face por decidir", k, dentro(x["g"])))
        for m in self._manchas():
            if m["m2"] < minimo and not m["borda"] and any(self._com_delim(k) for k in m["faces"]):
                e.append(("minimo", f"Mancha de {self._dominio.get(str(m['v']), m['v'])} com {m['m2']:.0f} m², menor que {minimo:.0f} m²: junte ao vizinho com absorver_pequenas()", m["faces"][0], dentro(f[m["faces"][0]]["g"])))
        larg = self.minimo("largura_min_mm")
        for k, x in f.items():
            if x["v"] not in (None, "mascara") and x["m2"] > 200 and x["g"].buffer(-larg / 2, 4).isEmpty() and self._com_delim(k):
                e.append(("incomum", f"Face com menos de {larg:.0f} m de largura, criada por delimitador", k, dentro(x["g"])))
        for k, q, d in self._pontas_soltas():
            e.append(("ponta", f"Delimitador com ponta solta, a {d:.1f} m da linha mais próxima", f"L{k}", q))
        for k, l in self._sem_uso():
            for p in l:
                e.append(("sem_uso", "Delimitador que não separa nada: mesmo tipo dos dois lados. Rode limpar()", f"L{k}", ponto_em(p, comprimento(p) / 2)[0]))
        for k, x in self.est["delim"].items():
            if not linha(x["pts"]).isSimple():
                e.append(("geometria", "Delimitador cruza a si mesmo", f"L{k}", x["pts"][0]))
        for k, q, n in self._paralelos():
            e.append(("incomum", f"Delimitador corre {n:.0f} m ao lado de uma linha que já fecha o polígono: use a linha", f"L{k}", q))
        for q in self._quase():
            e.append(("linha", f"Via, ferrovia ou rio para a {q['falta_m']} m de outra linha, sem tocar: o polígono não fecha ali. Corrija na subfase dela, ou use fechar_linhas()", "", q["centro"]))
        campos = QgsFields()
        for x in self._tsi(True):
            q = dentro(x["g"])
            larg_agua = self._longe_da_agua(x["g"]) if BREJO not in x["fontes"] else None  # brejo e pântano alagam por definição
            if x["pequeno"] and x["t"]:
                e.append(("tsi", f"Terreno sujeito a inundação com {x['m2']:.0f} m², menor que {minimo:.0f} m²: apague com excluir_tsi() ou desenhe o terreno todo", f"T{x['t'][0]}", q))
            elif larg_agua and not x["pequeno"]:
                e.append(("incomum", "Terreno sujeito a inundação " + (f"a {larg_agua:.0f} m da" if larg_agua < 9999 else "sem") + " hidrografia: falta um rio, ou o terreno só alaga com a chuva?", f"T{x['t'][0]}" if x["t"] else x["faces"][0], q))
        usados = {n for x in self._tsi(True) for n in x["t"]}
        for n, x in self.est["tsi"].items():
            if x["origem"] == "fonte" and not x.get("conferido") and n in usados:
                e.append(("tsi", f"Contorno copiado de {x['fonte']}: confira se casa com a imagem e chame conferir_tsi(), ou exclua e desenhe", f"T{n}", dentro(poligono(x["aneis"]))))
            if n not in usados:
                e.append(("tsi", "Terreno sujeito a inundação todo dentro de massa d'água ou fora da área: apague com excluir_tsi()", f"T{n}", tuple(x["aneis"][0][0])))
        d = self.modelo["camadas"][CENTRO]
        for a in d["atributos"]:
            campos.append(QgsField(a["nome"], TIPO[a["tipo"].split("(")[0]]))
        ctx = QgsExpressionContext()
        ctx.appendScopes(QgsExpressionContextUtils.globalProjectLayerScopes(None))
        ctx.setFields(campos)
        regras = [(r, QgsExpression(r["regra"])) for r in d["regras"]]
        for k, x in f.items():
            if x["v"] in (None, "mascara"):
                continue
            at, q = dict(tipo=x["v"], sujeito_inundacao=x.get("inund")), QgsFeature(campos)
            for i, a in enumerate(d["atributos"]):
                v = at[a["nome"]]
                q.setAttribute(i, v if v is not None else NULL)
                if a["obrigatorio"] and str(v) not in a["valores"]:
                    e.append(("atributo", f"{a['nome']} = {v}: a preencher ou fora do domínio", k, dentro(x["g"])))
            ctx.setFeature(q)
            for r, ex in regras:
                if ex.evaluate(ctx):
                    e.append(("atributo", r["descricao"], k, dentro(x["g"])))
        if self.est["imagem"]:
            por = collections.defaultdict(list)
            for x in f.values():
                if x["v"] not in (None, "mascara"):
                    por[x["v"]].append(x["g"])
            for t, anel, a, s in self._destoa(por.items()):
                g = poligono([anel])
                q = dentro(g)
                if not any(g.buffer(30, 4).contains(ponto(j["p"])) for j in self.est["justificados"]):
                    e.append(("imagem", f"{ESTRUTURA[s][0].upper() + ESTRUTURA[s][1:]} em {a} m² dentro de {self._dominio.get(str(t), t)}: falta delimitador, o tipo está errado, ou use justificar()",
                              next((k for k, x in f.items() if x["g"].contains(ponto(q))), 0), q))
        return e

    def justificar(self, centro, motivo):
        """Registra por que um apontamento 'imagem' de validar() não é erro. centro: o ponto do apontamento, ou uma lista deles."""
        if not motivo:
            return dict(erro="Diga o motivo.")
        self._antes()
        for c in ([centro] if isinstance(centro[0], (int, float)) else centro):
            self.est["justificados"].append(dict(p=list(c), motivo=motivo))
        self._guardar("justificar", motivo=motivo)
        return dict(justificados=len(self.est["justificados"]))

    def validar(self, camada=True):
        """Faces, mínimos, pontas, atributos e comparação com a imagem. Cria a camada de apontamentos no projeto."""
        e = self._apontamentos()
        if camada:
            self._memoria("Vegetação: apontamentos", "Point", self.est["crs"], ["tipo", "descricao", "id"], [(ponto(q), [t, d, k]) for t, d, k, q in e], "#ff0000", 2.5)
        s = collections.Counter(t for t, _, _, _ in e)
        return dict(erros=sum(v for t, v in s.items() if t != "incomum"), incomuns=s["incomum"], resumo=dict(s),
                    exemplos=[dict(tipo=t, descricao=d, id=k, centro=r1(q)) for t, d, k, q in sorted(e, key=lambda x: x[0] == "incomum")][:40])

    # ============================================================ gravação
    def _moldura_exata(self, crs):
        b = QgsGeometry.fromWkt(self.est["area"])
        b.transform(self._tr(GEO, crs))
        return QgsGeometry(b.constGet().boundary())
    def _solda(self, c, inserir):
        """Coordenada exata, no sistema da camada c, de cada ponta de delimitador que toca linha de outra camada. Sem isso o DSGTools não fecha a face.

        Se a ponta cai no meio de um segmento da via, põe ali um vértice na via (em edição), como faz o workflow oficial; a forma da via não muda.
        """
        t, volta, borda = self._tr(self.est["crs"], c.crs()), None, self._moldura_exata(c.crs())
        exato, postos, sem = {}, collections.Counter(), []
        camadas = [x for l in "RFHAO" for x in self._camadas_de(l)] + [c for c, l in self._mascaras_abertas() if l]  # sem o delimitador de água, o contorno do polígono faz o papel dele
        for k, x in self.est["delim"].items():
            for q in {tuple(x["pts"][0]), tuple(x["pts"][-1])}:
                g = t.transform(QgsPointXY(*q))
                if self._borda(q) < .05:
                    exato[q] = borda.nearestPoint(QgsGeometry.fromPointXY(g)).asPoint()
                    continue
                melhor = None
                for v in camadas:
                    tv = self._tr(self.est["crs"], v.crs())
                    p = tv.transform(QgsPointXY(*q))
                    r = tv.transformBoundingBox(QgsRectangle(q[0] - 1, q[1] - 1, q[0] + 1, q[1] + 1))
                    volta = self._tr(v.crs(), self.est["crs"])
                    for f in v.getFeatures(QgsFeatureRequest().setFilterRect(r)):
                        _, na, dep, _ = f.geometry().closestSegmentWithContext(p, 0.0)
                        m = volta.transform(na)
                        d = math.dist(q, (m.x(), m.y()))
                        if d < .05 and (melhor is None or d < melhor[0]):
                            melhor = (d, v, f, na, dep)
                if melhor is None:
                    continue  # toca só outro delimitador, que já tem o vértice
                _, v, f, na, dep = melhor
                vi = [f.geometry().vertexAt(i) for i in (dep - 1, dep)]
                perto = min(vi, key=lambda z: math.hypot(z.x() - na.x(), z.y() - na.y()))
                m = volta_m = self._tr(v.crs(), self.est["crs"])
                a, b = volta_m.transform(QgsPointXY(perto)), m.transform(na)
                if math.dist((a.x(), a.y()), (b.x(), b.y())) < .02:
                    na = QgsPointXY(perto)
                elif inserir:
                    if not v.isEditable() and not v.startEditing():
                        sem.append(dict(camada=v.name(), centro=r1(q)))
                        continue
                    v.beginEditCommand("Agente de vegetação: vértice no encontro")
                    v.insertVertex(na.x(), na.y(), f.id(), dep)
                    v.endEditCommand()
                    postos[v.id()] += 1
                else:
                    sem.append(dict(camada=v.name(), centro=r1(q)))
                exato[q] = self._tr(v.crs(), c.crs()).transform(na) if v.crs() != c.crs() else na
        return exato, postos, sem
    def _parte_nos(self):
        """Parte o delimitador onde outro delimitador chega e onde uma via ou rio o cruza: o DSGTools só reconhece o encontro em ponta de linha."""
        pontas = {tuple(x["pts"][i]) for x in self.est["delim"].values() for i in (0, -1)}
        self._limites()
        for k in list(self.est["delim"]):
            x = self.est["delim"][k]
            p, g = [tuple(q) for q in x["pts"]], linha(x["pts"])
            cruza = [tuple(z)[:2] for i in self._ilim.intersects(g.boundingBox()) for z in vertices(g.intersection(linha(self._lim[i][1])))]
            for z in cruza:
                if min(math.dist(z, p[0]), math.dist(z, p[-1])) > .1 and min(math.dist(z, q) for q in p) > .02:
                    i = min(range(len(p) - 1), key=lambda i: linha(p[i:i + 2]).distance(ponto(z)))
                    p.insert(i + 1, z)
            nos = [i for i in range(1, len(p) - 1) if p[i] in pontas or any(math.dist(p[i], z) <= .02 for z in cruza)]
            if not nos:
                continue
            for n, (a, b) in enumerate(zip([0] + nos, nos + [len(p) - 1])):
                if n == 0:
                    x["pts"] = [list(q) for q in p[a:b + 1]]
                else:
                    self.est["delim"][str(self.est["prox"])] = dict(x, pts=[list(q) for q in p[a:b + 1]])
                    self.est["prox"] += 1

    def _saidas(self):
        """[(camada, geometria em metros, atributos)]"""
        for x in self.est["delim"].values():  # vértice duplicado, do banco ou de um corte, sai aqui; as pontas ficam exatas
            p = x["pts"]
            q = [p[0]] + [b for a, b in zip(p, p[1:-1]) if math.dist(a, b) >= .02 and math.dist(b, p[-1]) >= .02] + [p[-1]]
            x["pts"] = [list(z) for z in q]
        out = [(DELIM, linha(x["pts"]), {}) for x in self.est["delim"].values()]
        for x in self._faces().values():
            if x["v"] != "mascara" and x["v"] is not None:
                at = dict(tipo=x["v"], sujeito_inundacao=x.get("inund"))
                out += [(CENTRO, ponto(dentro(x["g"])), at), (POLIG, x["g"], at)]
        out += [(TSI, x["g"], dict(visivel=SIM, observacao="; ".join(x["fontes"])[:255])) for x in self._tsi()]
        return out

    def gravar(self, mesmo_com_pendencias=False, salvar=False, vertices=True, poligonos=True):
        """Põe delimitadores, centroides e polígonos no banco. Por padrão deixa em edição, para o operador conferir e salvar. Regravar troca só o que o agente gravou.

        Cada polígono fechado pelas linhas recebe um centroide, com o tipo; o mesmo tipo dos dois lados de uma via são dois polígonos, como no workflow do DSGTools.
        vertices: põe na via, ferrovia ou rio o vértice em que o delimitador encosta (a forma não muda). poligonos=False não grava cobter_vegetacao_a.
        """
        if not self.est["destino"]:
            return dict(erro="Diga o banco em definir(banco=...) ou use criar_banco().")
        if self.est["imagem"] and (e := self._confere_imagem(self._camada(self.est["imagem"]), self.est.get("teste"))):
            return e
        if (osm := self._limites_de_osm()):
            return dict(erro=f"Geometria não oficial fechando polígono: {', '.join(osm)}. Tire essas camadas ou diga as certas em definir(linhas=...).")
        _, tsi_fora = self._tsi_do_banco()
        v, s = self.validar(), self.situacao()
        pend = {k: x for k, x in dict(erros=v["erros"], janelas_por_ver=s["janelas_por_ver"]).items() if x}
        pend, rev = self._divide(pend)
        if pend and not mesmo_com_pendencias:
            return dict(erro="Há pendências; resolva ou chame com mesmo_com_pendencias=True e diga por quê.", pendencias=pend, para_o_revisor=rev, exemplos=v["exemplos"][:8])
        por, cont, novos, aviso = collections.defaultdict(list), {}, {}, None
        self._parte_nos()
        for x in self._saidas():
            por[x[0]].append(x)
        if POLIG in self.est["destino"] and poligonos:
            meus = set(self.est["gravadas"].get(POLIG, []))
            dentro_, fora_ = self._poligonos_do_banco()
            # os que já estavam na área são refeitos junto; os que passam da moldura são do vizinho e ficam
            self.est["exclui_ids"][POLIG] = [[f, i] for f, i in dentro_ if i not in meus]
            if fora_:
                aviso = f"{len(fora_)} polígono(s) de {POLIG} passam da moldura e não foram tocados (fid {', '.join(map(str, fora_[:20]))}): confira a sobreposição ou refaça no DSGTools."
        if tsi_fora:
            aviso = " ".join(x for x in (aviso, f"{len(tsi_fora)} terreno(s) sujeito(s) a inundação ({TSI}) passam da moldura e não foram tocados (fid {', '.join(map(str, tsi_fora[:20]))}): confira a sobreposição.") if x)
        if self.est.get("teste"):
            aviso = " ".join(x for x in (aviso, "Teste com imagem da internet: não usar na produção.") if x)
        if TSI not in self.est["destino"] and self._tsi():
            aviso = " ".join(x for x in (aviso, s["aviso_tsi"]) if x)
        postos, sem = collections.Counter(), []
        for n in set(por) | set(self.est["gravadas"]) | set(self.est["exclui_ids"]):
            if n not in self.est["destino"]:
                continue
            if n == POLIG and not poligonos:
                novos[n] = self.est["gravadas"].get(n, [])
                continue
            c = self._camada(self.est["destino"][n])
            exato = {}
            if n == DELIM:
                exato, postos, sem = self._solda(c, vertices)
            if not c.isEditable() and not c.startEditing():
                return dict(erro=f"A camada {n} não aceita edição.")
            c.beginEditCommand("Agente de vegetação")
            # as do banco saem pelo fid, porque o campo id pode estar vazio ou repetido; o fid negativo, de feição não salva, muda ao salvar
            sai = self.est["exclui_ids"].get(n, [])
            ids = set(self.est["gravadas"].get(n, [])) | {i for f, i in sai if f < 0 and i not in ("", "NULL", "None")}
            fids = {f for f, _ in sai}
            if ids or fids:
                c.deleteFeatures([q.id() for q in c.getFeatures(QgsFeatureRequest().setFlags(QgsFeatureRequest.Flag.NoGeometry)) if q.id() in fids or str(q["id"]) in ids])
            t, nomes, fs = self._tr(self.est["crs"], c.crs()), c.fields().names(), []
            for _, g, at in por.get(n, []):
                if n == DELIM:
                    p = [tuple(q) for q in partes_linha(g)[0]]
                    g = QgsGeometry.fromPolylineXY([exato.get(q) or t.transform(QgsPointXY(*q)) for q in p])
                else:
                    g = QgsGeometry(g)
                    g.transform(t)
                    if n == TSI and not g.isGeosValid():
                        g = max((poligono(p) for p in partes_area(g.makeValid())), key=lambda z: z.area())
                if QgsWkbTypes.isMultiType(c.wkbType()):
                    g.convertToMultiType()
                q, u = QgsFeature(c.fields()), str(uuid.uuid4())
                q.setGeometry(g)
                for a, z in dict(at, id=u, geocodigo=u).items():
                    if a in nomes:
                        q.setAttribute(a, z if z is not None else NULL)
                fs.append(q)
                novos.setdefault(n, []).append(u)
            if fs and not c.addFeatures(fs):
                c.destroyEditCommand()
                return dict(erro=f"O QGIS recusou as feições em {n}.")
            c.endEditCommand()
            cont[n] = len(fs)
        vert = {self._camada(i).name(): q for i, q in postos.items()}
        antes = {i for i, c in QgsProject.instance().mapLayers().items() if isinstance(c, QgsVectorLayer) and c.isEditable()}
        rot = self.rotinas_finais(vertices)
        if not rot["rodou"]:
            aviso = " ".join(x for x in (aviso, rot["aviso"]) if x)
        elif not rot["ok"]:
            aviso = " ".join(x for x in (aviso, "As rotinas finais do DSGTools ainda apontam defeito: veja rotinas_finais." + ("" if vertices else " Com vertices=False, os vértices que faltam nas outras camadas não foram postos.")) if x)
        self._poe_duvidas()
        if salvar:
            tocadas = [i for i, c in QgsProject.instance().mapLayers().items() if isinstance(c, QgsVectorLayer) and c.isEditable() and i not in antes]
            for i in dict.fromkeys(list(postos) + [self.est["destino"][n] for n in cont] + tocadas):
                c = self._camada(i)
                if c.isEditable() and not c.commitChanges():
                    return dict(erro=f"Falha ao salvar {c.name()}.", detalhe=c.commitErrors())
        self.est.update(gravadas=novos, exclui_ids={})
        self._lim = None  # as vias podem ter ganhado vértices
        self._guardar("gravar", feicoes=cont, salvo=salvar, pendencias=pend)
        conf = self.conferir()
        return dict(feicoes=cont, salvo=salvar, pendencias=pend, para_o_revisor=rev, vertices_postos=vert, pontas_sem_vertice=sem, rotinas_finais=rot, conferencia=conf, relatorio=self._conta_ao_revisor(self.relatorio()["arquivo"]), **(dict(aviso=aviso) if aviso else {}))

    def _na_area(self, c, crs, valida=False):
        """Cópia em memória das feições da camada que tocam a área de trabalho e {fid da cópia: fid de origem}. valida=True conserta a cópia, porque a rotina de vértices do DSGTools para na primeira geometria inválida."""
        area, t = self._area().buffer(.05, 2), self._tr(c.crs(), self.est["crs"])
        r = self._tr(self.est["crs"], c.crs()).transformBoundingBox(area.boundingBox())
        m = QgsVectorLayer(f"{QgsWkbTypes.displayString(c.wkbType())}?crs={crs.authid()}", c.name(), "memory")
        fs, de = [], []
        for f in c.getFeatures(QgsFeatureRequest().setFilterRect(r).setNoAttributes()):
            g = QgsGeometry(f.geometry())
            g.transform(t)
            if g.isEmpty() or not g.intersects(area):
                continue
            g = QgsGeometry(f.geometry())
            if c.crs() != crs:
                g.transform(self._tr(c.crs(), crs))
            if valida:
                g.removeDuplicateNodes(1e-8 if crs.isGeographic() else .001)
                if not g.isGeosValid():
                    g = self._conserta(g)
            q = QgsFeature()
            q.setGeometry(g)
            fs.append(q)
            de.append(f.id())
        _, fs = m.dataProvider().addFeatures(fs)
        return m, {q.id(): i for q, i in zip(fs, de)}

    @staticmethod
    def _conserta(g):
        """Geometria válida do mesmo tipo; as lascas que o conserto solta são descartadas."""
        v = g.makeValid()
        if g.type() != QgsWkbTypes.GeometryType.PolygonGeometry:
            return v
        ps = [poligono(p) for p in partes_area(v)]
        maior = max((p.area() for p in ps), default=0)
        return QgsGeometry.collectGeometry([p for p in ps if p.area() > 1e-6 * maior])

    def rotinas_finais(self, vertices=True, corrigir=True):
        """Última etapa do executor: roda no DSGTools, na área de trabalho, a rotina de geometria inválida e a de vértice não compartilhado, corrige o que elas apontam e roda de novo.

        Geometria inválida ou vértice duplicado: corrige nas camadas de vegetação e de terreno sujeito a inundação; nas de outras subfases só tira vértice duplicado e informa o resto.
        Vértice não compartilhado: insere o vértice onde uma linha ou polígono da vegetação encosta em outra feição. A forma não muda (tolerância de 2 cm). vertices=False não toca nas camadas de outras subfases.
        """
        from qgis.core import QgsApplication
        algs = ("dsgtools:identifyandfixinvalidgeometries", "dsgtools:identifyunsharedvertexonintersectionsalgorithm", "dsgtools:identifyunsharedvertexonsharededgesalgorithm")
        if falta := [a for a in algs if not QgsApplication.processingRegistry().algorithmById(a)]:
            self.est["rotinas"] = dict(rodou=False, aviso="As rotinas finais do DSGTools NÃO rodaram: o complemento não está instalado ou ativo neste QGIS. Ative-o e chame rotinas_finais().")
            self._grava_estado()
            return dict(self.est["rotinas"], faltam=falta)
        import processing
        minhas = {n: self._camada(self.est["destino"][n]) for n in (DELIM, POLIG, TSI, CENTRO) if n in self.est["destino"]}
        crs = minhas[DELIM].crs()
        meus = {c.id() for c in minhas.values()}
        outras = {c.id(): c for c in [c for x in "RFHAO" for c in self._camadas_de(x)] + [c for c, _ in self._mascaras_abertas()] if c.id() not in meus}
        todas = list(outras.values()) + list(minhas.values())
        tol = 2e-7 if crs.isGeographic() else .02
        ida, area = self._tr(crs, self.est["crs"]), self._area().buffer(.05, 2)

        ordem = {c.id(): i for i, c in enumerate(todas)}  # a coordenada que vale é a das outras subfases, depois a do delimitador

        def edita(c, fid, g):
            if not c.isEditable() and not c.startEditing():
                return False
            c.beginEditCommand("Agente de vegetação: rotinas finais")
            ok = c.changeGeometry(fid, g)
            c.endEditCommand()
            return ok

        def invalidas():
            ruins, n = [], collections.Counter()
            for c in todas:
                m, de = self._na_area(c, crs)
                if not de:
                    continue
                for f in processing.run(algs[0], dict(INPUT=m, SELECTED=False, IGNORE_CLOSED=False, TYPE=False, FLAGS="memory:"))["FLAGS"].getFeatures():
                    p = f.geometry()
                    n[c.name()] += 1
                    # o apontamento traz o fid no texto; pela posição serve para qualquer versão do DSGTools
                    ruins += [(c, de[q.id()]) for q in m.getFeatures(QgsFeatureRequest().setFilterRect(p.boundingBox().buffered(tol)))]
            return ruins, n

        def soltos():
            """Pontos apontados na área, separados em: os que encostam na vegetação e os que são só de outras subfases."""
            fs = [(c, de[q.id()], q.geometry()) for c in todas if c.id() != minhas[CENTRO].id() for m, de in [self._na_area(c, crs, True)] for q in m.getFeatures()]
            ls, ps = [], []
            for c in todas:
                if c.id() != minhas[CENTRO].id():
                    m, de = self._na_area(c, crs, True)
                    if de:
                        (ls if m.geometryType() == QgsWkbTypes.GeometryType.LineGeometry else ps).append(m)
            pts = {}
            for alg, extra in ((algs[1], dict(INPUT_POINTS=[])), (algs[2], dict(SEARCH_RADIUS=tol))):
                for f in processing.run(alg, dict(INPUT_LINES=ls, INPUT_POLYGONS=ps, SELECTED=False, FLAGS="memory:", **extra))["FLAGS"].getFeatures():
                    p = f.geometry().asPoint() if not f.geometry().isMultipart() else f.geometry().asMultiPoint()[0]
                    if area.contains(QgsGeometry.fromPointXY(ida.transform(p))):
                        pts[(p.x(), p.y())] = p
            ind = QgsSpatialIndex()
            for i, (_, _, g) in enumerate(fs):
                q = QgsFeature(i)
                q.setGeometry(g)
                ind.addFeature(q)
            nossos, alheios = [], []
            for p in pts.values():
                pg = QgsGeometry.fromPointXY(p)
                perto = [i for i in ind.intersects(QgsRectangle(p.x() - tol, p.y() - tol, p.x() + tol, p.y() + tol)) if fs[i][2].distance(pg) <= tol]
                vs = [(ordem[fs[i][0].id()], d2, i, (v.x(), v.y())) for i in perto for v, _, _, _, d2 in [fs[i][2].closestVertex(p)] if d2 <= tol * tol]
                certo = QgsPointXY(*min(vs)[3]) if vs else p
                minhas_aqui = [i for i in perto if fs[i][0].id() in meus]
                # todas têm vértice ali e o nosso já é o que vale: o desencontro é entre as camadas de outras subfases
                resolvido = len(vs) == len(perto) and all(fs[i][2].closestVertex(certo)[4] == 0 for i in minhas_aqui) and all(not 0 < fs[i][2].closestVertex(certo)[4] <= (tol / 20) ** 2 for i in perto if i not in minhas_aqui)
                (nossos if minhas_aqui and not resolvido else alheios).append((certo, perto))
            return fs, nossos, alheios

        ruins, inv0 = invalidas()
        consertadas, limpas = 0, collections.Counter()
        if corrigir:
            for c, fid in {(c.id(), i): (c, i) for c, i in ruins}.values():
                if c.id() == minhas[CENTRO].id():
                    continue
                g = QgsGeometry(c.getFeature(fid).geometry())
                if c.id() not in meus:  # de outra subfase só sai o vértice duplicado; o resto é do agente dela
                    if vertices and g.removeDuplicateNodes(tol / 20) and edita(c, fid, g):
                        limpas[c.name()] += 1
                    continue
                if not g.removeDuplicateNodes(tol / 20) and g.isGeosValid():
                    continue  # vizinha do ponto apontado, sem defeito
                if not g.isGeosValid():
                    g = self._conserta(g)
                if not g.isEmpty():
                    consertadas += edita(c, fid, g)
        postos, ajustes, v0 = collections.Counter(), 0, None
        for volta in range(5):
            fs, nossos, alheios = soltos()
            if v0 is None:
                v0 = (len(nossos), len(alheios))
            if not nossos or not corrigir or volta == 4:
                break
            fazer, mudou = collections.defaultdict(list), False
            for p, perto in nossos:
                for i in perto:
                    fazer[i].append(p)
            for i, pts in fazer.items():
                c, fid, _ = fs[i]
                meu = c.id() in meus
                if not meu and not vertices:
                    continue
                g, n, a = QgsGeometry(c.getFeature(fid).geometry()), 0, 0
                t = self._tr(crs, c.crs()) if c.crs() != crs else None
                for p in pts:
                    p = t.transform(p) if t else p
                    _, k, _, _, d2 = g.closestVertex(p)
                    if d2 == 0:
                        continue
                    if d2 <= tol * tol:
                        if meu or d2 <= (tol / 20) ** 2:  # a mesma coordenada, só que com arredondamento diferente; nas outras subfases, só até 1 mm
                            a += g.moveVertex(p.x(), p.y(), k)
                        continue
                    d2, _, dep, _ = g.closestSegmentWithContext(p, 0.0)
                    if 0 <= d2 <= tol * tol:
                        z = QgsPoint(p)
                        if g.constGet().is3D():
                            u, w = g.vertexAt(dep - 1), g.vertexAt(dep)
                            f = u.distance(z) / (u.distance(w) or 1)
                            z = QgsPoint(p.x(), p.y(), u.z() + f * (w.z() - u.z()))
                        n += g.insertVertex(z, dep)
                if not n and not a:
                    continue
                if meu:
                    g.removeDuplicateNodes(tol / 20)
                if edita(c, fid, g):
                    postos[c.name()] += n
                    ajustes += a
                    mudou = True
            if not mudou:
                break
        _, inv1 = invalidas() if corrigir else (0, inv0)
        nomes = {c.name() for c in minhas.values()}

        def parte(n, minha):
            return {k: q for k, q in n.items() if (k in nomes) == minha}
        r = dict(rodou=True, geometria_invalida=dict(antes=sum(parte(inv0, True).values()), feicoes_corrigidas=consertadas, depois=sum(parte(inv1, True).values()), vertice_duplicado_tirado_de_outras_subfases=dict(limpas), em_camadas_de_outras_subfases=parte(inv1, False)),
                 vertice_nao_compartilhado=dict(antes=v0[0], vertices_inseridos=dict(postos), coordenadas_igualadas=ajustes, depois=len(nossos), so_entre_camadas_de_outras_subfases=len(alheios), onde_nas_outras=[r1((q.x(), q.y())) for q in (ida.transform(p) for p, _ in alheios[:20])]))
        if nossos:
            r["vertice_nao_compartilhado"]["onde"] = [r1((q.x(), q.y())) for q in (ida.transform(p) for p, _ in nossos[:20])]
        r["ok"] = not r["geometria_invalida"]["depois"] and not nossos
        self.est["rotinas"] = r
        self._lim = None
        self._grava_estado()
        return r

    def _poligonos_do_banco(self, camada=POLIG):
        """Polígonos da camada no banco: ([(fid, id)] dos que estão na área, [fid] dos que passam da moldura)."""
        c, area, a, b = self._camada(self.est["destino"][camada]), self._area(), [], []
        t = self._tr(c.crs(), self.est["crs"])
        for f in c.getFeatures():
            g = QgsGeometry(f.geometry())
            g.transform(t)
            if g.isEmpty() or g.intersection(area).area() < 1:
                continue
            if g.difference(area).area() > max(5, 1e-6 * area.area()):
                b.append(f.id())
            else:
                a.append((f.id(), str(f["id"])))
        return a, b
    def conferir(self, dsgtools=False):
        """Remonta os polígonos do que está no banco, sem tolerância nenhuma, como faz o DSGTools: linhas no sistema da camada, faces, centroides.

        dsgtools=True roda também os algoritmos oficiais, se o complemento estiver instalado.
        """
        self._limites()
        cd, cc = (self._camada(self.est["destino"][n]) for n in (DELIM, CENTRO))
        crs, ls = cd.crs(), []
        b = self._area().boundingBox().buffered(5)

        def le(c):
            t = self._tr(c.crs(), crs)
            for f in c.getFeatures(QgsFeatureRequest().setFilterRect(self._tr(self.est["crs"], c.crs()).transformBoundingBox(b))):
                g = QgsGeometry(f.geometry())
                if c.crs() != crs:
                    g.transform(t)
                yield g
        for c in [cd] + [c for x in "RFHAO" for c in self._camadas_de(x)]:
            ls += list(le(c))
        for c, letra in self._mascaras_abertas():
            if letra:
                ls += [contorno(g) for g in le(c)]
        u = QgsGeometry.unaryUnion(ls + [self._moldura_exata(crs)])
        volta, area = self._tr(crs, self.est["crs"]), self._area()
        fs = []
        for g in QgsGeometry.polygonize([linha(p) for p in partes_linha(u)]).asGeometryCollection():
            g.transform(volta)
            c = g.pointOnSurface()
            if area.contains(c) and not any(m.contains(c) for m in self._masc):
                fs.append(g)
        ind, n, tipo = G.indice(fs), collections.Counter(), collections.defaultdict(set)
        t, fora = self._tr(cc.crs(), self.est["crs"]), 0
        for f in cc.getFeatures():
            g = QgsGeometry(f.geometry())
            g.transform(t)
            if not g.intersects(area):
                continue
            i = next((i for i in ind.intersects(g.boundingBox()) if fs[i].contains(g)), None)
            if i is None:
                fora += 1
            else:
                n[i] += 1
                tipo[i].add(limpo(f["tipo"]))
        folga = max(5, 1e-6 * area.area(), .004 * self._borda_g.length())  # a moldura reta em graus arqueia alguns milímetros em metros
        sem = [i for i in range(len(fs)) if not n[i] and fs[i].area() > 1]
        r = dict(faces=len(fs), centroides=sum(n.values()) + fora, sem_centroide=len(sem), centroides_repetidos=sum(v - 1 for v in n.values() if v > 1), faces_com_tipos_diferentes=sum(len(x) > 1 for x in tipo.values()), centroides_fora=fora,
                 area_ha=round(sum(fs[i].area() for i in n if n[i]) / 1e4, 1))
        if sem:
            r["onde_falta"] = [r1(dentro(fs[i])) for i in sem[:10]]
        r["ok"] = not (sem or r["centroides_repetidos"] or r["faces_com_tipos_diferentes"] or fora)
        if POLIG in self.est["destino"] and (pol := [(f, g.intersection(area), a) for f, g, a in self._le_poligonos(self._camada(self.est["destino"][POLIG])) if g.intersection(area).area() > 1]):
            tudo, por = G.une([g for _, g, _ in pol]), G.une([fs[i] for i in n if n[i]])
            difere = sum(1 for _, g, a in pol for i in ind.intersects(g.boundingBox()) if n[i] and g.contains(fs[i].pointOnSurface()) and tipo[i] != {a["tipo"]})
            r["poligonos"] = dict(feicoes=len(pol), sobrepostos_m2=round(sum(g.area() for _, g, _ in pol) - tudo.area()), diferenca_m2=round(tudo.symDifference(por).area()), tipo_diferente_do_centroide=difere)
            r["ok"] = r["ok"] and not difere and max(r["poligonos"]["sobrepostos_m2"], r["poligonos"]["diferenca_m2"]) <= folga
        if TSI in self.est["destino"]:
            c = self._camada(self.est["destino"][TSI])
            t, gs, vis, inv = self._tr(c.crs(), self.est["crs"]), [], 0, 0
            for f in c.getFeatures():
                g = QgsGeometry(f.geometry())
                g.transform(t)
                if g.intersection(area).area() > 1:
                    gs.append(g.intersection(area))
                    inv += not f.geometry().isGeosValid() or len(partes_area(g)) != 1
                    vis += str(limpo(f["visivel"])) not in ("1", "2")
            tudo, quero = G.une(gs), G.une([x["g"] for x in self._tsi()])
            ha = 0 if tudo.isEmpty() else tudo.area()
            r["terreno_sujeito_a_inundacao"] = dict(feicoes=len(gs), ha=round(ha / 1e4, 1), sobrepostos_m2=round(sum(g.area() for g in gs) - ha), invalidos=inv, visivel_a_preencher=vis,
                                                    diferenca_m2=round(tudo.symDifference(quero).area() if not (tudo.isEmpty() or quero.isEmpty()) else ha + (0 if quero.isEmpty() else quero.area())))
            r["ok"] = r["ok"] and not inv and not vis and max(r["terreno_sujeito_a_inundacao"]["sobrepostos_m2"], r["terreno_sujeito_a_inundacao"]["diferenca_m2"]) <= folga
        if dsgtools:
            try:
                r["dsgtools"] = self._dsgtools(cd, cc)
            except Exception as x:  # o algoritmo oficial para na primeira geometria inválida
                r["dsgtools"] = f"O DSGTools parou: {str(x).strip().splitlines()[-1][:300]}"
        return r

    def _le_poligonos(self, c):
        """[(fid, geometria em metros, atributos)]"""
        t, out = self._tr(c.crs(), self.est["crs"]), []
        for f in c.getFeatures():
            g = QgsGeometry(f.geometry())
            g.transform(t)
            if not g.isEmpty() and g.intersects(self._area()):
                out.append((f.id(), g, dict(tipo=limpo(f["tipo"]))))
        return out

    def _dsgtools(self, cd, cc):
        from qgis.core import QgsApplication
        alg = "dsgtools:buildpolygonsfromcenterpointsandboundariesalgorithm"
        if not QgsApplication.processingRegistry().algorithmById(alg):
            return "O DSGTools não está instalado ou ativo neste QGIS."
        import processing
        mold = QgsVectorLayer(f"Polygon?crs={GEO}", "moldura", "memory")
        f = QgsFeature()
        f.setGeometry(QgsGeometry.fromWkt(self.est["area"]))
        mold.dataProvider().addFeatures([f])
        lim = [c for x in "RFHAO" for c in self._camadas_de(x) if c.featureCount()]
        negra = [n for n in cc.fields().names() if n not in ("tipo", "sujeito_inundacao")]
        r = processing.run(alg, dict(INPUT_CENTER_POINTS=cc, ATTRIBUTE_BLACK_LIST=negra, BOUNDARY_LINE_LAYER=cd, CONSTRAINT_LINE_LAYERS=lim, CONSTRAINT_POLYGON_LAYERS=[c for c, _ in self._mascaras_abertas()],
                                     GEOGRAPHIC_BOUNDARY=mold, MERGE_OUTPUT_POLYGONS=False, CHECK_INVALID_GEOMETRIES_ON_OUTPUT_POLYGONS=True, CHECK_UNUSED_BOUNDARY_LINES=True, SUPPRESS_AREA_WITHOUT_CENTROID_FLAG=False,
                                     GROUP_BY_SPATIAL_PARTITION=False, OUTPUT_POLYGONS="memory:", INVALID_POLYGON_LOCATION="memory:", UNUSED_BOUNDARY_LINES="memory:", FLAGS="memory:"))
        soltas = processing.run("dsgtools:identifydangles", dict(INPUT=cd, SELECTED=False, INPUT_IS_BOUDARY_LAYER=True, TOLERANCE=1e-5, LINEFILTERLAYERS=lim, POLYGONFILTERLAYERS=[],
                                                                 IGNORE_DANGLES_ON_UNSEGMENTED_LINES=False, GEOGRAPHIC_BOUNDARY=mold, FLAGS="memory:"))["FLAGS"]
        t, ha = self._tr(cc.crs(), self.est["crs"]), collections.Counter()
        borda = self._moldura_exata(cd.crs()).buffer(1e-6 if cd.crs().isGeographic() else .1, 2)  # a ponta que termina na moldura não é solta
        for f in r["OUTPUT_POLYGONS"].getFeatures():
            g = QgsGeometry(f.geometry())
            g.transform(t)
            ha[self._dominio.get(str(f["tipo"]), str(f["tipo"]))] += g.area() / 1e4
        return dict(poligonos=r["OUTPUT_POLYGONS"].featureCount(), ha={k: round(v, 1) for k, v in ha.items()}, total_ha=round(sum(ha.values()), 1), delimitadores_nao_utilizados=r["UNUSED_BOUNDARY_LINES"].featureCount(),
                    poligonos_invalidos=r["INVALID_POLYGON_LOCATION"].featureCount(), sem_centroide_ou_em_conflito=r["FLAGS"].featureCount(), pontas_soltas=sum(not f.geometry().intersects(borda) for f in soltas.getFeatures()))

    # ============================================================= corretor
    def carregar_do_destino(self):
        """Modo corretor: traz do banco delimitadores e centroides da área, para corrigir com as mesmas ferramentas."""
        self.est["so_flags"] = True
        self._antes()
        area, exc, cent = self._area(), {}, []
        perto = area.buffer(.5, 4)
        self.est.update(delim={}, prox=1, decisoes=[], faces={}, prox_face=1, gravadas={}, justificados=[], regioes={}, prox_regiao=1, tsi={}, prox_tsi=1)
        if os.path.exists(self._arq("regioes.npy")):
            os.remove(self._arq("regioes.npy"))
        for n in (DELIM, CENTRO):
            c = self._camada(self.est["destino"][n])
            t = self._tr(c.crs(), self.est["crs"])
            for f in c.getFeatures():
                g = QgsGeometry(f.geometry())
                g.transform(t)
                if g.isEmpty() or not g.intersects(perto):
                    continue
                exc.setdefault(n, []).append([f.id(), str(f["id"])])
                if n == DELIM:
                    for p in partes_linha(g):
                        self.est["delim"][str(self.est["prox"])] = dict(pts=[list(q) for q in p], origem="banco", motivo="do banco", fid=f.id())
                        self.est["prox"] += 1
                else:
                    for q in g.asMultiPoint() if g.isMultipart() else [g.asPoint()]:
                        cent.append(dict(p=[q.x(), q.y()], v=limpo(f["tipo"]), inund=limpo(f["sujeito_inundacao"]), motivo="centroide do banco", fonte="banco"))
        self.est.update(exclui_ids=exc, decisoes=cent)
        self._fa = self._ts = None
        sim = [d for d in cent if d["inund"] == SIM]
        for d in sim:  # o Sim do banco não pode criar terreno antes de ler o que já existe
            d["inund"] = NAO
        ts, _ = self._tsi_do_banco()
        for d in sim:
            d["inund"] = SIM
        self._fa = self._ts = None
        self._guardar("carregar_do_destino", delimitadores=len(self.est["delim"]), centroides=len(cent), terrenos_fora_de_brejo=len(ts))
        return self.situacao()

    def flags(self):
        """Modo corretor: apontamentos do revisor ainda abertos, com a posição para ver() e as faces e delimitadores mais próximos."""
        out, f = [], self._faces()
        for s in "pla":
            for c in QgsProject.instance().mapLayersByName(f"aux_revisao_{s}"):
                t = self._tr(c.crs(), self.est["crs"])
                for x in c.getFeatures():
                    if limpo(x["corrigido"]) in (1, True):
                        continue
                    g = QgsGeometry(x.geometry())
                    g.transform(t)
                    q = (g.pointOnSurface() if s != "l" else g.interpolate(g.length() / 2)).asPoint()
                    p = ponto((q.x(), q.y()))
                    out.append(dict(camada=c.name(), fid=x.id(), descricao=limpo(x["descricao"]), observacao=limpo(x["observacao"]), centro=r1((q.x(), q.y())),
                                    face=next((k for k, y in f.items() if y["g"].contains(p)), None),
                                    delimitador=min(((round(linha(y["pts"]).distance(p), 1), int(k)) for k, y in self.est["delim"].items()), default=(None, None))[1]))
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
        """Por camada e atributo: quantos centroides preenchidos, valores e de onde vieram."""
        l, out = [x for x in self._faces().values() if x["v"] not in (None, "mascara")], []
        for a in self.modelo["camadas"][CENTRO]["atributos"]:
            k = "v" if a["nome"] == "tipo" else "inund"
            v = [x for x in l if x.get(k) is not None]
            val = collections.Counter(a["valores"].get(str(x[k]), str(x[k])) for x in v)
            fon = collections.Counter(x.get("fonte") if k == "v" else x.get("fonte_inund") or ("valor inicial" if x[k] == NAO else x.get("fonte")) for x in v)
            out.append(dict(camada=CENTRO, atributo=a["nome"], preenchidas=len(v), vazias=len(l) - len(v), valores=", ".join(f"{x} ({n})" for x, n in val.most_common()) or "-",
                            fontes=", ".join(f"{x}: {n}" for x, n in fon.most_common()) or "-"))
        l = self._tsi()
        for n, v, f in (("visivel", "Sim", "valor padrão"), ("observacao", None, "origem do terreno")):
            c = collections.Counter(v or "; ".join(x["fontes"]) for x in l)
            out.append(dict(camada=TSI, atributo=n, preenchidas=len(l), vazias=0, valores=", ".join(f"{x} ({k})" for x, k in c.most_common()) or "-", fontes=f"{f}: {len(l)}" if l else "-"))
        return out

    def resumo(self):
        """Medidas para o relato: por tipo, polígonos, manchas e hectares; de que é feito o contorno."""
        a, f, por = self._area().area(), self._faces(), {}
        for x in f.values():
            if x["v"] not in (None, "mascara"):
                d = por.setdefault(x["v"], dict(poligonos=0, manchas=0, ha=0.0))
                d["poligonos"] += 1
                d["ha"] += x["m2"] / 1e4
        for m in self._manchas():
            por[m["v"]]["manchas"] += 1
        lim, total = collections.Counter(), 0
        g = [contorno(x["g"]) for x in f.values() if x["v"] not in (None, "mascara")]
        if g:
            resto = G.une(g)
            total = resto.length()
            for nome, gs in [("moldura", [self._borda_g]), ("delimitador", [linha(x["pts"]) for x in self.est["delim"].values()])] + [(NOMES[z], [linha(p) for l, p in self._limites() if l == z]) for z in "RFHAO"]:
                if gs and not resto.isEmpty():
                    r = resto.difference(G.une([q.buffer(.1, 2) for q in gs]))
                    lim[nome] += resto.length() - r.length()
                    resto = r
        ts = self._tsi(True)
        brejo = sum(x["m2"] for x in f.values() if x["v"] in self.par["tsi"]["valor"]["tipos"]) / 1e4
        tsi = dict(terrenos=sum(not x["pequeno"] for x in ts), ha=round(sum(x["m2"] for x in ts if not x["pequeno"]) / 1e4, 1), ha_de_brejo_ou_pantano=round(brejo, 1), menores_que_o_minimo=sum(x["pequeno"] for x in ts))
        return dict(terreno_sujeito_a_inundacao=tsi, area_km2=round(a / 1e6, 2), vegetacao_km2=round(sum(d["ha"] for d in por.values()) / 100, 2), mascara_km2=round(sum(x["m2"] for x in f.values() if x["v"] == "mascara") / 1e6, 2),
                    por_tipo={self._dominio.get(str(t), str(t)): dict(d, ha=round(d["ha"], 1)) for t, d in sorted(por.items(), key=lambda x: -x[1]["ha"])}, centroides=sum(d["poligonos"] for d in por.values()),
                    delimitadores=len(self.est["delim"]), km_delimitador=round(sum(comprimento(x["pts"]) for x in self.est["delim"].values()) / 1000, 2), contorno_km=round(total / 1000, 2),
                    contorno_pct={k: round(100 * v / total) for k, v in lim.items() if v > 1} if total else {}, decididas_por=dict(collections.Counter(x.get("fonte") for x in f.values() if x["v"] not in (None, "mascara"))))

    def relatorio(self):
        """relatorio.md na pasta de trabalho."""
        v, r, s = self.validar(False), self.resumo(), self.situacao()
        t = ["# Relatório da extração de vegetação", ""] + (["**TESTE: imagem da internet. Este resultado não serve para produção.**", ""] if self.est.get("teste") else []) + [ f'Modelo: {s["modelo"]}. Escala: 1:{self.escala:,}'.replace(",", ".") + f'. Sistema de trabalho: {self.est["crs"]}. Área: {dec(r["area_km2"], 2)} km². Bioma informado: {self.est["bioma"] or "não informado"}.',
             f'Janelas conferidas: {s["janelas"] - s["janelas_por_ver"]} de {s["janelas"]}.', "", "## Resultado", "", "| Tipo | Polígonos | Manchas contínuas | Hectares |", "|---|---|---|---|"]
        t += [f'| {k} | {x["poligonos"]} | {x["manchas"]} | {dec(x["ha"])} |' for k, x in r["por_tipo"].items()]
        t += ["", f'- Vegetação e terreno exposto: {dec(r["vegetacao_km2"], 2)} km². Água, área edificada e área sem dados: {dec(r["mascara_km2"], 2)} km².', f'- Centroides: {r["centroides"]}, um em cada polígono.',
              f'- Delimitadores: {r["delimitadores"]}, {dec(r["km_delimitador"], 2)} km.', "- Contorno dos polígonos: " + ", ".join(f"{k} {x}%" for k, x in r["contorno_pct"].items()) + ".",
              "- Tipo decidido por: " + ", ".join(f"{k}: {n}" for k, n in r["decididas_por"].items()) + ".",
              "", "## Atributos", "", "| Camada | Atributo | Preenchidas | Vazias | Valores | De onde veio |", "|---|---|---|---|---|---|"]
        t += [f'| {x["camada"]} | {x["atributo"]} | {x["preenchidas"]} | {x["vazias"]} | {x["valores"]} | {x["fontes"]} |' for x in self.tabela_atributos()]
        mot = collections.defaultdict(lambda: [0, 0.0])
        for x in self._faces().values():
            if x["v"] not in (None, "mascara"):
                m = mot[(self._dominio.get(str(x["v"]), x["v"]), x.get("motivo"), x.get("fonte"))]
                m[0] += 1
                m[1] += x["m2"] / 1e4
        t += ["", "## Por que cada tipo", "", "| Tipo | Motivo | Fonte | Polígonos | Hectares |", "|---|---|---|---|---|"]
        t += [f"| {a} | {b} | {c} | {n} | {dec(h)} |" for (a, b, c), (n, h) in sorted(mot.items(), key=lambda x: (str(x[0][0]), -x[1][1]))]
        t += ["", "## Terreno sujeito a inundação", "", "| Origem | Hectares | Hidrografia |", "|---|---|---|"]
        for x in sorted(self._tsi(), key=lambda x: -x["m2"]):
            d = self._longe_da_agua(x["g"])
            t.append(f'| {"; ".join(x["fontes"])} | {dec(x["m2"] / 1e4)} | {"junto" if not d else f"a {d:.0f} m" if d < 9999 else "não há na área"} |')
        t += ["", "Onde há brejo ou pântano há terreno sujeito a inundação; as partes encostadas formam um polígono só."] + [f'- T{n}: {x["motivo"]}. Fonte: {x["fonte"]}.' for n, x in self.est["tsi"].items()]
        t += [f'- Ficou de fora, menor que o mínimo: {x["m2"]:.0f} m² em {r1(dentro(x["g"]))}.' for x in self._tsi(True) if x["pequeno"]]
        t += ["", "## Validação", "", f'Erros: {v["erros"]}. A confirmar: {v["incomuns"]}.', ""] + [f'- {x["tipo"]}: {x["descricao"]} em {x["centro"]}' for x in v["exemplos"]]
        t += [f'- Justificado em {r1(x["p"])}: {x["motivo"]}' for x in self.est["justificados"]]
        if q := self.est.get("rotinas"):
            t += ["", "## Rotinas finais do DSGTools", ""]
            if not q["rodou"]:
                t.append(q["aviso"])
            else:
                i, u = q["geometria_invalida"], q["vertice_nao_compartilhado"]
                t += ["| Rotina | Apontamentos antes | O que foi corrigido | Apontamentos depois |", "|---|---|---|---|",
                      f'| Geometria inválida ou vértice duplicado | {i["antes"]} | {i["feicoes_corrigidas"]} feições | {i["depois"]} |',
                      f'| Vértice não compartilhado | {u["antes"]} | {sum(u["vertices_inseridos"].values())} vértices inseridos, {u["coordenadas_igualadas"]} coordenadas igualadas | {u["depois"]} |', ""]
                t += [f"- Vértice duplicado tirado de {k}; feições: {n}." for k, n in i["vertice_duplicado_tirado_de_outras_subfases"].items()]
                t += [f"- Vértices inseridos em {k}: {n}." for k, n in u["vertices_inseridos"].items() if n]
                if i["em_camadas_de_outras_subfases"] or u["so_entre_camadas_de_outras_subfases"]:
                    t.append(f'- Ficam para os agentes dessas subfases: {sum(i["em_camadas_de_outras_subfases"].values())} geometrias inválidas e {u["so_entre_camadas_de_outras_subfases"]} vértices não compartilhados entre as camadas delas, perto de ' + (", ".join(map(str, u["onde_nas_outras"][:10])) or "-") + ".")
        t += ["", "## Observações das janelas", ""] + ([f"- {k}: {x}" for k, x in self.est["vistas"].items() if x != "conferida"] or ["Nenhuma."])
        t += ["", "## Passos", ""] + [f'- {x.get("hora", "")} {x["acao"]}: ' + ", ".join(f"{k}={str(z)[:120]}" for k, z in x.items() if k not in ("hora", "acao")) for x in self.est["registro"]]
        with open(self._arq("relatorio.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(t) + "\n")
        return dict(arquivo=self._arq("relatorio.md"), erros=v["erros"])

    def _mostra(self):
        """Espelho do trabalho, para o operador acompanhar na tela."""
        if not self.est["crs"]:
            return
        self._memoria("Vegetação: delimitadores em trabalho", "LineString", self.est["crs"], ["id", "origem"], [(linha(x["pts"]), [k, x["origem"]]) for k, x in self.est["delim"].items()], "#ff2fd0", 0.7)
        if self.est["decisoes"]:
            self._memoria("Vegetação: faces em trabalho", "Polygon", self.est["crs"], ["id", "tipo", "motivo"],
                          [(x["g"], [k, self._dominio.get(str(x["v"])), x.get("motivo")]) for k, x in self._faces().items() if x["v"] not in (None, "mascara")], "#2fa050", 0.4)
            self._memoria("Vegetação: terreno sujeito a inundação em trabalho", "Polygon", self.est["crs"], ["ha", "origem"], [(x["g"], [dec(x["m2"] / 1e4), "; ".join(x["fontes"])]) for x in self._tsi()], "#4d7dff", 0.4)
