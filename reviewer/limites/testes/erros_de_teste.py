# -*- coding: utf-8 -*-
"""Planta erros conhecidos numa CÓPIA das camadas de limite e confere, depois, quais o revisor achou.

    from erros_de_teste import plantar, conferir
    plantar("teste.gpkg", "gabarito.json", area=[xmin, ymin, xmax, ymax])   # copia as camadas abertas no projeto e sorteia; não abra o gabarito
    ... abrir só o teste.gpkg, rodar o revisor e salvar as flags ...
    conferir("gabarito.json", "teste.gpkg")

As camadas certas ficam como estão. A ordem das feições da cópia é embaralhada, para o fid não denunciar o que foi mexido. Um banco tem poucos limites: plante em rodadas, com so=[códigos], para um erro não esconder o outro.
"""
import collections
import json
import math
import os
import random
import re
import sys
import tempfile
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsVectorFileWriter, QgsVectorLayer, NULL  # noqa: E402
from lim_rev import Revisor  # noqa: E402
from lim_rev.comum import HOSP, inteiro, simples  # noqa: E402
from lim_rev.geometria import comprimento, corta, linha, onde, partes_area, partes_linha, poligono, ponto, ponto_em, une  # noqa: E402

# código: (o que é, precisa de fonte?, códigos de flag que contam como acerto)
TIPOS = {
    "E01": ("Centroide de limite especial apagado", False, {"T01", "D08", "P02"}),
    "E02": ("Centroide de município ou UF apagado", False, {"T01", "P02"}),
    "E03": ("Centroide de área sem dados apagado", False, {"T01"}),
    "E04": ("Centroide repetido na mesma face", False, {"T03"}),
    "E05": ("Centroide de outro território na mesma face", False, {"T02"}),
    "E06": ("Delimitador que para 30 m antes de fechar", False, {"D01"}),
    "E07": ("Buraco de 40 m no meio do delimitador", False, {"D01"}),
    "E08": ("Feição que leva o limite, sem a marca", False, {"D02", "D01"}),
    "E09": ("Feição marcada sem ser limite", False, {"D06", "D01", "T01"}),
    "E10": ("Nível do limite legal errado", False, {"D07"}),
    "E11": ("Delimitador repetido", False, {"D03"}),
    "E12": ("Delimitador próprio em cima da feição já marcada", False, {"D05"}),
    "E13": ("Delimitador especial em cima do limite legal", False, {"D04"}),
    "E14": ("Delimitador que corta um território ao meio, sem separar nada", False, {"D06"}),
    "E15": ("Polígono apagado", False, {"P01"}),
    "E16": ("Contorno do polígono diferente das linhas", False, {"P03"}),
    "E17": ("Nome do polígono diferente do centroide", False, {"P04"}),
    "E18": ("Polígono sem centroide nem linhas", False, {"P02"}),
    "E19": ("Trecho apagado em llp_limite_legal_l", False, {"L01"}),
    "E20": ("Tipo errado em llp_limite_legal_l", False, {"L03"}),
    "E21": ("sobreposto trocado em llp_limite_legal_l", False, {"L04"}),
    "E22": ("Linha a mais em llp_limite_legal_l", False, {"L02"}),
    "E23": ("Campo id repetido", False, {"G02"}),
    "E24": ("Feição sem geometria", False, {"G01"}),
    "E25": ("Delimitador que passa da moldura", False, {"G04"}),
    "E26": ("Via desenhada dentro da área sem dados", False, {"S01"}),
    "E27": ("País vizinho sem área sem dados", False, {"S02"}),
    "E28": ("Centroide em cima da linha", False, {"T05"}),
    "E29": ("Latitude escrita que não é a do ponto de controle", False, {"K01"}),
    "E30": ("Código de ponto de controle repetido", False, {"K02"}),
    "A01": ("Atributo a preencher (9999)", False, {"A01"}),
    "A02": ("Tipo fora do domínio", False, {"A01"}),
    "A03": ("Nome começando com minúscula", False, {"A02"}),
    "A04": ("em_litigio Sim em feição que não é limite", False, {"A02"}),
    "A05": ("Município com geocódigo de outro estado", False, {"T06", "A04", "F05"}),
    "F01": ("Território que falta no banco: linhas, centroides e polígono", True, {"F01", "T01"}),
    "F02": ("Território inventado", True, {"F02"}),
    "F03": ("Nome errado", True, {"F03"}),
    "F04": ("Tipo de limite especial trocado", True, {"F04", "A05"}),
    "F05": ("Geocódigo de outro município do mesmo estado", True, {"F05"}),
    "F06": ("Limite deslocado 300 m da linha certa", True, {"F06"}),
    "F07": ("População diferente do Censo", True, {"F07"}),
}


def _abre(caminho, nome):
    c = QgsVectorLayer(f"{caminho}|layername={nome}", nome, "ogr")
    return c if c.isValid() else None


def plantar(copia, gabarito, area, semente=None, so=None):
    """Copia as camadas abertas no projeto e planta os erros em lugares sorteados. Devolve só a contagem, para não estragar o teste."""
    if os.path.exists(copia):
        raise ValueError("A cópia já existe.")
    semente = int.from_bytes(os.urandom(4), "big") if semente is None else semente
    R = random.Random(semente)
    r = Revisor(tempfile.mkdtemp())
    x = r.definir(area=area)
    if "erro" in x:
        raise ValueError(x["erro"])
    V, ordem, sig = {}, [], {v: k for k, v in r.sig.items()}
    letra = {**{r._n(ap): sig[ap] for ap in r.par["camadas"] if ap in sig}, **{r._n(ap): z for z, ap in dict(HOSP, B="barragem").items()}}
    for cam, z in letra.items():
        c = r._id_camada(cam)
        if c is None:
            continue
        ordem.append(cam)
        for f in c.getFeatures():
            V[f"{z}{f.id()}"] = dict(cam=cam, g=QgsGeometry(f.geometry()), at={a.name(): None if f[a.name()] == NULL else f[a.name()] for a in f.fields() if a.name() != "fid"})
    A, gab, usadas, n0 = r._area(), [], set(), 0
    volta = r._tr(r.est["crs"], "EPSG:4674")

    def geo(g):
        g = QgsGeometry(g)
        if g.type().value:
            g = g.densifyByDistance(200) if g.type().value == 2 else g
        g.transform(volta)
        g.convertToMultiType()
        return g

    def nova(cam, g, at):
        nonlocal n0
        n0 += 1
        base = next((v["at"] for v in V.values() if v["cam"] == cam), None)
        campos = [a.name() for a in r._id_camada(cam).fields() if a.name() != "fid"]
        u = str(uuid.uuid4())
        k = f"Z{n0}"
        V[k] = dict(cam=cam, g=geo(g) if g is not None else QgsGeometry(), at={**{a: (base or {}).get(a) for a in campos}, **{a: z for a, z in at.items() if a in campos}, **{a: u for a in ("id", "geocodigo") if a in campos}})
        return k

    def nota(cod, p, ks, antes, depois, campo=None):
        gab.append(dict(cod=cod, erro=TIPOS[cod][0], fonte=TIPOS[cod][1], campo=campo, geom=[round(p[0], 2), round(p[1], 2)], chaves=[k for k in ks if k], antes=str(antes), depois=str(depois)))

    def um(l, marca=True):
        l = [k for k in l if (k if isinstance(k, str) else k["k"]) not in usadas]
        if not l:
            return None
        k = R.choice(l)
        if marca:
            usadas.add(k if isinstance(k, str) else k["k"])
        return k

    B = {s: r.B.get(s, {}) for s in r.sig}
    meio = lambda p: ponto_em(p, comprimento(p) / 2)[0]  # noqa: E731
    dentro = lambda k: r._borda(B[k[:2]][k]["p"]) > 30  # noqa: E731
    proprias = lambda n, regs=("legal", "especial", "semdados"): [x for x in r.X if x["em"] is None and x["reg"] in regs and comprimento(x["pts"]) > n and x["k"] in V]  # noqa: E731
    marcadas = lambda n, regs=("legal", "especial"): [x for x in r.X if x["em"] and x["reg"] in regs and comprimento(x["pts"]) > n]  # noqa: E731
    face = lambda k, reg, n=None: (r._face_em((reg, n), B[k[:2]][k]["p"]) or {}).get("g")  # noqa: E731

    def outro_ponto(g, p):
        """Outro lugar da mesma face, longe do centroide e da borda."""
        b = g.boundingBox()
        for _ in range(400):
            q = (R.uniform(b.xMinimum(), b.xMaximum()), R.uniform(b.yMinimum(), b.yMaximum()))
            if math.dist(q, p) > 60 and g.contains(ponto(q)) and g.distance(ponto(q)) == 0 and QgsGeometry(g).buffer(-20, 1).contains(ponto(q)):
                return q
        return None

    # ---------------------------------------------------------- um a um
    def e01():
        k = um([k for k in B["CE"] if dentro(k) and (face(k, "especial") is not None) and face(k, "especial").area() > 1e4])
        return k and (V.pop(k), nota("E01", B["CE"][k]["p"], [], B["CE"][k]["at"].get("nome"), "sem centroide"))

    def e02():
        k = um([k for k in B["CL"] if inteiro(B["CL"][k]["at"].get("tipo")) in (2, 3) and dentro(k)])
        return k and (V.pop(k), nota("E02", B["CL"][k]["p"], [], B["CL"][k]["at"].get("nome"), "sem centroide"))

    def e03():
        k = um([k for k in B["CS"] if dentro(k) and any(x["reg"] == "semdados" and face(k, "semdados") is not None and face(k, "semdados").buffer(1, 2).contains(linha(x["pts"])) for x in r.X)])
        return k and (V.pop(k), nota("E03", B["CS"][k]["p"], [], "área sem dados", "sem centroide"))

    def e04():
        k = um([k for s in ("CE", "CL") for k in B[s] if dentro(k)])
        if k:
            f = B[k[:2]][k]
            q = outro_ponto(face(k, "especial" if k[:2] == "CE" else "legal", None if k[:2] == "CE" else inteiro(f["at"]["tipo"])), f["p"])
            return q and nota("E04", q, [k, nova(f["cam"], ponto(q), f["at"])], "um centroide", "dois iguais")

    def e05():
        k = um([k for s in ("CE", "CL") for k in B[s] if dentro(k) and inteiro(B[s][k]["at"].get("tipo")) != 1])
        if k:
            f = B[k[:2]][k]
            q = outro_ponto(face(k, "especial" if k[:2] == "CE" else "legal", None if k[:2] == "CE" else inteiro(f["at"]["tipo"])), f["p"])
            return q and nota("E05", q, [k, nova(f["cam"], ponto(q), dict(f["at"], nome="Território Inventado", geocodigo_ibge=(str(f["at"].get("geocodigo_ibge") or "") + "0000000")[:2] + "99999" if inteiro(f["at"]["tipo"]) == 3 and k[:2] == "CL" else f["at"].get("geocodigo_ibge")))], f["at"].get("nome"), "mais um centroide, de outro nome")

    def e06():
        l = [x for x in proprias(100) if any(r._borda(x["pts"][e]) > 5 for e in (0, -1))]
        x = um(l)
        if x:
            p = x["pts"] if r._borda(x["pts"][-1]) > 5 else x["pts"][::-1]
            q = corta(p, 0, comprimento(p) - 30)
            V[x["k"]]["g"] = geo(linha(q))
            return nota("E06", q[-1], [x["k"]], "fechado", "para 30 m antes") or True

    def e07():
        x = um(proprias(300))
        if x:
            L = comprimento(x["pts"])
            s = L * R.uniform(.35, .65)
            a, b = corta(x["pts"], 0, s - 20), corta(x["pts"], s + 20, L)
            V[x["k"]]["g"] = geo(linha(a))
            return nota("E07", ponto_em(x["pts"], s)[0], [x["k"], nova(V[x["k"]]["cam"], linha(b), V[x["k"]]["at"])], "linha inteira", "buraco de 40 m") or True

    def e08():
        x = um(marcadas(60))
        if x:
            c, z = ("limite_legal", 97) if x["reg"] == "legal" else ("limite_especial", 2)
            antes = V[x["k"]]["at"][c]
            V[x["k"]]["at"][c] = z
            return nota("E08", meio(x["pts"]), [x["k"]], f"{c} = {antes}", f"{c} = {z}", c) or True

    def e09():
        l = [k for z in HOSP for k, v in r.H[z].items() if inteiro(v["at"].get("limite_legal")) == 97 and inteiro(v["at"].get("limite_especial")) == 2 and linha(v["pts"]).intersection(A).length() > 150]
        k = um(l)
        if k:
            c, z = R.choice((("limite_legal", 3), ("limite_especial", 1)))
            v = r.H[k[0]][k]
            V[k]["at"][c] = z
            return nota("E09", meio(max((list(map(tuple, p)) for p in partes_linha(linha(v["pts"]).intersection(A))), key=comprimento)), [k], f"{c} vazio", f"{c} = {z}", c) or True

    def e10():
        x = um([x for x in proprias(60, ("legal",)) + marcadas(60, ("legal",)) if x["nivel"] in (1, 3)])
        if x:
            n = 2 if x["nivel"] == 3 else 3
            c = "limite_legal" if x["em"] else "tipo"
            V[x["k"]]["at"][c] = n
            return nota("E10", meio(x["pts"]), [x["k"]], f"{c} = {x['nivel']}", f"{c} = {n}", c) or True

    def e11():
        x = um(proprias(60))
        return x and (nota("E11", meio(x["pts"]), [x["k"], nova(V[x["k"]]["cam"], linha(x["pts"]), V[x["k"]]["at"])], "uma linha", "duas iguais") or True)

    def e12():
        x = um(marcadas(200))
        if x:
            cam = r._n("delimitador_legal" if x["reg"] == "legal" else "delimitador_especial")
            return nota("E12", meio(x["pts"]), [x["k"], nova(cam, linha(x["pts"]), dict(tipo=x["nivel"], em_litigio=2))], "só a marca na feição", "marca e delimitador") or True

    def e13():
        x = um(proprias(200, ("legal",)))
        if x:
            L = comprimento(x["pts"])
            q = corta(x["pts"], L * .3, L * .7)
            return nota("E13", meio(q), [x["k"], nova(r._n("delimitador_especial"), linha(q), {})], "só o limite legal", "limite especial repetido em cima") or True

    def e14():
        k = um([k for k in B["CE"] if dentro(k) and face(k, "especial") is not None and face(k, "especial").area() > 5e4])
        if k:
            g = face(k, "especial")
            p = B["CE"][k]["p"]
            corte = linha([(p[0] + 25, p[1] - 9e4), (p[0] + 25, p[1] + 9e4)]).intersection(g)
            c = min(corte.asGeometryCollection() if corte.isMultipart() else [corte], key=lambda c: c.distance(ponto(p)))
            q = [(v.x(), v.y()) for v in c.vertices()]
            lado = [f for f in partes_area(QgsGeometry.polygonize([une([linha(a) for z in partes_area(g) for a in z] + [linha(q)], .01)]))]
            z = nova(r._n("delimitador_especial"), linha(q), {})
            novos = [z]
            for f in lado:  # as duas metades ficam com centroide igual: a linha é que não separa nada
                f = poligono(f)
                if g.contains(f.pointOnSurface()) and not f.contains(ponto(p)) and f.area() > 100:
                    for c in [c for c in B["CE"] if g.contains(ponto(B["CE"][c]["p"]))]:
                        novos.append(nova(B["CE"][c]["cam"], ponto(r._miolo(f)), B["CE"][c]["at"]))
            return nota("E14", meio(q), novos[:1], "território inteiro", "cortado por uma linha à toa") or True

    def poligonos(ss=("AE", "AL", "AS")):
        return [k for s in ss for k in B[s] if B[s][k]["g"].intersection(A).area() > 1e5]

    def e15():
        ss = {k: [c for s in ("CE", "CL", "CS") for c in B[s] if s[1] == k[1] and r._quem(c)[:2] == r._quem(k)[:2]] for k in poligonos() if k[1] != "S" or len(B["AS"]) == 1}
        nomes = collections.Counter(r._quem(k)[:2] for k in ss)
        k = um([k for k in ss if ss[k] and nomes[r._quem(k)[:2]] == 1 and sum(o[:2] == k[:2] for o in ss) > 1])
        if k:
            V.pop(k)
            c = ss[k][0]
            return nota("E15", B[c[:2]][c]["p"], ss[k], B[k[:2]][k]["at"].get("nome"), "sem polígono") or True

    def e16():
        for _ in range(10):
            k = um([k for k in poligonos() if k[1] == "S" or any(r._quem(c)[:2] == r._quem(k)[:2] for c in {**B["CE"], **B["CL"]})])
            if not k:
                return None
            g = B[k[:2]][k]["g"].intersection(A)
            anel = max(partes_area(g), key=lambda p: poligono(p).area())[0]
            c = [ponto_em(anel, comprimento(anel) * R.random())[0] for _ in range(60)]
            c = [q for q in c if r._borda(q) > 400]
            if not c:
                continue
            m = ponto(c[0]).buffer(150, 8)
            V[k]["g"] = geo(B[k[:2]][k]["g"].difference(m))
            return nota("E16", c[0], [k], "igual às linhas", "mordida de 150 m de raio") or True

    def e17():
        k = um([k for k in poligonos(("AE", "AL")) if any(r._quem(c)[:2] == r._quem(k)[:2] for c in {**B["CE"], **B["CL"]})])
        if k:
            a = V[k]["at"]["nome"]
            V[k]["at"]["nome"] = a + " Novo"
            return nota("E17", r._lugar_de(k), [k], a, a + " Novo", "nome") or True

    def e18():
        b = A.boundingBox()
        for _ in range(200):
            q = (R.uniform(b.xMinimum() + 900, b.xMaximum() - 900), R.uniform(b.yMinimum() + 900, b.yMaximum() - 900))
            g = ponto(q).buffer(400, 4)
            if A.contains(g) and not any(inteiro(f["at"].get("tipo")) == 2 and f["g"].intersects(g) for f in B["AE"].values()):
                k = nova(r._n("area_especial"), g, dict(nome="Terra Indígena Inventada", tipo=2, geometria_aproximada=1))
                return nota("E18", q, [k], "nada", "polígono solto") or True

    def carta():
        return [k for k in B["LL"] if B["LL"][k]["g"].length() > 100]

    def e19():
        k = um(carta())
        return k and (V.pop(k), nota("E19", meio(max(B["LL"][k]["partes"], key=comprimento)), [x["k"] for x in r.X if x["reg"] == "legal" and B["LL"][k]["g"].buffer(1, 2).contains(linha(x["pts"]))], "desenhada", "apagada"))

    def e20():
        k = um(carta())
        if k:
            a = inteiro(V[k]["at"]["tipo"])
            V[k]["at"]["tipo"] = z = 2 if a != 2 else 3
            return nota("E20", r._lugar_de(k), [k], a, z, "tipo") or True

    def e21():
        k = um(carta())
        if k:
            a = inteiro(V[k]["at"]["sobreposto"])
            V[k]["at"]["sobreposto"] = z = 3 - a
            return nota("E21", r._lugar_de(k), [k], a, z, "sobreposto") or True

    def e22():
        b = A.boundingBox()
        p = [(b.xMinimum() + b.width() * R.uniform(.2, .7), b.yMinimum() + b.height() * R.uniform(.2, .8))]
        p.append((p[0][0] + 700, p[0][1] + 300))
        return nota("E22", meio(p), [nova(r._n("linha_legal"), linha(p), dict(tipo=3, sobreposto=2, geometria_aproximada=1, em_litigio=2, exibir_rotulo_aproximado=1))], "nada", "linha sem delimitador") or True

    def e24():
        s = R.choice([s for s in ("CE", "CL") if B[s]])
        k = nova(r._n(r.sig[s]), None, next(iter(B[s].values()))["at"])
        return nota("E24", r._miolo(A), [k], "-", "sem geometria") or True

    def e25():
        l = [x for x in proprias(100) if any(r._borda(x["pts"][e]) < 1 for e in (0, -1))]
        x = um(l)
        if x:
            p = x["pts"] if r._borda(x["pts"][-1]) < 1 else x["pts"][::-1]
            c = A.centroid().asPoint()
            n = math.dist((c.x(), c.y()), p[-1])
            q = p + [(p[-1][0] + (p[-1][0] - c.x()) / n * 120, p[-1][1] + (p[-1][1] - c.y()) / n * 120)]
            V[x["k"]]["g"] = geo(linha(q))
            return nota("E25", p[-1], [x["k"]], "acaba na moldura", "passa 120 m") or True

    def e26():
        k = um([k for k in B["CS"] if face(k, "semdados") is not None and r._id_camada(r._n("via")) is not None], marca=False)
        if k:
            g = face(k, "semdados").buffer(-30, 2)
            p = B["CS"][k]["p"]
            c = linha([(p[0] - 150, p[1]), (p[0] + 150, p[1] + 40)]).intersection(g)
            if c.length() > 60:
                q = [(v.x(), v.y()) for v in c.vertices()]
                return nota("E26", meio(q), [nova(r._n("via"), linha(q), dict(tipo=3, nome=None, limite_legal=97, limite_especial=2, em_litigio=2))], "nada", "via onde não há dado") or True

    def e27():
        fora = [k for k in B["CL"] if inteiro(B["CL"][k]["at"].get("tipo")) == 1 and simples(B["CL"][k]["at"].get("nome")) != "brasil"]
        for f in fora:
            g = face(f, "legal", 1)
            cs = [k for k in B["CS"] if g is not None and g.contains(ponto(B["CS"][k]["p"])) and k not in usadas]
            if cs:
                for k in cs:
                    s = face(k, "semdados")
                    V.pop(k)
                    usadas.add(k)
                    for x in [x for x in r.X if x["reg"] == "semdados" and s is not None and s.buffer(1, 2).contains(linha(x["pts"]))]:
                        V.pop(x["k"], None)
                        usadas.add(x["k"])
                    for a in [a for a in B["AS"] if B["AS"][a]["g"].intersection(g).area() > .5 * B["AS"][a]["g"].area()]:
                        V.pop(a, None)
                return nota("E27", B["CS"][cs[0]]["p"], [f], "área sem dados", "nada") or True

    def e28():
        x = um(proprias(200, ("especial",)) or proprias(200, ("legal",)))
        k = x and um([k for k in B["CE" if x["reg"] == "especial" else "CL"] if dentro(k) and (x["reg"] == "especial" or inteiro(B["CL"][k]["at"]["tipo"]) == x["nivel"]) and (face(k, x["reg"], x["nivel"]) or QgsGeometry()).distance(ponto(meio(x["pts"]))) < 1])
        if k:
            q = meio(x["pts"])
            V[k]["g"] = geo(ponto(q))
            return nota("E28", q, [k], "dentro da face", "em cima da linha") or True

    def e29():
        k = um(list(B["PC"]))
        if k:
            a = V[k]["at"]["latitude"]
            V[k]["at"]["latitude"] = z = f"{float(a) + .002:.8f}"
            return nota("E29", B["PC"][k]["p"], [k], a, z, "latitude") or True

    def e30():
        l = list(B["PC"])
        if len(l) > 1:
            a, b = R.sample(l, 2)
            v = V[b]["at"]["cod_ponto"]
            V[b]["at"]["cod_ponto"] = V[a]["at"]["cod_ponto"]
            return nota("E30", B["PC"][b]["p"], [a, b], v, V[a]["at"]["cod_ponto"], "cod_ponto") or True

    def atributo(cod, k, campo, z):
        if not k:
            return None
        a = V[k]["at"][campo]
        V[k]["at"][campo] = z(a) if callable(z) else z
        return nota(cod, r._lugar_de(k), [k], a, V[k]["at"][campo], campo) or True

    def a04():
        k = um([k for z in HOSP for k, v in r.H[z].items() if inteiro(v["at"].get("limite_legal")) == 97 and A.contains(linha(v["pts"]))])
        if k:
            V[k]["at"]["em_litigio"] = 1
            return nota("A04", meio(r.H[k[0]][k]["pts"]), [k], 2, 1, "em_litigio") or True

    nomeados = lambda s="CE": [k for k in B[s] if B[s][k]["at"].get("nome")]  # noqa: E731
    municipios = lambda: [k for k in B["CL"] if inteiro(B["CL"][k]["at"].get("tipo")) == 3 and B["CL"][k]["at"].get("geocodigo_ibge")]  # noqa: E731

    def igual(cod, k, campo, z):
        """O mesmo erro em todos os centroides e polígonos do território, para só a fonte o denunciar."""
        if not k:
            return None
        q = r._quem(k)[:2]
        ks = [j for s in ("CE", "AE", "CL", "AL") for j in B[s] if s[1] == k[1] and j in V and r._quem(j)[:2] == q]
        a = V[k]["at"][campo]
        ks += [j for j, v in V.items() if j[0] == "Z" and v["cam"] in {V[i]["cam"] for i in ks} and (inteiro(v["at"].get("tipo")), v["at"].get("nome")) == q]  # e nas cópias que outro erro pôs
        for j in ks:
            V[j]["at"][campo] = z(a) if callable(z) else z
            usadas.add(j)
        return nota(cod, B[k[:2]][k]["p"], ks, a, V[k]["at"][campo], campo) or True

    def f01():
        nomes = collections.defaultdict(list)
        for k in B["CE"]:
            nomes[r._quem(k)[:2]].append(k)
        l = [q for q, ks in nomes.items() if not any(k in usadas for k in ks)]
        if not l:
            return None
        q = R.choice(l)
        ks = nomes[q]
        g = une([face(k, "especial") for k in ks if face(k, "especial") is not None])
        for x in [x for x in r.X if x["reg"] == "especial"]:
            # some a linha que só este território usa
            if g.buffer(1, 2).contains(linha(x["pts"])) and all(len(l := [d for d in (r._donos("especial", p) for p in r._lados(x, .5)) if d is not None]) == 2 and {z[:2] for z in l[0] ^ l[1]} <= {q} for _ in (0,)):
                if x["em"]:
                    V[x["k"]]["at"]["limite_especial"] = 2
                else:
                    V.pop(x["k"], None)
                usadas.add(x["k"])
        for k in ks + [k for k in B["AE"] if r._quem(k)[:2] == q]:
            V.pop(k, None)
            usadas.add(k)
        return nota("F01", r._miolo(g), [], q[1], "nada") or True

    def f02():
        b = A.boundingBox()
        pr = une([linha(x["pts"]) for x in r.X])
        for _ in range(500):
            q = (R.uniform(b.xMinimum() + 900, b.xMaximum() - 900), R.uniform(b.yMinimum() + 900, b.yMaximum() - 900))
            g = ponto(q).buffer(R.uniform(200, 450), 4)
            if A.contains(g) and g.distance(pr) > 50 and all(math.dist(q, f["p"]) > 500 for s in ("CE", "CL", "CS") for f in B[s].values()):
                at = dict(nome="Terra Indígena Água Nova", tipo=2, geometria_aproximada=1, visivel=1, justificativa_txt=2)
                ks = [nova(r._n("delimitador_especial"), linha([(v.x(), v.y()) for v in g.vertices()]), {}), nova(r._n("centroide_especial"), ponto(q), at), nova(r._n("area_especial"), g, at)]
                donos = [k for k, f in B["CE"].items() if face(k, "especial") is not None and face(k, "especial").contains(ponto(q))]
                for k in donos:  # quem já ocupava o lugar continua ali: o centroide dele se repete dentro
                    ks.append(nova(B["CE"][k]["cam"], ponto((q[0] + 8, q[1] + 8)), B["CE"][k]["at"]))
                return nota("F02", q, ks[:3], "nada", "Terra Indígena Água Nova") or True

    def f06():
        x = um(proprias(2500, ("legal", "especial")))
        if x:
            L, p = comprimento(x["pts"]), x["pts"]
            s = L * R.uniform(.35, .65)
            a, b, m = ponto_em(p, s - 700)[0], ponto_em(p, s + 700)[0], ponto_em(p, s)[0]
            n = math.dist(a, b) or 1
            u = (-(b[1] - a[1]) / n, (b[0] - a[0]) / n)
            q = (m[0] + 300 * u[0], m[1] + 300 * u[1])
            novo = corta(p, 0, s - 700) + [((a[0] + q[0]) / 2 + 100 * u[0], (a[1] + q[1]) / 2 + 100 * u[1]), q, ((b[0] + q[0]) / 2 + 100 * u[0], (b[1] + q[1]) / 2 + 100 * u[1])] + corta(p, s + 700, L)
            V[x["k"]]["g"] = geo(linha(novo))
            return nota("F06", q, [x["k"]], "na linha certa", "barriga de 300 m") or True

    faz = dict(E01=e01, E02=e02, E03=e03, E04=e04, E05=e05, E06=e06, E07=e07, E08=e08, E09=e09, E10=e10, E11=e11, E12=e12, E13=e13, E14=e14, E15=e15, E16=e16, E17=e17, E18=e18, E19=e19, E20=e20, E21=e21, E22=e22, E24=e24, E25=e25, E26=e26, E27=e27,
               E28=e28, E29=e29, E30=e30,
               A01=lambda: atributo("A01", um([k for s in ("CE", "CL", "AE") for k in B[s]]), "geometria_aproximada", 9999), A02=lambda: atributo("A02", um(nomeados()), "tipo", 88), A03=lambda: igual("A03", um(nomeados()), "nome", lambda a: a[0].lower() + a[1:]), A04=a04,
               A05=lambda: igual("A05", um(municipios()), "geocodigo_ibge", lambda a: ("35" if a[:2] != "35" else "33") + a[2:]), F01=f01, F02=f02,
               F03=lambda: igual("F03", um(nomeados() + [k for k in municipios()]), "nome", lambda a: re.sub(r"\w+$", "Bonito", a)), F04=lambda: igual("F04", um([k for k in nomeados() if inteiro(B["CE"][k]["at"]["tipo"]) != 31]), "tipo", 31),
               F05=lambda: igual("F05", um(municipios()), "geocodigo_ibge", lambda a: a[:2] + "00001"), F06=f06,
               F07=lambda: igual("F07", um([k for k in municipios() if inteiro(V[k]["at"].get("populacao"))]), "populacao", lambda a: int(inteiro(a) * .92)))
    nao = []
    for cod in [c for c in TIPOS if c != "E23" and (so is None or c in so)]:
        n = len(gab)
        faz[cod]()
        if len(gab) == n:
            nao.append(cod)
    if so is None or "E23" in so:  # por último, porque troca o campo id
        l = [k for k in V if V[k]["cam"] in (r._n("centroide_especial"), r._n("linha_legal"), r._n("delimitador_especial"), r._n("centroide_legal")) and k in r.f and k not in usadas and "id" in V[k]["at"]]
        cams = collections.defaultdict(list)
        for k in l:
            cams[V[k]["cam"]].append(k)
        l = [x for x in cams.values() if len(x) > 1]
        if l:
            a, b = R.sample(R.choice(l), 2)
            V[b]["at"]["id"] = V[a]["at"]["id"]
            nota("E23", r._lugar_de(b), [a, b], "id próprio", "id de outra", "id")
        else:
            nao.append("E23")
    # ------------------------------------------------------------ grava
    lugar, primeiro = {}, True
    revisao = [n for n in ("aux_revisao_p", "aux_revisao_l", "aux_revisao_a") if QgsProject.instance().mapLayersByName(n)]
    for cam in ordem + revisao:
        c = r._id_camada(cam) if cam in ordem else QgsProject.instance().mapLayersByName(cam)[0]
        fs = c.fields()
        if "fid" in fs.names():
            fs.remove(fs.indexOf("fid"))
        o = QgsVectorFileWriter.SaveVectorOptions()
        o.driverName, o.layerName, o.layerOptions = "GPKG", cam, ["GEOMETRY_NAME=geom", "FID=fid"]
        if not primeiro:
            o.actionOnExistingFile = QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
        primeiro = False
        w = QgsVectorFileWriter.create(copia, fs, c.wkbType(), c.crs(), QgsProject.instance().transformContext(), o)
        if w.hasError() != QgsVectorFileWriter.WriterError.NoError:
            raise RuntimeError(w.errorMessage())
        ks = [k for k in V if V[k]["cam"] == cam]
        R.shuffle(ks)
        for i, k in enumerate(ks, 1):
            f = QgsFeature(fs)
            f.setGeometry(V[k]["g"])
            for n in fs.names():
                z = V[k]["at"].get(n)
                f.setAttribute(n, NULL if z is None else z)
            if not w.addFeature(f):
                raise RuntimeError(w.errorMessage())
            lugar[k] = f"{cam} {i}"
        del w
    geo_ = QgsCoordinateTransform(QgsCoordinateReferenceSystem(r.est["crs"]), QgsCoordinateReferenceSystem("EPSG:4674"), QgsProject.instance())
    for i, x in enumerate(gab, 1):
        q = geo_.transform(QgsPointXY(*x.pop("geom")))
        x.update(n=i, geom=[q.x(), q.y()], feicoes=[lugar[k] for k in x.pop("chaves") if k in lugar])
    with open(gabarito, "w", encoding="utf-8") as f:
        json.dump(dict(semente=semente, area=area, crs=r.est["crs"], nao_couberam=nao, erros=gab), f, ensure_ascii=False, indent=1)
    return dict(erros=len(gab), nao_couberam=nao)


def conferir(gabarito, banco, raio=40.0):
    """Compara as flags salvas no banco com o gabarito: achados, perdidos e flags a mais."""
    with open(gabarito, encoding="utf-8") as f:
        g_ = json.load(f)
    crs, flags = QgsCoordinateReferenceSystem(g_["crs"]), []
    for s in "pla":
        c = _abre(banco, f"aux_revisao_{s}")
        if c is None:
            continue
        t = QgsCoordinateTransform(c.crs(), crs, QgsProject.instance())
        for f in c.getFeatures():
            g = QgsGeometry(f.geometry())
            g.transform(t)
            m = re.match(r".*?\] ([A-Z0-9+]+)(?: em (.*))?$", str(f["observacao"] or ""))
            flags.append(dict(camada=f"aux_revisao_{s}", fid=f.id(), g=g, desc=str(f["descricao"]), cods=set(m.group(1).split("+")) if m else set(), fs=set((m.group(2) or "").split(", ")) if m else set(), erros=[]))
    t = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4674"), crs, QgsProject.instance())
    linhas = []
    for x in g_["erros"]:
        p = t.transform(QgsPointXY(*x["geom"]))
        p = ponto((p.x(), p.y()))
        bons = [f for f in flags if f["cods"] & TIPOS[x["cod"]][2] and (set(x["feicoes"]) & f["fs"] or f["g"].distance(p) < raio)]
        for f in bons:
            f["erros"].append(x["n"])
        linhas.append(dict(n=x["n"], cod=x["cod"], erro=x["erro"], fonte=x["fonte"], de=x["antes"], para=x["depois"], feicoes=x["feicoes"], achado=bool(bons), flags=[f"{f['camada']} {f['fid']}: {f['desc']}" for f in bons][:3]))
    return dict(erros=len(linhas), achados=sum(x["achado"] for x in linhas), so_fonte=[sum(x["achado"] for x in linhas if x["fonte"]), sum(x["fonte"] for x in linhas)], flags=len(flags),
                flags_fora_da_lista=[dict(camada=f["camada"], fid=f["fid"], cods=sorted(f["cods"]), desc=f["desc"], centro=[round(f["g"].centroid().asPoint().x()), round(f["g"].centroid().asPoint().y())]) for f in flags if not f["erros"]],
                nao_couberam=g_["nao_couberam"], linhas=linhas)
