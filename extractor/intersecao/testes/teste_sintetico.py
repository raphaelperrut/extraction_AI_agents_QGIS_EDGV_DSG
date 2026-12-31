# -*- coding: utf-8 -*-
"""Teste sem internet: cena inventada com ponte, vau, bueiro, pista dupla, ponte ferroviária, passagem em nível, viaduto pronto e túnel, na EDGV Topo 2.0 e na 1.4.

Rode com o Python do QGIS 4: python testes/teste_sintetico.py [pasta de saída]
"""
import math
import os
import sys
import tempfile
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from qgis.core import QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsField, QgsFields, QgsGeometry, QgsPointXY, QgsProject, QgsRasterLayer, QgsVectorFileWriter, QgsVectorLayer, QgsWkbTypes, NULL  # noqa: E402
from qgis.PyQt.QtCore import QMetaType, QPointF  # noqa: E402
from qgis.PyQt.QtGui import QColor, QImage, QPainter, QPen, QPolygonF  # noqa: E402

UTM, GEO, X0, Y0, LADO = "EPSG:31982", "EPSG:4674", 790000.0, 8870000.0, 1000.0
S, N = QMetaType.Type.QString, QMetaType.Type.Int
VIA = [("id", S), ("geocodigo", S), ("tipo", N), ("nome", S), ("sigla", S), ("revestimento", N), ("nr_faixas", S), ("nr_pistas", S), ("tipo_elemento_viario", N), ("nome_elemento_viario", S),
       ("posicao_pista_elemento_viario", N), ("material_construcao_elemento_viario", N), ("observacao", S)]
FER = [("id", S), ("geocodigo", S), ("nome", S), ("posicao_relativa", N), ("tipo_elemento_viario", N), ("nome_elemento_viario", S), ("material_construcao_elemento_viario", N)]
HID = [("id", S), ("geocodigo", S), ("nome", S), ("em_galeria_bueiro", N)]
RIO = [(500, -50), (505, 300), (500, 560), (498, 700), (500, 900), (500, 1050)]
NORMAL = dict(tipo_elemento_viario=97, posicao_pista_elemento_viario=97, material_construcao_elemento_viario=97)
VIAS = [([(-50, 100), (1050, 100)], dict(tipo=2, sigla="BR-000", revestimento=3, nr_faixas="2", nr_pistas="1", **NORMAL)),                    # 0 ponte com guarda-corpo
        ([(-50, 200), (470, 200)], dict(tipo=3, revestimento=1, nr_faixas="1", nr_pistas="1", **NORMAL)),                                      # 1 vau; nó a 30 m do rio
        ([(470, 200), (1050, 200)], dict(tipo=3, revestimento=1, nr_faixas="1", nr_pistas="1", **NORMAL)),
        ([(-50, 400), (1050, 400)], dict(tipo=5, revestimento=3, nr_faixas="2", nr_pistas="2", **NORMAL)),                                     # 3 e 4 pista dupla sobre o mesmo bueiro
        ([(-50, 414), (1050, 414)], dict(tipo=5, revestimento=3, nr_faixas="2", nr_pistas="2", **NORMAL)),
        ([(-50, 630), (1050, 630)], dict(tipo=2, sigla="TO-000", revestimento=3, nr_faixas="2", nr_pistas="1", **NORMAL)),                     # 5 massa d'água de 60 m
        ([(-50, 720), (800, 720)], dict(tipo=5, revestimento=3, nr_faixas="4", nr_pistas="2", **NORMAL)),                                      # 6 túnel
        ([(800, 720), (860, 720)], dict(NORMAL, tipo=5, revestimento=3, nr_faixas="4", nr_pistas="2", tipo_elemento_viario=302, material_construcao_elemento_viario=2, posicao_pista_elemento_viario=12)),   # 7 viaduto já feito
        ([(860, 720), (1050, 720)], dict(tipo=5, revestimento=3, nr_faixas="4", nr_pistas="2", **NORMAL))]
FERROVIA = [([(780, -50), (830, 1050)], dict(posicao_relativa=2, tipo_elemento_viario=97, material_construcao_elemento_viario=97)),
            ([(-50, 850), (1050, 850)], dict(posicao_relativa=2, tipo_elemento_viario=97, material_construcao_elemento_viario=97))]
AGUA = [[(470, 580), (530, 580), (530, 680), (470, 680), (470, 580)]]


def esvazia():
    """Fecha as camadas antes de trocar de cena."""
    QgsProject.instance().removeAllMapLayers()


def pinta(arq):
    """Imagem de 25 cm com terra, vias, rio, água e guarda-corpo."""
    n = int(LADO * 4)
    im = QImage(n, n, QImage.Format.Format_RGB32)
    im.fill(QColor(150, 120, 90))
    P = QPainter(im)

    def tr(pts):
        return QPolygonF([QPointF(x * 4, (LADO - y) * 4) for x, y in pts])

    def risco(pts, larg, cor):
        P.setPen(QPen(QColor(*cor), larg * 4))
        P.drawPolyline(tr(pts))
    P.setBrush(QColor(30, 45, 60))
    P.drawPolygon(tr(AGUA[0]))
    risco(RIO, 8, (30, 45, 60))
    risco([(480, 407), (525, 407)], 40, (150, 120, 90))                       # aterro do bueiro
    for pts, at in VIAS:
        risco(pts, {2: 9, 5: 8, 3: 4}[at["tipo"]], (190, 165, 130) if at["tipo"] == 3 else (125, 125, 128))
    for pts, _ in FERROVIA:
        risco(pts, 4, (95, 85, 80))
    risco([(490, 200), (510, 200)], 4, (45, 55, 60))                          # água por cima do caminho
    for y in (95, 105, 625, 635):                                             # guarda-corpo das duas pontes rodoviárias
        risco([(488, y), (512, y)] if y < 200 else [(466, y), (534, y)], .8, (245, 245, 245))
    P.end()
    im.save(arq)
    with open(arq[:-3] + "pgw", "w") as f:
        f.write(f"0.25\n0\n0\n-0.25\n{X0 + .125}\n{Y0 + LADO - .125}\n")


def camada(arq, nome, geom, campos, feicoes, modelo="2.0"):
    campos = [c for c in campos if modelo == "2.0" or c[0] != "geocodigo"]
    fs = QgsFields()
    for a, t in campos:
        fs.append(QgsField(a, t))
    o = QgsVectorFileWriter.SaveVectorOptions()
    o.driverName, o.layerName, o.layerOptions = "GPKG", nome, ["GEOMETRY_NAME=geom", "FID=fid"]
    if os.path.exists(arq):
        o.actionOnExistingFile = QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
    w = QgsVectorFileWriter.create(arq, fs, geom, QgsCoordinateReferenceSystem(GEO), QgsProject.instance().transformContext(), o)
    t = QgsCoordinateTransform(QgsCoordinateReferenceSystem(UTM), QgsCoordinateReferenceSystem(GEO), QgsProject.instance())
    for pts, at in feicoes:
        q = [t.transform(QgsPointXY(X0 + x, Y0 + y)) for x, y in pts]
        g = QgsGeometry.fromPolygonXY([q]) if "Polygon" in geom.name else QgsGeometry.fromPolylineXY(q)
        g.convertToMultiType()
        f = QgsFeature(fs)
        f.setGeometry(g)
        for a, _ in campos:
            f.setAttribute(a, str(uuid.uuid4()) if a in ("id", "geocodigo") else at.get(a, NULL))
        w.addFeature(f)
    del w
    c = QgsVectorLayer(f"{arq}|layername={nome}", nome, "ogr")
    QgsProject.instance().addMapLayer(c)
    return c


def cena(pasta, modelo="2.0"):
    """Monta o banco e a imagem no projeto. Devolve a área em graus."""
    esvazia()
    arq = os.path.join(pasta, f"cena_{modelo}.gpkg")
    for f in (arq, arq + "-wal", arq + "-shm"):
        if os.path.exists(f):
            os.remove(f)
    L, A = QgsWkbTypes.Type.MultiLineString, QgsWkbTypes.Type.MultiPolygon
    camada(arq, "infra_via_deslocamento_l", L, VIA, VIAS, modelo)
    camada(arq, "infra_ferrovia_l", L, FER, FERROVIA, modelo)
    camada(arq, "elemnat_trecho_drenagem_l", L, HID, [(RIO, dict(em_galeria_bueiro=2))], modelo)
    camada(arq, "cobter_massa_dagua_a", A, [("id", S), ("tipo", N)], [(a, dict(tipo=1)) for a in AGUA], modelo)
    png = os.path.join(pasta, "imagem.png")
    if not os.path.exists(png):
        pinta(png)
    im = QgsRasterLayer(png, "imagem")
    im.setCrs(QgsCoordinateReferenceSystem(UTM))
    QgsProject.instance().addMapLayer(im)
    t = QgsCoordinateTransform(QgsCoordinateReferenceSystem(UTM), QgsCoordinateReferenceSystem(GEO), QgsProject.instance())
    a, b = t.transform(QgsPointXY(X0 + 20, Y0 + 20)), t.transform(QgsPointXY(X0 + LADO - 20, Y0 + LADO - 20))
    return [a.x(), a.y(), b.x(), b.y()], arq


def ids(t, x, y, d=6):
    """Código do cruzamento num lugar da cena."""
    return next(f"X{k}" for k, z in t.est["cz"].items() if math.dist(z["p"], (X0 + x, Y0 + y)) < d)


def conta(nome):
    return QgsProject.instance().mapLayersByName(nome)[0].featureCount()


def valores(nome, campo):
    return sorted(str(f[campo]) for f in QgsProject.instance().mapLayersByName(nome)[0].getFeatures())


def resolve_tudo(t):
    """As decisões certas da cena."""
    pt = lambda *l: [[X0 + a, Y0 + b] for a, b in l]  # noqa: E731
    r = [t.ponte(ids(t, 502, 100), nome="ponte do Rio Inventado", material=2, fonte="placa"), t.vau(ids(t, 503, 200)), t.bueiro([ids(t, 503, 400), ids(t, 503, 414)], juntos=True), t.ponte(ids(t, 500, 630)),
         t.tunel(ids(t, 498, 720), extremos=pt((440, 720), (560, 720)), fonte="projeto"), t.ponte(ids(t, 500, 850)), t.passagem([k for k in (f"X{i}" for i, z in t.est["cz"].items() if z["t"] == "N" and not t._resolve(z, i))])]
    ruins = [x for x in r if "erro" in x or x.get("erros")]
    assert not ruins, ruins
    t.confirmar([k for k in t.est["cz"] if not t.est["cz"][k]["visto"]])
    return r


def roda(pasta, modelo):
    from inter_dsg import Intersecao
    area, arq = cena(pasta, modelo)
    trab = os.path.join(pasta, f"trabalho_{modelo}")
    os.system(f'rm -rf "{trab}"') if os.name != "nt" else None
    t = Intersecao(trab)
    s = t.definir(imagem="imagem", area=area)
    assert s["modelo"].endswith("1.4.7" if modelo == "1.4" else "1.1.0"), s
    t.criar_camadas()
    r = t.cruzamentos()
    assert r["por_classe"] == {"via x água": 6, "ferrovia x água": 1, "via x ferrovia": 6}, r
    med = {k: t.est["cz"][ids(t, *p)[1:]]["med"]["sugere"] for k, p in dict(ponte=(502, 100), vau=(503, 200), bueiro=(503, 400), lago=(500, 630)).items()}
    assert med == dict(ponte=203, vau=401, bueiro=501, lago=203), med
    assert t.gravar().get("erro"), "gravou com cruzamento por decidir"
    t.ver_cruzamentos()
    resolve_tudo(t)
    v = t.validar()
    assert not v["erros"] and not v["incomuns"], v
    n0 = {c: conta(c) for c in ("infra_via_deslocamento_l", "infra_ferrovia_l", "elemnat_trecho_drenagem_l")}
    assert t.duvida("O" + list(t.est["ob"])[0], "simulada, confira") == {"duvidas": 1}
    g = t.gravar(mesmo_com_pendencias=True, salvar=True)
    assert sum("duvida: simulada, confira" in str(f["observacao"]) for c in t._camadas_gravadas() if c and c.fields().indexOf("observacao") >= 0 for f in c.getFeatures()) == 1, "a dúvida tem de ir para a feição"
    assert "erro" not in g and g["conferencia"]["ok"] and not g["conferencia"]["cruzamento_sem_vertice_comum"], g
    n1 = {c: conta(c) for c in n0}
    assert n1 == {"infra_via_deslocamento_l": n0["infra_via_deslocamento_l"] + 8, "infra_ferrovia_l": n0["infra_ferrovia_l"] + 2, "elemnat_trecho_drenagem_l": n0["elemnat_trecho_drenagem_l"] + 2}, (n0, n1)
    assert valores("infra_via_deslocamento_l", "tipo_elemento_viario").count("203") == 2
    assert valores("infra_elemento_viario_l", "tipo") == (["501"] if modelo == "2.0" else ["101", "203", "203", "203", "401", "501"]), valores("infra_elemento_viario_l", "tipo")
    assert conta("aux_passagem_nivel_p") == 5 and valores("elemnat_trecho_drenagem_l", "em_galeria_bueiro") == ["1", "2", "2"]
    assert "Ponte do Rio Inventado" in valores("infra_via_deslocamento_l", "nome_elemento_viario")
    ob = {o["tipo"]: o for o in t.est["ob"].values()}
    lago = next(o for o in t.est["ob"].values() if ids(t, 500, 630)[1:] in o["x"])
    assert 62 < math.dist(lago["linha"][0], lago["linha"][-1]) < 70 and 119 < math.dist(ob[101]["linha"][0], ob[101]["linha"][-1]) < 121
    ids0 = [valores(c, "id") for c in n0]
    g = t.gravar(mesmo_com_pendencias=True, salvar=True)
    assert not g["o_que_mudou"] and ids0 == [valores(c, "id") for c in n0], "regravar sem mudança mexeu no banco"

    # corretor, em outra pasta, como quem recebe o banco com flags
    trab2 = trab + "_corretor"
    os.system(f'rm -rf "{trab2}"') if os.name != "nt" else None
    c = Intersecao(trab2)
    c.definir(imagem="imagem", area=area)
    s = c.carregar_do_destino()
    assert s["obras"] == {"ponte fixa": 3, "vau natural": 1, "túnel sob a água": 1, "bueiro ou galeria": 1, "passagem em nível": 5} and not s["por_decidir"], s
    k = next(f"O{k}" for k, o in c.est["ob"].items() if o["tipo"] == 401)
    assert c.corrigir(k, [[X0 + 495, Y0 + 200], [X0 + 515, Y0 + 200]])["comprimento_m"] == 20
    c.identificar(next(f"O{k}" for k, o in c.est["ob"].items() if o["m"] == "F"), material=3)
    c.bueiro(ids(c, 502, 100))                                               # troca ponte por bueiro: a via volta a ser um trecho só
    c.excluir(next(f"O{k}" for k, o in c.est["ob"].items() if o["tipo"] == 101), "não existe")
    c.sem_obra(ids(c, 498, 720), "teste")
    g = c.gravar(mesmo_com_pendencias=True, salvar=True)
    assert "erro" not in g and g["conferencia"]["ok"], g
    assert conta("infra_via_deslocamento_l") == n0["infra_via_deslocamento_l"] + 4, conta("infra_via_deslocamento_l")
    assert conta("elemnat_trecho_drenagem_l") == 5 and valores("infra_via_deslocamento_l", "tipo_elemento_viario") == ["203", "302", "401"] + ["97"] * (conta("infra_via_deslocamento_l") - 3)
    assert "3" in valores("infra_ferrovia_l", "material_construcao_elemento_viario")
    fora = [x for x in QgsProject.instance().mapLayersByName("infra_via_deslocamento_l")[0].getFeatures() if x["sigla"] == "BR-000"]
    assert len(fora) == 1 and len(fora[0].geometry().asMultiPolyline()[0]) >= 3 and fora[0]["nome_elemento_viario"] == NULL
    # sobras de obra e ponta solta, que se acertam direto na feição
    via, dre = (QgsProject.instance().mapLayersByName(n)[0] for n in ("infra_via_deslocamento_l", "elemnat_trecho_drenagem_l"))
    livre = next(x for x in via.getFeatures() if str(x["tipo_elemento_viario"]) == "97")
    ponte = next(x for x in via.getFeatures() if str(x["tipo_elemento_viario"]) == "203")
    seco = next(x for x in dre.getFeatures() if str(x["em_galeria_bueiro"]) == "2")
    via.startEditing()
    dre.startEditing()
    via.changeAttributeValue(livre.id(), via.fields().indexOf("material_construcao_elemento_viario"), 2)
    dre.changeAttributeValue(seco.id(), dre.fields().indexOf("em_galeria_bueiro"), NULL)
    solta = QgsGeometry(ponte.geometry())
    p0 = solta.vertexAt(0)
    p1 = solta.vertexAt(1)
    d = math.dist((p0.x(), p0.y()), (p1.x(), p1.y()))
    solta.moveVertex(p0.x() + (p1.x() - p0.x()) * 2e-5 / d, p0.y() + (p1.y() - p0.y()) * 2e-5 / d, 0)   # uns 2 m
    via.changeGeometry(ponte.id(), solta)
    assert c.limpar(via.name(), livre.id(), "teste")["depois"] == {"material_construcao_elemento_viario": 97}
    assert c.limpar(dre.name(), seco.id(), "teste")["depois"] == {"em_galeria_bueiro": 2}
    assert "erro" in c.limpar(via.name(), ponte.id(), "teste"), "limpou uma ponte"
    x = c.ligar(via.name(), ponte.id(), "teste")
    assert len(x.get("levadas_m", [])) == 1 and via.getFeature(ponte.id()).geometry().vertexAt(0) == p0, x
    via.commitChanges()
    dre.commitChanges()
    print(f"{modelo}: tudo certo")
    return arq


def fonte(nome, feicoes):
    """Camada de pontos em memória: [(x, y, tipo, nome, material)]."""
    c = QgsVectorLayer(f"Point?crs={UTM}&field=tipo:integer&field=nome:string&field=material:string", nome, "memory")
    for x, y, *at in feicoes:
        f = QgsFeature(c.fields())
        f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(X0 + x, Y0 + y)))
        f.setAttributes(at)
        c.dataProvider().addFeature(f)
    QgsProject.instance().addMapLayer(c)
    return c


def imagem_fontes_osm(pasta):
    """Google recusado, prioridade das fontes e OpenStreetMap só como consulta."""
    import json
    from inter_dsg import Intersecao, comum
    area, _ = cena(pasta)
    t = Intersecao(tempfile.mkdtemp())
    google = QgsRasterLayer("type=xyz&url=https://mt1.google.com/vt/lyrs%3Ds%26x%3D{x}%26y%3D{y}%26z%3D{z}&zmin=0&zmax=20", "fundo", "wms")
    outro = QgsRasterLayer("type=xyz&url=https://blocos.example.org/{z}/{x}/{y}.png&zmin=0&zmax=18", "outro fundo", "wms")
    QgsProject.instance().addMapLayers([google, outro])
    for c in (google, outro):
        assert "erro" in t.definir(imagem=c.id(), area=area) and not t.est["imagem"], "aceitou imagem que não é local nem WMS"
    assert "erro" not in t.definir(imagem=google.id(), area=area, teste=True) and "teste" in t.situacao()["imagem"]
    assert "erro" not in t.definir(imagem="imagem", area=area) and not t.est["imagem_teste"]
    t.est["imagem"] = google.id()
    try:
        t.ver(centro=[X0 + 500, Y0 + 100])
        raise AssertionError("desenhou com o Google sem o pedido de teste")
    except ValueError:
        t.definir(imagem="imagem", area=area)
    t.criar_camadas()
    t.cruzamentos()
    fonte("cadastro", [(502, 100, 203, "Ponte do Cadastro", "Madeira"), (500, 630, 203, "Ponte do Lago", "2")])
    fonte("carta 1980", [(503, 101, 203, "Ponte da Carta", None)])
    fonte("pontes DNIT", [(506, 100, 203, "Ponte Oficial", "Concreto")])
    fonte("osm_pontes", [(502, 100, 203, "Ponte do OSM", None)])
    q = dict(campo_tipo="tipo", campo_nome="nome", campo_material="material")
    assert "erro" in t.fontes("cadastro", "qualquer", **q) and "erro" in t.fontes("osm_pontes", "nao_oficial", **q) and not t.est["fontes_lidas"]
    x, ob = ids(t, 502, 100), lambda: t.est["ob"][next(k for k, o in t.est["ob"].items() if ids(t, 502, 100)[1:] in o["x"])]
    t.fontes("cadastro", "nao_oficial", **q)
    t.ponte(x)
    assert (ob()["at"]["nome"], ob()["at"]["material"]) == ("Ponte do Cadastro", 5)
    t.fontes("carta 1980", "carta_antiga", **q)
    assert (ob()["at"]["nome"], ob()["at"]["material"]) == ("Ponte da Carta", 5), ob()
    t.fontes("pontes DNIT", "oficial", **q)
    assert (ob()["at"]["nome"], ob()["at"]["material"]) == ("Ponte Oficial", 2), ob()
    k = next(f"O{k}" for k, o in t.est["ob"].items() if o is ob())
    assert "erro" in t.identificar(k, nome="Ponte Errada", fonte="cadastro")
    r = t.ponte(x, nome="Ponte Errada", fonte="OpenStreetMap")
    assert "prioridade" in str(r), r
    assert ob()["at"]["nome"] == "Ponte Oficial" and len(ob()["linha"]) > 1
    antes = json.dumps(t.est["ob"], sort_keys=True)
    comum.busca = lambda url, agente=b"": json.dumps(dict(elements=[dict(type="node", id=1, lat=area[1], lon=(area[0] + area[2]) / 2), dict(type="node", id=2, lat=area[3], lon=(area[0] + area[2]) / 2),
                                                                      dict(type="way", id=9, nodes=[1, 2], tags=dict(highway="primary", bridge="yes", name="Ponte do OSM"))])).encode()
    r = t.consultar_osm(x, "a imagem não mostra")
    diz = r["consultas"][0]["indica"][0]
    assert diz["codigo"] == 203 and set(diz) == {"tipo", "codigo", "via", "nome", "material", "distancia_m"}, r
    assert "erro" in t.consultar_osm(x, "") and antes == json.dumps(t.est["ob"], sort_keys=True), "a consulta mexeu nas obras"
    rel = open(t.relatorio()["arquivo"], encoding="utf-8").read()
    assert "## Consultas ao OpenStreetMap" in rel and "cadastro" in rel.split("## Fontes em desacordo")[1][:400] and "Não rodaram" in rel, rel[:3000]
    print("imagem, fontes e OpenStreetMap: tudo certo")


def rotinas_dsgtools(pasta):
    """Vértice repetido, vértice não compartilhado e feições fora da área. Só roda com o DSGTools: variável DSGTOOLS com a pasta que contém DsgTools."""
    from inter_dsg import Intersecao
    area, _ = cena(pasta)
    t = Intersecao(tempfile.mkdtemp())
    t.definir(imagem="imagem", area=area)
    if not os.environ.get("DSGTOOLS"):
        assert "erro" in t.finalizar() and "Não terminaram" in "".join(t._texto_dsgtools())
        return print("rotinas do DSGTools: sem DSGTOOLS, só o aviso foi testado")
    sys.path.insert(0, os.environ["DSGTOOLS"])
    sys.path.append(os.path.join(QgsApplication.pkgDataPath(), "python", "plugins"))
    from processing.core.Processing import Processing
    Processing.initialize()
    from DsgTools.core.DSGToolsProcessingAlgs.dsgtoolsProcessingAlgorithmProvider import DSGToolsProcessingAlgorithmProvider
    global _provedor
    _provedor = DSGToolsProcessingAlgorithmProvider()
    QgsApplication.processingRegistry().addProvider(_provedor)
    via, agua = (QgsProject.instance().mapLayersByName(n)[0] for n in ("infra_via_deslocamento_l", "cobter_massa_dagua_a"))
    f = next(via.getFeatures())
    g = f.geometry()
    l = g.asMultiPolyline()[0]
    via.startEditing()
    via.changeGeometry(f.id(), QgsGeometry.fromMultiPolylineXY([[l[0], l[0], *l[1:]]]))
    via.commitChanges()
    via.selectByIds([f.id()])
    medida = {c.name(): [x.geometry().length() for x in c.getFeatures()] for c in (via, agua)}
    r = t.finalizar()
    assert r["geometrias_invalidas"] == 1 and not r["invalidas_que_restam"] and r["vertices_nao_compartilhados"] > 10 and not r["nao_compartilhados_que_restam"], r
    assert via.selectedFeatureIds() == [f.id()] and all(abs(a - x.geometry().length()) < 1e-9 for c in (via, agua) for a, x in zip(medida[c.name()], c.getFeatures())), "a correção mudou a forma"
    nova = QgsFeature(via.fields())                                          # feição ainda não salva, com vértice repetido
    nova.setGeometry(QgsGeometry.fromMultiPolylineXY([[l[0], l[0], QgsPointXY(l[0].x() + 1e-3, l[0].y() + 1e-3)]]))
    via.startEditing()
    via.addFeature(nova)
    r = t.finalizar()
    assert r["geometrias_invalidas"] == 1 and not r["invalidas_que_restam"] and not r["nao_compartilhados_que_restam"], r
    r = t.finalizar()
    assert not r["geometrias_invalidas"] and not r["vertices_nao_compartilhados"] and not r["vertices_postos"], r
    for c in (via, agua):
        c.commitChanges()
    print("rotinas do DSGTools: tudo certo")


if __name__ == "__main__":
    app = QgsApplication([], False)
    app.initQgis()
    p = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp()
    os.makedirs(p, exist_ok=True)
    for m in ("2.0", "1.4"):
        roda(p, m)
    imagem_fontes_osm(p)
    rotinas_dsgtools(p)
    esvazia()
    app.exitQgis()
