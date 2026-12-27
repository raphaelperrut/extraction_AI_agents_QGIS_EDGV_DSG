# -*- coding: utf-8 -*-
"""Viaduto, túnel e ponte de ferrovia: o que a fonte traz, onde a linha cruza rua, rodovia e água, e a vista das duas pontas da obra."""
import collections
import math

import numpy as np
from qgis.PyQt.QtCore import QPointF, QRectF, Qt
from qgis.PyQt.QtGui import QColor, QFont, QImage, QPainter, QPen

TUNEL, SOB_VIA, PONTES, VIADUTO = 101, 102, (201, 202, 203, 204, 205), (301, 302)
OBRAS = (TUNEL, SOB_VIA) + PONTES + VIADUTO
NAO_E_VIA = {"proposed", "construction", "abandoned", "razed", "platform", "corridor", "elevator", "bus_stop", "rest_area", "services"}
RIO = {"river", "canal"}
CLASSES = dict(motorway="rodovia", trunk="rodovia", primary="rodovia ou avenida", secondary="rodovia ou avenida", tertiary="via coletora", unclassified="via", residential="rua",
               living_street="rua", service="via de serviço", track="estrada de terra", path="trilha", footway="caminho de pedestre", steps="escada", cycleway="ciclovia",
               river="rio", canal="canal", stream="córrego", drain="vala", ditch="vala")


def classe(t):
    v = str(t.get("highway") or t.get("waterway") or "água").replace("_link", "")
    return CLASSES.get(v, v)


def nome_tipo(v):
    return {101: "túnel", 102: "passagem sob via", 201: "ponte móvel", 202: "ponte pênsil", 203: "ponte", 204: "ponte estaiada", 205: "ponte flutuante",
            301: "passagem elevada", 302: "viaduto"}.get(v, str(v))


def sim(t, k):
    return t.get(k) not in (None, "no")


def papel(t):
    """via, rio, corrego, agua ou None, para uma linha do entorno que não é ferrovia."""
    if t.get("highway") and t["highway"] not in NAO_E_VIA and t.get("area") != "yes":
        return "via"
    if t.get("waterway") in RIO or t.get("natural") == "water" and t.get("water") in (None, "river", "lake", "reservoir", "canal"):
        return "rio"
    if t.get("waterway") in ("stream", "drain", "ditch"):
        return "corrego"
    return None


def entorno(elementos, e_ferrovia, folga=0.0006):
    """Fica só com as vias e águas a menos de ~60 m de alguma ferrovia. e_ferrovia(tags) -> bool."""
    nos = {e["id"]: e for e in elementos if e["type"] == "node"}
    cel = set()

    def pontos(w):
        p = [(nos[n]["lon"], nos[n]["lat"]) for n in w.get("nodes", []) if n in nos]
        for a, b in zip(p, p[1:]):
            k = max(1, math.ceil(max(abs(a[0] - b[0]), abs(a[1] - b[1])) / folga))
            for i in range(k + 1):
                yield round((a[0] + (b[0] - a[0]) * i / k) / folga), round((a[1] + (b[1] - a[1]) * i / k) / folga)
    vias = [e for e in elementos if e["type"] == "way"]
    for w in vias:
        if e_ferrovia(w.get("tags", {})):
            cel |= {(x + i, y + j) for x, y in pontos(w) for i in (-1, 0, 1) for j in (-1, 0, 1)}
    ficam = [w for w in vias if papel(w.get("tags", {})) and any(q in cel for q in pontos(w))]
    usados = {n for w in ficam for n in w["nodes"]}
    return dict(elements=[nos[n] for n in usados if n in nos] + ficam)


def camadas_do_entorno(lista, tr, crs, caixa):
    """[(pontos, tags, [])] das vias e águas de camadas do projeto. lista: [dict(id, tipo)]; caixa: QgsRectangle em crs."""
    from qgis.core import QgsFeatureRequest, QgsGeometry, QgsProject, QgsWkbTypes
    out = []
    for x in lista:
        c = QgsProject.instance().mapLayer(x["id"])
        if c is None:
            continue
        t, nomes, area = tr(c.crs(), crs), c.fields().names(), c.geometryType() == QgsWkbTypes.GeometryType.PolygonGeometry
        for f in c.getFeatures(QgsFeatureRequest().setFilterRect(tr(crs, c.crs()).transformBoundingBox(caixa))):
            g = QgsGeometry(f.geometry())
            g.transform(t)
            if area:
                g = g.convertToType(QgsWkbTypes.GeometryType.LineGeometry, True)
            nome = f["nome"] if "nome" in nomes and f["nome"] else None
            tags = dict(highway="unclassified") if x["tipo"] == "via" else {"natural": "water"} if area else dict(waterway="stream")
            if nome:
                tags["name"] = str(nome)
            for p in (g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]):
                if len(p) > 1:
                    out.append(([(q.x(), q.y()) for q in p], tags, []))
    return out


def _corta(a, b, c, d):
    det = (b[0] - a[0]) * (d[1] - c[1]) - (b[1] - a[1]) * (d[0] - c[0])
    if abs(det) < 1e-12:
        return None
    t = ((c[0] - a[0]) * (d[1] - c[1]) - (c[1] - a[1]) * (d[0] - c[0])) / det
    u = ((c[0] - a[0]) * (b[1] - a[1]) - (c[1] - a[1]) * (b[0] - a[0])) / det
    return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])) if 0 <= t <= 1 and 0 <= u <= 1 else None


def cruzamentos(linhas, vias, trilhos):
    """Onde a ferrovia cruza rua, rodovia ou água.

    linhas: {id: (pontos, tipo_elemento_viario)}; vias: [(pontos, tags, ids dos nós)]; trilhos: {id do nó: ponto} dos nós das
    ferrovias na fonte (nó em comum = passagem em nível). Devolve [dict(id, ponto, papel, relacao, nome, classe)].
    """
    out = []
    for p, t, ns in vias:
        pa = papel(t)
        comuns = [trilhos[n] for n in ns if n in trilhos]
        bx = min(q[0] for q in p), min(q[1] for q in p), max(q[0] for q in p), max(q[1] for q in p)
        for e, (l, ev) in linhas.items():
            if max(q[0] for q in l) < bx[0] or min(q[0] for q in l) > bx[2] or max(q[1] for q in l) < bx[1] or min(q[1] for q in l) > bx[3]:
                continue
            for a, b in zip(l, l[1:]):
                if max(a[0], b[0]) < bx[0] or min(a[0], b[0]) > bx[2] or max(a[1], b[1]) < bx[1] or min(a[1], b[1]) > bx[3]:
                    continue
                for c, d in zip(p, p[1:]):
                    q = _corta(a, b, c, d)
                    if not q:
                        continue
                    if ev in OBRAS:
                        r = "a ferrovia passa em " + nome_tipo(ev)
                    elif sim(t, "bridge"):
                        r = "a via passa por cima"
                    elif sim(t, "tunnel"):
                        r = "a via passa em túnel por baixo"
                    elif pa == "via" and any(math.dist(q, k) < 45 for k in comuns):
                        r = "passagem em nível"
                    else:
                        r = "sem obra"
                    out.append(dict(id=e, ponto=q, papel=pa, relacao=r, nome=t.get("name") or t.get("ref"), classe=classe(t)))
    # duas pistas, calçada e rua: um caso por lugar
    fim = []
    for x in out:
        if not any(y["id"] == x["id"] and y["relacao"] == x["relacao"] and (y["papel"] == "via") == (x["papel"] == "via") and math.dist(x["ponto"], y["ponto"]) < 25 for y in fim):
            fim.append(x)
    return fim


def sugere(ev, sob, por_cima, comprimento):
    """Tipo que combina com o que está embaixo ou em cima. sob e por_cima: papéis dos cruzamentos. None se o atual serve."""
    if ev in PONTES and "rio" not in sob and ("via" in sob or "corrego" not in sob):
        return VIADUTO[1], "não há rio embaixo na fonte: sobre rua, rodovia ou vale é viaduto (302)"
    if ev in VIADUTO and "rio" in sob and "via" not in sob:
        return 203, "a fonte traz rio embaixo: ponte (203)?"
    if ev == TUNEL and comprimento < 200 and por_cima:
        return SOB_VIA, "túnel curto que só passa por baixo de outra via: passagem sob via (102)?"
    return None


def _len(p):
    return sum(math.dist(a, b) for a, b in zip(p, p[1:]))


def estendido(pts, outras, margem):
    """A linha da obra com até margem metros da vizinha em cada ponta (ou em frente, se não há vizinha): (pontos, metros antes do início)."""
    def frente(q, ant):
        """Pontos além de q, saindo pela vizinha que segue mais reto."""
        rumo, melhor = math.atan2(q[1] - ant[1], q[0] - ant[0]), None
        for o in outras:
            for l in (o, o[::-1]):
                if len(l) > 1 and math.dist(l[0], q) < 0.1:
                    x = math.atan2(l[1][1] - l[0][1], l[1][0] - l[0][0]) - rumo
                    x = abs(math.atan2(math.sin(x), math.cos(x)))
                    if x < 0.6 and (melhor is None or x < melhor[0]):
                        melhor = (x, l)
        saida, falta, ult = [], margem, q
        for b in (melhor[1][1:] if melhor else []):
            d = math.dist(ult, b)
            if d >= falta:
                saida.append((ult[0] + (b[0] - ult[0]) * falta / d, ult[1] + (b[1] - ult[1]) * falta / d))
                return saida
            saida.append(b)
            falta, ant, ult = falta - d, ult, b
        a = math.atan2(ult[1] - ant[1], ult[0] - ant[0])
        return saida + [(ult[0] + falta * math.cos(a), ult[1] + falta * math.sin(a))]
    antes, depois = frente(pts[0], pts[1]), frente(pts[-1], pts[-2])
    return antes[::-1] + list(pts) + depois, _len(antes[::-1] + [pts[0]])


def estica(desenha, ponto_em, pts, s0, s1, meia, ppm):
    """Imagem esticada ao longo da linha, de s0 a s1 metros; o eixo é o meio da faixa. desenha(x, y, lado, px) -> QImage."""
    n, H, L = max(2, int((s1 - s0) * ppm)), int(2 * meia * ppm), _len(pts)
    c = np.array([ponto_em(pts, s0 + (k + .5) / ppm)[0] for k in range(n)])
    d = np.gradient(np.array([ponto_em(pts, max(0, min(L, s0 + (k + .5) / ppm)))[0] for k in range(-20, n + 20)]), axis=0)
    nucleo = np.ones(17) / 17
    d = np.stack([np.convolve(d[:, j], nucleo, "same") for j in (0, 1)], 1)[20:-20]
    d /= np.maximum(np.hypot(*d.T), 1e-9)[:, None]
    t = (np.arange(H) + .5) / ppm - meia
    X = c[:, 0][None] + t[:, None] * d[:, 1][None]
    Y = c[:, 1][None] - t[:, None] * d[:, 0][None]
    cx, cy = (X.min() + X.max()) / 2, (Y.min() + Y.max()) / 2
    lado = max(X.max() - X.min(), Y.max() - Y.min()) + 4
    px = min(2400, int(lado * ppm))
    q = desenha(cx, cy, lado, px)
    a = np.frombuffer(q.constBits().asstring(q.sizeInBytes()), dtype=np.uint32).reshape(px, px)
    u = ((X - cx + lado / 2) * px / lado).astype(int).clip(0, px - 1)
    v = ((cy + lado / 2 - Y) * px / lado).astype(int).clip(0, px - 1)
    b = np.ascontiguousarray(a[v, u])
    return QImage(b.tobytes(), n, H, n * 4, QImage.Format.Format_RGB32).copy()


def realca(q, janela=48, alvo=105.0, maximo=5.0):
    """Clareia as partes na sombra (encosta, mata, vale), sem mexer no que já está claro."""
    q = q.convertToFormat(QImage.Format.Format_RGB32)
    w, h = q.width(), q.height()
    a = np.frombuffer(q.constBits().asstring(q.sizeInBytes()), dtype=np.uint8).reshape(h, w, 4)
    m = a[::4, ::4, :3].max(axis=2).astype(np.float32)
    r = max(1, janela // 4)
    for eixo in (0, 1):
        c = np.cumsum(np.pad(m, [(r + 1, r) if k == eixo else (0, 0) for k in (0, 1)], mode="edge"), axis=eixo)
        n = m.shape[eixo]
        m = (np.take(c, np.arange(n) + 2 * r + 1, axis=eixo) - np.take(c, np.arange(n), axis=eixo)) / (2 * r + 1)
    g = np.clip(alvo / np.maximum(m, 1), 1, maximo)
    g = np.repeat(np.repeat(g, 4, axis=0), 4, axis=1)[:h, :w, None]
    b = a.copy()
    b[:, :, :3] = np.clip(a[:, :, :3] * g, 0, 255).astype(np.uint8)
    return QImage(b.tobytes(), w, h, w * 4, QImage.Format.Format_RGB32).copy()


def folha(desenha, ponto_em, obras, arquivo, fora=60, dentro=60, meia=24, ppm=6):
    """Uma fileira por obra: à esquerda o início, à direita o fim. obras: [(id, título, pontos, linhas vizinhas)].

    A linha magenta é a ponta registrada. Os números são metros a partir dela: negativos fora da obra, positivos dentro.
    """
    W, H, topo, vao = int((fora + dentro) * ppm), int(2 * meia * ppm), 34, 8
    tot = QImage(2 * W + vao, (H + topo) * len(obras), QImage.Format.Format_RGB32)
    tot.fill(QColor("black"))
    P = QPainter(tot)
    for i, (e, titulo, pts, viz) in enumerate(obras):
        y0, L = i * (H + topo), _len(pts)
        ext, s0 = estendido(pts, viz, fora)
        P.setFont(QFont("Arial", 10, QFont.Weight.Bold))
        P.setPen(QColor("#ffe600"))
        P.drawText(QPointF(4, y0 + 14), titulo)
        for lado, x0 in (("início", 0), ("fim", W + vao)):
            a = s0 - fora if lado == "início" else s0 + L - dentro
            P.save()
            P.setClipRect(QRectF(x0, y0 + 14, W, H + topo - 14))
            P.drawImage(QPointF(x0, y0 + topo), estica(desenha, ponto_em, ext, max(0, a), a + fora + dentro, meia, ppm))
            P.setPen(QPen(QColor("#ff20d0"), 2, Qt.PenStyle.DashLine))
            xm = x0 + (fora if lado == "início" else dentro) * ppm
            P.drawLine(int(xm), y0 + topo, int(xm), y0 + topo + H)
            P.setPen(QColor("white"))
            P.setFont(QFont("Arial", 8))
            for m in range(0, fora + dentro + 1, 10):
                r = m - fora if lado == "início" else dentro - m
                P.drawLine(int(x0 + m * ppm), y0 + topo - 5, int(x0 + m * ppm), y0 + topo)
                P.drawText(QRectF(x0 + m * ppm - 20, y0 + topo - 18, 40, 12), int(Qt.AlignmentFlag.AlignCenter), f"{r}" if r else lado)
                P.setPen(QColor("#ffe600"))
                P.drawPoint(QPointF(x0 + m * ppm, y0 + topo + H / 2))
                P.setPen(QColor("white"))
            P.restore()
    P.end()
    tot.save(arquivo)
    return arquivo


def soltas(linhas):
    """Pontas de obra que não encostam em trecho sem obra: [(id, ponto, 'nada' ou 'obra')]. É o que o passo 18 do workflow de interseção da DSG aponta."""
    no = collections.defaultdict(list)

    def k(q):
        return round(q[0], 1), round(q[1], 1)
    for e, (p, ev) in linhas.items():
        for q in (p[0], p[-1]):
            no[k(q)].append((e, q, ev))
    out = []
    for e, (p, ev) in linhas.items():
        if ev in OBRAS:
            for q in (p[0], p[-1]):
                viz = [o for i in (-1, 0, 1) for j in (-1, 0, 1) for o in no.get((round(k(q)[0] + i / 10, 1), round(k(q)[1] + j / 10, 1)), []) if o[0] != e and math.dist(o[1], q) < 0.1]
                if not any(o[2] not in OBRAS for o in viz):
                    out.append((e, q, "obra" if viz else "nada"))
    return out
