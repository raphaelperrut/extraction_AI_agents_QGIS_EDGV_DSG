# -*- coding: utf-8 -*-
"""Teste sem internet: malha de ruas simulada, primeiro certa (nenhuma flag), depois com erros conhecidos."""
import json
import os
import sys
import tempfile
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry,
                       QgsPointXY, QgsProject, QgsRasterLayer, QgsVectorLayer)
from qgis.PyQt.QtGui import QColor, QImage
app = QgsApplication([], False)
app.initQgis()
from via_rev import Revisor

D = tempfile.mkdtemp()
PROJ = QgsProject.instance()
T = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:31981"), QgsCoordinateReferenceSystem("EPSG:4674"), PROJ)
X0, Y0, P, N = 748000.0, 7735000.0, 120.0, 5   # malha de 5 x 5 ruas a cada 120 m
RUA = dict(tipo=5, revestimento=3, trafego=1, administracao=0, jurisdicao=0, nr_faixas="2", nr_pistas="1", canteiro_divisorio=2,
           situacao_fisica=3, em_litigio=2, limite_especial=2, limite_legal=97, material_construcao_elemento_viario=97,
           posicao_pista_elemento_viario=97, tipo_elemento_viario=97, visivel=1)
TEXTO = ("id", "geocodigo", "nome", "sigla", "concessionaria", "observacao", "nr_faixas", "nr_pistas", "nome_elemento_viario", "texto_edicao")
NUMERO = ("carga_suport_maxima", "gabarito_vertical", "largura", "vao_livre", "ordem_simbologia")


def geo(pts):
    return [T.transform(QgsPointXY(X0 + x, Y0 + y)) for x, y in pts]


def camada(nome, tipo, campos):
    c = QgsVectorLayer(f"{tipo}?crs=EPSG:4674&" + "&".join(f"field={k}:{t}" for k, t in campos), nome, "memory")
    PROJ.addMapLayer(c)
    return c


def monta(estraga):
    """Devolve a camada de vias; estraga(ruas) altera a lista [(pontos, atributos)]."""
    PROJ.clear()
    ruas, fim = [], P * (N - 1)
    for i in range(N):
        for k in range(N - 1):
            ruas.append([[(k * P, i * P), ((k + 1) * P, i * P)], dict(RUA, nome=f"Rua Horizontal {'ABCDE'[i]}")])
            ruas.append([[(i * P, k * P), (i * P, (k + 1) * P)], dict(RUA, nome=f"Rua Vertical {'ABCDE'[i]}")])
        for p in ([(-40, i * P), (0, i * P)], [(fim, i * P), (fim + 40, i * P)]):
            ruas.append([p, dict(RUA, nome=f"Rua Horizontal {'ABCDE'[i]}")])
        for p in ([(i * P, -40), (i * P, 0)], [(i * P, fim), (i * P, fim + 40)]):
            ruas.append([p, dict(RUA, nome=f"Rua Vertical {'ABCDE'[i]}")])
    estraga(ruas)
    c = camada("infra_via_deslocamento_l", "MultiLineString", [(k, "string") for k in TEXTO] + [(k, "integer") for k in RUA if k not in TEXTO] + [(k, "double") for k in NUMERO])
    fs = []
    for pts, at in ruas:
        f = QgsFeature(c.fields())
        f.setGeometry(QgsGeometry.fromMultiPolylineXY([geo(pts)]))
        for k, v in dict(at, id=str(uuid.uuid4())).items():
            f[k] = v
        fs.append(f)
    c.dataProvider().addFeatures(fs)
    m = camada("aux_moldura_a", "Polygon", [("mi", "string")])
    f = QgsFeature(m.fields())
    a, b = -40, fim + 40
    # moldura densificada para acompanhar as pontas das ruas
    lado = [(-40 + (b - a) * k / 40, a) for k in range(40)] + [(b, a + (b - a) * k / 40) for k in range(40)] + \
           [(b - (b - a) * k / 40, b) for k in range(40)] + [(a, b - (b - a) * k / 40) for k in range(41)]
    f.setGeometry(QgsGeometry.fromPolygonXY([geo(lado)]))
    m.dataProvider().addFeatures([f])
    for s, t in (("p", "MultiPoint"), ("l", "MultiLineString"), ("a", "MultiPolygon")):
        camada(f"aux_revisao_{s}", t, [("id", "string"), ("descricao", "string"), ("corrigido", "integer"), ("justificativa", "string"), ("subfase_id", "integer"), ("observacao", "string")])
    return c


with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "via_rev", "dados", "modelo_transportes.json"), encoding="utf-8") as _f:
    CLASSES = json.load(_f)["2.0"]["classes"]
BASE = dict(situacao_fisica=3, visivel=1, justificativa_txt=2, posicao_relativa=2, revestimento=3, uso_pista=11, simb_ponto=1, modal_uso=4, nr_faixas="2", nr_pistas="1",
            material_construcao=2, posicao_pista=97, config_comprimento_simb=2, exibir_lado_simbologia=1, exibir_ponta_simbologia=1)


def transporte(feicoes):
    """Cria as demais camadas de transporte; feicoes: [(camada, pontos, atributos)]."""
    for nome, m in CLASSES.items():
        tipo = {"l": "MultiLineString", "p": "MultiPoint", "a": "MultiPolygon"}[nome[-1]]
        c = camada(nome, tipo, [("id", "string")] + [(a["nome"], {"varchar": "string", "real": "double"}.get(a["tipo"].split("(")[0], "integer")) for a in m["atributos"]])
        fs = []
        for n, pts, at in feicoes:
            if n != nome:
                continue
            f = QgsFeature(c.fields())
            q = geo(pts)
            f.setGeometry({"l": lambda: QgsGeometry.fromMultiPolylineXY([q]), "p": lambda: QgsGeometry.fromMultiPointXY(q), "a": lambda: QgsGeometry.fromMultiPolygonXY([[q + q[:1]]])}[nome[-1]]())
            tem = {a["nome"] for a in m["atributos"]}
            for k, v in {**{k: v for k, v in BASE.items() if k in tem}, **at, "id": str(uuid.uuid4())}.items():
                f[k] = v
            fs.append(f)
        c.dataProvider().addFeatures(fs)


def viaduto(ruas):
    """Troca uma rua horizontal por um viaduto de 60 m sobre a vertical, com a via dividida nas pontas."""
    ruas[:] = [x for x in ruas if x[1]["nome"] != "Rua Vertical C"]
    H = dict(RUA, nome="Rua Horizontal C")
    ruas[:] = [x for x in ruas if x[1]["nome"] != "Rua Horizontal C" or not {x[0][0], x[0][1]} & {(240, 240)}]
    ruas += [[[(120, 240), (210, 240)], H], [[(270, 240), (360, 240)], H],
             [[(210, 240), (270, 240)], dict(H, tipo_elemento_viario=302, material_construcao_elemento_viario=2)]]
    V = dict(RUA, nome="Rua Vertical C")
    ruas += [[[(240, a), (240, b)], V] for a, b in ((-40, 0), (0, 120), (120, 360), (360, 480), (480, 520))]


CERTO = [("infra_trecho_duto_l", [(-40, 60), (520, 60)], dict(tipo=308)),
         ("infra_elemento_infraestrutura_l", [(60, 30), (60, 330)], dict(tipo=2001, observacao="Teleférico do parque")),
         ("infra_elemento_infraestrutura_l", [(105, 200), (135, 200)], dict(tipo=608)),
         ("infra_mobilidade_urbana_l", [(300, 130), (300, 230)], dict(tipo=1)),
         ("infra_pista_pouso_l", [(400, 380), (440, 380)], dict(tipo=9)),
         ("infra_pista_pouso_p", [(180, 420)], dict(tipo=11)),
         ("infra_travessia_hidroviaria_l", [(0, 180), (120, 180)], dict(tipo=1)),
         ("infra_elemento_viario_l", [(20, 10), (50, 10)], dict(tipo=203))]   # ponte: outro agente cuida


def fundo():
    """Imagem local em branco, no lugar da ortoimagem."""
    a = os.path.join(D, "fundo.png")
    if not os.path.exists(a):
        q = QImage(64, 64, QImage.Format.Format_RGB32)
        q.fill(QColor("gray"))
        q.save(a)
        x, y = geo([(-100, 600)])[0]
        with open(os.path.join(D, "fundo.pgw"), "w") as f:
            f.write(f"0.0002\n0\n0\n-0.0002\n{x}\n{y}\n")
    c = QgsRasterLayer(a, "fundo")
    assert c.isValid()
    c.setCrs(QgsCoordinateReferenceSystem("EPSG:4674"))
    PROJ.addMapLayer(c)


def revisa(nome, na_classe=False):
    r = Revisor(os.path.join(D, nome))
    if na_classe:   # como na Topo 1.4: a obra também em infra_elemento_viario_l
        r.par["obra_em_classe_propria"]["valor"] = ["2.0"]
    fundo()
    print(r.definir(area="aux_moldura_a", imagem="fundo"))
    r.verificar()
    g = r.gravar_flags(mesmo_com_pendencias=True, salvar=True)
    assert g["camada_de_vias_intacta"], g
    g["ap"] = [x for x in r.est["ap"] if x["sit"] == "flag"]
    g["todos"] = r.est["ap"]
    return {x["cod"] for x in g["ap"]}, g


def nada(ruas):
    pass


def erros(ruas):
    acha = lambda p: next(x for x in ruas if x[0] == p)
    acha([(120, 120), (240, 120)])[0][1] = (235, 120)                                   # solta do cruzamento
    x = acha([(240, 240), (360, 240)])
    x[0][1:1] = [(270, 246), (280, 234), (290, 246), (300, 234)]                        # ziguezague
    ruas.append([[(420, 360), (420, 410)], dict(RUA, nome="Rua Curta")])                # sem saída, menor que 250 m
    ruas.append([list(x) for x in [acha([(0, 240), (0, 360)])[0]]] + [dict(RUA, nome="Rua Vertical A")])  # repetida
    acha([(120, 240), (120, 360)])[1]["revestimento"] = 9                               # fora do domínio
    acha([(360, 0), (360, 120)])[1]["trafego"] = 2                                      # contra a regra oficial
    acha([(240, 0), (240, 120)])[1]["nome"] = "R. Vertical C"                           # abreviado


monta(nada)
cods, g = revisa("certa")
assert not cods, cods
c = monta(erros)
cods, g = revisa("errada")
falta = {"R05", "G05", "R09", "R01", "A01", "A02", "N01"} - cods
print(sorted(cods), g["flags"])
assert not falta, falta

# demais transportes: tudo certo
monta(viaduto)
transporte(CERTO)
cods, g = revisa("transporte_certo")
raras = {("A02", "confirmar")}   # as regras oficiais mandam confirmar teleférico e passarela
r = [(x["cod"], x["grav"], x["desc"]) for x in g["todos"] if (x["cod"], x["grav"]) not in raras]
assert not r, r

# obra também na classe própria, como na 1.4: falta a feição; depois, feição igual à via
cods, g = revisa("classe_falta", True)
assert "O07" in cods, cods
monta(viaduto)
transporte([("infra_elemento_viario_l", [(210, 240), (270, 240)], dict(tipo=302))])
cods, g = revisa("classe_certa", True)
assert not g["todos"], g["todos"]
cods, g = revisa("classe_sobra")
assert [x["cod"] for x in g["todos"]] == ["O07"], g["todos"]

# e com erros


def erros2(ruas):
    viaduto(ruas)
    ruas.append([[(0, 300), (15, 300)], dict(RUA, nome="Rua Vertical A", tipo_elemento_viario=302, material_construcao_elemento_viario=2)])


ERRADO = [("infra_elemento_viario_l", [(210, 240), (270, 240)], dict(tipo=101, nr_faixas="4", nr_pistas="2", posicao_pista=12)),       # O03: a via diz viaduto
          ("infra_elemento_viario_l", [(400, 300), (460, 300)], dict(tipo=302)),                                                       # O02: sem via
          ("infra_trecho_duto_l", [(-37, 60), (200, 60)], dict(tipo=308)),                                                             # T03
          ("infra_trecho_duto_l", [(205, 60), (400, 60)], dict(tipo=308)),                                                             # T04
          ("infra_trecho_duto_l", [(400, 60), (520, 60)], dict(tipo=301)),                                                             # T07
          ("infra_trecho_duto_l", [(300, 420), (350, 420)], dict(tipo=300)),                                                           # T08 e A03
          ("infra_trecho_duto_l", [(300, 20), (350, 20)], dict(tipo=9999, posicao_relativa=9999)),                                   # A01
          ("infra_elemento_infraestrutura_l", [(60, 30), (60, 330)], dict(tipo=2001)),
          ("infra_elemento_infraestrutura_l", [(61, 30), (61, 330)], dict(tipo=2001)),                                                 # T01
          ("infra_elemento_infraestrutura_l", [(60, 200), (90, 200)], dict(tipo=608)),                                                 # T05: não cruza via
          ("infra_mobilidade_urbana_l", [(121, 130), (121, 230)], dict(tipo=1, nome="calçadão central")),                              # T02 e N01
          ("infra_pista_pouso_a", [(400, 380), (415, 380), (415, 395), (400, 395)], dict(tipo=9)),                                     # T08
          ("infra_travessia_hidroviaria_l", [(20, 180), (100, 180)], dict(tipo=1))]                                                    # T05
monta(erros2)
transporte(ERRADO)
cods, g = revisa("transporte_errado")
for x in g["todos"]:
    print("  ", x["cod"], x["grav"], x["vias"], x["desc"])
falta = {"O02", "O03", "O06", "T01", "T02", "T03", "T04", "T05", "T07", "T08", "A01", "A03", "N01"} - {x["cod"] for x in g["todos"]}   # inclui o que fica para confirmar na imagem
assert not falta, falta

# ---- imagem do Google: só com pedido de teste
monta(nada)
r = Revisor(os.path.join(D, "fontes"))
g = QgsRasterLayer("type=xyz&url=https://mt1.google.com/vt/lyrs%3Ds%26x%3D{x}%26y%3D{y}%26z%3D{z}", "nome qualquer", "wms")
PROJ.addMapLayer(g)
assert "erro" in r.definir(area="aux_moldura_a", imagem="nome qualquer") and "erro" in r.imagem_google()
assert r.definir(area="aux_moldura_a", imagem="nome qualquer", teste=True)["modo"] == "teste"
s = r.definir(area="aux_moldura_a")   # voltou à produção: a imagem que ficou não serve
for f in (r.ver, r.triagem, r.gravar_flags):
    try:
        f(**(dict(centro=(X0, Y0)) if f == r.ver else {}))
        assert f == r.triagem, "usou a imagem do Google na produção"   # sem nada a triar, não abre imagem
    except ValueError:
        pass
fundo()
assert "modo" not in r.definir(area="aux_moldura_a", imagem="fundo")

# ---- ordem das fontes: oficial, carta antiga, não oficial, em qualquer ordem de consulta
r.verificar()
via = next(f for f, v in r.vias.items() if v["at"]["nome"] == "Rua Horizontal B" and v["pts"][0][0] - X0 > 100)


def fonte(nome, campos, extra=()):
    c = camada(nome, "LineString", [(k, "string") for k in campos])
    fs = []
    for pts, vals in [([(0, 120), (480, 120)], list(campos.values())), *extra]:
        f = QgsFeature(c.fields())
        f.setGeometry(QgsGeometry.fromPolylineXY(geo(pts)))
        f.setAttributes(vals)
        fs.append(f)
    c.dataProvider().addFeatures(fs)


abertos = lambda c: {x["fonte"] for x in r.est["ap"] if x["cod"] == "F03" and x["campo"] == c and x["sit"] == "triar"}
falta = [(30, 180), (90, 200), (330, 200), (450, 180)]   # via que não está no banco
fonte("ruas_osm", dict(name="Rua da Internet", highway="residential", surface="dirt"), [(falta, ["Rua Nova", "residential", None])])
fonte("carta_1980", dict(nm="Rua da Carta", rev="Pavimentado"))
fonte("base_ibge", dict(NM_LOG="RUA DO IBGE", faixas="2"))
assert "erro" in r.comparar_fonte("carta_1980", {"nome": "nm"}), "origem é obrigatória"
q = dict(name="name", highway="highway", surface="surface")
assert r.comparar_fonte("ruas_osm", q, origem="oficial")["origem"] == "osm", "OpenStreetMap não passa por oficial"
assert abertos("nome") == {"OpenStreetMap"} and abertos("revestimento") == {"OpenStreetMap"}
f1 = [x for x in r.est["ap"] if x["cod"] == "F01"]
assert f1 and all(x["tipo"] == "a" and all(c % 10 == 0 for p in x["geom"] for c in p) for x in f1), "geometria do OpenStreetMap foi para a flag"
r.comparar_fonte("carta_1980", {"nome": "nm", "revestimento": "rev"}, origem="carta")
assert abertos("nome") == {"carta_1980"}, abertos("nome")
assert not abertos("revestimento"), "a carta confirma o banco: a dúvida do OpenStreetMap cai"
r.comparar_fonte("base_ibge", {"nome": "title(NM_LOG)", "nr_faixas": "faixas"}, origem="oficial", nome="IBGE")
assert abertos("nome") == {"IBGE"} and not abertos("nr_faixas"), abertos("nome")
r.comparar_fonte("ruas_osm", q, origem="outra")
assert abertos("nome") == {"IBGE"}, "a ordem das consultas não pode mudar o resultado"
assert "erro" in r.consultar_osm("") and "erro" in r.consultar_osm("nome da rua"), "sem motivo ou sem olhar as janelas"

# ---- diferença com fonte não oficial só vira flag depois de confirmada; a linha é a desenhada na imagem
assert not any(x["cod"] == "F01" for _, _, l, _ in r._montar() for x in l)
n = next(x["n"] for x in r.est["ap"] if x["cod"] == "F01")
meu = [(X0 + 28, Y0 + 181), (X0 + 92, Y0 + 203), (X0 + 452, Y0 + 179)]
r.confirmar(n, "Falta rua visível na imagem", linha=meu)
r.comparar_fonte("ruas_osm", q, origem="outra")   # comparar de novo não apaga o desenho
x = [g for t, g, l, _ in r._montar() if l[0]["cod"] == "F01"]
assert x == [[list(p) for p in meu]], x
g = r.gravar_flags(mesmo_com_pendencias=True, salvar=True)
assert g["camada_de_vias_intacta"], g
with open(g["relatorio"], encoding="utf-8") as f:
    s = f.read()
assert "IBGE: oficial" in s and "carta_1980: carta antiga" in s and "OpenStreetMap: não oficial" in s, s
from via_rev import nomes  # noqa: E402
assert nomes.mesmo_nome("Rua 2", "Rua Dois") and nomes.mesmo_nome("Rua José", "RUA JOSE") and not nomes.mesmo_nome("Rua 2", "Rua Três")
print("OK")
sys.stdout.flush()
os._exit(0)
