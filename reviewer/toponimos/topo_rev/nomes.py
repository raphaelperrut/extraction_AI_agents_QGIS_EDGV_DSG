# -*- coding: utf-8 -*-
"""Nomes geográficos: por extenso, iniciais maiúsculas, comparação entre fontes e o que o termo genérico diz da classe."""
import difflib
import re
import unicodedata

MINUSCULAS = {"da", "de", "do", "das", "dos", "e", "em", "na", "no", "nas", "nos", "a", "o", "as", "os", "à", "ao", "às", "aos", "com", "para", "por", "ou", "del", "di"}
# com ponto ou por inteiro no começo do nome. As de uma ou duas letras só valem com ponto
ABREVIADO = {"faz": "Fazenda", "fzda": "Fazenda", "pov": "Povoado", "povo": "Povoado", "cond": "Condomínio", "condominio": "Condomínio", "lot": "Loteamento", "res": "Residencial", "jd": "Jardim", "jrd": "Jardim", "vl": "Vila", "st": "Setor",
             "set": "Setor", "sa": "Serra", "mo": "Morro", "mro": "Morro", "pta": "Ponta", "pca": "Praça", "pça": "Praça", "praca": "Praça", "pq": "Parque", "pque": "Parque", "conj": "Conjunto", "dist": "Distrito", "chap": "Chapada", "ch": "Chácara",
             "sit": "Sítio", "sitio": "Sítio", "assent": "Assentamento", "pa": "Projeto de Assentamento", "ig": "Igarapé", "cor": "Córrego", "cór": "Córrego", "rib": "Ribeirão", "r": "Rio", "lg": "Lagoa", "i": "Ilha", "peninsula": "Península", "macico": "Maciço",
             "planicie": "Planície", "pr": "Praia", "nucl": "Núcleo", "col": "Colônia"}
NO_MEIO = {"sto": "Santo", "sta": "Santa", "sra": "Senhora", "sr": "Senhor", "n": "Nossa", "dr": "Doutor", "dra": "Doutora", "pe": "Padre", "cel": "Coronel", "gal": "General", "gen": "General", "cap": "Capitão", "ten": "Tenente", "prof": "Professor", "profa": "Professora",
           "pres": "Presidente", "gov": "Governador", "eng": "Engenheiro", "d": "Dom", "jd": "Jardim", "vl": "Vila", "faz": "Fazenda"}
ROMANO = re.compile(r"^(?=[ivx])(x{0,3})(ix|iv|v?i{0,3})$", re.I)
VAZIOS = {"", "null", "none", "sem nome", "s/n", "sn", "não identificado", "nao identificado", "desconhecido", "desconhecida", "-", "0", "a definir", "xxx", "teste"}
# lote, quadra e área pública: endereço, não topônimo
ENDERECO = re.compile(r"^((q|qd|qr|qi|qn|qc|hm|apm|ape|ai|ae|l|lt|bl|acsv|sqn|sqs)[\s.\-]*[\w\-]{0,5}(\s[a-z])?|(q|qd|quadra)[\s.]*\w{1,4}[\s,\-]+(l|lt|lote|cj|conj|bl)[\s.]*\w{1,4}|(quadra|qd|lote|conjunto|bloco|gleba|chácara|área verde|rotatória)\s*[\d\-]*[a-z]?\d*)$", re.I)


def nome_proprio(texto):
    """'POV. STO. ANTONIO DA SERRA' -> 'Povoado Santo Antonio da Serra'. Não inventa acento: isso é do agente. Vazio vira None."""
    t = unicodedata.normalize("NFC", re.sub(r"\s+", " ", str(texto or "").strip()))
    if t.lower() in VAZIOS:
        return None
    igual, saida, ps = t == t.upper() or t == t.lower(), [], t.split(" ")
    for i, p in enumerate(ps):
        c, ponto = p.rstrip(".").lower(), p.endswith(".")
        prox = ps[i + 1] if i + 1 < len(ps) else ""
        if ROMANO.match(p) and i and p.lower() != "i" or i and p in ("I", "i") and i == len(ps) - 1:
            saida.append(p.upper())
        elif i == 0 and c in ABREVIADO and (ponto or len(c) > 3 and c != "povo") and not (c == "sa" and not ponto):
            saida.append(ABREVIADO[c])
        elif ponto and c == "s" and prox:
            saida.append("Santo" if prox[0].lower() in "aeiouáéíóúh" else "São")
        elif ponto and c in NO_MEIO or c in ("sto", "sta") and len(ps) > 1:
            saida.append(NO_MEIO[c])
        elif re.match(r"^[a-z]{2}-\d+$", p, re.I) or i and i == len(ps) - 1 and len(p) == 1:  # BR-010, Núcleo A
            saida.append(p.upper())
        elif i and p.lower() in MINUSCULAS:
            saida.append(p.lower())
        elif igual or p == p.lower() or p == p.upper() and len(p) > 4:
            saida.append("-".join(x if ROMANO.match(x) and x == x.upper() else x[:1].upper() + x[1:].lower() if x.lower() not in MINUSCULAS else x.lower() for x in p.split("-")))
        else:
            saida.append(p)
    r = " ".join(saida)
    return r[:1].upper() + r[1:]


def simples(n):
    return "".join(x for x in unicodedata.normalize("NFD", str(n or "").lower()) if not unicodedata.combining(x))


def chave(n):
    """Nome sem acento, espaço, pontuação nem caixa, para comparar."""
    return re.sub(r"[^a-z0-9]", "", simples(nome_proprio(n) or ""))


def especifico(n, genericos):
    """Chave sem o termo genérico nem o artigo: 'Povoado Móia' e 'Móia' ficam iguais."""
    ps = simples(nome_proprio(n) or "").split(" ")
    g = {simples(x) for x in genericos if x != "_leia"}
    while len(ps) > 1 and (ps[0] in g or ps[0] in MINUSCULAS):
        ps = ps[1:]
    return re.sub(r"[^a-z0-9]", "", "".join(ps))


def _numeros(n):
    """'Jardim Aureny III' -> ('iii',): número diferente é lugar diferente."""
    return tuple(x for x in re.split(r"[\s\-]+", simples(n)) if ROMANO.match(x) or x.isdigit())


def igual(a, b, genericos=()):
    """'igual', 'parecido', 'contido' ou None. Compara o nome inteiro e, depois, sem o termo genérico."""
    if not a or not b:
        return None
    ka, kb = chave(a), chave(b)
    if ka == kb:
        return "igual"
    if _numeros(a) != _numeros(b):
        return None
    ea, eb = especifico(a, genericos), especifico(b, genericos)
    if ea == eb and len(ea) > 2:
        return "parecido"
    if min(len(ka), len(kb)) >= 5 and difflib.SequenceMatcher(None, ka, kb).ratio() >= .86:
        return "parecido"
    pa, pb = ({x for x in re.split(r"[\s\-]+", simples(nome_proprio(n))) if x not in MINUSCULAS} for n in (a, b))
    if (pa < pb or pb < pa) and min(len(ea), len(eb)) > 3:  # 'Condomínio Vila Bella' dentro de 'Condomínio Horizontal Vila Bella'
        return "contido"
    return None


def outra_grafia(a, b, genericos=()):
    """O mesmo nome escrito de outro jeito (acento, letra trocada)? O termo genérico a mais ou a menos não conta."""
    if not a or not b or nome_proprio(a) == nome_proprio(b):
        return False
    if chave(a) == chave(b):
        return True
    ea, eb = especifico(a, genericos), especifico(b, genericos)
    return ea != eb and igual(a, b, genericos) == "parecido"


def forma(n):
    """O que está fora do padrão no nome, ou None."""
    if n is None:
        return None
    certo = nome_proprio(n)
    if certo is None:
        return f'nome: "{n}" não é nome'
    if re.search(r"[^\w\s\-'’.ºª()/]|_", n):
        return f'nome: "{n}" tem caractere estranho'
    if certo != n:
        return f'nome: "{n}" fora do padrão (por extenso, iniciais maiúsculas, sem espaço sobrando); esperado "{certo}"'
    if re.search(r"(^|\s)[A-Za-zÀ-ú]{1,4}\.(\s|$)", n):
        return f'nome: "{n}" tem abreviatura; escrever por extenso'
    if re.search(r"(.)\1\1", n) and not re.search(r"\bI{3}\b", n):
        return f'nome: "{n}" tem letra repetida três vezes'
    return None


def endereco(n):
    """É código de quadra, lote ou área pública, e não nome de lugar?"""
    return bool(ENDERECO.match(str(n or "").strip()))


def pelo_nome(n, par, modelo="2.0"):
    """[classe, tipo ou subfase] que o começo do nome sugere, ou None. Na Topo 1.4 o que não tem código vira nome local."""
    s = str(nome_proprio(n) or "").lower()
    r = next((v for k, v in par["compostos"].items() if k != "_leia" and s.startswith(k)), None) or par["genericos"].get(s.split(" ")[0]) if s else None
    return no_modelo(r, modelo, par)


def no_modelo(r, modelo, par):
    if r and modelo == "1.4":
        if r[0] == "L":
            return ["L", par["so_ficam_na_2"].get(str(r[1]), r[1])]
        if r[0] == "O" and "ocupação do solo" in r[1]:
            return ["L", 8]
    return r
