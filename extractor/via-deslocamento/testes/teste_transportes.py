# -*- coding: utf-8 -*-
"""Teste sem internet das demais classes de transporte, nas EDGV Topo 2.0 e 1.4."""
import json, os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from qgis.core import QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRasterLayer, QgsVectorLayer
app = QgsApplication([], False); app.initQgis()
from com_dsgtools import liga
TEM = liga()
from via_dsg import Via
from via_dsg.transportes import do_osm
X0, Y0 = 748000.0, 7735000.0
t = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:31981"), QgsCoordinateReferenceSystem("EPSG:4326"), QgsProject.instance())


def osm(vias, nos=()):
    ids, el = {}, []

    def no(p):
        if p not in ids:
            ids[p] = len(ids) + 1
            g = t.transform(QgsPointXY(X0 + p[0], Y0 + p[1]))
            el.append(dict(type="node", id=ids[p], lon=g.x(), lat=g.y()))
        return ids[p]
    w = [dict(type="way", id=1000 + i, nodes=[no(p) for p in pts], tags=tg) for i, (pts, tg) in enumerate(vias)]
    for p, tg in nos:
        no(p)
        next(e for e in el if e["id"] == ids[p])["tags"] = tg
    return dict(elements=el + w)


for modelo in ("2.0", "1.4"):
    D = tempfile.mkdtemp()
    v = Via(os.path.join(D, "tarefa"))
    banco = os.path.join(D, "b.gpkg")
    print(v.criar_banco(banco, modelo)["modelo"])
    a, b = t.transform(QgsPointXY(X0, Y0)), t.transform(QgsPointXY(X0 + 2000, Y0 + 2000))
    from osgeo import gdal, osr
    tif = os.path.join(D, "img.tif"); sr = osr.SpatialReference(); sr.ImportFromEPSG(31981)
    ds = gdal.GetDriverByName("GTiff").Create(tif, 20, 20, 3); ds.SetGeoTransform((X0, 100, 0, Y0 + 2000, 0, -100)); ds.SetProjection(sr.ExportToWkt()); ds = None
    im = QgsRasterLayer(tif, "orto"); QgsProject.instance().addMapLayer(im)
    v.definir(imagem="orto", area=[a.x(), a.y(), b.x(), b.y()])
    vias = osm([([(-100, 1000), (300, 1000), (900, 1000)], dict(highway="trunk", ref="BR-101", surface="asphalt", lanes="2")),
                   ([(900, 1000), (960, 1000)], dict(highway="trunk", ref="BR-101", surface="asphalt", lanes="2", bridge="yes", **{"bridge:name": "VIADUTO TESTE"})),
                   ([(960, 1000), (2100, 1000)], dict(highway="trunk", ref="BR-101", surface="asphalt", lanes="2")),
                   ([(930, -100), (930, 2100)], dict(highway="residential", name="Rua Um", surface="asphalt")),
                   ([(300, -100), (300, 400)], dict(highway="secondary", name="Rua Dois", surface="asphalt")),
                   ([(300, 400), (300, 700)], dict(highway="secondary", name="Túnel do Teste", surface="asphalt", tunnel="yes", maxheight="4.5")),
                   ([(300, 700), (300, 1000)], dict(highway="secondary", name="Rua Dois", surface="asphalt"))])
    json.dump(osm([([(-200, 1500), (700, 1500)], dict(man_made="pipeline", substance="gas", usage="transmission", location="underground", name="GASODUTO TESTE")),
                   ([(700, 1500), (2200, 1500)], dict(man_made="pipeline", substance="gas", usage="transmission", location="underground", name="GASODUTO TESTE")),
                   ([(100, 1700), (500, 1700)], dict(man_made="pipeline", substance="oil")),
                   ([(100, 1710), (500, 1710)], dict(man_made="pipeline", substance="oil", name="OLEODUTO B")),
                   ([(100, 1800), (200, 1800)], dict(man_made="pipeline", substance="water")),  # 100 m: abaixo do mínimo
                   ([(100, 100), (900, 100)], dict(route="ferry", motor_vehicle="yes", name="Balsa Teste")),
                   ([(1200, 200), (1200, 600)], dict(highway="pedestrian", name="Calçadão Teste")),
                   ([(1300, 200), (1340, 200)], dict(highway="footway", bridge="yes")),
                   ([(1400, 200), (1410, 200)], dict(highway="footway", bridge="yes")),  # 10 m
                   ([(1000, 300), (1000, 800)], dict(aerialway="gondola")),
                   ([(1500, 200), (1500, 1300)], dict(aeroway="runway", ref="18/36", width="30", surface="asphalt")),
                   ([(1600, 200), (1800, 200)], dict(highway="footway")),
                   ([(5000, 200), (5800, 200)], dict(man_made="pipeline"))],
                  [((1700, 1700), dict(aeroway="helipad", surface="concrete"))]),
              open(os.path.join(D, "tarefa", "osm_transportes.json"), "w"))
    cs = ("highway", "ref", "name", "surface", "lanes", "bridge", "bridge:name", "alt_name", "tunnel", "maxheight")
    base = QgsVectorLayer("LineString?crs=EPSG:4326&" + "&".join(f"field={k.replace(':', '_')}:string" for k in cs), "base", "memory")
    pos = {e["id"]: QgsPointXY(e["lon"], e["lat"]) for e in vias["elements"] if e["type"] == "node"}
    for w in (e for e in vias["elements"] if e["type"] == "way"):
        x = QgsFeature(base.fields()); x.setGeometry(QgsGeometry.fromPolylineXY([pos[k] for k in w["nodes"]]))
        for k, y in w["tags"].items(): x[k.replace(":", "_")] = y
        assert base.dataProvider().addFeature(x)
    QgsProject.instance().addMapLayer(base)
    v.montar_rede("base", "oficial: base simulada", {k: k.replace(":", "_") for k in cs if k.replace(":", "_") in base.fields().names()})
    # o OpenStreetMap só vira lista de lugares a olhar: nada entra sozinho
    ref = v.referencias_transportes(); print(ref[:2]); assert not v.tr and all(x["id"].startswith("osm:") and x["classe"] for x in ref)
    assert len(v.completude_transportes()["faltam"]) == len(ref)
    # aqui o "desenho" do agente é simulado a 3 m do traçado consultado
    for w, tg, geom, p in list(v._itens_osm()):
        r = do_osm(tg, geom, v.est["modelo"])
        if not isinstance(r, tuple) or r[0] not in v.mt["classes"] or not any(x["id"] == "osm:" + w for x in ref): continue
        cam, at = r[0], {k: y for k, y in r[1].items() if k in v._padrao_t(r[0])}
        n = v.novo_transporte(cam, [(x + 3, y + 3) for x, y in p], fonte="operador", largura=float(tg.get("width", 0)) or None, **at); assert "erro" not in n, (n, tg)
        i = v.tr[n["id"]]; i["fonte"].update({k: "padrao" for k in at if r[2].get(k) == "padrao"}); i["visto"] = False
    v._emendar_t(); m = v.lista_transportes(); print(m)
    cl = sorted(x[0] for x in m["feicoes"].values())
    assert cl == sorted(["trecho_duto_l"] * 4 + ["travessia_hidroviaria_l", "mobilidade_urbana_l", "elemento_infraestrutura_l", "elemento_infraestrutura_l",
                                                 "elemento_infraestrutura_l", "pista_pouso_a", "pista_pouso_p"]), cl
    fx = v.juntar_dutos(); print(fx); assert [x["dutos"] for x in fx["feixes"]] == [2], fx
    assert v.tr[fx["feixes"][0]["id"]]["at"]["nome"] == "Oleoduto B"
    gas = next(i for i, r in v.tr.items() if r["at"].get("nome") == "Gasoduto Teste")
    assert v.tr[gas]["at"]["tipo"] == (311 if modelo == "2.0" else 308) and v.tr[gas]["at"]["posicao_relativa"] == 6
    obras = v.lista_transportes()["obras_na_via"]
    assert sorted(x[0] for x in obras.values()) == ["túnel", "viaduto"], obras
    if modelo == "2.0":
        assert any(r["at"].get("gabarito_vertical") == 4.5 for r in v.rede.arestas.values())
    tun = next(r["at"] for r in v.rede.arestas.values() if r["at"]["tipo_elemento_viario"] == 101)
    assert (tun["nome"], tun["nome_elemento_viario"]) == ("Rua Dois", "Túnel do Teste"), tun
    assert any(x["vias"] and "confira" in x["situacao"] for x in v.obras_a_conferir()["pontos"])
    # obra marcada pelo agente num pedaço da via
    e = next(k for k, r in v.rede.arestas.items() if r["at"].get("sigla") and v.rede.pts(k)[0][0] - X0 > 950)
    o = v.obra(e, (X0 + 1200, Y0 + 1000), (X0 + 1300, Y0 + 1000), 301, fonte="operador", material_construcao=2, nome="ELEVADO TESTE")
    print(o); assert abs(o["comprimento_m"] - 100) < 0.5
    assert "erro" in v.obra(e, (X0 + 1000, Y0 + 1000), (X0 + 1050, Y0 + 1000), 203)
    f = v.finalizar_transportes(); print(f)
    assert sorted(x[2] for x in f["retiradas"]) == [10, 100], f
    n = v.novo_transporte("infra_trecho_duto_l", [(X0 + 100, Y0 + 1900), (X0 + 900, Y0 + 1900)], fonte="operador", tipo=301, posicao_relativa=3, nome="ADUTORA NOVA")
    assert "erro" not in n, n
    assert "domínio" in v.novo_transporte("infra_trecho_duto_l", [(0, 0), (1, 1)], tipo=999)["erro"]
    assert "domínio" not in v.novo_transporte("infra_elemento_infraestrutura_l", [(0, 0), (1, 1)], tipo=701)["erro"]
    g = v.gravar(mesmo_com_pendencias=True); print(g); assert "transportes_por_ver" in g["para_o_revisor"], g
    # resolve o que ficou presumido
    for i, r in v.tr.items():
        d = {k: x for k, x in dict(posicao_relativa=6, uso_pista=11, revestimento=3).items() if k in v._duvidas_t(r)}
        if d:
            v.atribuir_transporte(i, **d)
            if "posicao_relativa" in d:  # duto enterrado não se vê na imagem
                v.tr[i]["origem"] = "agente"; v.tr[i]["fonte"]["posicao_relativa"] = "imagem"
                assert any("enterrado" in x["descricao"] for x in v.validar()["resumo"]), v.validar()["resumo"]
                v.atribuir_transporte(i, fonte="operador", posicao_relativa=6)
    v.confirmar_transporte(list(v.tr))
    obr = [k for k, r in v.rede.arestas.items() if r["at"]["tipo_elemento_viario"] in (101, 301, 302)]
    v.atribuir(obr, material_construcao_elemento_viario=2)
    for k, r in v.rede.arestas.items():
        if r["at"]["revestimento"] == 9999: v._atribui(k, dict(revestimento=3), "imagem")
    v.confirmar(list(v.rede.arestas)); v.marcar_vista(list(v.janelas()["centros"])); v.finalizar_geometria()
    val = v.validar(); print({k: x for k, x in val.items() if k in ("erros", "incomuns", "resumo")}); assert val["erros"] == 0 and val["incomuns"] == 1
    # feição de outro agente na mesma classe não pode sumir
    c = v._camada_t("infra_elemento_viario_l")
    x = QgsFeature(c.fields()); x["id"] = "ponte-de-outro"; x["tipo"] = 203; x["modal_uso"] = 4
    x.setGeometry(QgsGeometry.fromWkt("MultiLineString((%f %f, %f %f))" % (a.x(), a.y(), a.x() + .001, a.y() + .001))); assert c.dataProvider().addFeature(x)
    v.varrer(osm=False); v.ponta_certa([x[0] for x in v._encontros()])
    g = v.gravar(salvar=True); print(g); assert "erro" not in g, g
    assert g["dsgtools"]["feita"] == TEM and (not TEM or g["dsgtools"]["depois"] == dict(invalidas=0, vertices=0)), g["dsgtools"]
    q = {n: QgsVectorLayer(f"{banco}|layername={n}", n, "ogr") for n in v.mt["classes"]}
    cont = {n: k.featureCount() for n, k in q.items()}; print(cont)
    esperado = 1 + (3 if modelo == "1.4" else 0)
    assert cont["infra_elemento_viario_l"] == esperado and cont["infra_trecho_duto_l"] == 3, cont
    if modelo == "1.4":  # mesma geometria nas duas camadas
        vias = {k.geometry().asWkt(12) for k in v._camada(v.est["destino"]).getFeatures()}
        assert all(k.geometry().asWkt(12) in vias for k in q["infra_elemento_viario_l"].getFeatures() if k["id"] != "ponte-de-outro")
    # corretor: carrega, regrava e nada muda
    r = v.carregar_do_destino(); print(r); assert v.validar()["erros"] == 0, v.validar()
    g = v.gravar(mesmo_com_pendencias=True, salvar=True); assert "erro" not in g, g
    assert {n: QgsVectorLayer(f"{banco}|layername={n}", n, "ogr").featureCount() for n in q} == cont
    comp = v.completude_transportes(); print(comp); assert not comp["faltam"]
    n0 = len(v.tr); v.excluir_transporte(gas if gas in v.tr else next(iter(v.tr)), "teste"); v.desfazer(); assert len(v.tr) == n0
    # dado oficial aberto no projeto, em outro sistema de coordenadas
    f = QgsVectorLayer("LineString?crs=EPSG:4674&field=nm:string&field=prod:string", "oficial", "memory"); QgsProject.instance().addMapLayer(f)
    p1, p2 = (t.transform(QgsPointXY(q)) for q in (v._area().boundingBox().center(), QgsPointXY(v._area().boundingBox().xMaximum(), v._area().boundingBox().center().y())))
    y = QgsFeature(f.fields()); y["nm"] = "gasoduto teste"; y["prod"] = "Gás"; y.setGeometry(QgsGeometry.fromPolylineXY([p1, p2])); f.dataProvider().addFeature(y)
    u = v.usar_fonte("oficial", "infra_trecho_duto_l", "oficial: teste", {"nome": "nm", "tipo": ("prod", {"Gás": 308})}, posicao_relativa=6)
    nv = v.tr[u["novas"][0]]; print(nv["at"]); assert len(u["novas"]) == 1 and nv["at"]["tipo"] == 308 and nv["fonte"]["tipo"] == "oficial: teste"; v.desfazer()
    assert "erro" in v.usar_fonte("oficial", "infra_trecho_duto_l", "não oficial: OpenStreetMap", tipo=308)
    txt = open(v.relatorio()["arquivo"], encoding="utf-8").read(); assert "Viadutos, túneis, dutos" in txt
    QgsProject.instance().clear()
print("TUDO CERTO")
