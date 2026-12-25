# -*- coding: utf-8 -*-
"""Nomes de linha e de empresa: forma esperada e grafias suspeitas."""
import difflib
import re

from .atributos import chave, nome_proprio, sem_acento

ABREVIADO = [(r"\bE\.? ?F\.?(?= )", "Estrada de Ferro"), (r"\bEst\.? de Ferro\b", "Estrada de Ferro"), (r"\bRam\.(?= )", "Ramal"), (r"\bLin?\.(?= )", "Linha"),
             (r"\bFerr\.(?= )", "Ferrovia"), (r"\bVar\.(?= )", "Variante")]


def forma(n):
    """Diz o que está fora do padrão no nome, ou None. Nome por extenso, iniciais maiúsculas, sem espaço sobrando."""
    if n is None:
        return None
    certo = nome_proprio(n)
    if certo is None:
        return f'nome: "{n}" não é nome; deixar vazio'
    for a, b in ABREVIADO:
        certo = re.sub(a, b, certo)
    if certo != n:
        return f'nome: "{n}" fora do padrão (por extenso, iniciais maiúsculas); esperado "{certo}"'
    if re.search(r"[^\w\s\-'’.ºª()/,]", n):
        return f'nome: "{n}" tem caractere estranho'
    return None


def parecidos(nomes):
    """Pares que podem ser a mesma coisa escrita de dois jeitos: [(menos usado, mais usado)]. nomes: Counter."""
    l, out = sorted(nomes), []
    for i, a in enumerate(l):
        for b in l[i + 1:]:
            if re.sub(r"\D", "", a) != re.sub(r"\D", "", b):
                continue
            if sem_acento(a) == sem_acento(b) or chave(a) == chave(b) and a.split()[0] == b.split()[0] or difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio() >= 0.92:
                out.append((a, b) if nomes[a] <= nomes[b] else (b, a))
    return out
