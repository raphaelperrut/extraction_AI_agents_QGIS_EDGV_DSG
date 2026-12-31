"""Teste sem internet, sem QGIS e sem SAP: atualização dos agentes, escolha pela tarefa e modos de trabalho.

Uso: python testes/teste_sem_qgis.py
"""
import hashlib
import importlib
import io
import json
import sys
import tempfile
import zipfile
from pathlib import Path

AQUI = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(AQUI))
PK = next(p.parent.name for p in AQUI.glob("orq_*/repositorio.py"))
rep = importlib.import_module(PK + ".repositorio")
esc = importlib.import_module(PK + ".escolha")
orq = importlib.import_module(PK + ".orquestrador")


def pacote(nome, versao, extra=None):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr(f"{nome}/SKILL.md", f"---\nname: {nome}\ndescription: teste\n---\n")
        z.writestr(f"{nome}/LEIA-ME.md", f"Versão {versao}, 27/12/2026.\n")
        if extra:
            z.writestr(extra, "x")
    return b.getvalue()


class Nuvem:
    """GitHub de mentira: conta o que foi baixado."""

    def __init__(self):
        self.rel, self.zips, self.fora, self.baixou = [], {}, False, []

    def publica(self, grupo, sub, versao, dados=None, digest=None, **k):
        d = dados or pacote(rep.nome_da_skill(grupo, sub), versao)
        n = f"{grupo}_{sub}_v{versao}.zip"
        self.zips["https://x/" + n] = d
        self.rel.append(dict(tag_name=f"{grupo}-{sub}-v{versao}", draft=False, prerelease=False, assets=[
            dict(name=n, browser_download_url="https://x/" + n, digest=digest or "sha256:" + hashlib.sha256(d).hexdigest())]) | k)

    def __call__(self, url):
        if self.fora:
            raise OSError("sem internet")
        if "api.github.com" in url:
            return json.dumps(self.rel).encode()
        self.baixou.append(url.split("/")[-1])
        return self.zips[url]


def monta():
    base = Path(tempfile.mkdtemp())
    eu = base / "orquestrador-extracao"
    eu.mkdir()
    (eu / "SKILL.md").write_text("---\nname: orquestrador-extracao\n---\n", "utf-8")
    n = Nuvem()
    return base, n, rep.Repositorio("a/b", eu, n)


def teste_primeira_e_segunda_vez():
    base, n, r = monta()
    n.publica("extractor", "ferrovia", "0.1.0")
    n.publica("extractor", "ferrovia", "0.10.0")
    n.publica("extractor", "ferrovia", "0.9.0")
    n.publica("reviewer", "ferrovia", "0.3.0")
    n.publica("extractor", "toponimos", "0.1.0", draft=True)
    s = r.sincronizar("extractor")
    assert s["baixados"] == ["ferrovia 0.10.0"] and n.baixou == ["extractor_ferrovia_v0.10.0.zip"], s
    assert (base / "ferrovia" / "SKILL.md").exists()      # na mesma pasta do orquestrador
    s = r.sincronizar("extractor")
    assert s["em_dia"] == ["ferrovia 0.10.0"] and len(n.baixou) == 1, s
    assert r.sincronizar("reviewer")["baixados"] == ["revisor-ferrovia 0.3.0"]
    assert sorted(r.locais()) == ["ferrovia", "revisor-ferrovia"]


def teste_versao_nova_e_local_mais_nova():
    base, n, r = monta()
    n.publica("extractor", "limites", "0.1.0")
    r.sincronizar("extractor")
    n.publica("extractor", "limites", "0.2.0")
    s = r.sincronizar("extractor")
    assert s["atualizados"] == ["limites 0.1.0 -> 0.2.0"], s
    assert (r.eu / ".anteriores" / "limites_v0.1.0" / "SKILL.md").exists()
    (base / "limites" / "LEIA-ME.md").write_text("Versão 0.3.0", "utf-8")
    s = r.sincronizar("extractor")
    assert s["em_dia"] == ["limites 0.3.0"] and len(n.baixou) == 2, s


def teste_defeitos():
    base, n, r = monta()
    n.publica("extractor", "limites", "0.1.0")
    r.sincronizar("extractor")
    # zip de outro agente na release: fica o que já funcionava
    n.publica("extractor", "limites", "0.2.0", pacote("ferrovia", "0.2.0"))
    n.publica("extractor", "ferrovia", "0.1.0", digest="sha256:00")
    n.publica("extractor", "vegetacao", "0.1.0", pacote("vegetacao", "0.1.0", "../fora.txt"))
    n.publica("extractor", "edificacao", "0.2.0", pacote("edificacao", "0.1.0"))
    n.publica("extractor", "edificacao", "0.1.0")
    s = r.sincronizar("extractor")
    assert len(s["problemas"]) == 4, s
    assert s["na_pasta"] == {"limites": "0.1.0", "edificacao": "0.1.0"}, s
    assert not (base.parent / "fora.txt").exists() and not (base / "fora.txt").exists()
    assert not list(base.glob(".*baixando"))
    n.fora = True
    s = r.sincronizar("extractor")
    assert s["na_pasta"] == {"limites": "0.1.0", "edificacao": "0.1.0"} and s["problemas"], s


def teste_orquestrador_novo_so_avisa():
    base, n, r = monta()
    n.publica("extractor", "orquestrador", "0.2.0", pacote("orquestrador-extracao", "0.2.0"))
    s = r.sincronizar("extractor", minha_versao="0.1.0")
    assert "0.2.0" in s["orquestrador_novo"] and not n.baixou, s
    assert "orquestrador_novo" not in r.sincronizar("extractor", minha_versao="0.2.0")


OFICIAIS = {
    "Extração de Ferrovia": "ferrovia", "Extração da Hidrografia e Altimetria": "hidrografia",
    "Extração de Elemento Hidrográfico": "hidrografia", "Extração de Topônimos": "toponimos",
    "Extração de Vias de Deslocamento": "via-deslocamento", "Extração de Área sem Dados": "limites",
    "Extração de Limites": "limites", "Extração de Interseção de Hidrografia e Transporte": "intersecao",
    "Extração de Área Edificada": "area-edificada", "Extração de Edificação": "edificacao",
    "Extração de Vegetação": "vegetacao", "Extração de Planimetria": "planimetria", "Verificação Final": "verificacao-final"}


def _locais():
    return {n: dict(versao="1.0.0", pasta="/x/" + n, descricao="") for s in set(OFICIAIS.values()) for n in (s, "revisor-" + s)}


def _t(nome, etapa, **k):
    return dict(subfase=nome, tipo_etapa_id=etapa, tipo_fase_id=1, escala=25000) | k


def teste_escolha():
    loc = _locais()
    for nome, slug in OFICIAIS.items():
        for etapa, papel, quer in ((1, "extracao", [(slug, "executor")]), (3, "extracao", [(slug, "corretor")]),
                                   (4, "extracao", [("revisor-" + slug, "revisor"), (slug, "corretor")]),
                                   (2, "revisao", [("revisor-" + slug, "revisor")]), (5, "revisao", [("revisor-" + slug, "revisor")])):
            e = esc.escolher(_t(nome, etapa), papel, loc)
            assert [(a["nome"], a["funcao"]) for a in e["agentes"]] == quer, (nome, etapa, e)
            outro = "revisao" if papel == "extracao" else "extracao"
            assert "erro" in esc.escolher(_t(nome, etapa), outro, loc)


def teste_nao_improvisa():
    loc = _locais()
    assert "erro" in esc.escolher(_t("Extração de Ferrovia", 1, tipo_fase_id=3), "extracao", loc)
    assert "erro" in esc.escolher(_t("Extração de Ferrovia", 1, escala=100000), "extracao", loc)
    assert "erro" in esc.escolher(_t("Extração de Trafegabilidade", 1), "extracao", loc)
    assert "erro" in esc.escolher(_t("Extração de Ferrovia", 9), "extracao", loc)
    del loc["ferrovia"]
    assert esc.escolher(_t("Extração de Ferrovia", 3), "extracao", loc)["faltam"]
    # sem o agente certo na pasta, não pode servir um de nome parecido
    del loc["area-edificada"]
    assert esc.escolher(_t("Extração de Área Edificada", 1), "extracao", loc)["faltam"][0][1] == "area-edificada"
    # agente publicado depois deste orquestrador: achado pelo nome da pasta
    loc["ponto-cotado"] = dict(versao="1.0.0", pasta="/x/ponto-cotado", descricao="")
    assert esc.escolher(_t("Extração de Ponto Cotado", 1), "extracao", loc)["subfase"] == "ponto-cotado"


class Sistema:
    """SAP de mentira: uma fila de tarefas."""

    def __init__(self, n):
        self.fila, self.em = list(range(1, n + 1)), None

    def atual(self):
        return self.em and dict(dados=dict(atividade=dict(id=self.em)))

    def iniciar_proxima(self):
        self.em = self.fila.pop(0) if self.fila else None
        return self.atual()

    def resumo(self, p):
        i = p["dados"]["atividade"]["id"]
        return dict(id=i, nome=f"Tarefa {i}", projeto="P", lote="L", **_t("Extração de Ferrovia", 1 if orq.PAPEL["papel"] == "extracao" else 2))

    def finalizar(self, obs):
        self.em = None
        return dict(sem_correcao=False)

    def carregada(self, i):
        return True

    def avisos(self):
        return []

    def devolver_janelas(self):
        pass


def teste_modos():
    base, _, r = monta()
    r.locais = _locais
    s = Sistema(5)

    def abre():
        o = orq.Orquestrador(base / "trabalho", r)
        o._sap, o._conferir = s, lambda t: dict(pendencias=[], flags={})
        return o
    o = abre()
    # padrão: a primeira vem sem pergunta; a segunda, só com o sim, mesmo em sessão nova
    assert o.pedir_tarefa()["tarefa"]["id"] == 1
    assert "pergunte" in o.finalizar()["proximo"]
    assert "Pergunte" in o.pedir_tarefa()["erro"] and "Pergunte" in abre().pedir_tarefa()["erro"] and s.em is None
    assert o.pedir_tarefa(autorizado=True)["tarefa"]["id"] == 2
    assert o.pedir_tarefa()["tarefa"]["id"] == 2      # retomar a que está em execução não pede sim
    # acompanhado: pergunta também antes de finalizar
    o.configurar("acompanhado")
    assert "erro" in o.finalizar() and s.em == 2
    assert "finalizada" in o.finalizar(autorizado=True) and "erro" in o.pedir_tarefa()
    # autônomo: só liga a pedido; vai até o fim da fila, mesmo que a sessão caia
    assert "erro" in o.configurar("autonomo") and o.est["modo"] == "acompanhado"
    o.configurar("autonomo", autorizado=True)
    for i in (3, 4, 5):
        o = abre()
        assert o.pedir_tarefa()["tarefa"]["id"] == i
        o.finalizar()
    assert o.pedir_tarefa()["tarefa"] is None
    assert [t["modo"] for t in o.historico()["tarefas"]] == ["padrao", "acompanhado"] + ["autonomo"] * 3
    assert o.encerrar()["modo"].startswith("padrao")
    # estado gravado pela 0.1.0
    o._arq.write_text('{"modo": "automatico"}', "utf-8")
    assert abre().est["modo"] == "padrao"


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("teste_"):
            f()
            print("ok", n)
