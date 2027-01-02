# -*- coding: utf-8 -*-
"""Traçado por caminho de menor custo entre os pontos que o modelo marcou. Só numpy: nada a instalar e nada de aprendizado de máquina.

Tudo aqui é em pixels do quadro de traçado, na ordem (coluna, linha), com centro do pixel em número inteiro.
"""
import collections
import math

import numpy as np

from .rede import comprimento, projeta, simplifica


def _gauss(sigma, n):
    """Resposta em frequência de um filtro gaussiano, para uma dimensão de n amostras."""
    return np.exp(-2 * (np.pi * np.fft.fftfreq(n) * sigma) ** 2)


def _suave(v, sigma):
    """Filtro gaussiano ao longo do primeiro eixo, repetindo a ponta."""
    r = max(1, int(4 * sigma + .5))
    k = np.exp(-.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    v = np.asarray(v, float)
    p = np.pad(v, [(r, r)] + [(0, 0)] * (v.ndim - 1), mode="edge")
    return np.stack([np.convolve(c, k, "valid") for c in p.reshape(len(p), -1).T], 1).reshape(v.shape)


def _le(f, lin, col):
    """Valor de f em posição fracionária (bilinear), com a borda repetida."""
    H, W = f.shape
    lin, col = np.clip(lin, 0, H - 1), np.clip(col, 0, W - 1)
    a, b = np.minimum(lin.astype(int), H - 2), np.minimum(col.astype(int), W - 2)
    u, v = lin - a, col - b
    return f[a, b] * (1 - u) * (1 - v) + f[a + 1, b] * u * (1 - v) + f[a, b + 1] * (1 - u) * v + f[a + 1, b + 1] * u * v


def respostas(a, val, pix, larguras=(10, 18, 28), compr=120, nang=24):
    """Quanto cada pixel parece faixa estreita: diferença para o lado MAIS parecido, porque beira de talhão tem dois lados diferentes.

    a: (3, linhas, colunas). Devolve {"claro", "escuro", None, "brilho"}: terra, asfalto, qualquer uma e a do brilho, que centra a linha.
    """
    M = 48                                                 # folga, para a volta da transformada não trazer um lado para o outro
    H, W = val.shape[0] + 2 * M, val.shape[1] + 2 * M
    fy, fx = np.fft.fftfreq(H)[:, None], np.fft.fftfreq(W)[None]
    G = lambda s: _gauss(s, H)[:, None] * _gauss(s, W)[None]
    F, I = np.fft.fft2, lambda z: np.fft.ifft2(z).real
    lados = sorted({max(2, round(x / pix)) for x in larguras})
    n = max(5, int(compr / pix) | 1)
    s = np.linspace(-(n // 2), n // 2, 3 * n)
    canais = [a.mean(0)] + ([a[0] - a[2]] if np.abs(a[0] - a[2]).max() > 0 else [])
    out = {k: np.zeros((H, W), np.float32) for k in ("claro", "escuro", "brilho")}
    for i, c in enumerate(canais):
        c = np.pad(np.where(val, c, np.median(c[val])), M, mode="edge")
        d = c - I(F(c) * G(60 / pix))
        c = F(c / (np.sqrt(np.maximum(I(F(d * d) * G(120 / pix)), 0)) + 2))   # contraste local
        for k in range(nang):
            t = math.pi * k / nang
            ux, uy = math.cos(t), math.sin(t)
            m = np.zeros((H, W))
            np.add.at(m, (np.round(s * uy).astype(int), np.round(s * ux).astype(int)), 1 / len(s))
            linha = c * F(m).real
            for j, lado in enumerate(lados):               # larguras de caminho, estrada e faixa larga
                r = I(linha * (G(lado / 3) if j else 1)).astype(np.float32)
                dy, dx = round(lado * ux), round(-lado * uy)
                l1, l2 = r - np.roll(r, (dy, dx), (0, 1)), r - np.roll(r, (-dy, -dx), (0, 1))
                claro, escuro = np.minimum(l1, l2), np.minimum(-l1, -l2)
                np.maximum(out["claro"], claro, out=out["claro"])
                np.maximum(out["escuro"], escuro, out=out["escuro"])
                if i == 0:
                    np.maximum(out["brilho"], np.maximum(claro, escuro), out=out["brilho"])
    corta = lambda z: np.where(val, z[M:-M, M:-M], 0)
    out = {k: corta(z) for k, z in out.items()}
    out[None] = np.maximum(out["claro"], out["escuro"])
    if len(canais) > 1:                                    # copa de árvore também é faixa escura, mas é verde
        v = a[1] / (a.sum(0) + 1)
        p50, p90 = np.percentile(v[val], (50, 90))
        verde = np.exp(-1.5 * np.clip((v - p50) / max(p90 - p50, .005), 0, 3))
        for k in ("escuro", None, "brilho"):
            out[k] = out[k] * verde
    return out


def custo(f):
    esc = max(float(np.percentile(f, 97)), 1e-6)
    return 1 / (0.08 + np.clip(f / esc, 0, 1) ** 1.5), esc


def _menor(C, p, voltas=60):
    """Custo acumulado de p até cada pixel (8 vizinhos): varre para baixo e para cima até nada mais mudar."""
    H, W = C.shape
    D = np.full((H, W), np.inf)
    D[p] = 0
    lado = [np.concatenate([[0], np.cumsum((c[1:] + c[:-1]) / 2)]) for c in C]
    q2 = math.sqrt(2) / 2

    def na_linha(i, d):
        s = lado[i]
        e = np.minimum.accumulate(d - s) + s
        return np.minimum(e, (np.minimum.accumulate((d + s)[::-1])[::-1]) - s)
    D[p[0]] = na_linha(p[0], D[p[0]])
    reto = (C[1:] + C[:-1]) / 2
    desce, sobe = (C[1:, 1:] + C[:-1, :-1]) * q2, (C[1:, :-1] + C[:-1, 1:]) * q2   # diagonais de i para i + 1
    for _ in range(voltas):
        antes = D.copy()
        for i in range(1, H):
            d, a = D[i].copy(), D[i - 1]
            np.minimum(d, a + reto[i - 1], out=d)
            np.minimum(d[1:], a[:-1] + desce[i - 1], out=d[1:])
            np.minimum(d[:-1], a[1:] + sobe[i - 1], out=d[:-1])
            D[i] = na_linha(i, d)
        for i in range(H - 2, -1, -1):
            d, a = D[i].copy(), D[i + 1]
            np.minimum(d, a + reto[i], out=d)
            np.minimum(d[:-1], a[1:] + desce[i], out=d[:-1])
            np.minimum(d[1:], a[:-1] + sobe[i], out=d[1:])
            D[i] = na_linha(i, d)
        if np.array_equal(antes, D) or np.nanmax(np.where(np.isfinite(antes), antes - D, np.inf)) < 1e-9:
            break
    return D


def _volta(D, C, p, q):
    """O caminho de q até p, descendo no custo acumulado."""
    out, (i, j), (H, W) = [q], q, C.shape
    while (i, j) != p and len(out) < H * W:
        m = min(((D[a, b] + (C[i, j] + C[a, b]) / 2 * math.hypot(a - i, b - j), a, b) for a in range(max(0, i - 1), min(H, i + 2))
                 for b in range(max(0, j - 1), min(W, j + 2)) if (a, b) != (i, j)))
        i, j = m[1:]
        out.append((i, j))
    return out[::-1]


def caminho(C, p, q, R, traz=True):
    """(caminho de p a q, custo por pixel). Só numa janela em volta dos dois, para não dar a volta no mapa."""
    m, (H, W) = R * 6 + int(.25 * math.dist(p, q)), C.shape
    r0, r1 = max(0, min(p[0], q[0]) - m), min(H, max(p[0], q[0]) + m + 1)
    c0, c1 = max(0, min(p[1], q[1]) - m), min(W, max(p[1], q[1]) + m + 1)
    yy, xx = np.mgrid[r0:r1, c0:c1]
    dy, dx = q[0] - p[0], q[1] - p[1]
    u = np.clip(((yy - p[0]) * dy + (xx - p[1]) * dx) / max(dy * dy + dx * dx, 1), 0, 1)
    # longe da reta entre os pontos custa mais: senão a linha foge para a fila de árvores ao lado
    K = C[r0:r1, c0:c1] * (1 + (np.hypot(yy - p[0] - u * dy, xx - p[1] - u * dx) / 20) ** 2)
    a, b = (p[0] - r0, p[1] - c0), (q[0] - r0, q[1] - c0)
    D = _menor(K, a)
    return [(i + r0, j + c0) for i, j in _volta(D, K, a, b)] if traz else None, float(D[b]) / max(math.dist(p, q), 1)


def _ganho(g, A, B):
    """Apoio de cada segmento A[i]-B[j] na imagem, vezes o comprimento, menos o que fica sem apoio. Pontos (coluna, linha)."""
    L = np.hypot(A[:, None, 0] - B[None, :, 0], A[:, None, 1] - B[None, :, 1])
    n = max(4, int(np.median(L) / 1.5))
    t = ((np.arange(n) + .5) / n).astype(np.float32)
    x = A[:, None, 0, None] * (1 - t) + B[None, :, 0, None] * t
    y = A[:, None, 1, None] * (1 - t) + B[None, :, 1, None] * t
    return (np.sqrt(np.clip(_le(g, y, x), 0, 1.2)).mean(2) - 1.25) * L


def _vertices(g, pix, P, cand, raio=52, passo=9.0):
    """Cada vértice escolhe o lugar num disco em volta do ponto dado, que é só guia: vale o conjunto de retas com mais via por baixo.

    cand: {índice: lugares permitidos}, para os nós que já pertencem a outra via.
    """
    k = np.arange(-raio, raio + .1, passo) / pix
    X, Y = np.meshgrid(k, k)
    m = np.hypot(X, Y) * pix <= raio + 1
    D, V, pen = np.column_stack([X[m], Y[m]]), [], []
    for i, p in enumerate(P):
        V.append(np.asarray(cand[i], float) if i in cand else np.asarray(p) + D)
        pen.append((np.hypot(*(V[-1] - p).T) * pix / raio) ** 2 * (25 / pix) * (1.2 if i in (0, len(P) - 1) else .35))
    G, de = -pen[0], []
    for k in range(1, len(V)):
        S = G[:, None] + _ganho(g, V[k - 1], V[k]) - pen[k][None]
        de.append(S.argmax(0))
        G = S.max(0)
    o = [int(G.argmax())]
    for z in de[::-1]:
        o.append(int(z[o[-1]]))
    return [tuple(V[k][i]) for k, i in enumerate(o[::-1])]


def _sem_dobra(g, pix, P, fixos, compr=45, alcance=14, passo=2.0, rigidez=2.2):
    """Vértices a cada 45 m que só andam para o lado e pagam para dobrar: a linha acompanha a curva de verdade e não o ruído. A quina tem preço limitado."""
    Q, fx = [], []
    for i, (a, b) in enumerate(zip(P, P[1:])):
        n = max(1, round(math.dist(a, b) * pix / compr))
        for k in range(n):
            Q.append(np.add(a, np.subtract(b, a) * k / n))
            fx.append(k == 0 and i in fixos)
    Q.append(np.asarray(P[-1], float))
    fx.append(len(P) - 1 in fixos)
    Q, N = np.array(Q), len(Q)
    if N < 3:
        return [tuple(q) for q in Q]
    t = np.gradient(Q, axis=0)
    t /= np.hypot(*t.T)[:, None] + 1e-9
    n, k = np.column_stack([-t[:, 1], t[:, 0]]), np.arange(-alcance, alcance + .1, passo) / pix
    V = [Q[i][None] + (np.zeros(1) if fx[i] else k)[:, None] * n[i] for i in range(N)]
    S, de = _ganho(g, V[0], V[1]), []
    for i in range(2, N):
        u, w = V[i - 1][None] - V[i - 2][:, None], V[i][None] - V[i - 1][:, None]
        d = np.abs((np.arctan2(w[..., 1], w[..., 0])[None] - np.arctan2(u[..., 1], u[..., 0])[:, :, None] + np.pi) % (2 * np.pi) - np.pi)
        W = S[:, :, None] + _ganho(g, V[i - 1], V[i])[None] - rigidez * compr / pix * .35 * np.minimum(d / .35, 1.6)
        de.append(W.argmax(0))
        S = W.max(0)
    a, b = np.unravel_index(S.argmax(), S.shape)
    o = [int(b), int(a)]
    for z in de[::-1]:
        o.append(int(z[o[-1], o[-2]]))
    return [tuple(V[i][j]) for i, j in enumerate(o[::-1])]


def _densa(P, maior):
    o = [tuple(P[0])]
    for a, b in zip(P, P[1:]):
        n = max(1, math.ceil(math.dist(a, b) / maior))
        o += [tuple(np.add(a, np.subtract(b, a) * k / n)) for k in range(1, n + 1)]
    return o


def endireitar(campos, pix, linhas, presos=()):
    """Tira das linhas o zigue-zague do caminho por pixels e dos pontos do modelo, que são só guia.

    linhas: [(linha, índices dos nós que ela divide com outra)], da mais importante para a menos. O nó dividido fica num lugar só: a segunda
    linha o escolhe em cima da primeira. presos: nós que não se mexem.
    """
    esc = lambda f: np.clip(f / max(float(np.percentile(f, 97)), 1e-6), 0, 1.3)
    g = (.5 * esc(campos[None]) + .5 * esc(campos["brilho"])).astype(np.float32)
    lugar, dono, saida = {tuple(p): tuple(p) for p in presos}, {}, []
    for l, nos in linhas:
        nos = sorted(set(nos) | {0, len(l) - 1})
        pts, de = [tuple(l[0])], {0: tuple(l[0])}
        for a, b in zip(nos, nos[1:]):
            pts += _densa(simplifica(l[a:b + 1], 22 / pix), 320 / pix)[1:]
            de[len(pts) - 1] = tuple(l[b])
        cand, novos = {}, set()
        for k, h in de.items():
            if h in lugar:
                cand[k] = [lugar[h]]
            elif h in dono:
                z = np.array(_densa(dono[h], 6.5 / pix))
                z = z[np.hypot(*(z - h).T) * pix < 80]
                if len(z):
                    cand[k] = z
                    novos.add(k)
        P = _vertices(g, pix, pts, cand)
        F = _sem_dobra(g, pix, P, set(cand))
        for k, h in de.items():
            if k in novos:
                lugar[h] = P[k]
            elif h not in lugar and h not in dono:
                dono[h] = F
        saida.append([(float(x), float(y)) for x, y in F])
    return saida


def perto_de(linhas, forma, raio):
    """Distância, em pixels, até a linha mais próxima; além do raio, infinito."""
    H, W = forma
    m, out = np.zeros(forma, bool), np.full(forma, np.inf)
    for l in linhas:
        for (x0, y0), (x1, y1) in zip(l, l[1:]):
            k = np.linspace(0, 1, int(max(abs(x1 - x0), abs(y1 - y0)) * 2) + 2)
            x, y = np.round(x0 + (x1 - x0) * k).astype(int), np.round(y0 + (y1 - y0) * k).astype(int)
            ok = (x >= 0) & (x < W) & (y >= 0) & (y < H)
            m[y[ok], x[ok]] = True
    if not m.any():
        return out
    g = np.pad(m, raio)
    for dy in range(-raio, raio + 1):
        for dx in range(-raio, raio + 1):
            d = math.hypot(dy, dx)
            if d <= raio:
                z = g[raio + dy:raio + dy + H, raio + dx:raio + dx + W]
                out[z] = np.minimum(out[z], d)
    return out


def tracar(campos, pix, vias, gps=(), presos=(), puxar=25, prontas=()):
    """Liga os pontos de cada via pela imagem. Os pontos dizem por onde a via passa; o lugar exato dos vértices sai da imagem.

    campos: de respostas(). pix: metros por pixel. vias: [{"tom", "pontos": [[x, y], ...]}]. gps: trajetos do IBGE, que desempatam a favor da
    faixa por onde alguém passou. presos: pontos que valem como estão (onde a via do bloco vizinho termina).
    prontas: linhas que já estão na rede; a ponta que chega perto vai até elas.
    Devolve [(índice da via, linha, custo/controle, trechos a conferir)].
    """
    fl, (H, W) = campos["brilho"], campos["brilho"].shape
    R, prontos, saida, meus = max(1, round(puxar / pix)), {}, [], []
    bonus = 1 - .6 * np.exp(-(perto_de(gps, (H, W), round(25 / pix) + 1) * pix / 10) ** 2) if len(gps) else 1.0
    nos = [(min(max(round(y), 0), H - 1), min(max(round(x), 0), W - 1)) for x, y in presos]

    def prende(p, f, esc):
        c, r = min(max(round(p[0]), 0), W - 1), min(max(round(p[1]), 0), H - 1)
        perto = min(nos, key=lambda q: math.dist(q, (r, c)), default=None)
        if perto and math.dist(perto, (r, c)) <= R:        # nó já usado por outra via: o mesmo ponto
            return perto
        S = max(1, round(R / 2))                           # puxa pouco: quem marcou viu a via
        jr, jc = slice(max(0, r - S), min(H, r + S + 1)), slice(max(0, c - S), min(W, c + S + 1))
        if r in (0, H - 1):
            jr = slice(r, r + 1)
        if c in (0, W - 1):
            jc = slice(c, c + 1)
        yy, xx = np.mgrid[jr, jc]
        k = np.argmax(f[jr, jc] - .05 * esc * np.hypot(yy - r, xx - c))
        nos.append((int(yy.flat[k]), int(xx.flat[k])))
        return nos[-1]
    for i, v in enumerate(vias):
        tom = v.get("tom") if v.get("tom") in ("claro", "escuro") else None
        if tom not in prontos:
            c, esc = custo(campos[tom])
            prontos[tom] = campos[tom], c * bonus, esc
        f, C, esc = prontos[tom]
        P, cam, fracos, apoio = [prende(p, f, esc) for p in v["pontos"]], [], [], []
        pos = {P[0]: 0}
        for p, q in zip(P, P[1:]):
            if p == q:
                continue
            c, cm = caminho(C, p, q, R)
            # todo caminho ótimo acha algum apoio. Só vale o que sai bem mais barato que o mesmo par de pontos posto 150 a 250 m ao lado
            dy, dx, ctl = q[0] - p[0], q[1] - p[1], []
            L = math.hypot(dy, dx)
            for m in (-250, -150, 150, 250):
                oy, ox = round(m / pix * dx / L), round(-m / pix * dy / L)
                pp, qq = (p[0] + oy, p[1] + ox), (q[0] + oy, q[1] + ox)
                if all(0 <= z[0] < H and 0 <= z[1] < W for z in (pp, qq)):
                    ctl.append(caminho(C, pp, qq, R, False)[1])
            razao = cm / float(np.median(ctl)) if ctl else None
            desvio = comprimento(_suave(c, 2).tolist()) / max(L, 1) if len(c) > 1 else 1
            apoio.append((len(c), razao))
            if razao and razao > .85 or desvio > 1.25:
                fracos.append({"de": [p[1], p[0]], "a": [q[1], q[0]], "custo/controle": razao and round(razao, 2), "desvio": round(desvio, 2)})
            cam += c[1 if cam else 0:]
            pos.setdefault(q, len(cam) - 1)
        if len(cam) < 2:
            continue
        ok = [(n, r) for n, r in apoio if r]
        saida.append([i, [(float(x), float(y)) for y, x in cam], round(sum(n * r for n, r in ok) / sum(n for n, _ in ok), 2) if ok else None, fracos])
        meus.append(pos)
    usos = collections.Counter(p for pos in meus for p in pos)
    ordem = sorted(range(len(saida)), key=lambda k: (vias[saida[k][0]].get("tipo", 3) != 2, -len(saida[k][1])))
    firmes = {(float(c), float(r)) for r, c in nos[:len(presos)]}
    retas = endireitar(campos, pix, [(saida[k][1], [j for p, j in meus[k].items() if usos[p] > 1]) for k in ordem], firmes)
    for k, l in zip(ordem, retas):
        saida[k][1] = l
    _encosta(saida, 40 / pix, prontas)
    return saida


def _encosta(vias, tol, prontas=()):
    """A ponta que chega perto do meio de outra via vai para cima dela."""
    todas = [o for _, o, _, _ in vias] + list(prontas)
    for i, (_, l, _, _) in enumerate(vias):
        for e in (0, -1):
            melhor = (tol, None)
            for j, o in enumerate(todas):
                if j == i:
                    continue
                if min(math.dist(l[e], o[0]), math.dist(l[e], o[-1])) < .5:
                    melhor = (0, None)                     # já é a mesma ponta
                    break
                d, _, q, _ = projeta(l[e], o)
                if d < melhor[0]:
                    melhor = (d, q)
            if melhor[1]:
                l[e] = tuple(melhor[1])
