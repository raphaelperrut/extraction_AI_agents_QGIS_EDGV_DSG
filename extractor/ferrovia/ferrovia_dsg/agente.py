# -*- coding: utf-8 -*-
"""Operações que o agente chama no QGIS. Toda função devolve um dicionário curto."""
import collections
import concurrent.futures
import datetime
import heapq
import json
import math
import zlib
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

import numpy as np
from qgis.core import (
    QgsBlockingNetworkRequest, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsExpression,
    QgsExpressionContext, QgsExpressionContextUtils, QgsFeature, QgsFeatureRequest, QgsField, QgsFields, QgsGeometry,
    QgsMapRendererParallelJob, QgsMapSettings, QgsPointXY, QgsProject, QgsRasterLayer, QgsRectangle,
    QgsVectorFileWriter, QgsVectorLayer, QgsWkbTypes, NULL)
from qgis.PyQt.QtCore import QByteArray, QMetaType, QSize, Qt, QUrl, QUrlQuery, QPointF, QRectF
from qgis.PyQt.QtGui import QColor, QFont, QImage, QPainter, QPen, QPolygonF, QTransform
from qgis.PyQt.QtNetwork import QNetworkRequest

from . import atributos as A, dsgtools as T, fontes as F, obras as O
from .rede import Rede, comprimento, ponto_em, projeta, recorta, simplifica
from .contrato import Contrato

AQUI = os.path.dirname(os.path.abspath(__file__))
CAMADA = "infra_ferrovia_l"
GEO = "EPSG:4674"
AGENTE_HTTP = b"QGIS ferrovia_dsg/0.3"
OVERPASS = "https://overpass-api.de/api/interpreter"
OSM_API = "https://api.openstreetmap.org/api/0.6/map.json"
DNIT_FERROVIAS = "vgeo:vw_dif_ferrovias"
DNIT_WFS = "https://servicos.dnit.gov.br/dnitgeo/geoserver/ows"
DE_CARTA = ("nome", "tipo", "bitola", "eletrificada", "jurisdicao", "administracao", "concessionaria", "nome_elemento_viario")
VISUAIS = ("nr_linhas", "situacao_fisica", "tipo_elemento_viario")  # o que a imagem mostra


def _json(nome):
    with open(os.path.join(AQUI, "dados", nome), encoding="utf-8") as f:
        return json.load(f)


def _limpo(v):
    return None if v is None or v == NULL else v


def _busca(url, corpo=None):
    """HTTP pela rede do QGIS (respeita o proxy e os certificados configurados nele)."""
    r = QNetworkRequest(QUrl(url))
    r.setRawHeader(QByteArray(b"User-Agent"), QByteArray(AGENTE_HTTP))
    r.setTransferTimeout(120000)
    b = QgsBlockingNetworkRequest()
    if corpo is None:
        erro = b.get(r)
    else:
        r.setRawHeader(QByteArray(b"Content-Type"), QByteArray(b"application/x-www-form-urlencoded"))
        erro = b.post(r, QByteArray(corpo))
    if erro != QgsBlockingNetworkRequest.ErrorCode.NoError:
        raise RuntimeError(f"Falha ao baixar {url.split('?')[0]}: {b.errorMessage()}")
    return bytes(b.reply().content())


def _dec(x):
    return f"{x:.2f}".replace(".", ",")


def _retiradas(l):
    """Uma linha por motivo, com os nomes e a contagem."""
    g = collections.defaultdict(collections.Counter)
    for x in l:
        g[re.sub(r"solta de \d+ m", "solta", x["motivo"])][x["nome"] or "sem nome"] += 1
    return [f"- {m} ({sum(c.values())}): " + ", ".join(n if q == 1 else f"{n} ({q})" for n, q in c.most_common()) for m, c in g.items()]


_QUADROS = {}  # quadros da imagem já baixados nesta sessão do QGIS


def _baixa_quadro(url):
    if url in _QUADROS:
        return _QUADROS[url]
    for k in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 QGIS"}), timeout=15) as r:
                b = r.read()
            if len(_QUADROS) > 6000:
                _QUADROS.clear()
            _QUADROS[url] = b
            return b
        except urllib.error.HTTPError as x:
            if x.code in (403, 404):
                return None
        except OSError:
            pass
        time.sleep(0.3 * 2 ** k)
    return None


class Ferrovia(Contrato):
    """Uma tarefa: uma área, uma imagem, uma camada de destino. O estado fica na pasta."""
    TRAVA = ("erros", "janelas_por_ver", "cruzamentos_por_decidir", "dnit_a_escolher")

    def _onde(self, k):
        k = int(k)
        return ponto_em(self.rede.pts(k), comprimento(self.rede.pts(k)) / 2)[0] if k in self.rede.arestas else None

    def _camadas_gravadas(self):
        return [self._camada(self.est["destino"])]

    def __init__(self, pasta, escala=None):
        self.pasta = os.path.abspath(pasta)
        os.makedirs(self.pasta, exist_ok=True)
        self.par = _json("parametros.json")
        self.escala = escala or self.par["escala_padrao"]
        self.modelos = _json("modelo_ferrovia.json")
        self.empresas = _json("concessionarias.json")
        self.est = dict(area=None, crs=None, imagem=None, destino=None, modelo="2.0", vistas={}, registro=[],
                        excluidas=[], exclui_ids=[], planejadas=[], absorvidas=[], dnit=None, teste=False, consultas=[], cartas=[], entorno=[])
        self.rede = Rede()
        self._ler()

    def _arq(self, nome):
        return os.path.join(self.pasta, nome)

    def _ler(self):
        if os.path.exists(self._arq("estado.json")):
            with open(self._arq("estado.json"), encoding="utf-8") as f:
                self.est.update(json.load(f))
            self.escala = self.est.get("escala", self.escala)
        if os.path.exists(self._arq("rede.json")):
            self.rede = Rede.abrir(self._arq("rede.json"))

    def _guardar(self, acao=None, **dados):
        if acao:
            self.est["registro"].append(dict(hora=datetime.datetime.now().isoformat(timespec="seconds"), acao=acao, **dados))
            # cópia de segurança para desfazer
            if os.path.exists(self._arq("rede.json")):
                ant = self._arq("desfazer")
                os.makedirs(ant, exist_ok=True)
                fila = sorted(os.listdir(ant))
                for velho in fila[:-9]:
                    os.remove(os.path.join(ant, velho))
                n = int(fila[-1][:6]) + 1 if fila else 1
                os.replace(self._arq("rede.json"), os.path.join(ant, f"{n:06d}.json"))
        self.est["escala"] = self.escala
        with open(self._arq("estado.json"), "w", encoding="utf-8") as f:
            json.dump(self.est, f, ensure_ascii=False, indent=1)
        self.rede.salvar(self._arq("rede.json"))
        self._mostra()

    def desfazer(self):
        ant = self._arq("desfazer")
        fila = sorted(os.listdir(ant)) if os.path.isdir(ant) else []
        if not fila:
            return dict(erro="Nada para desfazer.")
        os.replace(os.path.join(ant, fila[-1]), self._arq("rede.json"))
        self.rede = Rede.abrir(self._arq("rede.json"))
        self.est["registro"].append(dict(acao="desfazer"))
        with open(self._arq("estado.json"), "w", encoding="utf-8") as f:
            json.dump(self.est, f, ensure_ascii=False, indent=1)
        self._mostra()
        return dict(vias=len(self.rede.arestas), restam=len(fila) - 1)

    @property
    def modelo(self):
        return self.modelos[self.est["modelo"]]

    def minimo(self, nome):
        """Valor em metros, no terreno, de um mínimo da norma."""
        return self.par[nome]["valor"] * self.escala / 1000.0

    def _camada(self, ref):
        if ref is None:
            return None
        if hasattr(ref, "id"):
            return ref
        p = QgsProject.instance()
        c = p.mapLayer(ref)
        if c:
            return c
        l = p.mapLayersByName(ref)
        if not l and os.path.splitext(str(ref))[1]:  # veio o caminho do arquivo em vez do nome da camada
            alvo = os.path.normcase(os.path.abspath(str(ref)))
            l = [c for c in p.mapLayers().values() if os.path.normcase(os.path.abspath(c.source().split("|")[0])) == alvo]
            l = l if len(l) == 1 else []
        if l:
            return l[0]
        raise ValueError(f"Camada não encontrada no projeto: {ref}. Abertas: " + ", ".join(sorted(c.name() for c in p.mapLayers().values())[:30]))

    def _tr(self, de, para):
        return QgsCoordinateTransform(QgsCoordinateReferenceSystem(de) if isinstance(de, str) else de,
                                      QgsCoordinateReferenceSystem(para) if isinstance(para, str) else para, QgsProject.instance())

    def criar_banco(self, caminho, modelo="2.0"):
        """Cria um GeoPackage com infra_ferrovia_l, moldura e revisão, na EDGV Topo, e carrega no projeto."""
        if os.path.exists(caminho):
            return dict(erro="O arquivo já existe; use definir(destino=...) ou outro nome.", caminho=caminho)
        m = self.modelos[modelo]
        T = dict(varchar=QMetaType.Type.QString, smallint=QMetaType.Type.Int, integer=QMetaType.Type.Int, real=QMetaType.Type.Double)

        def campos(lista):
            f = QgsFields()
            for nome, tipo in lista:
                c = QgsField(nome, T[tipo.split("(")[0]])
                if tipo.startswith("varchar"):
                    c.setLength(255)
                f.append(c)
            return f
        txt = "varchar(255)"
        ident = [("id", txt)] + ([("geocodigo", txt)] if modelo == "2.0" else [])
        revisao = ident + [("descricao", txt), ("subfase_id", "integer"), ("corrigido", "smallint"), ("justificativa", txt), ("observacao", txt)]
        planos = [(CAMADA, QgsWkbTypes.Type.MultiLineString, ident + [(a["nome"], a["tipo"]) for a in m["atributos"]] + [("observacao", txt)]),
                  ("aux_moldura_a", QgsWkbTypes.Type.MultiPolygon, ident + [("nome", txt), ("mi", txt), ("inom", txt), ("observacao", txt)])]
        planos += [(f"aux_revisao_{s}", t, revisao) for s, t in (("p", QgsWkbTypes.Type.MultiPoint), ("l", QgsWkbTypes.Type.MultiLineString),
                                                                 ("a", QgsWkbTypes.Type.MultiPolygon))]
        crs = QgsCoordinateReferenceSystem(GEO)
        for i, (nome, geom, cs) in enumerate(planos):
            o = QgsVectorFileWriter.SaveVectorOptions()
            o.driverName, o.layerName, o.fileEncoding = "GPKG", nome, "UTF-8"
            o.layerOptions = ["GEOMETRY_NAME=geom", "FID=fid"]
            if i:
                o.actionOnExistingFile = QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
            w = QgsVectorFileWriter.create(caminho, campos(cs), geom, crs, QgsProject.instance().transformContext(), o)
            if w.hasError() != QgsVectorFileWriter.WriterError.NoError:
                raise RuntimeError(w.errorMessage())
            del w
        ids = {}
        for nome, _, _ in planos:
            c = QgsVectorLayer(f"{caminho}|layername={nome}", nome, "ogr")
            if nome == CAMADA:
                self._dominios(c, m)
                c.saveStyleToDatabase("dominios", "Nomes dos domínios da EDGV Topo na tabela", True, "")  # vale em qualquer QGIS
            QgsProject.instance().addMapLayer(c)
            ids[nome] = c.id()
        self.est.update(destino=ids[CAMADA], modelo=modelo)
        self._guardar("criar_banco", caminho=caminho, modelo=m["modelo"], versao=m["versao"])
        return dict(caminho=caminho, modelo=f'{m["modelo"]} {m["versao"]}', camadas=ids)

    @staticmethod
    def _dominios(c, m):
        from qgis.core import QgsEditorWidgetSetup
        for a in m["atributos"]:
            i = c.fields().indexOf(a["nome"])
            if a.get("valores") and i >= 0:
                c.setEditorWidgetSetup(i, QgsEditorWidgetSetup("ValueMap", {"map": [{f"{n} ({k})": k} for k, n in a["valores"].items()]}))

    def definir(self, imagem=None, destino=None, area=None, teste=False):
        """Diz com que imagem, camada de destino e área trabalhar.

        imagem/destino: nome ou id da camada. area: [xmin, ymin, xmax, ymax] em graus,
        nome de uma camada de polígono (moldura) ou "tela" (o que está visível).
        A imagem é a que o operador carregou: arquivo local ou WMS. Google e outros mapas de internet são recusados;
        teste=True os aceita só para teste, e o relatório avisa.
        """
        if imagem:
            c = self._camada(imagem)
            erro = F.recusa_imagem(c, teste)
            if erro:
                return dict(erro=erro)
            self.est.update(imagem=c.id(), teste=F.imagem_publica(c))
        elif not self.est["imagem"]:
            return dict(erro="Diga qual é a imagem: a ortoimagem local ou o WMS que o operador carregou no projeto. Se não há nenhuma, pare e peça a ele.", imagens_no_projeto=F.candidatas())
        if destino:
            c = self._camada(destino)
            nomes = {f.name() for f in c.fields()}
            falta = [a["nome"] for a in self.modelos["1.4"]["atributos"] if a["nome"] not in nomes]
            if falta:
                return dict(erro="A camada de destino não segue a EDGV Topo 1.4 nem 2.0.", campos_ausentes=falta)
            self.est.update(destino=c.id(), modelo="2.0" if "limite_legal" in nomes else "1.4")
        if area is not None:
            if area == "tela":
                from qgis.utils import iface
                g = QgsGeometry.fromRect(iface.mapCanvas().extent())
                g.transform(self._tr(iface.mapCanvas().mapSettings().destinationCrs(), GEO))
            elif isinstance(area, (list, tuple)):
                g = QgsGeometry.fromRect(QgsRectangle(*area))
            else:
                c = self._camada(area)
                fs = list(c.selectedFeatures()) or list(c.getFeatures())
                g = QgsGeometry.unaryUnion([f.geometry() for f in fs])
                g.transform(self._tr(c.crs(), GEO))
            if g.isEmpty():
                return dict(erro="Área vazia.")
            c = g.centroid().asPoint()
            fuso = int((c.x() + 180) // 6) + 1
            self.est["crs"] = f"EPSG:{(31960 if c.y() < 0 else 31954) + fuso}"
            self.est["area"] = g.asWkt(9)
        self._guardar()
        s = self.situacao()
        if self.est["crs"]:
            cr = QgsCoordinateReferenceSystem(self.est["crs"])
            s["sistema"] = f"{cr.authid()} {cr.description()}"
        return s


    def situacao(self):
        """Onde a tarefa está e o que falta."""
        at = self.rede.arestas
        km = sum(comprimento(self.rede.pts(e)) for e in at) / 1000
        j = self.janelas() if self.est["area"] and self.est["crs"] else {}
        ob = self.obras() if j else dict(por_olhar=[], cruzamentos_por_decidir=[], obras={})
        return dict(modelo=f'{self.modelo["modelo"]} {self.modelo["versao"]}', escala=self.escala, imagem=self.est["imagem"],
                    destino=self.est["destino"], vias=len(at), km=round(km, 2),
                    janelas=j.get("total"), janelas_por_ver=j.get("por_ver"),
                    atributos_presumidos=sum(1 for r in at.values() if self._presumidos(r)),
                    sem_prova_na_imagem=sum(1 for r in at.values() if not r.get("existe")),
                    obras=len(ob["obras"]), obras_por_olhar=len(ob["por_olhar"]), cruzamentos_por_decidir=len(ob["cruzamentos_por_decidir"]),
                    divergencias=sum(1 for r in at.values() if r.get("div")), dnit_a_escolher=sum(1 for r in at.values() if r.get("dnit_duvida")), planejadas_fora=len(self.est["planejadas"]))

    def _area(self, metrica=True):
        g = QgsGeometry.fromWkt(self.est["area"])
        if metrica:
            # a moldura é reta em graus e curva em UTM: sem os pontos no meio, o corte erra até 1 m numa folha 1:25.000
            g = g.densifyByDistance(0.0005)
            g.transform(self._tr(GEO, self.est["crs"]))
        return g

    def _na_moldura(self, crs):
        """Função que põe na linha exata da moldura, no sistema da camada, a ponta que foi cortada nela."""
        b = QgsGeometry.fromWkt(self.est["area"])
        if not QgsCoordinateReferenceSystem(crs).isGeographic():
            b = b.densifyByDistance(0.0005)
        b.transform(self._tr(GEO, crs))
        b = QgsGeometry(b.constGet().boundary())
        volta = self._tr(crs, self.est["crs"])

        def f(p):
            q = b.nearestPoint(QgsGeometry.fromPointXY(p)).asPoint()  # closestSegment ignora distância menor que 1e-8 grau
            return q if volta.transform(p).distance(volta.transform(q)) < 0.5 else p
        return f

    def consultar_osm(self, duvida, folga=300):
        """Consulta o OpenStreetMap para tirar uma dúvida que a imagem, os dados oficiais e as cartas não resolveram.

        duvida: o que se quer saber; vai para o relatório. Nada daqui entra na rede: a linha aparece em roxo pontilhado em
        ver(consulta=True), só para saber onde olhar, e quem desenha é você, sobre a imagem, com nova_via(). Depois chame comparar_consulta().
        """
        if len(str(duvida or "").strip()) < 8:
            return dict(erro="Escreva a dúvida que a consulta vai resolver.")
        g = self._area().buffer(folga, 4)
        g.transform(self._tr(self.est["crs"], "EPSG:4326"))
        b = g.boundingBox()
        cx = f"{b.yMinimum():.6f},{b.xMinimum():.6f},{b.yMaximum():.6f},{b.xMaximum():.6f}"
        q = f'[out:json][timeout:90];(way["railway"]({cx});way["proposed:railway"]({cx});way["construction:railway"]({cx});)->.f;(.f;way(around.f:60)["highway"];way(around.f:60)["waterway"];way(around.f:60)["natural"="water"];);(._;>;);out body;'
        try:
            d, origem = json.loads(_busca(OVERPASS, b"data=" + bytes(QUrl.toPercentEncoding(q))).decode("utf-8")), "Overpass"
        except (RuntimeError, ValueError):
            # Overpass fora do ar ou bloqueado: a API principal serve áreas pequenas; divide em quadros
            d, origem = self._osm_api(b), "API do OpenStreetMap"
        return dict(servidor=origem, **self._usa_consulta(d, duvida))

    def _usa_consulta(self, d, duvida):
        d, perto = self._separa(d)
        for nome, x in (("consulta_osm.json", d), ("consulta_osm_entorno.json", perto)):
            with open(self._arq(nome), "w", encoding="utf-8") as f:
                json.dump(x, f, ensure_ascii=False)
        area = self._area()
        self.est["planejadas"] = [x for x in self.est["planejadas"] if x.get("fonte") != "osm"]
        for p, t, cond, wid in self._linhas_consulta():
            if cond != "usar":
                g = QgsGeometry.fromPolylineXY([QgsPointXY(*q) for q in p]).intersection(area)
                if not g.isEmpty() and g.length() > 1:
                    self.est["planejadas"].append(dict(origem=wid, fonte="osm", condicao=cond, motivo=A.condicao(t)[1], nome=t.get("name"), m=round(g.length()), pts=p))
        self.est["consultas"].append(duvida)
        self._guardar("consultar_osm", duvida=duvida)
        return dict(vias_e_aguas_perto=sum(e["type"] == "way" for e in perto["elements"]), **self._mostra_osm(d), proximo="comparar_consulta()")

    def _linhas_consulta(self):
        """[(pontos em metros, tags, condição, id)] da consulta ao OpenStreetMap; vazio se não houve consulta."""
        if not os.path.exists(self._arq("consulta_osm.json")):
            return []
        with open(self._arq("consulta_osm.json"), encoding="utf-8") as f:
            d = json.load(f)["elements"]
        t, pos, out = self._tr("EPSG:4326", self.est["crs"]), {}, []
        for e in d:
            if e["type"] == "node":
                p = t.transform(QgsPointXY(e["lon"], e["lat"]))
                pos[e["id"]] = (p.x(), p.y())
        for w in d:
            if w["type"] == "way":
                p, c = [pos[n] for n in w["nodes"] if n in pos], A.condicao(w.get("tags", {}))[0]
                if len(p) > 1 and c != "fora":
                    out.append((p, w.get("tags", {}), c, str(w["id"])))
        return out

    def comparar_consulta(self, folga=45.0):
        """Confronta o seu desenho com a consulta ao OpenStreetMap e devolve só perguntas, nada é alterado.

        olhar: onde a consulta tem linha e você não desenhou nada perto; veja na imagem e use nova_via() ou descartar_consulta(n, motivo).
        atributos: o que ela diz onde nem fonte oficial nem carta têm valor; se fizer sentido, atribuir(ids, fonte="osm", ...).
        """
        area, sep = self._area(), self.minimo("separacao_linhas_mm")
        eixos = [(self.rede.pts(e), max(sep, 100) if r["at"].get("tipo_elemento_viario") in (O.TUNEL, O.SOB_VIA) else max(sep, folga)) for e, r in self.rede.arestas.items()]
        nossa = QgsGeometry.unaryUnion([QgsGeometry.fromPolylineXY([QgsPointXY(*q) for q in p]).buffer(w, 6) for p, w in eixos] or [QgsGeometry.fromWkt("Polygon EMPTY")])
        uteis, olhar = [x for x in self._linhas_consulta() if x[2] == "usar"], []
        ja = {x["n"]: x["motivo"] for x in self.est.get("consulta_descartada", [])}
        for p, t, _, wid in uteis:
            g = QgsGeometry.fromPolylineXY([QgsPointXY(*q) for q in p]).intersection(area)
            r = g if g.isEmpty() else g.difference(nossa)
            if not r.isEmpty() and r.length() >= 25:
                q = r.pointOnSurface().asPoint()
                olhar.append(dict(n=wid, m=round(r.length()), nome=t.get("name"), servico=t.get("service"), centro=(round(q.x(), 1), round(q.y(), 1)), motivo=ja.get(wid)))
        sug = collections.defaultdict(list)
        for e, r in self.rede.arestas.items():
            p, votos = self.rede.pts(e), collections.Counter()
            L = comprimento(p)
            n = max(3, int(L // 25))
            for k in range(n):
                q, an = ponto_em(p, L * (k + .5) / n)
                m = min(((projeta(q, z[0]), i) for i, z in enumerate(uteis)), default=None, key=lambda x: x[0][0])
                if m and m[0][0] < folga and abs(math.cos(an - m[0][3])) > .9:
                    votos[m[1]] += 1
            if not votos:
                continue
            at, fo, ex = A.do_osm(uteis[votos.most_common(1)[0][0]][1], self.modelo, self.empresas)
            for k, v in at.items():
                atual = r["at"].get(k)
                if fo[k] == "osm" and k not in VISUAIS + ("posicao_relativa",) and v not in (None, 0) and v != atual and (F.nivel(r["fonte"].get(k)) == 9 or atual in (None, 0, A.A_PREENCHER)) \
                        and not (k == "nome_elemento_viario" and r["at"].get("tipo_elemento_viario") not in O.OBRAS):
                    sug[(k, str(v))].append(e)
        return dict(olhar=[x for x in olhar if not x["motivo"]], descartadas=[x for x in olhar if x["motivo"]], atributos=[dict(campo=k, valor=v, vias=l) for (k, v), l in sug.items()])

    def descartar_consulta(self, n, motivo):
        """A linha n da consulta não existe na imagem, ou não cabe na escala. O motivo vai para o relatório."""
        if len(str(motivo or "").strip()) < 8:
            return dict(erro="Diga o que a imagem mostra.")
        self.est.setdefault("consulta_descartada", []).extend(dict(n=str(i), motivo=motivo) for i in ([n] if isinstance(n, (int, str)) else n))
        self._guardar("descartar_consulta", n=n, motivo=motivo)
        return dict(faltam=len(self.comparar_consulta()["olhar"]))

    @staticmethod
    def _separa(d):
        """(só as ferrovias, só as vias e águas perto delas)."""
        def trem(t):
            return A.condicao(t)[0] != "fora"
        vias = [e for e in d["elements"] if e["type"] == "way" and trem(e.get("tags", {}))]
        usados = {n for w in vias for n in w["nodes"]}
        return dict(elements=[e for e in d["elements"] if e["type"] == "node" and e["id"] in usados] + vias), O.entorno(d["elements"], trem)

    def _mostra_osm(self, d):
        nos = {e["id"]: e for e in d["elements"] if e["type"] == "node"}
        fs, c = [], collections.Counter()
        for w in d["elements"]:
            t = w.get("tags", {})
            pts = [QgsPointXY(nos[n]["lon"], nos[n]["lat"]) for n in w.get("nodes", []) if n in nos]
            cond = A.condicao(t)[0] if w["type"] == "way" else "fora"
            if len(pts) > 1 and cond != "fora":
                c[cond] += 1
                fs.append((QgsGeometry.fromPolylineXY(pts), [str(w["id"]), cond] + [t.get(k) for k in ("railway", "name", "official_name", "gauge", "electrified", "operator", "service")]))
        self._memoria("CONSULTA OpenStreetMap (não copiar)", "LineString", "EPSG:4326",
                      ["osm_id", "condicao", "railway", "name", "official_name", "gauge", "electrified", "operator", "service"], fs, "#b060ff", 0.3)
        return dict(linhas_na_consulta=len(fs), por_condicao=dict(c))

    def camadas_dnit(self, filtro="ferrovi|patio"):
        """Lista as camadas do GeoServer do DNIT cujo nome ou título combina com o filtro."""
        x = _busca(DNIT_WFS + "?service=WFS&version=2.0.0&request=GetCapabilities").decode("utf-8", "replace")
        l = re.findall(r"<FeatureType[^>]*>.*?<Name>(.*?)</Name>.*?<Title>(.*?)</Title>", x, re.S)
        return dict(camadas=[a for a in l if re.search(filtro, " ".join(a), re.I)][:80], total=len(l))

    def baixar_dnit(self, camada=DNIT_FERROVIAS, folga=1500):
        """Baixa do servidor do DNIT as ferrovias da área: concessionária, bitola, nome da linha e se o tráfego está interrompido.

        Se o servidor não responder, devolve o endereço para abrir no navegador: salve o resultado como .geojson
        e abra com usar_dnit(caminho).
        """
        g = self._area().buffer(folga, 4)
        g.transform(self._tr(self.est["crs"], GEO))
        b = g.boundingBox()
        u = QUrl(DNIT_WFS)
        q = QUrlQuery()
        for k, v in dict(service="WFS", version="1.1.0", request="GetFeature", typeName=camada, outputFormat="application/json",
                         srsName=GEO, bbox=f"{b.xMinimum():.5f},{b.yMinimum():.5f},{b.xMaximum():.5f},{b.yMaximum():.5f},{GEO}").items():
            q.addQueryItem(k, v)
        u.setQuery(q)
        try:
            d = json.loads(_busca(u.toString()).decode("utf-8"))
        except Exception as x:
            return dict(erro=f"O servidor do DNIT não respondeu ({x}).", abra_no_navegador=u.toString(),
                        depois="salve como .geojson e chame usar_dnit(caminho)")
        arq = self._arq("ferrovias_" + re.sub(r"\W", "_", camada) + ".geojson")
        with open(arq, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        return self.usar_dnit(arq)

    def usar_dnit(self, arquivo):
        """Abre um arquivo de ferrovias do DNIT (geojson, shp, gpkg) e o carrega no projeto."""
        c = QgsVectorLayer(arquivo, "DNIT ferrovias", "ogr")
        if not c.isValid():
            return dict(erro=f"Não consegui abrir {arquivo}.")
        QgsProject.instance().addMapLayer(c)
        self.est["dnit"] = c.id()
        self._guardar()
        return dict(camada=c.id(), feicoes=c.featureCount(), campos=c.fields().names(),
                    linhas=[{k: str(_limpo(v) or "") for k, v in f.attributeMap().items() if k in ("Linha", "Concessionaria", "Bitola", "Sentido")} for f in list(c.getFeatures())[:20]],
                    proximo="desenhe com nova_via() e depois chame atributos_dnit()")

    def usar_carta(self, camada, campos=None):
        """Carta antiga do Exército: vetor (EDGV) ou folha escaneada e georreferenciada, já aberta no projeto.

        Vetor: atributos_carta() passa os atributos onde não há dado oficial; campos traduz os nomes, ex.: {"nome": "nm_linha"}.
        Folha escaneada: leia com ver_carta() e use atribuir(ids, fonte="carta", ...).
        """
        c = self._camada(camada)
        vetor = isinstance(c, QgsVectorLayer)
        if vetor and F.e_osm(c):
            return dict(erro="Esta camada é do OpenStreetMap, não uma carta. Use consultar_osm(duvida).")
        self.est["cartas"] = [x for x in self.est["cartas"] if x["id"] != c.id()] + [dict(id=c.id(), nome=c.name(), vetor=vetor, campos=campos or {})]
        self._guardar("usar_carta", camada=c.name())
        return dict(carta=c.name(), tipo="vetor" if vetor else "folha", proximo="atributos_carta()" if vetor else "ver_carta(centro=(x, y))")

    def usar_entorno(self, camada, tipo):
        """Vias ("via") ou águas ("agua") de camada do projeto, oficial ou já extraída, para achar onde a ferrovia cruza algo: obras()."""
        c = self._camada(camada)
        if tipo not in ("via", "agua"):
            return dict(erro='tipo é "via" ou "agua".')
        if F.e_osm(c):
            return dict(erro="Esta camada é do OpenStreetMap. Use consultar_osm(duvida).")
        self.est["entorno"] = [x for x in self.est["entorno"] if x["id"] != c.id()] + [dict(id=c.id(), nome=c.name(), tipo=tipo)]
        self._guardar("usar_entorno", camada=c.name(), tipo=tipo)
        return dict(cruzamentos_por_decidir=self.obras()["cruzamentos_por_decidir"])

    def _linhas_carta(self):
        """[(pontos em metros, atributos com nome da EDGV, nome da carta)] das cartas em vetor."""
        out, area = [], self._area().boundingBox().buffered(300)
        for x in self.est["cartas"]:
            c = QgsProject.instance().mapLayer(x["id"])
            if not x["vetor"] or c is None:
                continue
            t, nomes = self._tr(c.crs(), self.est["crs"]), {f.name() for f in c.fields()}
            for f in c.getFeatures(QgsFeatureRequest().setFilterRect(self._tr(self.est["crs"], c.crs()).transformBoundingBox(area))):
                g = QgsGeometry(f.geometry())
                g.transform(t)
                at = {k: _limpo(f[x["campos"].get(k, k)]) for k in DE_CARTA if x["campos"].get(k, k) in nomes}
                for p in (g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]):
                    if len(p) > 1:
                        out.append(([(q.x(), q.y()) for q in p], {k: v for k, v in at.items() if v not in (None, "", 0, A.A_PREENCHER, A.NAO_APLICA)}, x["nome"]))
        return out

    def atributos_carta(self):
        """Atributos da carta antiga onde não há dado oficial. Onde a carta contradiz o oficial, vale o oficial e o relatório conta."""
        linhas, lim = self._linhas_carta(), self.par["distancia_carta_m"]["valor"]
        if not linhas:
            return dict(erro="Nenhuma carta em vetor com linhas na área. Use usar_carta(camada); folha escaneada se lê com ver_carta().")
        feitas, sem, contra = collections.Counter(), [], []
        for e, r in self.rede.arestas.items():
            p = self.rede.pts(e)
            cand = [(d, x, n) for d, x, n in ((self._junto(p, q), x, n) for q, x, n in linhas) if d <= lim]
            if not cand:
                sem.append(e)
                continue
            _, x, n = min(cand, key=lambda c: c[0])
            for k, v in x.items():
                velho = r["at"].get(k)
                if k == "nome_elemento_viario" and r["at"].get("tipo_elemento_viario") not in O.OBRAS:
                    continue
                if F.nivel(r["fonte"].get(k)) > 2 or velho in (None, 0, A.A_PREENCHER):
                    r["at"][k], r["fonte"][k] = v, "carta"
                    feitas[k] += 1
                elif str(velho) != str(v) and not (k == "nome" and A.parecido(velho, v) >= .75):
                    contra.append(dict(via=e, campo=k, fica=velho, de=r["fonte"][k], carta=v))
        self.est["contra_carta"] = contra
        self._guardar("atributos_carta", preenchidos=dict(feitas), sem_correspondente=sem)
        return dict(preenchidos=dict(feitas), sem_correspondente=sem, carta_diverge=contra)

    def _junto(self, p, q):
        """Distância média da linha p à linha q; soma 150 m onde os rumos não combinam."""
        L, ds = comprimento(p), []
        for k in range(5):
            m, an = ponto_em(p, L * (k + .5) / 5)
            d, _, _, a2 = projeta(m, q)
            ds.append(d + (0 if abs(math.cos(an - a2)) > 0.8 else 150))
        return float(np.mean(ds))

    def ver_carta(self, centro, lado=600.0, px=800):
        """A imagem e a carta antiga lado a lado, no mesmo lugar: imagem à esquerda, carta à direita. Para ler nome e símbolo na folha."""
        cs = [QgsProject.instance().mapLayer(x["id"]) for x in self.est["cartas"]]
        cs = [c for c in cs if c is not None]
        if not cs:
            return dict(erro="Nenhuma carta aberta: usar_carta(camada).")
        tot = QImage(px * 2 + 4, px, QImage.Format.Format_RGB32)
        tot.fill(QColor("black"))
        P = QPainter(tot)
        P.drawImage(0, 0, self._render(centro[0], centro[1], lado, px, [self._camada(self.est["imagem"])]))
        P.drawImage(px + 4, 0, self._render(centro[0], centro[1], lado, px, cs))
        P.end()
        png = self._arq("carta.png")
        tot.save(png)
        return dict(png=png, metros_por_pixel=round(lado / px, 2))


    def montar_rede(self, camada, campos=None, fonte="oficial"):
        """Opcional: parte das linhas de uma base oficial ou carta antiga detalhada, em vez de desenhar do zero.

        A posição continua sendo a da imagem: leve cada linha para os trilhos com ver_faixa() e puxar(). Não serve para o DNIT, que é
        grosseiro, e recusa camada do OpenStreetMap. fonte: "oficial" ou "carta". campos traduz para as chaves
        usadas aqui, ex.: {"railway": "tipo", "name": "nome", "gauge": "bitola"}. Planejada, projetada, em construção e
        removida não entram na rede: ficam guardadas à parte, aparecem tracejadas em ver() e vão para o relatório.
        """
        c = self._camada(camada)
        if F.e_osm(c):
            return dict(erro="Geometria do OpenStreetMap não entra no banco, nem ajustada. Desenhe sobre a imagem com nova_via().")
        self.rede = Rede()
        area = self._area()
        pos, vias = {}, []
        t, cel = self._tr(c.crs(), self.est["crs"]), {}
        ret = QgsFeatureRequest().setFilterRect(self._tr(self.est["crs"], c.crs()).transformBoundingBox(area.boundingBox()))
        for f in c.getFeatures(ret):
            g = QgsGeometry(f.geometry())
            g.transform(t)
            tags = {k: str(f[v]) for k, v in (campos or {}).items() if _limpo(f[v]) not in (None, "")}
            texto = " ".join(str(_limpo(x) or "") for x in f.attributes())
            if A.PAPEL.search(texto):  # qualquer campo que diga planejada, projetada, em estudo
                tags["railway"] = "proposed"
            elif A.OBRA.search(texto):
                tags["railway"] = "construction"
            elif tags.get("railway") not in set(A.TIPO_OSM) | A.PLANEJADA | A.REMOVIDA | {"construction"}:
                tags["railway"] = "rail"
            for parte in (g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]):
                ids = []
                for p in parte:
                    k = (round(p.x(), 1), round(p.y(), 1))
                    cel.setdefault(k, len(cel))
                    pos.setdefault(cel[k], (p.x(), p.y()))
                    ids.append(cel[k])
                vias.append((ids, tags, f.id()))
        uteis, fora = [], []
        for ns, tags, wid in vias:
            cond, motivo = A.condicao(tags)
            if cond == "fora" or len(ns) < 2:
                continue
            if cond == "usar":
                at, fo, ex = A.do_osm(tags, self.modelo, self.empresas)
                uteis.append((ns, (at, {k: fonte if v == "osm" else v for k, v in fo.items()}, ex), wid))
                continue
            g = QgsGeometry.fromPolylineXY([QgsPointXY(*pos[n]) for n in ns])
            if g.intersects(area):
                fora.append(dict(origem=str(wid), condicao=cond, motivo=motivo, nome=tags.get("name"), m=round(g.intersection(area).length()), pts=[pos[n] for n in ns]))
        uso = collections.Counter(n for ns, _, _ in uteis for n in set(ns))
        for ns, _, _ in uteis:
            uso[ns[0]] += 1
            uso[ns[-1]] += 1
        mapa = {}

        def no(n):
            if n not in mapa:
                mapa[n] = self.rede.novo_no(pos[n])
            return mapa[n]
        for ns, (at, fo, ex), wid in uteis:
            ini = 0
            for i in range(1, len(ns)):
                if uso[ns[i]] > 1 or i == len(ns) - 1:
                    self.rede.nova_aresta(no(ns[ini]), no(ns[i]), [pos[k] for k in ns[ini + 1:i]], at, fo, origem=str(wid), visto=False, **ex)
                    ini = i
        # sobra 150 m além da moldura: o corte exato vem depois do ajuste, para nenhuma linha ficar aquém dela
        self._recorta(area.buffer(150, 4))
        self.rede.remove_minimas(self.minimo("raio_topologia_mm"))
        self.rede.limpa_nos()
        self.est.update(vistas={}, cortar=True, planejadas=fora, absorvidas=[])
        self._guardar("montar_rede", fonte=c.name(), vias=len(self.rede.arestas), fora=len(fora))
        return dict(vias=len(self.rede.arestas), nao_construidas_fora=[{k: x[k] for k in ("condicao", "nome", "motivo", "m")} for x in fora],
                    com_suspeita=[e for e, r in self.rede.arestas.items() if r.get("suspeita")], proximo="atributos_dnit(), juntar_linhas()")

    def _linhas_dnit(self):
        c = self._camada(self.est["dnit"])
        t, out, papel = self._tr(c.crs(), self.est["crs"]), [], []
        cx = self._area().boundingBox().buffered(1500)
        for f in c.getFeatures():
            g = QgsGeometry(f.geometry())
            g.transform(t)
            g = g.intersection(QgsGeometry.fromRect(cx))
            x = {k: str(_limpo(v) or "") for k, v in f.attributeMap().items()}
            texto = " ".join(x.values())
            if g.isEmpty():
                continue
            for p in (g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]):
                if len(p) > 1:
                    (papel if A.PAPEL.search(texto) or A.OBRA.search(texto) else out).append(([(q.x(), q.y()) for q in p], x))
        return out, papel

    def atributos_dnit(self):
        """Passa concessionária, bitola, nome, administração e jurisdição do DNIT para as linhas que você desenhou.

        Dado oficial vale mais que carta antiga e que fonte não oficial: troca o que veio delas. A geometria do DNIT é grosseira e
        não é usada. Onde duas linhas do DNIT passam perto e dizem coisas diferentes, o trecho fica em a_escolher: olhe a
        ligação dos trilhos na imagem e chame escolher_dnit(ids, linha).
        """
        if not self.est["dnit"]:
            return dict(erro="Chame baixar_dnit() ou usar_dnit(arquivo) antes.")
        linhas, papel = self._linhas_dnit()
        self.est["planejadas"] = [x for x in self.est["planejadas"] if x["origem"] != "DNIT"]
        area = self._area()
        for p, x in papel:
            g = QgsGeometry.fromPolylineXY([QgsPointXY(*q) for q in p])
            if g.intersects(area):
                self.est["planejadas"].append(dict(origem="DNIT", condicao="planejada", motivo="campo do DNIT", nome=x.get("Linha"), m=round(g.intersection(area).length()), pts=p))
        lim, folga = self.par["distancia_dnit_m"]["valor"], self.par["duvida_dnit_m"]["valor"]
        feitas, sem, avisos, inter, trocou = 0, [], {}, [], []
        for e, r in self.rede.arestas.items():
            cand = {}
            for q, x in linhas:
                d = self._junto(self.rede.pts(e), q)
                k = tuple(x.get(c) for c in ("Linha", "Concessionaria", "Bitola"))
                if d <= lim and (k not in cand or d < cand[k][0]):
                    cand[k] = (d, x)
            r.pop("dnit_duvida", None)
            if r.get("dnit_fixo"):
                cand = {k: v for k, v in cand.items() if A.parecido(k[0], r["dnit_fixo"]) >= .95} or cand
            if not cand:
                sem.append(e)
                continue
            l = sorted(cand.values(), key=lambda c: c[0])
            d, x = l[0]
            if len(l) > 1 and l[1][0] - d < folga and not r.get("dnit_fixo"):
                r["dnit_duvida"] = [dict(linha=y.get("Linha"), empresa=y.get("Concessionaria"), bitola=y.get("Bitola"), distancia_m=round(z)) for z, y in l if z - d < folga]
            emp, novos, div = self.empresas.get(x.get("Concessionaria")) or {}, {}, {}
            b = A.bitola_dnit(x.get("Bitola"))
            if b:
                novos["bitola"] = b
            if emp.get("nome"):
                novos.update(administracao=7, concessionaria=emp["nome"])
            elif x.get("Concessionaria"):
                novos["administracao"] = 7
                avisos[x["Concessionaria"]] = emp.get("aviso") or "código sem nome em dados/concessionarias.json: pesquise e use atribuir()"
            novos["jurisdicao"] = 1
            if emp.get("aviso"):
                avisos[x["Concessionaria"]] = emp["aviso"]
            nome = A.nome_linha(x.get("Linha"))
            if nome and not r.get("servico"):
                novos["nome"] = nome
            for k, v in novos.items():
                if k in r.get("decididos", []) or F.nivel(r["fonte"].get(k)) == 0:
                    continue
                velho = r["at"].get(k)
                if F.nivel(r["fonte"].get(k)) in (2, 3) and str(velho) != str(v):
                    trocou.append(dict(via=e, campo=k, sai=velho, de=r["fonte"][k], entra=v))
                r["at"][k], r["fonte"][k] = v, "dnit"
            if x.get("Sentido") == "Interrompido":
                inter.append(e)
                if r["fonte"]["situacao_fisica"] == "padrao":
                    div["situacao_fisica"] = dict(dnit="tráfego interrompido", atual="construída")
            r["div"] = div
            r["dnit"] = dict(linha=x.get("Linha"), empresa=x.get("Concessionaria"), bitola=x.get("Bitola"), sentido=x.get("Sentido"), id=x.get("id_ferrovia"), distancia_m=round(d))
            feitas += 1
        self._guardar("atributos_dnit", vias=feitas, sem_correspondente=sem)
        return dict(vias=feitas, sem_correspondente_no_dnit=sem, trafego_interrompido=inter, avisos=avisos, trocados_pelo_oficial=trocou,
                    a_escolher={e: r["dnit_duvida"] for e, r in self.rede.arestas.items() if r.get("dnit_duvida")}, divergencias=self.divergencias())

    def escolher_dnit(self, ids, linha):
        """Diz a que linha do DNIT o trecho pertence (nome como está em a_escolher), pelo que se vê na ligação dos trilhos."""
        lim, linhas = self.par["distancia_dnit_m"]["valor"], self._linhas_dnit()[0]
        falta = [e for e in ([ids] if isinstance(ids, int) else ids) if e not in self.rede.arestas]
        if falta:
            return dict(erro=f"Trechos que não existem: {falta}. O número muda depois de dividir ou de finalizar_geometria().")
        for e in [ids] if isinstance(ids, int) else ids:
            perto = sorted({str(x.get("Linha")) for q, x in linhas if self._junto(self.rede.pts(e), q) <= lim})
            if not any(A.parecido(n, linha) >= .95 for n in perto):
                return dict(erro=f'"{linha}" não passa a menos de {lim} m do trecho {e}, no mesmo rumo. Perto dele o DNIT tem: {", ".join(perto) or "nada"}.')
        for e in [ids] if isinstance(ids, int) else ids:
            self.rede.arestas[e]["dnit_fixo"] = linha
        self._guardar("escolher_dnit", ids=ids, linha=linha)
        x = self.atributos_dnit()
        return dict(a_escolher=x["a_escolher"], ficou={e: self.rede.arestas[e].get("dnit") for e in ([ids] if isinstance(ids, int) else ids)})

    def incluir_obra(self, origem, prova, pontos, vista=None):
        """Só a pedido do operador: linha em construção (não planejada) que a imagem mostra, desenhada por você, com situacao_fisica 4."""
        x = next((x for x in self.est["planejadas"] if x["origem"] == str(origem)), None)
        if not x or x["condicao"] != "obra":
            return dict(erro="Só linha em construção pode entrar. Planejada não entra: não existe no terreno.")
        r = self.nova_via(pontos, vista, prova=prova, mesmo_planejada=True, situacao_fisica=4)
        if "erro" not in r:
            self.est["planejadas"].remove(x)
            self._guardar("incluir_obra", id=r["id"], prova=prova)
        return r

    def _sobre_plano(self, p, folga=15.0):
        """Nome da linha não construída que o traçado p acompanha, se houver."""
        L = comprimento(p)
        for x in self.est["planejadas"]:
            if x["condicao"] in ("planejada", "obra") and sum(projeta(ponto_em(p, L * k / 10)[0], x["pts"])[0] <= folga for k in range(11)) >= 7:
                return f'{x["condicao"]}: {x["nome"] or "sem nome"}'
        return None

    @staticmethod
    def _osm_api(b, quadro=0.02):
        vistos = {}
        nx, ny = max(1, math.ceil(b.width() / quadro)), max(1, math.ceil(b.height() / quadro))
        if nx * ny > 60:
            raise RuntimeError("Área grande demais para a API do OpenStreetMap; use o Overpass ou um arquivo já baixado.")
        for i in range(nx):
            for j in range(ny):
                x, y = b.xMinimum() + b.width() * i / nx, b.yMinimum() + b.height() * j / ny
                u = f"{OSM_API}?bbox={x:.6f},{y:.6f},{x + b.width() / nx:.6f},{y + b.height() / ny:.6f}"
                for e in json.loads(_busca(u).decode("utf-8"))["elements"]:
                    if e["type"] in ("node", "way"):
                        vistos[(e["type"], e["id"])] = e
        return dict(elements=list(vistos.values()))

    def _recorta(self, area):
        """Corta na moldura; o ponto de corte vira nó marcado como borda."""
        r = self.rede
        for e in list(r.arestas):
            g = QgsGeometry.fromPolylineXY([QgsPointXY(*p) for p in r.pts(e)])
            if area.contains(g):
                continue
            a = r.arestas.pop(e)
            c = g.intersection(area)
            if c.isEmpty() or c.type() != QgsWkbTypes.GeometryType.LineGeometry:
                continue
            for parte in (c.asMultiPolyline() if c.isMultipart() else [c.asPolyline()]):
                p = [(q.x(), q.y()) for q in parte]
                pontas = [(math.dist(p[0], r.nos[a[k]]), a[k]) for k in "ab"]
                pontas2 = [(math.dist(p[-1], r.nos[a[k]]), a[k]) for k in "ab"]
                n1 = min(pontas)[1] if min(pontas)[0] < 0.01 else r.novo_no(p[0])
                n2 = min(pontas2)[1] if min(pontas2)[0] < 0.01 else r.novo_no(p[-1])
                r.nova_aresta(n1, n2, p[1:-1], a["at"], a["fonte"], **{k: v for k, v in a.items() if k not in ("a", "b", "meio", "at", "fonte")})

    def juntar_linhas(self, principais=(), manter=()):
        """Linhas paralelas que não se distinguem na escala viram uma só, com nr_linhas (ET-ADGV 3.0, 1.11.5).

        Fica no lugar a linha principal, sobre um trilho de verdade; desvio, linha de pátio e segunda linha a menos de 2 mm
        (50 m em 1:25.000) são absorvidos e contados. principais: ids que mandam; manter: ids que não podem ser absorvidos.
        """
        sep, R = self.minimo("separacao_linhas_mm"), self.rede
        ordem = sorted(R.arestas, key=lambda e: (e not in principais, {"main": 0, "branch": 1}.get(R.arestas[e].get("uso"), 2) if not R.arestas[e].get("servico") else 3,
                                                 R.arestas[e]["at"].get("situacao_fisica") == 1, -comprimento(R.pts(e))))
        geo = {e: R.pts(e) for e in R.arestas}
        ficam, saem = [], {}
        for e in ordem:
            L = comprimento(geo[e])
            n = max(3, int(L // 8))
            c = collections.Counter()
            for k in range(n):
                q, an = ponto_em(geo[e], L * (k + .5) / n)
                m = min(((projeta(q, geo[f]), f) for f in ficam), default=None, key=lambda t: t[0][0])
                if m and m[0][0] <= sep and abs(math.cos(an - m[0][3])) > math.cos(math.radians(20)):
                    c[m[1]] += 1
            if e not in manter and e not in principais and sum(c.values()) >= 0.8 * n:
                saem[e] = c.most_common(1)[0][0]
            else:
                ficam.append(e)
        # ramal que só chega à principal por cima de linhas absorvidas: se ela passa perto, o ramal é ligado nela com um ângulo
        # de aparelho de mudança de via; se passa longe, volta o caminho mais curto pelas linhas absorvidas
        perto = self.minimo("ligacao_ramal_mm")
        devolvidas, ligadas = [], []

        def distancia(n, g):
            minha = next(iter(g[n]))
            return min((projeta(R.nos[n], geo[f])[0] for f in ficam if f != minha), default=float("inf"))
        while True:
            g = collections.defaultdict(set)
            for e in ficam:
                for k in "ab":
                    g[R.arestas[e][k]].add(e)
            todas = {n for r in R.arestas.values() for n in (r["a"], r["b"])}
            grau = collections.Counter(R.arestas[e][k] for e in R.arestas for k in "ab")
            caminho = None
            for n in sorted(todas):
                if len(g[n]) == 1 and grau[n] > 1 and distancia(n, g) > perto:
                    caminho = self._trajeto(n, saem, {m for m in g if g[m] and m != n})
                    if caminho:
                        break
            if not caminho:
                break
            for e in caminho:
                saem.pop(e)
                ficam.append(e)
            devolvidas += caminho
        # linha absorvida que era a única passagem entre duas que ficaram (uma acompanha cada pedaço dela) tem de voltar
        fora = self._quebram(ficam, saem, geo, perto)
        while fora:
            saem.pop(fora)
            ficam.append(fora)
            devolvidas.append(fora)
            fora = self._quebram(ficam, saem, geo, perto)
        for e in saem:
            r = R.arestas.pop(e)
            self.est["absorvidas"].append(dict(id=e, origem=r.get("origem"), pts=geo[e], servico=r.get("servico"), trilhas=r.get("trilhas", 1)))
        R.limpa_nos()
        for n, es in R.liga().items():
            if len(es) == 1 and grau[n] > 1 and self._encosta(es[0][0], es[0][1], perto):
                ligadas.append(es[0][0])
        cont = self._conta_linhas()
        self._guardar("juntar_linhas", absorvidas=len(saem), ficaram=len(R.arestas))
        return dict(absorvidas=len(saem), devolvidas_para_ligar=devolvidas, ramais_ligados_na_principal=ligadas, separacao_m=sep, vias=len(R.arestas), nr_linhas=cont,
                    aviso="Confira nr_linhas na imagem com ver_trilhos(): a base pode não ter todas as linhas do pátio.")

    def _quebram(self, ficam, saem, geo, perto, passo=10.0):
        """A linha absorvida mais comprida cuja falta obriga a dar uma volta entre os seus dois extremos, ou None."""
        R, am, g, juntos = self.rede, [], collections.defaultdict(list), collections.defaultdict(list)

        def liga(i, j, d):
            g[i].append((j, d))
            g[j].append((i, d))
        for f in ficam:
            L = comprimento(geo[f])
            n, ini = max(1, math.ceil(L / passo)), len(am)
            for k in range(n + 1):
                am.append((*ponto_em(geo[f], L * k / n)[0], f))
                if k:
                    liga(len(am) - 2, len(am) - 1, L / n)
            juntos[R.arestas[f]["a"]].append(ini)
            juntos[R.arestas[f]["b"]].append(len(am) - 1)
        if not am:
            return None
        xy, dona = np.array([a[:2] for a in am]), np.array([a[2] for a in am])
        for l in juntos.values():
            for i in l:
                d = np.hypot(*(xy - xy[i]).T)
                for j in l:
                    if j != i:
                        liga(i, j, 0.0)
                if len(l) == 1:  # ponta que vai ser ligada na vizinha
                    d[dona == dona[i]] = 1e9
                    if d.min() <= perto + passo:
                        liga(i, int(d.argmin()), float(d.min()))
        for e in sorted(saem, key=lambda e: -comprimento(geo[e])):
            L = comprimento(geo[e])
            if L < 60:
                continue
            pontas = []
            for k in (0, -1):
                d = np.hypot(*(xy - np.array(geo[e][k])).T)
                pontas.append({int(i) for i in np.flatnonzero(d <= max(perto, float(d.min())) + passo)})
            teto, fila, visto, achou = 1.5 * L + 100, [(0.0, i) for i in pontas[0]], set(), False
            while fila:
                d, m = heapq.heappop(fila)
                if m in pontas[1]:
                    achou = True
                    break
                if m in visto or d > teto:
                    continue
                visto.add(m)
                for o, c in g[m]:
                    if o not in visto:
                        heapq.heappush(fila, (d + c, o))
            if not achou:
                return e
        return None

    def _encosta(self, e, k, perto):
        """Liga a ponta k da aresta e na linha vizinha, adiante no sentido em que ela chega (abertura de 1 para 8)."""
        R = self.rede
        p = R.pts(e) if k == "b" else R.pts(e)[::-1]
        fim = p[-1]
        d, f = min(((projeta(fim, R.pts(i))[0], i) for i in R.arestas if i != e), default=(float("inf"), None))
        if d > perto:
            return False
        an = ponto_em(p, comprimento(p))[1]
        v = R.pts(f)
        _, s, _, a = projeta(fim, v)
        frente = math.cos(a - an) >= 0
        s += (8 * d if frente else -8 * d)
        resta = s - comprimento(v) if frente else -s
        no = R.arestas[f]["b" if frente else "a"]
        if resta > 0:  # a vizinha acaba antes: segue na que continua dela, se só houver uma
            segue = [(i, kk) for i, kk in R.liga()[no] if i not in (e, f)]
            if len(segue) == 1:
                i, kk = segue[0]
                L = comprimento(R.pts(i))
                if resta < L:
                    f, s, resta = i, (resta if kk == "a" else L - resta), 0
        if resta <= 0:
            total = comprimento(R.pts(f))
            if min(s, total - s) < 5:  # não deixa um toco de poucos metros
                no = R.arestas[f]["a" if s < 5 else "b"]
            else:
                no, _ = R.divide(f, ponto_em(R.pts(f), s)[0])
        r = R.arestas[e]
        r["meio"] = r["meio"] + [fim] if k == "b" else [fim] + r["meio"]
        r[k] = no
        R.limpa_nos()
        return True

    def _trajeto(self, n, soltas, alvos):
        """Caminho mais curto de n até um nó de alvos, só pelas arestas soltas."""
        g = collections.defaultdict(list)
        for e in soltas:
            r, L = self.rede.arestas[e], comprimento(self.rede.pts(e))
            g[r["a"]].append((r["b"], e, L))
            g[r["b"]].append((r["a"], e, L))
        fila, visto = [(0.0, n, [])], set()
        while fila:
            d, m, cam = heapq.heappop(fila)
            if m in visto:
                continue
            visto.add(m)
            if m in alvos and cam:
                return cam
            for o, e, L in g[m]:
                heapq.heappush(fila, (d + L, o, cam + [e]))
        return None

    def _segue(self, e, k, g):
        """A aresta que continua e na ponta k quase na mesma direção, ou None."""
        R = self.rede

        def rumo(i, kk):
            p = R.pts(i) if kk == "a" else R.pts(i)[::-1]
            q = ponto_em(p, min(15.0, comprimento(p)))[0]
            return math.atan2(q[1] - p[0][1], q[0] - p[0][0])
        a = rumo(e, k)
        l = [(math.cos(rumo(i, kk) - a), i) for i, kk in g[R.arestas[e][k]] if i != e]
        return min(l)[1] if l and min(l)[0] < -0.9 else None

    def _conta_linhas(self):
        """nr_linhas ao longo de cada eixo, pelas linhas absorvidas; só muda em trechos a partir do comprimento mínimo."""
        sep, minimo, R = self.minimo("separacao_linhas_mm"), self.minimo("mudanca_nr_linhas_mm"), self.rede
        eixos = {e: R.pts(e) for e in R.arestas}
        soma = {e: collections.Counter() for e in eixos}
        passo = 10.0
        for x in self.est["absorvidas"]:
            L, visto = comprimento(x["pts"]), set()
            for k in range(max(2, int(L // 5))):
                q, _ = ponto_em(x["pts"], L * (k + .5) / max(2, int(L // 5)))
                (d, s, _, _), e = min((projeta(q, p), e) for e, p in eixos.items())
                if d <= sep and (e, int(s // passo)) not in visto:
                    visto.add((e, int(s // passo)))
                    soma[e][int(s // passo)] += x["trilhas"]
        cont = collections.Counter()
        for e, p in eixos.items():
            r = R.arestas[e]
            if r["fonte"].get("nr_linhas") == "imagem":
                continue
            L = comprimento(p)
            serie = [min(3, r.get("trilhas", 1) + soma[e][k]) for k in range(max(1, int(math.ceil(L / passo))))]
            blocos = []
            for k, v in enumerate(serie):
                if blocos and blocos[-1][2] == v:
                    blocos[-1][1] = k + 1
                else:
                    blocos.append([k, k + 1, v])
            while len(blocos) > 1:
                i = min(range(len(blocos)), key=lambda i: blocos[i][1] - blocos[i][0])
                if (blocos[i][1] - blocos[i][0]) * passo >= minimo:
                    break
                viz = [j for j in (i - 1, i + 1) if 0 <= j < len(blocos)]
                j = max(viz, key=lambda j: blocos[j][1] - blocos[j][0])
                blocos[j][0], blocos[j][1] = min(blocos[i][0], blocos[j][0]), max(blocos[i][1], blocos[j][1])
                del blocos[i]
                k = 1
                while k < len(blocos):
                    if blocos[k][2] == blocos[k - 1][2]:
                        blocos[k - 1][1] = blocos[k][1]
                        del blocos[k]
                    else:
                        k += 1
            resto = e
            for i, b in enumerate(blocos):
                if i < len(blocos) - 1:
                    q = ponto_em(p, b[1] * passo)[0]
                    _, l = R.divide(resto, q)
                    este, resto = l[0], l[-1]
                else:
                    este = resto
                R.arestas[este]["at"]["nr_linhas"], R.arestas[este]["fonte"]["nr_linhas"] = b[2], "contagem"
        # pedaço curto entre dois nós segue os vizinhos na mesma direção
        g = R.liga()
        for e, r in R.arestas.items():
            if comprimento(R.pts(e)) >= minimo or r["fonte"].get("nr_linhas") == "imagem":
                continue
            viz = [v for v in (self._segue(e, k, g) for k in "ab") if v]
            if len(viz) == 2 or (viz and comprimento(R.pts(viz[0])) >= minimo):
                r["at"]["nr_linhas"] = max((comprimento(R.pts(v)), R.arestas[v]["at"]["nr_linhas"]) for v in viz)[1]
        for r in R.arestas.values():
            cont[r["at"]["nr_linhas"]] += 1
        return {{1: "simples", 2: "dupla", 3: "múltipla"}[k]: n for k, n in sorted(cont.items())}

    def janelas(self, lado=None):
        """Quadros que cobrem a área inteira; o agente precisa olhar todos."""
        lado = lado or self.est.get("lado", 0.02 * self.escala)
        if lado != self.est.get("lado", lado):
            self.est["vistas"] = {}  # os códigos mudam de lugar com o tamanho do quadro
        b = self._area().boundingBox()
        nx, ny = max(1, math.ceil(b.width() / lado)), max(1, math.ceil(b.height() / lado))
        area = self._area()
        out = []
        for j in range(ny):
            for i in range(nx):
                x0, y1 = b.xMinimum() + i * lado, b.yMaximum() - j * lado
                if area.intersects(QgsGeometry.fromRect(QgsRectangle(x0, y1 - lado, x0 + lado, y1))):
                    out.append((f"{chr(65 + j) if j < 26 else 'Z' + str(j)}{i + 1}", x0 + lado / 2, y1 - lado / 2))
        por = [n for n, _, _ in out if n not in self.est["vistas"]]
        self.est["lado"] = lado
        return dict(total=len(out), por_ver=len(por), proximas=por[:12], lado_m=lado, centros={n: (round(x, 1), round(y, 1)) for n, x, y in out})

    def _quadros(self, im, x, y, lado, px):
        """Monta a vista com os quadros de uma camada XYZ , baixados aqui mesmo.

        O desenho do QGIS chamado por fora da tela deixa quadros em branco quando a rede engasga. Devolve None
        quando a camada não é XYZ ou falta quadro; aí o QGIS desenha.
        """
        q = dict(urllib.parse.parse_qsl(im.source()))
        if q.get("type") != "xyz" or "{x}" not in q.get("url", ""):
            return None
        t = self._tr(self.est["crs"], "EPSG:3857")
        cantos = [t.transform(QgsPointXY(x + i * lado / 2, y + j * lado / 2)) for i, j in ((-1, -1), (1, -1), (-1, 1), (1, 1))]
        x0, x1 = min(c.x() for c in cantos), max(c.x() for c in cantos)
        y0, y1 = min(c.y() for c in cantos), max(c.y() for c in cantos)
        mundo = 20037508.342789244
        z = max(int(q.get("zmin", 0)), min(int(q.get("zmax", 19)), math.ceil(math.log2(2 * mundo / 256 / ((x1 - x0) / px)) - 0.3)))
        d = 2 * mundo / 2 ** z
        lista = [(i, j) for i in range(int((x0 + mundo) // d), int((x1 + mundo) // d) + 1)
                 for j in range(int((mundo - y1) // d), int((mundo - y0) // d) + 1)]
        if len(lista) > 400:
            return None
        url = q["url"]
        urls = [url.replace("{x}", str(i)).replace("{y}", str(j)).replace("{-y}", str(2 ** z - 1 - j)).replace("{z}", str(z)) for i, j in lista]
        with concurrent.futures.ThreadPoolExecutor(8) as ex:
            dados = list(ex.map(_baixa_quadro, urls))
        if any(b is None for b in dados):
            return None
        volta = self._tr("EPSG:3857", self.est["crs"])

        def tela(a, b):
            c = volta.transform(QgsPointXY(a, b))
            return QPointF((c.x() - x + lado / 2) * px / lado, (y + lado / 2 - c.y()) * px / lado)
        tot = QImage(px, px, QImage.Format.Format_RGB32)
        tot.fill(QColor("white"))
        P = QPainter(tot)
        P.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        for (i, j), b in zip(lista, dados):
            g = QImage.fromData(b)
            if g.isNull():
                P.end()
                return None
            o, a, c = tela(i * d - mundo, mundo - j * d), tela((i + 1) * d - mundo, mundo - j * d), tela(i * d - mundo, mundo - (j + 1) * d)
            w, h = g.width(), g.height()
            P.setTransform(QTransform((a.x() - o.x()) / w, (a.y() - o.y()) / w, (c.x() - o.x()) / h, (c.y() - o.y()) / h, o.x(), o.y()))
            P.drawImage(QRectF(-0.5, -0.5, w + 1, h + 1), g, QRectF(0, 0, w, h))
        P.end()
        return tot

    def _render(self, x, y, lado, px, camadas):
        if len(camadas) == 1:
            q = self._quadros(camadas[0], x, y, lado, px)
            if q is not None:
                return q
        ms = QgsMapSettings()
        ms.setDestinationCrs(QgsCoordinateReferenceSystem(self.est["crs"]))
        ms.setLayers(camadas)
        ms.setOutputSize(QSize(px, px))
        ms.setExtent(QgsRectangle(x - lado / 2, y - lado / 2, x + lado / 2, y + lado / 2))
        ms.setBackgroundColor(QColor("white"))
        ms.setTransformContext(QgsProject.instance().transformContext())
        for tentativa in range(2):
            job = QgsMapRendererParallelJob(ms)
            job.start()
            job.waitForFinished()
            q = job.renderedImage().convertToFormat(QImage.Format.Format_RGB32)
            t = np.frombuffer(q.constBits().asstring(q.sizeInBytes()), dtype=np.uint32)[::7] & 0xFFFFFF
            branco = float((t == 0xFFFFFF).mean())
            if branco < 0.02:  # quadro da imagem que não chegou pela rede fica branco: tenta de novo
                break
            time.sleep(0.4 * (tentativa + 1))
        else:
            self.imagem_incompleta = True
        return q

    def _pintor(self, im, realce):
        """Desenhador da imagem para as faixas; realce clareia o que está na sombra."""
        return (lambda *q: O.realca(self._render(*q, [im]))) if realce else (lambda *q: self._render(*q, [im]))

    @staticmethod
    def _cor(r):
        """Rosa: tráfego interrompido ou abandonada; azul: dupla ou múltipla; amarelo: simples."""
        a = r["at"]
        return "#ff2fd0" if a.get("situacao_fisica") != 3 else "#00e5ff" if a.get("nr_linhas") in (2, 3) else "#ffe600"

    def ver(self, janela=None, centro=None, lado=None, vetor=True, ids=True, px=1200, limpa_ao_lado=False, absorvidas=False, arquivo=None, realce=False, dnit=True, consulta=False):
        """Desenha a imagem com a rede por cima e devolve o PNG para o agente OLHAR.

        janela: código de janelas(); ou centro=(x, y) em UTM e lado em metros; sem nada, a área inteira. As réguas trazem pixels de 100 em 100; use os
        pixels nas outras funções junto com o nome da vista. Vermelho tracejado: linha que a fonte dá como planejada, em obra
        ou removida, que NÃO está na rede. Laranja tracejado: traçado grosseiro do DNIT, só indica que há linha por perto. consulta=True:
        roxo pontilhado, a consulta ao OpenStreetMap, para saber onde olhar; nunca copie, desenhe sobre os trilhos. absorvidas=True mostra em branco as linhas contadas em nr_linhas.
        limpa_ao_lado põe a imagem sem vetor à esquerda.
        """
        lado = lado or self.est.get("lado", 0.02 * self.escala)
        if janela:
            j = self.janelas(self.est.get("lado", 0.02 * self.escala))["centros"]
            if janela not in j:
                return dict(erro=f"Janela {janela} não existe.")
            centro = j[janela]
            self._abriu(janela)
        elif not centro:  # a área inteira, para ter a visão geral
            b = self._area().boundingBox()
            centro, lado, janela = (b.center().x(), b.center().y()), max(b.width(), b.height()) * 1.04, "area"
        base = self._pintor(self._camada(self.est["imagem"]), realce)(centro[0], centro[1], lado, px)
        nome = arquivo or ("vista_" + (janela or f"{centro[0]:.0f}_{centro[1]:.0f}_{lado:.0f}"))
        esc, meia = px / lado, lado / 2

        def tela(p):
            return QPointF((p[0] - centro[0] + meia) * esc, (centro[1] + meia - p[1]) * esc)

        def toca(p):
            return max(q[0] for q in p) >= centro[0] - meia and min(q[0] for q in p) <= centro[0] + meia and \
                max(q[1] for q in p) >= centro[1] - meia and min(q[1] for q in p) <= centro[1] + meia
        tot = QImage(px * (2 if limpa_ao_lado else 1), px, QImage.Format.Format_RGB32)
        tot.fill(QColor("black"))
        P = QPainter(tot)
        P.setRenderHint(QPainter.RenderHint.Antialiasing)
        if limpa_ao_lado:
            P.drawImage(0, 0, base)
            P.translate(px, 0)
            P.setClipRect(QRectF(0, 0, px, px))
        P.drawImage(0, 0, base)
        dentro, papel = [], []
        if vetor:
            for x in self.est["absorvidas"] if absorvidas else []:
                P.setPen(QPen(QColor("white"), 1))
                P.drawPolyline(QPolygonF([tela(q) for q in x["pts"]]))
            if dnit and self.est["dnit"] and QgsProject.instance().mapLayer(self.est["dnit"]):
                P.setPen(QPen(QColor("#ff9020"), 1, Qt.PenStyle.DashLine))
                for q, _ in self._linhas_dnit()[0]:
                    P.drawPolyline(QPolygonF([tela(k) for k in q]))
            for q, _, cond, _ in self._linhas_consulta() if consulta else []:
                if cond == "usar" and toca(q):
                    P.setPen(QPen(QColor("#c070ff"), 2, Qt.PenStyle.DotLine))
                    P.drawPolyline(QPolygonF([tela(k) for k in q]))
            for x in self.est["planejadas"]:
                if toca(x["pts"]):
                    P.setPen(QPen(QColor("#ff2020"), 2, Qt.PenStyle.DashLine))
                    P.drawPolyline(QPolygonF([tela(q) for q in x["pts"]]))
                    papel.append(f'{x["condicao"]}: {x["nome"] or "sem nome"}')
            visiveis = [(e, self.rede.pts(e)) for e in self.rede.arestas if toca(self.rede.pts(e))]
            for e, p in visiveis:
                P.setPen(QPen(QColor(self._cor(self.rede.arestas[e])), 2))
                P.drawPolyline(QPolygonF([tela(q) for q in p]))
            P.setPen(QPen(QColor("#ff0000"), 1))
            for q in self.rede.nos.values():
                if abs(q[0] - centro[0]) <= meia and abs(q[1] - centro[1]) <= meia:
                    P.drawEllipse(tela(q), 3, 3)
            P.setFont(QFont("Arial", 11, QFont.Weight.Bold))
            for e, p in visiveis:
                am = [ponto_em(p, comprimento(p) * k / 40)[0] for k in range(41)]
                am = [q for q in am if abs(q[0] - centro[0]) < meia * .96 and abs(q[1] - centro[1]) < meia * .96]
                if not am:
                    continue
                dentro.append(e)
                if ids:  # a etiqueta fica ao lado, para não esconder os trilhos
                    t = tela(am[len(am) // 2]) + QPointF(22, -14)
                    w = 9 * len(str(e)) + 6
                    P.fillRect(QRectF(t.x() - w / 2, t.y() - 9, w, 18), QColor(0, 0, 0, 170))
                    P.setPen(QColor("white"))
                    P.drawText(QRectF(t.x() - w / 2, t.y() - 9, w, 18), int(Qt.AlignmentFlag.AlignCenter), str(e))
        P.setFont(QFont("Arial", 8))
        for k in range(100, px, 100):
            for a, b, r in ((QPointF(k, 0), QPointF(k, 10), QRectF(k - 20, 10, 40, 14)), (QPointF(0, k), QPointF(10, k), QRectF(12, k - 7, 32, 14))):
                P.setPen(QPen(QColor("white"), 2))
                P.drawLine(a, b)
                P.fillRect(r, QColor(0, 0, 0, 130))
                P.drawText(r, int(Qt.AlignmentFlag.AlignCenter), str(k))
        P.end()
        png = self._arq(nome + ".png")
        tot.save(png)
        self.est.setdefault("vista", {})[nome] = [centro[0], centro[1], lado, px]
        with open(self._arq("estado.json"), "w", encoding="utf-8") as f:
            json.dump(self.est, f, ensure_ascii=False, indent=1)
        linhas = {}
        for e in dentro:
            r = self.rede.arestas[e]
            a = r["at"]
            linhas[e] = [a.get("nome"), f't{a["tipo"]} nl{a["nr_linhas"]} bit{a["bitola"]} sit{a["situacao_fisica"]} ev{a["tipo_elemento_viario"]}',
                         round(comprimento(self.rede.pts(e))), "" if r.get("existe") else "SEM PROVA NA IMAGEM"]
        return dict(png=png, vista=nome, metros_por_pixel=round(lado / px, 3), vias=linhas, nao_construidas=papel)

    def ver_trilhos(self, ids=None, pagina=1, lado=50.0, colunas=4, linhas=3, px=420):
        """Painel ampliado e sem vetor, um quadro a cada 250 m de linha, para provar que os trilhos existem e contar as linhas.

        O nome do quadro é "id@metros". Olhe: dois riscos paralelos com lastro cinza ou marrom, pátio, mato por cima, ponte.
        """
        qs = []
        for e in ids or list(self.rede.arestas):
            p = self.rede.pts(e)
            L = comprimento(p)
            n = max(1, round(L / 250))
            qs += [(e, L * (k + .5) / n) for k in range(n)]
        area = self._area()
        qs = [(e, s) for e, s in qs if area.contains(QgsGeometry.fromPointXY(QgsPointXY(*ponto_em(self.rede.pts(e), s)[0])))]
        k = colunas * linhas
        lote = qs[(pagina - 1) * k: pagina * k]
        if not lote:
            return dict(quadros=[], paginas=math.ceil(len(qs) / k))
        im = self._camada(self.est["imagem"])
        tot = QImage(px * colunas, px * max(1, math.ceil(len(lote) / colunas)), QImage.Format.Format_RGB32)
        tot.fill(QColor("black"))
        P = QPainter(tot)
        P.setFont(QFont("Arial", 10, QFont.Weight.Bold))
        for i, (e, s) in enumerate(lote):
            ox, oy = (i % colunas) * px, (i // colunas) * px
            c = ponto_em(self.rede.pts(e), s)[0]
            P.drawImage(ox, oy, self._render(c[0], c[1], lado, px, [im]))
            a = self.rede.arestas[e]["at"]
            P.fillRect(QRectF(ox, oy, px, 18), QColor(0, 0, 0))
            P.setPen(QColor("#ffe600"))
            P.drawText(QRectF(ox + 3, oy, px - 3, 18), int(Qt.AlignmentFlag.AlignVCenter), f"{e}@{s:.0f} m  nl{a['nr_linhas']} sit{a['situacao_fisica']} ev{a['tipo_elemento_viario']}")
            P.setPen(QPen(QColor("#ff0000"), 1))
            P.drawEllipse(QPointF(ox + px / 2, oy + px / 2), 5, 5)
            P.setPen(QPen(QColor("black"), 3))
            P.drawRect(QRectF(ox, oy, px, px))
        P.end()
        png = self._arq(f"trilhos_{pagina}.png")
        tot.save(png)
        return dict(png=png, quadros=[f"{e}@{s:.0f}" for e, s in lote], paginas=math.ceil(len(qs) / k), metros_por_pixel=round(lado / px, 3))

    def ver_faixa(self, ids=None, pagina=1, meia=12.0, metros=150.0, px_por_m=8, linhas=6, realce=False):
        """Imagem esticada ao longo da linha: o eixo desenhado é sempre o meio da faixa (pontos amarelos).

        Se a linha está certa, os trilhos correm no meio. Cada fileira cobre 150 m (24 m de largura); os números em cima são os metros desde o
        começo da linha. Para corrigir, leia no PNG o pixel (x, y) dos trilhos e use puxar(). Em desvio e pátio, confira se o
        eixo está em cima de uma linha de verdade. Linha muito fora do lugar: meia=24, metros=300, px_por_m=4.
        """
        qs = []
        ids = [ids] if isinstance(ids, int) else ids
        if ids and any(e not in self.rede.arestas for e in ids):
            return dict(erro=f"Estas linhas não existem: {[e for e in ids if e not in self.rede.arestas]}.")
        for e in ids or list(self.rede.arestas):
            L = comprimento(self.rede.pts(e))
            qs += [(e, s0, min(L, s0 + metros)) for s0 in np.arange(0, L - 1, metros).tolist()]
        lote = qs[(pagina - 1) * linhas: pagina * linhas]
        paginas = math.ceil(len(qs) / linhas)
        if not lote:
            return dict(erro="Página vazia.", paginas=paginas)
        W, H, topo = int(metros * px_por_m), int(2 * meia * px_por_m), 18
        im = self._camada(self.est["imagem"])
        tot = QImage(W, (H + topo) * len(lote), QImage.Format.Format_RGB32)
        tot.fill(QColor("black"))
        P = QPainter(tot)
        P.setFont(QFont("Arial", 9, QFont.Weight.Bold))
        guarda = []
        for i, (e, s0, s1) in enumerate(lote):
            pts, y0 = self.rede.pts(e), i * (H + topo)
            P.drawImage(0, y0 + topo, O.estica(self._pintor(im, realce), ponto_em, pts, s0, s1, meia, px_por_m))
            P.setPen(QColor("#ffe600"))
            for m in range(0, int(s1 - s0) + 1, 10):
                P.drawPoint(QPointF(m * px_por_m, y0 + topo + H / 2))
            for m in range(0, int(s1 - s0) + 1, 50):
                P.drawText(QPointF(m * px_por_m + 2, y0 + 13), f"{e}@{s0 + m:.0f}" if m == 0 else f"{s0 + m:.0f}")
                P.drawLine(m * px_por_m, y0 + 14, m * px_por_m, y0 + topo)
            guarda.append([e, s0, s1, y0 + topo, H, px_por_m, meia])
        P.end()
        nome = f"faixa_{pagina}"
        png = self._arq(nome + ".png")
        tot.save(png)
        self.est.setdefault("faixas", {})[nome] = dict(l=guarda, marca={str(e): self._marca(e) for e, _, _ in lote})
        with open(self._arq("estado.json"), "w", encoding="utf-8") as f:
            json.dump(self.est, f, ensure_ascii=False, indent=1)
        return dict(png=png, faixa=nome, paginas=paginas, fileiras=[f"{e}: {a:.0f} a {b:.0f} m" for e, a, b in lote])

    def _marca(self, e):
        return zlib.crc32(repr([(round(x, 1), round(y, 1)) for x, y in self.rede.pts(e)]).encode())

    def puxar(self, faixa, pontos=None, raio=60.0):
        """Leva a linha para cima dos trilhos: pontos = [(x, y), ...] lidos no PNG de ver_faixa(), quantos precisar em cada fileira.

        Entre dois pontos o deslocamento varia aos poucos; antes do primeiro e depois do último ele se mantém. As linhas que
        chegam nos nós movidos acompanham, voltando ao lugar em raio metros. Marque também um ponto onde a linha já está certa.
        Linha que ocupa mais de uma página: puxar({"faixa_1": [...], "faixa_2": [...]}) corrige tudo de uma vez.
        """
        por, mudou = collections.defaultdict(list), set()
        for nome, l in (faixa if isinstance(faixa, dict) else {faixa: pontos}).items():
            f = self.est.get("faixas", {}).get(nome)
            if not f:
                return dict(erro=f"A faixa {nome} não existe: desenhe com ver_faixa().")
            for x, y in l:
                for e, s0, s1, y0, H, esc, meia in f["l"]:
                    if y0 <= y <= y0 + H and s0 + x / esc <= s1 + 1:
                        por[e].append((s0 + x / esc, (y - y0) / esc - meia))
                        if e not in self.rede.arestas or self._marca(e) != f["marca"][str(e)]:
                            mudou.add(e)
                        break
                else:
                    return dict(erro=f"O ponto ({x}, {y}) não cai em nenhuma fileira de {nome}.")
        if mudou:
            return dict(erro=f"Linhas que mudaram depois que a faixa foi desenhada: {sorted(mudou)}. Desenhe de novo com ver_faixa().")
        antes = dict(self.rede.nos)
        feitos, novas, nos = {}, {}, collections.defaultdict(list)
        for e, l in por.items():
            l.sort()
            m = novas[e] = self._desloca(e, [a for a, _ in l], [b for _, b in l])
            nos[self.rede.arestas[e]["a"]].append(m[0])
            nos[self.rede.arestas[e]["b"]].append(m[-1])
            feitos[e] = round(max(abs(b) for _, b in l), 1)
        for n, l in nos.items():  # nó comum a duas linhas puxadas: a média, e as duas se acertam nos últimos 30 m
            self.rede.nos[n] = tuple(sum(c) / len(l) for c in zip(*l))
        for e, m in novas.items():
            r, L, s = self.rede.arestas[e], comprimento(m), 0.0
            da, db = (tuple(u - w for u, w in zip(self.rede.nos[r[k]], q)) for k, q in (("a", m[0]), ("b", m[-1])))
            q = []
            for i, z in enumerate(m):
                s += math.dist(z, m[i - 1]) if i else 0
                ta, tb = max(0, 1 - s / min(30, L)), max(0, 1 - (L - s) / min(30, L))
                q.append((z[0] + ta * da[0] + tb * db[0], z[1] + ta * da[1] + tb * db[1]))
            r["meio"], r["visto"] = simplifica(self._curva(q), 0.2)[1:-1], False
        for no, p in antes.items():  # quem chega num nó movido acompanha
            q = self.rede.nos[no]
            if math.dist(p, q) < 0.01:
                continue
            for i, k in self.rede.liga()[no]:
                if i in por:
                    continue
                r = self.rede.arestas[i]
                pts = [p if (n == 0 and k == "a") or (n == len(r["meio"]) + 1 and k == "b") else z for n, z in enumerate(self.rede.pts(i))]
                L = comprimento(pts)
                m = []
                for s in self._estacas(pts):
                    d = s if k == "a" else L - s
                    t = max(0.0, 1 - d / min(raio, L))
                    t = t * t * (3 - 2 * t)
                    z = ponto_em(pts, s)[0]
                    m.append((z[0] + t * (q[0] - p[0]), z[1] + t * (q[1] - p[1])))
                r["meio"], r["visto"] = simplifica(self._curva(m), 0.2)[1:-1], False
        self._guardar("puxar", linhas=feitos)
        return dict(deslocamento_maximo_m=feitos, aviso="Desenhe de novo com ver_faixa() e confira.")

    @staticmethod
    def _estacas(pts, passo=10.0):
        """Posições dos vértices e, entre eles, de passo em passo."""
        out, s = [0.0], 0.0
        for a, b in zip(pts, pts[1:]):
            d = math.dist(a, b)
            n = max(1, math.ceil(d / passo))
            out += [s + d * k / n for k in range(1, n + 1)]
            s += d
        return out

    def _desloca(self, e, s, d):
        """Pontos da linha levada para o lado, d metros à direita do sentido do desenho na posição s, com transição suave."""
        pts = self.rede.pts(e)
        m, L = [], comprimento(pts)
        for z in self._estacas(pts):
            i = int(np.searchsorted(s, z))
            if i in (0, len(s)):
                v = d[0] if i == 0 else d[-1]
            else:
                t = (z - s[i - 1]) / max(1e-9, s[i] - s[i - 1])
                v = d[i - 1] + (d[i] - d[i - 1]) * t * t * (3 - 2 * t)
            p, a, b = ponto_em(pts, z)[0], ponto_em(pts, max(0, z - 4))[0], ponto_em(pts, min(L, z + 4))[0]
            h = max(1e-9, math.dist(a, b))
            m.append((p[0] + v * (b[1] - a[1]) / h, p[1] - v * (b[0] - a[0]) / h))
        return m

    @staticmethod
    def _volta(p):
        """Índice do primeiro ponto a partir do qual a linha dá mais de 80° de volta: trem não faz isso, é clique fora de ordem."""
        for i in range(1, len(p) - 1):
            a, b = (math.atan2(p[k + 1][1] - p[k][1], p[k + 1][0] - p[k][0]) for k in (i - 1, i))
            if abs(math.remainder(b - a, 2 * math.pi)) > math.radians(80):
                return i + 1
        return None

    @staticmethod
    def _por_pontos(pts, passo=8.0):
        """Curva suave que passa por todos os pontos dados (Catmull-Rom centrípeta), com vértices simplificados a 10 cm."""
        q = [p for i, p in enumerate(pts) if i == 0 or math.dist(p, pts[i - 1]) > 0.05]
        if len(q) < 3:
            return q
        e = [tuple(2 * a - b for a, b in zip(q[0], q[1]))] + q + [tuple(2 * a - b for a, b in zip(q[-1], q[-2]))]
        out = [q[0]]
        for i in range(1, len(e) - 2):
            t = [0.0]
            for a, b in zip(e[i - 1: i + 2], e[i: i + 3]):
                t.append(t[-1] + max(1e-6, math.dist(a, b)) ** 0.5)
            z = [np.array(k, float) for k in e[i - 1: i + 3]]
            n = max(1, math.ceil(math.dist(e[i], e[i + 1]) / passo))
            for k in range(1, n + 1):
                u = t[1] + (t[2] - t[1]) * k / n
                a = [(t[m + 1] - u) / (t[m + 1] - t[m]) * z[m] + (u - t[m]) / (t[m + 1] - t[m]) * z[m + 1] for m in range(3)]
                b = [(t[m + 2] - u) / (t[m + 2] - t[m]) * a[m] + (u - t[m]) / (t[m + 2] - t[m]) * a[m + 1] for m in range(2)]
                out.append(tuple(((t[2] - u) / (t[2] - t[1]) * b[0] + (u - t[1]) / (t[2] - t[1]) * b[1]).tolist()))
        return simplifica(out, 0.1)

    @staticmethod
    def _curva(pts, sigma=12.0, passo=4.0):
        """Tira as quebras entre vértices, sem mexer nas pontas. Numa curva de 300 m de raio o traçado anda uns 25 cm."""
        L = comprimento(pts)
        n = max(2, round(L / passo))
        if L < 3 * passo:
            return list(pts)
        a = np.array([ponto_em(pts, L * k / n)[0] for k in range(n + 1)])
        w = min(n, int(3 * sigma / passo))
        g = np.exp(-0.5 * (np.arange(-w, w + 1) * L / n / sigma) ** 2)
        g /= g.sum()
        b = np.concatenate([2 * a[0] - a[w:0:-1], a, 2 * a[-1] - a[-2:-w - 2:-1]])
        return [tuple(q) for q in np.stack([np.convolve(b[:, j], g, "valid") for j in (0, 1)], 1).tolist()]

    def suavizar(self, ids):
        """Troca as quebras da linha por curva (média ao longo dela, janela de uns 40 m). Confira depois com ver_faixa()."""
        for e in [ids] if isinstance(ids, int) else ids:
            p = self._curva(self.rede.pts(e))
            self.rede.arestas[e]["meio"] = simplifica(p, 0.2)[1:-1]
        self._guardar("suavizar", ids=ids)
        return dict(ids=ids)

    def suavizar_emendas(self, graus=6.0):
        """Tira a quebra onde dois trechos se emendam (ponta de viaduto e de túnel, por exemplo), curvando uns 40 m de cada lado."""
        feitas = {}
        for n, l in self.rede.liga().items():
            if len(l) != 2 or l[0][0] == l[1][0]:
                continue
            (a, ka), (b, kb) = l
            p = self.rede.pts(a) if ka == "b" else self.rede.pts(a)[::-1]
            q = self.rede.pts(b) if kb == "a" else self.rede.pts(b)[::-1]
            La, Lb = comprimento(p), comprimento(q)
            u, w = ponto_em(p, max(0, La - 15))[0], ponto_em(q, min(15, Lb))[0]
            d = math.atan2(w[1] - q[0][1], w[0] - q[0][0]) - math.atan2(q[0][1] - u[1], q[0][0] - u[0])
            d = abs(math.degrees(math.atan2(math.sin(d), math.cos(d))))
            if d < graus:
                continue
            m = self._curva(p + q[1:])
            z = projeta(q[0], m)
            m1, m2 = recorta(m, 0, z[1]), recorta(m, z[1], comprimento(m))
            ra, rb = self.rede.arestas[a], self.rede.arestas[b]
            self.rede.nos[n] = m2[0]
            m1, m2 = simplifica(m1, 0.2)[1:-1], simplifica(m2, 0.2)[1:-1]
            ra["meio"], rb["meio"] = (m1 if ka == "b" else m1[::-1]), (m2 if kb == "a" else m2[::-1])
            feitas[n] = dict(vias=[a, b], quebra_graus=round(d), moveu_m=round(z[0], 1))
        self._guardar("suavizar_emendas", nos=feitas)
        return dict(emendas=feitas)

    def ver_nos(self, janela=None, nos=None, pagina=1, lado=70.0, colunas=4, linhas=4, px=330):
        """Painel com um quadro por nó (cruzamento, mudança de direção ou ponta), para conferir a posição.

        É o jeito mais preciso e barato de ajustar: olhe cada quadro e diga em mover_nos() em que pixel
        DO QUADRO está o centro do cruzamento. O círculo vermelho mostra onde o nó está agora (o meio do quadro).
        """
        g = self.rede.liga()
        if nos is None:
            nos = [n for n, l in g.items() if len(l) != 2]
            if janela:
                L = self.est.get("lado", 0.02 * self.escala)
                c = self.janelas(L)["centros"][janela]
                nos = [n for n in nos if abs(self.rede.nos[n][0] - c[0]) <= L / 2 and abs(self.rede.nos[n][1] - c[1]) <= L / 2]
            nos.sort(key=lambda n: (-round(self.rede.nos[n][1] / 60), self.rede.nos[n][0]))
        k = colunas * linhas
        lote = nos[(pagina - 1) * k: pagina * k]
        im = self._camada(self.est["imagem"])
        alto = px * math.ceil(len(lote) / colunas)
        tot = QImage(px * colunas, max(alto, px), QImage.Format.Format_RGB32)
        tot.fill(QColor("black"))
        P = QPainter(tot)
        P.setRenderHint(QPainter.RenderHint.Antialiasing)
        esc = px / lado
        for i, n in enumerate(lote):
            ox, oy = (i % colunas) * px, (i // colunas) * px
            c = self.rede.nos[n]
            P.save()
            P.translate(ox, oy)
            P.setClipRect(QRectF(0, 0, px - 3, px - 3))
            P.drawImage(0, 0, self._render(c[0], c[1], lado, px, [im]))
            for e, r in self.rede.arestas.items():
                p = self.rede.pts(e)
                if min(math.dist(q, c) for q in p) > 3 * lado and projeta(c, p)[0] > lado:
                    continue
                P.setPen(QPen(QColor(self._cor(r)), 1.5))
                P.drawPolyline(QPolygonF([QPointF((q[0] - c[0]) * esc + px / 2, px / 2 - (q[1] - c[1]) * esc) for q in p]))
            P.setPen(QPen(QColor("red"), 2))
            P.drawEllipse(QPointF(px / 2, px / 2), 4, 4)
            P.setFont(QFont("Arial", 11, QFont.Weight.Bold))
            P.fillRect(QRectF(0, 0, 62, 20), QColor(0, 0, 0, 190))
            P.setPen(QColor("white"))
            P.drawText(QRectF(0, 0, 62, 20), int(Qt.AlignmentFlag.AlignCenter), f"nó {n}")
            P.setFont(QFont("Arial", 7))
            for m in range(50, px, 50):
                P.drawLine(m, px - 9, m, px - 3)
                P.drawLine(px - 9, m, px - 3, m)
                P.drawText(QRectF(m - 14, px - 21, 28, 12), int(Qt.AlignmentFlag.AlignCenter), str(m))
                P.drawText(QRectF(px - 32, m - 6, 22, 12), int(Qt.AlignmentFlag.AlignCenter), str(m))
            P.restore()
        P.end()
        png = self._arq(f"nos_{janela or 'lista'}_{pagina}.png")
        tot.save(png)
        self.est["painel"] = dict(lado=lado, px=px, nos={str(n): self.rede.nos[n] for n in lote})
        with open(self._arq("estado.json"), "w", encoding="utf-8") as f:
            json.dump(self.est, f, ensure_ascii=False, indent=1)
        return dict(png=png, nos=lote, paginas=math.ceil(len(nos) / k), metros_por_pixel=round(lado / px, 3))

    def mover_nos(self, destinos):
        """Move nós para o pixel do quadro de ver_nos(): {no: [px, py]}. Só vale para o último painel desenhado."""
        q = self.est.get("painel") or {}
        alvo = {}
        for n, p in destinos.items():
            c = q.get("nos", {}).get(str(n))
            if not c or int(n) not in self.rede.nos:
                return dict(erro=f"O nó {n} não está no último painel; chame ver_nos() de novo.")
            alvo[int(n)] = (c[0] + (p[0] - q["px"] / 2) * q["lado"] / q["px"], c[1] - (p[1] - q["px"] / 2) * q["lado"] / q["px"])
        d = [math.dist(self.rede.nos[n], a) for n, a in alvo.items()]
        self.rede.move_nos(alvo)
        self._guardar("mover_nos", nos=len(alvo), mediana_m=round(float(np.median(d)), 2) if d else 0, maximo_m=round(max(d), 2) if d else 0)
        return dict(nos=len(alvo), mediana_m=round(float(np.median(d)), 2) if d else 0, maximo_m=round(max(d), 2) if d else 0)

    def _coord(self, p, vista):
        """Pixel da vista -> UTM. (x, y, "vista") traz a vista no próprio ponto. Sem vista, p já é UTM."""
        vista = p[2] if len(p) > 2 else vista
        if not vista:
            return (float(p[0]), float(p[1]))
        x, y, lado, px = self.est["vista"][vista]
        return (x - lado / 2 + p[0] * lado / px, y + lado / 2 - p[1] * lado / px)

    def varrer(self, pagina=1, lado=None, colunas=3, linhas=2, px=640):
        """Folha com as janelas ainda por ver, para procurar ferrovia que as fontes não têm.

        Olhe cada quadro atrás de faixa estreita e regular com lastro, curva aberta, corte ou aterro, pátio, ponte estreita. Na
        dúvida, amplie com ver(centro=..., lado=150). Depois registre com marcar_vista(). Os quadros têm a rede em traço fino.
        """
        j, lado = self.janelas(lado)["centros"], self.est["lado"]
        por = [n for n in j if n not in self.est["vistas"]]
        k = colunas * linhas
        lote = por[(pagina - 1) * k: pagina * k]
        if not lote:
            return dict(janelas=[], paginas=math.ceil(len(por) / k))
        tot = QImage(px * colunas, px * math.ceil(len(lote) / colunas), QImage.Format.Format_RGB32)
        tot.fill(QColor("black"))
        P = QPainter(tot)
        P.setFont(QFont("Arial", 12, QFont.Weight.Bold))
        im = self._camada(self.est["imagem"])
        moldura = [(q.x(), q.y()) for q in self._area().asPolygon()[0]]
        for i, n in enumerate(lote):
            ox, oy, (cx, cy) = (i % colunas) * px, (i // colunas) * px, j[n]
            P.setClipRect(QRectF(ox, oy, px - 2, px - 2))
            P.drawImage(ox, oy, self._render(cx, cy, lado, px, [im]))

            def tela(q):
                return QPointF(ox + (q[0] - cx + lado / 2) * px / lado, oy + (cy + lado / 2 - q[1]) * px / lado)
            for cor, traco, l in (("#ffe600", Qt.PenStyle.SolidLine, [self.rede.pts(e) for e in self.rede.arestas]),
                                  ("#ff2020", Qt.PenStyle.DashLine, [x["pts"] for x in self.est["planejadas"]])):
                P.setPen(QPen(QColor(cor), 1, traco))
                for q in l:
                    P.drawPolyline(QPolygonF([tela(z) for z in q]))
            P.setPen(QPen(QColor("#00e5ff"), 1, Qt.PenStyle.DotLine))
            P.drawPolyline(QPolygonF([tela(z) for z in moldura]))
            P.fillRect(QRectF(ox, oy, 46, 22), QColor(0, 0, 0))
            P.setPen(QColor("#ffe600"))
            P.drawText(QRectF(ox, oy, 46, 22), int(Qt.AlignmentFlag.AlignCenter), n)
        P.end()
        png = self._arq(f"varredura_{pagina}.png")
        tot.save(png)
        return dict(png=png, janelas=lote, centros={n: j[n] for n in lote}, lado_m=lado, paginas=math.ceil(len(por) / k))

    def marcar_vista(self, janelas, observacao=""):
        """Registra que o agente olhou a janela com os vetores já ajustados e aprovou."""
        for j in [janelas] if isinstance(janelas, str) else janelas:
            self.est["vistas"][j] = observacao or "conferida"
        self._guardar()
        return self.janelas(self.est.get("lado", 0.02 * self.escala)) | dict(centros=None)

    def _perfis(self, ids=None, alcance=10.0, mpp=0.2):
        """Mede, na imagem, onde o lastro da linha está em relação à linha (perfil transversal).

        Processamento de imagem simples (médias ao longo da via), sem aprendizado de máquina.
        """
        im = self._camada(self.est["imagem"])
        ids = [e for e in (ids or self.rede.arestas) if e in self.rede.arestas]
        trechos = []
        for e in ids:
            p = self.rede.pts(e)
            L = comprimento(p)
            n = max(1, int(L // 60))
            for k in range(n):
                s0, s1 = L * k / n + min(12, L * 0.15), L * (k + 1) / n - min(12, L * 0.15)
                if s1 - s0 >= 20:
                    trechos.append((e, recorta(p, s0, s1)))
        if not trechos:
            return []
        T = 280.0
        blocos = collections.defaultdict(list)
        for e, t in trechos:
            c = ponto_em(t, comprimento(t) / 2)[0]
            blocos[(int(c[0] // T), int(c[1] // T))].append((e, t, c))
        out = []
        folga = 60.0
        px = int((T + 2 * folga) / mpp)
        for (bx, by), l in blocos.items():
            cx, cy = (bx + .5) * T, (by + .5) * T
            q = self._render(cx, cy, T + 2 * folga, px, [im])
            b = q.constBits()
            b.setsize(q.sizeInBytes())
            img = np.frombuffer(bytes(b), np.uint8).reshape(px, q.bytesPerLine() // 4, 4)[:, :px, :3].astype(np.float32)
            claro = img.mean(2)
            sat = img.max(2) - img.min(2)
            verde = img[:, :, 1] - (img[:, :, 0] + img[:, :, 2]) / 2
            offs = np.arange(-alcance - 10, alcance + 10.01, 0.5)
            for e, t, c in l:
                L = comprimento(t)
                m = max(8, int(L / 1.5))
                am = [ponto_em(t, L * k / (m - 1)) for k in range(m)]
                P0 = np.array([a[0] for a in am])
                an = np.array([a[1] for a in am])
                nx, ny = -np.sin(an), np.cos(an)
                X = P0[:, 0:1] + nx[:, None] * offs
                Y = P0[:, 1:2] + ny[:, None] * offs
                u = np.round((X - cx) / mpp + px / 2).astype(int)
                v = np.round((cy - Y) / mpp + px / 2).astype(int)
                if u.min() < 0 or v.min() < 0 or u.max() >= px or v.max() >= px:
                    continue
                C, S, V = claro[v, u], sat[v, u], verde[v, u]
                # lastro: pouca cor, pouca variação ao longo da linha; margem: o contrário
                media = np.median(C, 0)
                custo = np.median(S, 0) / 25 + np.clip(np.median(V, 0), 0, 40) / 12 + np.percentile(np.abs(C - media), 60, axis=0) / 22
                borda = np.abs(np.gradient(media)) / 12
                larguras = (3, 4, 5, 7)
                melhor = None
                for w in larguras:
                    for o in np.arange(-alcance, alcance + .01, 0.5):
                        d = np.abs(offs - o)
                        dentro, fora = d <= w / 2 - 0.5, (d > w / 2 + 0.5) & (d <= w / 2 + 5)
                        if fora.sum() < 6 or offs[0] > o - w / 2 - 3 or offs[-1] < o + w / 2 + 3:
                            continue
                        b1 = borda[np.abs(offs - (o - w / 2)) <= 1].max()
                        b2 = borda[np.abs(offs - (o + w / 2)) <= 1].max()
                        nota = custo[fora].mean() - custo[dentro].mean() + 0.5 * min(b1, b2) - 0.012 * abs(o)
                        if melhor is None or nota > melhor[0]:
                            melhor = (float(nota), float(o), w)
                if melhor:
                    i = m // 2
                    out.append((e, float(P0[i, 0]), float(P0[i, 1]), float(nx[i]), float(ny[i]), melhor[1], melhor[0], melhor[2]))
        return out

    def medir(self, ids=None):
        """Mede o desvio das linhas em relação à imagem, sem mexer em nada. É auxílio: a palavra final é do olho."""
        m = self._perfis(ids)
        bons = [x for x in m if x[6] >= 0.8]
        if not bons:
            return dict(medidas=0, aviso="A imagem não deixou medir; ajuste por pares de pontos.")
        o = np.array([x[5] for x in bons])
        por = collections.defaultdict(list)
        for x in bons:
            por[x[0]].append(x[5])
        piores = sorted(((round(float(np.median(v)), 1), e) for e, v in por.items()), key=lambda t: -abs(t[0]))[:15]
        # deslocamento comum (as duas direções juntas)
        N = np.array([[x[3], x[4]] for x in bons])
        W = np.ones(len(bons))
        t = np.zeros(2)
        for _ in range(10):
            t = np.linalg.solve((N * W[:, None]).T @ N + 1e-6 * np.eye(2), (N * W[:, None]).T @ o)
            W = 1 / np.maximum(1, np.abs(o - N @ t))
        return dict(medidas=len(bons), de=len(m), desvio_mediano_abs_m=round(float(np.median(np.abs(o))), 2),
                    p90_abs_m=round(float(np.percentile(np.abs(o), 90)), 2),
                    deslocamento_comum_m=dict(leste=round(float(t[0]), 2), norte=round(float(t[1]), 2)),
                    maiores=[dict(id=e, desvio_m=d) for d, e in piores])

    def ajustar_por_pares(self, pares, vista=None, raio=None, ids=None):
        """Leva a rede para cima da imagem com pares (onde a linha está, onde a via está).

        pares: [[[px, py], [px, py]], ...] em pixels da vista, ou UTM sem vista. raio: alcance de cada
        par em metros (None = 400; use um valor menor para correção local). ids limita às vias dadas.
        """
        med = []
        for de, para in pares:
            a, b = self._coord(de, vista), self._coord(para, vista)
            med += [(a[0], a[1], 1, 0, b[0] - a[0], 5.0), (a[0], a[1], 0, 1, b[1] - a[1], 5.0)]
        mx = self.rede.desloca(med, raio or 400.0, 0.01, ids)
        self._guardar("ajustar_por_pares", pares=len(pares), vista=vista, maximo_m=round(mx, 2))
        return dict(pares=len(pares), maior_deslocamento_m=round(mx, 2))

    def ajuste_fino(self, ids=None, raio=120.0, limite=8.0, nota_min=0.8):
        """Ajuste suave guiado pelo perfil transversal da imagem. Conferir com ver() e desfazer() se piorar."""
        antes = self.medir(ids)
        m = [x for x in self._perfis(ids) if x[6] >= nota_min]
        if len(m) < 3:
            return dict(erro="Medidas insuficientes; use ajustar_por_pares.")
        # tira as medidas que destoam das vizinhas de mesma direção
        bons = []
        for x in m:
            viz = [y[5] * np.sign(y[3] * x[3] + y[4] * x[4]) for y in m
                   if math.hypot(y[1] - x[1], y[2] - x[2]) < 2.5 * raio and abs(y[3] * x[3] + y[4] * x[4]) > 0.94]
            if len(viz) >= 3 and abs(x[5] - np.median(viz)) <= 3.0 and abs(x[5]) <= limite:
                bons.append((x[1], x[2], x[3], x[4], x[5], min(2.0, x[6])))
        mx = self.rede.desloca(bons, raio, 0.3, ids)
        self._guardar("ajuste_fino", medidas=len(bons), descartadas=len(m) - len(bons), maximo_m=round(mx, 2))
        depois = self.medir(ids)
        ch = ("desvio_mediano_abs_m", "p90_abs_m", "deslocamento_comum_m")
        return dict(medidas=len(bons), descartadas=len(m) - len(bons), maior_deslocamento_m=round(mx, 2),
                    antes={k: antes.get(k) for k in ch}, depois={k: depois.get(k) for k in ch})

    def redesenhar(self, id, pontos, vista=None):
        """Troca o traçado de uma via (os extremos dela vão junto, com tudo o que chega neles)."""
        p = [self._coord(q, vista) for q in pontos]
        if (volta := self._volta(p)) is not None:
            return dict(erro=f"O ponto {volta} (contando do zero) volta para trás. Tire-o ou ponha os pontos em ordem.")
        p = self._por_pontos(p)
        r = self.rede.arestas[id]
        a, b = self.rede.nos[r["a"]], self.rede.nos[r["b"]]
        if math.dist(p[0], a) + math.dist(p[-1], b) > math.dist(p[-1], a) + math.dist(p[0], b):
            p = p[::-1]
        self.rede.nos[r["a"]], self.rede.nos[r["b"]] = p[0], p[-1]
        r["meio"] = p[1:-1]
        self._guardar("redesenhar", id=id)
        return dict(id=id, comprimento_m=round(comprimento(p), 1))

    def mover_no(self, de, para, vista=None, tol=6.0):
        """Move um nó (cruzamento ou ponta) e todas as vias que chegam nele."""
        a, b = self._coord(de, vista), self._coord(para, vista)
        d, i = min((math.dist(a, q), i) for i, q in self.rede.nos.items())
        if d > tol:
            return dict(erro=f"Nenhum nó a {tol} m do ponto; o mais próximo está a {d:.1f} m.")
        self.rede.move_nos({i: b})
        if not self._area().contains(QgsGeometry.fromPointXY(QgsPointXY(*b))):
            self.est["cortar"] = True
        self._guardar("mover_no", no=i)
        return dict(no=i, deslocamento_m=round(math.dist(a, b), 2), vias=[e for e, r in self.rede.arestas.items() if i in (r["a"], r["b"])])

    def juntar_nos(self, id):
        """Fecha uma via mínima entre dois nós do mesmo cruzamento: os dois viram um só, no meio dela."""
        r = self.rede.arestas[id]
        a, b = r["a"], r["b"]
        if a == b:
            return dict(erro="A via começa e termina no mesmo nó.")
        d = comprimento(self.rede.pts(id))
        if d > 40:
            return dict(erro=f"A via {id} tem {d:.0f} m; isto serve só para sobra de cruzamento (até 40 m).")
        p, q = self.rede.nos[a], self.rede.nos[b]
        self.rede.move_nos({a: ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2), b: ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)})
        del self.rede.arestas[id]
        self.rede.funde_nos(a, b)
        self.rede.limpa_nos()
        self._guardar("juntar_nos", id=id)
        return dict(no=a)

    def nova_via(self, pontos, vista=None, tol=6.0, prova="desenhada sobre os trilhos vistos na imagem", mesmo_planejada=False, **atributos):
        """Desenha uma linha sobre os trilhos que você vê. pontos: pixels da vista, a cada 40 a 100 m, mais juntos na curva.

        Linha que passa por várias vistas: ponha a vista em cada ponto, (x, y, "vista"). A linha passa por todos os pontos, em curva suave. Extremos a até tol metros de outra linha são ligados a ela, com nó.
        Comece e termine um pouco fora da moldura quando a linha a atravessa: o corte é feito no fim. Depois afine com ver_faixa() e puxar().

        Recusa linha que corre sobre traçado planejado: se os trilhos já estão lá, passe mesmo_planejada=True e a prova."""
        p = [self._coord(q, vista) for q in pontos]
        if (volta := self._volta(p)) is not None:
            return dict(erro=f"O ponto {volta} (contando do zero) volta para trás. Tire-o ou ponha os pontos em ordem, sem repetir o pedaço comum a duas vistas.")
        p = self._por_pontos(p)
        plano = self._sobre_plano(p)
        if plano and not mesmo_planejada:
            return dict(erro=f"O traçado acompanha uma linha que a fonte dá como não construída ({plano}). Só desenhe se os trilhos aparecem na imagem.")
        n = []
        for q in (p[0], p[-1]):
            i = self.rede.conecta(q, tol)
            n.append(i if i is not None else self.rede.novo_no(q))
        at = A.padrao(self.modelo, atributos.get("tipo", 7))
        e = self.rede.nova_aresta(n[0], n[1], p[1:-1], at, {k: "padrao" for k in at}, origem="agente", visto=False, existe=prova)
        r = self._atribui(e, atributos, "imagem")
        if r:
            del self.rede.arestas[e]
            return r
        self.est["cortar"] = True
        self._guardar("nova_via", id=e, pontos=len(pontos))
        return dict(id=e, comprimento_m=round(comprimento(self.rede.pts(e)), 1), ligada=[len(self.rede.liga()[i]) > 1 for i in n])

    def ligar_ponta(self, id, perto=None):
        """Liga as pontas soltas da linha na vizinha a até perto metros, com ângulo de aparelho de mudança de via."""
        g, feitas = self.rede.liga(), 0
        for k in "ab":
            if len(g[self.rede.arestas[id][k]]) == 1:
                feitas += bool(self._encosta(id, k, perto or self.minimo("ligacao_ramal_mm")))
        self._guardar("ligar_ponta", id=id, ligadas=feitas)
        return dict(ligadas=feitas, aviso=None if feitas else "Nenhuma linha perto das pontas soltas.")

    def dividir(self, id, ponto=None, vista=None, metros=None):
        """Divide a linha onde um atributo muda (número de linhas, bitola, ponte). metros: a posição lida em ver_faixa()."""
        p = self._coord(ponto, vista) if metros is None else ponto_em(self.rede.pts(id), metros)[0]
        n, es = self.rede.divide(id, p)
        self._guardar("dividir", id=id)
        return dict(vias=es)

    # ------------------------------------------------- viaduto, túnel, ponte
    def _linhas_ev(self):
        return {e: (self.rede.pts(e), r["at"].get("tipo_elemento_viario")) for e, r in self.rede.arestas.items()}

    def _cruza(self):
        """Cruzamentos da rede com vias e águas das camadas de usar_entorno() e da consulta, na área, com a decisão já tomada."""
        vias, trilhos = O.camadas_do_entorno(self.est.get("entorno", []), self._tr, self.est["crs"], self._area().boundingBox().buffered(100)), {}
        if os.path.exists(self._arq("consulta_osm_entorno.json")):
            d, o = [], []
            for nome, l in (("consulta_osm_entorno.json", d), ("consulta_osm.json", o)):
                with open(self._arq(nome), encoding="utf-8") as f:
                    l += json.load(f)["elements"]
            t = self._tr("EPSG:4326", self.est["crs"])

            def m(e):
                p = t.transform(QgsPointXY(e["lon"], e["lat"]))
                return (p.x(), p.y())
            pos, trilhos = ({e["id"]: m(e) for e in x if e["type"] == "node"} for x in (d, o))
            vias += [([pos[n] for n in w["nodes"] if n in pos], w["tags"], w["nodes"]) for w in d if w["type"] == "way"]
        area, out = self._area(), []
        for x in O.cruzamentos(self._linhas_ev(), [v for v in vias if len(v[0]) > 1], trilhos):
            if area.contains(QgsGeometry.fromPointXY(QgsPointXY(*x["ponto"]))):
                x["decisao"] = next((v[2] for v in self.est.get("cruz_ok", []) if math.dist(v[:2], x["ponto"]) < 30), None)
                out.append(x)
        return out

    def _obras(self):
        """[(id, dados)] de cada trecho em viaduto, túnel ou ponte."""
        cr, out = self._cruza(), []
        for e, r in self.rede.arestas.items():
            ev = r["at"].get("tipo_elemento_viario")
            if ev in O.OBRAS:
                L, meus = comprimento(self.rede.pts(e)), [x for x in cr if x["id"] == e]
                sob = [x["papel"] for x in meus]
                out.append((e, dict(tipo=ev, obra=O.nome_tipo(ev), m=round(L), nome=r["at"].get("nome_elemento_viario"), material=r["at"].get("material_construcao_elemento_viario"),
                                    linha=r["at"].get("nome"), cruza=sorted({f'{x["classe"]} {x["nome"] or "sem nome"}' for x in meus}),
                                    abaixo_do_minimo=True if L < self.minimo("obra_min_mm") else None, prova=r.get("obra_prova"), sugestao=O.sugere(ev, sob, any(k == "via" for k in sob), L))))
        return out

    def obras(self):
        """Viadutos, túneis e pontes da rede, e os cruzamentos com rua e rodovia que ainda pedem decisão.

        por_olhar: obra que veio da fonte e ninguém conferiu: ver_obras(), depois obra(). cruzamentos_por_decidir: a ferrovia cruza
        uma via e a fonte não diz quem passa por cima: olhe com ver() e use obra() ou sem_obra(). Só da imagem: em ver_faixa() e
        varrer(), procure sombra de pilares, guarda-corpo, vale atravessado sem aterro e linha que some no morro.
        """
        l, cr = self._obras(), self._cruza()
        vias = [x for x in cr if x["papel"] == "via"]
        return dict(obras={e: {k: v for k, v in x.items() if v not in (None, [])} for e, x in l}, por_olhar=[e for e, x in l if not x["prova"]],
                    cruzamentos_por_decidir=[dict(n=i, id=x["id"], via=f'{x["classe"]} {x["nome"] or "sem nome"}', centro=[round(q, 1) for q in x["ponto"]])
                                             for i, x in enumerate(cr) if x["papel"] == "via" and x["relacao"] == "sem obra" and not x["decisao"]],
                    cruzamentos_com_via=dict(collections.Counter("decidido: " + x["decisao"] if x["decisao"] else x["relacao"] for x in vias)),
                    agua_sem_obra=sum(x["papel"] != "via" and x["relacao"] == "sem obra" for x in cr),
                    aviso="Água sem obra é da subfase de interseção (ponte, bueiro, vau).")

    def ver_obras(self, ids=None, pagina=1, linhas=5, realce=True):
        """As duas pontas de cada obra, esticadas ao longo da linha: início à esquerda, fim à direita. Olhe se a linha magenta cai onde o
        viaduto encosta no aterro ou no emboque do túnel. Os números são metros a partir dela: negativos fora, positivos dentro.
        Para acertar: ajustar_obra(id, inicio=, fim=) com o número lido. Entre duas obras pode não sobrar trecho no meio."""
        ids = [ids] if isinstance(ids, int) else ids
        l = [(e, x) for e, x in self._obras() if not ids or e in ids]
        lote = l[(pagina - 1) * linhas: pagina * linhas]
        if not lote:
            return dict(erro="Nenhuma obra nesta página.", paginas=math.ceil(len(l) / linhas))
        im = self._camada(self.est["imagem"])
        fs = [(e, f'{e}  {x["obra"]} ({x["tipo"]})  {x["nome"] or "sem nome"}  {x["m"]} m', self.rede.pts(e), [self.rede.pts(k) for k in self.rede.arestas if k != e]) for e, x in lote]
        png = O.folha(self._pintor(im, realce), ponto_em, fs, self._arq(f"obras_{pagina}.png"))
        return dict(png=png, paginas=math.ceil(len(l) / linhas), obras={e: x for e, x in lote})

    def obra(self, id, tipo, prova, de=None, ate=None, nome=None, material=None, fonte="imagem", **medidas):
        """Registra viaduto (302), túnel (101), passagem sob via (102) ou ponte (203) que você viu na imagem.

        Sem de e ate, vale para o trecho inteiro. Com eles (metros lidos em ver_faixa), a linha é dividida e só o pedaço recebe a obra.
        nome: só se a fonte ou uma placa disser. material: 2 concreto, 3 metal, 4 rocha, 0 desconhecido. medidas (metros, toneladas):
        largura, vao_livre, gabarito_vertical, carga_suport_maxima, só com fonte.
        """
        if tipo not in O.OBRAS:
            return dict(erro=f"Tipo {tipo} não é obra de ferrovia.", tipos={k: O.nome_tipo(k) for k in O.OBRAS})
        if len(str(prova or "").strip()) < 8:
            return dict(erro="Escreva o que a imagem mostra (pilares, sombra, emboque, linha que some no morro...).")
        if id not in self.rede.arestas:
            return dict(erro=f"Trecho {id} não existe.")
        L = comprimento(self.rede.pts(id))
        de, ate = de or 0.0, L if ate is None else ate
        if not 0 <= de < ate <= L + 0.5:
            return dict(erro=f"de e ate têm de ficar entre 0 e {L:.0f} m, com de menor que ate.")
        q = ponto_em(self.rede.pts(id), ate)[0]
        e = self.rede.divide(id, ponto_em(self.rede.pts(id), de)[0])[1][-1] if de > 0.05 else id
        self.rede.divide(e, q)
        at = dict(tipo_elemento_viario=tipo, posicao_relativa=6 if tipo in (O.TUNEL, O.SOB_VIA) else 3)
        velho = self.rede.arestas[e]
        if material is not None:
            at["material_construcao_elemento_viario"] = material
        if nome:
            medidas["nome_elemento_viario"] = nome
        x = self._atribui(e, at, "imagem") or (self._atribui(e, medidas, fonte) if medidas else None)
        if x:
            return x
        velho["obra_prova"] = prova
        self._guardar("obra", id=e, tipo=tipo, prova=prova)
        return dict(id=e, m=round(ate - de), por_olhar=len(self.obras()["por_olhar"]))

    def sem_obra(self, n, motivo):
        """Cruzamento n de obras() em que a ferrovia não tem obra: passagem em nível, a via passa por cima, a via não existe na imagem."""
        if len(str(motivo or "").strip()) < 5:
            return dict(erro="Diga o motivo.")
        cr = self._cruza()
        for i in [n] if isinstance(n, int) else n:
            self.est.setdefault("cruz_ok", []).append([*cr[i]["ponto"], motivo])
        self._guardar("sem_obra", cruzamentos=n, motivo=motivo)
        return dict(por_decidir=len(self.obras()["cruzamentos_por_decidir"]))

    def ajustar_obra(self, id, inicio=0, fim=0):
        """Move as pontas da obra ao longo da linha, pelos números de ver_obras(): negativo aumenta a obra, positivo encurta."""
        r = self.rede.arestas.get(id)
        if not r or r["at"].get("tipo_elemento_viario") not in O.OBRAS:
            return dict(erro=f"{id} não é viaduto, túnel nem ponte.")
        for k, d in (("a", inicio), ("b", fim)):
            if not d:
                continue
            viz = [x for x in self.rede.liga()[r[k]] if x[0] != id]
            if len(viz) != 1:
                return dict(erro=f'A ponta {"inicial" if k == "a" else "final"} não tem um só vizinho: use redesenhar() ou dividir().')
            f, kf = viz[0]
            v = self.rede.arestas[f]
            p = self.rede.pts(f) if kf == "b" else self.rede.pts(f)[::-1]
            q = self.rede.pts(id) if k == "a" else self.rede.pts(id)[::-1]
            Lf, tudo = comprimento(p), p + q[1:]
            if not 1 < Lf + d < comprimento(tudo) - 1:
                return dict(erro=f"{d} m passa do fim do trecho vizinho {f} ({Lf:.0f} m) ou da própria obra.")
            m1, m2 = recorta(tudo, 0, Lf + d), recorta(tudo, Lf + d, comprimento(tudo))
            self.rede.nos[r[k]] = m2[0]
            v["meio"] = m1[1:-1] if kf == "b" else m1[1:-1][::-1]
            r["meio"] = m2[1:-1] if k == "a" else m2[1:-1][::-1]
        self._guardar("ajustar_obra", id=id, inicio=inicio, fim=fim)
        return dict(id=id, m=round(comprimento(self.rede.pts(id))))

    def curvar_tunel(self, id):
        """Troca o traçado do túnel por uma curva só entre os dois emboques, na direção em que a linha entra e sai.

        Dentro do morro nada se vê. Use quando a fonte desenhou o túnel com ângulos que trem não faz; o traçado continua estimado.
        """
        r = self.rede.arestas.get(id)
        if not r or r["at"].get("tipo_elemento_viario") not in (O.TUNEL, O.SOB_VIA):
            return dict(erro=f"{id} não é túnel.")
        p, L = self.rede.pts(id), comprimento(self.rede.pts(id))
        dirs = []
        for k, meu in (("a", p), ("b", p[::-1])):  # direção de quem entra no túnel por cada ponta
            viz = [x for x in self.rede.liga()[r[k]] if x[0] != id]
            if len(viz) == 1:
                q = self.rede.pts(viz[0][0]) if viz[0][1] == "b" else self.rede.pts(viz[0][0])[::-1]
                u, w = ponto_em(q, max(0, comprimento(q) - 25))[0], q[-1]
            else:
                u, w = meu[0], ponto_em(meu, min(L, 50))[0]
            h = max(1e-9, math.dist(u, w))
            dirs.append(((w[0] - u[0]) / h, (w[1] - u[1]) / h))
        c, n = math.dist(p[0], p[-1]), max(4, round(L / 10))
        a, b, da, db = p[0], p[-1], [x * c for x in dirs[0]], [-x * c for x in dirs[1]]
        m = []
        for i in range(1, n):
            t = i / n
            f = (2 * t**3 - 3 * t * t + 1, t**3 - 2 * t * t + t, 3 * t * t - 2 * t**3, t**3 - t * t)
            m.append(tuple(f[0] * a[j] + f[1] * da[j] + f[2] * b[j] + f[3] * db[j] for j in (0, 1)))
        r["meio"] = simplifica([a] + m + [b], 0.2)[1:-1]
        muda = max(projeta(q, p)[0] for q in self.rede.pts(id))
        self._guardar("curvar_tunel", id=id)
        return dict(id=id, m=round(comprimento(self.rede.pts(id))), mudou_ate_m=round(muda, 1))

    def excluir(self, ids, motivo):
        """Tira linhas que não existem na imagem ou não são desta subfase. O motivo vai para o relatório."""
        for e in [ids] if isinstance(ids, int) else ids:
            r = self.rede.arestas.pop(e, None)
            if r:
                self.est["excluidas"].append(dict(id=e, nome=r["at"].get("nome"), origem=r.get("origem"), motivo=motivo))
        self.rede.limpa_nos()
        self._guardar("excluir", ids=ids, motivo=motivo)
        return dict(vias=len(self.rede.arestas))

    def existe(self, ids, prova):
        """Registra que os trilhos, ou o leito deles, aparecem na imagem. prova: o que você viu. Sem isto a linha não é gravada."""
        if len(str(prova or "").strip()) < 8:
            return dict(erro="Escreva o que a imagem mostra (trilhos, lastro, pátio, ponte...).")
        ids = [ids] if isinstance(ids, int) else ids
        for e in ids:
            self.rede.arestas[e]["existe"] = prova
        self._guardar("existe", ids=ids, prova=prova)
        return dict(vias=len(ids), sem_prova=[e for e, r in self.rede.arestas.items() if not r.get("existe")])

    def divergencias(self):
        """O que o DNIT diz e o desenho não confirma (tráfego interrompido), ainda sem decisão."""
        g = collections.defaultdict(list)
        for e, r in self.rede.arestas.items():
            for k, v in (r.get("div") or {}).items():
                g[(k, str(v["dnit"]), str(v["atual"]))].append(e)
        return [dict(campo=k, dnit=d, atual=o, vias=l) for (k, d, o), l in g.items()]

    def decidir(self, ids, campo, valor, motivo, fonte="imagem"):
        """Grava um valor com o motivo, que vai para o relatório. É o único jeito de deixar uma fonte inferior no lugar de uma superior."""
        if len(str(motivo or "").strip()) < 8:
            return dict(erro="Diga o motivo.")
        ids = [ids] if isinstance(ids, int) else ids
        troca = sorted({f'{self.rede.arestas[e]["at"].get(campo)} ({self.rede.arestas[e]["fonte"].get(campo)})' for e in ids
                        if e in self.rede.arestas and F.nivel(self.rede.arestas[e]["fonte"].get(campo)) < F.nivel(fonte) and self.rede.arestas[e]["at"].get(campo) not in (None, valor)})
        r = self.atribuir(ids, fonte=fonte, forcar=True, **{campo: valor})
        if "erro" not in r:
            for e in ids:
                self.rede.arestas[e]["decididos"] = sorted(set(self.rede.arestas[e].get("decididos", [])) | {campo})
            self.est["registro"].append(dict(acao="decidir", campo=campo, valor=valor, motivo=motivo + (f' CONTRARIA A PRIORIDADE DAS FONTES: fica {fonte} no lugar de {", ".join(troca)}' if troca else ""), vias=ids))
            self._guardar()
        return r

    def _atribui(self, e, novos, fonte):
        cod = {a["nome"]: a for a in self.modelo["atributos"]}
        for k, v in novos.items():
            if k not in cod:
                return dict(erro=f"O modelo não tem o atributo {k}.", atributos=list(cod))
            d = cod[k].get("valores")
            if d and str(v) not in d:
                return dict(erro=f"Valor {v} fora do domínio de {k}.", valores=d)
        r = self.rede.arestas[e]
        for k, v in novos.items():
            r["at"][k] = A.nome_proprio(v) if k in ("nome", "nome_elemento_viario") else v
            r["fonte"][k] = fonte
        if r.get("div"):  # objeto novo: trechos divididos compartilham o antigo
            r["div"] = {k: v for k, v in r["div"].items() if k not in novos}
        r["at"] = A.coerencia(r["at"])
        return None

    def atribuir(self, ids, fonte="imagem", forcar=False, **atributos):
        """Preenche atributos. fonte: "imagem", "dnit", "antt", "carta", "osm"... É o que o relatório vai citar.

        Prioridade: oficial (DNIT, ANTT, IBGE), carta antiga, não oficial. Valor de fonte inferior não substitui o de fonte superior:
        se o oficial está errado naquele lugar, use decidir(), com o motivo.
        """
        ids = [ids] if isinstance(ids, int) else ids
        for e in ids if not forcar else ():
            for k, v in atributos.items():
                r = self.rede.arestas.get(e) or dict(at={}, fonte={})
                if F.nivel(r["fonte"].get(k)) < F.nivel(fonte) and r["at"].get(k) not in (None, 0, A.A_PREENCHER, v):
                    return dict(erro=f'{k} do trecho {e} é {r["at"][k]}, de fonte que tem prioridade ({r["fonte"][k]}). Se estiver errada neste lugar, use decidir(ids, "{k}", valor, motivo, fonte="{fonte}").')
        for e in ids:
            if e not in self.rede.arestas:
                return dict(erro=f"Via {e} não existe.")
            r = self._atribui(e, atributos, fonte)
            if r:
                return r
        self._guardar("atribuir", ids=ids, atributos=atributos, fonte=fonte)
        return dict(vias=len(ids))

    def confirmar(self, ids, *campos):
        """Diz que o valor que já está lá foi conferido na imagem (sem campos: número de linhas, situação física e elemento viário)."""
        campos = campos or VISUAIS
        ids = [ids] if isinstance(ids, int) else ids
        for e in ids:
            for k in campos:
                f = self.rede.arestas[e]["fonte"]
                f[k] = "imagem" if f.get(k) in (None, "padrao", "imagem") else f[k].split("+")[0] + "+imagem"
        self._guardar("confirmar", ids=ids, campos=campos)
        return dict(vias=len(ids))

    def _presumidos(self, r):
        """Atributos visuais que ainda estão no valor da fonte ou padrão, sem ninguém ter olhado."""
        return [k for k in VISUAIS if "imagem" not in str(r["fonte"].get(k)) and r["fonte"].get(k) != "banco" and k not in r.get("decididos", [])]

    def _feicao(self, e, campos):
        r = self.rede.arestas[e]
        f = QgsFeature(campos)
        a = A.coerencia(r["at"])
        for i, c in enumerate(campos):
            if c.name() in a:
                f.setAttribute(i, a[c.name()] if a[c.name()] is not None else NULL)
        return f

    def _campos(self):
        T = dict(varchar=QMetaType.Type.QString, smallint=QMetaType.Type.Int, integer=QMetaType.Type.Int, real=QMetaType.Type.Double)
        c = QgsFields()
        for a in self.modelo["atributos"]:
            c.append(QgsField(a["nome"], T[a["tipo"].split("(")[0]]))
        return c

    def _pontas(self):
        """Pontas soltas: (nó, aresta, comprimento, toca a moldura)."""
        area = self._area()
        borda = QgsGeometry(area)
        borda = borda.convertToType(QgsWkbTypes.GeometryType.LineGeometry, True)
        out = []
        for n, l in self.rede.liga().items():
            if len(l) == 1:
                q = QgsGeometry.fromPointXY(QgsPointXY(*self.rede.nos[n]))
                out.append((n, l[0][0], comprimento(self.rede.pts(l[0][0])), borda.distance(q) <= 3.0 or not area.contains(q)))
        return out

    def podar(self, manter=()):
        """Corta na moldura e tira pontas soltas menores que o mínimo da norma (10 mm: 250 m em 1:25.000),
        menos as que tocam a moldura e as de manter."""
        self._corte_final()
        lim, saem = self.minimo("ponta_solta_min_mm"), []
        manter = set(manter)
        while True:
            self._unir()
            v = [(n, e, c) for n, e, c, b in self._pontas() if not b and c < lim and e not in manter]
            if not v:
                break
            for _, e, c in v:
                r = self.rede.arestas.pop(e, None)
                if r:
                    saem.append((e, r["at"].get("nome"), round(c)))
                    self.est["excluidas"].append(dict(id=e, nome=r["at"].get("nome"), origem=r.get("origem"),
                                                      motivo=f"ponta solta de {c:.0f} m, menor que {lim:.0f} m (ET-ADGV 3.0, Tabela 1)"))
            self.rede.limpa_nos()
        self._guardar("podar", retiradas=len(saem))
        return dict(retiradas=len(saem), lista=saem[:40], minimo_m=lim)

    def _corte_final(self):
        if self.est.get("cortar"):
            self._recorta(self._area())
            self.rede.tira_vertices_duplos()
            self.rede.limpa_nos()

    def _unir(self):
        return self.rede.une_grau_dois([a["nome"] for a in self.modelo["atributos"]])

    def finalizar_geometria(self):
        """Corta na moldura, une trechos iguais, simplifica e funde nós dentro do raio de topologia."""
        self._corte_final()
        u = self._unir()
        m = self.rede.remove_minimas(self.minimo("raio_topologia_mm"))
        for e, r in self.rede.arestas.items():
            r["meio"] = simplifica(self.rede.pts(e), self.par["simplificacao_m"]["valor"])[1:-1]
        self.rede.tira_vertices_duplos()
        self._guardar("finalizar_geometria", unidas=u, minimas=m)
        return dict(unidas=u, minimas=m, vias=len(self.rede.arestas))

    def validar(self, camada=True):
        """Regras oficiais de atributação da DSG + geometria, rede e regras de ferrovia. Cria a camada de apontamentos no projeto."""
        campos, erros = self._campos(), []
        ctx = QgsExpressionContext()
        ctx.appendScopes(QgsExpressionContextUtils.globalProjectLayerScopes(None))
        exprs = [(r, QgsExpression(r["regra"])) for r in self.modelo["regras"]]
        for r, x in exprs:
            if x.hasParserError():
                raise RuntimeError(f'Regra ilegível: {r["descricao"]}: {x.parserErrorString()}')
        at_ = self.rede.arestas
        for e in at_:
            f = self._feicao(e, campos)
            ctx.setFeature(f)
            ctx.setFields(campos)
            p = self.rede.pts(e)
            meio = ponto_em(p, comprimento(p) / 2)[0]
            for r, x in exprs:
                v = x.evaluate(ctx)
                if x.hasEvalError():
                    raise RuntimeError(f'{r["descricao"]}: {x.evalErrorString()}')
                if v:
                    erros.append(("atributo" if "incomum" not in r["tipo_estilo"].lower() else "incomum", r["descricao"], e, meio))
            for at in self.modelo["atributos"]:
                v = _limpo(f[at["nome"]])
                if at["obrigatorio"] and v is None:
                    erros.append(("atributo", f'{at["nome"]} - obrigatório vazio', e, meio))
                elif at.get("valores") and v is not None and v != A.A_PREENCHER and str(v) not in at["valores"]:
                    erros.append(("atributo", f'{at["nome"]} - valor {v} fora do domínio', e, meio))
            if _limpo(f["bitola"]) == 0:
                erros.append(("incomum", "bitola - Desconhecida: procure no DNIT, na ANTT ou na carta antiga", e, meio))
            if not _limpo(f["nome"]) and not at_[e].get("servico"):
                erros.append(("incomum", "nome - linha sem nome: procure no DNIT", e, meio))
            plano = self._sobre_plano(p)
            if plano and "imagem" not in str(at_[e].get("existe")):
                erros.append(("construcao", f"A linha acompanha traçado não construído ({plano})", e, meio))
            g = QgsGeometry.fromPolylineXY([QgsPointXY(*q) for q in p])
            if any(math.dist(a, b) < 0.01 for a, b in zip(p, p[1:])):
                erros.append(("geometria", "Vértice duplicado", e, meio))
            if not g.isSimple():
                erros.append(("geometria", "Linha cruza a si mesma", e, meio))
            for i in range(1, len(p) - 1):
                giro = math.atan2(p[i + 1][1] - p[i][1], p[i + 1][0] - p[i][0]) - math.atan2(p[i][1] - p[i - 1][1], p[i][0] - p[i - 1][0])
                giro = abs(math.degrees(math.atan2(math.sin(giro), math.cos(giro))))
                if giro > self.par["quebra_graus"]["valor"]:
                    erros.append(("geometria", f"Quebra de {giro:.0f}° num vértice: trilho faz curva, não ângulo", e, p[i]))
        nos = [q for p, _, _, _ in self._linhas_consulta() for q in p]
        for e in at_ if nos else ():
            if F.e_copia(self.rede.pts(e), nos):
                erros.append(("geometria", "Vértices iguais aos do OpenStreetMap: a linha tem de ser desenhada sobre a imagem", e, ponto_em(self.rede.pts(e), comprimento(self.rede.pts(e)) / 2)[0]))
        lim = self.minimo("ponta_solta_min_mm")
        for n, e, c, b in self._pontas():
            if not b and c < lim:
                erros.append(("rede", f"Ponta solta de {c:.0f} m (mínimo {lim:.0f} m)", e, self.rede.nos[n]))
        for e1, e2, q in self.rede.cruzamentos_sem_no():
            if all(at_[k]["at"].get("tipo_elemento_viario") in (97, None) for k in (e1, e2)):
                erros.append(("rede", f"Cruzamento sem nó entre {e1} e {e2} e sem ponte, viaduto ou túnel", e1, q))
        g = self.rede.liga()
        rumo = {}
        for e in at_:
            p = self.rede.pts(e)
            L = comprimento(p)
            rumo[(e, "a")] = math.atan2(*reversed(np.subtract(ponto_em(p, min(15, L))[0], p[0])))
            rumo[(e, "b")] = math.atan2(*reversed(np.subtract(ponto_em(p, max(0, L - 15))[0], p[-1])))
        for n, l in g.items():
            if len(l) < 2:
                continue
            for x in l:
                d = min(180 - abs(math.degrees(math.atan2(math.sin(rumo[x] - rumo[y]), math.cos(rumo[x] - rumo[y])))) for y in l if y != x)
                if d > self.par["quebra_graus" if len(l) == 2 else "chave_graus"]["valor"]:
                    erros.append(("rede", f"Quebra de {d:.0f}° na emenda de dois trechos: use suavizar_emendas()" if len(l) == 2 else f"Entroncamento com {d:.0f}° de quebra: o ramal tem de sair na direção da linha", x[0], self.rede.nos[n]))
            if len(l) == 2 and l[0][0] != l[1][0]:
                a, b = (at_[k]["at"] for k, _ in l)
                for k in ("bitola", "concessionaria", "eletrificada"):
                    if a.get(k) != b.get(k):
                        erros.append(("incomum", f"{k} muda no meio da linha, sem entroncamento: confirme", l[0][0], self.rede.nos[n]))
        soltas = [(n, l[0][0]) for n, l in g.items() if len(l) == 1]
        area = self._area()  # a geometria precisa continuar viva enquanto se lê o contorno
        borda = QgsGeometry(area.constGet().boundary())
        for e, q, viz in O.soltas(self._linhas_ev()):
            z = QgsGeometry.fromPointXY(QgsPointXY(*q))
            if area.contains(z) and borda.distance(z) > 1:
                erros.append(("incomum", "Viaduto ou túnel encosta direto em outra obra: confirme" if viz == "obra" else "Viaduto ou túnel com a ponta solta: falta o trecho seguinte", e, q))
        for e, x in self._obras():
            if x["sugestao"] and x["prova"] is None:
                erros.append(("incomum", f'tipo_elemento_viario {x["tipo"]}: {x["sugestao"][1]}', e, ponto_em(self.rede.pts(e), comprimento(self.rede.pts(e)) / 2)[0]))
        for n, eu in soltas:
            q = self.rede.nos[n]
            db = borda.distance(QgsGeometry.fromPointXY(QgsPointXY(*q)))
            if db < 0.5:
                continue  # cortada na moldura: a ligação pode estar na folha vizinha
            if db < 25:
                erros.append(("rede", f"A linha para a {db:.1f} m da moldura: leve a ponta para fora dela com mover_no() e chame finalizar_geometria(), que corta", eu, q))
            elif db < 100:
                erros.append(("incomum", f"A linha acaba a {db:.0f} m da moldura: os trilhos continuam até ela? Olhe na imagem", eu, q))
            for e in at_:
                if e != eu and projeta(q, self.rede.pts(e))[0] < 10:
                    erros.append(("rede", f"Ponta a {projeta(q, self.rede.pts(e))[0]:.1f} m da via {e}, sem ligação", eu, q))
        for e in at_:
            p = self.rede.pts(e)
            m, L = ponto_em(p, comprimento(p) / 2)[0], comprimento(p)
            for f in at_:
                if f > e and projeta(m, self.rede.pts(f))[0] < 1 and abs(L - comprimento(self.rede.pts(f))) < 3 and projeta(ponto_em(p, L / 4)[0], self.rede.pts(f))[0] < 1:
                    erros.append(("geometria", f"Via repetida: {e} e {f}", e, m))
        if camada:
            fs = [(QgsGeometry.fromPointXY(QgsPointXY(*q)), [t, d, str(e)]) for t, d, e, q in erros]
            self._memoria("Ferrovia: apontamentos", "Point", self.est["crs"], ["tipo", "descricao", "via"], fs, "#ff0000", 2.5)
        cont = collections.Counter((t, d if t in ("atributo", "incomum") else re.sub(r"[\d.]+", "n", d)) for t, d, _, _ in erros)
        return dict(vias=len(at_), erros=sum(1 for x in erros if x[0] != "incomum"), incomuns=sum(1 for x in erros if x[0] == "incomum"),
                    resumo=[dict(tipo=t, descricao=d, n=n) for (t, d), n in cont.most_common(30)],
                    exemplos=[dict(tipo=t, descricao=d, via=e, centro=(round(q[0], 1), round(q[1], 1))) for t, d, e, q in erros[:25]],
                    presumidos=sum(1 for r in at_.values() if self._presumidos(r)), nomes=sorted({r["at"]["nome"] for r in at_.values() if r["at"].get("nome")}))

    def gravar(self, mesmo_com_pendencias=False, salvar=False):
        """Põe as vias na camada de destino. Por padrão deixa em edição, para o operador conferir e salvar."""
        self._corte_final()
        val, sit = self.validar(), self.situacao()
        pend = {k: v for k, v in dict(erros=val["erros"], janelas_por_ver=sit["janelas_por_ver"], atributos_presumidos=val["presumidos"],
                                              sem_prova_na_imagem=sit["sem_prova_na_imagem"], obras_por_olhar=sit["obras_por_olhar"],
                                              cruzamentos_por_decidir=sit["cruzamentos_por_decidir"], divergencias=sit["divergencias"], dnit_a_escolher=sit["dnit_a_escolher"]).items() if v}
        pend, rev = self._divide(pend)
        if pend and not mesmo_com_pendencias:
            return dict(erro="Há pendências; resolva ou chame com mesmo_com_pendencias=True e diga por quê.", pendencias=pend, para_o_revisor=rev)
        c = self._camada(self.est["destino"])
        if not c.isEditable() and not c.startEditing():
            return dict(erro="A camada de destino não aceita edição.")
        c.beginEditCommand("Agente de ferrovia")
        velhas = []
        if self.est.get("gravadas") or self.est.get("exclui_ids"):
            ids = set(self.est.get("gravadas") or []) | set(self.est.get("exclui_ids") or [])
            velhas = [f.id() for f in c.getFeatures(QgsFeatureRequest().setFlags(QgsFeatureRequest.Flag.NoGeometry)) if str(f["id"]) in ids]
            c.deleteFeatures(velhas)
        t, novos, ids = self._tr(self.est["crs"], c.crs()), [], []
        nomes = [f.name() for f in c.fields()]
        borda, soltas = self._na_moldura(c.crs()), {n for n, l in self.rede.liga().items() if len(l) == 1}
        for e in self.rede.arestas:
            r = self.rede.arestas[e]
            f = QgsFeature(c.fields())
            a = A.coerencia(r["at"])
            for k, v in a.items():
                if k in nomes:
                    f.setAttribute(k, v if v is not None else NULL)
            u = r.get("id_banco")
            if not u or u in ids:  # via dividida: só uma das partes fica com o id antigo
                u = str(uuid.uuid4())
                r.pop("geocodigo", None)
            r["id_banco"] = u
            f.setAttribute("id", u)
            if "geocodigo" in nomes:
                f.setAttribute("geocodigo", r.get("geocodigo") or u)
            if "observacao" in nomes and r.get("observacao"):
                f.setAttribute("observacao", r["observacao"])
            q = [t.transform(QgsPointXY(*p)) for p in self.rede.pts(e)]
            if r["a"] in soltas:
                q[0] = borda(q[0])
            if r["b"] in soltas:
                q[-1] = borda(q[-1])
            g = QgsGeometry.fromPolylineXY(q)
            if QgsWkbTypes.isMultiType(c.wkbType()):
                g.convertToMultiType()
            f.setGeometry(g)
            novos.append(f)
            ids.append(u)
        if not c.addFeatures(novos):
            c.destroyEditCommand()
            return dict(erro="O QGIS recusou as feições.", detalhe=c.lastError() if hasattr(c, "lastError") else None)
        c.endEditCommand()
        self.est.update(gravadas=ids, exclui_ids=[])
        self._poe_duvidas()
        dsg = self.conferir_dsgtools(salvar=salvar)
        if salvar and c.isEditable() and not c.commitChanges():
            return dict(erro="Falha ao salvar na camada.", detalhe=c.commitErrors())
        self._guardar("gravar", vias=len(ids), salvo=salvar, substituidas=len(velhas), pendencias=pend)
        return dict(vias=len(ids), substituidas=len(velhas), salvo=salvar, pendencias=pend, para_o_revisor=rev, dsgtools=dsg, aviso="TESTE: imagem de internet, não serve para produção" if self.est.get("teste") else None, relatorio=self._conta_ao_revisor(self.relatorio()["arquivo"]))

    def conferir_dsgtools(self, corrigir=True, camadas=None, salvar=False):
        """Conferência final, na área de trabalho, com as rotinas do DSGTools: geometrias inválidas e vértices não compartilhados.

        gravar() já chama. Corrige o que elas apontam (tira vértice repetido, insere o vértice que falta sem mudar o traçado) e roda de novo.
        Nas vizinhas do mesmo banco (vias, drenagem) só insere vértice; camadas escolhe quais, [] não mexe em nenhuma. a_mao: olhe na imagem,
        corrija com redesenhar() e grave de novo.
        """
        c = self._camada(self.est["destino"])
        if (m := T.falta()):
            self.est["dsgtools"] = dict(erro=m)
            self._guardar()
            return self.est["dsgtools"]
        viz = T.vizinhas(c) if camadas is None else [self._camada(x) for x in camadas]
        try:
            r, abertas = T.conferir(c, viz, self._area(), lambda crs: self._tr(self.est["crs"], crs), corrigir)
        except Exception as x:
            self.est["dsgtools"] = dict(erro=f"O DSGTools parou e a conferência final NÃO foi feita: {str(x).strip().splitlines()[-1][:300]}")
            self._guardar()
            return self.est["dsgtools"]
        if salvar:
            r["nao_salvas"] = [x.name() for x in {k.id(): k for k in [c, *abertas]}.values() if x.isEditable() and not x.commitChanges()]
        elif abertas:
            r["em_edicao"] = [x.name() for x in abertas]
        self.est["dsgtools"] = r
        self._guardar("conferir_dsgtools", antes=r["antes"], depois=r["depois"])
        return r

    def carregar_do_destino(self):
        """Modo corretor: traz as vias da camada de destino, na área, para corrigir com as mesmas ferramentas."""
        self.est["so_flags"] = True
        c = self._camada(self.est["destino"])
        t, area = self._tr(c.crs(), self.est["crs"]), self._area()
        self.rede = Rede()
        cel = {}
        ids = []

        def no(p):
            k = (round(p[0], 1), round(p[1], 1))
            for dx in (0, .1, -.1):
                for dy in (0, .1, -.1):
                    q = (round(k[0] + dx, 1), round(k[1] + dy, 1))
                    if q in cel:
                        return cel[q]
            cel[k] = self.rede.novo_no(p)
            return cel[k]
        campos = [a["nome"] for a in self.modelo["atributos"]]
        for f in c.getFeatures(QgsFeatureRequest().setFilterRect(self._tr(self.est["crs"], c.crs()).transformBoundingBox(area.boundingBox()))):
            g = QgsGeometry(f.geometry())
            g.transform(t)
            if not g.intersects(area):
                continue
            partes = g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]
            at = {k: _limpo(f[k]) for k in campos}
            for k, p in enumerate(partes):
                p = [(q.x(), q.y()) for q in p]
                e = self.rede.nova_aresta(no(p[0]), no(p[-1]), p[1:-1], at, {x: "banco" for x in campos}, origem="banco", visto=False, existe="já estava no banco", obra_prova="já estava no banco")
                if k == 0:
                    self.rede.arestas[e]["id_banco"] = str(f["id"])
                    if "geocodigo" in c.fields().names():
                        self.rede.arestas[e]["geocodigo"] = _limpo(f["geocodigo"])
                    if "observacao" in c.fields().names():
                        self.rede.arestas[e]["observacao"] = _limpo(f["observacao"])
            ids.append(str(f["id"]))
        self.est.update(exclui_ids=ids, gravadas=[], cortar=False)
        self._guardar("carregar_do_destino", vias=len(self.rede.arestas))
        return dict(vias=len(self.rede.arestas))

    def flags(self):
        """Modo corretor: apontamentos do revisor ainda abertos, com a posição para ver()."""
        out = []
        for s in "pla":
            for c in QgsProject.instance().mapLayersByName(f"aux_revisao_{s}"):
                t = self._tr(c.crs(), self.est["crs"])
                for f in c.getFeatures():
                    if _limpo(f["corrigido"]) == 1:
                        continue
                    g = QgsGeometry(f.geometry())
                    g.transform(t)
                    p = g.pointOnSurface().asPoint() if s != "l" else g.interpolate(g.length() / 2).asPoint()
                    perto = sorted((round(projeta((p.x(), p.y()), self.rede.pts(e))[0], 1), e) for e in self.rede.arestas)[:4]
                    out.append(dict(camada=c.name(), fid=f.id(), descricao=_limpo(f["descricao"]), observacao=_limpo(f["observacao"]),
                                    centro=(round(p.x(), 1), round(p.y(), 1)), vias_proximas=[e for _, e in perto]))
        return dict(abertos=len(out), flags=out)

    def fechar_flag(self, camada, fid, justificativa):
        """Marca o apontamento como corrigido e escreve o que foi feito. Fica em edição, sem salvar."""
        c = self._camada(camada)
        if not c.isEditable():
            c.startEditing()
        c.changeAttributeValue(fid, c.fields().indexOf("corrigido"), 1)
        ok = c.changeAttributeValue(fid, c.fields().indexOf("justificativa"), justificativa[:255])
        return dict(fechado=ok)

    def _decisoes(self):
        """As decisões de decidir(), juntando as que têm o mesmo valor e motivo."""
        g = collections.OrderedDict()
        for x in self.est["registro"]:
            if x["acao"] == "decidir":
                g.setdefault((x["campo"], str(x["valor"]), x["motivo"]), []).extend([x["vias"]] if isinstance(x["vias"], int) else x["vias"])
        return [f"- {c} = {v}, trechos {', '.join(map(str, sorted(set(l))))}: {m}" for (c, v, m), l in g.items()]

    def relatorio(self):
        val, r = self.validar(), self.rede
        dom = {a["nome"]: a.get("valores") or {} for a in self.modelo["atributos"]}
        km = collections.defaultdict(float)
        for e, a in r.arestas.items():
            km[(a["at"].get("nome") or "sem nome", a["at"].get("concessionaria") or "-", dom["bitola"].get(str(a["at"].get("bitola")), "a preencher"),
                dom["nr_linhas"].get(str(a["at"].get("nr_linhas")), "-"), dom["situacao_fisica"].get(str(a["at"].get("situacao_fisica")), "-"))] += comprimento(r.pts(e)) / 1000
        j = self.janelas(self.est.get("lado", 0.02 * self.escala))
        im = QgsProject.instance().mapLayer(self.est["imagem"] or "")
        t = ["# Relatório da extração de ferrovia", ""]
        if self.est.get("teste"):
            t += ["**TESTE: imagem de internet (Google ou semelhante). Este resultado não serve para produção.**", ""]
        t += [f'Imagem: {im.name() if im else "?"} ({F.tipo_imagem(im) if im and hasattr(im, "providerType") else "?"}). A geometria foi desenhada sobre ela.',
             f'Modelo: {self.modelo["modelo"]} {self.modelo["versao"]}. Escala: 1:{self.escala:,}'.replace(",", ".") + f'. Sistema de trabalho: {self.est["crs"]}.',
             f'Trechos: {len(r.arestas)}, {_dec(sum(km.values()))} km. Janelas conferidas: {j["total"] - j["por_ver"]} de {j["total"]}.', "",
             "## Linhas", "", "| Nome | Concessionária | Bitola | Linhas | Situação | km |", "|---|---|---|---|---|---|"]
        t += ["| " + " | ".join(k) + f" | {_dec(v)} |" for k, v in sorted(km.items(), key=lambda x: -x[1])]
        t += ["", "## Não construídas: ficaram fora do banco", ""]
        t += [f'- {x["condicao"]}: {x["nome"] or "sem nome"}, {x["m"]} m na área ({x["motivo"]}; origem {x["origem"]})' for x in self.est["planejadas"]] or ["As fontes não trazem nenhuma nesta área."]
        t += ["", "## Consultas ao OpenStreetMap", ""] + ([f"- {q}" for q in self.est["consultas"]] or ["Nenhuma."])
        if self.est["consultas"]:
            d = [f'{x["atributo"]}: {x["fontes"]}' for x in self.tabela_atributos() if "osm" in x["fontes"]]
            t += ["", "Só para tirar dúvida: nenhuma geometria foi copiada nem ajustada. " + (f"Atributos que ficaram com o valor dele, por falta de fonte oficial e de carta: {'; '.join(d)}." if d else "Nenhum atributo ficou com valor dele.")]
        t += ["", "## Cartas antigas", ""] + ([f'- {x["nome"]} ({"vetor" if x["vetor"] else "folha"})' for x in self.est["cartas"]] or ["Nenhuma foi fornecida."])
        t += [f'- {x["campo"]} do trecho {x["via"]}: a carta diz {x["carta"]}; fica {x["fica"]} ({x["de"]})' for x in self.est.get("contra_carta", [])]
        t += ["", "## Prova de que a linha existe", ""]
        g = collections.defaultdict(list)
        for e, a in r.arestas.items():
            g[a.get("existe") or "SEM PROVA NA IMAGEM"].append(e)
        t += [f"- {k}: trechos {', '.join(map(str, l))}" for k, l in g.items()]
        ob, mat = self._obras(), dom["material_construcao_elemento_viario"]
        t += ["", "## Viadutos, túneis e pontes", ""]
        t += ["| Trecho | Tipo | Nome | Material | m | Cruza | Prova |", "|---|---|---|---|---|---|---|"] if ob else ["Nenhum na área."]
        t += [f'| {e} | {x["tipo"]} {x["obra"]} | {x["nome"] or "-"} | {mat.get(str(x["material"]), "-")} | {x["m"]}{" (abaixo do mínimo)" if x["m"] < self.minimo("obra_min_mm") else ""} | {", ".join(x["cruza"]) or "-"} | {x["prova"] or "NÃO CONFERIDA"} |' for e, x in ob]
        cr = collections.Counter(x["decisao"] or x["relacao"] for x in self._cruza() if x["papel"] == "via")
        t += ["", "Cruzamentos com rua e rodovia: " + (", ".join(f"{k} ({n})" for k, n in cr.most_common()) or "nenhum na fonte") + "."]
        t += ["", "## Decisões sobre as fontes", ""] + (self._decisoes() or ["Nenhuma."])
        t += [f'- EM ABERTO: {x["campo"]}: DNIT {x["dnit"]}; no desenho {x["atual"]}; trechos {x["vias"]}' for x in self.divergencias()]
        t += ["", "## Atributos preenchidos", "", "| Atributo | Preenchidos | Vazios | Valores | De onde veio |", "|---|---|---|---|---|"]
        t += [f'| {x["atributo"]} | {x["preenchidas"]} | {x["vazias"]} | {x["valores"]} | {x["fontes"]} |' for x in self.tabela_atributos()]
        t += ["", '"padrao" é valor inicial, que ninguém conferiu.', "", "## Validação", "", f'Erros: {val["erros"]}. Valores incomuns a confirmar: {val["incomuns"]}.', ""]
        t += [f'- {x["tipo"]}: {x["descricao"]} ({x["n"]})' for x in val["resumo"]]
        t += ["", "## Conferência final com o DSGTools", ""] + self._conferencia()
        c = self.completude()
        t += ["", "## Completude", ""] + [f"- No DNIT ou na carta e não extraída: {x}" for x in c["sem_extracao"]] or []
        t += [f'- Consulta, a olhar na imagem: {x["nome"] or "sem nome"}, {x["m"]} m em {x["centro"]}' for x in c["consulta_a_olhar"]]
        t += [f'- Consulta, fora do banco: {x["nome"] or x["servico"] or "sem nome"}, {x["m"]} m: {x["motivo"]}' for x in c["consulta_descartada"]]
        t += [] if any(c.values()) else ["Nada das fontes ficou de fora. O que só a imagem mostra foi procurado nas janelas."]
        t += ["", "## Retiradas", ""] + (_retiradas(self.est["excluidas"]) or ["Nenhuma."])
        t += ["", "## Observações das janelas", ""] + ([f"- {k}: {v}" for k, v in self.est["vistas"].items() if v != "conferida"] or ["Nenhuma."])
        t += ["", "## Passos", ""] + [f'- {x.get("hora", "")} {x["acao"]}: ' + ", ".join(f"{k}={v}" for k, v in x.items() if k not in ("hora", "acao")) for x in self.est["registro"]]
        with open(self._arq("relatorio.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(t) + "\n")
        return dict(arquivo=self._arq("relatorio.md"), km=round(sum(km.values()), 2), erros=val["erros"])

    def _conferencia(self):
        d = self.est.get("dsgtools")
        if not d or d.get("erro"):
            return [(d or {}).get("erro") or "Ainda não foi feita: ela roda em gravar()."]
        a, b = d["antes"], d["depois"]
        t = ["| Rotina | Antes | Depois |", "|---|---|---|", f'| Geometrias inválidas | {a["geometrias_invalidas"]} | {b["geometrias_invalidas"]} |',
             f'| Vértices não compartilhados | {a["vertices_nao_compartilhados"]} | {b["vertices_nao_compartilhados"]} |', "",
             f'Camadas vizinhas conferidas junto: {", ".join(d["vizinhas"]) or "nenhuma aberta no projeto"}.']
        t += [f"- Vértices inseridos em {k}, sem mudar o traçado: {n}" for k, n in d["vertices"].items()]
        t += [f"- Geometrias refeitas: {d['corrigidas']}"] if d["corrigidas"] else []
        t += [f'- Não aceitou edição, falta o vértice nela: {", ".join(d["sem_edicao"])}'] if d["sem_edicao"] else []
        t += [f"- Feições com defeito em {k}, que não entraram na conferência dos vértices e são do agente dela: {n}" for k, n in d["vizinhas_com_defeito"].items()]
        t += [f'- Em outro sistema de coordenadas, fora da conferência: {", ".join(d["fora_do_sistema"])}'] if d["fora_do_sistema"] else []
        return t + [f'- A corrigir olhando a imagem: feição {x["fid"]}, {x["motivo"]}, em {x["ponto"]}' for x in d["a_mao"]]

    def tabela_atributos(self):
        """Um resumo por atributo: quantos trechos preenchidos, com que valores e de que fonte."""
        out = []
        for a in self.modelo["atributos"]:
            k, val, fon, vazias = a["nome"], collections.Counter(), collections.Counter(), 0
            for r in self.rede.arestas.values():
                x = _limpo(A.coerencia(r["at"]).get(k))
                if x is None:
                    vazias += 1
                    continue
                val[(a.get("valores") or {}).get(str(x), str(x))] += 1
                fon[r["fonte"].get(k, "padrao")] += 1
            out.append(dict(atributo=k, preenchidas=sum(val.values()), vazias=vazias, valores=", ".join(f"{v} ({q})" for v, q in val.most_common()) or "-",
                            fontes=", ".join(f"{v}: {q}" for v, q in fon.most_common()) or "-"))
        return out

    def completude(self):
        """O que o DNIT, as cartas e a consulta têm na área e não está no seu desenho. O que nenhuma fonte tem se acha em varrer()."""
        area, falta = self._area(), []

        def faixa(w):
            return QgsGeometry.unaryUnion([QgsGeometry.fromPolylineXY([QgsPointXY(*p) for p in self.rede.pts(e)]).buffer(w, 6) for e in self.rede.arestas] or [QgsGeometry.fromWkt("Polygon EMPTY")])
        dn = self._linhas_dnit()[0] if self.est["dnit"] and QgsProject.instance().mapLayer(self.est["dnit"]) else []
        for w, l in ((self.par["distancia_dnit_m"]["valor"], [(p, f'{x.get("Linha")} ({x.get("Concessionaria")}, DNIT)') for p, x in dn]),
                     (self.par["distancia_carta_m"]["valor"], [(p, f'{x.get("nome") or "sem nome"} ({n})') for p, x, n in self._linhas_carta()])):
            largo = faixa(w) if l else None
            for p, nome in l:
                g = QgsGeometry.fromPolylineXY([QgsPointXY(*q) for q in p]).intersection(area)
                r = g.difference(largo) if not g.isEmpty() else g
                if not r.isEmpty() and r.length() > 50:
                    falta.append(f"{nome}, {r.length():.0f} m")
        c = self.comparar_consulta() if self.est["consultas"] else dict(olhar=[], descartadas=[])
        return dict(sem_extracao=falta, consulta_a_olhar=c["olhar"], consulta_descartada=c["descartadas"])

    def _memoria(self, nome, geom, crs, campos, feicoes, cor, larg):
        p = QgsProject.instance()
        velhas = p.mapLayersByName(nome)
        if velhas:
            c = velhas[0]
            c.dataProvider().truncate()
        else:
            c = QgsVectorLayer(f"{geom}?crs={crs}&" + "&".join(f"field={x}:string" for x in campos), nome, "memory")
            c.setCustomProperty("skipMemoryLayersCheck", 1)
            s = c.renderer().symbol()
            s.setColor(QColor(cor))
            s.setSize(larg) if geom == "Point" else s.setWidth(larg)
            p.addMapLayer(c)
        fs = []
        for g, at in feicoes:
            f = QgsFeature(c.fields())
            f.setGeometry(g)
            f.setAttributes([None if v is None else str(v) for v in at])
            fs.append(f)
        c.dataProvider().addFeatures(fs)
        c.updateExtents()
        c.triggerRepaint()
        return c

    def _mostra(self):
        """Espelho da rede em trabalho e das linhas não construídas, para o operador acompanhar na tela."""
        if not self.est["crs"]:
            return
        if self.rede.arestas:
            ks = ("nome", "tipo", "bitola", "nr_linhas", "eletrificada", "situacao_fisica", "concessionaria", "tipo_elemento_viario")
            fs = [(QgsGeometry.fromPolylineXY([QgsPointXY(*p) for p in self.rede.pts(e)]), [e] + [r["at"].get(k) for k in ks] + [r.get("existe")])
                  for e, r in self.rede.arestas.items()]
            self._memoria("Ferrovia: rede em trabalho", "LineString", self.est["crs"], ["via", *ks, "prova"], fs, "#00e5ff", 0.6)
        if self.est["planejadas"]:
            fs = [(QgsGeometry.fromPolylineXY([QgsPointXY(*p) for p in x["pts"]]), [x["condicao"], x["nome"], x["motivo"]]) for x in self.est["planejadas"]]
            self._memoria("Ferrovia: NÃO construídas (não extrair)", "LineString", self.est["crs"], ["condicao", "nome", "motivo"], fs, "#ff2020", 0.4)
