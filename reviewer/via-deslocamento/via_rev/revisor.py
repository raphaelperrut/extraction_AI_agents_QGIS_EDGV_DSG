# -*- coding: utf-8 -*-
"""Revisor de via de deslocamento: confere vetores e atributos e só escreve flags em aux_revisao_p, _l e _a.

A camada de vias é aberta apenas para leitura. Nada aqui chama startEditing() nela.
"""
import collections
import datetime
import hashlib
import json
import math
import os
import re
import urllib.parse
import uuid

import numpy as np
from qgis.core import (
    QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsExpression, QgsExpressionContext, QgsExpressionContextUtils,
    QgsFeature, QgsFeatureRequest, QgsField, QgsFields, QgsGeometry, QgsPointXY, QgsProject, QgsRasterLayer, QgsRectangle,
    QgsVectorFileWriter, QgsVectorLayer, QgsWkbTypes, NULL)
from qgis.PyQt.QtCore import QMetaType, QRectF
from qgis.PyQt.QtGui import QColor, QFont, QImage, QPainter, QPen

from . import checagens as C
from . import tracado as D
from . import nomes as N
from .fonte import Fonte
from .imagem import Imagem, _texto
from .rapido import Rapido
from .transportes import CAMADAS as OUTRAS, OBRAS, Transportes, ordem

AQUI = os.path.dirname(os.path.abspath(__file__))
CAMADA = "infra_via_deslocamento_l"
GEO = "EPSG:4674"
GOOGLE = "type=xyz&url=https://mt1.google.com/vt/lyrs%3Ds%26x%3D{x}%26y%3D{y}%26z%3D{z}&zmin=0&zmax=20"
MARCA = "via_rev"
TIPOS = {"p": "Point", "l": "LineString", "a": "Polygon"}


def _json(nome):
    with open(os.path.join(AQUI, "dados", nome), encoding="utf-8") as f:
        return json.load(f)

SEM_GOOGLE = "Imagem do Google só em teste. Na produção, use a ortoimagem local ou o WMS carregado no projeto."


def _limpo(v):
    return None if v is None or v == NULL else v


class Revisor(Rapido, Imagem, Fonte, Transportes):
    """Uma revisão: uma área, uma imagem, uma camada de vias. O estado fica na pasta."""

    def __init__(self, pasta, escala=None):
        self.pasta = os.path.abspath(pasta)
        os.makedirs(self.pasta, exist_ok=True)
        self.par, self.modelos, self._transp = _json("parametros.json"), _json("modelo_via.json"), _json("modelo_transportes.json")
        self._mod_transp = {}
        self.escala = escala or self.par["escala_padrao"]
        self.est = dict(area=None, crs=None, imagem=None, vias=None, revisao={}, modelo="2.0", moldura=True, subfase=None, resumo_vias=None,
                        ap=[], prox=1, vistas={}, atributos_vistos=[], outras={}, registro=[])
        self.vias, self.outras, self.contexto = {}, {}, {}
        self.sem_geometria = []
        self._cache = None
        if os.path.exists(self._arq("revisao.json")):
            with open(self._arq("revisao.json"), encoding="utf-8") as f:
                self.est.update(json.load(f))
            self.escala = escala or self.est.get("escala", self.escala)
            if self.est["vias"] and QgsProject.instance().mapLayer(self.est["vias"]):
                self._carrega()

    # ============================================================== estado
    def _arq(self, nome):
        return os.path.join(self.pasta, nome)

    def _guardar(self, acao=None, **dados):
        if acao:
            self.est["registro"].append(dict(hora=datetime.datetime.now().isoformat(timespec="seconds"), acao=acao, **dados))
        self.est["escala"] = self.escala
        tmp = self._arq("revisao.json.tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.est, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self._arq("revisao.json"))

    @property
    def modelo(self):
        return self.modelos[self.est["modelo"]]

    @property
    def transportes(self):
        """Modelagem das demais camadas de transporte."""
        if self.est["modelo"] not in self._mod_transp:
            m = self._transp[self.est["modelo"]]
            self._mod_transp[self.est["modelo"]] = dict(camadas={n: dict(atributos=c["atributos"], tipos=c.get("tipos_do_agente"),
                regras=[dict(atributo=r["atributo"], regra=r["expressao"], descricao=r["descricao"], tipo_estilo=r["estilo"]) for r in m["regras_oficiais"] if n in r["camadas"]])
                for n, c in m["classes"].items()})
        return self._mod_transp[self.est["modelo"]]

    def minimo(self, nome):
        return self.par[nome]["valor"] * self.escala / 1000.0

    def _camada(self, ref):
        if hasattr(ref, "id"):
            return ref
        p = QgsProject.instance()
        l = [p.mapLayer(ref)] if ref and p.mapLayer(ref) else p.mapLayersByName(ref or "")
        if not l:
            raise ValueError(f"Camada não encontrada no projeto: {ref}")
        return l[0]

    def _tr(self, de, para):
        de, para = (QgsCoordinateReferenceSystem(x) if isinstance(x, str) else x for x in (de, para))
        return QgsCoordinateTransform(de, para, QgsProject.instance())

    def _area(self):
        g = QgsGeometry.fromWkt(self.est["area"]).densifyByDistance(0.0005)
        g.transform(self._tr(GEO, self.est["crs"]))
        return g

    def _prepara_area(self):
        if self._cache is None:
            a = self._area()
            m = QgsGeometry.createGeometryEngine(a.constGet())
            m.prepareGeometry()
            self._cache = (a, m, QgsGeometry(a.constGet().boundary()))
        return self._cache

    def _dentro(self, p):
        g = QgsGeometry.fromPointXY(QgsPointXY(*p))  # a variável segura a geometria enquanto o motor a lê
        return self._prepara_area()[1].contains(g.constGet())

    def _borda(self, p):
        return self._prepara_area()[2].distance(QgsGeometry.fromPointXY(QgsPointXY(*p)))

    # ============================================================ preparo
    @staticmethod
    def _do_google(c):
        """A camada vem do Google? Olha o endereço e, se for um .xml ou .vrt local, o que ele aponta."""
        s = urllib.parse.unquote(c.source())
        arq = s.split("|")[0]
        if arq.lower().endswith((".xml", ".vrt")) and os.path.isfile(arq):
            with open(arq, encoding="utf-8", errors="ignore") as f:
                s += f.read(200000)
        return bool(re.search(r"https?://[^/\s]*(google|gstatic)", s, re.I))

    def _imagem(self):
        """A imagem em uso. Fora do modo de teste, a do Google é recusada."""
        if not self.est["imagem"]:
            raise ValueError("Falta a imagem: carregue no QGIS a ortoimagem local ou o WMS e informe em definir(imagem=...).")
        c = self._camada(self.est["imagem"])
        if self._do_google(c) and not self.est.get("teste"):
            raise ValueError(SEM_GOOGLE)
        return c

    def imagem_google(self, teste=False):
        """Só para teste e demonstração: carrega o Google Satellite. Na produção a imagem é a local ou o WMS do projeto."""
        if not teste:
            return dict(erro=SEM_GOOGLE)
        c = QgsRasterLayer(GOOGLE, "Google Satellite", "wms")
        if not c.isValid():
            return dict(erro="Não foi possível abrir o Google Satellite.")
        QgsProject.instance().addMapLayer(c)
        self.est.update(imagem=c.id(), teste=True)
        self._guardar("imagem_google", teste=True)
        return dict(camada=c.id(), aviso="Modo de teste: não use este resultado na produção.")

    def definir(self, vias=CAMADA, imagem=None, area=None, subfase_id=None, teste=False):
        """Diz o que revisar.

        vias, imagem: nome ou id da camada. area: nome da camada de moldura (usa a seleção, se houver),
        [xmin, ymin, xmax, ymax] em graus, ou "tela". Com "tela" não há moldura: ponta na beirada da tela não é erro.
        subfase_id: número da subfase, se o projeto usar; vai para o campo da flag.
        imagem: ortoimagem local ou WMS já carregado no projeto. Imagem do Google só com teste=True.
        """
        c = self._camada(vias)
        nomes = {f.name() for f in c.fields()}
        falta = [a["nome"] for a in self.modelos["1.4"]["atributos"] if a["nome"] not in nomes]
        if falta:
            return dict(erro="A camada de vias não segue a EDGV Topo 1.4 nem 2.0.", campos_ausentes=falta)
        # reabrir o banco em outro projeto muda o id da camada, mas a revisão é a mesma
        if c.id() != self.est["vias"] and c.source() != self.est.get("fonte"):
            self.est.update(ap=[], prox=1, vistas={}, atributos_vistos=[], revisao={})
        self.est.update(vias=c.id(), fonte=c.source(), modelo="2.0" if "limite_legal" in nomes else "1.4")
        self.est["teste"] = bool(teste)
        if imagem:
            im = self._camada(imagem)
            if self._do_google(im) and not teste:
                return dict(erro=SEM_GOOGLE)
            self.est["imagem"] = im.id()
        if subfase_id is not None:
            self.est["subfase"] = int(subfase_id)
        if area is not None:
            if isinstance(area, str) and area == "tela":
                from qgis.utils import iface
                g = QgsGeometry.fromRect(iface.mapCanvas().extent())
                g.transform(self._tr(iface.mapCanvas().mapSettings().destinationCrs(), GEO))
            elif isinstance(area, (list, tuple)):
                g = QgsGeometry.fromRect(QgsRectangle(*area))
            else:
                m = self._camada(area)
                g = QgsGeometry.unaryUnion([f.geometry() for f in (list(m.selectedFeatures()) or list(m.getFeatures()))])
                g.transform(self._tr(m.crs(), GEO))
            if g.isEmpty():
                return dict(erro="Área vazia.")
            x = g.centroid().asPoint()
            self.est.update(crs=f"EPSG:{(31960 if x.y() < 0 else 31954) + int((x.x() + 180) // 6) + 1}", area=g.asWkt(12), moldura=not (isinstance(area, str) and area == "tela"))
        if not self.est["area"]:
            return dict(erro="Informe a area.")
        self._cache = None
        self._acha_revisao()
        self._acha_outras()
        self._carrega()
        self.est["resumo_vias"] = self._resumo()
        self._guardar("definir", vias=c.name(), modelo=self.est["modelo"], feicoes=len(self.vias))
        return self.situacao()

    def _acha_revisao(self):
        """aux_revisao_p, _l e _a do mesmo banco das vias; se não estiverem no projeto, abre."""
        p, v = QgsProject.instance(), self._camada(self.est["vias"])
        fonte = v.source().split("|")[0]
        for s in "pla":
            nome = f"aux_revisao_{s}"
            l = p.mapLayersByName(nome)
            mesmo = [c for c in l if c.source().split("|")[0] == fonte]
            c = (mesmo or l or [None])[0] if v.providerType() != "ogr" else (mesmo or [None])[0]
            if c is None and v.providerType() == "ogr" and os.path.exists(fonte):
                c = QgsVectorLayer(f"{fonte}|layername={nome}", nome, "ogr")
                if c.isValid():
                    p.addMapLayer(c)
                else:
                    c = (l or [None])[0]
            if c is not None:
                self.est["revisao"][s] = c.id()

    def criar_camadas_revisao(self, caminho):
        """Só para banco sem as camadas de revisão: cria aux_revisao_p, _l e _a num GeoPackage novo, à parte."""
        if os.path.exists(caminho):
            return dict(erro="O arquivo já existe.")
        T, campos = QMetaType.Type, QgsFields()
        for n, t in (("id", T.QString), ("geocodigo", T.QString), ("descricao", T.QString), ("subfase_id", T.Int), ("corrigido", T.Int),
                     ("justificativa", T.QString), ("observacao", T.QString)):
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
        """Lê as vias da área, com 300 m em volta para enxergar as ligações. Aqui a posição não é arredondada."""
        c = self._camada(self.est["vias"])
        t, a = self._tr(c.crs(), self.est["crs"]), self._area()
        campos = [x["nome"] for x in self.modelo["atributos"]]
        ret = self._tr(self.est["crs"], c.crs()).transformBoundingBox(a.boundingBox().buffered(300))
        self.vias, self.sem_geometria = {}, []
        tem_id, tem_obs = "id" in c.fields().names(), "observacao" in c.fields().names()
        for f in c.getFeatures():
            if not f.hasGeometry() or f.geometry().isEmpty():
                self.sem_geometria.append(f.id())
                continue
            if not f.geometry().boundingBox().intersects(ret):
                continue
            g = QgsGeometry(f.geometry())
            g.transform(t)
            partes = [p for p in (g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]) if len(p) > 1]
            if partes:
                p = max(partes, key=len)
                self.vias[f.id()] = dict(pts=[(q.x(), q.y()) for q in p], partes=len(partes), id=_limpo(f["id"]) if tem_id else None, at={k: _limpo(f[k]) for k in campos},
                                         duvida=obs[7:].strip() if tem_obs and (obs := str(_limpo(f["observacao"]) or "")).startswith("duvida:") else None)
        self._carrega_outras()

    def _resumo(self):
        """Impressão digital de todas as camadas revisadas (geometria e atributos), para provar que nada mudou."""
        h = hashlib.sha256()
        for i in [self.est["vias"]] + [i for n, i in sorted(self.est.get("outras", {}).items()) if n in OUTRAS and QgsProject.instance().mapLayer(i)]:
            for f in sorted(self._camada(i).getFeatures(), key=lambda f: f.id()):
                h.update(repr((f.id(), [None if _limpo(x) is None else str(x) for x in f.attributes()])).encode("utf-8"))
                h.update(bytes(f.geometry().asWkb()))
        return h.hexdigest()

    def situacao(self):
        """Onde a revisão está e o que falta."""
        j = self.janelas()
        ap = self.est["ap"]
        ids = self._na_area()
        s = dict(modelo=f'{self.modelo["modelo"]} {self.modelo["versao"]}', escala=self.escala, vias=len(ids),
                 km=round(sum(C.comprimento(self.vias[f]["pts"]) for f in ids) / 1000, 2),
                 camadas_revisao=sorted(self.est["revisao"]), flags=sum(x["sit"] == "flag" for x in ap), a_triar=len(self._abertos()),
                 descartados=sum(x["sit"] == "descartado" for x in ap), janelas=j["total"], janelas_por_ver=j["por_ver"],
                 outras=dict(collections.Counter(self.outras[k]["camada"] for k in self._outras_na_area())),
                 atributos_por_ver=len(self._todas() - set(self.est["atributos_vistos"])))
        if not self.est["imagem"]:
            s["falta_imagem"] = [x.name() for x in QgsProject.instance().mapLayers().values() if isinstance(x, QgsRasterLayer) and not self._do_google(x)] or \
                "Nenhuma imagem no projeto: carregue a ortoimagem local ou o WMS."
        if self.est.get("teste"):
            s["modo"] = "teste"
        falta = [n for n in OUTRAS if n in self.transportes["camadas"] and n not in self.est.get("outras", {})]
        if falta:
            s["camadas_fora_do_projeto"] = falta
        if len(self.est["revisao"]) < 3:
            s["aviso"] = "Faltam camadas aux_revisao no projeto e no banco; veja criar_camadas_revisao(caminho)."
        if self.sem_geometria:
            s["feicoes_sem_geometria"] = self.sem_geometria[:50]
        return s

    def _na_area(self):
        a = self._prepara_area()[1]
        out = []
        for f, v in self.vias.items():
            g = QgsGeometry.fromPolylineXY([QgsPointXY(*p) for p in v["pts"]])
            if a.intersects(g.constGet()):
                out.append(f)
        return out

    def _todas(self):
        return set(self._na_area()) | set(self._outras_na_area())

    # ======================================================= apontamentos
    @staticmethod
    def _centro(x):
        if x["tipo"] == "p":
            return tuple(x["geom"])
        if x["tipo"] == "l":
            return C.meio(x["geom"])
        p = x["geom"][:-1]
        return (sum(q[0] for q in p) / len(p), sum(q[1] for q in p) / len(p))

    def _entra(self, novos, familia):
        """Troca os apontamentos da família (letra do código) mantendo o que já foi decidido na triagem."""
        def ch(x):
            c = x.get("c0") or self._centro(x)
            return (x["cod"], x.get("fonte"), tuple(sorted(x["vias"], key=ordem)), x.get("campo"), round(c[0] / 5), round(c[1] / 5))
        familia = tuple(familia)   # letras ou códigos inteiros
        velhos = {ch(x): x for x in self.est["ap"] if x["cod"].startswith(familia) and x["origem"] == "regra"}
        self.est["ap"] = [x for x in self.est["ap"] if not x["cod"].startswith(familia) or x["origem"] != "regra"]
        for x in novos:
            v = velhos.get(ch(x))
            x = dict(x, geom=[list(q) for q in x["geom"]] if x["tipo"] != "p" else list(x["geom"]), origem="regra")
            if v:
                x.update(n=v["n"], sit=v["sit"], motivo=v.get("motivo"))
                if v.get("c0"):   # desenhado por você sobre a imagem: fica o seu desenho
                    x.update({k: v[k] for k in ("c0", "geom", "tipo", "desc")})
            else:
                x.update(n=self.est["prox"], sit="flag" if x["grav"] == "erro" else "triar")
                self.est["prox"] += 1
            self.est["ap"].append(x)

    def verificar(self):
        """Todas as checagens que não dependem da imagem: linha, rede, mínimos, regras oficiais e nomes."""
        self._carrega()
        ap = C.geometria(self.vias, self.par)
        ids = collections.defaultdict(list)
        for f, v in self.vias.items():
            if v["id"] is not None:
                ids[str(v["id"])].append(f)
        for l in ids.values():
            if len(l) > 1:
                for f in l[1:]:
                    ap.append(dict(cod="G07", grav="erro", tipo="p", geom=C.meio(self.vias[f]["pts"]), vias=[f, l[0]], desc=f"id: repetido nas feições {l[0]} e {f}; cada feição precisa do seu"))
        ap += C.rede(self.vias, self.par, self.escala, self._dentro, self._borda, self.est["moldura"])
        ap += C.triangulos(self.vias, self.par, self.escala, self._dentro)
        ap += D.tortuosas(self.vias, self.par, self._dentro) + D.isolados(self.vias, self.par, self.escala, self._dentro, self._borda)
        dupl = D.faces(self.vias, self.par, self._dentro)
        ja = {f for x in dupl if x["cod"] == "R15" for f in x["vias"]}    # linha repetida ao lado já diz tudo
        ap += dupl + [x for x in D.contornos(self.vias, self._dentro) if not set(x["vias"]) <= ja]
        if self.est["imagem"]:
            ap += D.corregos(self.vias, self._leitor(), self.par, self._dentro)
        for f, v in self.vias.items():
            if v.get("duvida"):
                ap.append(dict(cod="D01", grav="confirmar", tipo="p", geom=C.meio(v["pts"]), vias=[f], desc=f"Dúvida do executor: {v['duvida']}"))
        ap += self._atributos() + C.continuidade(self.vias, self._dentro) + self._verificar_outras()
        ids_via = self._na_area()
        area = set(ids_via) | set(self._outras_na_area())
        ap = [x for x in ap if not x["vias"] or set(x["vias"]) & area and (x["tipo"] != "p" or self._borda(x["geom"]) < 30 or self._dentro(x["geom"]))]
        self._entra(ap, "GRAOTND")
        self._guardar("verificar", apontamentos=len(ap))
        c = collections.Counter((x["cod"], x["grav"]) for x in ap)
        return dict(vias=len(ids_via), outras=len(area) - len(ids_via), erros=sum(x["grav"] == "erro" for x in ap), a_confirmar=sum(x["grav"] != "erro" for x in ap),
                    por_codigo={f"{k} {g}": n for (k, g), n in sorted(c.items())}, sem_geometria=self.sem_geometria[:50])

    def _atributos(self):
        T = dict(varchar=QMetaType.Type.QString, smallint=QMetaType.Type.Int, integer=QMetaType.Type.Int, real=QMetaType.Type.Double)
        campos = QgsFields()
        for a in self.modelo["atributos"]:
            campos.append(QgsField(a["nome"], T[a["tipo"].split("(")[0]]))
        ctx = QgsExpressionContext()
        ctx.appendScopes(QgsExpressionContextUtils.globalProjectLayerScopes(None))
        ctx.setFields(campos)
        exprs = [(r, QgsExpression(r["regra"])) for r in self.modelo["regras"]]
        out = []

        def ap(cod, grav, f, campo, desc):
            out.append(dict(cod=cod, grav=grav, tipo="p", geom=C.meio(self.vias[f]["pts"]), vias=[f], desc=desc, campo=campo))

        def num(x):
            m = re.fullmatch(r"\s*(\d+)\s*", str(x or ""))
            return int(m.group(1)) if m else None
        usados = collections.Counter(v["at"].get("nome") for v in self.vias.values() if v["at"].get("nome"))
        for f, v in self.vias.items():
            at, ruins = v["at"], set()
            for a in self.modelo["atributos"]:
                k, x = a["nome"], at.get(a["nome"])
                if a["obrigatorio"] and x in (None, ""):
                    ap("A01", "erro", f, k, f"{k}: obrigatório e está vazio")
                    ruins.add(k)
                elif a.get("valores") and x is not None and str(x) not in a["valores"]:
                    ap("A01", "erro", f, k, f"{k}: {'9999 (a preencher)' if x == 9999 else f'valor {x} fora do domínio'}")
                    ruins.add(k)
            for k in ("nr_faixas", "nr_pistas"):
                if at.get(k) not in (None, "") and not num(at[k]):
                    ap("A01", "erro", f, k, f'{k}: "{at[k]}" não é número inteiro maior que zero')
                    ruins.add(k)
            q = QgsFeature(campos)
            for i, c in enumerate(campos):
                q.setAttribute(i, at.get(c.name()) if at.get(c.name()) is not None else NULL)
            ctx.setFeature(q)
            for r, x in exprs:
                if r["atributo"] in ruins or "tipo" in ruins and re.search(r"\btipo\b", r["regra"]):
                    continue
                if x.evaluate(ctx) and not x.hasEvalError():
                    raro = "incomum" in r["tipo_estilo"].lower()
                    d = r["descricao"].replace("canterio_divisorio", "canteiro_divisorio").replace(" - ", ": ", 1).replace("Atributo incorreto para este tipo", f'valor {C._v(at.get(r["atributo"]))} incorreto para tipo {at.get("tipo")}')
                    ap("A02", "confirmar" if raro else "erro", f, r["atributo"], d)
            # coerência que as regras oficiais não cobrem
            fx, pi = num(at.get("nr_faixas")), num(at.get("nr_pistas"))
            if pi and pi > 1 and at.get("canteiro_divisorio") == 2:
                ap("A03", "confirmar", f, "canteiro_divisorio", f"canteiro_divisorio: Não, mas nr_pistas é {pi}")
            if fx and pi and fx < pi:
                ap("A03", "erro", f, "nr_faixas", f"nr_faixas: {fx} é menor que nr_pistas ({pi})")
            if fx and fx > 8:
                ap("A03", "confirmar", f, "nr_faixas", f"nr_faixas: {fx} é incomum")
            if at.get("situacao_fisica") in (0, 1, 2, 4):
                ap("A03", "confirmar", f, "situacao_fisica", f"situacao_fisica: {at['situacao_fisica']} é incomum; conferir na imagem")
            if at.get("visivel") == 2:
                ap("A03", "confirmar", f, "visivel", "visivel: Não; a via não sairá na carta")
            if at.get("tipo") in (2, 4) and not at.get("sigla") and not at.get("nome"):
                ap("A03", "confirmar", f, "sigla", "sigla e nome: rodovia sem nenhum dos dois")
            if at.get("tipo") in (3, 5, 6) and at.get("sigla"):
                ap("A03", "confirmar", f, "sigla", f"sigla: {at['sigla']} em via de tipo {at['tipo']}")
            if at.get("tipo_elemento_viario") in (203, 204, 202, 201) and not at.get("nr_pistas"):
                ap("A03", "confirmar", f, "nr_pistas", "nr_pistas: vazio em ponte")
            m = N.forma(at.get("nome"))
            if m:
                ap("N01", "erro", f, "nome", m)
        obras = [f for f, v in self.vias.items() if C._obra(v)]
        if obras:
            cruza = collections.defaultdict(set)
            for (a, b, _, _), q in C.Indice([(f, v["pts"]) for f, v in self.vias.items()]).cruzamentos().items():
                if all(min(math.dist(q, z) for z in (self.vias[f]["pts"][0], self.vias[f]["pts"][-1])) > 0.5 for f in (a, b)):
                    cruza[a].add(b)
                    cruza[b].add(a)
            for f in obras:
                x = self.vias[f]["at"]["tipo_elemento_viario"]
                if x not in OBRAS and x != 9999 and not cruza[f] and not self._passa_agua(f):
                    ap("A03", "confirmar", f, "tipo_elemento_viario", f"tipo_elemento_viario: {x}, mas nenhuma outra via cruza este trecho; há ponte ou obra na imagem?")
        # rodovia com valores diferentes ao longo da mesma sigla
        g = collections.defaultdict(list)
        for f, v in self.vias.items():
            if v["at"].get("sigla") and v["at"].get("tipo") in (2, 4):
                g[v["at"]["sigla"]].append(f)
        for s, l in g.items():
            for k in ("jurisdicao", "administracao", "concessionaria"):
                c = collections.Counter(self.vias[f]["at"].get(k) for f in l)
                maior, n = c.most_common(1)[0]
                if len(c) > 1 and n > 0.6 * len(l):
                    for f in l:
                        if self.vias[f]["at"].get(k) != maior:
                            ap("A03", "confirmar", f, k, f"{k}: {C._v(self.vias[f]['at'].get(k))}, mas o resto da {s} tem {maior}")
        for menos, mais in N.parecidos(usados):
            if N.forma(menos):
                continue
            for f, v in self.vias.items():
                if v["at"].get("nome") == menos:
                    ap("N02", "confirmar", f, "nome", f'nome: "{menos}" ({usados[menos]} trechos) parecido com "{mais}" ({usados[mais]}): mesma via com duas grafias?')
        return [x for x in out if self._dentro(x["geom"])]

    def medir(self):
        """Procura linha fora da via na imagem (perfil transversal). Só indica onde olhar: tudo vai para a triagem."""
        lim = self.par["fora_da_via_m"]["valor"]
        m = [x for x in self._perfis(self._na_area()) if x[6] >= 0.8]
        por = collections.defaultdict(list)
        for x in m:
            if self._dentro((x[1], x[2])):
                por[x[0]].append(x)
        out = []
        for f, l in por.items():
            ruins = [x for x in l if abs(x[5]) >= lim]
            if ruins and len(ruins) >= 0.5 * len(l):
                x = max(ruins, key=lambda x: abs(x[5]))
                out.append(dict(cod="I01", grav="confirmar", tipo="p", geom=(x[1], x[2]), vias=[f], desc=f"Linha fora da via: cerca de {C._m(abs(x[5]))} m de desvio na imagem"))
        self._entra(out, "I")
        self._guardar("medir", medidas=len(m), apontamentos=len(out))
        o = np.abs([x[5] for x in m]) if m else np.array([0.0])
        return dict(medidas=len(m), desvio_mediano_m=round(float(np.median(o)), 1), a_confirmar=len(out))

    # ============================================================= triagem
    @staticmethod
    def _chave(x):
        """Apontamentos sobre o mesmo atributo da mesma via são uma pergunta só."""
        return (x["vias"][0], x["campo"]) if x.get("campo") and len(x["vias"]) == 1 else x["n"]

    def _abertos(self):
        ja = {self._chave(x) for x in self.est["ap"] if x["sit"] == "flag"}
        curtas = [x["vias"] for x in self.est["ap"] if x["cod"] == "R09" and x["sit"] == "flag"]
        out = collections.OrderedDict()
        for x in self.est["ap"]:
            if x["cod"] == "F02" and x["vias"] in curtas:
                continue  # já vai sair por ser menor que o mínimo
            if x["sit"] == "triar" and self._chave(x) not in ja:
                out.setdefault(self._chave(x), []).append(x)
        return list(out.values())

    def triagem(self, pagina=1, ns=None, colunas=3, linhas=3, px=420):
        """Painel com os apontamentos a confirmar, um por quadro. Olhe a imagem e chame confirmar() ou descartar()."""
        l = [[x] for x in self.est["ap"] if x["n"] in ns] if ns else self._abertos()
        k = colunas * linhas
        lote = [x[0] for x in l[(pagina - 1) * k: pagina * k]]
        juntos = {x[0]["n"]: "; ".join(dict.fromkeys(y["desc"] for y in x)) for x in l}
        if not lote:
            return dict(a_triar=0)
        tot = QImage(px * colunas, px * math.ceil(len(lote) / colunas), QImage.Format.Format_RGB32)
        tot.fill(QColor("black"))
        P = QPainter(tot)
        P.setRenderHint(QPainter.RenderHint.Antialiasing)
        im = self._imagem()
        for i, x in enumerate(lote):
            ox, oy = (i % colunas) * px, (i // colunas) * px
            c, lado = self._centro(x), 70.0
            if x["tipo"] != "p":
                xs, ys = [q[0] for q in x["geom"]], [q[1] for q in x["geom"]]
                c, lado = ((min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2), min(600.0, max(70.0, 1.25 * max(max(xs) - min(xs), max(ys) - min(ys))))
            P.drawImage(ox, oy, self._render(c[0], c[1], lado, px, [im]))
            self._desenha(P, c, lado, px, ox, oy, alvo=x)
            P.setFont(QFont("Arial", 10, QFont.Weight.Bold))
            _texto(P, ox, oy, px, 18, f"n {x['n']}  {x['cod']}  {lado:.0f} m", "#ffe600", 255)
            P.setPen(QPen(QColor("black"), 3))
            P.drawRect(QRectF(ox, oy, px, px))
        P.end()
        png = self._arq(f"triagem_{pagina}.png")
        tot.save(png)
        return dict(png=png, paginas=math.ceil(len(l) / k), a_triar=len(l), itens=[dict(n=x["n"], cod=x["cod"], vias=x["vias"], desc=juntos[x["n"]]) for x in lote])

    def _decide(self, ns, sit, motivo):
        ns = {ns} if isinstance(ns, int) else set(ns)
        ch = {self._chave(x) for x in self.est["ap"] if x["n"] in ns}
        ach = [x for x in self.est["ap"] if x["n"] in ns or x["sit"] == "triar" and self._chave(x) in ch]
        for x in ach:
            x.update(sit=sit, motivo=motivo)
        self._guardar("confirmar" if sit == "flag" else "descartar", numeros=sorted(x["n"] for x in ach), motivo=motivo)
        return dict(alterados=len(ach), nao_achados=sorted(ns - {x["n"] for x in ach}), a_triar=len(self._abertos()))

    def confirmar(self, ns, descricao=None, linha=None, vista=None):
        """É erro: vira flag. descricao troca o texto, se você souber dizer melhor o que o corretor deve fazer.

        linha: para uma via ou duto que falta, o traço que VOCÊ desenhou sobre a imagem, em pixels da vista (ou UTM, sem vista).
        O que veio do OpenStreetMap só marca um retângulo; a geometria dele nunca vai para a flag.
        """
        if linha is not None:
            x = [y for y in self.est["ap"] if y["n"] == ns]
            if len(x) != 1 or x[0]["cod"] not in ("F01", "F05") or len(linha) < 2:
                return dict(erro="linha vale para um apontamento F01 ou F05 por vez, com pelo menos dois pontos.")
            g = [list(self._coord(q, vista)) for q in linha]
            if not any(self._dentro(q) or self._borda(q) < 1 for q in g):
                return dict(erro="Fora da área de revisão.")
            x[0].update(c0=x[0].get("c0") or list(self._centro(x[0])), geom=g, tipo="l")
        r = self._decide(ns, "flag", "conferido na imagem")
        if descricao:
            for x in self.est["ap"]:
                if x["n"] in ({ns} if isinstance(ns, int) else set(ns)):
                    x["desc"] = descricao
            self._guardar()
        return r

    def descartar(self, ns, motivo):
        """Não é erro (falso positivo). O motivo vai para o relatório."""
        if not str(motivo or "").strip():
            return dict(erro="Diga o motivo.")
        return self._decide(ns, "descartado", motivo)

    def apontar(self, descricao, ponto=None, linha=None, area=None, vista=None, vias=(), campo=None):
        """Flag do que você viu na imagem e nenhuma regra pegou. Use um de: ponto, linha ou area.

        Com vista, as coordenadas são pixels do PNG de ver(); sem vista, são UTM.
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
        n = self.est["prox"]
        self.est["prox"] += 1
        self.est["ap"].append(dict(n=n, cod="V01", grav="erro", tipo=t, geom=list(g[0]) if t == "p" else [list(q) for q in g], vias=list(vias), campo=campo,
                                   desc=descricao, sit="flag", origem="olho", motivo="visto na imagem"))
        self._guardar("apontar", n=n, descricao=descricao)
        return dict(n=n)

    def apontar_atributo(self, via, campo, descricao):
        """Flag de atributo que não bate com a imagem, no meio da feição. via: fid, ou letra e fid das outras camadas ("O12")."""
        if via not in self.vias and via not in self.outras or campo not in self._feicao(via)["at"]:
            return dict(erro="Via ou campo não existe.")
        return self.apontar(f"{campo}: {descricao}", ponto=C.meio(self._feicao(via)["pts"]), vias=[via], campo=campo)

    # ============================================================== visão
    def _lado(self):
        """Lado da janela: 24 mm na carta (600 m em 1:25.000, 1,2 km em 1:50.000), sem passar da resolução da imagem."""
        if self.est.get("lado"):
            return self.est["lado"]
        lado = self.minimo("janela_mm")
        i = self.est["imagem"]
        c = QgsProject.instance().mapLayer(i) if i else None
        if c is not None and c.providerType() == "gdal":
            y = QgsGeometry.fromWkt(self.est["area"]).centroid().asPoint().y()
            p = c.rasterUnitsPerPixelX() * (111320 if c.crs().isGeographic() else math.cos(math.radians(y)) if c.crs().authid() == "EPSG:3857" else 1)
            lado = max(lado, 300 * p)
        return round(lado, -1)

    def janelas(self, lado=None):
        """Quadros que cobrem a área; olhe todos."""
        lado = lado or self._lado()
        a, eng, _ = self._prepara_area()
        b = a.boundingBox()
        nx, ny = max(1, math.ceil(b.width() / lado)), max(1, math.ceil(b.height() / lado))
        out = {}
        for j in range(ny):
            for i in range(nx):
                x0, y1 = b.xMinimum() + i * lado, b.yMaximum() - j * lado
                g = QgsGeometry.fromRect(QgsRectangle(x0, y1 - lado, x0 + lado, y1))
                if eng.intersects(g.constGet()):
                    out[f"{chr(65 + j) if j < 26 else 'Z' + str(j)}{i + 1}"] = (round(x0 + lado / 2, 1), round(y1 - lado / 2, 1))
        if self.est.get("lado") != lado:
            self.est.update(lado=lado, vistas={})
        por = [n for n in out if n not in self.est["vistas"]]
        return dict(total=len(out), por_ver=len(por), proximas=por[:12], lado_m=lado, centros=out)

    def ver(self, janela=None, centro=None, lado=None, vetor=True, ids=True, px=1200):
        """Imagem com as vias e o fid de cada uma; devolve o PNG para OLHAR. Réguas de 100 em 100 pixels."""
        if janela:
            j = self.janelas()["centros"]
            if janela not in j:
                return dict(erro=f"Janela {janela} não existe.")
            centro = j[janela]
        lado = lado or self._lado()
        tot = self._render(centro[0], centro[1], lado, px, [self._imagem()])
        P = QPainter(tot)
        P.setRenderHint(QPainter.RenderHint.Antialiasing)
        dentro = self._desenha(P, centro, lado, px, ids=ids) if vetor else []
        a = self._prepara_area()[2]
        meia = lado / 2
        P.setPen(QPen(QColor("white"), 2))
        g = a.intersection(QgsGeometry.fromRect(QgsRectangle(centro[0] - meia, centro[1] - meia, centro[0] + meia, centro[1] + meia)))
        for p in ([] if g.isEmpty() or g.type() != QgsWkbTypes.GeometryType.LineGeometry else g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]):
            for u, v in zip(p, p[1:]):
                P.drawLine(int((u.x() - centro[0] + meia) * px / lado), int((centro[1] + meia - u.y()) * px / lado),
                           int((v.x() - centro[0] + meia) * px / lado), int((centro[1] + meia - v.y()) * px / lado))
        P.setFont(QFont("Arial", 8))
        for k in range(100, px, 100):
            _texto(P, k - 14, 0, 30, 13, str(k), fundo=130)
            _texto(P, 0, k - 6, 30, 13, str(k), fundo=130)
        P.end()
        nome = "vista_" + (janela or f"{centro[0]:.0f}_{centro[1]:.0f}_{lado:.0f}")
        png = self._arq(nome + ".png")
        tot.save(png)
        self.est.setdefault("vista", {})[nome] = [centro[0], centro[1], lado, px]
        self._guardar()
        return dict(png=png, vista=nome, metros_por_pixel=round(lado / px, 3), vias={f: self._feicao(f)["at"].get("nome") for f in dentro})

    def _coord(self, p, vista):
        if not vista:
            return (float(p[0]), float(p[1]))
        x, y, lado, px = self.est["vista"][vista]
        return (x - lado / 2 + p[0] * lado / px, y + lado / 2 - p[1] * lado / px)

    def marcar_vista(self, janelas, observacao=""):
        """Registra as janelas que você olhou de verdade."""
        for j in [janelas] if isinstance(janelas, str) else janelas:
            self.est["vistas"][j] = observacao or "conferida"
        self._guardar()
        return dict(janelas_por_ver=self.janelas()["proximas"])

    def _iguais(self, fs):
        """Trechos da mesma via com os mesmos valores: {o mais longo: [todos]}. Sem nome nem sigla, cada trecho é um."""
        g = collections.defaultdict(list)
        for f in fs:
            a = {} if isinstance(f, str) else self.vias[f]["at"]
            quem = a.get("nome") or a.get("sigla")
            g[(quem, *(str(a.get(k)) for k in ("tipo", "revestimento", "nr_faixas", "nr_pistas", "canteiro_divisorio", "tipo_elemento_viario"))) if quem else f].append(f)
        return {max(l, key=lambda f: C.comprimento(self._feicao(f)["pts"])): l for l in g.values()}

    def ver_atributos(self, pagina=1, ids=None, lado=40.0, colunas=5, linhas=4, px=300, todos=False):
        """Painel com um trecho por quadro, sem vetor, e os valores do banco escritos em cima, para comparar com a imagem.

        Trechos da mesma via com os mesmos valores aparecem uma vez, pelo mais longo; todos=True mostra cada um.

        t tipo, rv revestimento, fx faixas, pi pistas, ct canteiro (1 sim, 2 não).
        """
        l = sorted(ids or (self._todas() if todos else self._iguais(self._todas())), key=lambda f: (isinstance(f, str), "" if isinstance(f, str) else str(self.vias[f]["at"].get("nome")), ordem(f)))
        k = colunas * linhas
        lote = l[(pagina - 1) * k: pagina * k]
        im = self._imagem()
        tot = QImage(px * colunas, px * max(1, math.ceil(len(lote) / colunas)), QImage.Format.Format_RGB32)
        tot.fill(QColor("black"))
        P = QPainter(tot)
        P.setFont(QFont("Arial", 9, QFont.Weight.Bold))
        for i, f in enumerate(lote):
            ox, oy, p, a = (i % colunas) * px, (i // colunas) * px, self._feicao(f)["pts"], self._feicao(f)["at"]
            L = C.comprimento(p)
            c = next((q for q in (C.ponto_em(p, L * s)[0] for s in (.38, .5, .62, .25, .75, .1, .9)) if self._dentro(q)), C.meio(p))
            P.drawImage(ox, oy, self._render(c[0], c[1], lado, px, [im]))
            _texto(P, ox, oy, px, 16, f"{f} {a.get('nome') or a.get('sigla') or 'sem nome'}", "#ffe600", 255)
            if isinstance(f, str):
                _texto(P, ox, oy + 16, px, 16, OUTRAS[self.outras[f]["camada"]][1] + " " + " ".join(f"{s}{a[c]}" for s, c in (("t", "tipo"), ("mt", "material_construcao"), ("fx", "nr_faixas"),
                       ("pi", "nr_pistas"), ("sf", "situacao_fisica"), ("pr", "posicao_relativa")) if a.get(c) is not None), "white", 255)
            else:
                _texto(P, ox, oy + 16, px, 16, f"t{a.get('tipo')} rv{a.get('revestimento')} fx{a.get('nr_faixas')} pi{a.get('nr_pistas')} ct{a.get('canteiro_divisorio')}"
                       + (f" ev{a['tipo_elemento_viario']}" if a.get("tipo_elemento_viario") not in (97, None) else ""), "white", 255)
            P.setPen(QPen(QColor("black"), 2))
            P.drawRect(QRectF(ox, oy, px, px))
        P.end()
        png = self._arq(f"atributos_{pagina}.png")
        tot.save(png)
        return dict(png=png, vias=lote, paginas=math.ceil(len(l) / k), metros_por_pixel=round(lado / px, 3))

    def atributos_vistos(self, vias):
        """Registra os trechos cujos atributos você comparou com a imagem. O quadro de um trecho vale para os iguais da mesma via."""
        vias, vistos = [vias] if isinstance(vias, (int, str)) else list(vias), set()
        for l in self._iguais(self._todas()).values():
            if set(l) & set(vias):
                vistos |= set(l)
        vias = set(vias) | vistos
        self.est["atributos_vistos"] = sorted(set(self.est["atributos_vistos"]) | set(vias), key=ordem)
        self._guardar()
        return dict(por_ver=len(self._todas() - set(self.est["atributos_vistos"])))

    # ============================================================ gravação
    def _montar(self):
        """Apontamentos aceitos -> flags. Os de atributo da mesma via viram um ponto só."""
        out, por = [], collections.OrderedDict()
        faltam = [x["geom"] for x in self.est["ap"] if x["cod"] in ("F01", "V01") and x["sit"] == "flag" and x["tipo"] != "p" and not x["vias"]]
        soltas = [x["geom"] for x in self.est["ap"] if x["cod"] == "R05" and x["sit"] == "flag"]
        ja = {self._chave(x) for x in self.est["ap"] if x["sit"] == "flag"}
        for x in self.est["ap"]:
            if x["sit"] == "descartado" or x["sit"] == "triar" and self._chave(x) in ja:
                continue
            if x["sit"] == "triar" and x.get("peso") == 3:
                continue  # diferença com fonte não oficial, sem ninguém olhar a imagem, não é erro: fica só no relatório
            if x["cod"] == "F02" and any(y["cod"] == "R09" and y["vias"] == x["vias"] for y in self.est["ap"]):
                continue
            if x["cod"] == "R06" and (any(C.projeta(x["geom"], g)[0] < 25 for g in faltam) or any(math.dist(x["geom"], q) < 25 for q in soltas)):
                continue  # o nó está certo: é a via que falta ou que se soltou ali que o explica
            duvida = x["sit"] == "triar"
            if x.get("campo") and len(x["vias"]) == 1 and x["tipo"] == "p":
                por.setdefault((x["vias"][0], duvida), []).append(x)
            else:
                out.append((x["tipo"], x["geom"], [x], duvida))
        for (_, duvida), l in por.items():
            l.sort(key=lambda x: (x["cod"], x.get("peso", 0)))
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

    def gravar_flags(self, mesmo_com_pendencias=False, salvar=False):
        """Escreve as flags em aux_revisao_p, _l e _a, em edição, para o operador conferir e salvar.

        Regravar troca só as flags deste agente que o corretor ainda não tocou. Não mexe em flag de outra pessoa.
        """
        self._imagem()   # sem imagem permitida não há revisão
        s = self.situacao()
        pend = {k: s[k] for k in ("a_triar", "janelas_por_ver", "atributos_por_ver") if s[k]}
        if pend and not mesmo_com_pendencias:
            return dict(erro="A revisão não terminou; conclua ou chame com mesmo_com_pendencias=True e explique ao operador.", pendencias=pend)
        if len(self.est["revisao"]) < 3:
            return dict(erro="Faltam camadas aux_revisao_p, _l ou _a.")
        antes = self._resumo()
        feitas, novas, tirou, tratadas = collections.Counter(), collections.defaultdict(list), 0, set()
        cams = {t: self._camada(i) for t, i in self.est["revisao"].items()}
        for t, c in cams.items():
            if not c.isEditable() and not c.startEditing():
                return dict(erro=f"A camada {c.name()} não aceita edição.")
        for t, c in cams.items():
            sai = []
            for f in c.getFeatures():
                m = re.match(rf"{MARCA} \[(.*?)\]", str(_limpo(f["observacao"]) or ""))
                if m and m.group(1).split(" ")[0] == os.path.basename(self.pasta).replace(" ", "_")[:40]:
                    if _limpo(f["corrigido"]) in (1, True) or _limpo(f["justificativa"]):
                        tratadas.add((t, str(f["descricao"])))
                    else:
                        sai.append(f.id())
            c.beginEditCommand("Agente revisor de via de deslocamento")
            c.deleteFeatures(sai)
            tirou += len(sai)
        for t, geom, l, duvida in self._montar():
            c = cams[t]
            vias = sorted({v for x in l for v in x["vias"]}, key=ordem)
            desc = ("Confirmar: " if duvida else "") + "; ".join(x["desc"] for x in l)
            desc = desc if len(desc) <= 255 else desc[:252] + "..."
            if (t, desc) in tratadas:
                continue
            if t == "p":
                g = QgsGeometry.fromPointXY(QgsPointXY(*geom))
            elif t == "l":
                g = QgsGeometry.fromPolylineXY([QgsPointXY(*q) for q in geom])
            else:
                g = QgsGeometry.fromPolygonXY([[QgsPointXY(*q) for q in geom]])
            g.transform(self._tr(self.est["crs"], c.crs()))
            if QgsWkbTypes.isMultiType(c.wkbType()):
                g.convertToMultiType()
            f = QgsFeature(c.fields())
            f.setGeometry(g)
            u = str(uuid.uuid4())
            vals = dict(id=u, geocodigo=u, descricao=desc, subfase_id=self.est["subfase"], corrigido=2,
                        observacao=(f"{MARCA} [{os.path.basename(self.pasta).replace(' ', '_')[:40]}] {'+'.join(sorted({x['cod'] for x in l}))}"
                                    + (f" via {', '.join(map(str, vias[:12]))}" if vias else ""))[:255])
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
        intacta = self._resumo() == antes
        self._guardar("gravar_flags", flags=dict(feitas), salvo=salvar, pendencias=pend, vias_intactas=intacta)
        return dict(flags=dict(feitas), total=sum(feitas.values()), substituidas=tirou, salvo=salvar, pendencias=pend, camada_de_vias_intacta=intacta,
                    mudou_desde_o_inicio=antes != self.est["resumo_vias"], relatorio=self.relatorio())

    def relatorio(self):
        """relatorio_revisao.md na pasta de trabalho."""
        s, ap = self.situacao(), self.est["ap"]
        t = ["# Relatório da revisão de via de deslocamento", "",
             f'Modelo: {s["modelo"]}. Escala: 1:{self.escala:,}'.replace(",", ".") + f'. Sistema de trabalho: {self.est["crs"]}.',
             f'Vias revisadas: {s["vias"]}, {s["km"]:.2f} km'.replace(".", ",") + f'. Janelas olhadas: {s["janelas"] - s["janelas_por_ver"]} de {s["janelas"]}. '
             + ("Método padrão: duas perguntas ao modelo; atributos conferidos por regra, pela fonte, pelo resto da rua e pela cor da via na imagem." if self.est.get("rapido") else
                f'Trechos com atributos comparados à imagem: {s["vias"] - s["atributos_por_ver"]} de {s["vias"]}.'),
             "A camada de vias não foi alterada pelo revisor.", "", "## Imagem e fontes", "", *self._texto_fontes(), "", "## Flags", "", "| Nº | Camada | Código | Via | O que está errado | Como foi achado |", "|---|---|---|---|---|---|"]
        como = lambda x: "visto na imagem" if x["origem"] == "olho" else "regra" if x["grav"] == "erro" else "indicado por regra, conferido na imagem" if x["sit"] == "flag" else "regra, sem conferência"
        for x in ap:
            if x["sit"] != "descartado" and not (x["sit"] == "triar" and x.get("peso") == 3):
                d = x["desc"].replace("|", "/")
                t.append(f'| {x["n"]} | aux_revisao_{x["tipo"]} | {x["cod"]} | {", ".join(map(str, x["vias"][:8]))} | {"Confirmar: " if x["sit"] == "triar" else ""}{d} | {como(x)} |')
        fora = [x for x in ap if x["sit"] == "descartado"]
        t += ["", "Erros de atributo da mesma via ficam juntos num ponto só na camada.", "", "## Indicações descartadas", ""]
        t += [f'- {x["cod"]}, via {", ".join(map(str, x["vias"][:4])) or "-"}: {x["desc"]}. Motivo: {x["motivo"]}' for x in fora] or ["Nenhuma."]
        soltas = [x for x in ap if x["sit"] == "triar" and x.get("peso") == 3]
        if soltas:
            t += ["", "## Diferenças com fonte não oficial, não conferidas (sem flag)", ""] + [f'- {", ".join(map(str, x["vias"][:8])) or "-"}: {x["desc"]}' for x in soltas]
        t += ["", "## Observações das janelas", ""] + ([f"- {k}: {v}" for k, v in self.est["vistas"].items() if v != "conferida"] or ["Nenhuma."])
        with open(self._arq("relatorio_revisao.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(t) + "\n")
        return self._arq("relatorio_revisao.md")
