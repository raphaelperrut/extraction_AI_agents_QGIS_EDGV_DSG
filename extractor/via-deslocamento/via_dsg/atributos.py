# -*- coding: utf-8 -*-
"""Tradução dos insumos para a via de deslocamento da EDGV Topo."""
import re
import unicodedata

NAO_APLICA = 97
A_PREENCHER = 9999

# highway -> tipo_via_deslocamento. None = decidir pela imagem.
TIPO_FONTE = {
    "motorway": 2, "trunk": 2, "primary": 5, "secondary": 5, "tertiary": 5, "unclassified": 5,
    "residential": 5, "living_street": 5, "road": 5, "busway": 5, "track": 3, "path": 6, "bridleway": 6,
}
# Não são via de deslocamento nesta subfase (calçada, ciclovia, escada, estacionamento)
FORA = {"footway", "cycleway", "steps", "corridor", "elevator", "platform", "construction", "proposed",
            "raceway", "bus_stop", "rest_area", "services", "razed", "abandoned"}
SERVICO_FORA = {"parking_aisle", "driveway", "drive-through", "emergency_access"}
PAVIMENTADO = {"paved", "asphalt", "concrete", "concrete:plates", "concrete:lanes", "chipseal", "bricks"}
CALCADO = {"paving_stones", "sett", "cobblestone", "unhewn_cobblestone", "paving_stones:lanes"}
PRIMARIO = {"gravel", "fine_gravel", "compacted", "pebblestone"}
LEITO = {"unpaved", "ground", "dirt", "earth", "sand", "grass", "mud", "clay"}

UFS = "AC AL AM AP BA CE DF ES GO MA MG MS MT PA PB PE PI PR RJ RN RO RR RS SC SE SP TO".split()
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


# só palavras que, em nome de rua, têm uma única grafia; as demais o agente confere
ACENTOS = {A_.upper().translate(str.maketrans("ÁÀÂÃÉÊÍÓÔÕÚÜÇ", "AAAAEEIOOOUUC")): A_.upper() for A_ in (
    "praça Açaí José Antônio república Goiás Paraná Amapá Ceará Piauí Rondônia Espírito América Brasília Júlio Júlia Getúlio túnel África Jerusalém "
    "aliança esperança lembrança bonança confiança segurança criança Bragança saúde Tatuapé Itaú Macaé Tapajós Tupã Ivaí Cuiabá Corumbá Maringá Porã Jacareí "
    "Guarujá Paranaguá Iguaçu Araxá Mossoró Macapá Maceió Chapecó Niterói Belém Santarém água águas paraíso três avó século período "
    "André Fátima Lúcia Mônica Verônica Ângela Ângelo Angélica Cecília Sônia Tânia Patrícia Inês César Hélio Célio Nélio Flávio Flávia Otávio Cláudio Cláudia "
    "Jânio Eugênio Eugênia Armênio Virgílio Emílio Emília Basílio Dionísio Anísio Aluísio Maurício Fábio Fabrício Inácio Horácio Bonifácio Lúcio Márcio Márcia "
    "Tarcísio Sérgio Álvaro Álvares Bárbara Félix Moisés Jerônimo Gerônimo Lázaro Leônidas Leôncio Plácido Plínio Tomé Thomé Isaías Nazaré Josué Noé Salomé "
    "Rogério Silvério Vitória Glória Osório Honório Gregório Vitório Mário Hilário Januário Célia Lídia Amélia Natália Júnior Vinícius Antártica "
    "petróleo açúcar açaí acácia acácias orquídea orquídeas camélia camélias hortênsia hortênsias magnólia magnólias lírio lírios ipê ipês jatobá jatobás cajá ingá araçá "
    "Amazônia Amazônica Bolívia Colômbia Itália Argélia Austrália Áustria Bélgica Grécia Índia Rússia Suécia Suíça México Panamá Canadá Líbano Escócia Polônia "
    "mártires heróis polícia exército aeronáutica médico médicos pública público agrícola indústria comércio príncipe cônego cônsul córrego várzea "
    "independência Guimarães Magalhães cemitério território rosário ginásio município colônia São João Capitão Maranhão Conceição Assunção Sebastião Cristóvão Barão estação aviação Japão ação nação").split()}
NAO_AO = {"AO", "CACAO", "MACAO", "BILBAO", "CURACAO", "NICOLAO", "LAO"}


def _acento(p):
    """Acento de uma palavra que veio sem ele, só quando a terminação não deixa dúvida."""
    u = p.upper()
    if u in ACENTOS:
        return ACENTOS[u]
    if not u.isascii() or not u.isalpha() or len(u) < 4:
        return p
    if u.endswith("OPOLIS"):
        return u[:-6] + "ÓPOLIS"
    if re.search(r"[AEIOUNRP]COES$", u):
        return u[:-4] + "ÇÕES"
    if re.search(r"[AEIOUNRP]CAO$", u) and len(u) > 5 and u not in NAO_AO:
        return u[:-3] + "ÇÃO"
    if u.endswith("AO") and u not in NAO_AO:
        return u[:-2] + "ÃO"
    if u.endswith(("ENCIA", "ANCIA")):
        return u[:-5] + ("ÊNCIA" if u.endswith("ENCIA") else "ÂNCIA")
    return p


def nome_proprio(texto):
    """Nome por extenso, com iniciais maiúsculas e partículas minúsculas. Vazio vira None.

    Não corrige ortografia nem inventa acento: isso é do agente (e do corretor do DSGTools).
    """
    t = unicodedata.normalize("NFC", re.sub(r"\s+", " ", str(texto or "").strip()))
    t = re.sub(rf"\b(BR|(?:(?<=rodovia )|(?<=estrada )|^)(?:{'|'.join(UFS)}))[ \-]?(\d{{3}})\b", lambda m: f"{m[1]}-{m[2]}".upper(), t, flags=re.I)  # "Rodovia Br 163" -> "Rodovia BR-163"
    if not t or t.upper() in {"NULL", "NONE", "S/N", "SN", "NÃO IDENTIFICADO"} or re.search(r"\bSEM (DENOMINA|NOME\b)", t.upper()):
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
        elif i > 0 and p in ("A", "E", "O") and (i == len(partes) - 1 or not todo_igual):
            saida.append(p)  # "Rua A": a letra é o nome; "Rua José A Barbosa": é inicial
        elif i > 0 and p.lower() in MINUSCULAS:
            saida.append(p.lower())
        elif ROMANO.match(p.upper()) and i > 0 and (len(p) > 1 or p == "I" or p.upper() in "VX"):
            saida.append(p.upper())
        elif re.search(r"\d", p) or p.upper() in {"NS", "EW", "NE", "NW", "SE", "SW"} and re.match(r"\d", (partes + [""])[i + 1]):  # "Rua NS 5"
            saida.append(p.upper() if p.isalpha() or re.match(r"[A-Za-z]{2}-\d{3}$", p) else p)
        elif todo_igual or p == p.lower():
            saida.append("-".join(x[:1].upper() + x[1:].lower() if x.lower() not in MINUSCULAS else x.lower() for x in p.split("-")))
        else:
            saida.append(p)
    return " ".join(saida)


def siglas(texto):
    """'BR 262/060; MS-080' -> ['BR-060', 'BR-262', 'MS-080'] (federais primeiro)."""
    t, out, uf = str(texto or "").upper(), [], None
    for m in re.finditer(r"([A-Z]{2,4})?[\s\-/]*(\d{3})(?!\d)", t):
        if m.group(1):
            uf = m.group(1) if m.group(1) in UFS + ["BR"] else None
        if uf:
            out.append(f"{uf}-{m.group(2)}")
    return sorted(set(out), key=lambda s: (not s.startswith("BR"), s))


def padrao(modelo, tipo=5):
    """Valores iniciais por tipo, os mesmos dos botões do menu oficial da DSG."""
    a = dict(tipo=tipo, nome=None, revestimento=A_PREENCHER, trafego=1, nr_faixas="2", nr_pistas="1", canteiro_divisorio=2,
             situacao_fisica=3, jurisdicao=0, sigla=None, administracao=0, concessionaria=None,
             tipo_elemento_viario=NAO_APLICA, nome_elemento_viario=None, posicao_pista_elemento_viario=NAO_APLICA,
             material_construcao_elemento_viario=NAO_APLICA, texto_edicao=None, visivel=1, ordem_simbologia=None)
    if tipo in (3, 6):
        a.update(revestimento=1, trafego=2, nr_faixas="1")
    nomes = {x["nome"] for x in modelo["atributos"]}
    if "limite_legal" in nomes:
        a.update(limite_legal=NAO_APLICA, limite_especial=2, em_litigio=2)
    return {k: v for k, v in a.items() if k in nomes}


NOME_DE_OBRA = re.compile(r"^(Túnel|Viaduto|Ponte|Pontilhão|Elevado|Passagem|Complexo Viário)\b")


def medida(texto):
    """'4.5', '4,5 m', '30 t' -> número. Qualquer outra coisa (default, none, pés) -> None."""
    m = re.fullmatch(r"\s*(\d+(?:[.,]\d+)?)\s*(m|t)?\s*", str(texto or ""))
    return float(m.group(1).replace(",", ".")) if m else None


def sem_acento(texto):
    return "".join(x for x in unicodedata.normalize("NFD", str(texto).lower()) if not unicodedata.combining(x))


def com_acento(texto):
    """Nome das faces do IBGE, que vem em maiúsculas e sem acento: devolve o acento das palavras em que ele é certo."""
    return " ".join(_acento(p) for p in str(texto or "").split())


def das_etiquetas(tags, modelo, fonte):
    """Etiquetas no formato highway/name/ref (montar_rede traduz os campos da base) -> (atributos, fontes, extras) ou None se não for via."""
    hw = tags.get("highway", "")
    base = hw[:-5] if hw.endswith("_link") else hw
    if hw in FORA or not hw or tags.get("area") == "yes":
        return None
    if hw == "service" and (tags.get("service") in SERVICO_FORA or tags.get("access") in ("private", "no")):
        return None
    if hw == "pedestrian":
        return None  # calçadão é outra classe do menu da DSG
    refs = [] if hw.endswith("_link") else siglas(tags.get("ref"))  # alça não leva a sigla da rodovia
    tipo = TIPO_FONTE.get(base, 5)
    if tipo == 5 and refs:
        tipo = 2
    a = padrao(modelo, tipo)
    f = {k: "padrao" for k in a}
    f["tipo"] = fonte
    if hw.endswith("_link") and any(x["nome"] == "tipo" and "7" in x["valores"] for x in modelo["atributos"]):
        a["tipo"] = 7
    nome = nome_proprio(tags.get("name"))
    if nome:
        a["nome"], f["nome"] = nome, fonte
    s = tags.get("surface", "")
    if tipo not in (3, 6):
        for grupo, cod in ((PAVIMENTADO, 3), (CALCADO, 4), (PRIMARIO, 2), (LEITO, 1)):
            if s in grupo:
                a["revestimento"], f["revestimento"] = cod, fonte
    if refs and tipo == 2:
        a["sigla"], f["sigla"] = ";".join(refs), fonte
        a["jurisdicao"] = 1 if refs[0].startswith("BR") else 2
        f["jurisdicao"] = fonte
    extras = dict(classe_fonte=hw, mao_unica=tags.get("oneway") in ("yes", "1", "true") and tags.get("junction") not in ("roundabout", "circular"),
                  rotatoria=tags.get("junction") in ("roundabout", "circular"))
    faixas = re.match(r"\d+", str(tags.get("lanes", "")))
    if faixas and tipo not in (3, 6):
        a["nr_faixas"], f["nr_faixas"] = faixas.group(0), fonte
        extras["faixas_fonte"] = int(faixas.group(0))
    if tags.get("bridge") not in (None, "no"):
        a.update(tipo_elemento_viario=302 if tags["bridge"] == "viaduct" else 203, material_construcao_elemento_viario=0)
        f["tipo_elemento_viario"] = fonte
    elif tags.get("tunnel") in ("yes", "avalanche_protector"):
        a.update(tipo_elemento_viario=101, material_construcao_elemento_viario=0)
        f["tipo_elemento_viario"] = fonte
    elif tags.get("ford") in ("yes", "stepping_stones"):
        a.update(tipo_elemento_viario=401, material_construcao_elemento_viario=NAO_APLICA)
        f["tipo_elemento_viario"] = fonte
    if a["tipo_elemento_viario"] in (101, 203, 302):
        da_obra = nome_proprio(tags.get("tunnel:name") or tags.get("bridge:name"))
        if nome and NOME_DE_OBRA.match(nome):  # a fonte troca o nome da via pelo da obra: o da via vem do trecho vizinho
            da_obra = da_obra or nome
            outro = nome_proprio(re.sub(r"\s*\(.*\)", "", tags.get("alt_name") or ""))
            if outro and not NOME_DE_OBRA.match(outro):
                a["nome"], f["nome"] = outro, fonte
            else:
                a["nome"], f["nome"], extras["sem_nome_da_via"] = None, "padrao", True
        if da_obra:
            a["nome_elemento_viario"], f["nome_elemento_viario"] = da_obra, fonte
        # medidas da obra, que só a Topo 2.0 guarda na via
        ponte = a["tipo_elemento_viario"] != 101
        for k, v in (("gabarito_vertical", None if ponte else tags.get("maxheight")), ("largura", tags.get("bridge:width") if ponte else None),
                     ("carga_suport_maxima", tags.get("maxweight") if ponte else None)):
            if medida(v) and any(x["nome"] == k for x in modelo["atributos"]):
                a[k], f[k] = medida(v), fonte
    return a, f, extras


def coerencia(a):
    """Ajusta campos dependentes para obedecer às regras oficiais de atributação."""
    a = dict(a)
    t = a.get("tipo")
    if t in (3, 6):
        a.update(revestimento=1, trafego=2, nr_faixas="1", nr_pistas="1", canteiro_divisorio=2, situacao_fisica=3)
    if t in (3, 5, 6):
        a.update(jurisdicao=0, administracao=0)
    if a.get("jurisdicao") not in (1, 2):
        a["sigla"] = None
    if a.get("administracao") != 7:
        a["concessionaria"] = None
    if t in (4, 5):
        a["trafego"] = 1
    if a.get("canteiro_divisorio") == 1 and int(a.get("nr_pistas") or 1) < 2:
        a["nr_pistas"] = "2"
    ev = a.get("tipo_elemento_viario")
    if ev == NAO_APLICA:
        a.update(nome_elemento_viario=None, posicao_pista_elemento_viario=NAO_APLICA, material_construcao_elemento_viario=NAO_APLICA)
    elif ev not in (None, A_PREENCHER):
        dupla = int(a.get("nr_pistas") or 1) > 1
        if dupla and a.get("posicao_pista_elemento_viario") not in (12, 13):
            a["posicao_pista_elemento_viario"] = 12
        if not dupla:
            a["posicao_pista_elemento_viario"] = NAO_APLICA
        if ev == 401:
            a["material_construcao_elemento_viario"] = NAO_APLICA
        elif a.get("material_construcao_elemento_viario") == NAO_APLICA:
            a["material_construcao_elemento_viario"] = 0
    for k in ("nr_faixas", "nr_pistas"):
        if a.get(k) is not None:
            a[k] = str(a[k])
    return a
