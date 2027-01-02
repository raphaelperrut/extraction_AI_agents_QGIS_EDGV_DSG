# -*- coding: utf-8 -*-
"""Checagens do desenho da malha: linha tortuosa, grupo isolado, contorno de talhão, rotatória, linha repetida ao lado e avenida com córrego no meio. Só leem."""
import collections
import math

import numpy as np

from .checagens import Indice, Malha, _junta, _obra, comprimento, dif_angulo, meio, ponto_em, projeta, recorta


def _ap(cod, tipo, geom, vias, desc):
    return dict(cod=cod, grav="confirmar", tipo=tipo, geom=geom, vias=list(vias), desc=desc)


def _simples(p, tol):
    """Douglas-Peucker sem recursão."""
    fica, fila = {0, len(p) - 1}, [(0, len(p) - 1)]
    while fila:
        a, b = fila.pop()
        if b - a < 2:
            continue
        d, k = max((projeta(p[i], [p[a], p[b]])[0] if p[a] != p[b] else math.dist(p[a], p[i]), i) for i in range(a + 1, b))
        if d > tol:
            fica.add(k)
            fila += [(a, k), (k, b)]
    return [p[i] for i in sorted(fica)]


def tortuosas(vias, par, dentro, passo=25.0):
    """Linha que serpenteia: vira para um lado e logo para o outro, muitas vezes. Estrada de verdade faz curva longa."""
    out, x = [], par["tortuosa"]
    for f, v in vias.items():
        L = comprimento(v["pts"])
        if L < 250 or _obra(v):
            continue
        n = int(L // passo)
        q = _simples([ponto_em(v["pts"], L * k / n)[0] for k in range(n + 1)], x["desvio_m"])
        g, pos = [], 0.0
        for a, b, c in zip(q, q[1:], q[2:]):
            pos += math.dist(a, b)
            t = math.atan2(c[1] - b[1], c[0] - b[0]) - math.atan2(b[1] - a[1], b[0] - a[0])
            g.append((pos, math.degrees(math.atan2(math.sin(t), math.cos(t)))))
        vai = [(p2, abs(a) + abs(b)) for (p1, a), (p2, b) in zip(g, g[1:]) if a * b < 0 and min(abs(a), abs(b)) >= x["graus"] and p2 - p1 <= 160]
        # o trecho pior: viradas alternadas por quilômetro numa janela de 600 m
        melhor = (0, 0)
        for s in [p for p, _ in vai]:
            k = sum(s <= p <= s + 600 for p, _ in vai)
            melhor = max(melhor, (k, -s))
        if melhor[0] >= x["viradas"]:
            a = max(0.0, -melhor[1] - 120)
            b = min(L, -melhor[1] + 600)
            if dentro(ponto_em(v["pts"], (a + b) / 2)[0]):
                out.append(_ap("G08", "l", recorta(v["pts"], a, b), [f], f"Linha tortuosa: {melhor[0]} viradas alternadas em {b - a:.0f} m. Conferir se a via é mesmo assim"))
    return out


def isolados(vias, par, escala, dentro, borda):
    """Grupo de vias sem ligação com o resto nem com a moldura, com qualquer extensão a partir do mínimo."""
    M, vistos, grupos = Malha(vias), set(), []
    for f0 in vias:
        if f0 in vistos:
            continue
        g, fila = [], [f0]
        vistos.add(f0)
        while fila:
            f = fila.pop()
            g.append(f)
            for lado in (0, 1):
                for h, _ in M.liga[M.de[(f, lado)]]:
                    if h not in vistos:
                        vistos.add(h)
                        fila.append(h)
        grupos.append(g)
    km = lambda g: sum(comprimento(vias[f]["pts"]) for f in g)
    grupos.sort(key=km, reverse=True)
    ix, out, minimo = Indice([(f, v["pts"]) for f, v in vias.items()]), [], par["ponta_solta_min_mm"]["valor"] * escala / 1000
    for g in grupos[1:]:
        eu = set(g)
        pts = [p for f in g for p in vias[f]["pts"]]
        if km(g) < minimo or any(borda(p) <= 25 or not dentro(p) for p in pts):
            continue
        m = None
        for raio in (60, 300, 1000):
            l = [(d, p) for p in pts for d, *_ in ix.perto(p, raio, eu)[:1]]
            if l:
                m = min(l)
                break
        out.append(_ap("R12", "p", m[1] if m else meio(vias[g[0]]["pts"]), g[:20], f"Grupo isolado: {len(g)} {'via' if len(g) == 1 else 'vias'}, {km(g) / 1000:.1f} km, sem ligação com o resto" + (f"; a via mais perto está a {m[0]:.0f} m daqui" if m else "")))
    return out


def contornos(vias, dentro, minimo=250.0):
    """Caminho que sai de uma via e volta à mesma: contorno de talhão ou de mata, se não serve a casa nenhuma."""
    M, out, feitos = Malha(vias), [], set()
    cam = lambda f: vias[f]["at"].get("tipo") == 3 and not vias[f]["at"].get("nome") and not vias[f]["at"].get("sigla") and not _obra(vias[f])
    for f0 in vias:
        if f0 in feitos or not cam(f0):
            continue
        cad, pontas = [f0], []
        for lado in (0, 1):                                # anda enquanto só houver continuação
            n, f = M.de[(f0, lado)], f0
            while len(M.liga[n]) == 2:
                h = next((x for x, _ in M.liga[n] if x != f), None)
                if h is None or h in cad or not cam(h):
                    break
                cad.append(h)
                f, n = h, M.outro(h, n)
            pontas.append(n)
        feitos |= set(cad)
        L = sum(comprimento(vias[f]["pts"]) for f in cad)
        if L < minimo or min(len(M.liga[n]) for n in pontas) < 2 or not dentro(meio(vias[f0]["pts"])):
            continue
        a, b = pontas
        volta = a == b
        for h, lado in M.liga[a] if not volta else ():     # segue em frente pela via de onde saiu, até a outra ponta
            if h in cad:
                continue
            n, f, l, s = M.outro(h, a), h, 1 - lado, comprimento(vias[h]["pts"])
            while n != b and s < 3 * L:
                h2 = M.segue(f, l)
                if h2 is None or h2 in cad:
                    break
                l = 0 if M.de[(h2, 1)] == n else 1
                l, n, f = 1 - l if M.de[(h2, l)] == n else l, M.outro(h2, n), h2
                s += comprimento(vias[h2]["pts"])
            volta = volta or n == b
        if volta:
            maior = max(cad, key=lambda f: comprimento(vias[f]["pts"]))
            out.append(_ap("R13", "l", vias[maior]["pts"], cad, f"Caminho de {L:.0f} m que sai de uma via e volta à mesma: contorno de talhão ou de mata? Se não chega a casa, não é via"))
    return out


def _faces(vias):
    from qgis.core import QgsGeometry, QgsPointXY
    g = {f: QgsGeometry.fromPolylineXY([QgsPointXY(*p) for p in v["pts"]]) for f, v in vias.items()}
    ix = Indice([(f, v["pts"]) for f, v in vias.items()])
    for q in QgsGeometry.polygonize([QgsGeometry.unaryUnion(list(g.values()))]).asGeometryCollection() if g else []:
        yield q, lambda q=q: _beira(q, ix)


def _beira(q, ix):
    a = [(p.x(), p.y()) for p in q.asPolygon()[0]]
    return sorted({f for u, w in zip(a, a[1:]) for d, f, *_ in ix.perto(((u[0] + w[0]) / 2, (u[1] + w[1]) / 2), 1)})


def faces(vias, par, dentro):
    """Rotatória pequena desenhada como anel e duas linhas quase juntas para a mesma via."""
    out, rot, fina = [], par["rotatoria_m"]["valor"], par["fina_m"]["valor"]
    for q, beira in _faces(vias):
        A, P = q.area(), q.length()
        c = q.centroid().asPoint()
        c = (c.x(), c.y())
        if not dentro(c):
            continue
        d, larg = 2 * math.sqrt(A / math.pi), 2 * A / P
        if 25 <= d < rot and 4 * math.pi * A / P ** 2 >= .85 and len(q.asPolygon()[0]) >= 7:
            out.append(_ap("R14", "p", c, beira(), f"Rotatória de {d:.0f} m desenhada como anel: abaixo de {rot:.0f} m, cruzamento simples"))
        elif larg < fina and P >= 120:
            l = beira()
            nomes = {vias[f]["at"].get("nome") for f in l} - {None, ""}
            if len(l) < 2 or any(_obra(vias[f]) for f in l) or len(nomes) > 1 and larg >= 8:
                continue
            f = max(l, key=lambda f: comprimento(vias[f]["pts"]))
            out.append(_ap("R15", "l", vias[f]["pts"] if comprimento(vias[f]["pts"]) < P else [(p.x(), p.y()) for p in q.asPolygon()[0]], l, f"Duas linhas a cerca de {larg:.0f} m uma da outra: se é a mesma via, uma só"))
    return out


def corregos(vias, le, par, dentro):
    """Avenida desenhada com uma linha só e com faixa escura ou verde contínua ao lado dela, entre duas pistas.

    le(x, y) -> (brilho do vermelho de 0 a 1, verdor), para vetores de pontos. Rua comum também é faixa escura entre telhados claros; por isso
    conta junto a faixa do meio ser mais verde que as beiras.
    """
    ruas = collections.defaultdict(list)
    for f, v in vias.items():
        if v["at"].get("tipo") in (2, 5) and not _obra(v) and str(v["at"].get("nome") or "").startswith("Avenida"):
            ruas[v["at"]["nome"]].append(f)
    ks, out, ix, x = np.arange(-60, 61, 4.0), [], Indice([(f, v["pts"]) for f, v in vias.items()]), par["corrego"]
    for nome, l in ruas.items():
        ruins = []
        for f in l:
            p = vias[f]["pts"]
            L = comprimento(p)
            n = int(L // 12)
            if n < 3 or not dentro(meio(p)):
                continue
            am = [ponto_em(p, L * (k + .5) / n) for k in range(n)]
            z, w = le(np.array([[q[0] - math.sin(a) * k for k in ks] for q, a in am]), np.array([[q[1] + math.cos(a) * k for k in ks] for q, a in am]))
            z, w = np.minimum(np.median(z, 0), np.median(z) * 1.12), np.median(w, 0)   # telhado claro não pode valer mais que asfalto
            nota = 0
            for larg in range(4, 16):                      # faixa de 16 a 60 m, com o centro a até 20 m da linha
                for i in range(2, len(ks) - larg - 2):
                    if abs(ks[i:i + larg].mean()) <= 20:
                        e, d = z[i - 2:i], z[i + larg:i + larg + 2]
                        nota = max(nota, min((min(e.max(), d.max()) - z[i:i + larg].mean()) / x["contraste"], 1) + min((w[i + 1:i + larg - 1].mean() - max(w[i - 2:i].min(), w[i + larg:i + larg + 2].min())) / x["verdor"], 1))
            # outra linha do mesmo nome ao lado: já está com uma linha em cada pista
            # (de lado mesmo: o trecho seguinte da própria avenida, à frente, não conta)
            lado = lambda q, a, r: abs((r[0] - q[0]) * math.cos(a) + (r[1] - q[1]) * math.sin(a)) < 6
            dupla = sum(any(g in l and g != f and dif_angulo(a, a2) < 25 and d > 12 and lado(q, a, r) for d, g, _, r, a2 in ix.perto(q, 130)) for q, a in am) >= .5 * n
            if nota >= x["valor"] and not dupla:
                ruins.append(f)
        # só conta quando a faixa segue por vários quarteirões; um cruzamento ou uma ponte no meio não interrompe
        for g in _junta(ruins, lambda a, b: min(math.dist(p, q) for p in (vias[a]["pts"][0], vias[a]["pts"][-1]) for q in (vias[b]["pts"][0], vias[b]["pts"][-1])) <= 150):
            T = sum(comprimento(vias[f]["pts"]) for f in g)
            if T >= par["corrego"]["extensao_m"]:
                m = max(g, key=lambda f: comprimento(vias[f]["pts"]))
                out.append(_ap("R16", "l", vias[m]["pts"], g, f"{nome}: uma linha só por {T:.0f} m, com faixa escura no meio. Se é córrego entre as pistas, uma linha em cada pista"))
    return out
