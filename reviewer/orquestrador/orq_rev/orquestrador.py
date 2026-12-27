"""Orquestrador: recebe a tarefa do SAP, escolhe o agente especializado e entrega a tarefa.

Não extrai nem revisa nada: isso é do agente especializado, seguindo o SKILL.md dele.
"""
import functools
import json
import time
from pathlib import Path

from .escolha import escolher
from .repositorio import Repositorio
from .sap import ErroSap, Sap

__version__ = "0.2.0"
AQUI = Path(__file__).resolve().parent
PAPEL = json.loads((AQUI / "dados" / "papel.json").read_text("utf-8"))
MODOS = {
    "padrao": "finaliza a tarefa e pergunta ao operador se pode iniciar a próxima",
    "autonomo": "finaliza a tarefa e já inicia a próxima, até acabar a fila",
    "acompanhado": "pergunta antes de finalizar e antes de iniciar a próxima",
}


def _agora():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _publico(f):
    """Erro volta como {"erro": ...}, com os avisos que o SAP_Operador mostraria em janela."""
    @functools.wraps(f)
    def g(self, *a, **k):
        try:
            r = f(self, *a, **k)
        except (ErroSap, OSError, ValueError) as e:
            r = dict(erro=str(e))
        if self._sap and isinstance(r, dict):
            av = self._sap.avisos()
            if av:
                r["avisos_do_sap_operador"] = av
        return r
    return g


class Orquestrador:
    def __init__(self, pasta_de_trabalho, repositorio=None):
        self.pasta = Path(pasta_de_trabalho)
        self.pasta.mkdir(parents=True, exist_ok=True)
        self.papel = PAPEL["papel"]
        self.grupo = {"extracao": "extractor", "revisao": "reviewer"}[self.papel]
        self.repo = repositorio or Repositorio(PAPEL["repositorio"], AQUI.parent)
        self._arq = self.pasta / f"estado_{self.papel}.json"
        self.est = dict(modo="padrao", tarefa=None, escolha=None, anterior=None, falsos_positivos=[], aguarda_sim=None)
        if self._arq.exists():
            self.est.update(json.loads(self._arq.read_text("utf-8")))
        if self.est["modo"] not in MODOS:   # estado gravado pela 0.1.0
            self.est["modo"] = "padrao"
        self._sap = None

    def _guardar(self):
        t = self._arq.with_suffix(".tmp")
        t.write_text(json.dumps(self.est, ensure_ascii=False, indent=1), "utf-8")
        t.replace(self._arq)

    @property
    def sap(self):
        if self._sap is None:
            self._sap = Sap()
        return self._sap

    # --------------------------------------------------------------- início
    @_publico
    def iniciar(self):
        """Sempre a primeira chamada: põe em dia os agentes da pasta e diz se há acesso ao SAP."""
        r = dict(orquestrador=f"{PAPEL['nome']} {__version__}", modo=self._modo(),
                 agentes=self.repo.sincronizar(self.grupo, minha_versao=__version__))
        try:
            r["sap"] = "conectado" if self.sap.conectado() else "sem acesso: entre com o perfil do agente"
        except ErroSap as e:
            r["sap"] = str(e)
        except ImportError:
            r["sap"] = "fora do QGIS: rode pelo execute_code do MCP do QGIS"
        return r

    @_publico
    def configurar(self, modo, autorizado=False):
        """Troca o modo de trabalho (veja MODOS). O autônomo só liga a pedido do operador."""
        if modo not in MODOS:
            raise ValueError("modo: " + ", ".join(MODOS))
        if modo == "autonomo" and not autorizado:
            raise ValueError("O modo autônomo só liga a pedido do operador, feito na conversa. Se ele pediu, use autorizado=True.")
        self.est["modo"] = modo
        self._guardar()
        return dict(modo=self._modo())

    def _modo(self):
        return f"{self.est['modo']}: {MODOS[self.est['modo']]}"

    @_publico
    def entrar(self, config, servidor=None):
        self.sap.entrar(config, servidor)
        return dict(sap="conectado")

    # --------------------------------------------------------------- tarefa
    def _receber(self, pacote):
        t = self.sap.resumo(pacote)
        if not self.est["tarefa"] or self.est["tarefa"]["id"] != t["id"]:
            t["recebida"] = _agora()
            self.est.update(escolha=None, falsos_positivos=[])
        else:
            t["recebida"] = self.est["tarefa"]["recebida"]
        self.est["tarefa"] = t
        self._guardar()
        return dict(tarefa=t, escolha=self.est["escolha"] or self._escolher())

    @_publico
    def tarefa(self):
        """A tarefa em execução no SAP para este perfil e o agente escolhido. Não pede tarefa nova."""
        p = self.sap.atual()
        if p is None:
            return dict(tarefa=None, aviso="Não há tarefa em execução. Use pedir_tarefa().")
        return self._receber(p)

    @_publico
    def pedir_tarefa(self, autorizado=False):
        """Se já há tarefa em execução, devolve essa; senão, inicia a próxima da fila do SAP.

        Depois da primeira, iniciar outra exige o sim do operador, menos no modo autônomo.
        """
        p = self.sap.atual()
        if p is None:
            if self.est["aguarda_sim"] and self.est["modo"] != "autonomo" and not autorizado:
                raise ValueError(f"A tarefa anterior ({self.est['aguarda_sim']}) terminou. Pergunte ao operador se pode iniciar a próxima e, com o sim dele, use pedir_tarefa(autorizado=True).")
            p = self.sap.iniciar_proxima()
            self.est["aguarda_sim"] = None
        if p is None:
            self.est.update(tarefa=None, escolha=None)
            self._guardar()
            return dict(tarefa=None, aviso="O SAP não tem mais tarefa para este perfil. Encerre e avise o operador.")
        return self._receber(p)

    def _escolher(self, agente=None, motivo=None):
        t = self.est["tarefa"]
        e = escolher(t, self.papel, self.repo.locais(), agente)
        for grupo, sub, nome in e.get("faltam", []):
            # a etapa Revisão/Correção usa também o revisor, que não vem no iniciar()
            s = self.repo.sincronizar(grupo, so=sub)
            if s["problemas"]:
                return dict(erro=f"Falta o agente {nome}: " + "; ".join(s["problemas"]))
        if e.get("faltam"):
            e = escolher(t, self.papel, self.repo.locais(), agente)
        if e.get("faltam"):
            return dict(erro=f"Não há agente {', '.join(n for *_, n in e['faltam'])} na pasta nem publicado no repositório. Não improvise a tarefa: avise o operador.")
        if e.get("erro"):
            return e
        del e["faltam"]
        nomes = [a["nome"] for a in e["agentes"]]
        ant = self.est["anterior"]
        e["troca"] = ("primeira tarefa" if not ant else f"mantém {' e '.join(nomes)}" if ant == nomes
                      else f"troca {' e '.join(ant)} por {' e '.join(nomes)}: deixe de lado o roteiro anterior")
        base = self.pasta / "tarefas" / str(t["id"])
        for a in e["agentes"]:
            a["pasta_de_trabalho"] = str(base / a["nome"])
            Path(a["pasta_de_trabalho"]).mkdir(parents=True, exist_ok=True)
        if motivo:
            e["motivo"] = motivo
        self.est["escolha"] = e
        self._guardar()
        return e

    @_publico
    def escolher(self, agente=None, motivo=None):
        """Refaz a escolha. Com agente="subfase", registra a sua decisão, que exige motivo."""
        if not self.est["tarefa"]:
            raise ValueError("Sem tarefa. Use tarefa() ou pedir_tarefa().")
        if agente and not motivo:
            raise ValueError("Diga o motivo da escolha.")
        return self._escolher(agente, motivo)

    def _exige(self, carregada=True):
        """A tarefa do estado tem de ser a que está em execução no SAP."""
        t = self.est["tarefa"]
        if not t or not self.est["escolha"]:
            raise ValueError("Sem tarefa com agente escolhido. Use tarefa().")
        p = self.sap.atual()
        if not p or p["dados"]["atividade"]["id"] != t["id"]:
            raise ValueError("A tarefa em execução no SAP não é mais esta. Use tarefa().")
        if carregada and not self.sap.carregada(t["id"]):
            raise ValueError("As camadas da tarefa não estão abertas. Use carregar().")
        return t, p

    @_publico
    def carregar(self, recarregar=False):
        """Abre no QGIS as camadas, a moldura e os insumos da tarefa."""
        from qgis.core import QgsProject, QgsRasterLayer, QgsVectorLayer
        t, p = self._exige(False)
        problemas = []
        if recarregar or not self.sap.carregada(t["id"]):
            sujas = [c.name() for c in QgsProject.instance().mapLayers().values() if isinstance(c, QgsVectorLayer) and c.isModified()]
            if sujas:
                raise ValueError(f"Há edição não salva em {', '.join(sujas)}. Resolva com o operador antes de carregar a tarefa.")
            self.sap.ctrl.qgis.cleanProject()
            ins = self.pasta / "tarefas" / str(t["id"]) / "insumos"
            ins.mkdir(parents=True, exist_ok=True)
            problemas = self.sap.carregar(p, ins)
        im = [c for c in QgsProject.instance().mapLayers().values() if isinstance(c, QgsRasterLayer)]
        r = dict(camadas=[c.name() for c in self.sap.camadas()], moldura="moldura", subfase_id=t["subfase_id"],
                 imagens=[c.name() for c in im if "google" not in c.source().lower()], flags=self.sap.flags(), problemas=problemas)
        g = [c.name() for c in im if "google" in c.source().lower()]
        if g:
            r["imagens_proibidas"] = f"{', '.join(g)}: o Google Satellite não se usa em produção."
        if not r["imagens"]:
            r["problemas"].append("Nenhuma imagem local ou WMS aberta. Peça uma ao operador; não siga sem imagem.")
        return r

    # ------------------------------------------------------------- entrega
    @_publico
    def salvar(self):
        """Salva no banco as edições das camadas da tarefa."""
        self._exige()
        if self.papel == "revisao":
            notas = [self.sap.camada(c) for c in self.sap.ctrl.sapActivity.getNoteLayers()]
            fora = [c.name() for c in self.sap.camadas() if c.isModified() and c not in notas]
            if fora:
                raise ValueError(f"Revisor não altera feição, e há edição em {', '.join(fora)}. Desfaça a edição dessas camadas e salve de novo.")
        ok, erros = [], {}
        for c in self.sap.camadas():
            if c.isEditable() and c.isModified():
                if c.commitChanges(False):
                    ok.append(c.name())
                else:
                    erros[c.name()] = c.commitErrors()
        r = dict(salvas=ok)
        if self._fora_da_tarefa():
            r["fora_da_tarefa"] = self._fora_da_tarefa()
        if erros:
            r["erro"] = "O banco recusou parte das edições, que continuam abertas."
            r["detalhes"] = erros
        return r

    @_publico
    def workflow(self, acao="situacao", motivo=None):
        """Workflow do DSGTools que o SAP exige. Roda em segundo plano: chame de novo para ver a situação."""
        self._exige()
        if self.papel == "revisao" and acao != "situacao":
            raise ValueError("O workflow altera feições e revisor não altera nada. Mostre a pendência ao operador.")
        if acao == "falso_positivo" and not motivo:
            raise ValueError("Diga por que o apontamento é falso positivo.")
        if acao in ("rodar", "continuar") and any(c.isModified() for c in self.sap.camadas()):
            raise ValueError("Salve antes: use salvar().")
        r = self.sap.workflow(acao)
        if acao == "falso_positivo":
            self.est["falsos_positivos"].append(dict(passo=(r["falsos_positivos"] or ["?"])[-1], motivo=motivo))
            self._guardar()
        return r

    def _fora_da_tarefa(self):
        """Camadas alteradas que o SAP não mandou nesta tarefa: não são salvas."""
        from qgis.core import QgsProject, QgsVectorLayer
        minhas = {c.id() for c in self.sap.camadas()}
        return [c.name() for c in QgsProject.instance().mapLayers().values() if isinstance(c, QgsVectorLayer) and c.isModified() and c.id() not in minhas]

    def _relatorios(self):
        return {a["nome"]: [str(p) for p in Path(a["pasta_de_trabalho"]).rglob("relatorio*.md")] for a in self.est["escolha"]["agentes"]}

    def _conferir(self, t):
        et, pend = t["tipo_etapa_id"], []
        r = dict(relatorios=self._relatorios(), flags=self.sap.flags())
        for n, l in r["relatorios"].items():
            if not l:
                pend.append(f"{n} ainda não deixou relatório na pasta de trabalho: a tarefa foi feita até o fim?")
        sujas = [c.name() for c in self.sap.camadas() if c.isModified()]
        if sujas:
            pend.append(f"Edição não salva em {', '.join(sujas)}: use salvar().")
        elif et != 2:
            r["regras"] = self.sap.regras()
            if r["regras"]["erros"]:
                pend.append("A estatística de regras do DSGTools aponta atributos a corrigir.")
        if self._fora_da_tarefa():
            pend.append(f"Há edição em {', '.join(self._fora_da_tarefa())}, que o SAP não mandou nesta tarefa. Diga ao operador o que iria nessas camadas e desfaça a edição.")
        if et != 2:
            r["workflow"] = self.sap.workflow()
            if not r["workflow"]["terminado"]:
                pend.append("O workflow do DSGTools não terminou sem flags: workflow(\"rodar\"), corrija, workflow(\"continuar\").")
        if et == 3 and r["flags"]["abertas"]:
            pend.append(f"{r['flags']['abertas']} flags do revisor sem correção nem justificativa.")
        if et == 2 and not r["flags"]["total"]:
            r["atencao"] = "Nenhuma flag na atividade. Se for isso mesmo, finalizar(sem_flags=True) tira do SAP a etapa de correção, sem volta. Confira antes se as flags não foram parar em outro arquivo."
        r.update(pendencias=pend, pronta=not pend, requisitos=t["requisitos"])
        return r

    @_publico
    def conferir(self):
        """Tudo o que o SAP vai cobrar para finalizar. Não altera nada."""
        return self._conferir(self._exige()[0])

    @_publico
    def finalizar(self, observacao=None, sem_flags=False, autorizado=False):
        """Finaliza a tarefa no SAP. Não tem volta."""
        t, _ = self._exige()
        if self.est["modo"] == "acompanhado" and not autorizado:
            raise ValueError("Modo acompanhado: mostre o resultado ao operador e só finalize, com autorizado=True, depois do sim dele.")
        c = self._conferir(t)
        if c["pendencias"]:
            return dict(erro="A tarefa ainda não pode ser finalizada.", pendencias=c["pendencias"])
        if c.get("atencao") and not sem_flags:
            return dict(erro=c["atencao"])
        env = self.sap.finalizar(observacao)
        nomes = [a["nome"] for a in self.est["escolha"]["agentes"]]
        reg = dict(id=t["id"], tarefa=t["nome"], projeto=t["projeto"], lote=t["lote"], agentes={a["nome"]: a["versao"] for a in self.est["escolha"]["agentes"]},
                   modo=self.est["modo"], recebida=t["recebida"], finalizada=_agora(), flags=c["flags"], sem_correcao=env["sem_correcao"], falsos_positivos=self.est["falsos_positivos"])
        with open(self.pasta / f"historico_{self.papel}.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(reg, ensure_ascii=False) + "\n")
        self.est.update(tarefa=None, escolha=None, anterior=nomes, falsos_positivos=[], aguarda_sim=t["nome"])
        self._guardar()
        return dict(finalizada=t["nome"], etapa_de_correcao_retirada=env["sem_correcao"], proximo=self._proximo())

    def _proximo(self):
        if self.est["modo"] == "autonomo":
            return "pedir_tarefa(), sem esperar o operador"
        return "Mostre o resultado, pergunte ao operador se pode iniciar a próxima tarefa e espere. Com o sim: pedir_tarefa(autorizado=True)"

    @_publico
    def problema(self, tipo=None, descricao=None, autorizado=False):
        """Sem argumentos, lista os tipos. Reportar bloqueia a unidade de trabalho no SAP: só com o sim do operador."""
        if tipo is None:
            return dict(tipos=self.sap.tipos_de_problema())
        t, _ = self._exige()
        if not autorizado or not descricao:
            raise ValueError("Reportar problema bloqueia a unidade de trabalho. Mostre o tipo e a descrição ao operador e, com o sim dele, use autorizado=True.")
        sujas = [c.name() for c in self.sap.camadas() if c.isModified()]
        if sujas:
            raise ValueError(f"Há edição não salva em {', '.join(sujas)}. Salve ou desfaça antes: a tarefa sai do QGIS depois do aviso.")
        r = self.sap.problema(int(tipo), descricao)
        self.est.update(tarefa=None, escolha=None, aguarda_sim=t["nome"])
        self._guardar()
        return dict(sap=r, tarefa=t["nome"], proximo=self._proximo())

    @_publico
    def historico(self, n=20):
        a = self.pasta / f"historico_{self.papel}.jsonl"
        return dict(tarefas=[json.loads(x) for x in a.read_text("utf-8").splitlines()[-n:]] if a.exists() else [])

    def encerrar(self):
        """Fim do trabalho: desliga o modo autônomo e devolve ao operador as janelas de aviso do SAP_Operador."""
        if self.est["modo"] == "autonomo":
            self.configurar("padrao")
        if self._sap or self._tenta_sap():
            self._sap.devolver_janelas()
        self._sap = None
        return dict(encerrado=True, modo=self._modo())

    def _tenta_sap(self):
        try:
            return self.sap
        except ErroSap:
            return None
