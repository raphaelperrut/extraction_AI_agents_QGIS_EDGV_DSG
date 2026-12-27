# -*- coding: utf-8 -*-
"""Demais transportes da subfase: obras viárias (viaduto, túnel), dutos, calçadão, teleférico, travessias e hidrovias.

As feições dessas camadas têm chave com letra e fid ("O12" obra 12, "D3" duto 3), para não confundir com o fid das vias.
Como nas vias, aqui só se lê: tudo vira apontamento.
"""
import collections
import json
import math
import re

from qgis.core import QgsExpression, QgsExpressionContext, QgsExpressionContextUtils, QgsFeature, QgsField, QgsFields, QgsGeometry, QgsPointXY, QgsProject, NULL
from qgis.PyQt.QtCore import QMetaType

from . import checagens as C
from . import nomes as N

# camada: (letra, como chamar)
CAMADAS = {
    "infra_elemento_viario_l": ("O", "obra viária"),
    "infra_trecho_duto_l": ("D", "duto"),
    "infra_mobilidade_urbana_l": ("M", "calçadão"),
    "infra_elemento_infraestrutura_l": ("I", "elemento de infraestrutura"),
    "infra_elemento_infraestrutura_p": ("X", "elemento de infraestrutura"),
    "infra_elemento_infraestrutura_a": ("Y", "elemento de infraestrutura"),
    "infra_travessia_hidroviaria_l": ("T", "travessia"),
    "infra_travessia_hidroviaria_p": ("P", "travessia"),
    "infra_trecho_hidroviario_l": ("H", "trecho hidroviário"),
    "infra_pista_pouso_l": ("L", "pista de pouso"),
    "infra_pista_pouso_p": ("U", "heliponto"),
    "infra_pista_pouso_a": ("Z", "pista de pouso"),
}
CABO, PEDESTRE, ATRACA = {1501, 2001, 2098}, {607, 608, 609}, set(range(1938, 1945))
NOME_TIPO = {1501: "funicular", 2001: "teleférico", 2098: "caminho aéreo", 607: "passagem subterrânea de pedestre", 608: "passarela", 609: "pinguela", 1001: "eclusa",
             1801: "fundeadouro", 10: "pista de táxi", 101: "calha", 201: "correia transportadora", 202: "correia transportadora", 298: "correia transportadora"}
OBRAS = {101, 102, 301, 302}
NOME_OBRA = {101: "túnel", 102: "passagem subterrânea", 301: "passagem elevada", 302: "viaduto"}
RODOVIARIO = 4
VISTA = ("infra_ferrovia_l", "elemnat_trecho_drenagem_l")   # só para saber o que a obra cruza
SUBSTANCIA = {"water": {301}, "gas": {308}, "natural_gas": {308}, "cng": {308}, "lpg": {308}, "oil": {302, 306}, "crude_oil": {302, 306}, "fuel": {302, 303, 305},
              "gasoline": {303}, "kerosene": {305}, "naphtha": {307}, "ethanol": {304}, "sewage": {310}, "wastewater": {309, 310}, "rainwater": {101, 301}}


def ordem(k):
    """Vias (fid) primeiro, depois as outras por letra e fid."""
    return (1, k[0], int(k[1:])) if isinstance(k, str) else (0, "", k)


def chama(v):
    """Nome da feição para o texto da flag: 'passarela', 'duto'."""
    t, letra = v["at"].get("tipo"), CAMADAS[v["camada"]][0]
    if letra == "O":
        return NOME_OBRA.get(t, "obra viária")
    if letra in "DIXYLZ" and t in NOME_TIPO and not (letra != "D" and t in (101, 201, 202, 298)):
        return NOME_TIPO[t]
    return "atracadouro" if letra in "IXY" and t in ATRACA else CAMADAS[v["camada"]][1]


def rotulo(k, outras):
    """'D3' -> 'duto D3'."""
    return f"{chama(outras[k])} {k}"


def minimo_mm(v):
    """Chave do mínimo em parametros.json, ou None quando a norma não define."""
    t, letra = v["at"].get("tipo"), CAMADAS[v["camada"]][0]
    if letra == "D":
        return "duto_min_mm"
    if letra == "I":
        return "cabo_min_mm" if t in CABO else "atracadouro_min_mm" if t in ATRACA else "travessia_min_mm"
    return {"T": "travessia_min_mm", "L": "pista_min_mm"}.get(letra)


def _amostra(p, passo=5.0):
    L = C.comprimento(p)
    n = max(3, int(L // passo))
    return [C.ponto_em(p, L * (k + .5) / n) for k in range(n)]


def _coberta(p, q, raio, ang=25):
    """Parte (0 a 1) da linha p que corre a até raio metros de q, e a distância mediana."""
    ds = []
    am = _amostra(p)
    for x, a in am:
        d, _, _, b = C.projeta(x, q)
        if d <= raio and C.dif_angulo(a, b) < ang:
            ds.append(d)
    return len(ds) / len(am), sorted(ds)[len(ds) // 2] if ds else None


def obras(vias, outras, contexto, par, escala, dentro, tem_camada, na_classe):
    """Viaduto, passagem elevada, túnel e passagem subterrânea: a feição da obra contra o trecho de via."""
    out, O = [], {k: v for k, v in outras.items() if v["camada"] == "infra_elemento_viario_l"}
    raio = par["raio_topologia_mm"]["valor"] * escala / 1000

    def ap(cod, grav, tipo, geom, fs, desc, campo=None):
        x = dict(cod=cod, grav=grav, tipo=tipo, geom=geom, vias=list(fs), desc=desc)
        if campo:
            x["campo"] = campo
        out.append(x)
    iv = C.Indice([(f, v["pts"]) for f, v in vias.items()])
    ix = C.Indice([(f, v["pts"]) for f, v in vias.items()] + [(("ctx", c, i), p) for c, l in contexto.items() for i, p in enumerate(l)])
    com_obra = collections.defaultdict(list)

    def cruza(p, k, t, meus, partes=None):
        """O que passa por baixo (ou por cima) da obra k tem de justificar o tipo."""
        partes, campo = partes or [p], "tipo_elemento_viario" if not isinstance(k, str) else "tipo"
        liga = {f for q in partes for z in (q[0], q[-1]) for _, f, _, _, _ in iv.perto(z, 1.0)}
        x = {f for q in partes for a, b in zip(q, q[1:]) for f in _cruzadas(ix, a, b)} - set(meus) - liga
        via = [f for f in x if not isinstance(f, tuple) or f[1] == "infra_ferrovia_l"]
        agua = [f for f in x if isinstance(f, tuple) and "drenagem" in f[1]]
        if t in (301, 302) and not via:
            ap("O06", "confirmar", "p", C.meio(partes[0]), [k], f"{campo}: {t}, mas a obra só cruza água: é ponte (interseção com hidrografia)?" if agua else
               f"{campo}: {t}, mas nenhuma via ou ferrovia passa por baixo; há {NOME_OBRA[t]} na imagem?", campo)
        elif t == 102 and not via:
            ap("O06", "confirmar", "p", C.meio(partes[0]), [k], f"{campo}: 102 (passagem subterrânea sob via), mas nenhuma via passa por cima", campo)
    for k, o in O.items():
        p, at, L = o["pts"], o["at"], C.comprimento(o["pts"])
        m, t = C.meio(p), at.get("tipo")
        nome = NOME_OBRA.get(t, "obra")
        if not dentro(m):
            continue
        # de quem é a obra
        cand = {f for q, _ in _amostra(p) for _, f, _, _, _ in iv.perto(q, 15)}
        l = sorted(((c, d, f) for f in cand for c, d in [_coberta(p, vias[f]["pts"], 15)] if c), key=lambda x: (-x[0], x[1]))
        juntas, tot = [], 0.0   # vias em sequência podem dividir a obra
        for c, d, f in l:
            if tot < .9 and c > .05:
                juntas.append((c, d, f))
                tot += c
        if at.get("modal_uso") not in (RODOVIARIO, None, 9999) and tot < .6:
            continue   # obra de ferrovia, metrô ou aeroporto: outra subfase
        if tot < .6:
            if na_classe:
                ap("O02", "erro", "p", m, [k], f"{_cap(nome)} sem via de deslocamento por cima: a obra tem de coincidir com o trecho de via")
            else:
                ap("O02", "confirmar", "p", m, [k], f"{_cap(nome)} sem via no banco: a feição da classe só se justifica se a via não existir como linha; falta extrair a via?")
            continue
        pior = max(d for _, d, _ in juntas)
        if pior > raio:
            ap("O02", "erro", "p", m, [k] + [f for _, _, f in juntas], f"{_cap(nome)} a {C._m(pior)} m da via {juntas[0][2]}: a obra tem de coincidir com o trecho de via")
        if at.get("modal_uso") not in (RODOVIARIO, 9999, None):
            ap("O05", "erro", "p", m, [k], f"modal_uso: {at.get('modal_uso')}, mas a obra é de via de deslocamento; o certo é 4 (Rodoviário)", "modal_uso")
        for c, d, f in juntas:
            com_obra[f].append(k)
            v = vias[f]["at"]
            tv = v.get("tipo_elemento_viario")
            sobra = C.comprimento(vias[f]["pts"]) - c * L
            if tv in (None, 97):
                ap("O03", "erro", "p", m, [f, k], f"tipo_elemento_viario: 97 na via {f}, mas há {nome} ({t}) sobre ela" + ("; dividir a via onde a obra começa e termina" if sobra > 5 else ""))
            elif tv != 9999 and t != 9999 and tv != t:
                ap("O03", "erro", "p", m, [f, k], f"tipo: a obra é {t} e a via {f} diz tipo_elemento_viario {tv}")
            elif sobra > 5:
                ap("O04", "erro", "p", m, [f, k], f"A via {f} passa {sobra:.0f} m do {nome}: dividir a via onde a obra começa e termina")
            if tv == t and not na_classe:
                ap("O07", "confirmar", "p", m, [k, f], f"{_cap(nome)} repetido: na Topo 2.0 basta o atributo na via {f}, que já diz {t}")
            if tv == t:
                for a, b in (("nr_faixas", "nr_faixas"), ("nr_pistas", "nr_pistas"), ("situacao_fisica", "situacao_fisica"), ("material_construcao", "material_construcao_elemento_viario"),
                             ("posicao_pista", "posicao_pista_elemento_viario")):
                    x, y = at.get(a), v.get(b)
                    if x not in (None, "", 9999) and y not in (None, "", 9999) and str(x) != str(y):
                        ap("O05", "erro", "p", m, [k], f"{a}: {x} na obra e {y} na via {f}", a)
        if at.get("material_construcao") == 97:
            ap("O05", "erro", "p", m, [k], f"material_construcao: não aplicável (97) em {nome}", "material_construcao")
        cruza(p, k, t, {f for _, _, f in juntas})
    for f, v in vias.items():
        t, p, m = v["at"].get("tipo_elemento_viario"), v["pts"], C.meio(v["pts"])
        if t not in OBRAS or com_obra[f] or not dentro(m):
            continue
        if tem_camada and na_classe:
            ap("O07", "erro", "p", m, [f], f"Falta a feição de {NOME_OBRA[t]} em infra_elemento_viario_l: a via {f} diz tipo_elemento_viario {t}")
        # a obra partida em trechos seguidos conta inteira
        grupo, resto = {f}, [f]
        while resto:
            for q in (vias[resto[-1]]["pts"][0], vias[resto.pop()]["pts"][-1]):
                for d, g, _, _, _ in iv.perto(q, 1.0):
                    if g not in grupo and vias[g]["at"].get("tipo_elemento_viario") == t and min(math.dist(q, vias[g]["pts"][z]) for z in (0, -1)) < 1:
                        grupo.add(g)
                        resto.append(g)
        if f != min(grupo):
            continue
        if len(grupo) == 1:
            cruza(p, f, t, grupo)
        else:
            cruza([q for g in grupo for q in vias[g]["pts"]], f, t, grupo, [vias[g]["pts"] for g in grupo])
    # via sobre ferrovia, sem nada que diga como passa
    for i, p in enumerate(contexto.get("infra_ferrovia_l", [])):
        for (a, b, _, _), q in C.Indice([(-1, p)] + [(f, vias[f]["pts"]) for f in {f for x, _ in _amostra(p, 20) for _, f, _, _, _ in iv.perto(x, 25)}]).cruzamentos().items():
            f = b if a == -1 else a
            if a == -1 and dentro(q) and not C._obra(vias[f]) and not com_obra[f]:
                ap("O08", "confirmar", "p", q, [f], f"A via {f} cruza a ferrovia sem viaduto nem túnel: é passagem em nível (interseção com hidrografia e transporte) ou falta a obra?")
    return out


def _cruzadas(ix, a, b):
    m, r = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), math.dist(a, b) / 2 + 1
    k = int(r // C.CEL) + 1
    cx, cy = int(m[0] // C.CEL), int(m[1] // C.CEL)
    return {ix.segs[i][0] for x in range(cx - k, cx + k + 1) for y in range(cy - k, cy + k + 1) for i in ix.cel.get((x, y), ()) if C._cruza(a, b, ix.segs[i][1], ix.segs[i][2])}


def linhas(vias, outras, par, escala, dentro, borda, moldura=True):
    """Dutos, cabos, travessias, calçadões e hidrovias: ligação, mínimos, repetição e sobreposição à via."""
    out, mm = [], escala / 1000
    lig, prol, raio = par["ligacao_m"]["valor"], par["prolonga_m"]["valor"], par["raio_topologia_mm"]["valor"] * mm

    def ap(cod, grav, tipo, geom, fs, desc, campo=None):
        x = dict(cod=cod, grav=grav, tipo=tipo, geom=geom, vias=list(fs), desc=desc)
        if campo:
            x["campo"] = campo
        out.append(x)
    iv = C.Indice([(f, v["pts"]) for f, v in vias.items()])
    por = collections.defaultdict(dict)
    for k, v in outras.items():
        por[v["camada"]][k] = v
    for camada, F in por.items():
        letra = CAMADAS[camada][0]
        if letra in "XPU":
            for k, v in F.items():
                if dentro(v["pts"][0]):
                    j = [g for g in F if ordem(g) > ordem(k) and math.dist(F[g]["pts"][0], v["pts"][0]) < 20]
                    if j:
                        ap("T01", "erro", "p", v["pts"][0], [k, j[0]], f"{_cap(chama(v))} com repetição: {k} e {j[0]} estão no mesmo lugar")
            continue
        L = {k: C.comprimento(v["pts"]) for k, v in F.items()}
        sobre = set()
        for k, v in F.items():
            for g in F:
                if ordem(g) > ordem(k) and k not in sobre:
                    (a, da), (b, db) = _coberta(v["pts"], F[g]["pts"], 5), _coberta(F[g]["pts"], v["pts"], 5)
                    if max(a, b) >= .8 and dentro(C.meio(v["pts"])):
                        d = da if a >= b else db
                        if d > raio and any(v["at"].get(c) != F[g]["at"].get(c) for c in ("tipo", "nome")):
                            continue   # dutos vizinhos na mesma faixa
                        sobre |= {k, g}
                        ap("T01", "erro" if d <= raio else "confirmar", "l", v["pts"] if a >= b else F[g]["pts"], (k, g),
                           f"{_cap(chama(v))} com repetição: {k} e {g} estão no mesmo lugar" + ("" if d <= raio else f", a {C._m(d)} m um do outro"))
        if letra in "YZ":
            for k, v in F.items():
                a = abs(sum(p[0] * q[1] - q[0] * p[1] for p, q in zip(v["pts"], v["pts"][1:]))) / 2
                m2 = par["pista_area_min_mm2"]["valor"] * mm * mm
                if letra == "Z" and a < m2 and dentro(C.meio(v["pts"])):
                    ap("T08", "erro", "p", C.meio(v["pts"]), [k], f"{_cap(chama(v))} de {a:.0f} m², menor que o mínimo de {m2:.0f} m² (1 mm²)")
            continue
        if letra == "O":
            continue
        # por cima da via
        if letra in "DIML":
            for k, v in F.items():
                n, junto = 0, collections.Counter()
                am = _amostra(v["pts"], 10)
                for q, a in am:
                    x = [f for d, f, _, _, b in iv.perto(q, raio) if C.dif_angulo(a, b) < 15]
                    n += bool(x)
                    junto.update(x)
                if n >= .8 * len(am) and dentro(C.meio(v["pts"])):
                    f = junto.most_common(1)[0][0]
                    ap("T02", "erro" if letra in "ML" else "confirmar", "l", v["pts"], (k, f), f"{_cap(chama(v))} {k} em cima da via {f}: " +
                       ("a mesma faixa não pode ser as duas coisas" if letra in "ML" else "conferir a posição"))
        ped = [k for k, v in F.items() if letra == "I" and v["at"].get("tipo") in PEDESTRE]
        for k in ped:
            p = F[k]["pts"]
            if dentro(C.meio(p)) and not any(_cruzadas(iv, a, b) for a, b in zip(p, p[1:])):
                ap("T05", "confirmar", "p", C.meio(p), [k], f"{_cap(chama(F[k]))} que não cruza nenhuma via: conferir o que ela atravessa")
        # rede: dutos, cabos e travessias
        R = {k: v for k, v in F.items() if letra in "DT" or letra == "I" and v["at"].get("tipo") in CABO}
        soltas = set()
        if R:
            M, ix = C.Malha(R), C.Indice([(k, v["pts"]) for k, v in R.items()])
        for n, l in enumerate(M.liga if R else []):
            p = M.nos[n]
            if len(l) == 1 and l[0][0] not in sobre:
                k = l[0][0]
                b, nome = borda(p), chama(R[k])
                if moldura and .1 < b <= prol and dentro(p) and letra == "D":
                    ap("T03", "erro", "p", p, [k], f"{_cap(nome)} para a {C._m(b)} m da moldura, sem tocar nela")
                    soltas.add(k)
                    continue
                if not dentro(p) or b <= .1:
                    continue
                viz, rumo = [], M.rumo(k, l[0][1]) + math.pi
                for d, g, s, q, ang in ix.perto(p, prol, (k,)):
                    if g in sobre:
                        continue
                    if C.dif_angulo(rumo, ang) < 25:   # duto vizinho na mesma faixa não é ligação; a continuação em frente é
                        e = min((R[g]["pts"][0], R[g]["pts"][-1]), key=lambda z: math.dist(z, p))
                        d = math.dist(p, e)
                        if d > prol or d > C.IGUAL and math.cos(math.atan2(e[1] - p[1], e[0] - p[0]) - rumo) < .9:
                            continue
                    viz.append((d, g))
                viz.sort(key=lambda x: x[0])
                if viz and letra != "T":
                    d, g = viz[0][:2]
                    ponta = min(math.dist(p, R[g]["pts"][0]), math.dist(p, R[g]["pts"][-1])) <= d + .1
                    if d > C.IGUAL and (not ponta or ordem(k) < ordem(g)):
                        ap("T04", "erro" if d <= lig else "confirmar", "p", p, [k, g], f"{_cap(nome)} com ponta a {C._m(d) if d >= .1 else 'menos de 0,1'} m de {g}, sem ligação")
                    soltas |= {k, g}
                elif letra == "T":
                    d = iv.perto(p, 50)
                    if not d or d[0][0] > raio:
                        ap("T05", "confirmar", "p", p, [k], "Ponta da travessia sem ligação com via: " + (f"a mais próxima está a {C._m(d[0][0])} m" if d else "nenhuma a menos de 50 m"))
            elif len(l) == 2 and l[0][0] != l[1][0] and dentro(p) and letra in "DI":
                ks = sorted((l[0][0], l[1][0]), key=ordem)
                a, b = (R[x]["at"] for x in ks)
                if set(ks) & sobre:
                    continue
                if all(a.get(c) == b.get(c) for c in a if c not in ("observacao", "texto_edicao")):
                    ap("T06", "erro", "p", p, ks, f"{_cap(chama(R[ks[0]]))} dividido sem motivo: {ks[0]} e {ks[1]} têm os mesmos atributos e deviam ser um só")
                elif a.get("tipo") != b.get("tipo"):
                    ap("T07", "confirmar", "p", p, ks, f"tipo: o duto muda de {a.get('tipo')} para {b.get('tipo')} no meio do caminho ({ks[0]} e {ks[1]})")
        # mínimo: nos dutos e cabos vale para o conjunto ligado
        grupos = [[k] for k in F if k not in R] + (C._junta(R, lambda a, b: bool({M.de[(a, 0)], M.de[(a, 1)]} & {M.de[(b, 0)], M.de[(b, 1)]})) if R else [])
        for g in grupos:
            chave = minimo_mm(F[g[0]])
            if not chave:
                continue
            tot, minimo = sum(L[k] for k in g), par[chave]["valor"] * mm
            if tot < minimo and not set(g) & (soltas | sobre) and all(borda(q) > .1 for k in g for q in (F[k]["pts"][0], F[k]["pts"][-1])) and dentro(C.meio(F[g[0]]["pts"])):
                for k in g:
                    ap("T08", "erro", "l", F[k]["pts"], [k], f"{_cap(chama(F[k]))} de {tot:.0f} m, menor que o mínimo de {minimo:.0f} m ({par[chave]['valor']:g} mm)".replace(".5 mm", ",5 mm").replace("0.8 mm", "0,8 mm"))
    return out


def _cap(t):
    return t[:1].upper() + t[1:]


class Transportes:
    """Leitura, atributos e comparação das demais camadas (herdada por Revisor)."""

    def _acha_outras(self):
        """Camadas de transporte do mesmo banco das vias, já abertas ou não."""
        from qgis.core import QgsVectorLayer
        import os
        p, v = QgsProject.instance(), self._camada(self.est["vias"])
        fonte, ach = v.source().split("|")[0], {}
        for nome in list(CAMADAS) + list(VISTA):
            l = p.mapLayersByName(nome)
            mesmo = [c for c in l if c.source().split("|")[0] == fonte]
            c = (mesmo or (l if v.providerType() != "ogr" else []) or [None])[0]
            if c is None and v.providerType() == "ogr" and os.path.exists(fonte):
                c = QgsVectorLayer(f"{fonte}|layername={nome}", nome, "ogr")
                if c.isValid():
                    p.addMapLayer(c)
                else:
                    c = None
            if c is not None:
                ach[nome] = c.id()
        self.est["outras"] = ach

    def _carrega_outras(self):
        self.outras, self.contexto = {}, {}
        for nome, i in self.est.get("outras", {}).items():
            c = QgsProject.instance().mapLayer(i)
            if c is None:
                continue
            t = self._tr(c.crs(), self.est["crs"])
            ret = self._tr(self.est["crs"], c.crs()).transformBoundingBox(self._area().boundingBox().buffered(300))
            tem = c.fields().names()
            mod = self.transportes.get("camadas", {}).get(nome, {}).get("atributos", [])
            for f in c.getFeatures(ret):
                if not f.hasGeometry() or f.geometry().isEmpty():
                    continue
                g = QgsGeometry(f.geometry())
                g.transform(t)
                if nome in VISTA:
                    self.contexto.setdefault(nome, []).extend([(q.x(), q.y()) for q in p] for p in (g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]) if len(p) > 1)
                    continue
                letra, do_agente = CAMADAS[nome][0], self.transportes["camadas"].get(nome, {}).get("tipos")
                at = {a["nome"]: None if f[a["nome"]] == NULL else f[a["nome"]] for a in mod if a["nome"] in tem}
                conhecido = {int(x) for a in mod if a["nome"] == "tipo" for x in a.get("valores", {})}
                if do_agente and at.get("tipo") in conhecido - set(do_agente):
                    continue   # ponte, bueiro, cais, torre: outra subfase
                if nome.endswith("_p"):
                    q = (g.asMultiPoint() if g.isMultipart() else [g.asPoint()])
                    pts, partes = [(q[0].x(), q[0].y())] * 2, len(q)
                elif nome.endswith("_a"):
                    q = [p[0] for p in (g.asMultiPolygon() if g.isMultipart() else [g.asPolygon()]) if p]
                    if not q:
                        continue
                    pts, partes = [(z.x(), z.y()) for z in max(q, key=len)], len(q)
                else:
                    q = [p for p in (g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]) if len(p) > 1]
                    if not q:
                        continue
                    pts, partes = [(z.x(), z.y()) for z in max(q, key=len)], len(q)
                self.outras[f"{letra}{f.id()}"] = dict(pts=pts, partes=partes, at=at, id=None if "id" not in tem or f["id"] == NULL else f["id"], camada=nome, ponto=nome.endswith("_p"))

    def _feicao(self, k):
        return self.outras[k] if isinstance(k, str) else self.vias[k]

    def _passa_agua(self, f):
        """A via f cruza drenagem do banco?"""
        p = self.vias[f]["pts"]
        ix = C.Indice([(i, q) for i, q in enumerate(self.contexto.get("elemnat_trecho_drenagem_l", []))])
        return any(_cruzadas(ix, a, b) for a, b in zip(p, p[1:]))

    def _outras_na_area(self):
        a, out = self._prepara_area()[1], []
        for k, v in self.outras.items():
            g = QgsGeometry.fromPointXY(QgsPointXY(*v["pts"][0])) if v["ponto"] else QgsGeometry.fromPolylineXY([QgsPointXY(*p) for p in v["pts"]])
            if a.intersects(g.constGet()):   # g guardada: sem a referência o QGIS fecha
                out.append(k)
        return out

    def _verificar_outras(self):
        """Apontamentos de todas as camadas além da via."""
        O = self.outras
        ap = C.geometria({k: v for k, v in O.items() if not v["ponto"]}, self.par)
        for x in ap:
            x["desc"] = f"{x['desc']} ({rotulo(x['vias'][0], O)})"
        ids = collections.defaultdict(list)
        for k, v in O.items():
            if v["id"] is not None:
                ids[(v["camada"], str(v["id"]))].append(k)
        for l in ids.values():
            for k in l[1:]:
                ap.append(dict(cod="G07", grav="erro", tipo="p", geom=C.meio(O[k]["pts"]), vias=[k, l[0]], desc=f"id: repetido nas feições {l[0]} e {k}; cada feição precisa do seu"))
        ap += obras(self.vias, O, self.contexto, self.par, self.escala, self._dentro, "infra_elemento_viario_l" in self.est.get("outras", {}),
                    self.est["modelo"] in self.par["obra_em_classe_propria"]["valor"])
        ap += linhas(self.vias, O, self.par, self.escala, self._dentro, self._borda, self.est["moldura"])
        return ap + self._atributos_outras()

    def _atributos_outras(self):
        T = dict(varchar=QMetaType.Type.QString, smallint=QMetaType.Type.Int, integer=QMetaType.Type.Int, real=QMetaType.Type.Double)
        out = []

        def ap(cod, grav, k, campo, desc):
            out.append(dict(cod=cod, grav=grav, tipo="p", geom=C.meio(self.outras[k]["pts"]), vias=[k], desc=desc, campo=campo))
        for camada in {v["camada"] for v in self.outras.values()}:
            mod = self.transportes["camadas"].get(camada)
            if not mod:
                continue
            campos = QgsFields()
            for a in mod["atributos"]:
                campos.append(QgsField(a["nome"], T[a["tipo"].split("(")[0]]))
            ctx = QgsExpressionContext()
            ctx.appendScopes(QgsExpressionContextUtils.globalProjectLayerScopes(None))
            ctx.setFields(campos)
            exprs = [(r, QgsExpression(r["regra"])) for r in mod.get("regras", [])]
            for k, v in self.outras.items():
                if v["camada"] != camada:
                    continue
                at, ruins = v["at"], set()
                for a in mod["atributos"]:
                    c, x = a["nome"], v["at"].get(a["nome"])
                    if a["nome"] not in at:
                        continue
                    if a["obrigatorio"] and x in (None, ""):
                        ap("A01", "erro", k, c, f"{c}: obrigatório e está vazio")
                        ruins.add(c)
                    elif a.get("valores") and x is not None and str(x) not in a["valores"]:
                        ap("A01", "erro", k, c, f"{c}: {'9999 (a preencher)' if x == 9999 else f'valor {x} fora do domínio'}")
                        ruins.add(c)
                for c in ("nr_faixas", "nr_pistas"):
                    if at.get(c) not in (None, "") and not re.fullmatch(r"\s*[1-9]\d*\s*", str(at[c])):
                        ap("A01", "erro", k, c, f'{c}: "{at[c]}" não é número inteiro maior que zero')
                        ruins.add(c)
                q = QgsFeature(campos)
                for i, c in enumerate(campos):
                    q.setAttribute(i, at.get(c.name()) if at.get(c.name()) is not None else NULL)
                ctx.setFeature(q)
                for r, x in exprs:
                    if r["atributo"] in ruins or "tipo" in ruins and re.search(r"\btipo\b", r["regra"]):
                        continue
                    if x.evaluate(ctx) and not x.hasEvalError():
                        raro = "incomum" in r["tipo_estilo"].lower()
                        ap("A02", "confirmar" if raro else "erro", k, r["atributo"], r["descricao"].replace(" - ", ": ", 1))
                if at.get("situacao_fisica") in (0, 1, 2, 4):
                    ap("A03", "confirmar", k, "situacao_fisica", f"situacao_fisica: {at['situacao_fisica']} é incomum; conferir na imagem")
                if at.get("visivel") == 2 and camada != "infra_trecho_duto_l":
                    ap("A03", "confirmar", k, "visivel", "visivel: Não; a feição não sairá na carta")
                if camada == "infra_trecho_duto_l" and at.get("tipo") in (0, 300):
                    ap("A03", "confirmar", k, "tipo", f"tipo: {at['tipo']} (desconhecido); alguma fonte diz o que o duto leva?")
                m = N.forma(at.get("nome"), sigla=True)
                if m:
                    ap("N01", "erro", k, "nome", m)
        usados = collections.Counter(v["at"].get("nome") for v in self.outras.values() if v["at"].get("nome"))
        for menos, mais in N.parecidos(usados):
            if not N.forma(menos):
                for k, v in self.outras.items():
                    if v["at"].get("nome") == menos:
                        ap("N02", "confirmar", k, "nome", f'nome: "{menos}" ({usados[menos]}) parecido com "{mais}" ({usados[mais]}): mesma feição com duas grafias?')
        return [x for x in out if self._dentro(x["geom"])]

    # ============================================================== fonte
    @staticmethod
    def _do_osm(t):
        """(camada, tipos aceitos) que a feição do OpenStreetMap pede, ou None."""
        if t.get("man_made") == "pipeline":
            s = SUBSTANCIA.get(t.get("substance") or t.get("type") or "")
            return ("infra_trecho_duto_l", s)
        if t.get("man_made") == "goods_conveyor":
            return ("infra_trecho_duto_l", {201, 202, 298})
        if t.get("bridge") == "aqueduct" and t.get("waterway"):
            return ("infra_trecho_duto_l", {101, 301})
        if t.get("aerialway") and t["aerialway"] not in ("pylon", "station", "zip_line", "goods"):
            return ("infra_elemento_infraestrutura_l", {2001, 2098})
        if t.get("railway") == "funicular":
            return ("infra_elemento_infraestrutura_l", {1501})
        if t.get("route") == "ferry":
            return ("infra_travessia_hidroviaria_l", None)
        if t.get("highway") == "pedestrian" and t.get("area") != "yes":
            return ("infra_mobilidade_urbana_l", None)
        if t.get("highway") == "footway" and t.get("bridge") not in (None, "no"):
            return ("infra_elemento_infraestrutura_l", {608, 609})
        if t.get("man_made") == "pier":
            return ("infra_elemento_infraestrutura_l", ATRACA)
        if t.get("aeroway") in ("runway", "taxiway", "helipad"):
            return {"runway": ("infra_pista_pouso_l", {9}), "taxiway": ("infra_pista_pouso_l", {10}), "helipad": ("infra_pista_pouso_p", {11})}[t["aeroway"]]
        return None

    def comparar_transportes(self, camada=None, destino=None, campo_tipo=None, origem=None, nome=None, campo_nome=None, so=None):
        """O que a fonte tem e falta no banco, além das vias: dutos, teleféricos, balsas, calçadões.

        Com camada (dutos da ANP ou da EPE, por exemplo), informe destino, a camada EDGV correspondente, e origem: "oficial", "carta" ou "outra".
        campo_tipo e campo_nome aceitam campo, expressão ou (campo, {valor: código}). Tudo vira apontamento A CONFIRMAR.
        Sem camada, usa a consulta ao OpenStreetMap; chame por consultar_osm().
        """
        o = self._origem(camada, origem, nome)
        if isinstance(o, dict):
            return o
        origem, peso, fonte = o
        nao_oficial, dito = "; fonte não oficial, confirmar" if peso == 3 else "", {}
        if camada is None:
            lista = [(p, t, d) for p, t in self._linhas_fonte(None, None) for d in [self._do_osm(t)] if d]
        else:
            if destino not in CAMADAS:
                return dict(erro="Informe destino: " + ", ".join(CAMADAS))
            lista = [(p, t, (destino, {int(t["edgv"])} if str(t.get("edgv", "")).isdigit() else None)) for p, t in self._linhas_fonte(camada, {k: v for k, v in (("edgv", campo_tipo), ("name", campo_nome)) if v})]
        out, fora = [], 0.0
        por = collections.defaultdict(list)
        for p, t, d in lista:
            por[d[0]].append((p, t, d[1]))
        for dest, l in por.items():
            pista = "pista_pouso" in dest
            F = {k: v for k, v in self.outras.items() if v["camada"].rsplit("_", 1)[0] == dest.rsplit("_", 1)[0]}
            ix, faltas = C.Indice([(k, v["pts"]) for k, v in F.items() if not v["ponto"]]), []
            pontos = [v["pts"][0] for v in F.values() if v["ponto"]]
            iv = C.Indice([(f, v["pts"]) for f, v in self.vias.items()])
            for i, (p, t, tipos) in enumerate(l):
                L, votos = C.comprimento(p), collections.Counter()
                n = max(2, int(L // 5))
                am = [C.ponto_em(p, L * (k + .5) / n) for k in range(n)]
                if any(C.projeta(q, p)[0] < 100 for q in pontos):
                    continue
                livre = []
                for q, a in am:
                    x = [k for d, k, _, _, b in ix.perto(q, 35 if pista else 25) if C.dif_angulo(a, b) < 35]
                    votos.update(x[:1])
                    livre.append(self._dentro(q) and not x and not (dest == "infra_mobilidade_urbana_l" and iv.perto(q, 8)))
                k = 0
                while k < n:
                    j = k
                    while j < n and livre[j]:
                        j += 1
                    if (j - k) * L / n >= 15:
                        faltas.append((C.recorta(p, L * k / n, L * j / n), t, tipos))
                    k = max(j, k + 1)
                k = votos.most_common(1)[0][0] if votos else None
                if k and votos[k] > .5 * n and t.get("name") and dest != "infra_mobilidade_urbana_l":
                    dito[(k, "nome")] = t["name"]
                    if F[k]["at"].get("nome") != t["name"] and N.chave(F[k]["at"].get("nome")) != N.chave(t["name"]) and "nome" in F[k]["at"] and self._dentro(C.meio(F[k]["pts"])) \
                            and not any(y["vias"] == [k] and y.get("campo") == "nome" for y in out):
                        out.append(dict(cod="F06", grav="confirmar", tipo="p", geom=C.meio(F[k]["pts"]), vias=[k], campo="nome", desc=f"nome: {F[k]['at'].get('nome') or 'vazio'}; {fonte} diz {t['name']}{nao_oficial}"))
                if votos and tipos:
                    x = F[k]["at"].get("tipo")
                    if votos[k] > .5 * n:
                        dito[(k, "tipo")] = min(tipos)
                    if votos[k] > .5 * n and x not in tipos and not any(y["cod"] == "F06" and y["vias"] == [k] and y["campo"] == "tipo" for y in out) and self._dentro(C.meio(F[k]["pts"])):
                        out.append(dict(cod="F06", grav="confirmar", tipo="p", geom=C.meio(F[k]["pts"]), vias=[k], campo="tipo", desc=f"tipo: {x}; {fonte} diz {' ou '.join(map(str, sorted(tipos)))}{nao_oficial}"))
            liga = lambda a, b: a[2] == b[2] and any(math.dist(x, y) < 25 for x in (a[0][0], a[0][-1]) for y in (b[0][0], b[0][-1]))
            for g in C._junta(faltas, liga):
                nome = chama(dict(camada=dest, at=dict(tipo=min(g[0][2]) if g[0][2] else None)))
                chave = minimo_mm(dict(camada=dest, at=dict(tipo=min(g[0][2]) if g[0][2] else None)))
                minimo = self.minimo(chave) if chave else 25.0
                tot = sum(C.comprimento(x[0]) for x in g)
                toca = any(self._borda(q) < 5 or ix.perto(q, 25) for x in g for q in (x[0][0], x[0][-1]))
                if tot < minimo and not toca:
                    fora += tot
                    continue
                for p, t, tipos in g:
                    enterrado = dest == "infra_trecho_duto_l" and (t.get("location") == "underground" or t.get("layer", "0").startswith("-"))
                    out.append(dict(cod="F05", grav="confirmar", tipo="l", geom=p, vias=[], desc=(f"Falta {nome}" + (f" (tipo {' ou '.join(map(str, sorted(tipos)))})" if tipos else "") +
                                    f": {t.get('name') or 'sem nome na fonte'}, cerca de {C.comprimento(p):.0f} m em {fonte}" + ("; subterrâneo, conferir pela faixa ou por outra fonte" if enterrado else ""))[:230]))
        self._entra_fonte(out, ("F05", "F06"), fonte, peso, dito, so)
        self._guardar("comparar_transportes", fonte=fonte, origem=origem, linhas=len(lista), apontamentos=len(out))
        return dict(fonte=fonte, origem=origem, linhas_da_fonte={k: len(v) for k, v in por.items()}, apontamentos=dict(collections.Counter(x["cod"] for x in self.est["ap"] if x.get("fonte") == fonte and x["sit"] == "triar" and x["cod"] in ("F05", "F06"))), menor_que_o_minimo_m=round(fora))
