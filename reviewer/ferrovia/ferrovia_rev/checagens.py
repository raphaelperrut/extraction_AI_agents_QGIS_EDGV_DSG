# -*- coding: utf-8 -*-
"""Checagens de geometria e rede (Python puro). Só leem: devolvem apontamentos, nunca mudam a linha.

vias (os trechos de ferrovia): {fid: {"pts": [(x, y), ...], "at": {...}}}, em metros (UTM).
Apontamento: dict(cod, grav "erro"|"confirmar", tipo "p"|"l"|"a", geom, vias, desc).
"""
import collections
import heapq
import math

IGUAL = 0.02   # pontas mais próximas que isso (m) são o mesmo ponto
CEL = 40.0


def comprimento(pts):
    return sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))


def projeta(p, pts):
    """Ponto mais próximo de p na linha: (distância, posição ao longo, ponto, ângulo)."""
    melhor, s = (float("inf"), 0.0, pts[0], 0.0), 0.0
    for a, b in zip(pts, pts[1:]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        l2 = dx * dx + dy * dy
        if l2 == 0:
            continue
        t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2))
        q = (a[0] + t * dx, a[1] + t * dy)
        d, seg = math.dist(p, q), math.sqrt(l2)
        if d < melhor[0]:
            melhor = (d, s + t * seg, q, math.atan2(dy, dx))
        s += seg
    return melhor


def ponto_em(pts, s):
    for a, b in zip(pts, pts[1:]):
        seg = math.dist(a, b)
        if s <= seg and seg > 0:
            t = max(0.0, s / seg)
            return (a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])), math.atan2(b[1] - a[1], b[0] - a[0])
        s -= seg
    a, b = pts[-2], pts[-1]
    return tuple(b), math.atan2(b[1] - a[1], b[0] - a[0])


def recorta(pts, s0, s1):
    """Trecho da linha entre as posições s0 e s1."""
    out, s = [ponto_em(pts, s0)[0]], 0.0
    for a, b in zip(pts, pts[1:]):
        s += math.dist(a, b)
        if s0 + 1e-6 < s < s1 - 1e-6:
            out.append(tuple(b))
    out.append(ponto_em(pts, s1)[0])
    return out


def meio(pts):
    return ponto_em(pts, comprimento(pts) / 2)[0]


def _cruza(p, q, r, s):
    d = (q[0] - p[0]) * (s[1] - r[1]) - (q[1] - p[1]) * (s[0] - r[0])
    if abs(d) < 1e-12:
        return None
    t = ((r[0] - p[0]) * (s[1] - r[1]) - (r[1] - p[1]) * (s[0] - r[0])) / d
    u = ((r[0] - p[0]) * (q[1] - p[1]) - (r[1] - p[1]) * (q[0] - p[0])) / d
    return (t, u) if 0 <= t <= 1 and 0 <= u <= 1 else None


def _vira(a, b, c):
    """Mudança de direção em b, em graus, com sinal (0 = segue reto)."""
    x = math.atan2(c[1] - b[1], c[0] - b[0]) - math.atan2(b[1] - a[1], b[0] - a[0])
    return math.degrees(math.atan2(math.sin(x), math.cos(x)))


def dif_angulo(a, b):
    """Diferença entre duas direções sem sentido, em graus (0 a 90)."""
    d = abs(math.degrees(a - b)) % 180
    return min(d, 180 - d)


class Indice:
    """Segmentos em quadrícula, para achar vizinhos sem comparar tudo com tudo."""

    def __init__(self, linhas):
        self.segs, self.cel = [], collections.defaultdict(list)
        for f, pts in linhas:
            s = 0.0
            for a, b in zip(pts, pts[1:]):
                L = math.dist(a, b)
                i = len(self.segs)
                self.segs.append((f, a, b, s))
                n = int(L // (CEL / 2)) + 1
                for c in {(int((a[0] + (b[0] - a[0]) * t / n) // CEL), int((a[1] + (b[1] - a[1]) * t / n) // CEL)) for t in range(n + 1)}:
                    self.cel[c].append(i)
                s += L

    def perto(self, p, raio, menos=()):
        """[(distância, chave, posição ao longo, ponto, ângulo)] da linha mais próxima de cada chave, dentro do raio."""
        cx, cy, k = int(p[0] // CEL), int(p[1] // CEL), int(raio // CEL) + 1
        ach = {}
        for i in {i for x in range(cx - k, cx + k + 1) for y in range(cy - k, cy + k + 1) for i in self.cel.get((x, y), ())}:
            f, a, b, s = self.segs[i]
            if f in menos:
                continue
            d, t, q, an = projeta(p, [a, b])
            if d <= raio and (f not in ach or d < ach[f][0]):
                ach[f] = (d, f, s + t, q, an)
        return sorted(ach.values())

    def cruzamentos(self):
        """{(f1, f2, x, y): ponto} dos segmentos de linhas diferentes que se tocam ou cruzam."""
        out = {}
        for l in self.cel.values():
            for i, x in enumerate(l):
                f1, a, b, _ = self.segs[x]
                for y in l[i + 1:]:
                    f2, c, d, _ = self.segs[y]
                    if f1 != f2:
                        t = _cruza(a, b, c, d)
                        if t:
                            q = (a[0] + t[0] * (b[0] - a[0]), a[1] + t[0] * (b[1] - a[1]))
                            out.setdefault((min(f1, f2), max(f1, f2), round(q[0]), round(q[1])), q)
        return out


class Malha:
    """Quem liga com quem, pelas pontas."""

    def __init__(self, vias):
        self.vias, self.nos, self.liga, self.de = vias, [], [], {}
        cel = collections.defaultdict(list)
        for f, v in vias.items():
            for lado, p in ((0, v["pts"][0]), (1, v["pts"][-1])):
                cx, cy = int(p[0] // 1), int(p[1] // 1)
                n = next((n for i in (-1, 0, 1) for j in (-1, 0, 1) for n in cel[(cx + i, cy + j)] if math.dist(self.nos[n], p) <= IGUAL), None)
                if n is None:
                    n = len(self.nos)
                    self.nos.append(p)
                    self.liga.append([])
                    cel[(cx, cy)].append(n)
                self.liga[n].append((f, lado))
                self.de[(f, lado)] = n

    def outro(self, f, n):
        a, b = self.de[(f, 0)], self.de[(f, 1)]
        return b if a == n else a

    def rumo(self, f, lado, d=12.0):
        """Direção de saída da via f a partir da ponta."""
        p = self.vias[f]["pts"]
        L = comprimento(p)
        a, b = (p[0], ponto_em(p, min(d, L))[0]) if lado == 0 else (p[-1], ponto_em(p, max(0.0, L - d))[0])
        return math.atan2(b[1] - a[1], b[0] - a[0])

    def segue(self, f, lado, tol=30.0):
        """Via que continua f em frente, na ponta indicada."""
        n = self.de[(f, lado)]
        r = self.rumo(f, lado)
        m = None
        for g, l in self.liga[n]:
            if g == f:
                continue
            x = math.degrees(self.rumo(g, l) - r) % 360
            d = abs(180 - x)
            if d < tol and (m is None or d < m[0]):
                m = (d, g)
        return m[1] if m else None


def _obra(v):
    return v["at"].get("tipo_elemento_viario") not in (None, 97, 9999)


def _m(x):
    return (f"{x:.1f}" if x < 10 else f"{x:.0f}").replace(".", ",")


def geometria(vias, par):
    """Defeitos dentro de cada linha."""
    out = []

    def ap(cod, grav, tipo, geom, f, desc):
        out.append(dict(cod=cod, grav=grav, tipo=tipo, geom=geom, vias=[f], desc=desc))
    for f, v in vias.items():
        p = v["pts"]
        if v.get("partes", 1) > 1:
            ap("G01", "erro", "p", p[0], f, f"Feição com {v['partes']} partes separadas: cada trecho deve ser uma linha contínua")
        dup = [i for i in range(1, len(p)) if math.dist(p[i - 1], p[i]) < 0.01]
        if dup:
            ap("G02", "erro", "p", p[dup[0]], f, "Vértice duplicado")
        p = [q for i, q in enumerate(p) if i not in set(dup)]
        if len(p) < 2:
            ap("G03", "erro", "p", v["pts"][0], f, "Linha sem comprimento")
            continue
        # laço
        for i in range(len(p) - 1):
            j = next((j for j in range(i + 2, len(p) - 1) if not (i == 0 and j == len(p) - 2 and math.dist(p[0], p[-1]) < IGUAL)
                      and _cruza(p[i], p[i + 1], p[j], p[j + 1])), None)
            if j is not None:
                t = _cruza(p[i], p[i + 1], p[j], p[j + 1])[0]
                ap("G04", "erro", "p", (p[i][0] + t * (p[i + 1][0] - p[i][0]), p[i][1] + t * (p[i + 1][1] - p[i][1])), f, "Laço: a linha cruza a si mesma")
                break
        # ziguezague: três ou mais viradas alternadas em segmentos curtos
        giro = [0.0] + [_vira(p[i - 1], p[i], p[i + 1]) for i in range(1, len(p) - 1)] + [0.0]
        zz, i = set(), 1
        while i < len(p) - 1:
            j = i
            while abs(giro[j]) >= par["ziguezague_graus"]["valor"] and j + 1 < len(p) - 1 and giro[j] * giro[j + 1] < 0 \
                    and abs(giro[j + 1]) >= par["ziguezague_graus"]["valor"] and math.dist(p[j], p[j + 1]) <= 40:
                j += 1
            afast = max((projeta(p[k], [p[k - 1], p[k + 1]])[0] for k in range(i, j + 1)), default=0)
            if j - i >= 2 and afast >= par["ziguezague_m"]["valor"]:
                ap("G05", "erro", "l", p[max(0, i - 1): j + 2], f, f"Ziguezague com {j - i + 1} quebras alternadas em {_m(comprimento(p[i:j + 1]))} m")
                zz |= set(range(i, j + 1))
            i = max(j, i + 1)
        # um defeito só por lugar: as quebras vizinhas do mesmo bico, e as do laço, saem numa flag
        ruins = sorted(((abs(giro[i]), i) for i in range(1, len(p) - 1) if i not in zz and abs(giro[i]) > par["quebra_graus"]["valor"]), reverse=True)
        ditos = [o["geom"] for o in out if o["cod"] == "G04" and o["vias"] == [f]]
        for g, i in ruins:
            if any(math.dist(p[i], q) < 50 for q in ditos):
                continue
            ditos.append(p[i])
            if g > 90:
                ap("G06", "erro", "p", p[i], f, f"Bico: a linha volta num ângulo de {180 - g:.0f}°")
            else:
                ap("G08", "erro", "p", p[i], f, f"Quebra de {g:.0f}° num vértice (máximo {par['quebra_graus']['valor']}°): trilho faz curva, não esquina")
    return out


def rede(vias, par, escala, dentro, borda, moldura=True):
    """Ligações, segmentação, mínimos e sobreposição. dentro(p) -> bool; borda(p) -> distância até a moldura (m)."""
    mm = escala / 1000.0
    out, M, ix = [], Malha(vias), Indice([(f, v["pts"]) for f, v in vias.items()])
    lig, prol = par["ligacao_m"]["valor"], par["prolonga_m"]["valor"]
    minimo, raio = par["ponta_solta_min_mm"]["valor"] * mm, par["raio_topologia_mm"]["valor"] * mm
    L = {f: comprimento(v["pts"]) for f, v in vias.items()}

    def ap(cod, grav, tipo, geom, fs, desc):
        out.append(dict(cod=cod, grav=grav, tipo=tipo, geom=geom, vias=list(fs), desc=desc))
    # vias sobrepostas (antes, para não repetir o defeito como falta de nó)
    sobre = set()
    for f, v in vias.items():
        n = max(2, int(L[f] // 5))
        am = [ponto_em(v["pts"], L[f] * (k + .5) / n) for k in range(n)]
        cont = collections.defaultdict(list)
        for k, (p, an) in enumerate(am):
            for d, g, _, _, a2 in ix.perto(p, raio, (f,)):
                if dif_angulo(an, a2) < 20:
                    cont[g].append(k)
        for g, ks in cont.items():
            if (g, f) in sobre or (f, g) in sobre:
                continue
            ext = len(ks) * L[f] / n
            if len(ks) >= 0.8 * n and ext > 5:
                sobre.add((f, g))
                igual = abs(L[f] - L[g]) < 3
                ap("R01", "erro", "l", v["pts"], (f, g), f"Linha {'repetida' if igual else 'desenhada por cima de outra'}: feições {f} e {g} no mesmo lugar")
            elif ext > (60 if {M.de[(f, 0)], M.de[(f, 1)]} & {M.de[(g, 0)], M.de[(g, 1)]} else 25) and L[f] <= L[g] * 1.2:  # ramal de curva aberta demora a se afastar da linha
                sobre.add((f, g))
                ap("R01", "erro", "l", recorta(v["pts"], L[f] * min(ks) / n, L[f] * (max(ks) + 1) / n), (f, g), f"Feições {f} e {g} sobrepostas por {_m(ext)} m")
    junto = {x for s in sobre for x in s}
    # pontas
    explicadas, passa, talvez = set(), set(), {}
    cortado = moldura and sum(1 for p in M.nos if borda(p) < 0.1) > 0
    for n, l in enumerate(M.liga):
        p = M.nos[n]
        if not (dentro(p) or borda(p) < prol):
            continue
        fs = {f for f, _ in l}
        toca = [(d, g, s, q) for d, g, s, q, _ in ix.perto(p, max(lig, prol), fs) if (min(fs), g) not in sobre and (g, min(fs)) not in sobre]
        interior = [(g, s) for d, g, s, q in toca if d <= IGUAL and IGUAL < s < L[g] - IGUAL]
        for g, s in interior:
            if any(_obra(vias[x]) for x in fs | {g}):
                continue
            solta = [lado for lado, r in ((0, s), (1, L[g] - s)) if r <= prol and len(M.liga[M.de[(g, lado)]]) == 1 and borda(M.nos[M.de[(g, lado)]]) > 0.1]
            if solta:
                if (g, solta[0]) not in passa:
                    passa.add((g, solta[0]))
                    explicadas.add((g, solta[0]))
                    out[:] = [o for o in out if not (o["cod"] == "R05" and o["vias"][0] == g and math.dist(o["geom"], M.nos[M.de[(g, solta[0])]]) < .1)]
                    ap("R02", "erro", "p", M.nos[M.de[(g, solta[0])]], [g], f"A linha passa {_m(s if solta[0] == 0 else L[g] - s)} m do encontro e termina solta")
            else:
                explicadas |= {x for x in l if len(l) == 1}
                ap("R03", "erro", "p", p, [g] + sorted(fs), f"Linha {g} não está dividida no encontro com {', '.join(map(str, sorted(fs)))}")
        if len(l) == 1 and not interior:
            f, lado = l[0]
            if borda(p) <= 0.1 or (f, lado) in passa:
                continue
            r = M.rumo(f, lado) + math.pi
            u = (math.cos(r), math.sin(r))
            na_borda = None
            if cortado:
                na_borda = next((k / 2 for k in range(1, int(prol * 2) + 1) if borda((p[0] + u[0] * k / 2, p[1] + u[1] * k / 2)) < 0.3), None)
            perto = [(d, g) for d, g, s, q in toca if IGUAL < d <= lig]
            if na_borda is not None and not (perto and perto[0][0] < na_borda):
                explicadas.add((f, lado))
                if dentro(p):
                    ap("R04", "erro", "p", p, [f], f"A linha para a {_m(na_borda)} m da moldura, sem tocar nela")
                else:
                    ap("R04", "erro", "p", p, [f], "A linha passa da moldura")
            elif dentro(p) and perto:
                explicadas.add((f, lado))
                d = perto[0][0]
                g = perto[0][1]
                ao_lado = d > 2.5 and dif_angulo(r, projeta(p, vias[g]["pts"])[3]) < 8  # desvio morto acaba ao lado da linha, sem tocar nela
                ap("R05", "confirmar" if ao_lado else "erro", "p", p, [f, g], f"Ponta a {_m(d) if d >= .1 else 'menos de 0,1'} m da linha {g}, sem ligação" + (": falta ligar ou é desvio morto?" if ao_lado else ""))
            elif dentro(p):
                fim = (p[0] + u[0] * prol, p[1] + u[1] * prol)
                alvo = [g for d, g, _, q in toca if any(_cruza(p, fim, a, b) for a, b in zip(vias[g]["pts"], vias[g]["pts"][1:]))]
                if alvo:
                    talvez[(f, lado)] = alvo[0]
                    ap("R05", "confirmar", "p", p, [f, alvo[0]], f"Ponta que, prolongada até {prol} m, encontra a linha {alvo[0]}: falta ligar?")
                elif cortado and (longe := next((k for k in range(1, 101) if borda((p[0] + u[0] * k, p[1] + u[1] * k)) < 0.6), None)):
                    ap("R04", "confirmar", "p", p, [f], f"A linha acaba a {longe} m da moldura: os trilhos continuam até ela?")
                else:
                    ap("R12", "confirmar", "p", p, [f], "Ponta solta no meio da área: a linha acaba mesmo aqui, ou os trilhos continuam?")
        # pseudonó
        if len(l) == 2 and l[0][0] != l[1][0] and dentro(p):
            a, b = l[0][0], l[1][0]
            if (a, b) not in sobre and (b, a) not in sobre and M.outro(a, n) != M.outro(b, n) and not interior and \
                    {k: x for k, x in vias[a]["at"].items() if k != "observacao"} == {k: x for k, x in vias[b]["at"].items() if k != "observacao"}:
                ap("R06", "erro", "p", p, (a, b), f"Linha dividida sem motivo: {a} e {b} têm os mesmos atributos e deviam ser uma só")
    # nós quase juntos
    for n, l in enumerate(M.liga):
        p = M.nos[n]
        if len(l) < 2 or not dentro(p):
            continue
        for d, g, s, q, _ in ix.perto(p, raio, {f for f, _ in l}):
            if IGUAL < d and not any(_obra(vias[x]) for x in [g] + [f for f, _ in l]):
                lado = 0 if s < 1.5 else 1 if s > L[g] - 1.5 else None
                if lado is not None and len(M.liga[M.de[(g, lado)]]) == 1:
                    continue  # já saiu como ponta sem ligação
                if any((min(f, g), max(f, g)) in {tuple(sorted(x)) for x in sobre} for f, _ in l):
                    continue
                if lado is None or M.de[(g, lado)] > n:
                    ap("R07", "erro", "p", p, sorted({f for f, _ in l} | {g}), f"Entroncamento a {_m(d) if d >= .1 else 'menos de 0,1'} m da linha {g}, sem ligação")
                    break
    # cruzamentos sem nó
    for (a, b, _, _), q in ix.cruzamentos().items():
        if not dentro(q) or (a, b) in sobre or (b, a) in sobre:
            continue
        sa, sb = projeta(q, vias[a]["pts"])[1], projeta(q, vias[b]["pts"])[1]
        if min(sa, L[a] - sa) <= 0.05 or min(sb, L[b] - sb) <= 0.05:
            continue
        ea, eb = (vias[x]["at"].get("tipo_elemento_viario") for x in (a, b))
        if _obra(vias[a]) or _obra(vias[b]):
            if 203 in (ea, eb):
                ap("A04", "erro", "p", q, (a, b), "tipo_elemento_viario: ponte (203) sobre outra ferrovia; o certo é viaduto (302)")
            continue
        curta = [(x, k) for x, s in ((a, sa), (b, sb)) for k, r in ((0, s), (1, L[x] - s)) if r <= prol and len(M.liga[M.de[(x, k)]]) == 1 and borda(M.nos[M.de[(x, k)]]) > .1]
        if curta:
            if curta[0] not in passa:
                passa.add(curta[0])
                explicadas.add(curta[0])
                out[:] = [o for o in out if not (o["cod"] == "R05" and o["vias"][0] == curta[0][0] and math.dist(o["geom"], M.nos[M.de[curta[0]]]) < .1)]
                x, k = curta[0]
                r = (sa if x == a else sb) if k == 0 else L[x] - (sa if x == a else sb)
                ap("R02", "erro", "p", M.nos[M.de[(x, k)]], [x, b if x == a else a], f"A linha passa {_m(r)} m do encontro e termina solta")
        else:
            ap("R08", "erro", "p", q, (a, b), f"Linhas {a} e {b} se cruzam sem nó e nenhuma é ponte, viaduto ou túnel")
    # pontas soltas menores que o mínimo
    feitas = set()
    for n, l in enumerate(M.liga):
        if len(l) != 1 or not dentro(M.nos[n]) or borda(M.nos[n]) <= 0.1:
            continue
        cad, f, no, ruim = [], l[0][0], n, l[0] in explicadas
        while True:
            cad.append(f)
            no = M.outro(f, no)
            prox = [x for x in M.liga[no] if x[0] != f and x[0] not in cad]
            if len(M.liga[no]) != 2 or not prox:
                break
            f = prox[0][0]
        fim_solto = len(M.liga[no]) == 1
        if fim_solto and borda(M.nos[no]) <= 0.1:
            continue
        if fim_solto and M.liga[no][0] in explicadas:
            fim_solto = False  # a outra ponta liga numa via ainda não dividida, ou quase liga: é sem saída, não isolada
        t = sum(L[x] for x in cad)
        ch = frozenset(cad)
        if t < minimo and not ruim and ch not in feitas and not (set(cad) & junto):
            feitas.add(ch)
            alvo = talvez.get(l[0])
            if alvo is not None:  # as duas saídas num apontamento só
                out[:] = [o for o in out if not (o["cod"] == "R05" and o["grav"] == "confirmar" and o["vias"] == [l[0][0], alvo])]
            for x in cad:
                ap("R09", "erro", "l", vias[x]["pts"], [x], f"{'Linha isolada' if fim_solto else 'Ramal'} de {t:.0f} m, menor que o mínimo de {minimo:.0f} m (10 mm). "
                   + (f"Retirar ou, se na imagem ela continua até a {alvo}, ligar" if alvo is not None else "Não extrair"))
    # linhas paralelas que a escala não separa
    sep, pares = par["separacao_linhas_mm"]["valor"] * mm, {}
    for f, v in vias.items():
        n = max(3, int(L[f] // 10))
        c = collections.defaultdict(list)
        for k in range(n):
            p, an = ponto_em(v["pts"], L[f] * (k + .5) / n)
            for d, g, _, q, a2 in ix.perto(p, sep, (f,)):
                ao_lado = dif_angulo(math.atan2(q[1] - p[1], q[0] - p[0]), an) > 60  # e não a continuação da mesma linha
                if d > raio and ao_lado and dif_angulo(an, a2) < 20:
                    c[g].append((k, d))
        if not dentro(meio(v["pts"])):
            continue
        for g, l in c.items():
            ext = len(l) * L[f] / n
            if len(l) >= 0.8 * n and ext > 25 and (g, f) not in pares and (f, g) not in sobre and (g, f) not in sobre:
                pares[(f, g)] = (ext, sum(d for _, d in l) / len(l))
    junta = {f for f, _ in pares if pares[(f, _)][0] >= 0.8 * L[f]}

    def segue_longe(f, n, visto):
        """Tirar f deixaria solta uma linha que daqui sai do corredor? Então f é o caminho dela e fica."""
        l = [x for x in M.liga[n] if x[0] != f]
        if len(l) != 1:
            return False
        h = l[0][0]
        return h not in junta or h not in visto and segue_longe(h, M.outro(h, n), visto | {h})

    def tem_volta(f):
        """Sem f ainda se chega de uma ponta à outra sem dar volta? Se não, f é a passagem entre duas linhas e fica."""
        a, b = M.de[(f, 0)], M.de[(f, 1)]
        if min(len(M.liga[a]), len(M.liga[b])) == 1:
            return True
        teto, fila, visto = 1.5 * L[f] + 100, [(0.0, a)], set()
        while fila:
            d, n = heapq.heappop(fila)
            if n == b:
                return True
            if n in visto or d > teto:
                continue
            visto.add(n)
            for h, _ in M.liga[n]:
                if h != f:
                    heapq.heappush(fila, (d + L[h], M.outro(h, n)))
        return False
    ditas = set()
    for (f, g), (ext, d) in sorted(pares.items(), key=lambda x: (-x[1][0], x[1][1])):
        nf, ng = vias[f]["at"].get("nome"), vias[g]["at"].get("nome")
        if f in ditas or not tem_volta(f) or ext < 0.8 * L[f] or nf and ng and nf != ng and ext < 0.95 * L[f]:
            continue
        if not any(segue_longe(f, M.de[(f, k)], {f}) for k in (0, 1)):
            ditas.add(f)
            ap("R10", "confirmar", "a", contorno(vias[f]["pts"], 6), (f, g), f"Linhas {f} e {g} paralelas a {d:.0f} m por {ext:.0f} m: a menos de {sep:.0f} m (2 mm) devia ser uma só, com nr_linhas")
    # entroncamento e emenda: o trem não vira esquina
    for n, l in enumerate(M.liga):
        p = M.nos[n]
        if len(l) < 2 or not dentro(p):
            continue
        for f, k in l:
            r = M.rumo(f, k)
            viz = [(abs(180 - math.degrees(M.rumo(g, kk) - r) % 360), g) for g, kk in l if g != f]
            d = min(viz, default=(0, None))[0]
            lim = par["chave_graus"]["valor"] if len(l) > 2 else par["quebra_graus"]["valor"]
            if d > lim and not any((min(f, g), max(f, g)) in {tuple(sorted(x)) for x in sobre} for _, g in viz):
                ap("R11", "erro", "p", p, [f] + sorted({g for _, g in viz}), f"A linha {f} chega ao entroncamento com {d:.0f}° de quebra (máximo {lim}°): o ramal tem de sair na direção da linha"
                   if len(l) > 2 else f"Quebra de {d:.0f}° na emenda das linhas {f} e {viz[0][1]}")
                break
    return out


def _junta(l, liga):
    """Agrupa itens ligados entre si."""
    l, out = list(l), []
    while l:
        g, fila = [], [l.pop()]
        while fila:
            a = fila.pop()
            g.append(a)
            for b in [b for b in l if liga(a, b)]:
                l.remove(b)
                fila.append(b)
        out.append(g)
    return out


def contorno(pts, folga):
    """Polígono convexo em volta dos pontos, com folga."""
    q = sorted({(round(x + folga * math.cos(k * math.pi / 4), 2), round(y + folga * math.sin(k * math.pi / 4), 2)) for x, y in pts for k in range(8)})

    def meia(s):
        h = []
        for p in s:
            while len(h) > 1 and (h[-1][0] - h[-2][0]) * (p[1] - h[-2][1]) - (h[-1][1] - h[-2][1]) * (p[0] - h[-2][0]) <= 0:
                h.pop()
            h.append(p)
        return h[:-1]
    c = meia(q) + meia(q[::-1])
    return c + c[:1]


CONTINUA = ("nome", "tipo", "bitola", "eletrificada", "nr_linhas", "situacao_fisica", "jurisdicao", "administracao", "concessionaria", "visivel")
NAO_MUDA = ("bitola", "concessionaria", "administracao", "jurisdicao", "eletrificada", "tipo")


def continuidade(vias, dentro, par, escala):
    """Trecho diferente dos dois vizinhos em frente, que são iguais entre si; e atributo que muda no meio da linha."""
    out, M, ja = [], Malha(vias), set()
    minimo = par["mudanca_nr_linhas_mm"]["valor"] * escala / 1000.0
    for f, v in vias.items():
        if not dentro(meio(v["pts"])):
            continue
        a, b = M.segue(f, 0), M.segue(f, 1)
        if a is None or b is None or a == b:
            continue
        va, vb, eu = vias[a]["at"], vias[b]["at"], v["at"]
        for k in CONTINUA:
            if va.get(k) == vb.get(k) != eu.get(k):
                if k == "nr_linhas" and comprimento(v["pts"]) >= minimo:
                    continue  # desvio de cruzamento: comum, e quem conta é a fonte ou a imagem
                ja.add((f, k))
                out.append(dict(cod="A05", grav="confirmar", tipo="p", geom=meio(v["pts"]), vias=[f],
                                desc=f"{k}: {_v(eu.get(k))} neste trecho, mas {_v(va.get(k))} antes e depois ({a} e {b})", campo=k))
    for n, l in enumerate(M.liga):
        if len(l) != 2 or l[0][0] == l[1][0] or not dentro(M.nos[n]):
            continue
        a, b = sorted((l[0][0], l[1][0]), key=lambda f: comprimento(vias[f]["pts"]))
        for k in NAO_MUDA:
            x, y = vias[a]["at"].get(k), vias[b]["at"].get(k)
            if x != y and not {x, y} & {None, "", 9999} and not {(a, k), (b, k)} & ja:
                out.append(dict(cod="A06", grav="confirmar", tipo="p", geom=M.nos[n], vias=[a], campo=k,
                                desc=f"{k}: muda de {_v(y)} para {_v(x)} na emenda com a {b}, sem entroncamento"))
    return out


def _v(x):
    return "vazio" if x in (None, "") else str(x)
