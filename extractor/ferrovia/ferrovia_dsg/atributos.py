# -*- coding: utf-8 -*-
"""Tradução dos insumos (DNIT, OpenStreetMap) para a ferrovia da EDGV Topo."""
import difflib
import re
import unicodedata

NAO_APLICA = 97
A_PREENCHER = 9999

# railway do OSM -> tipo_ferrovia. VLT como bonde e monotrilho como metrô: aproximação do conversor oficial OSM -> Topo 2.0 da DSG.
TIPO_OSM = {"rail": 7, "narrow_gauge": 7, "preserved": 7, "disused": 7, "light_rail": 5, "tram": 5, "subway": 8, "monorail": 8}
PLANEJADA = {"proposed", "planned"}
REMOVIDA = {"abandoned", "razed", "dismantled", "demolished", "removed"}
# linha que só existe no papel, escrita em qualquer campo de qualquer fonte
PAPEL = re.compile(r"\b(planejad|projetad|em projeto|propost|em estudo|estudos?\b|futur|a construir|n[ãa]o constru|previst|planned|proposed)", re.I)
OBRA = re.compile(r"\b(em constru|em implanta|em obra|obras?\b|under construction)", re.I)
BITOLA_MM = {1000: "metrica", 1435: "internacional", 1600: "larga"}
BITOLA = {("metrica",): 1, ("internacional",): 2, ("larga",): 3, ("internacional", "metrica"): 4, ("larga", "metrica"): 5, ("internacional", "larga"): 6}
# No Brasil, "mista" do DNIT é métrica com larga: não há bitola internacional na malha concedida.
BITOLA_DNIT = {"metrica": 1, "internacional": 2, "standard": 2, "larga": 3, "mista": 5}
MINUSCULAS = {"da", "de", "do", "das", "dos", "e", "em", "na", "no", "nas", "nos", "a", "o", "à", "ao", "às", "aos"}


def sem_acento(t):
    return "".join(c for c in unicodedata.normalize("NFD", str(t or "")) if not unicodedata.combining(c)).lower()


def chave(t):
    """Nome sem acento, sem 'linha', 'ramal' e partículas, para comparar fontes."""
    p = re.findall(r"[a-z0-9]+", sem_acento(t))
    return " ".join(x for x in p if x not in {"linha", "de", "do", "da", "dos", "das", "e", "ferrovia", "estrada", "ferro"})


def parecido(a, b):
    """Semelhança de 0 a 1. A mesma linha escrita da outra ponta (Roca Sales-Passo Fundo, Passo Fundo-Roca Sales) conta como igual."""
    x, y = chave(a), chave(b)
    if not x or not y:
        return 0.0
    m = re.match(r"\s*(linha|ramal|ferrovia)?\s*(.+?)\s*-\s*(.+?)\s*$", str(b), re.I)
    volta = chave(f"{m.group(1) or ''} {m.group(3)}-{m.group(2)}") if m else y
    return max(difflib.SequenceMatcher(None, x, k).ratio() for k in (y, volta))


def nome_proprio(texto):
    """Nome com iniciais maiúsculas, partículas minúsculas e hífen de trajeto sem espaços. Vazio vira None."""
    t = unicodedata.normalize("NFC", re.sub(r"\s+", " ", str(texto or "").strip()))
    if not t or t.upper() in {"NULL", "NONE", "SEM NOME", "S/N", "SN"}:
        return None
    t = re.sub(r"\s+[-–?]\s+", "-", t)
    todo_igual = t == t.upper() or t == t.lower()
    saida = []
    for i, p in enumerate(t.split(" ")):
        if i > 0 and p.lower() in MINUSCULAS:
            saida.append(p.lower())
        elif p.lower() == "km":
            saida.append("km")
        elif re.search(r"\d", p) or not (todo_igual or p == p.lower()):
            saida.append(p)
        else:
            saida.append("-".join(x[:1].upper() + x[1:].lower() for x in p.split("-")))
    return " ".join(saida)


def nome_linha(texto):
    """'Bauru - Corumbá' (DNIT) -> 'Linha Bauru-Corumbá'; 'Ramal de Ponta Porã' fica."""
    n = nome_proprio(texto)
    if n and "-" in n and not re.match(r"(Linha|Ramal|Sub-Ramal|Alça|Ligação|Contorno|Variante|Tronco|Ferrovia|Estrada|Segregação|CPTM)\b", n, re.I):
        n = "Linha " + n
    return n


def bitola_osm(texto):
    mm = [int(x) for x in re.findall(r"\d{3,4}", str(texto or ""))]
    if not mm:
        return None
    if any(x not in BITOLA_MM for x in mm):
        return 0
    return BITOLA.get(tuple(sorted({BITOLA_MM[x] for x in mm})), 0)


def bitola_dnit(texto):
    return BITOLA_DNIT.get(sem_acento(texto).strip())


def condicao(tags):
    """O que a fonte diz da linha: usar, planejada, obra, removida ou fora. Devolve (condição, motivo)."""
    rw = str(tags.get("railway") or "")
    for k, v in tags.items():
        if k.split(":")[0] in PLANEJADA and k.split(":")[-1] == "railway" and v != "no" and rw not in TIPO_OSM:
            return "planejada", f"{k}={v}"
    if rw in PLANEJADA:
        return "planejada", f"railway={rw}"
    for k in ("name", "official_name", "description", "note", "situacao"):
        if rw in TIPO_OSM | dict.fromkeys(("construction", "")) and PAPEL.search(str(tags.get(k) or "")):
            return "planejada", f"{k}: {tags[k]}"
    if rw == "construction" or tags.get("construction:railway") and rw not in TIPO_OSM:
        alvo = tags.get("construction") or tags.get("construction:railway")
        return ("obra", "railway=construction") if alvo in TIPO_OSM or alvo in (None, "yes") else ("fora", "")
    if rw in REMOVIDA:
        return "removida", f"railway={rw}"
    if rw not in TIPO_OSM or tags.get("area") == "yes" or tags.get("roller_coaster"):
        return "fora", ""
    return "usar", ""


def padrao(modelo, tipo=7):
    """Valores iniciais. Diferente do botão da DSG, eletrificada e bitola começam 'a preencher', para ninguém esquecer."""
    a = dict(nome=None, tipo=tipo, situacao_fisica=3, posicao_relativa=2, nr_linhas=1, eletrificada=A_PREENCHER, bitola=A_PREENCHER, em_arruamento=2,
             jurisdicao=0, administracao=0, concessionaria=None, tipo_elemento_viario=NAO_APLICA, nome_elemento_viario=None,
             material_construcao_elemento_viario=NAO_APLICA, texto_edicao=None, visivel=1, limite_legal=NAO_APLICA, limite_especial=2, em_litigio=2)
    nomes = {x["nome"] for x in modelo["atributos"]}
    a.update({n: None for n in nomes if n not in a})
    return {k: v for k, v in a.items() if k in nomes}


def empresa_osm(tags, tabela):
    """Concessionária pelo ramo ou operador do OSM: 'Rumo S/A' sozinho é o grupo, não a concessão."""
    t = " ".join(str(tags.get(k) or "") for k in ("branch", "operator", "network", "name")).lower()
    for cod, x in tabela.items():
        if isinstance(x, dict) and x.get("nome") and any(re.search(rf"\b{re.escape(p)}\b", t) for p in x["osm"]):
            return x["nome"]
    return None


def do_osm(tags, modelo, tabela):
    """tags do OSM -> (atributos, fonte de cada um, extras)."""
    rw = tags.get("railway")
    a = padrao(modelo, TIPO_OSM.get(rw, 7))
    f = {k: "padrao" for k in a}
    f["tipo"] = "osm"

    def poe(k, v, fonte="osm"):
        a[k], f[k] = v, fonte
    if rw == "disused" or tags.get("disused") == "yes":
        poe("situacao_fisica", 1)
    nome = nome_proprio(tags.get("official_name")) or nome_proprio(tags.get("name"))
    if nome:
        poe("nome", nome)
    b = bitola_osm(tags.get("gauge"))
    if b is not None:
        poe("bitola", b)
    e = tags.get("electrified")
    if e:
        poe("eletrificada", 2 if e == "no" else 1)
    if tags.get("ownership") == "national" or "federal" in str(tags.get("owner", "")).lower() or "união" in str(tags.get("owner", "")).lower():
        poe("jurisdicao", 1)
    emp = empresa_osm(tags, tabela)
    if emp:
        poe("concessionaria", emp)
        poe("administracao", 7)
    if tags.get("bridge") not in (None, "no"):
        poe("tipo_elemento_viario", 302 if tags["bridge"] == "viaduct" else 203)
        a["material_construcao_elemento_viario"] = 0
        poe("posicao_relativa", 3)
        if nome_proprio(tags.get("bridge:name")):
            poe("nome_elemento_viario", nome_proprio(tags["bridge:name"]))
    elif tags.get("tunnel") not in (None, "no"):
        poe("tipo_elemento_viario", 101)
        a["material_construcao_elemento_viario"] = 0
        poe("posicao_relativa", 6)
        if nome_proprio(tags.get("tunnel:name")):
            poe("nome_elemento_viario", nome_proprio(tags["tunnel:name"]))
    t = re.match(r"\d+", str(tags.get("tracks") or ""))
    extras = dict(osm_railway=rw, servico=tags.get("service"), uso=tags.get("usage"), ramo=tags.get("branch"),
                  nomes=[x for x in (tags.get("official_name"), tags.get("name"), tags.get("old_name"), tags.get("description")) if x],
                  trilhas=int(t.group(0)) if t else 1)
    if tags.get("construction") or tags.get("proposed"):
        extras["suspeita"] = "a fonte traz a linha como pronta, mas guarda marca de obra ou projeto"
    return a, f, extras


def coerencia(a):
    """Ajusta campos dependentes para obedecer às regras oficiais de atributação."""
    a = dict(a)
    t = a.get("tipo")
    if t in (6, 7, 8):
        a["em_arruamento"] = 2
    if t == 8:
        a["eletrificada"] = 1
    if a.get("administracao") != 7:
        a["concessionaria"] = None
    ev = a.get("tipo_elemento_viario")
    if ev == NAO_APLICA:
        a.update(nome_elemento_viario=None, material_construcao_elemento_viario=NAO_APLICA)
    elif ev not in (None, A_PREENCHER) and a.get("material_construcao_elemento_viario") == NAO_APLICA:
        a["material_construcao_elemento_viario"] = 0
    if ev in (101, 102):
        a["posicao_relativa"] = 6
    return a
