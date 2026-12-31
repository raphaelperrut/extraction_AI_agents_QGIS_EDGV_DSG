# -*- coding: utf-8 -*-
"""Teste sem internet do revisor: a cena inventada do executor, resolvida, não pode ter flag de erro; com erros plantados, eles têm de aparecer.

Rode com o Python do QGIS 4: python testes/teste_sintetico.py [pasta de saída] . Precisa da pasta do executor ao lado (extractor/limites), porque é ele que resolve a cena.
"""
import importlib.util
import os
import sys
import tempfile

AQUI = os.path.dirname(os.path.abspath(__file__))
EXEC = os.environ.get("LIMITES_EXECUTOR") or os.path.join(AQUI, "..", "..", "..", "extractor", "limites")
sys.path[:0] = [AQUI, os.path.join(AQUI, ".."), EXEC]
_s = importlib.util.spec_from_file_location("cena_do_executor", os.path.join(EXEC, "testes", "teste_sintetico.py"))
C = importlib.util.module_from_spec(_s)
_s.loader.exec_module(C)
from qgis.core import QgsApplication, QgsProject, QgsVectorLayer  # noqa: E402
from erros_de_teste import TIPOS, conferir, plantar  # noqa: E402
from lim_dsg import Limites  # noqa: E402
from lim_rev import Revisor  # noqa: E402

Limites._censo_ibge = Revisor._censo_ibge = C.censo_falso

# na cena só há um caso de cada: os erros vão em rodadas, para cada um ter onde cair
RODADAS = {"2.0": [("E01", "E19", "A01", "E29", "E09"), ("E02", "E20", "E16"), ("E03", "E17", "E11"), ("E04", "E21", "E06"), ("E05", "E22", "E24"), ("E07", "E15"), ("E08", "E18"), ("E10", "E30", "A03"), ("E12", "E26"), ("E14", "A04"),
                   ("E27", "A02"), ("E28",), ("E23", "A05"), ("F01",), ("F02", "F03"), ("F04", "F05"), ("F07",)],
           "1.4": [("E01", "E24", "A01"), ("E03", "E11"), ("E04", "E06"), ("E05",), ("E07", "E15"), ("E14",), ("E16", "E29"), ("E17", "E18"), ("E26", "E23"), ("A02",), ("A03", "E30"), ("F01",), ("F02",), ("F03",), ("F04",)]}
FONTES = [("municipios", "municipio"), ("conservacao", "uc"), ("indigenas", "ti")]


def revisa(area, fontes=True):
    r = Revisor(tempfile.mkdtemp())
    s = r.definir(imagem="imagem", area=area)
    assert "erro" not in s, s
    v = r.verificar()
    for c, k in FONTES if fontes else ():
        x = r.conferir_fontes(camada=c, classe=k, origem="oficial")
        assert "erro" not in x, x
    r.marcar_vistos()
    return r, v


def roda(p, modelo):
    area, _ = C.cena(p, modelo)
    t = Limites(tempfile.mkdtemp())
    C.executa(t, area)
    for k in t.est["C"]:
        t.identificar_ponto(k, "monografia", altitude_geometrica="180")
    assert t.duvida(list(t.est["P"])[0], "simulada, confira") == dict(duvidas=1)
    g = t.gravar(mesmo_com_pendencias=True, salvar=True)
    assert g["conferencia"]["ok"], g
    r, v = revisa(area)
    sobra = [(a["cod"], a["desc"]) for a in r.est["ap"]]
    assert not v["erros"] and "Q01" in {c for c, _ in sobra}, sobra
    if sobra:
        print(modelo, "a confirmar no banco certo:", sobra)
    fixas, faltou = {"imagem", *(c for c, _ in FONTES), "marcos"}, []
    for i, so in enumerate(RODADAS[modelo]):
        cop, gab = os.path.join(p, f"erros_{modelo}_{i}.gpkg"), os.path.join(p, f"gabarito_{modelo}_{i}.json")
        for f in (cop, gab, cop + "-wal", cop + "-shm"):
            if os.path.exists(f):
                os.remove(f)
        n = plantar(cop, gab, area, semente=7 + i, so=so)
        guarda = [(c.source(), c.name()) for c in QgsProject.instance().mapLayers().values() if c.name() not in fixas]
        tira = [c.id() for c in QgsProject.instance().mapLayers().values() if c.name() not in fixas]
        QgsProject.instance().removeMapLayers(tira)
        for _, nome in guarda:
            c = QgsVectorLayer(f"{cop}|layername={nome}", nome, "ogr")
            if c.isValid():
                QgsProject.instance().addMapLayer(c)
        r, v = revisa(area)
        x = r.gravar_flags(mesmo_com_pendencias=True, salvar=True)
        assert x.get("vetores_intactos"), x
        q = conferir(gab, cop)
        faltou += [(i, z["cod"], z["erro"], z["para"]) for z in q["linhas"] if not z["achado"]] + [(i, "não coube", k) for k in n["nao_couberam"]]
        for z in q["flags_fora_da_lista"]:
            print("  a mais", modelo, i, z["cods"], z["desc"][:170])
        QgsProject.instance().removeMapLayers([c.id() for c in QgsProject.instance().mapLayers().values() if c.name() not in fixas])
        for s, nome in guarda:
            QgsProject.instance().addMapLayer(QgsVectorLayer(s, nome, "ogr"))
    print(modelo, "faltou:", faltou)
    return faltou


if __name__ == "__main__":
    app = QgsApplication([], False)
    app.initQgis()
    p = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp()
    os.makedirs(p, exist_ok=True)
    print("não testados na cena:", sorted(set(TIPOS) - {c for l in RODADAS["2.0"] for c in l}))
    f = [x for m in (sys.argv[2:] or ("2.0", "1.4")) for x in roda(p, m)]
    C.esvazia()
    sys.stdout.flush()
    os._exit(bool(f))
