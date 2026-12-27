"""Da tarefa recebida no SAP para o agente especializado."""
import json
import re
import unicodedata
from pathlib import Path

from .repositorio import nome_da_skill

REGRAS = json.loads((Path(__file__).parent / "dados" / "subfases.json").read_text("utf-8"))
ETAPAS = {1: "Execução", 2: "Revisão", 3: "Correção", 4: "Revisão/Correção", 5: "Revisão final"}
# quem faz cada etapa: o orquestrador e, em ordem, os agentes que ele usa
QUEM = {1: ("extracao", [("extractor", "executor")]),
        2: ("revisao", [("reviewer", "revisor")]),
        3: ("extracao", [("extractor", "corretor")]),
        4: ("extracao", [("reviewer", "revisor"), ("extractor", "corretor")]),
        5: ("revisao", [("reviewer", "revisor")])}


def plano(t):
    return "".join(c for c in unicodedata.normalize("NFD", (t or "").lower()) if not unicodedata.combining(c))


def subfase_para_agente(nome, pastas=()):
    """pastas: subfases que têm agente na pasta. Agente novo, sem regra, é achado pelo nome da pasta."""
    n = plano(nome)
    regra = next((agente for termo, agente in REGRAS["regras"] if re.search(rf"\b(?:{termo})", n)), None)
    if regra in pastas:
        return regra
    bons = [p for p in pastas if all(re.search(rf"\b{re.escape(x[:7])}", n) for x in p.split("-"))
            and (regra is None or regra.startswith(p) or p.startswith(regra))]
    return bons[0] if len(bons) == 1 else regra


def escolher(tarefa, papel, locais, agente=None):
    """Devolve quem faz a tarefa, ou por que ela não pode ser feita aqui."""
    et = tarefa["tipo_etapa_id"]
    if et not in QUEM:
        return dict(erro=f"Etapa {et} do SAP não é conhecida.")
    dono, usa = QUEM[et]
    if dono != papel:
        outro = {"extracao": "orquestrador-extracao", "revisao": "orquestrador-revisao"}[dono]
        return dict(erro=f"A tarefa é de {ETAPAS[et]}, que cabe ao {outro}. Não faça nem finalize: avise o operador que o perfil deste agente no SAP recebeu etapa que não é dele.", outro=outro)
    if tarefa["tipo_fase_id"] != REGRAS["fase_de_extracao"]:
        return dict(erro=f"A subfase \"{tarefa['subfase']}\" não é da fase de Extração. Não há agente para ela: avise o operador.")
    if tarefa["escala"] and int(tarefa["escala"]) != REGRAS["escala"]:
        return dict(erro=f"A tarefa é na escala 1:{tarefa['escala']} e os agentes usam os mínimos de 1:{REGRAS['escala']}. Avise o operador.")
    pastas = sorted({n.removeprefix("revisor-") for n in locais if not n.startswith("orquestrador-")})
    sub = agente or subfase_para_agente(tarefa["subfase"], pastas)
    if not sub:
        return dict(erro=f"Não sei que agente faz \"{tarefa['subfase']}\". Leia as descrições em `agentes` e, se um deles servir sem dúvida, chame escolher(agente=\"...\", motivo=\"...\"). Senão, avise o operador.",
                    agentes={n: a["descricao"] for n, a in locais.items()})
    lista, faltam = [], []
    for grupo, funcao in usa:
        nome = nome_da_skill(grupo, sub)
        a = locais.get(nome)
        if a:
            lista.append(dict(nome=nome, funcao=funcao, versao=a["versao"], roteiro=str(Path(a["pasta"]) / "SKILL.md")))
        else:
            faltam.append((grupo, sub, nome))
    return dict(subfase=sub, agentes=lista, faltam=faltam)
