# -*- coding: utf-8 -*-
"""Terreno simulado de 2 x 2 km com todas as camadas que o teste usa, sem internet: um banco certo e as edições que o estragam."""
import os
import uuid

import numpy as np
from osgeo import gdal, ogr, osr
from qgis.core import QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRasterLayer, QgsVectorLayer

ogr.UseExceptions()
gdal.UseExceptions()
LON, LAT, DX, DY = -54.7, -20.46, 1 / 104370, 1 / 110720  # canto sudoeste e graus por metro: reta no terreno simulado é reta em graus
LISTA = ["infra_via_deslocamento_l", "infra_ferrovia_l", "elemnat_trecho_drenagem_l", "elemnat_curva_nivel_l", "elemnat_ponto_cotado_p", "elemnat_terreno_sujeito_inundacao_a", "cobter_vegetacao_a", "cobter_massa_dagua_a",
         "cobter_area_edificada_a", "delimitador_vegetacao_l", "delimitador_massa_dagua_l", "delimitador_area_edificada_l", "centroide_vegetacao_p", "centroide_massa_dagua_p", "centroide_area_edificada_p", "constr_edificacao_p"]
PADRAO = dict(visivel=1, exibir_linha_rotulo=2, suprimir_bandeira=2, suprimir_simbologia=2, situacao_fisica=3, em_galeria_bueiro=2, limite_legal=0, limite_especial=2, em_litigio=2, canteiro_divisorio=2, tipo_elemento_viario=97,
              posicao_pista_elemento_viario=97, material_construcao_elemento_viario=97, depressao=2, dentro_massa_dagua=2, sujeito_inundacao=2, assentamento_precario=2, regime=0, direcao_fixada=2, hidrovia=2)


def cota(x, y):
    return 103 + y / 20 + 14 * np.exp(-((x - 400) ** 2 + (y - 1500) ** 2) / 60000) + 12 * np.exp(-((x - 1000) ** 2 + (y - 700) ** 2) / 50000) + 10 * np.exp(-((x - 1800) ** 2 + (y - 1300) ** 2) / 40000)


def feicoes():
    """[(camada, tipo de geometria, pontos em metros, atributos)] do banco certo."""
    L, P, A = "l", "p", "a"
    lago = [(700, 300), (900, 300), (900, 500), (700, 500), (700, 300)]
    f = [("infra_via_deslocamento_l", L, p, dict(tipo=2, tipo_elemento_viario=t)) for p, t in (([(0, 1000), (600, 1000)], 97), ([(600, 1000), (1000, 1000)], 97), ([(1000, 1000), (1480, 1000)], 97), ([(1480, 1000), (1520, 1000)], 203),
                                                                                             ([(1520, 1000), (2000, 1000)], 97), ([(1000, 1000), (1000, 2000)], 97), ([(600, 1000), (600, 1300), (600, 2000)], 97))]
    f += [("elemnat_trecho_drenagem_l", L, [(1500, 2000), (1500, 1500), (1500, 1000), (1500, 500)], dict(tipo=1, situacao_em_poligono=1)), ("elemnat_trecho_drenagem_l", L, [(2000, 500), (1500, 500)], dict(tipo=1, situacao_em_poligono=1)),
          ("elemnat_trecho_drenagem_l", L, [(1500, 500), (1500, 0)], dict(tipo=1, situacao_em_poligono=1))]
    f += [("cobter_area_edificada_a", A, [(0, 0), (600, 0), (600, 1000), (0, 1000), (0, 0)], {}), ("delimitador_area_edificada_l", L, [(600, 0), (600, 1000)], {}), ("centroide_area_edificada_p", P, (300, 500), {})]
    f += [("cobter_massa_dagua_a", A, lago, dict(tipo=3)), ("delimitador_massa_dagua_l", L, lago, {}), ("centroide_massa_dagua_p", P, (800, 400), dict(tipo=3))]
    veg = [([(0, 1000), (600, 1000), (600, 1300), (600, 2000), (0, 2000), (0, 1000)], 601), ([(600, 1000), (1000, 1000), (1000, 2000), (600, 2000), (600, 1300), (600, 1000)], 901),
           ([(1000, 1000), (1480, 1000), (1500, 1000), (1500, 1500), (1500, 2000), (1000, 2000), (1000, 1000)], 198), ([(1500, 1000), (1520, 1000), (2000, 1000), (2000, 2000), (1500, 2000), (1500, 1500), (1500, 1000)], 701),
           ([(1500, 500), (2000, 500), (2000, 1000), (1520, 1000), (1500, 1000), (1500, 500)], 301), ([(1500, 0), (2000, 0), (2000, 500), (1500, 500), (1500, 0)], 197), ([(1100, 0), (1500, 0), (1500, 500), (1500, 1000), (1480, 1000), (1100, 1000), (1100, 0)], 601)]
    f += [("cobter_vegetacao_a", A, p, dict(tipo=t)) for p, t in veg] + [("centroide_vegetacao_p", P, tuple(QgsGeometry.fromPolygonXY([[QgsPointXY(*q) for q in p]]).pointOnSurface().asPoint()), dict(tipo=t)) for p, t in veg]
    f += [("cobter_vegetacao_a", A, [[(600, 0), (1100, 0), (1100, 1000), (1000, 1000), (600, 1000), (600, 0)], lago], dict(tipo=198)), ("centroide_vegetacao_p", P, (1000, 800), dict(tipo=198)), ("delimitador_vegetacao_l", L, [(1100, 0), (1100, 1000)], {})]
    f += [("elemnat_terreno_sujeito_inundacao_a", A, veg[4][0], {})]
    f += [("constr_edificacao_p", P, p, dict(tipo=t, nome=n)) for p, t, n in (((200, 300), 98, None), ((400, 700), 98, None))]
    return f


def curvas(mdt, passo=10):
    ds = gdal.Open(mdt)
    m = (ogr.GetDriverByName("MEM") or ogr.GetDriverByName("Memory")).CreateDataSource("x")
    c = m.CreateLayer("c", None, ogr.wkbLineString)
    c.CreateField(ogr.FieldDefn("cota", ogr.OFTReal))
    gdal.ContourGenerate(ds.GetRasterBand(1), passo, 0, [], 0, 0, c, -1, 0)
    q = ogr.CreateGeometryFromWkt("POLYGON((0 0,2000 0,2000 2000,0 2000,0 0))")
    out = []
    for f in c:
        r = ogr.Geometry(ogr.wkbLineString)
        for x, y, *_ in f.GetGeometryRef().GetPoints():
            r.AddPoint_2D((x - LON) / DX, (y - LAT) / DY)
        g = r.Simplify(1).Intersection(q)
        for h in [g] if g.GetGeometryCount() == 0 else [g.GetGeometryRef(i) for i in range(g.GetGeometryCount())]:
            if h.Length() > 100:
                out.append(([(x, y) for x, y, *_ in h.GetPoints()], int(f.GetField(0))))
    return out


def tipo_ogr(t):
    return ogr.OFTString if t.startswith("varchar") or t in ("text", "uuid") else ogr.OFTReal if t in ("real", "double precision") else ogr.OFTInteger


def cria(pasta, modelo, versao="2.0"):
    """Banco, MDT e imagem numa pasta. Devolve os três caminhos."""
    os.makedirs(pasta, exist_ok=True)
    s = osr.SpatialReference()
    s.ImportFromEPSG(4674)
    n = 520
    xx, yy = np.meshgrid(np.arange(n) * 5 - 300 + 2.5, 2300 - np.arange(n) * 5 - 2.5)
    mdt = os.path.join(pasta, "mdt.tif")
    ds = gdal.GetDriverByName("GTiff").Create(mdt, n, n, 1, gdal.GDT_Float32)
    ds.SetGeoTransform((LON - 300 * DX, 5 * DX, 0, LAT + 2300 * DY, 0, -5 * DY))
    ds.SetProjection(s.ExportToWkt())
    ds.GetRasterBand(1).WriteArray(cota(xx, yy).astype(np.float32))
    ds = None
    img = os.path.join(pasta, "imagem.tif")
    ds = gdal.GetDriverByName("GTiff").Create(img, 500, 500, 3, gdal.GDT_Byte)
    ds.SetGeoTransform((LON, 4 * DX, 0, LAT + 2000 * DY, 0, -4 * DY))
    ds.SetProjection(s.ExportToWkt())
    for i, v in enumerate((90, 120, 70)):
        ds.GetRasterBand(i + 1).WriteArray(np.full((500, 500), v, np.uint8))
    ds = None
    banco = os.path.join(pasta, "banco.gpkg")
    if os.path.exists(banco):
        os.remove(banco)
    g = osr.SpatialReference()
    g.ImportFromEPSG(4674)
    d = ogr.GetDriverByName("GPKG").CreateDataSource(banco)
    TG = dict(p=ogr.wkbMultiPoint, l=ogr.wkbMultiLineString, a=ogr.wkbMultiPolygon)
    cams = modelo[versao]["camadas"]
    for nome in LISTA:
        c = d.CreateLayer(nome, g, TG[nome[-1]], ["GEOMETRY_NAME=geom"])
        c.CreateField(ogr.FieldDefn("id", ogr.OFTString))
        for a in cams[nome]["atributos"]:
            c.CreateField(ogr.FieldDefn(a["nome"], tipo_ogr(a["tipo"])))
    for q in "pla":
        c = d.CreateLayer(f"aux_revisao_{q}", g, TG[q], ["GEOMETRY_NAME=geom"])
        for a, t in (("id", 4), ("descricao", 4), ("subfase_id", 0), ("corrigido", 0), ("justificativa", 4), ("observacao", 4)):
            c.CreateField(ogr.FieldDefn(a, t))
    c = d.CreateLayer("aux_moldura_a", g, ogr.wkbMultiPolygon, ["GEOMETRY_NAME=geom"])
    c = d = None
    B = Banco(banco)
    for cam, _, pts, at in feicoes() + [("elemnat_curva_nivel_l", "l", p, dict(cota=v, indice=1 if v % 50 == 0 else 2)) for p, v in curvas(mdt)] + [("aux_moldura_a", "a", [(0, 0), (2000, 0), (2000, 2000), (0, 2000), (0, 0)], {})]:
        base = {}
        for a in cams.get(cam, dict(atributos=[]))["atributos"]:
            if not a["nulo"] and a["nome"] != "cota":
                dom = [int(k) for k in modelo[versao]["dominios"].get(a.get("dominio"), {}) if int(k) != 9999]
                v = PADRAO.get(a["nome"], 0)
                base[a["nome"]] = v if v in dom or not dom else min(dom)
        B.nova(cam, pts, dict(base, **at))
    return banco, mdt, img


class Banco:
    """Edição direta do arquivo, em metros do terreno simulado, para montar e para estragar."""

    def __init__(self, caminho):
        self.caminho = caminho
        self.c = {}

    def cam(self, n):
        if n not in self.c:
            self.c[n] = QgsVectorLayer(f"{self.caminho}|layername={n}", n, "ogr")
            assert self.c[n].isValid(), n
        return self.c[n]

    def _geo(self, n, pts):
        q = lambda p: QgsPointXY(LON + p[0] * DX, LAT + p[1] * DY)
        if n.endswith("_p"):
            g = QgsGeometry.fromPointXY(q(pts))
        elif n.endswith("_l"):
            g = QgsGeometry.fromPolylineXY([q(p) for p in pts])
        else:
            g = QgsGeometry.fromPolygonXY([[q(p) for p in a] for a in (pts if isinstance(pts[0][0], (tuple, list)) else [pts])])
        g.convertToMultiType()
        return g

    def nova(self, n, pts, at):
        c = self.cam(n)
        f = QgsFeature(c.fields())
        f.setGeometry(self._geo(n, pts))
        for k, v in dict(dict(id=str(uuid.uuid4())), **at).items():
            i = c.fields().indexOf(k)
            if i >= 0:
                f.setAttribute(i, v)
        ok, _ = c.dataProvider().addFeatures([f])
        assert ok, n

    def geom(self, n, fid, pts):
        assert self.cam(n).dataProvider().changeGeometryValues({fid: self._geo(n, pts)})

    def atrib(self, n, fid, campo, v):
        assert self.cam(n).dataProvider().changeAttributeValues({fid: {self.cam(n).fields().indexOf(campo): v}})

    def apaga(self, n, *fids):
        assert self.cam(n).dataProvider().deleteFeatures(list(fids))

    def estraga(self):
        """Uma leva de erros que as regras têm de achar. Devolve os códigos esperados."""
        V, D, VEG = "infra_via_deslocamento_l", "elemnat_trecho_drenagem_l", "cobter_vegetacao_a"
        self.apaga(VEG, 4)                                                                    # C01: buraco com o centroide dentro
        self.apaga(VEG, 6)                                                                    # C01: buraco sem centroide
        self.apaga("centroide_vegetacao_p", 6)
        self.geom(VEG, 1, [(0, 1000), (599.4, 1000), (599.4, 2000), (0, 2000), (0, 1000)])    # C01: fresta de 60 cm
        self.geom(VEG, 7, [(1088, 0), (1500, 0), (1500, 500), (1500, 1000), (1480, 1000), (1088, 1000), (1088, 0)])  # C02: passa 12 m do delimitador
        self.nova("centroide_vegetacao_p", (1900, 900), dict(tipo=601, sujeito_inundacao=2))  # C04
        self.atrib(VEG, 2, "tipo", 701)                                                       # C05
        self.apaga("centroide_area_edificada_p", 1)                                           # C03
        self.geom(V, 6, [(1000, 1000.6), (1000, 2000)])                                       # K01: 60 cm
        self.geom(V, 5, [(1520, 1000), (1999.4, 1000)])                                       # K03
        self.nova(V, [(300, 1000), (300, 1100)], dict(tipo=2, tipo_elemento_viario=97))       # K04, M04
        self.geom(D, 2, [(1500, 500), (2000, 500)])                                           # vem da moldura: K09 não vê; o MDT sobe
        self.geom(D, 1, [(1500, 500), (1500, 1000), (1500, 1500), (1500, 2000)])              # K09
        self.atrib(V, 4, "tipo_elemento_viario", 97)                                          # K10 no lugar da ponte
        self.nova("constr_edificacao_p", (800, 350), dict(tipo=98, visivel=1))                # R02
        self.nova("constr_edificacao_p", (450, 200), dict(tipo=0, visivel=1))                 # R04
        self.geom("elemnat_terreno_sujeito_inundacao_a", 1, [(1500, 700), (2000, 700), (2000, 1000), (1500, 1000), (1500, 700)])  # R07
        self.atrib("elemnat_curva_nivel_l", 2, "cota", 124)                                   # R05
        self.atrib(V, 1, "tipo", 7777)                                                        # A02
        self.atrib(V, 2, "nome", " Rua  A ")                                                  # A03
        self.nova("infra_ferrovia_l", [(1700, 1100), (1700, 1200), (1700, 1200), (1700, 1400)], {})  # G03
        self.nova(V, [(1700, 1700), (1900, 1700)], dict(tipo=2, tipo_elemento_viario=97))     # K08
        return {"C01", "C02", "C03", "C04", "C05", "K01", "K03", "K04", "K08", "K09", "K10", "M04", "R02", "R04", "R05", "R07", "A02", "A03", "G03"}


def abre(banco, mdt, img):
    p = QgsProject.instance()
    p.clear()
    d = ogr.Open(banco)
    nomes = [d.GetLayer(i).GetName() for i in range(d.GetLayerCount())]
    d = None
    p.addMapLayers([QgsVectorLayer(f"{banco}|layername={n}", n, "ogr") for n in nomes])
    p.addMapLayers([QgsRasterLayer(img, "imagem"), QgsRasterLayer(mdt, "mdt")])
