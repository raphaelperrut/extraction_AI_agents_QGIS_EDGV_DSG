# -*- coding: utf-8 -*-
"""O que o executor pede ao DSGTools: os pontos cotados (extractelevationpoints) e as duas rotinas finais (rotinas.py)."""
import collections
import os
import statistics

from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry, QgsProcessingFeedback, QgsProject, QgsRasterLayer, QgsVectorLayer)

from . import geometria as G
from .comum import AGUA, COTADO, CURVA, DRE, SEM, VIA, dec, inteiro, r1
from .geometria import partes_linha, ponto
from .rotinas import FALTA, Rotinas, disponivel

PONTOS = "dsgtools:extractelevationpoints"
TERRENO = "dsgtools:identifyterrainmodelerrorsalgorithm"
ESCALAS = {25000: 0, 50000: 1, 100000: 2, 250000: 3}
GEO = "EPSG:4674"
RAIO = 2e-7  # graus, 2 cm: iguala o que é o mesmo vértice com outro arredondamento. Com 1 m, o raio dos modelos da DSG, a cobertura se deforma; fresta maior que isto é das regras C01 e C02


class _Retorno(QgsProcessingFeedback):
    def __init__(self):
        super().__init__(False)
        self.avisos = []

    def reportError(self, m, fatalError=False):
        self.avisos.append(m)

    def pushWarning(self, m):
        self.avisos.append(m)


class Dsg:
    # ======================================================= pontos cotados
    def _copia_geo(self, cam, tipo, campos, filtro=None):
        """Cópia em memória, em SIRGAS 2000 geográficas, só com o que a rotina usa. Camada ausente vira camada vazia."""
        c = QgsVectorLayer(f"{tipo}?crs={GEO}&" + "&".join(f"field={n}:{t}" for n, t in campos), cam or "vazia", "memory")
        t, fs = self._tr(self.est["exato"], GEO), []
        for x in self._de(cam) if cam in self.est["camadas"] else ():
            if filtro and not filtro(x):
                continue
            g = QgsGeometry(x["e"])
            if self.est["exato"] != GEO:
                g.transform(t)
            g.convertToMultiType()
            f = QgsFeature(c.fields())
            f.setGeometry(g)
            f.setAttributes([x["at"].get(n) for n, _ in campos])
            fs.append(f)
        c.dataProvider().addFeatures(fs)
        c.updateExtents()
        return c

    def _confere_mdt(self, fator):
        """Mediana e pior caso da diferença entre o MDT e as curvas, em metros."""
        d = []
        for x in self._de(CURVA):
            if x["at"].get("cota") is None:
                continue
            for p in partes_linha(x["g"]):
                L = G.comprimento(p)
                for i in range(1, 6):
                    q = G.ponto_em(p, L * i / 6)[0]
                    if self._dentro(q):
                        v = self._cota_mdt(q)
                        if v is not None:
                            d.append(abs(v - float(x["at"]["cota"])))
        return (statistics.median(d), len(d)) if d else (None, 0)

    def pontos_cotados(self, mdt, fator=1.0, refazer=False, so_topos=False):
        """Insere os pontos cotados com a rotina do DSGTools 'Extract Spot Elevation' (dsgtools:extractelevationpoints).

        mdt: camada raster do projeto (arquivo), a mesma de onde saíram as curvas. fator: 0.01 se o MDT está em centímetros.
        Os que contradizem as curvas são descartados. Pontos que já existem não são tocados; refazer=True troca todos os da área.
        """
        import processing
        self._pronto()
        if COTADO not in self.est["camadas"]:
            return dict(erro=f"A camada {COTADO} não está no projeto.")
        if not QgsApplication.processingRegistry().algorithmById(PONTOS):
            return dict(erro="O DSGTools não está instalado ou ativo neste QGIS: os pontos cotados não foram inseridos.")
        if not [x for x in self._de(CURVA) if x["at"].get("cota") is not None]:
            return dict(erro="Não há curvas de nível com cota na área: a rotina precisa delas. Peça ao operador as curvas (o agente de hidrografia as gera do MDT).")
        if self.escala not in ESCALAS:
            return dict(erro=f"A rotina não atende a escala 1:{self.escala}.")
        velhos = self._de(COTADO)
        if velhos and not refazer:
            return dict(erro=f"Já há {len(velhos)} pontos cotados na área. Para trocar todos, refazer=True.", existentes=len(velhos))
        r = self._camada(mdt)
        if not isinstance(r, QgsRasterLayer) or r.providerType() != "gdal" or not os.path.exists(r.source().split("|")[0]):
            return dict(erro="O MDT tem de ser um arquivo raster local aberto no projeto.")
        antes_mdt = self.est.get("mdt")
        self.est["mdt"] = dict(camada=r.id(), fator=float(fator))
        med, n = self._confere_mdt(fator)
        if med is None:
            self.est["mdt"] = antes_mdt
            return dict(erro="O MDT não cobre as curvas de nível da área.")
        if med > 1.5 * self._eq():
            self.est["mdt"] = antes_mdt
            return dict(erro=f"O MDT e as curvas de nível discordam: diferença mediana de {dec(med)} m. Confira se é o mesmo MDT e a unidade (em centímetros, fator=0.01).", mediana_m=round(med, 1))
        fonte = r if fator == 1 else self._mdt_em_metros(r, fator)
        area = QgsVectorLayer(f"MultiPolygon?crs={GEO}", "area", "memory")
        f = QgsFeature()
        g = QgsGeometry.fromWkt(self.est["area"])
        g.convertToMultiType()
        f.setGeometry(g)
        area.dataProvider().addFeatures([f])
        p = dict(INPUT_DEM=fonte, CONTOUR_LINES=self._copia_geo(CURVA, "MultiLineString", [("cota", "double"), ("depressao", "integer")], lambda x: x["at"].get("cota") is not None), CONTOUR_ATTR="cota",
                 DEPRESSION_EXPRESSION='"depressao" = 1', CONTOUR_INTERVAL=self._eq(), GEOGRAPHIC_BOUNDARY=area, SCALE=ESCALAS[self.escala], WATER_BODIES=self._copia_geo(AGUA, "MultiPolygon", [("nome", "string")]),
                 DRAINAGE_LINES=self._copia_geo(DRE, "MultiLineString", [("nome", "string")]), DRAINAGE_LINES_NAME_ATTRIBUTE="nome", CONSIDER_DRAINAGES_WITHOUT_NAMES=True,
                 ROADS=self._copia_geo(VIA, "MultiLineString", [("tipo", "integer"), ("jurisdicao", "integer")]), MAIN_ROADS_EXPRESSION='"tipo" = 4 or "jurisdicao" in (1,2)', OTHER_ROADS_EXPRESSION='"tipo" in (2,4)',
                 ONLY_HILLTOPS=bool(so_topos), OUTPUT="memory:")
        if self._de(SEM):
            p["AREA_WITHOUT_INFORMATION_POLYGONS"] = self._copia_geo(SEM, "MultiPolygon", [("id", "string")])
        proj, fb = QgsProject.instance(), _Retorno()
        crs = proj.crs()
        extra = [v for v in p.values() if hasattr(v, "id") and not proj.mapLayer(v.id())]
        proj.addMapLayers(extra, False)
        try:  # a rotina mede em graus: pede o projeto em SIRGAS 2000 geográficas, e aqui ele volta ao que era
            proj.setCrs(QgsCoordinateReferenceSystem(GEO))
            out = [(QgsGeometry(f.geometry()), f["cota"], f["cota_mais_alta"]) for f in processing.run(PONTOS, p, feedback=fb)["OUTPUT"].getFeatures()]
        except Exception as e:  # a rotina é de terceiros: o erro dela volta escrito, sem derrubar o trabalho
            return dict(erro=f"A rotina do DSGTools falhou: {str(e)[-400:]}")
        finally:
            proj.setCrs(crs)
            extra = [proj.takeMapLayer(v) for v in extra]  # saem do projeto sem ser apagadas: a conferência do terreno ainda as usa
        self._comeca()
        self._toca = set()
        if velhos:
            self._apaga([x["k"] for x in velhos])
        novos, t = [], self._tr(GEO, self.est["crs"])
        for g, cota, alta in out:
            g.transform(t)
            q = (g.asMultiPoint() if g.isMultipart() else [g.asPoint()])[0]
            # cota mais alta é a da folha inteira: numa área menor que a moldura ninguém pode dizer
            novos.append(self._cria(COTADO, ponto((q.x(), q.y())), dict(cota=int(round(float(cota))), cota_comprovada=2, cota_mais_alta=1 if inteiro(alta) == 1 and self.est.get("moldura") else 2,
                                                                         ancora_horizontal=1, ancora_vertical=1, suprimir_simbologia=2, visivel=1)))
        self._ler({COTADO})
        tira, por = set(), collections.Counter()
        for x in self._confere(["cotados"]):
            if x["cod"] in ("P02", "P03", "P05", "P06") and x["fs"][0] in novos and x["fs"][0] not in tira:
                tira.add(x["fs"][0])
                por[x["cod"]] += 1
        if tira:
            self._apaga(sorted(tira))
            self._ler({COTADO})
        m = max(self._de(COTADO), key=lambda x: x["at"]["cota"], default=None)
        if m and self.est.get("moldura") and not any(inteiro(x["at"].get("cota_mais_alta")) == 1 for x in self._de(COTADO)):
            self._poe_atrib(m["k"], "cota_mais_alta", 1)
        d = dict(rotina=PONTOS, mdt=r.name(), fator=float(fator), mdt_curvas_m=round(med, 1), pontos_conferidos=n, criados=len(out), descartados=len(tira), por_motivo=dict(por), inseridos=len(out) - len(tira))
        self.est["cotados"] = d
        self._termina("pontos_cotados", mdt=r.name(), inseridos=d["inseridos"])
        e = self._erros_terreno(area, p["CONTOUR_LINES"])
        if e is not None:
            d["erros_do_modelo_do_terreno"] = e
        self._grava_estado()
        return dict(d, pontos=[dict(feicao=x["k"], cota=x["at"]["cota"], centro=r1((x["g"].asPoint() if not x["g"].isMultipart() else x["g"].asMultiPoint()[0]))) for x in self._de(COTADO)], avisos=sorted(set(fb.avisos))[:5])

    def _mdt_em_metros(self, r, fator):
        """Cópia do MDT na pasta, com os valores em metros."""
        from osgeo import gdal
        arq = self._arq("mdt_em_metros.tif")
        b = self._area_exata().boundingBox().buffered(0.005 if self.est["exato"] == GEO else 500)
        b = QgsCoordinateTransform(QgsCoordinateReferenceSystem(self.est["exato"]), r.crs(), QgsProject.instance()).transformBoundingBox(b).intersect(r.extent())
        ds = gdal.Open(r.source().split("|")[0])
        gdal.Translate(arq, ds, outputType=gdal.GDT_Float32, projWin=[b.xMinimum(), b.yMaximum(), b.xMaximum(), b.yMinimum()], scaleParams=[[0, 1, 0, fator]], noData=-9999)
        return QgsRasterLayer(arq, "MDT em metros")

    def _erros_terreno(self, area, curvas):
        """A rotina do DSGTools que confere curvas e pontos cotados juntos. Devolve os motivos, ou None se ela não existe."""
        import processing
        if not QgsApplication.processingRegistry().algorithmById(TERRENO):
            return None
        pts = self._copia_geo(COTADO, "MultiPoint", [("cota", "double")])
        proj = QgsProject.instance()
        proj.addMapLayers([area, curvas, pts], False)
        try:
            o = processing.run(TERRENO, dict(INPUT=curvas, SELECTED=False, CONTOUR_INTERVAL=self._eq(), GEOGRAPHIC_BOUNDS=area, CONTOUR_ATTR="cota", DEPRESSION_EXPRESSION='"depressao" = 1', INPUT_ELEVATION_POINTS=pts, ELEVATION_POINT_ATTR="cota",
                                             GROUP_BY_SPATIAL_PARTITION=False, POINT_FLAGS="memory:", LINE_FLAGS="memory:", POLYGON_FLAGS="memory:"), feedback=_Retorno())
            return dict(collections.Counter(str(f["reason"])[:90] for k in ("POINT_FLAGS", "LINE_FLAGS", "POLYGON_FLAGS") if hasattr(o.get(k), "getFeatures") for f in o[k].getFeatures()))
        except Exception as e:
            return dict(nao_rodou="falta a biblioteca networkx no Python do QGIS" if "networkx" in str(e) else str(e)[-300:])
        finally:
            area, curvas, pts = (proj.takeMapLayer(c) for c in (area, curvas, pts))

    # ====================================================== rotinas finais
    def conferir_dsgtools(self, corrigir=True):
        """As duas rotinas finais do DSGTools em todas as camadas, só na área: geometria inválida e vértice não compartilhado. Corrige e roda de novo."""
        self._pronto()
        if not disponivel():
            self.est["dsgtools"] = dict(erro=FALTA.replace("rotinas_dsgtools()", "conferir_dsgtools()"))
            self._grava_estado()
            return self.est["dsgtools"]
        cams = [self._cam(n) for n in dict.fromkeys(x["cam"] for x in self.f.values())]
        areas = {}

        def area(c):
            i = c.crs().authid()
            if i not in areas:
                g = self._area_exata()
                if i != self.est["exato"]:
                    g = QgsGeometry(g)
                    g.transform(self._tr(self.est["exato"], c.crs()))
                areas[i] = g
            return areas[i]
        self._comeca()
        geo = not cams or cams[0].crs().isGeographic()
        d = Rotinas(cams, area, RAIO if geo else RAIO * 111000).tudo(corrigir)
        self._mexeu = {n for n in self.est["camadas"] if self._cam(n).isEditable()}
        antes = (self.est.get("dsgtools") or {}).get("antes") or {k: d[k] for k in ("geometrias_invalidas", "vertices_intersecoes", "vertices_segmentos")}
        self.est["dsgtools"] = dict(antes=antes, depois=d["sobraram"], onde=d["onde"], camadas=len(cams), raio=d["raio"], falsos_do_qgis=d["falsos"])
        self._termina("conferir_dsgtools", depois=d["sobraram"])
        return self.est["dsgtools"]
