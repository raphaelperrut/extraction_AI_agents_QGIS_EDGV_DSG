# -*- coding: utf-8 -*-
"""Operações que o agente chama no QGIS. Toda função devolve um dicionário curto."""
import collections
import concurrent.futures
import contextlib
import datetime
import difflib
import json
import math
import os
import re
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid

import numpy as np
from qgis.core import (
    QgsBlockingNetworkRequest, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsExpression,
    QgsExpressionContext, QgsExpressionContextUtils, QgsFeature, QgsFeatureRequest, QgsField, QgsFields, QgsGeometry,
    QgsMapRendererCustomPainterJob, QgsMapRendererParallelJob, QgsMapSettings, QgsPointXY, QgsProject, QgsRasterLayer, QgsRectangle,
    QgsVectorFileWriter, QgsVectorLayer, QgsWkbTypes, NULL)
from qgis.PyQt.QtCore import QByteArray, QMetaType, QSize, Qt, QUrl, QUrlQuery, QPointF, QRectF
from qgis.PyQt.QtGui import QColor, QFont, QImage, QPainter, QPen, QPolygonF, QTransform
from qgis.PyQt.QtNetwork import QNetworkRequest

from . import atributos as A
from .rede import Rede, comprimento, ponto_em, projeta, recorta, simplifica
from .conferencia import Conferencia
from .fontes import OSM_REF, VISUAIS, Fontes, e_google, e_osm, fonte_invalida, nivel, OFICIAL, CARTA
from .malha import Malha
from .rural import Rural
from .transportes import OBRAS, Transportes
from .urbano import Urbano

AQUI = os.path.dirname(os.path.abspath(__file__))
CAMADA = "infra_via_deslocamento_l"
GEO = "EPSG:4674"
AGENTE_HTTP = b"QGIS via_dsg/0.1"
OVERPASS = "https://overpass-api.de/api/interpreter"
OSM_API = "https://api.openstreetmap.org/api/0.6/map.json"
DNIT_SNV = "vgeo:vw_snv_rod"
DNIT_WFS = "https://servicos.dnit.gov.br/dnitgeo/geoserver/ows"
GOOGLE = "type=xyz&url=https://mt1.google.com/vt/lyrs%3Ds%26x%3D{x}%26y%3D{y}%26z%3D{z}&zmin=0&zmax=20"


def _json(nome):
    with open(os.path.join(AQUI, "dados", nome), encoding="utf-8") as f:
        return json.load(f)


def _limpo(v):
    return None if v is None or v == NULL else v


def _busca(url, corpo=None, espera=120):
    """HTTP pela rede do QGIS (respeita o proxy e os certificados configurados nele)."""
    r = QNetworkRequest(QUrl(url))
    r.setRawHeader(QByteArray(b"User-Agent"), QByteArray(AGENTE_HTTP))
    r.setTransferTimeout(int(espera * 1000))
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


def _snv(f):
    """Sigla, administração e revestimento de um trecho do SNV (camada vw_snv_rod do DNIT)."""
    def v(k):
        return str(_limpo(f[k]) or "") if k in f.fields().names() else ""
    sg = {f'BR-{int(v("Codigo_BR")):03d}'} if v("Codigo_BR").isdigit() else set()
    sg |= {f"BR-{x}" for x in re.findall(r"(\d{3})[A-Z]{3}\d{4}", v("Coincidencia_Federal"))}
    uf = v("Unidade_Federacao")
    for x in re.split(r"[;,/ ]+", v("Estadual_Coincidente")):
        m = re.fullmatch(r"([A-Z]{2,3})?-?(\d{1,3})", x)
        if m:
            sg.add(f"{m.group(1) or uf}-{int(m.group(2)):03d}")
    adm = v("Administracao").lower()
    sup = v("Superficie_Federal").upper()
    return ";".join(sorted(sg)), dict(
        administracao=7 if "concess" in adm else 1 if "federal" in adm else 2 if "estadual" in adm or "distrital" in adm else 3 if "municipal" in adm else 0,
        revestimento=3 if sup in ("PAV", "DUP", "EOD") else 2 if sup in ("IMP", "EOP") else 1 if sup == "LEN" else None,
        superficie=sup, trecho=v("Codigo_SNV"))


class Via(Fontes, Rural, Urbano, Malha, Transportes, Conferencia):
    """Uma tarefa: uma área, uma imagem, uma camada de destino. O estado fica na pasta."""

    _busca = staticmethod(_busca)

    def __init__(self, pasta, escala=None, teste=False):
        """teste=True libera o Google Satellite, só para teste e exemplo; fica registrado na tarefa e no relatório."""
        self.pasta = os.path.abspath(pasta)
        os.makedirs(self.pasta, exist_ok=True)
        self.par = _json("parametros.json")
        self.escala = escala or self.par["escala_padrao"]
        self.modelos = _json("modelo_via.json")
        self.modelos_t = _json("modelo_transportes.json")
        self.est = dict(area=None, crs=None, imagem=None, destino=None, modelo="2.0", vistas={}, registro=[],
                        excluidas=[], excluidas_t=[], rodovias=None, exclui_ids=[], teste=False, referencias=[],
                        divergencias=[], dispensadas={})
        self.rede = Rede()
        self._ler()
        if teste:
            self.est["teste"] = True

    # ============================================================== estado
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
        if not l and re.search(r"[\\/]|\.\w{2,5}$", str(ref)):  # veio o caminho do arquivo em vez do nome da camada
            alvo = os.path.normcase(os.path.abspath(str(ref)))
            l = [c for c in p.mapLayers().values() if os.path.normcase(os.path.abspath(c.source().split("|")[0])) == alvo]
        if len(l) == 1 or l and p.mapLayersByName(ref):
            return l[0]
        raise ValueError(f"Camada não encontrada no projeto: {ref}. Abertas: " + ", ".join(sorted(c.name() for c in p.mapLayers().values())[:30]))

    def _tr(self, de, para):
        return QgsCoordinateTransform(QgsCoordinateReferenceSystem(de) if isinstance(de, str) else de,
                                      QgsCoordinateReferenceSystem(para) if isinstance(para, str) else para, QgsProject.instance())

    # ============================================================ preparo
    def criar_banco(self, caminho, modelo="2.0"):
        """Cria um GeoPackage com infra_via_deslocamento_l, as demais classes de transporte, moldura e revisão, na EDGV Topo, e carrega no projeto."""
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
        transp = self.modelos_t[modelo]["classes"]
        planos += [(n, getattr(QgsWkbTypes.Type, k["geometria"]), ident + [(a["nome"], a["tipo"]) for a in k["atributos"]]) for n, k in transp.items()]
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
            if nome == CAMADA or nome in transp:
                self._dominios(c, m if nome == CAMADA else transp[nome])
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

    def definir(self, imagem=None, destino=None, area=None):
        """Diz com que imagem, camada de destino e área trabalhar.

        imagem/destino: nome ou id da camada. area: [xmin, ymin, xmax, ymax] em graus,
        nome de uma camada de polígono (moldura) ou "tela" (o que está visível).
        """
        if imagem:
            c = self._camada(imagem)
            if not isinstance(c, QgsRasterLayer):
                return dict(erro="A imagem precisa ser uma camada raster do projeto (arquivo local ou WMS).", imagens=self.imagens())
            if e_google(c) and not self.est["teste"]:
                return dict(erro="Google Satellite é só para teste e exemplo. Use a imagem local ou o WMS do projeto.", imagens=self.imagens())
            self.est["imagem"] = c.id()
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
        if not self.est["imagem"]:
            s["falta_imagem"] = "Peça ao operador para abrir a imagem no QGIS (arquivo local ou WMS) e chame definir(imagem=...)."
            s["imagens_no_projeto"] = self.imagens()
        return s

    def imagem_google(self):
        """Só para teste e exemplo: abre o Google Satellite numa tarefa criada com Via(pasta, teste=True)."""
        if not self.est["teste"]:
            return dict(erro="Google Satellite é proibido na produção. Peça ao operador a imagem local ou o WMS.", imagens=self.imagens())
        c = QgsRasterLayer(GOOGLE, "Google Satellite", "wms")
        if not c.isValid():
            return dict(erro="Não foi possível abrir o Google Satellite.")
        QgsProject.instance().addMapLayer(c)
        self.est["imagem"] = c.id()
        self._guardar()
        return dict(camada=c.id())

    def situacao(self):
        """Onde a tarefa está e o que falta."""
        at = self.rede.arestas
        km = sum(comprimento(self.rede.pts(e)) for e in at) / 1000
        j = self.janelas() if self.est["area"] and self.est["crs"] else {}
        return dict(modelo=f'{self.modelo["modelo"]} {self.modelo["versao"]}', escala=self.escala, imagem=self.est["imagem"],
                    destino=self.est["destino"], vias=len(at), km=round(km, 2),
                    janelas=j.get("total"), janelas_por_ver=j.get("por_ver"),
                    atributos_presumidos=sum(1 for r in at.values() if self._presumidos(r)),
                    transportes=len(self.tr), transportes_por_ver=[f"T{i}" for i, r in self.tr.items() if not r["visto"] or self._duvidas_t(r)],
                    transportes_procurados=bool(self.est.get("procurados") or self.tr))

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

    # ============================================================ insumos
    def _osm(self, corpo, b, etiqueta):
        """Resposta do Overpass ou, se ele estiver fora do ar ou bloqueado, da API principal, que serve áreas pequenas."""
        try:
            return json.loads(_busca(OVERPASS, corpo, 40).decode("utf-8")), "Overpass"
        except (RuntimeError, ValueError):
            return self._osm_api(b, etiqueta), "API do OpenStreetMap"

    @staticmethod
    def _osm_api(b, etiqueta, quadro=0.02):
        """Vias que têm a etiqueta; sem etiqueta, tudo o que estiver etiquetado (nós e relações também)."""
        vistos = {}
        nx, ny = max(1, math.ceil(b.width() / quadro)), max(1, math.ceil(b.height() / quadro))
        if nx * ny > 60:
            raise RuntimeError("Área grande demais para a API do OpenStreetMap; use o Overpass ou um arquivo já baixado.")
        for i in range(nx):
            for j in range(ny):
                x, y = b.xMinimum() + b.width() * i / nx, b.yMinimum() + b.height() * j / ny
                u = f"{OSM_API}?bbox={x:.6f},{y:.6f},{x + b.width() / nx:.6f},{y + b.height() / ny:.6f}"
                for e in json.loads(_busca(u).decode("utf-8"))["elements"]:
                    if e["type"] in ("node", "way") or not etiqueta:
                        vistos[(e["type"], e["id"])] = e
        if not etiqueta:
            return dict(elements=list(vistos.values()))
        vias = [e for (t, _), e in vistos.items() if t == "way" and etiqueta in e.get("tags", {})]
        usados = {n for w in vias for n in w["nodes"]}
        return dict(elements=[e for (t, i), e in vistos.items() if t == "node" and i in usados] + vias)

    def _mostra_osm(self, d):
        nos = {e["id"]: e for e in d["elements"] if e["type"] == "node"}
        fs = []
        for w in d["elements"]:
            if w["type"] != "way":
                continue
            pts = [QgsPointXY(nos[n]["lon"], nos[n]["lat"]) for n in w["nodes"] if n in nos]
            if len(pts) > 1:
                t = w.get("tags", {})
                fs.append((QgsGeometry.fromPolylineXY(pts), [str(w["id"]), t.get("highway"), t.get("name"), t.get("ref"), t.get("lanes"),
                                                             t.get("oneway"), t.get("surface")]))
        self._memoria(OSM_REF, "LineString", "EPSG:4326", ["osm_id", "highway", "name", "ref", "lanes", "oneway", "surface"], fs, "#ffd400", 0.4)
        c = collections.Counter(w.get("tags", {}).get("highway") for w in d["elements"] if w["type"] == "way")
        return dict(vias_osm=len(fs), por_classe=dict(c.most_common()), data=d.get("osm3s", {}).get("timestamp_osm_base"))

    def camadas_dnit(self, filtro="rodovia|snv"):
        """Lista as camadas do GeoServer do DNIT cujo nome ou título combina com o filtro."""
        x = _busca(DNIT_WFS + "?service=WFS&version=2.0.0&request=GetCapabilities").decode("utf-8", "replace")
        l = re.findall(r"<FeatureType[^>]*>.*?<Name>(.*?)</Name>.*?<Title>(.*?)</Title>", x, re.S)
        return dict(camadas=[a for a in l if re.search(filtro, " ".join(a), re.I)][:80], total=len(l))

    def baixar_dnit(self, camada=DNIT_SNV, folga=1000):
        """Baixa do servidor do DNIT o trecho do Sistema Nacional de Viação na área, só na versão mais nova.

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
            self.est["dnit"] = "consultado, sem resposta do servidor"
            self._guardar("baixar_dnit", erro=str(x)[:200])
            return dict(erro=f"O servidor do DNIT não respondeu ({x}).", abra_no_navegador=u.toString(),
                        depois="salve como .geojson e chame usar_dnit(caminho)")
        arq = self._arq("rodovias_" + re.sub(r"\W", "_", camada) + ".geojson")
        with open(arq, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        return self.usar_dnit(arq)

    def usar_dnit(self, arquivo):
        """Abre um arquivo do SNV (geojson, shp, gpkg) e deixa só a versão mais nova, pois a camada guarda todas."""
        c = QgsVectorLayer(arquivo, "DNIT SNV", "ogr")
        if not c.isValid():
            return dict(erro=f"Não consegui abrir {arquivo}.")
        nomes, versao = c.fields().names(), None
        if "Versao_SNV" in nomes and c.featureCount():
            versao = max(str(x) for x in c.uniqueValues(nomes.index("Versao_SNV")))
            c.setSubsetString(f"\"Versao_SNV\" = '{versao}'")
        n = c.featureCount()
        self.est["dnit"] = f"SNV {versao or ''}: {n} trechos na área".replace("  ", " ")
        self._guardar("usar_dnit", feicoes=n)
        if n:
            c.setName(f"DNIT SNV {versao or ''}".strip())
            QgsProject.instance().addMapLayer(c)
        ex = {k: str(_limpo(v) or "") for k, v in next(c.getFeatures()).attributeMap().items()} if n else {}
        return dict(camada=c.id() if n else None, feicoes=n, versao=versao, campos=ex,
                    proximo="rodovias_da_fonte(camada)" if "Codigo_BR" in nomes else "rodovias_da_fonte(camada, campo_sigla=...)")

    def montar_rede(self, camada, fonte, campos=None):
        """Monta a rede inicial com as linhas de uma base oficial ou carta vetorial aberta no projeto; depois ela é ajustada à imagem.

        fonte: "oficial: órgão e ano" ou "carta: nome e ano". campos traduz os campos da camada para as chaves
        highway, name, ref, surface, lanes, oneway, bridge, tunnel. Ex.: {"name": "NOME", "ref": "SIGLA"}.
        Camada do OpenStreetMap é recusada: ele serve de consulta e a via é desenhada sobre a imagem.
        """
        erro = fonte_invalida(fonte)
        if erro:
            return erro
        c = self._camada(camada)
        if e_osm(c) or nivel(fonte) not in (OFICIAL, CARTA):
            return dict(erro="Só base oficial ou carta entra como rede inicial. Dado não oficial, como o OpenStreetMap, é consulta: desenhe com desenhar().")
        outros, n_outros = self.rede.outros, self.rede.n_outros
        self.rede = Rede()
        self.rede.outros, self.rede.n_outros = outros, n_outros
        area = self._area()
        fora = collections.Counter()
        t = self._tr(c.crs(), self.est["crs"])
        campos = campos or {}
        pos, chave, vias = {}, {}, []
        ret = QgsFeatureRequest().setFilterRect(self._tr(self.est["crs"], c.crs()).transformBoundingBox(area.boundingBox()))
        for f in c.getFeatures(ret):
            g = QgsGeometry(f.geometry())
            g.transform(t)
            tags = {k: str(f[v]) for k, v in campos.items() if _limpo(f[v]) not in (None, "")}
            tags.setdefault("highway", "road")
            if tags.get("oneway") in ("F", "B", "T"):
                tags["oneway"] = "yes" if tags["oneway"] == "F" else "no"
            for parte in (g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]):
                ids = []
                for p in parte:
                    k = (round(p.x(), 1), round(p.y(), 1))
                    if k not in chave:
                        chave[k] = len(chave)
                        pos[chave[k]] = (p.x(), p.y())
                    ids.append(chave[k])
                vias.append((ids, tags, f.id()))
        uteis = []
        for ns, tags, wid in vias:
            r = A.das_etiquetas(tags, self.modelo, fonte)
            if r is None:
                fora[tags.get("highway")] += 1
                continue
            if tags.get("oneway") == "-1":
                ns = ns[::-1]
            if len(ns) > 1:
                uteis.append((ns, r, wid))
        uso = collections.Counter(n for ns, _, _ in uteis for n in set(ns))
        for ns, _, _ in uteis:
            uso[ns[0]] += 1
            uso[ns[-1]] += 1
            if len(ns) != len(set(ns)):  # anel
                for n in ns:
                    if ns.count(n) > 1:
                        uso[n] += 1
        mapa = {}

        def no(n):
            if n not in mapa:
                mapa[n] = self.rede.novo_no(pos[n])
            return mapa[n]
        for ns, (at, fo, ex), wid in uteis:
            ini = 0
            for i in range(1, len(ns)):
                if uso[ns[i]] > 1 or i == len(ns) - 1:
                    self.rede.nova_aresta(no(ns[ini]), no(ns[i]), [pos[k] for k in ns[ini + 1:i]], at, fo, origem=f"oficial:{wid}", visto=False, **ex)
                    ini = i
        # sobra 150 m além da moldura: o corte exato vem depois do ajuste, para nenhuma via ficar aquém dela
        # e para a pista dupla que corre junto à moldura ter as duas pistas
        self._recorta(area.buffer(150, 4))
        self.est["cortar"] = True
        self.rede.remove_minimas(self.minimo("raio_topologia_mm"))
        self.rede.limpa_nos()
        for a, b, _ in self.rede.cruzamentos_sem_no():  # ponte que passa sobre outra via é viaduto
            for e in (a, b):
                if self.rede.arestas[e]["at"].get("tipo_elemento_viario") == 203:
                    self.rede.arestas[e]["at"]["tipo_elemento_viario"] = 302
        for e, r in self.rede.arestas.items():  # trecho que só tinha o nome da obra recebe o da via em que está
            if r.pop("sem_nome_da_via", None):
                nomes = self._nome_vizinho(e)
                if len(nomes) == 1:
                    r["at"]["nome"], r["fonte"]["nome"] = nomes.pop(), fonte
        self.est["vistas"] = {}
        self._registra_fonte(c, fonte, 16.0)
        self._guardar("montar_rede", camada=c.name(), fonte=fonte, vias=len(self.rede.arestas))
        return dict(vias=len(self.rede.arestas), nos=len(self.rede.nos), fora_da_subfase=dict(fora),
                    servico_a_decidir=[e for e, r in self.rede.arestas.items() if r.get("classe_fonte") == "service"][:60])

    def _nome_vizinho(self, e):
        """Nomes das vias que continuam esta, com a mesma sigla, passando por outras obras sem nome."""
        g, sigla, vistos, fila, nomes = self.rede.liga(), self.rede.arestas[e]["at"].get("sigla"), {e}, [e], set()
        while fila:
            r = self.rede.arestas[fila.pop()]
            for k, _ in g[r["a"]] + g[r["b"]]:
                q = self.rede.arestas[k]["at"]
                if k in vistos or q.get("sigla") != sigla:
                    continue
                vistos.add(k)
                if q.get("nome"):
                    nomes.add(q["nome"])
                elif q.get("tipo_elemento_viario") != A.NAO_APLICA:
                    fila.append(k)
        return nomes

    def _recorta(self, area):
        """Corta na moldura; o ponto de corte vira nó marcado como borda."""
        r = self.rede
        for e in list(r.arestas):
            g = QgsGeometry.fromPolylineXY([QgsPointXY(*p) for p in r.pts(e)])
            if area.contains(g):
                continue
            c = g.intersection(area)
            if g.length() - c.length() < .01:              # só encosta na moldura: cortar de novo trocaria o número da via
                continue
            a = r.arestas.pop(e)
            if c.isEmpty() or c.type() != QgsWkbTypes.GeometryType.LineGeometry:
                continue
            for parte in (c.asMultiPolyline() if c.isMultipart() else [c.asPolyline()]):
                p = [(q.x(), q.y()) for q in parte]
                pontas = [(math.dist(p[0], r.nos[a[k]]), a[k]) for k in "ab"]
                pontas2 = [(math.dist(p[-1], r.nos[a[k]]), a[k]) for k in "ab"]
                n1 = min(pontas)[1] if min(pontas)[0] < 0.01 else r.novo_no(p[0])
                n2 = min(pontas2)[1] if min(pontas2)[0] < 0.01 else r.novo_no(p[-1])
                r.nova_aresta(n1, n2, p[1:-1], a["at"], a["fonte"], **{k: v for k, v in a.items() if k not in ("a", "b", "meio", "at", "fonte")})

    def juntar_pistas(self, exceto=()):
        """Pistas duplas a menos de 2 mm (50 m em 1:25.000) viram um eixo, com nr_pistas 2 e canteiro.

        exceto: nomes de vias que devem continuar com um eixo por pista, como avenida com canal ou
        ferrovia no meio (o eixo central cairia em cima do curso d'água ou do trilho).
        """
        exceto = [A.nome_proprio(n) for n in ([exceto] if isinstance(exceto, str) else exceto)]
        obras = {e: (r["at"], r["fonte"], self.rede.pts(e)) for e, r in self.rede.arestas.items()
                 if r.get("mao_unica") and r["at"].get("tipo_elemento_viario") not in (None, A.NAO_APLICA)}
        feitos = self.rede.junta_pistas(self.minimo("separacao_eixos_mm"), exceto=exceto)
        ids = []
        for grupo in feitos:
            for e in grupo:
                r = self.rede.arestas.get(e)
                if not r:
                    continue
                r["mao_unica"] = False
                r["at"].update(nr_pistas="2", canteiro_divisorio=1)
                r["fonte"].update(nr_pistas="agente", canteiro_divisorio="agente")
                if r.get("faixas_fonte"):
                    r["at"]["nr_faixas"], r["fonte"]["nr_faixas"] = str(r["faixas_fonte"]), r["fonte"].get("nr_faixas", "agente")
                else:
                    r["at"]["nr_faixas"], r["fonte"]["nr_faixas"] = "4", "padrao"
                ids.append(e)
        ids += self._devolve_obras([o for e, o in obras.items() if e not in self.rede.arestas], ids)
        self._guardar("juntar_pistas", eixos=len(ids), exceto=exceto)
        return dict(eixos=len(ids), ids=ids, sobraram_mao_unica=sum(1 for r in self.rede.arestas.values() if r.get("mao_unica")))

    def _devolve_obras(self, obras, eixos):
        """Ponte, viaduto e túnel das pistas que viraram um eixo: marca no eixo o trecho que as duas pistas cobriam."""
        eixos, novos, grupos = set(eixos), [], []
        for o in sorted(obras, key=lambda o: -comprimento(o[2])):
            meio = ponto_em(o[2], comprimento(o[2]) / 2)[0]
            g = next((g for g in grupos if g[0][0]["tipo_elemento_viario"] == o[0]["tipo_elemento_viario"] and
                      projeta(meio, g[0][2])[0] <= self.minimo("separacao_eixos_mm")), None)
            g.append(o) if g else grupos.append([o])
        for g in grupos:
            def perto(q):
                return min(((projeta(q, self.rede.pts(e))[0], e) for e in eixos if e in self.rede.arestas), default=(1e9, None))
            ref = g[0][2]
            u = np.subtract(ref[-1], ref[0]) / max(1e-6, math.dist(ref[0], ref[-1]))
            pontas = [q for o in g for q in (o[2][0], o[2][-1])]
            a, b = min(pontas, key=lambda q: float(np.dot(q, u))), max(pontas, key=lambda q: float(np.dot(q, u)))
            if max(perto(a)[0], perto(b)[0]) > self.minimo("separacao_eixos_mm"):
                continue
            for q in (a, b):
                es = self.rede.divide(perto(q)[1], q)[1]
                novos += [e for e in es if e not in eixos]
                eixos |= set(es)
            ta, tb = float(np.dot(a, u)), float(np.dot(b, u))
            for e in eixos & set(self.rede.arestas):
                p = self.rede.pts(e)
                m = ponto_em(p, comprimento(p) / 2)[0]
                if ta < float(np.dot(m, u)) < tb and min(projeta(m, o[2])[0] for o in g) <= self.minimo("separacao_eixos_mm"):
                    for k in ("tipo_elemento_viario", "nome_elemento_viario", "material_construcao_elemento_viario", "gabarito_vertical", "largura"):
                        if k in g[0][0]:
                            self.rede.arestas[e]["at"][k] = g[0][0][k]
                            self.rede.arestas[e]["fonte"][k] = g[0][1].get(k, "padrao")
        return novos

    def rodovias_da_fonte(self, camada, campo_sigla=None, fonte="dnit", campo_uf=None, distancia=40.0, concessionaria=None):
        """Passa a sigla e a jurisdição da fonte oficial para as vias que correm junto dela.

        A geometria da fonte oficial não é copiada: ela costuma estar deslocada. campo_uf serve para
        rodovia estadual cujo código venha sem a sigla do estado. A camada do SNV do DNIT é reconhecida pelos
        campos: a sigla sai de Codigo_BR, Coincidencia_Federal e Estadual_Coincidente, e a administração e o
        revestimento saem de Administracao e Superficie_Federal. concessionaria: o DNIT diz que há concessão, mas
        não de quem; passe o nome atual, conferido, em {"BR-163": "nome"}.
        """
        c, erro = self._camada(camada), fonte_invalida(fonte)
        if erro or e_osm(c):
            return erro or dict(erro="Camada do OpenStreetMap: use a base do DNIT, do estado ou do IBGE.")
        snv = campo_sigla is None
        if snv and "Codigo_BR" not in c.fields().names():
            return dict(erro="A camada não é o SNV do DNIT; diga o campo da sigla em campo_sigla.", campos=c.fields().names())
        concessionaria = concessionaria or {}
        t = self._tr(c.crs(), self.est["crs"])
        linhas = []
        caixa = self._area().boundingBox().buffered(distancia)
        for f in c.getFeatures():
            extra = {}
            if snv:
                sg, extra = _snv(f)
                if extra["superficie"] == "PLA":  # só planejada, não existe no terreno
                    continue
            else:
                sg = str(_limpo(f[campo_sigla]) or "")
                if campo_uf and re.fullmatch(r"\s*\d{1,3}\s*", sg):
                    sg = f"{f[campo_uf]}-{int(sg):03d}"
            sg = A.siglas(sg)
            if not sg:
                continue
            g = QgsGeometry(f.geometry())
            g.transform(t)
            if not g.boundingBox().intersects(caixa):
                continue
            linhas.append((g, sg, extra))
        achou = collections.defaultdict(set)
        dados = {}
        for e in self.rede.arestas:
            p = self.rede.pts(e)
            L = comprimento(p)
            for g, sg, extra in linhas:
                n, ok = 7, 0
                for k in range(n):
                    q, ang = ponto_em(p, L * k / (n - 1))
                    pt = QgsPointXY(*q)
                    d2, perto, _, _ = g.closestSegmentWithContext(pt)
                    if d2 < 0 or d2 > distancia ** 2:
                        continue
                    s = g.lineLocatePoint(QgsGeometry.fromPointXY(pt))
                    a2 = math.pi / 2 - g.interpolateAngle(s)
                    ok += abs(math.cos(ang - a2)) > 0.9
                if ok >= 5:
                    achou[e] |= set(sg)
                    dados[e] = extra
        # rua marginal e alça correm junto da rodovia, mas não são ela
        eixo = [e for e in achou if self.rede.arestas[e].get("classe_fonte") in ("motorway", "trunk") or self.rede.arestas[e]["at"]["tipo"] == 2]
        fora = []
        for e in list(achou):
            r, p = self.rede.arestas[e], self.rede.pts(e)
            m = ponto_em(p, comprimento(p) / 2)[0]
            if r["at"]["tipo"] == 7 or (e not in eixo and any(3 < projeta(m, self.rede.pts(k))[0] < 1.5 * distancia for k in eixo)):
                fora.append(e)
                del achou[e]
        sem_nome = set()
        for e, sg in achou.items():
            r = self.rede.arestas[e]
            sg = sorted(sg, key=lambda s: (not s.startswith("BR"), s))
            x = dados[e]
            nv = dict(tipo=2 if r["at"]["tipo"] not in (4, 7) else r["at"]["tipo"], sigla=";".join(sg), jurisdicao=1 if sg[0].startswith("BR") else 2)
            if x.get("administracao"):
                nv["administracao"] = x["administracao"]
            if x.get("revestimento"):
                nv["revestimento"] = x["revestimento"]
            self._atribui(e, nv, fonte)
            if x.get("administracao") == 7:
                quem = next((concessionaria[s] for s in sg if s in concessionaria), None)
                if quem:
                    self._atribui(e, dict(concessionaria=quem), "informado")
                else:
                    sem_nome.add(sg[0])
            r["oficial"] = x
        self._registra_fonte(c, f"oficial: {fonte}" if fonte == "dnit" else fonte, 60.0)
        self._guardar("rodovias_da_fonte", camada=c.name(), vias=len(achou))
        return dict(linhas_da_fonte=len(linhas), vias=len(achou), siglas=dict(collections.Counter(";".join(sorted(s)) for s in achou.values())),
                    ids=sorted(achou)[:80], falta_concessionaria=sorted(sem_nome), marginais_e_alcas_sem_sigla=fora,
                    aviso="Confira na imagem se a sigla ficou na pista certa." if achou else None)

    # ================================================================ visão
    def _lado(self):
        """Lado da janela: 24 mm na carta (600 m em 1:25.000, 1,2 km em 1:50.000), sem passar da resolução da imagem."""
        if self.est.get("lado"):
            return self.est["lado"]
        lado = self.minimo("janela_mm")
        if self.est["imagem"]:
            with contextlib.suppress(Exception):
                c = self._camada(self.est["imagem"])
                p = c.rasterUnitsPerPixelX()
                p *= 111320 if c.crs().isGeographic() else math.cos(math.radians(self._centro_graus()[1])) if c.crs().authid() == "EPSG:3857" else 1
                if c.providerType() == "gdal" and p > 0:
                    lado = max(lado, 300 * p)
        return round(lado, -1)

    def _centro_graus(self):
        c = QgsGeometry.fromWkt(self.est["area"]).centroid().asPoint()
        return c.x(), c.y()

    def janelas(self, lado=None):
        """Quadros que cobrem a área, para desenhar. lado em metros troca o padrão, que segue a escala e a imagem."""
        lado = lado or self._lado()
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
        """Monta a vista com os quadros de uma camada XYZ (Google e afins), baixados aqui mesmo.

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
        try:
            P.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            for (i, j), b in zip(lista, dados):
                g = QImage.fromData(b)
                if g.isNull():
                    return None
                o, a, c = tela(i * d - mundo, mundo - j * d), tela((i + 1) * d - mundo, mundo - j * d), tela(i * d - mundo, mundo - (j + 1) * d)
                w, h = g.width(), g.height()
                P.setTransform(QTransform((a.x() - o.x()) / w, (a.y() - o.y()) / w, (c.x() - o.x()) / h, (c.y() - o.y()) / h, o.x(), o.y()))
                P.drawImage(QRectF(-0.5, -0.5, w + 1, h + 1), g, QRectF(0, 0, w, h))
        finally:
            P.end()  # pintor aberto numa imagem já descartada derruba o QGIS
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
            if all(isinstance(c, QgsRasterLayer) for c in camadas):
                job = QgsMapRendererParallelJob(ms)
                job.start()
                job.waitForFinished()
                q = job.renderedImage().convertToFormat(QImage.Format.Format_RGB32)
            else:  # estilo com is_selected(), comum nos da DSG, trava para sempre se desenhado noutra linha de execução
                q = QImage(px, px, QImage.Format.Format_RGB32)
                q.fill(QColor("white"))
                P = QPainter(q)
                QgsMapRendererCustomPainterJob(ms, P).renderSynchronously()
                P.end()
            t = np.frombuffer(q.constBits().asstring(q.sizeInBytes()), dtype=np.uint32)[::7] & 0xFFFFFF
            branco = float((t == 0xFFFFFF).mean())
            if branco < 0.02 or all(c.providerType() != "wms" for c in camadas):  # quadro que não chegou pela rede fica branco: tenta de novo
                break
            time.sleep(0.4 * (tentativa + 1))
        else:
            self.imagem_incompleta = True
        return q

    def ver(self, janela=None, centro=None, lado=None, vetor=True, ids=True, px=1200, extra=None, limpa_ao_lado=False, arquivo=None):
        """Desenha a imagem com a rede por cima e devolve o PNG para o agente OLHAR.

        janela: código de janelas(); ou centro=(x, y) em UTM e lado em metros.
        As réguas trazem pixels de 100 em 100; use os pixels nas outras funções junto com o nome da vista.
        extra: camadas a mais, por nome (ex.: "IBGE faces de logradouros 2022"). limpa_ao_lado põe a imagem sem vetor à esquerda.
        """
        lado = lado or self._lado()
        if janela:
            j = self.janelas(self._lado())["centros"]
            if janela not in j:
                return dict(erro=f"Janela {janela} não existe.")
            centro = j[janela]
        if OSM_REF in (extra or []):
            return dict(erro="O OpenStreetMap não vai para a tela em que se desenha. Use osm_perto() ou varrer().")
        im = self._imagem()
        base = self._render(centro[0], centro[1], lado, px, [self._camada(c) for c in (extra or [])] + [im])
        if janela and vetor:
            self.est["vistas"].setdefault(janela, "aberta")
        nome = arquivo or ("vista_" + (janela or f"{centro[0]:.0f}_{centro[1]:.0f}_{lado:.0f}"))
        esc = px / lado

        def tela(p):
            return QPointF((p[0] - centro[0] + lado / 2) * esc, (centro[1] + lado / 2 - p[1]) * esc)
        tot = QImage(px * (2 if limpa_ao_lado else 1), px, QImage.Format.Format_RGB32)
        P = QPainter(tot)
        try:
            P.setRenderHint(QPainter.RenderHint.Antialiasing)
            if limpa_ao_lado:
                P.drawImage(0, 0, base)
                P.translate(px, 0)
                P.setClipRect(QRectF(0, 0, px, px))
            P.drawImage(0, 0, base)
            dentro, outros = [], {}
            P.setFont(QFont("Arial", 11, QFont.Weight.Bold))
            if vetor:
                meia = lado / 2
                visiveis = []
                for e, r in self.rede.arestas.items():
                    p = self.rede.pts(e)
                    if max(q[0] for q in p) < centro[0] - meia or min(q[0] for q in p) > centro[0] + meia or \
                            max(q[1] for q in p) < centro[1] - meia or min(q[1] for q in p) > centro[1] + meia:
                        continue
                    cor = "#ff2020" if r["at"].get("tipo_elemento_viario") in OBRAS else "#ff2fd0" if r["at"].get("tipo") in (2, 4, 7) else "#00e5ff" if r["at"].get("canteiro_divisorio") == 1 else "#ffe600"
                    P.setPen(QPen(QColor(cor), 2))
                    P.drawPolyline(QPolygonF([tela(q) for q in p]))
                    visiveis.append((e, p))
                P.setPen(QPen(QColor("#ff0000"), 1))
                for i, q in self.rede.nos.items():
                    if abs(q[0] - centro[0]) <= meia and abs(q[1] - centro[1]) <= meia:
                        P.drawEllipse(tela(q), 3, 3)
                for e, p in visiveis:
                    # etiqueta no trecho visível
                    L = comprimento(p)
                    am = [ponto_em(p, L * k / 20)[0] for k in range(21)]
                    am = [q for q in am if abs(q[0] - centro[0]) < meia * .96 and abs(q[1] - centro[1]) < meia * .96]
                    if not am:
                        continue
                    dentro.append(e)
                    if ids:
                        t = tela(am[len(am) // 2])
                        w = 9 * len(str(e)) + 6
                        P.fillRect(QRectF(t.x() - w / 2, t.y() - 9, w, 18), QColor(0, 0, 0, 170))
                        P.setPen(QColor("white"))
                        P.drawText(QRectF(t.x() - w / 2, t.y() - 9, w, 18), int(Qt.AlignmentFlag.AlignCenter), str(e))
                outros = self._desenha_t(P, tela, centro, meia, ids)
            P.setFont(QFont("Arial", 8))
            for k in range(100, px, 100):
                for a, b, r in ((QPointF(k, 0), QPointF(k, 10), QRectF(k - 20, 10, 40, 14)), (QPointF(0, k), QPointF(10, k), QRectF(12, k - 7, 32, 14))):
                    P.setPen(QPen(QColor("white"), 2))
                    P.drawLine(a, b)
                    P.fillRect(r, QColor(0, 0, 0, 130))
                    P.drawText(r, int(Qt.AlignmentFlag.AlignCenter), str(k))
        finally:
            P.end()  # pintor aberto numa imagem já descartada derruba o QGIS
        png = self._arq(nome + ".png")
        tot.save(png)
        self.est.setdefault("vista", {})[nome] = [centro[0], centro[1], lado, px]
        with open(self._arq("estado.json"), "w", encoding="utf-8") as f:
            json.dump(self.est, f, ensure_ascii=False, indent=1)
        linhas = {}
        for e in dentro:
            r = self.rede.arestas[e]
            a = r["at"]
            linhas[e] = [a.get("nome"), f't{a["tipo"]} rev{a["revestimento"]} fx{a["nr_faixas"]} pi{a["nr_pistas"]} ct{a["canteiro_divisorio"]}',
                         round(comprimento(self.rede.pts(e))), "?" + ",".join(self._presumidos(r)) if self._presumidos(r) else ""]
        return dict(png=png, vista=nome, metros_por_pixel=round(lado / px, 3), vias=linhas, **(dict(transportes=outros) if outros else {}))

    def ver_nos(self, janela=None, nos=None, pagina=1, lado=70.0, colunas=4, linhas=4, px=330):
        """Painel com um quadro por nó (cruzamento, mudança de direção ou ponta), para conferir a posição.

        É o jeito mais preciso e barato de ajustar: olhe cada quadro e diga em mover_nos() em que pixel
        DO QUADRO está o centro do cruzamento. O círculo vermelho mostra onde o nó está agora (o meio do quadro).
        """
        g = self.rede.liga()
        if nos is None:
            nos = [n for n, l in g.items() if len(l) != 2]
            if janela:
                L = self._lado()
                c = self.janelas(L)["centros"][janela]
                nos = [n for n in nos if abs(self.rede.nos[n][0] - c[0]) <= L / 2 and abs(self.rede.nos[n][1] - c[1]) <= L / 2]
            nos.sort(key=lambda n: (-round(self.rede.nos[n][1] / 60), self.rede.nos[n][0]))
        k = colunas * linhas
        lote = nos[(pagina - 1) * k: pagina * k]
        im = self._imagem()
        alto = px * math.ceil(len(lote) / colunas)
        tot = QImage(px * colunas, max(alto, px), QImage.Format.Format_RGB32)
        tot.fill(QColor("black"))
        P = QPainter(tot)
        try:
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
                    P.setPen(QPen(QColor("#00e5ff" if r["at"].get("canteiro_divisorio") == 1 else "#ffe600"), 1.5))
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
        finally:
            P.end()  # pintor aberto numa imagem já descartada derruba o QGIS
        png = self._arq(f"nos_{janela or 'lista'}_{pagina}.png")
        tot.save(png)
        self.est["painel"] = dict(lado=lado, px=px, nos={str(n): self.rede.nos[n] for n in lote})
        with open(self._arq("estado.json"), "w", encoding="utf-8") as f:
            json.dump(self.est, f, ensure_ascii=False, indent=1)
        return dict(png=png, nos=lote, paginas=math.ceil(len(nos) / k), metros_por_pixel=round(lado / px, 3))

    def ver_faixas(self, ids=None, pagina=1, por_nome=1, lado=38.0, colunas=5, linhas=4, px=330):
        """Painel com um quadro ampliado (cerca de 0,12 m/px, sem vetor) por trecho, para contar faixas e pistas
        e ver o revestimento. Sem ids, pega só onde a janela não basta: rodovia, avenida e via com canteiro, o trecho mais longo de cada nome."""
        if ids is None:
            grupos = {}
            for e, r in self.rede.arestas.items():
                if r["at"].get("tipo") != 2 and r["at"].get("canteiro_divisorio") != 1 and not str(r["at"].get("nome") or "").startswith(("Avenida", "Rodovia")):
                    continue
                grupos.setdefault(r["at"].get("nome"), []).append((-comprimento(self.rede.pts(e)), e))
            ids = [e for n in sorted(grupos, key=str) for _, e in (sorted(grupos[n])[:5] if n is None else sorted(grupos[n])[:por_nome])]
        k = colunas * linhas
        lote = ids[(pagina - 1) * k: pagina * k]
        im = self._imagem()
        tot = QImage(px * colunas, px * max(1, math.ceil(len(lote) / colunas)), QImage.Format.Format_RGB32)
        tot.fill(QColor("black"))
        P = QPainter(tot)
        try:
            P.setFont(QFont("Arial", 9, QFont.Weight.Bold))
            for i, e in enumerate(lote):
                ox, oy, p = (i % colunas) * px, (i // colunas) * px, self.rede.pts(e)
                alvo, a = 0.35 * comprimento(p), 0.0
                for q, t in zip(p, p[1:]):  # fora do cruzamento, onde a faixa pintada aparece
                    d = math.dist(q, t)
                    if d and a + d >= alvo:
                        f = (alvo - a) / d
                        c = (q[0] + (t[0] - q[0]) * f, q[1] + (t[1] - q[1]) * f)
                        break
                    a += d
                P.drawImage(ox, oy, self._render(c[0], c[1], lado, px, [im]))
                P.fillRect(QRectF(ox, oy, 230, 17), QColor(0, 0, 0))
                P.setPen(QColor("#ffe600"))
                P.drawText(QRectF(ox + 3, oy, 227, 17), int(Qt.AlignmentFlag.AlignVCenter), f"{e} {self.rede.arestas[e]['at'].get('nome') or 'sem nome'}")
        finally:
            P.end()  # pintor aberto numa imagem já descartada derruba o QGIS
        png = self._arq(f"faixas_{pagina}.png")
        tot.save(png)
        return dict(png=png, vias=lote, paginas=math.ceil(len(ids) / k), metros_por_pixel=round(lado / px, 3))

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
        """Pixel da vista -> UTM. Sem vista, p já é UTM."""
        if not vista:
            return (float(p[0]), float(p[1]))
        x, y, lado, px = self.est["vista"][vista]
        return (x - lado / 2 + p[0] * lado / px, y + lado / 2 - p[1] * lado / px)

    def marcar_vista(self, janelas, observacao=""):
        """Registra que o agente olhou a janela com os vetores já ajustados e aprovou."""
        for j in [janelas] if isinstance(janelas, str) else janelas:
            self.est["vistas"][j] = observacao or "conferida"
        self._guardar()
        return self.janelas(self._lado()) | dict(centros=None)

    # =============================================================== ajuste
    def _perfis(self, ids=None, alcance=14.0, mpp=0.3):
        """Mede, na imagem, onde a faixa de rolamento está em relação à linha (perfil transversal).

        Processamento de imagem simples (médias ao longo da via), sem aprendizado de máquina.
        """
        im = self._imagem()
        ids = [e for e in (ids or self.rede.arestas) if e in self.rede.arestas]
        trechos = []
        for e in ids:
            if self.rede.arestas[e]["at"].get("canteiro_divisorio") == 1:
                continue  # canteiro arborizado engana o perfil; essas acompanham as vizinhas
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
                # rolamento: pouca cor, pouca variação ao longo da via; margem: o contrário
                media = np.median(C, 0)
                custo = np.median(S, 0) / 25 + np.clip(np.median(V, 0), 0, 40) / 12 + np.percentile(np.abs(C - media), 60, axis=0) / 22
                borda = np.abs(np.gradient(media)) / 12
                larguras = (7, 9, 11, 14)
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

    def centrar_na_mata(self, ids, alcance=14.0, larguras=(5.0, 24.0), mpp=0.4):
        """Leva a via para o meio da faixa de asfalto ou terra cercada de vegetação (serra, mata, rodovia rural).

        Separa o rolamento do verde pela cor, perfil a perfil, e segue as curvas, onde ajuste_fino erra.
        Trecho coberto pela copa das árvores acompanha os vizinhos. Túnel não entra. Não serve para cidade.
        Conferir com ver() e desfazer() se piorar.
        """
        im = self._imagem()
        T, folga, passo = 260.0, 40.0, 4.0
        px = int((T + 2 * folga) / mpp)
        ids = [e for e in ([ids] if isinstance(ids, int) else ids)
               if self.rede.arestas[e]["at"].get("tipo_elemento_viario") not in (101, 102)]
        quadros, saida, nos = {}, {}, collections.defaultdict(list)
        offs = np.arange(-alcance - 12, alcance + 12.01, mpp)

        def quadro(k):
            if k not in quadros:
                q = self._render((k[0] + .5) * T, (k[1] + .5) * T, T + 2 * folga, px, [im])
                b = q.constBits()
                b.setsize(q.sizeInBytes())
                img = np.frombuffer(bytes(b), np.uint8).reshape(px, q.bytesPerLine() // 4, 4)[:, :px, :3].astype(np.int16)
                verde = 2 * img[:, :, 1] - img[:, :, 0] - img[:, :, 2]
                quadros[k] = (verde < 14) & (img.mean(2) > 75)
            return quadros[k]
        for e in ids:
            p = self.rede.pts(e)
            L = comprimento(p)
            n = max(3, int(L / passo) + 1)
            am = [ponto_em(p, L * i / (n - 1)) for i in range(n)]
            perfis = np.zeros((n, len(offs)))
            for i, (c, an) in enumerate(am):
                k = (int(c[0] // T), int(c[1] // T))
                X, Y = c[0] - np.sin(an) * offs, c[1] + np.cos(an) * offs
                u = np.clip(np.round((X - (k[0] + .5) * T) / mpp + px / 2).astype(int), 0, px - 1)
                w = np.clip(np.round(((k[1] + .5) * T - Y) / mpp + px / 2).astype(int), 0, px - 1)
                perfis[i] = quadro(k)[w, u]
            med = []
            for i in range(n):
                f = np.convolve(perfis[max(0, i - 1):i + 2].mean(0), np.ones(5) / 5, "same") > 0.5
                lim = np.flatnonzero(np.diff(np.r_[0, f.astype(int), 0]))
                faixas = [((offs[a] + offs[b - 1]) / 2, (b - a) * mpp) for a, b in zip(lim[::2], lim[1::2])]
                faixas = [x for x in faixas if larguras[0] <= x[1] <= larguras[1] and abs(x[0]) <= alcance]
                if faixas:
                    o, l = max(faixas, key=lambda x: min(x[1], 12) - 0.5 * abs(x[0]))
                    med.append((i * L / (n - 1), o, l))
            if len(med) < 3:
                saida[e] = dict(medidas=len(med), aviso="coberta ou sem contraste; conferir no olho")
                for no, i in ((self.rede.arestas[e]["a"], 0), (self.rede.arestas[e]["b"], -1)):
                    nos[no].append(None)
                continue
            M = np.array(med)
            S = np.linspace(0, L, n)
            D = np.zeros(n)
            for i, q in enumerate(S):
                raio = max(20.0, np.sort(np.abs(M[:, 0] - q))[min(4, len(M) - 1)])
                v = M[np.abs(M[:, 0] - q) <= raio]
                o = np.argsort(v[:, 1])
                ac = np.cumsum(v[o, 2])
                D[i] = v[o, 1][np.searchsorted(ac, ac[-1] / 2)]
            j = 9
            D = np.convolve(np.pad(D, j // 2, mode="edge"), np.ones(j) / j, "valid")
            q = [(c[0] - math.sin(an) * d, c[1] + math.cos(an) * d) for (c, an), d in zip(am, D)]
            saida[e] = dict(medidas=len(med), de=n, desvio_mediano_m=round(float(np.median(D)), 1),
                            maior_m=round(float(np.abs(D).max()), 1), pts=q)
            nos[self.rede.arestas[e]["a"]].append(q[0])
            nos[self.rede.arestas[e]["b"]].append(q[-1])
        bruto = {e: r.pop("pts") for e, r in saida.items() if "pts" in r}
        for no, l in nos.items():
            l = [x for x in l if x]
            if l:
                self.rede.nos[no] = (sum(x[0] for x in l) / len(l), sum(x[1] for x in l) / len(l))
        for e, q in bruto.items():
            r = self.rede.arestas[e]
            a, b = self.rede.nos[r["a"]], self.rede.nos[r["b"]]
            g = QgsGeometry.fromPolylineXY([QgsPointXY(*a)] + [QgsPointXY(*x) for x in q[2:-2]] + [QgsPointXY(*b)]).simplify(0.4)
            r["meio"] = [(x.x(), x.y()) for x in g.asPolyline()][1:-1]
        self._guardar("centrar_na_mata", ids=list(bruto))
        return saida

    # =============================================================== desenho
    def redesenhar(self, id, pontos, vista=None):
        """Troca o traçado de uma via (os extremos dela vão junto, com tudo o que chega neles)."""
        p = [self._coord(q, vista) for q in pontos]
        r = self.rede.arestas[id]
        a, b = self.rede.nos[r["a"]], self.rede.nos[r["b"]]
        if math.dist(p[0], a) + math.dist(p[-1], b) > math.dist(p[-1], a) + math.dist(p[0], b):
            p = p[::-1]
        self.rede.nos[r["a"]], self.rede.nos[r["b"]] = p[0], p[-1]
        r["meio"] = p[1:-1]
        self._guardar("redesenhar", id=id)
        return dict(id=id, comprimento_m=round(comprimento(p), 1))

    def remendar(self, id, pontos, vista=None):
        """Corrige só um pedaço da via: troca o trecho entre o primeiro e o último ponto dados. Os extremos ficam."""
        p = [self._coord(q, vista) for q in pontos]
        l = self.rede.pts(id)
        g = QgsGeometry.fromPolylineXY([QgsPointXY(*q) for q in l])
        # ponto que cai além de uma das pontas da via dobraria a linha sobre ela mesma: fica de fora
        onde = [(g.lineLocatePoint(QgsGeometry.fromPointXY(QgsPointXY(*q))), q) for q in p]
        onde = [x for x in onde if 0.5 < x[0] < g.length() - 0.5]
        if not onde:
            return dict(erro="Os pontos caem além das pontas desta via: confira o número dela na vista.")
        if onde[0][0] > onde[-1][0]:
            onde.reverse()
        p, s = [q for _, q in onde], (onde[0][0], onde[-1][0])
        ac = [0.0]
        for q, r in zip(l, l[1:]):
            ac.append(ac[-1] + math.dist(q, r))
        folga = 12.0
        self.rede.arestas[id]["meio"] = ([q for q, d in zip(l[1:-1], ac[1:-1]) if d < s[0] - folga] + p
                                         + [q for q, d in zip(l[1:-1], ac[1:-1]) if d > s[1] + folga])
        self._guardar("remendar", id=id)
        return dict(id=id, comprimento_m=round(comprimento(self.rede.pts(id)), 1))

    def mover_no(self, de, para, vista=None, tol=6.0):
        """Move um nó (cruzamento ou ponta) e todas as vias que chegam nele."""
        a, b = self._coord(de, vista), self._coord(para, vista)
        d, i = min((math.dist(a, q), i) for i, q in self.rede.nos.items())
        if d > tol:
            return dict(erro=f"Nenhum nó a {tol} m do ponto; o mais próximo está a {d:.1f} m.")
        self.rede.move_nos({i: b})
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

    def desenhar(self, linhas, vista=None, tol=8.0, **atributos):
        """Desenha várias vias de uma vez, cada uma de ponta a ponta, com pontos lidos na imagem. Os cruzamentos ganham nó sozinhos.

        linhas: [[[px, py], ...], ...]. Via que passa em desnível: marque antes a obra, ou desenhe com nova_via e use obra().
        """
        if self._sem_fonte():
            return self._sem_fonte()
        antes, novas = set(self.rede.arestas), []
        for l in linhas:
            r = self.nova_via(l, vista, tol, **atributos)
            if "erro" in r:
                return dict(r, desenhadas=novas)
            novas.append(r["id"])
        self._noda()
        self.rede.remove_minimas(self.minimo("raio_topologia_mm"))
        self.rede.limpa_nos()
        self._guardar("desenhar", linhas=len(linhas))
        return dict(linhas=len(linhas), trechos=sorted(set(self.rede.arestas) - antes))

    def nova_via(self, pontos, vista=None, tol=6.0, fonte="imagem", **atributos):
        """Desenha uma via sobre a imagem. Extremos a até tol metros de uma via são ligados a ela, com nó.

        O traçado e os atributos visuais vêm da imagem; para nome e sigla, use depois atribuir(..., fonte=...).
        """
        p = [self._coord(q, vista) for q in pontos]
        n = []
        for q in (p[0], p[-1]):
            i = self.rede.conecta(q, tol)
            n.append(i if i is not None else self.rede.novo_no(q))
        at = A.padrao(self.modelo, atributos.get("tipo", 5))
        e = self.rede.nova_aresta(n[0], n[1], p[1:-1], at, {k: "padrao" for k in at}, origem="agente", visto=False)
        r = self._atribui(e, atributos, fonte)
        if r:
            del self.rede.arestas[e]
            return r
        self._guardar("nova_via", id=e)
        return dict(id=e, comprimento_m=round(comprimento(self.rede.pts(e)), 1), ligada=[len(self.rede.liga()[i]) > 1 for i in n])

    def ligar_ponta(self, id, tol=6.0):
        """Liga as pontas soltas da via à via mais próxima, com nó, se estiver a até tol metros."""
        g, feitas = self.rede.liga(), []
        for k in "ab":
            n = self.rede.arestas[id][k]
            if len(g.get(n, [])) != 1:
                continue
            r, q = self.rede.arestas.pop(id), self.rede.nos.pop(n)  # para não ligar a via nela mesma
            m = self.rede.conecta(q, tol)
            self.rede.arestas[id], self.rede.nos[n] = r, q
            if m is not None:
                r[k] = m
                feitas.append(k)
        self.rede.limpa_nos()
        self._guardar("ligar_ponta", id=id, ligadas=len(feitas))
        return dict(ligadas=len(feitas))

    def dividir(self, id, ponto, vista=None):
        """Divide a via onde um atributo muda (faixas, canteiro, ponte)."""
        n, es = self.rede.divide(id, self._coord(ponto, vista))
        self._guardar("dividir", id=id)
        return dict(vias=es)

    def _linha(self, e):
        """Traçado arredondado, para a completude saber onde ficava a via retirada."""
        return [[round(x), round(y)] for x, y in self.rede.pts(e)] if e in self.rede.arestas else []

    def excluir(self, ids, motivo):
        """Tira vias que não existem na imagem ou não são desta subfase. O motivo vai para o relatório."""
        for e in [ids] if isinstance(ids, int) else ids:
            linha = self._linha(e)
            r = self.rede.arestas.pop(e, None)
            if r:
                self.est["excluidas"].append(dict(id=e, nome=r["at"].get("nome"), origem=r.get("origem"), motivo=motivo, linha=linha))
        self.rede.limpa_nos()
        self._guardar("excluir", ids=ids, motivo=motivo)
        return dict(vias=len(self.rede.arestas))

    # ============================================================ atributos
    def _confere(self, novos, fonte):
        """Erro de atributo, valor ou fonte, ou None."""
        cod = {a["nome"]: a for a in self.modelo["atributos"]}
        for k, v in novos.items():
            if k not in cod:
                return dict(erro=f"O modelo não tem o atributo {k}.", atributos=list(cod))
            d = cod[k].get("valores")
            if d and str(v) not in d:
                return dict(erro=f"Valor {v} fora do domínio de {k}.", valores=d)
        erro = fonte_invalida(fonte)
        if erro:
            return erro
        escritos = [k for k, v in novos.items() if k not in VISUAIS and v not in (None, "", 0, A.NAO_APLICA)]
        if fonte == "imagem" and escritos:
            return dict(erro=f"{escritos} não se leem na imagem: diga a fonte (oficial, carta, não oficial ou operador).")
        return None

    def _atribui(self, e, novos, fonte):
        erro = self._confere(novos, fonte)
        if erro:
            return erro
        r = self.rede.arestas[e]
        for k, v in novos.items():
            v = A.nome_proprio(v) if k in ("nome", "nome_elemento_viario") else v
            if self._por_fonte(r, k, v, fonte, e):
                r["at"][k] = v
                r["fonte"][k] = fonte
        r["at"] = A.coerencia(r["at"])
        return None

    def atribuir(self, ids, fonte="imagem", **atributos):
        """Preenche atributos e anota a fonte, que o relatório cita.

        fonte: "imagem" (só o que se vê), "oficial: órgão e ano", "carta: nome e ano", "não oficial: OpenStreetMap" ou "operador".
        Fonte de menor peso não troca o valor da de maior: oficial > carta > não oficial. A imagem em uso decide o que se vê nela.
        ids: lista, nome da via ("Avenida Afonso Pena") ou "resto", que preenche só o que ainda está no valor padrão.
        """
        if ids == "resto":  # valor do que a janela mostrou, só onde ninguém preencheu ainda
            n = collections.Counter()
            for e, r in self.rede.arestas.items():
                so = {k: x for k, x in atributos.items() if k in self._presumidos(r)}
                erro = self._atribui(e, so, fonte) if so else None
                if erro:
                    return erro
                n.update(list(so))
            self._guardar("atribuir", ids="resto", atributos=atributos, fonte=fonte)
            return dict(preenchidas=dict(n))
        ids = [ids] if isinstance(ids, int) else self.por_nome(ids) if isinstance(ids, str) else ids
        for e in ids:
            if e not in self.rede.arestas:
                return dict(erro=f"Via {e} não existe.")
            r = self._atribui(e, atributos, fonte)
            if r:
                return r
        self._guardar("atribuir", ids=ids, atributos=atributos, fonte=fonte)
        mant = {e: [k for k in atributos if self.rede.arestas[e]["fonte"].get(k) != fonte] for e in ids}
        return dict(vias=len(ids), mantido_o_de_maior_peso={e: k for e, k in mant.items() if k})

    def duvida(self, ids, texto):
        """Deixa a dúvida escrita na feição (observacao), para o revisor resolver. Não interrompe a extração."""
        for e in [ids] if isinstance(ids, int) else ids:
            if e not in self.rede.arestas:
                return dict(erro=f"Via {e} não existe.")
            self.rede.arestas[e]["observacao"] = f"duvida: {texto}"[:255]
        self._guardar("duvida", ids=ids, texto=texto)
        return dict(duvidas=sum(1 for r in self.rede.arestas.values() if str(r.get("observacao") or "").startswith("duvida:")))

    def confirmar(self, ids, *campos):
        """Diz que o valor que já está lá foi conferido na imagem (sem campos: faixas, pistas, canteiro e revestimento)."""
        campos = campos or ("nr_faixas", "nr_pistas", "canteiro_divisorio", "revestimento")
        ids = [ids] if isinstance(ids, int) else ids
        for e in ids:
            for k in campos:
                f = self.rede.arestas[e]["fonte"]
                f[k] = "imagem" if f.get(k) in (None, "padrao", "imagem") else f[k].split("+")[0] + "+imagem"
        self._guardar("confirmar", ids=ids, campos=campos)
        return dict(vias=len(ids))

    def por_nome(self, nome):
        """Ids das vias com esse nome."""
        return [e for e, r in self.rede.arestas.items() if (r["at"].get("nome") or "").lower() == nome.lower()]

    def _presumidos(self, r):
        """Atributos visuais que ainda estão no valor padrão, sem ninguém ter olhado."""
        if r["at"].get("tipo") in (3, 6):
            return []
        k = [k for k in ("revestimento", "nr_faixas", "nr_pistas", "canteiro_divisorio")
             if r["fonte"].get(k) == "padrao" or k == "revestimento" and "BC250" in str(r["fonte"].get(k))]  # a de 1:250.000 não decide o que a imagem mostra
        if r["at"].get("tipo_elemento_viario") in OBRAS and r["fonte"].get("material_construcao_elemento_viario") in (None, "padrao"):
            k.append("material_construcao_elemento_viario")
        return k

    # ============================================================ validação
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

    def _encontros(self):
        """Pontas que param pouco antes de outra via: (nó, via, distância, ponto de encontro)."""
        alc, certas, out = self.minimo("ponta_solta_min_mm") * .3, self.est.get("pontas_certas", []), []
        for n, e, _, b in self._pontas():
            c = self.rede.nos[n]
            if b or any(math.dist(c, q) < 1 for q in certas):
                continue
            p = self.rede.pts(e)
            p = p[::-1] if self.rede.arestas[e]["a"] == n else p
            u = next((q for q in reversed(p[:-1]) if math.dist(q, c) > 15), p[0])
            d = math.dist(u, c) or 1.0
            fim = (c[0] + (c[0] - u[0]) / d * alc, c[1] + (c[1] - u[1]) / d * alc)
            raio, eu = QgsGeometry.fromPolylineXY([QgsPointXY(*c), QgsPointXY(*fim)]), QgsGeometry.fromPointXY(QgsPointXY(*c))
            melhor = None
            for k in self.rede.arestas:
                if k == e:
                    continue
                g = self._linha_g(k)
                if g.distance(eu) > alc:
                    continue
                x = raio.intersection(g)
                q = (x if not x.isEmpty() else g).nearestPoint(eu).asPoint()
                m, frente = q.distance(QgsPointXY(*c)), not x.isEmpty()
                if (frente or m <= alc / 3) and (melhor is None or (not frente, m) < melhor[0]):  # em frente vale mais que ao lado
                    melhor = ((not frente, m), (q.x(), q.y()))
            if melhor:
                out.append((n, e, melhor[0][1], melhor[1]))
        return out

    def _linha_g(self, e):
        return QgsGeometry.fromPolylineXY([QgsPointXY(*q) for q in self.rede.pts(e)])

    def _recado_pontas(self):
        l = self._encontros()
        return dict(pontas_a_decidir=[f"nó {n}, via {e}: para a {d:.0f} m de outra via" for n, e, d, _ in l][:30],
                    como_decidir="veja ver_pontas(); prolongar(nós) liga, ponta_certa(nós) deixa como está") if l else {}

    def ver_pontas(self, pagina=1):
        """Painel com as pontas soltas dentro da área; primeiro as que param pouco antes de outra via."""
        perto = [n for n, *_ in self._encontros()]
        certas = self.est.get("pontas_certas", [])
        nos = perto + [n for n, _, _, b in self._pontas() if not b and n not in perto and not any(math.dist(self.rede.nos[n], q) < 1 for q in certas)]
        if not nos:
            return dict(pontas=0)
        return dict(self.ver_nos(nos=nos, pagina=pagina, lado=self.minimo("ponta_solta_min_mm") * .6), pontas=len(nos), **self._recado_pontas())

    def prolongar(self, nos):
        """Leva a ponta, em linha reta, até a via que está logo adiante, com cruzamento. Só onde a imagem mostra a continuação."""
        feitas, nao = [], []
        for n in nos if isinstance(nos, (list, tuple, set)) else [nos]:
            x = next((x for x in self._encontros() if x[0] == n), None)
            if x is None:
                nao.append(n)
                continue
            _, e, _, q = x
            r = self.rede.arestas.pop(e)
            m = self.rede.conecta(q, 1.0)
            self.rede.arestas[e] = r
            if m is None:
                nao.append(n)
                continue
            r["meio"] = [self.rede.nos[n]] + list(r["meio"]) if r["a"] == n else list(r["meio"]) + [self.rede.nos[n]]
            r["a" if r["a"] == n else "b"] = m
            feitas.append(n)
        self._noda()
        self.rede.limpa_nos()
        self._guardar("prolongar", nos=feitas)
        return dict(ligadas=feitas, **(dict(sem_via_adiante=nao) if nao else {}))

    def ponta_certa(self, nos):
        """A via termina mesmo ali na imagem."""
        nos = [n for n in (nos if isinstance(nos, (list, tuple, set)) else [nos]) if n in self.rede.nos]
        self.est.setdefault("pontas_certas", []).extend(self.rede.nos[n] for n in nos)
        self._guardar("ponta_certa", nos=nos)
        return dict(certas=len(nos))

    def varrer(self, osm=True):
        """Uma olhada final na área inteira, no maior quadro que a imagem permite, para achar estrada que ficou de fora.

        Números em roxo: lugares onde o IBGE ou o OpenStreetMap têm via e a rede não. São pontos para olhar, não traçado.
        """
        im, aviso = self._imagem(), {}
        if osm and not os.path.exists(self._arq("osm.json")):
            try:
                self.consultar_osm(mostrar=False)
            except (RuntimeError, ValueError, OSError) as x:
                aviso["osm"] = f"sem resposta, siga sem ele: {str(x)[:160]}"
        area, lim, l = self._area(), self.minimo("ponta_solta_min_mm") / 2, []
        for f in (self.completude() or {}).get("fontes", []):
            for x in f["faltam"]:
                if x["m"] >= lim and all(math.dist(x["centro"], y["centro"]) > lim / 2 for y in l):
                    l.append(dict(x, fonte="OpenStreetMap, consulta" if x["id"].startswith("osm") else f["fonte"]))
        l = sorted(l, key=lambda x: (x["fonte"].startswith("Open"), -x["m"]))[:25]
        lado = self._lado()
        with contextlib.suppress(Exception):
            p = im.rasterUnitsPerPixelX() * (111320 if im.crs().isGeographic() else math.cos(math.radians(self._centro_graus()[1])) if im.crs().authid() == "EPSG:3857" else 1)
            if im.providerType() == "gdal" and p > 0:
                lado = max(lado, 1200 * p)
        b = area.boundingBox()
        lado = min(max(lado, 2 * self._lado()), max(b.width(), b.height()) + 100)
        nx, ny, q = math.ceil(b.width() / lado), math.ceil(b.height() / lado), []
        for j in range(ny):
            for i in range(nx):
                x, y = b.xMinimum() + b.width() * (i + .5) / nx, b.yMaximum() - b.height() * (j + .5) / ny
                if not area.intersects(QgsGeometry.fromRect(QgsRectangle(x - lado / 2, y - lado / 2, x + lado / 2, y + lado / 2))):
                    continue
                r = self.ver(centro=(x, y), lado=lado, ids=False, arquivo=f"varredura_{len(q) + 1}")
                m = QImage(r["png"])
                P = QPainter(m)
                try:
                    P.setFont(QFont("Arial", 13, QFont.Weight.Bold))
                    for k, z in enumerate(l, 1):
                        u, v = (z["centro"][0] - x + lado / 2) * 1200 / lado, (y + lado / 2 - z["centro"][1]) * 1200 / lado
                        if 0 <= u < 1200 and 0 <= v < 1200:
                            P.fillRect(QRectF(u + 6, v - 10, 26, 20), QColor("#a000ff"))
                            P.setPen(QPen(QColor("#a000ff"), 3))
                            P.drawEllipse(QPointF(u, v), 5, 5)
                            P.setPen(QColor("white"))
                            P.drawText(QRectF(u + 6, v - 10, 26, 20), int(Qt.AlignmentFlag.AlignCenter), str(k))
                finally:
                    P.end()
                m.save(r["png"])
                q.append(dict(png=r["png"], vista=r["vista"]))
        self.est["varrida"] = True
        self._guardar("varrer", quadros=len(q), lugares=len(l))
        return dict(quadros=q, metros_por_pixel=round(lado / 1200, 2), olhar={k: f'{z["m"]} m, {z["fonte"]}' + (f', {z["nome"]}' if z.get("nome") else "") for k, z in enumerate(l, 1)}, **aviso,
                    pontas=self.ver_pontas(), proximo="desenhar o que se vê e falta, com a vista da varredura; decidir as pontas")

    def podar(self, manter=()):
        """Corta na moldura e tira pontas soltas menores que o mínimo da norma (10 mm: 250 m em 1:25.000),
        menos as que tocam a moldura e as de manter."""
        self._corte_final()
        lim, saem = self.minimo("ponta_solta_min_mm"), []
        manter = set(manter)
        while True:
            self._unir()
            falta = {n for n, *_ in self._encontros()}  # via que parou antes do cruzamento: liga-se, não se corta
            v = [(n, e, c) for n, e, c, b in self._pontas() if not b and c < lim and e not in manter and n not in falta]
            if not v:
                break
            curta = {}  # em cada cruzamento sai a mais curta por vez: a que fica pode emendar e passar do mínimo
            for n, e, c in sorted(v, key=lambda x: x[2]):
                r = self.rede.arestas[e]
                curta.setdefault(r["b"] if r["a"] == n else r["a"], (n, e, c))
            for _, e, c in curta.values():
                linha = self._linha(e)
                r = self.rede.arestas.pop(e, None)
                if r:
                    saem.append((e, r["at"].get("nome"), round(c)))
                    self.est["excluidas"].append(dict(id=e, nome=r["at"].get("nome"), origem=r.get("origem"),
                                                      motivo=f"ponta solta de {c:.0f} m, menor que {lim:.0f} m (ET-ADGV 3.0, Tabela 1)", linha=linha))
            self.rede.limpa_nos()
        for n, e, c, b in self._pontas():
            if not b and c < lim and (e in manter or n not in falta):
                self.rede.arestas[e]["manter"] = True  # decisão do agente: validar não acusa de novo
        self._guardar("podar", retiradas=len(saem), mantidas=sorted(manter))
        return dict(retiradas=len(saem), lista=saem[:40], minimo_m=lim, **self._recado_pontas())

    def _corte_final(self):
        if self.est.get("cortar", True):  # False só na correção: o que já estava no banco não muda de tamanho
            self._recorta(self._area())
            self.rede.tira_vertices_duplos()
            self.rede.limpa_nos()

    def _unir(self):
        return self.rede.une_grau_dois([a["nome"] for a in self.modelo["atributos"]])

    def _triangulos(self):
        """Ligações curtas sem nome que só formam, com outras duas vias, um triângulo que não se lê na escala."""
        area_min, lado_max = self.par["triangulo_mm2"]["valor"] * (self.escala / 1000.0) ** 2, self.par["triangulo_mm2"]["lado_mm"] * self.escala / 1000.0
        g, out, usados, self._linha_de = self.rede.liga(), [], set(), {}
        for e in sorted(self.rede.arestas, key=lambda e: comprimento(self.rede.pts(e))):
            r = self.rede.arestas[e]
            if comprimento(self.rede.pts(e)) > lado_max:
                break
            if r["at"].get("nome") or r["at"].get("tipo") in (2, 7) or r.get("manter") or r["at"].get("tipo_elemento_viario") not in (None, A.NAO_APLICA) or r["a"] == r["b"]:
                continue
            de = lambda n: {self._outro_no(k, n): k for k, _ in g[n] if k != e}
            na, nb = de(r["a"]), de(r["b"])
            for c in set(na) & set(nb) - {r["a"], r["b"]}:
                tres = {e, na[c], nb[c]}
                if tres & usados:
                    continue
                p, q, s = self.rede.pts(e), self.rede.pts(nb[c]), self.rede.pts(na[c])
                q = q if self.rede.arestas[nb[c]]["a"] == r["b"] else q[::-1]
                s = s if self.rede.arestas[na[c]]["a"] == c else s[::-1]
                z = p + q[1:] + s[1:]
                if abs(sum(u[0] * v[1] - v[0] * u[1] for u, v in zip(z, z[1:] + z[:1]))) / 2 < area_min:
                    out.append(e)
                    usados |= tres
                    self._linha_de[e] = self._linha(e)
                    break
        return out

    def _outro_no(self, e, n):
        r = self.rede.arestas[e]
        return r["b"] if r["a"] == n else r["a"]

    def casar_divisa(self, camada="divisa_vizinhos"):
        """Termina as linhas nos mesmos pontos em que os blocos vizinhos, já prontos, terminaram na divisa.

        camada: pontos que "blocos proximo" deixa em area.gpkg. Devolve em sem_par onde a via do vizinho chega e aqui não há linha:
        olhe a imagem ali e prolongue, ou siga, se a via acaba mesmo na divisa.
        """
        l = QgsProject.instance().mapLayersByName(camada)
        if not l:
            return dict(casadas=0, aviso="Nenhum vizinho pronto.")
        self._corte_final()
        t, pts = self._tr(l[0].crs(), self.est["crs"]), []
        for f in l[0].getFeatures():
            if f["camada"] == CAMADA:
                q = t.transform(f.geometry().asPoint())
                pts.append(((q.x(), q.y()), json.loads(f["atributos"])))
        nos = [n for n, _, _, b in self._pontas() if b]
        pares = sorted((math.dist(self.rede.nos[n], p), n, k) for n in nos for k, (p, _) in enumerate(pts) if math.dist(self.rede.nos[n], p) <= self.minimo("divisa_mm"))
        un, uk, alvo, difere = set(), set(), {}, []
        g = self.rede.liga()
        for d, n, k in pares:
            if n in un or k in uk:
                continue
            un.add(n), uk.add(k)
            alvo[n] = pts[k][0]
            e = g[n][0][0]
            dif = {c: (self.rede.arestas[e]["at"].get(c), x) for c, x in pts[k][1].items() if str(self.rede.arestas[e]["at"].get(c)) != str(x)}
            if dif:
                difere.append(dict(via=e, aqui_e_no_vizinho=dif))
        self.rede.move_nos(alvo)
        self.est["divisa"] = dict(casadas=len(alvo), sem_par=len(pts) - len(uk))
        self._guardar("casar_divisa", casadas=len(alvo))
        return dict(casadas=len(alvo), sem_par=[dict(centro=(round(p[0], 1), round(p[1], 1)), **a) for k, (p, a) in enumerate(pts) if k not in uk], atributos_diferentes=difere[:30])

    def finalizar_geometria(self):
        """Corta na moldura, une trechos iguais, simplifica e funde nós dentro do raio de topologia."""
        self._corte_final()
        if self.est.get("cortar", True):                   # o corretor mexe só nas flags
            self._acertos()
        u = self._unir()
        tri = self._triangulos()
        for e in tri:
            r, linha = self.rede.arestas.pop(e), self._linha_de.pop(e)
            self.est["excluidas"].append(dict(id=e, nome=r["at"].get("nome"), origem=r.get("origem"), linha=linha,
                                              motivo=f"ligação curta que forma triângulo menor que {self.par['triangulo_mm2']['valor']} mm² na carta"))
        if tri:
            u += self._unir()
        m = self.rede.remove_minimas(self.minimo("raio_topologia_mm"))
        for e, r in self.rede.arestas.items():
            r["meio"] = simplifica(self.rede.pts(e), self.par["simplificacao_m"]["valor"])[1:-1]
        self.rede.tira_vertices_duplos()
        self._guardar("finalizar_geometria", unidas=u, minimas=m, triangulos=len(tri))
        return dict(unidas=u, minimas=m, triangulos_tirados=len(tri), vias=len(self.rede.arestas))

    def validar(self, camada=True):
        """Regras oficiais de atributação da DSG + geometria e rede. Cria a camada de apontamentos no projeto."""
        campos, erros = self._campos(), []
        ctx = QgsExpressionContext()
        ctx.appendScopes(QgsExpressionContextUtils.globalProjectLayerScopes(None))
        exprs = [(r, QgsExpression(r["regra"])) for r in self.modelo["regras"]]
        for r, x in exprs:
            if x.hasParserError():
                raise RuntimeError(f'Regra ilegível: {r["descricao"]}: {x.parserErrorString()}')
        for e, a in self.rede.arestas.items():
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
                v = f[at["nome"]]
                if at["obrigatorio"] and _limpo(v) is None:
                    erros.append(("atributo", f'{at["nome"]} - obrigatório vazio', e, meio))
                elif at.get("valores") and _limpo(v) is not None and str(v) not in at["valores"]:
                    erros.append(("atributo", f'{at["nome"]} - valor {v} a preencher ou fora do domínio', e, meio))
            g = QgsGeometry.fromPolylineXY([QgsPointXY(*q) for q in p])
            if any(math.dist(a, b) < 0.01 for a, b in zip(p, p[1:])):
                erros.append(("geometria", "Vértice duplicado", e, meio))
            if not g.isSimple():
                erros.append(("geometria", "Linha cruza a si mesma", e, meio))
            for i in range(1, len(p) - 1):
                a1 = math.atan2(p[i - 1][1] - p[i][1], p[i - 1][0] - p[i][0])
                a2 = math.atan2(p[i + 1][1] - p[i][1], p[i + 1][0] - p[i][0])
                ang = abs(math.degrees(math.atan2(math.sin(a1 - a2), math.cos(a1 - a2))))
                if ang < 10:
                    erros.append(("geometria", f"Ângulo de {ang:.0f}° (mínimo 10°)", e, p[i]))
        for e, q in self._copias_osm():
            erros.append(("fonte", "Geometria igual à do OpenStreetMap: apague e desenhe sobre a imagem", e, q))
        lim = self.minimo("ponta_solta_min_mm")
        for n, e, c, b in self._pontas():
            if not b and c < lim and not self.rede.arestas[e].get("manter"):
                erros.append(("rede", f"Ponta solta de {c:.0f} m (mínimo {lim:.0f} m)", e, self.rede.nos[n]))
        for e1, e2, q in self.rede.cruzamentos_sem_no():
            if all(self.rede.arestas[k]["at"].get("tipo_elemento_viario") in (97, None) for k in (e1, e2)):
                erros.append(("rede", f"Cruzamento sem nó entre {e1} e {e2} e sem ponte, viaduto ou túnel", e1, q))
            elif any(self.rede.arestas[k]["at"].get("tipo_elemento_viario") == 203 for k in (e1, e2)):
                erros.append(("atributo", "Ponte (203) sobre outra via: o certo é viaduto (302)", e1, q))
        g = self.rede.liga()
        for e, r in self.rede.arestas.items():
            if not r["at"].get("nome") and not r["at"].get("sigla") and r.get("classe_fonte") in ("primary", "secondary", "tertiary", "trunk", "motorway"):
                erros.append(("incomum", "Via principal sem nome: procure o nome", e, self.rede.pts(e)[0]))
        nos = list(self.rede.nos.items())
        cel = collections.defaultdict(list)
        for e in self.rede.arestas:
            p = self.rede.pts(e)
            for a, b in zip(p, p[1:]):
                k = max(1, int(math.dist(a, b) // 20) + 1)
                for t in range(k + 1):
                    cel[(int((a[0] + (b[0] - a[0]) * t / k) // 25), int((a[1] + (b[1] - a[1]) * t / k) // 25))].append(e)
        borda = self._area() if self.est.get("area") else None
        borda = QgsGeometry(borda.constGet().boundary()) if borda is not None else None
        for n, q in nos:
            if len(g.get(n, [])) != 1:
                continue
            if borda is not None and borda.distance(QgsGeometry.fromPointXY(QgsPointXY(*q))) < 0.5:
                continue  # cortada na moldura: a ligação pode estar na folha vizinha
            eu = g[n][0][0]
            cx, cy = int(q[0] // 25), int(q[1] // 25)
            perto = {e for i in (-1, 0, 1) for j in (-1, 0, 1) for e in cel.get((cx + i, cy + j), [])} - {eu}
            for e in perto:
                d = projeta(q, self.rede.pts(e))[0]
                if d < 10:
                    erros.append(("rede", f"Ponta a {d:.1f} m da via {e}, sem ligação", eu, q))
        pares = collections.defaultdict(list)
        for e, r in self.rede.arestas.items():
            pares[tuple(sorted((r["a"], r["b"])))].append(e)
        for l in pares.values():
            for i in range(len(l) - 1):
                a, b = self.rede.pts(l[i]), self.rede.pts(l[i + 1])
                if projeta(ponto_em(a, comprimento(a) / 2)[0], b)[0] < 2 and abs(comprimento(a) - comprimento(b)) < 3:
                    erros.append(("geometria", f"Via repetida: {l[i]} e {l[i + 1]}", l[i], ponto_em(a, comprimento(a) / 2)[0]))
        nomes = sorted({r["at"].get("nome") for r in self.rede.arestas.values() if r["at"].get("nome")})
        iguais = collections.defaultdict(list)
        for n in nomes:
            iguais["".join(x for x in unicodedata.normalize("NFD", n.lower()) if x.isalnum())].append(n)
        for l in iguais.values():
            if len(l) > 1:
                e = next(k for k, r in self.rede.arestas.items() if r["at"].get("nome") == l[0])
                erros.append(("atributo", "Mesmo nome com grafias diferentes: " + " / ".join(l), e, self.rede.pts(e)[0]))
        for i, a in enumerate(nomes):
            for b in nomes[i + 1:]:
                if abs(len(a) - len(b)) < 3 and not re.search(r"\d", a + b) and 0.92 <= difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio():
                    e = next(k for k, r in self.rede.arestas.items() if r["at"].get("nome") == b)
                    erros.append(("incomum", f"Nomes quase iguais, podem ser a mesma via: {a} / {b}", e, self.rede.pts(e)[0]))
        for e, r in self.rede.arestas.items():
            viz = [k for n in (r["a"], r["b"]) for k, _ in g.get(n, []) if k != e and self.rede.arestas[k]["at"].get("nome") == r["at"].get("nome")]
            lados = {self.rede.arestas[k]["at"].get("revestimento") for k in viz}
            if r["at"].get("nome") and len(viz) > 1 and len(lados) == 1 and r["at"].get("revestimento") not in lados and comprimento(self.rede.pts(e)) < 25:
                erros.append(("incomum", "Trecho com menos de 1 mm na carta e revestimento diferente dos vizinhos", e, self.rede.pts(e)[0]))
        erros += self._erros_t()
        if camada:
            fs = [(QgsGeometry.fromPointXY(QgsPointXY(*q)), [t, d, str(e)]) for t, d, e, q in erros]
            self._memoria("Via: apontamentos", "Point", self.est["crs"], ["tipo", "descricao", "via"], fs, "#ff0000", 2.5)
        cont = collections.Counter((t, d if t in ("atributo", "incomum") else re.sub(r"[\d.]+", "n", d)) for t, d, _, _ in erros)
        return dict(vias=len(self.rede.arestas), erros=sum(1 for x in erros if x[0] != "incomum"), incomuns=sum(1 for x in erros if x[0] == "incomum"),
                    resumo=[dict(tipo=t, descricao=d, n=n) for (t, d), n in cont.most_common(30)],
                    exemplos=[dict(tipo=t, descricao=d, via=e) for t, d, e, _ in erros[:25]],
                    presumidos=sum(1 for r in self.rede.arestas.values() if self._presumidos(r)), nomes_para_revisar=nomes[:150])

    # ============================================================ gravação
    def gravar(self, mesmo_com_pendencias=False, salvar=False, conferir_com=()):
        """Põe as vias na camada de destino, roda as duas rotinas do DSGTools e corrige. Por padrão deixa em edição, para o operador salvar.

        Só para por erro de validação. O que é conferência volta em para_o_revisor e não impede a gravação.

        conferir_com: camadas de outros agentes (ferrovia, por exemplo) para a rotina de vértices; nelas nada é alterado.
        """
        self._imagem()  # sem imagem, ou com o Google fora do teste, não grava
        if self._sem_fonte():
            return self._sem_fonte()
        self._corte_final()
        self.finalizar_transportes()
        val, sit = self.validar(), self.situacao()
        novo = self.est.get("cortar") is not False  # o corretor mexe só nas flags: não varre a área de novo
        sem_nome = [e for e, r in self.rede.arestas.items() if str(r["at"].get("administracao")) == "7" and not r["at"].get("concessionaria")]  # nome que nenhuma fonte deu é assunto do revisor
        divisa = novo and QgsProject.instance().mapLayersByName("divisa_vizinhos") and not self.est.get("divisa")
        soltas = [n for n, _, _, b in self._pontas() if not b and not any(math.dist(self.rede.nos[n], q) < 1 for q in self.est.get("pontas_certas", []))]
        pend = {k: v for k, v in dict(erros=val["erros"] - len(sem_nome), divisa=divisa and "há vizinho pronto: chame v.casar_divisa()", janelas_nao_abertas=novo and sit["janelas_por_ver"],
                                      varredura=novo and not self.est.get("varrida") and "chame v.varrer() e resolva o que ele mostrar",
                                      **(self._recado_pontas() if novo else {})).items() if v}
        rev = {k: v for k, v in dict(metodo=dict(rural="rural: o modelo marcou pontos e o programa traçou", urbano="urbano: o programa montou as ruas do IBGE e o modelo conferiu na imagem").get(self.est.get("metodo")), concessionaria_sem_fonte=sem_nome, pontas_soltas=len(soltas), sem_par_na_divisa=(self.est.get("divisa") or {}).get("sem_par"), vias_com_atributo_padrao=val["presumidos"], transportes_por_ver=sit["transportes_por_ver"],
                                     demais_transportes="" if sit["transportes_procurados"] else "não foram procurados",
                                     duvidas=sum(1 for r in self.rede.arestas.values() if str(r.get("observacao") or "").startswith("duvida:"))).items() if v}
        self.est["para_o_revisor"] = rev
        if pend and not mesmo_com_pendencias:
            return dict(erro="Falta resolver o que está em pendencias; corrija, ou chame com mesmo_com_pendencias=True e diga por quê.", pendencias=pend, para_o_revisor=rev, resumo=val["resumo"], exemplos=val["exemplos"][:12])
        c = self._camada(self.est["destino"])
        if not c.isEditable() and not c.startEditing():
            return dict(erro="A camada de destino não aceita edição.")
        c.beginEditCommand("Agente de via de deslocamento")
        velhas = []
        if self.est.get("gravadas") or self.est.get("exclui_ids"):
            ids = set(self.est.get("gravadas") or []) | set(self.est.get("exclui_ids") or [])
            velhas = [f.id() for f in c.getFeatures(QgsFeatureRequest().setFlags(QgsFeatureRequest.Flag.NoGeometry)) if str(f["id"]) in ids]
            c.deleteFeatures(velhas)
        t, novos, ids, self._geo_gravada = self._tr(self.est["crs"], c.crs()), [], [], {}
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
            self._geo_gravada[e] = g
        if not c.addFeatures(novos):
            c.destroyEditCommand()
            return dict(erro="O QGIS recusou as feições.", detalhe=c.lastError() if hasattr(c, "lastError") else None)
        c.endEditCommand()
        self.est.update(gravadas=ids, exclui_ids=[])
        tr = self._gravar_t()
        if "erro" in tr:
            return tr
        conf = self.conferir_dsgtools(outras=conferir_com)
        for d, _ in self._gravados() if salvar else ():
            if d.isEditable() and not d.commitChanges():
                return dict(erro=f"Falha ao salvar {d.name()}.", detalhe=d.commitErrors())
        self._guardar("gravar", vias=len(ids), transportes=tr, salvo=salvar, substituidas=len(velhas), pendencias=pend)
        return dict(vias=len(ids), transportes=tr, substituidas=len(velhas), salvo=salvar, pendencias=pend, para_o_revisor=rev, dsgtools=conf, relatorio=self.relatorio()["arquivo"])

    # ============================================================= corretor
    def carregar_do_destino(self):
        """Modo corretor: traz as vias da camada de destino, na área, para corrigir com as mesmas ferramentas."""
        c = self._camada(self.est["destino"])
        t, area = self._tr(c.crs(), self.est["crs"]), self._area()
        outros, n_outros = self.rede.outros, self.rede.n_outros
        self.rede = Rede()
        self.rede.outros, self.rede.n_outros = outros, n_outros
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
                e = self.rede.nova_aresta(no(p[0]), no(p[-1]), p[1:-1], at, {x: "banco" for x in campos}, origem="banco", visto=False)
                if k == 0:
                    self.rede.arestas[e]["id_banco"] = str(f["id"])
                    if "geocodigo" in c.fields().names():
                        self.rede.arestas[e]["geocodigo"] = _limpo(f["geocodigo"])
                    if "observacao" in c.fields().names():
                        self.rede.arestas[e]["observacao"] = (_limpo(f["observacao"]) or "").split("duvida: ")[0].strip().rstrip(";") or None  # a dúvida antiga já passou pelo revisor
            ids.append(str(f["id"]))
        self.est.update(exclui_ids=ids, gravadas=[], cortar=False)
        self._guardar("carregar_do_destino", vias=len(self.rede.arestas))
        return dict(vias=len(self.rede.arestas), transportes=self.carregar_transportes())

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

    # ============================================================ relatório
    def relatorio(self):
        val = self.validar()
        r = self.rede
        km = collections.Counter()
        tipos = next(a for a in self.modelo["atributos"] if a["nome"] == "tipo")["valores"]
        for e, a in r.arestas.items():
            km[tipos.get(str(a["at"].get("tipo")), "a preencher")] += comprimento(r.pts(e)) / 1000
        tab = self.tabela_atributos()
        j = self.janelas(self._lado())
        im = self._camada(self.est["imagem"]) if self.est["imagem"] else None
        t = ["# Relatório da extração de via de deslocamento", ""]
        if self.est["teste"]:
            t += ["**TESTE: tarefa aberta com o Google Satellite liberado. Não usar em produção.**", ""]
        t += [
             f'Modelo: {self.modelo["modelo"]} {self.modelo["versao"]}. Escala: 1:{self.escala:,}'.replace(",", ".") + f'. Sistema de trabalho: {self.est["crs"]}.',
             f'Imagem: {im.name() if im else "nenhuma"}. A geometria é a dela.',
             f'Método: {dict(rural="rural, pontos do modelo e traçado por programa", urbano="urbano, ruas do IBGE montadas por programa e conferidas pelo modelo").get(self.est.get("metodo"), "o modelo desenha")}. Classe da área: {self.est.get("classe") or "não calculada"}.',
             f'Vias: {len(r.arestas)}, {_dec(sum(km.values()))} km. Janelas abertas: {j["total"] - j["por_ver"]} de {j["total"]}.', "",
             "## Para o revisor", ""] + [f"- {k}: {x}" for k, x in (self.est.get("para_o_revisor") or {}).items()] + [
             f'- DNIT: {self.est.get("dnit") or "não consultado"}.', "",
             "## Por tipo", ""] + [f"- {k}: {_dec(v)} km" for k, v in km.most_common()]
        t += ["", "## Atributos preenchidos", "", "| Atributo | Preenchidas | Vazias | Valores | De onde veio |", "|---|---|---|---|---|"]
        t += [f'| {x["atributo"]} | {x["preenchidas"]} | {x["vazias"]} | {x["valores"]} | {x["fontes"]} |' for x in tab]
        t += ["", '"regra" é valor que a regra oficial de atributação obriga para o tipo de via. "padrao" é valor inicial, que ninguém conferiu.', "", "## Validação", "",
              f'Erros: {val["erros"]}. Valores incomuns a confirmar: {val["incomuns"]}.', ""]
        t += [f'- {x["tipo"]}: {x["descricao"]} ({x["n"]})' for x in val["resumo"]]
        t += ["", "## Fontes que discordam", ""]
        g = collections.defaultdict(list)
        for x in self.est["divergencias"]:
            g[(x["atributo"], str(x["ficou"]), x["fonte"], str(x["saiu"]), x["outra"])].append(str(x["feicao"]))
        t += [f'- {a}: ficou "{f}" ({ff}); não entrou "{o}" ({fo}). Feições: ' + ", ".join(l[:12]) + (f" e mais {len(l) - 12}" if len(l) > 12 else "")
              for (a, f, ff, o, fo), l in g.items()] or ["Nenhuma divergência."]
        d = self.est.get("dsgtools")
        t += ["", "## Conferência final com o DSGTools", ""]
        if not d or not d["feita"]:
            t.append("ATENÇÃO: " + (d["aviso"] if d else "ainda não foi feita; ela roda em gravar()."))
        else:
            t += ["| Rotina | Antes | Depois |", "|---|---|---|", f'| Geometrias inválidas | {d["antes"]["invalidas"]} | {d["depois"]["invalidas"]} |',
                  f'| Vértices não compartilhados | {d["antes"]["vertices"]} | {d["depois"]["vertices"]} |', "",
                  f'{d["feicoes"]} feições na área; {d["correcoes"]} correções.']
            t += [f'- sobrou: {x["problema"]} em {x["centro"]}: {x["motivo"]}' for x in d["sobrou"]]
            if d.get("vertice_ja_existe"):
                t += [f'{len(d["vertice_ja_existe"])} apontamento(s) da rotina onde todas as feições já têm vértice na mesma coordenada (nada a corrigir): ' +
                      "; ".join(str(x["centro"]) for x in d["vertice_ja_existe"])]
            t += [f'- em feição de outro agente, não alterada: {x["problema"]} em {x["centro"]}: {x["motivo"]}' for x in d["nos_vizinhos"]]
        c = self.completude()
        for x in c["fontes"] if c else ():
            t += ["", f'## Completude em relação a: {x["fonte"]}', "", "| Situação | Metros na fonte |", "|---|---|"]
            t += [f"| {k} | {m} |" for k, m in x["resumo"].items()]
            t += [f'- {y["id"]}, {y["nome"] or "sem nome"}, {y["m"]} m: SEM MOTIVO REGISTRADO' for y in x["faltam"][:40]]
        if c:
            t += ["", f'Vias desenhadas pelo agente sobre a imagem: {c["desenhadas"]}.']
        t += self._relatorio_t()
        t += ["", "## Demais transportes retirados", ""] + (_retiradas(self.est.get("excluidas_t", [])) or ["Nenhum."])
        t += ["", "## Vias retiradas", ""] + (_retiradas(self.est["excluidas"]) or ["Nenhuma."])
        t += ["", "## Observações das janelas", ""] + [f"- {k}: {v}" for k, v in self.est["vistas"].items() if v not in ("conferida", "aberta")]
        t += ["", "## Passos", ""] + [f'- {x.get("hora", "")} {x["acao"]}: ' + ", ".join(f"{k}={v}" for k, v in x.items() if k not in ("hora", "acao")) for x in self.est["registro"]]
        with open(self._arq("relatorio.md"), "w", encoding="utf-8") as f:
            f.write("\n".join(t) + "\n")
        return dict(arquivo=self._arq("relatorio.md"), km=round(sum(km.values()), 2), erros=val["erros"])

    def tabela_atributos(self):
        """Um resumo por atributo: quantas vias preenchidas, com que valores e de que fonte."""
        out = []
        for a in self.modelo["atributos"]:
            k, val, fon, vazias = a["nome"], collections.Counter(), collections.Counter(), 0
            for r in self.rede.arestas.values():
                at = A.coerencia(r["at"])
                x = _limpo(at.get(k))
                if x is None:
                    vazias += 1
                    continue
                val[(a.get("valores") or {}).get(str(x), str(x))] += 1
                obrigado = (k == "trafego" and at["tipo"] in (3, 4, 5, 6)) or (k in ("jurisdicao", "administracao") and at["tipo"] in (3, 5, 6)) \
                    or (k in ("posicao_pista_elemento_viario", "material_construcao_elemento_viario") and at.get("tipo_elemento_viario") == A.NAO_APLICA)
                fon["regra" if obrigado else r["fonte"].get(k, "padrao")] += 1
            n = sum(val.values())
            txt = f"{len(val)} diferentes" if len(val) > 8 else ", ".join(f"{v} ({q})" for v, q in val.most_common())
            out.append(dict(atributo=k, preenchidas=n, vazias=vazias, valores=txt or "-", fontes=", ".join(f"{v}: {q}" for v, q in fon.most_common()) or "-"))
        return out

    def completude(self):
        """Compara cada via das fontes com o resultado e diz o que ficou de fora e por quê.

        Fonte oficial ou carta: o que falta é provável omissão. OpenStreetMap: é só dúvida, para olhar na imagem.
        O que não for via na imagem, dispense com dispensar(ids, motivo). Via que só existe na imagem tem de ser procurada com os olhos.
        """
        if not self.rede.arestas:
            return None
        area = self._area()

        def perto(teste, d):
            return QgsGeometry.unaryUnion([QgsGeometry.fromPolylineXY([QgsPointXY(*p) for p in self.rede.pts(e)]).buffer(d, 6)
                                           for e, r in self.rede.arestas.items() if teste(r)] or [QgsGeometry.fromWkt("Polygon EMPTY")])
        dupla = perto(lambda r: r["at"].get("canteiro_divisorio") == 1, self.minimo("separacao_eixos_mm") / 2 + 5)
        fontes = self._referencias()
        osm = []
        for w, tg, p in self._osm_linhas():
            g = QgsGeometry.fromPolylineXY([QgsPointXY(*q) for q in p])
            if g.intersects(area):
                osm.append((f"osm:{w}", tg.get("name"), g.intersection(area), tg))
        if osm:
            fontes.append(("osm", "OpenStreetMap (só dúvida a olhar na imagem)", 16.0, osm))
        out = []
        for _, fonte, folga, linhas in fontes:
            nossa = perto(lambda r: True, folga)
            retiradas = [(re.sub(r"solta de \d+ m", "solta", x["motivo"]), QgsGeometry.fromPolylineXY([QgsPointXY(*q) for q in x["linha"]]).buffer(folga, 6))
                         for x in self.est["excluidas"] if len(x.get("linha") or ()) > 1]
            res, faltam = collections.Counter(), []
            for i, nome, g, tg in linhas:
                if g.length() < 1:
                    continue
                if tg is not None and A.das_etiquetas(tg, self.modelo, fonte) is None:
                    res["fora da subfase (calçada, ciclovia, calçadão, vaga de estacionamento, acesso particular)"] += g.length()
                    continue
                r = g.difference(nossa)
                if not r.isEmpty():
                    r = r.difference(dupla)
                f = 0 if r.isEmpty() else r.length()
                res["extraída"] += g.length() - f
                if f > max(8, folga / 2):
                    m = self.est["dispensadas"].get(i) or next((m for m, b in retiradas if r.intersection(b).length() > f / 2), None)
                    res["fora: " + m if m else "SEM MOTIVO REGISTRADO"] += f
                    if not m:
                        q = r.interpolate(0).asPoint() if r.isMultipart() else r.interpolate(f / 2).asPoint()
                        faltam.append(dict(id=i, m=round(f), nome=nome, centro=(round(q.x(), 1), round(q.y(), 1)), **(dict(classe=tg["highway"]) if tg else {})))
                elif f:
                    res["sobra de ajuste"] += f
            faltam.sort(key=lambda x: -x["m"])
            out.append(dict(fonte=fonte, resumo={k: round(x) for k, x in res.most_common()}, faltam=faltam))
        so = [e for e, r in self.rede.arestas.items() if r.get("origem") == "agente"]
        fechadas = self._referencias_fechadas()
        return dict(fontes=out, desenhadas=len(so), sem_fonte=not out,
                    **(dict(ATENCAO="Fonte já usada que não está mais aberta no projeto e não foi comparada: " + ", ".join(fechadas) +
                            ". Reabra (baixar_ibge() para o IBGE) antes de concluir.") if fechadas else {}))

    # ================================================================ telas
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
            if geom != "Polygon":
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
        """Espelho da rede em trabalho, para o operador acompanhar na tela."""
        if self.est["crs"] and self.tr:
            for s, geom, cor in (("p", "Point", "#ff9ff3"), ("l", "LineString", "#ff7a00"), ("a", "Polygon", "#ff9ff3")):
                fs = [(self._g(i), [f"T{i}", r["camada"], r["at"].get("nome"), r["at"].get("tipo"), ",".join(self._duvidas_t(r))])
                      for i, r in self.tr.items() if r["camada"][-1] == s]
                if fs or QgsProject.instance().mapLayersByName(f"Transportes em trabalho ({s})"):
                    self._memoria(f"Transportes em trabalho ({s})", geom, self.est["crs"], ["feicao", "classe", "nome", "tipo", "conferir"], fs, cor, 3 if s == "p" else 0.8)
        if not self.est["crs"] or not self.rede.arestas:
            return
        fs = [(QgsGeometry.fromPolylineXY([QgsPointXY(*p) for p in self.rede.pts(e)]),
               [e, r["at"].get("nome"), r["at"].get("tipo"), r["at"].get("sigla"), r["at"].get("nr_faixas"), r["at"].get("nr_pistas"),
                r["at"].get("canteiro_divisorio"), r["at"].get("revestimento"), ",".join(self._presumidos(r))]) for e, r in self.rede.arestas.items()]
        self._memoria("Via: rede em trabalho", "LineString", self.est["crs"],
                      ["via", "nome", "tipo", "sigla", "nr_faixas", "nr_pistas", "canteiro", "revestimento", "presumidos"], fs, "#00e5ff", 0.6)
