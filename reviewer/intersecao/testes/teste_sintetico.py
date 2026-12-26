# -*- coding: utf-8 -*-
"""Teste sem internet do revisor: a cena inventada do executor, resolvida, não pode ter flag; com erros plantados, eles têm de aparecer.

Rode com o Python do QGIS 4: python testes/teste_sintetico.py [pasta de saída] . Precisa da pasta do executor ao lado (extractor/intersecao), porque é ele que resolve a cena.
"""
import os
import sys
import tempfile

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [AQUI, os.path.join(AQUI, ".."), os.environ.get("INTERSECAO_EXECUTOR") or os.path.join(AQUI, "..", "..", "..", "extractor", "intersecao")]
import importlib.util  # noqa: E402

_s = importlib.util.spec_from_file_location("cena_do_executor", os.path.join(sys.path[2], "testes", "teste_sintetico.py"))
C = importlib.util.module_from_spec(_s)
_s.loader.exec_module(C)
from qgis.core import QgsApplication, QgsProject, QgsVectorLayer  # noqa: E402
from erros_de_teste import conferir, plantar  # noqa: E402
from inter_dsg import Intersecao  # noqa: E402
from inter_rev import Revisor  # noqa: E402

# na cena só há uma ponte de cada caso: os erros vão em rodadas, para cada um ter onde cair
RODADAS = [("E01", "E08", "E16", "A07"), ("E02", "E05", "E17"), ("E03", "E18", "A05"), ("E04", "E07"), ("E06", "E12"), ("E09", "E11"), ("E10", "E15"), ("E13", "A06"), ("E14", "A02", "A03"), ("E19", "A01"), ("E20", "A08"), ("E21",), ("A04",)]


def revisa(pasta, area, mede=True):
    r = Revisor(pasta)
    s = r.definir(imagem="imagem", area=area)
    assert "erro" not in s, s
    v = r.verificar()
    if mede:
        r.medir()
        m = QgsVectorLayer("Point?crs=EPSG:4674&field=tipo:integer&field=nome:string", "cadastro vazio", "memory")
        QgsProject.instance().addMapLayer(m)
        r.conferir_fontes(m.id(), "cadastro", "tipo", "nome")
        QgsProject.instance().removeMapLayer(m)
    return r, v


def roda(p, modelo):
    area, arq = C.cena(p, modelo)
    t = Intersecao(tempfile.mkdtemp())
    t.definir(imagem="imagem", area=area)
    t.criar_camadas()
    t.cruzamentos()
    C.resolve_tudo(t)
    g = t.gravar(mesmo_com_pendencias=True, salvar=True)
    assert g["conferencia"]["ok"], g
    r, v = revisa(tempfile.mkdtemp(), area)
    assert not v["erros"] and not v["a_confirmar"], [a for a in r.est["ap"] if a["cod"] != "I01"]
    faltou = []
    for i, so in enumerate(RODADAS):
        cop, gab = os.path.join(p, f"erros_{modelo}_{i}.gpkg"), os.path.join(p, f"gabarito_{modelo}_{i}.json")
        for f in (cop, gab, cop + "-wal", cop + "-shm"):
            if os.path.exists(f):
                os.remove(f)
        n = plantar(cop, gab, area, semente=7 + i, so=so)
        antes = [c for c in QgsProject.instance().mapLayers().values() if c.name() != "imagem"]
        guarda = [(c.source(), c.name()) for c in antes]
        for c in antes:
            QgsProject.instance().removeMapLayer(c)
        for _, nome in guarda:
            c = QgsVectorLayer(f"{cop}|layername={nome}", nome, "ogr")
            if c.isValid():
                QgsProject.instance().addMapLayer(c)
        r, v = revisa(tempfile.mkdtemp(), area)
        r.descartar([a["n"] for a in r.est["ap"] if a["sit"] == "triar" and a["cod"] == "F01"], "teste")
        x = r.gravar_flags(mesmo_com_pendencias=True, salvar=True)
        assert x.get("vetores_intactos"), x
        q = conferir(gab, cop)
        faltou += [(i, z["cod"], z["erro"], z["para"]) for z in q["linhas"] if not z["achado"]] + [(i, "não coube", k) for k in n["nao_couberam"] if k not in ("E02", "E04")]
        for z in q["flags_fora_da_lista"]:
            print("  a mais", i, z["cods"], z["desc"])
        for c in [c for c in QgsProject.instance().mapLayers().values() if c.name() != "imagem"]:
            QgsProject.instance().removeMapLayer(c)
        for s, nome in guarda:
            QgsProject.instance().addMapLayer(QgsVectorLayer(s, nome, "ogr"))
    print(modelo, "faltou:", faltou)
    return faltou


if __name__ == "__main__":
    app = QgsApplication([], False)
    app.initQgis()
    p = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp()
    os.makedirs(p, exist_ok=True)
    f = [x for m in ("2.0", "1.4") for x in roda(p, m)]
    C.esvazia()
    sys.exit(bool(f))
