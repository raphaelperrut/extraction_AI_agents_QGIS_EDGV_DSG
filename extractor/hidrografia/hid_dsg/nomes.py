# -*- coding: utf-8 -*-
"""Nomes de curso d'água por extenso e atributos iniciais."""
import difflib
import re
import unicodedata

A_PREENCHER = 9999
MINUSCULAS = {"da", "de", "do", "das", "dos", "e", "em", "na", "no", "nas", "nos", "a", "o", "à", "ao", "às", "aos", "com", "para", "por", "ou"}
ABREVIADO = {"cor": "Córrego", "cór": "Córrego", "corr": "Córrego", "crg": "Córrego", "corrego": "Córrego", "r": "Rio", "rib": "Ribeirão", "ribeirao": "Ribeirão", "rch": "Riacho", "rcho": "Riacho",
             "ig": "Igarapé", "iga": "Igarapé", "igarape": "Igarapé", "lg": "Lagoa", "lga": "Lagoa", "arr": "Arroio", "aç": "Açude", "ac": "Açude",
             "rep": "Represa", "resv": "Reservatório", "cach": "Cachoeira", "i": "Ilha", "ver": "Vereda", "sang": "Sanga"}
VAZIOS = {"", "null", "none", "sem nome", "s/n", "sn", "não identificado", "nao identificado", "desconhecido", "-", "0"}


def nome_proprio(texto):
    """'CÓR. DA PRATA' -> 'Córrego da Prata'. Não corrige grafia nem inventa acento: isso é do agente. Vazio vira None."""
    t = unicodedata.normalize("NFC", re.sub(r"\s+", " ", str(texto or "").strip()))
    if t.lower() in VAZIOS:
        return None
    igual, saida = t == t.upper() or t == t.lower(), []
    for i, p in enumerate(t.split(" ")):
        chave = p.rstrip(".").lower()
        if i == 0 and chave in ABREVIADO and (p.endswith(".") or len(chave) > 1):
            saida.append(ABREVIADO[chave])
        elif i and chave in ("sto", "sta") and len(p) <= 4:
            saida.append({"sto": "Santo", "sta": "Santa"}[chave])
        elif i and p.lower() in MINUSCULAS:
            saida.append(p.lower())
        elif igual or p == p.lower():
            saida.append("-".join(x[:1].upper() + x[1:].lower() if x.lower() not in MINUSCULAS else x.lower() for x in p.split("-")))
        else:
            saida.append(p)
    return " ".join(saida)


REGIME = 0  # decisão do projeto: o regime é sempre gravado como 0 (desconhecido); uma imagem só não diz se o curso seca


def padrao(camada):
    """Valores iniciais de uma camada do modelo. O que tem de ser visto fica como 9999, para ninguém esquecer."""
    fixo = dict(visivel=1, justificativa_txt=2, posicao_rotulo=1, direcao_fixada=2, em_galeria_bueiro=2, hidrovia=2, limite_legal=97, limite_especial=2,
                em_litigio=2, regime=REGIME, situacao_em_poligono=1, sobreposto_transportes=2)
    return {a["nome"]: (fixo.get(a["nome"], A_PREENCHER) if a["obrigatorio"] else None) for a in camada["atributos"]}


OFICIAL = {"ana", "bho", "bho2017", "snirh", "ibge", "bcim", "bc250", "bc100", "bc25", "dnit", "snv", "oficial"}
SEM_NIVEL = {"imagem", "mdt", "regra", "padrao", "decisao", "calculada", "banco"}


def nivel(fonte):
    """Prioridade da fonte de um atributo: 4 operador, 3 dado oficial, 2 carta antiga do Exército, 1 dado não oficial, 0 o que não é fonte de dados (imagem, MDT, regra).

    Fonte que não se reconhece conta como não oficial.
    """
    t = re.findall(r"[a-z0-9]+", "".join(x for x in unicodedata.normalize("NFD", str(fonte or "").lower()) if not unicodedata.combining(x)))
    if not t or t[0] in SEM_NIVEL and not {"ibge", "ana", "dnit"} & set(t):
        return 0
    if t[0] == "operador":
        return 4
    if "nao" in t or "osm" in t or "openstreetmap" in t:
        return 1
    if {"carta", "cartas"} & set(t) and "ibge" not in t:
        return 2
    return 3 if OFICIAL & set(t) else 1


def chave(n):
    """Nome sem acento, espaço nem caixa, para comparar."""
    return "".join(x for x in unicodedata.normalize("NFD", str(n or "").lower()) if x.isalnum())


def forma(n):
    """Diz o que está fora do padrão no nome, ou None."""
    if n is None:
        return None
    certo = nome_proprio(n)
    if certo is None:
        return f'nome: "{n}" não é nome; deixar vazio'
    if certo != n:
        return f'nome: "{n}" fora do padrão (por extenso, iniciais maiúsculas); esperado "{certo}"'
    if re.search(r"[^\w\s\-'’.ºª()/]", n):
        return f'nome: "{n}" tem caractere estranho'
    return None


def parecidos(nomes):
    """Pares que podem ser o mesmo rio escrito de dois jeitos: [(menos usado, mais usado)]. nomes: Counter."""
    l, out = sorted(nomes), []
    for i, a in enumerate(l):
        for b in l[i + 1:]:
            if chave(a) == chave(b) or abs(len(a) - len(b)) <= 3 and difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio() >= 0.9:
                out.append((a, b) if nomes[a] <= nomes[b] else (b, a))
    return out
