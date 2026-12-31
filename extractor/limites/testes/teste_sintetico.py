# -*- coding: utf-8 -*-
"""Teste sem internet: cena inventada com fronteira num rio, divisa numa via e numa cerca, unidades de conservação e terras indígenas que se sobrepõem, área sem dados do operador e pontos de controle, na EDGV Topo 2.0 e na 1.4.

Rode com o Python do QGIS 4: python testes/teste_sintetico.py [pasta de saída]
Com a variável DSGTOOLS apontando para a pasta que contém o complemento DsgTools, testa também a conferência final com as rotinas dele.
"""
import math
import os
import sys
import tempfile
import types
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from qgis.core import NULL, QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsField, QgsFields, QgsGeometry, QgsPointXY, QgsProject, QgsRasterLayer, QgsVectorFileWriter, QgsVectorLayer, QgsWkbTypes  # noqa: E402
from qgis.PyQt.QtCore import QMetaType  # noqa: E402
from qgis.PyQt.QtGui import QColor, QImage, QPainter  # noqa: E402
from lim_dsg import Limites  # noqa: E402

UTM, GEO, X0, Y0, LADO = "EPSG:31982", "EPSG:4674", 740000.0, 7160000.0, 4000.0
S, N = QMetaType.Type.QString, QMetaType.Type.Int
LIM = [("limite_legal", N), ("limite_especial", N), ("em_litigio", N)]
RIO = [(-300, 1000), (600, 1120), (1400, 940), (2000, 1000), (2700, 1150), (3400, 1020), (4300, 1100)]
VIA = [(2000, 1000), (2030, 1800), (1980, 2600), (2010, 3400), (2000, 4300)]
VIA2 = [(-300, 3000), (1000, 3050), (1990, 3000), (3000, 2950), (4300, 3010)]
CERCA = [(600, 1120), (640, 1900), (1500, 1950), (1520, 2700)]


def desloca(p, d):
    """Linha da fonte: a mesma, imprecisa."""
    return [(x + d * math.sin(i * 2.1), y + d * math.cos(i * 1.7)) for i, (x, y) in enumerate(p)]


FRONTEIRA, DIVISA = desloca(RIO, 25), desloca(VIA, 25)
DIVISA[0] = FRONTEIRA[3]
MUNICIPIOS = [(FRONTEIRA[:4] + DIVISA[1:] + [(-300, 4300)], dict(nm_mun="Vila do Oeste", cd_mun="4199901")), (FRONTEIRA[3:] + [(4300, 4300)] + DIVISA[:0:-1], dict(nm_mun="Vila do Leste", cd_mun="4199902"))]
PARQUE = [(600, 1120), (640, 1900), (1500, 1950), (1520, 2700), (2900, 2700), (2900, 1080), *FRONTEIRA[3:0:-1]]
CONSERVACAO = [(PARQUE, dict(nome="PARQUE ESTADUAL DAS ANTAS", categoria="Parque"))]
INDIGENAS = [([(2400, 2000), (3500, 2000), (3500, 2700), (2400, 2700)], dict(terrai_nom="Rio Claro", fase_ti="Declarada")),
             ([(3300, 2300), (3800, 2300), (3800, 2600), (3300, 2600)], dict(terrai_nom="Rio Escuro", fase_ti="Delimitada"))]
NUVEM = [(3000, 3400), (3600, 3400), (3600, 3800), (3000, 3800)]
MARCOS = [((2700, 1150), dict(cod="MF-1", classe="marco de fronteira", h=171.5)), ((1000, 3300), dict(cod="SAT 9001", classe="SAT", h=402.0)), ((9000, 9000), dict(cod="longe", classe="SAT", h=1.0))]


def esvazia():
    """Fecha as camadas antes de trocar de cena."""
    QgsProject.instance().removeAllMapLayers()


def camada(nome, geom, campos, feicoes, arq=None):
    """Camada no banco (com id e, na 2.0, geocodigo) ou, sem arq, temporária."""
    t = QgsCoordinateTransform(QgsCoordinateReferenceSystem(UTM), QgsCoordinateReferenceSystem(GEO), QgsProject.instance())
    fs, lote = QgsFields(), []
    for a, tp in campos:
        fs.append(QgsField(a, tp))
    for pts, at in feicoes:
        q = [t.transform(QgsPointXY(X0 + x, Y0 + y)) for x, y in ([pts] if geom == "Point" else pts)]
        g = QgsGeometry.fromPointXY(q[0]) if geom == "Point" else QgsGeometry.fromPolygonXY([q + q[:1]]) if geom == "Polygon" else QgsGeometry.fromPolylineXY(q)
        g.convertToMultiType()
        f = QgsFeature(fs)
        f.setGeometry(g)
        for a, _ in campos:
            f.setAttribute(a, str(uuid.uuid4()) if a in ("id", "geocodigo") and arq else at.get(a, NULL))
        lote.append(f)
    if not arq:
        c = QgsVectorLayer(f"Multi{geom}?crs={GEO}", nome, "memory")
        c.dataProvider().addAttributes(fs.toList())
        c.updateFields()
        c.dataProvider().addFeatures(lote)
    else:
        o = QgsVectorFileWriter.SaveVectorOptions()
        o.driverName, o.layerName, o.layerOptions = "GPKG", nome, ["GEOMETRY_NAME=geom", "FID=fid"]
        if os.path.exists(arq):
            o.actionOnExistingFile = QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
        w = QgsVectorFileWriter.create(arq, fs, getattr(QgsWkbTypes.Type, "Multi" + geom), QgsCoordinateReferenceSystem(GEO), QgsProject.instance().transformContext(), o)
        for f in lote:
            w.addFeature(f)
        del w
        c = QgsVectorLayer(f"{arq}|layername={nome}", nome, "ogr")
    QgsProject.instance().addMapLayer(c)
    return c


def cena(pasta, modelo="2.0"):
    """Monta o banco, as fontes e a imagem no projeto. Devolve (área em graus, banco)."""
    esvazia()
    arq = os.path.join(pasta, f"cena_{modelo}.gpkg")
    for f in (arq, arq + "-wal", arq + "-shm"):
        if os.path.exists(f):
            os.remove(f)
    base = [("id", S)] + ([("geocodigo", S)] if modelo == "2.0" else [])
    lim, sem = (LIM, dict(limite_legal=97, limite_especial=2, em_litigio=2)) if modelo == "2.0" else ([], {})
    camada("elemnat_trecho_drenagem_l", "LineString", base + [("nome", S), ("tipo", N)] + lim, [(RIO[:3], dict(sem, nome="Rio da Fronteira", tipo=1)), (RIO[2:], dict(sem, nome="Rio da Fronteira", tipo=1))], arq)
    camada("infra_via_deslocamento_l", "LineString", base + [("tipo", N)] + lim, [(VIA, dict(sem, tipo=2)), (VIA2, dict(sem, tipo=3))], arq)
    camada("llp_delimitacao_fisica_l", "LineString", base + [("tipo", N)] + lim, [(CERCA, dict(sem, tipo=1))], arq)
    camada("municipios", "Polygon", [("nm_mun", S), ("cd_mun", S)], MUNICIPIOS)
    camada("conservacao", "Polygon", [("nome", S), ("categoria", S)], CONSERVACAO)
    camada("indigenas", "Polygon", [("terrai_nom", S), ("fase_ti", S)], INDIGENAS)
    camada("marcos", "Point", [("cod", S), ("classe", S), ("h", QMetaType.Type.Double)], MARCOS)
    png = os.path.join(pasta, "imagem.png")
    if not os.path.exists(png):  # 4 m por pixel, com textura e um retângulo preto, sem imagem
        n = int(LADO / 4)
        im = QImage(n, n, QImage.Format.Format_RGB32)
        for i in range(n):
            for j in range(n):
                v = (i * 7 + j * 13 + i * j) % 23
                im.setPixelColor(j, i, QColor(120 + v, 110 + v, 80 + v))
        P = QPainter(im)
        P.fillRect(int(NUVEM[0][0] / 4), int((LADO - NUVEM[2][1]) / 4), 150, 100, QColor(0, 0, 0))
        P.end()
        im.save(png)
        with open(png[:-3] + "pgw", "w") as f:
            f.write(f"4\n0\n0\n-4\n{X0 + 2}\n{Y0 + LADO - 2}\n")
    im = QgsRasterLayer(png, "imagem")
    im.setCrs(QgsCoordinateReferenceSystem(UTM))
    QgsProject.instance().addMapLayer(im)
    t = QgsCoordinateTransform(QgsCoordinateReferenceSystem(UTM), QgsCoordinateReferenceSystem(GEO), QgsProject.instance())
    a, b = t.transform(QgsPointXY(X0 + 150, Y0 + 150)), t.transform(QgsPointXY(X0 + LADO - 150, Y0 + LADO - 150))
    return [a.x(), a.y(), b.x(), b.y()], arq


def inteiro_ou(v):
    return None if v is None or v == NULL else int(v)


def tabela(nome, *campos):
    return sorted(tuple(None if f[a] == NULL else f[a] for a in campos) for f in QgsProject.instance().mapLayersByName(nome)[0].getFeatures())


def km(nome, exp="TRUE"):
    """Metros de linha com um valor, medidos em UTM."""
    c = QgsProject.instance().mapLayersByName(nome)[0]
    t, n = QgsCoordinateTransform(c.crs(), QgsCoordinateReferenceSystem(UTM), QgsProject.instance()), 0.0
    for f in c.getFeatures(exp):
        g = QgsGeometry(f.geometry())
        g.transform(t)
        n += g.length()
    return n


def perto(a, b, d):
    assert abs(a - b) <= d, (a, b)


def certo(r):
    assert "erro" not in r, r
    return r


def lugar(*l):
    return [[X0 + x, Y0 + y] for x, y in l]


def censo_falso(self, geos):
    """No lugar do IBGE, para o teste não usar a rede."""
    return {g: 10000 + int(g[-4:]) for g in geos}


def sem_rede(self, geos):
    raise RuntimeError("sem rede")


def executa(t, area):
    """As decisões certas da cena."""
    certo(t.definir(imagem="imagem", area=area))
    certo(t.criar_camadas())
    assert not t.prerequisitos().get("drenagem") is None
    if t.novo:  # sem rede a população fica vazia, com aviso; com a rede de volta, censo() a preenche
        type(t)._censo_ibge = sem_rede
        assert "não obtida" in certo(t.fontes(camada="municipios", classe="municipio", origem="oficial"))["populacao"]
        assert not any(x["populacao"] for x in t.est["T"].values())
        type(t)._censo_ibge = censo_falso
        t.aceitar([k for k, x in t.est["T"].items() if x["nivel"] == 3])
        assert "população vazia" in t.validar()["avisos"]
        assert certo(t.censo())["mudou"] and not certo(t.censo())["mudou"]
        assert all(x["populacao"] == 10000 + int(x["geocodigo"][-4:]) for x in t.est["T"].values() if x["nivel"] == 3)
    else:
        certo(t.fontes(camada="municipios", classe="municipio", origem="oficial"))
    certo(t.fontes(camada="conservacao", classe="uc", origem="oficial"))
    certo(t.fontes(camada="indigenas", classe="ti", origem="oficial"))
    x = list(t.est["X"])
    assert len(x) == 1, t.est["X"]
    assert t.validar()["erros"]["região sem definição"] == 1
    certo(t.exterior(x[0], pais="ARG"))
    certo(t.aceitar())
    m = t.procurar_sem_imagem()["manchas"]
    assert len(m) == 1, m
    perto(m[0]["ha"], 24, 2)
    certo(t.area_sem_dados("imagem sem cobertura", pontos=lugar(*NUVEM)))
    certo(t.pontos_controle("marcos", campos=dict(cod_ponto="cod", tipo="classe", altitude_ortometrica="h"), fixos=dict(sistema_geodesico=2, orgao_responsavel="órgão inventado", situacao_marco=1, tipo_ref=3, referencial_altim=1),
                            mapa=dict(tipo={"SAT": 8, "marco de fronteira": 1})))
    certo(t.limites())
    certo(t.marcar_vistos(list(t.est["P"])))


def liga_dsgtools(pasta):
    """Carrega só os algoritmos do DSGTools, sem a interface."""
    plug = os.path.join(os.path.dirname(os.path.abspath(sys.modules["qgis"].__file__)), "..", "plugins")
    sys.path[:0] = [pasta, plug]
    from processing.core.Processing import Processing
    Processing.initialize()
    m = types.ModuleType("DsgTools")
    m.__path__ = [os.path.join(pasta, "DsgTools")]
    sys.modules["DsgTools"], sys.modules["DsgTools.resources"] = m, types.ModuleType("DsgTools.resources")
    from DsgTools.core.DSGToolsProcessingAlgs.dsgtoolsProcessingAlgorithmProvider import DSGToolsProcessingAlgorithmProvider
    pr = DSGToolsProcessingAlgorithmProvider()
    QgsApplication.processingRegistry().addProvider(pr)
    return pr


def diretrizes(pasta):
    """Imagem do sistema, ordem das fontes e OpenStreetMap só para consulta."""
    area, _ = cena(pasta)
    t = Limites(tempfile.mkdtemp())
    assert "erro" in t.imagem_google()
    g = QgsRasterLayer("type=xyz&url=https://mt1.google.com/vt/lyrs%3Ds%26x%3D{x}%26y%3D{y}%26z%3D{z}", "satelite", "wms")
    QgsProject.instance().addMapLayer(g)
    assert "erro" in t.definir(imagem="satelite", area=area)
    certo(t.definir(imagem="imagem", area=area))
    certo(t.criar_camadas())
    type(t)._censo_ibge = censo_falso
    # a mesma terra indígena em três fontes, em qualquer ordem: ficam os atributos da mais bem colocada
    TI = INDIGENAS[0][0]
    for i, (nome, fase) in enumerate((("Rio Claro Oficial", "Declarada"), ("Rio Claro da Carta", "Delimitada"), ("Rio Claro de Outro", "Delimitada"))):
        camada(f"f{i + 1}", "Polygon", [("terrai_nom", S), ("fase_ti", S)], [(desloca(TI, 3 * i), dict(terrai_nom=nome, fase_ti=fase))])
    for ordem in ((1, 2, 3), (3, 2, 1), (2, 3, 1)):
        u = Limites(tempfile.mkdtemp())
        certo(u.definir(imagem="imagem", area=area))
        for i in ordem:
            certo(u.fontes(camada=f"f{i}", classe="ti", origem=("oficial", "carta", "outra")[i - 1]))
        x = [x for x in u.est["T"].values() if x["reg"] == "especial" and x["sit"] != "fora"]
        assert len(x) == 1 and "Oficial" in x[0]["nome"], (ordem, x)
        k = next(k for k, y in u.est["T"].items() if y is x[0])
        assert "erro" in u.identificar(k, nome="Outro nome", fonte="sítio qualquer", origem="outra")
        assert "erro" in u.identificar(k, nome="Outro nome")
    assert "erro" in u.fontes(camada="f1", classe="ti"), "aceitou fonte sem origem"
    # OpenStreetMap: não entra como fonte nem como cópia
    camada("osm_limites", "Polygon", [("terrai_nom", S), ("osm_id", S)], [(TI, dict(terrai_nom="Rio Claro", osm_id="1"))])
    assert "erro" in t.fontes("osm") and "erro" in t.fontes(camada="osm_limites", classe="ti", origem="outra")
    t.est["osm"] = [dict(nome="Parque Inventado", wkt=QgsGeometry.fromPolygonXY([[QgsPointXY(*q) for q in lugar(*(PARQUE + PARQUE[:1]))]]).asWkt(1))]
    assert "erro" in t.novo_territorio(2, "Parque Inventado", "imagem", lugar(*PARQUE), origem="operador"), "aceitou os vértices do OSM"
    assert not t.est["T"]


def roda(pasta, modelo, dsg=False):
    novo = modelo == "2.0"
    area, arq = cena(pasta, modelo)
    t = Limites(tempfile.mkdtemp())
    executa(t, area)
    for k in [k for k, c in t.est["C"].items()]:
        falta = [a for a, v in t.est["C"][k]["at"].items() if v == 9999]
        if falta:
            print(modelo, k, "a preencher:", falta)
    v = t.validar()
    graves = {k: n for k, n in v["erros"].items() if k != "atributo"}
    assert not graves, v
    assert t.duvida(list(t.est["P"])[0], "simulada, confira") == {"duvidas": 1}
    g = certo(t.gravar(mesmo_com_pendencias=True, salvar=True))
    assert sum("duvida: simulada, confira" in str(f["observacao"]) for c in t._camadas_gravadas() if c and c.fields().indexOf("observacao") >= 0 for f in c.getFeatures()) == 1, "a dúvida tem de ir para a feição"
    assert g["conferencia"]["ok"], g
    if dsg:
        d = g["dsgtools"]
        assert d["feita"] and d["antes"]["vertices_nao_compartilhados"] and not any(d["depois"].values()), d
        print("  DSGTools:", d["antes"], "->", d["depois"], d["corrigido"])
        # estraga de propósito e corrige de novo
        for nome, muda in (("infra_via_deslocamento_l", lambda l: l[:2] + l[1:]), ("elemnat_trecho_drenagem_l", lambda l: l[:-1] + l[-1:] * 2)):
            c = QgsProject.instance().mapLayersByName(nome)[0]
            f = max(c.getFeatures(), key=lambda f: f.geometry().length() if inteiro_ou(f["limite_legal"] if novo else 1) in (1, 3) else 0)
            c.dataProvider().changeGeometryValues({f.id(): QgsGeometry.fromMultiPolylineXY([muda(f.geometry().asMultiPolyline()[0])])})
        d = certo(t.rotinas_dsgtools(salvar=True))
        assert d["feita"] and d["antes"]["geometrias_invalidas"] and not any(d["depois"].values()), d
        print("  estragado:", d["antes"], "->", d["depois"], d["corrigido"])
    else:
        assert not g["dsgtools"]["feita"] and "NÃO" in g["dsgtools"]["aviso"]
    m = certo(t.gravar(mesmo_com_pendencias=True, salvar=True))["o_que_mudou"]
    assert not m, ("regravar mexeu no banco", m)
    esp = tabela("centroide_limite_especial_p", "nome", "tipo")
    assert {x[0] for x in esp} == {"Parque Estadual das Antas", "Terra Indígena Rio Claro"} and {x[1] for x in esp} == {2, 32}, esp
    assert {x[0] for x in tabela("llp_limite_especial_a", "nome")} == {"Parque Estadual das Antas", "Terra Indígena Rio Claro", "Terra Indígena Rio Escuro"}  # a do mesmo tipo vai direto
    assert len(tabela("llp_area_sem_dados_a", "id")) == 2 and len(tabela("centroide_area_sem_dados_p", "id")) == 2
    assert len(tabela("llp_ponto_controle_p", "id")) == 2
    if novo:
        n = {(a, b) for a, b in tabela("centroide_limite_legal_p", "tipo", "nome")}
        assert n == {(1, "Brasil"), (1, "Argentina"), (2, "Paraná"), (3, "Vila do Oeste"), (3, "Vila do Leste")}, n
        perto(km("elemnat_trecho_drenagem_l", '"limite_legal"=1'), 3697, 30)
        perto(km("infra_via_deslocamento_l", '"limite_legal"=3'), 2890, 30)
        assert km("infra_via_deslocamento_l", '"limite_legal"<>3 and "limite_legal"<>97') == 0
        perto(km("llp_delimitacao_fisica_l", '"limite_especial"=1'), 2390, 80)
        assert km("elemnat_trecho_drenagem_l", '"limite_especial"=1') > 2000  # o parque vai até a fronteira: a mesma linha leva os dois
        assert km("delimitador_limite_legal_l") < 1
    else:
        assert {x[0] for x in tabela("llp_unidade_federacao_a", "sigla")} == {18} and len(tabela("llp_pais_a", "nome")) == 2
        assert {x[0] for x in tabela("llp_limite_legal_l", "tipo")} == {1}
        assert km("delimitador_limite_especial_l") > 6000  # na 1.4 a linha é desenhada também em cima da cerca; só não se repete na do limite legal
    assert os.path.getsize(t.relatorio()["arquivo"]) > 1500 and t.tabela_atributos() and len(t.ficha()) >= 6
    # corretor: carregar e regravar não muda nada; o que se estraga volta a fechar
    c = Limites(tempfile.mkdtemp())
    certo(c.definir(imagem="imagem", area=area))
    r = certo(c.carregar_do_destino())
    m = certo(c.gravar(mesmo_com_pendencias=True, salvar=True))["o_que_mudou"]
    assert not m, ("o corretor mexeu no que estava certo", m, r["avisos"])
    antes = {n: tabela(n, "nome", "tipo") for n in ("centroide_limite_especial_p", "llp_limite_especial_a")}
    lay = QgsProject.instance().mapLayersByName("centroide_limite_especial_p")[0]
    alvo = [f for f in lay.getFeatures() if f["tipo"] == 32]
    q = QgsGeometry(alvo[0].geometry())
    q.transform(QgsCoordinateTransform(lay.crs(), QgsCoordinateReferenceSystem(UTM), QgsProject.instance()))
    q = q.centroid().asPoint()
    lay.dataProvider().deleteFeatures([alvo[0].id()])
    rev = QgsProject.instance().mapLayersByName("aux_revisao_p")[0]
    f = QgsFeature(rev.fields())
    f.setGeometry(alvo[0].geometry())
    for a, z in dict(id=str(uuid.uuid4()), descricao="Face sem centroide", corrigido=2).items():
        i = rev.fields().indexOf(a)
        f.setAttribute(i, False if a == "corrigido" and rev.fields()[i].type() == QMetaType.Type.Bool else z)
    assert rev.dataProvider().addFeatures([f])[0]
    c = Limites(tempfile.mkdtemp())
    certo(c.definir(imagem="imagem", area=area))
    certo(c.carregar_do_destino())
    fl = c.flags()["flags"]
    assert len(fl) == 1, fl
    k = next((k for k, x in c.est["T"].items() if x["reg"] == "especial" and x["tipo"] == 32), None) or certo(c.novo_territorio(32, "Parque Estadual das Antas", "banco", [[q.x() + a, q.y() + b] for a, b in ((-5, -5), (5, -5), (5, 5))], origem="operador"))["id"]
    certo(c.face([[q.x(), q.y()]], k))
    certo(c.gravar(mesmo_com_pendencias=True, salvar=True))
    assert certo(c.fechar_flag("aux_revisao_p", fl[0]["fid"], "Centroide reposto"))["fechado"]
    assert rev.commitChanges() and c.flags()["abertos"] == 0
    assert antes == {n: tabela(n, "nome", "tipo") for n in antes}, "o corretor não refez o centroide"
    return t


def costa(pasta):
    """O mesmo rio como margem de mar: o limite internacional corre na costa e não há área sem dados."""
    area, arq = cena(pasta)
    camada("delimitador_massa_dagua_l", "LineString", [("id", S), ("geocodigo", S), ("tipo", N)] + LIM, [(RIO, dict(tipo=2, limite_legal=97, limite_especial=2, em_litigio=2))], arq)
    t = Limites(tempfile.mkdtemp())
    certo(t.definir(imagem="imagem", area=area))
    lay = QgsProject.instance().mapLayersByName("elemnat_trecho_drenagem_l")[0]
    lay.dataProvider().truncate()
    certo(t.criar_camadas())
    certo(t.fontes(camada="municipios", classe="municipio", origem="oficial"))
    certo(t.exterior("X1", mar=True))
    certo(t.aceitar())
    certo(t.limites())
    # desfazer, traçar e apagar
    n = len(t.est["P"])
    k = certo(t.tracar(lugar((2500, 3500), (2600, 3700)), "especial"))["trechos"][0]["id"]
    certo(t.apagar(k, "teste"))
    certo(t.desfazer())
    assert k in t.est["P"]
    certo(t.desfazer())
    assert len(t.est["P"]) == n
    certo(t.marcar_vistos(list(t.est["P"])))
    g = certo(t.gravar(salvar=True))
    assert g["conferencia"]["ok"], g
    perto(km("delimitador_massa_dagua_l", '"limite_legal"=1'), 3697, 30)
    assert not tabela("llp_area_sem_dados_a", "id")


if __name__ == "__main__":
    app = QgsApplication([], False)
    app.initQgis()
    p = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp()
    os.makedirs(p, exist_ok=True)
    pr = liga_dsgtools(os.environ["DSGTOOLS"]) if os.environ.get("DSGTOOLS") else None
    diretrizes(p)
    print("Imagem, ordem das fontes e OSM: certo")
    roda(p, "2.0", bool(pr))
    print("Topo 2.0: certo")
    roda(p, "1.4", bool(pr))
    print("Topo 1.4: certo")
    costa(p)
    print("Costa, desfazer, traçar e apagar: certo")
    esvazia()
    sys.stdout.flush()
    os._exit(0)
