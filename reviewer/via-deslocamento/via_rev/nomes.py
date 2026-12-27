# -*- coding: utf-8 -*-
"""Nomes e siglas: forma esperada e grafias suspeitas."""
import difflib
import re
import unicodedata

MINUSCULAS = {"da", "de", "do", "das", "dos", "e", "em", "na", "no", "nas", "nos", "a", "o", "à", "ao", "às", "aos", "com", "para", "por"}
ROMANO = re.compile(r"^(?=[IVXLC]+$)(XC|XL|L?X{0,3})(IX|IV|V?I{0,3})$")
ABREVIADO = {"r": "Rua", "av": "Avenida", "avn": "Avenida", "tv": "Travessa", "trav": "Travessa", "rod": "Rodovia",
             "al": "Alameda", "pç": "Praça", "pca": "Praça", "pça": "Praça", "est": "Estrada", "estr": "Estrada",
             "vd": "Viaduto", "vl": "Viela", "bc": "Beco", "lgo": "Largo"}
TITULOS = {"dr": "Doutor", "dra": "Doutora", "prof": "Professor", "profa": "Professora", "gen": "General",
           "cel": "Coronel", "cap": "Capitão", "mal": "Marechal", "mar": "Marechal", "maj": "Major", "ten": "Tenente",
           "sgt": "Sargento", "pres": "Presidente", "gov": "Governador", "sen": "Senador", "dep": "Deputado",
           "ver": "Vereador", "eng": "Engenheiro", "pe": "Padre", "sto": "Santo", "sta": "Santa", "alm": "Almirante",
           "brig": "Brigadeiro", "com": "Comendador", "des": "Desembargador", "min": "Ministro", "cons": "Conselheiro"}


def nome_proprio(texto):
    """Nome por extenso, com iniciais maiúsculas e partículas minúsculas. Vazio vira None.

    Não corrige ortografia nem inventa acento: isso é do agente (e do corretor do DSGTools).
    """
    t = unicodedata.normalize("NFC", re.sub(r"\s+", " ", str(texto or "").strip()))
    if not t or t.upper() in {"NULL", "NONE", "SEM NOME", "S/N", "SN", "NÃO IDENTIFICADO"}:
        return None
    todo_igual = t == t.upper() or t == t.lower()
    saida = []
    partes = t.split(" ")
    for i, p in enumerate(partes):
        chave = p.rstrip(".").lower()
        if i == 0 and chave in ABREVIADO:
            saida.append(ABREVIADO[chave])
        elif chave in TITULOS and (p.endswith(".") or chave in {"dr", "dra", "prof", "profa", "cel", "gen", "mal", "sgt"}) and i > 0:
            saida.append(TITULOS[chave])
        elif i > 0 and i == len(partes) - 1 and p in "AEO":
            saida.append(p)  # "Rua A", "Travessa E": a letra é o nome
        elif i > 1 and p in ("A", "E", "O") and not todo_igual and partes[i - 1][:1].isupper() and partes[i + 1:][0][:1].isupper():
            saida.append(p)  # "Rua José A Barbosa": inicial do meio
        elif i > 0 and p.lower() in MINUSCULAS:
            saida.append(p.lower())
        elif ROMANO.match(p.upper()) and i > 0 and (len(p) > 1 or p == "I" or p.upper() in "VX"):
            saida.append(p.upper())
        elif re.search(r"\d", p):
            saida.append(p)
        elif todo_igual or p == p.lower():
            saida.append("-".join(x[:1].upper() + x[1:].lower() if x.lower() not in MINUSCULAS else x.lower() for x in p.split("-")))
        else:
            saida.append(p)
    return " ".join(saida)


UFS = "AC AL AM AP BA CE DF ES GO MA MG MS MT PA PB PE PI PR RJ RN RO RR RS SC SE SP TO".split()


def siglas(texto):
    """'BR 262/060; MS-080' -> ['BR-060', 'BR-262', 'MS-080'] (federais primeiro)."""
    t, out, uf = str(texto or "").upper(), [], None
    for m in re.finditer(r"([A-Z]{2,4})?[\s\-/]*(\d{3})(?!\d)", t):
        if m.group(1):
            uf = m.group(1) if m.group(1) in UFS + ["BR"] else None
        if uf:
            out.append(f"{uf}-{m.group(2)}")
    return sorted(set(out), key=lambda s: (not s.startswith("BR"), s))


def chave(n):
    """Nome sem acento, espaço nem caixa, para comparar."""
    return "".join(x for x in unicodedata.normalize("NFD", str(n or "").lower()) if x.isalnum())


NUMEROS = dict(zip("um dois tres quatro cinco seis sete oito nove dez onze doze treze quatorze quinze dezesseis dezessete dezoito dezenove vinte".split(), range(1, 21)), uma=1, duas=2, catorze=14)


def mesmo_nome(a, b):
    """Iguais a menos de acento, caixa e número por extenso: "Rua 2" e "Rua Dois"."""
    def c(n):
        return [str(NUMEROS.get(x, int(x) if x.isdecimal() else x)) for x in map(chave, str(n or "").split())]
    return chave(a) == chave(b) or c(a) == c(b)


def forma(n, sigla=False):
    """Diz o que está fora do padrão no nome, ou None. Nome por extenso, iniciais maiúsculas, sem espaço sobrando.

    sigla=True aceita palavra toda em maiúsculas (dutos: "GASAN", "OSSP-SSPC 18").
    """
    if n is None:
        return None
    certo = nome_proprio(n)
    if certo is None:
        return f'nome: "{n}" não é nome; deixar vazio'
    if certo != n and not (sigla and len(certo) == len(n) and all(a == b or a.lower() == b.lower() and b == b.upper() for a, b in zip(certo.split(" "), n.split(" ")))):
        return f'nome: "{n}" fora do padrão (por extenso, iniciais maiúsculas); esperado "{certo}"'
    if re.search(r"[^\w\s\-'’.ºª()/]", n):
        return f'nome: "{n}" tem caractere estranho'
    return None


def parecidos(nomes):
    """Pares de nomes que podem ser a mesma via escrita de dois jeitos: [(menos usado, mais usado)]. nomes: Counter."""
    l, out = sorted(nomes), []
    for i, a in enumerate(l):
        for b in l[i + 1:]:
            if abs(len(a) - len(b)) > 3 or re.sub(r"\D", "", a) != re.sub(r"\D", "", b):
                continue
            x, y = a.split(), b.split()
            if len(x) == len(y) and all(p == q or len(p) == len(q) == 1 for p, q in zip(x, y)):
                continue  # Rua A e Rua B são ruas diferentes
            if chave(a) == chave(b) or difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio() >= 0.92:
                romano = [[p for p in x.split() if ROMANO.match(p)] for x in (a, b)]
                if romano[0] == romano[1]:
                    out.append((a, b) if nomes[a] <= nomes[b] else (b, a))
    return out
