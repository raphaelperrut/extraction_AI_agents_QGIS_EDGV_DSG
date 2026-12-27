"""Conversa com o SAP pelo complemento SAP_Operador aberto no QGIS.

O complemento já sabe entrar no servidor, pedir e finalizar atividade, carregar camadas e
conferir se ela pode ser finalizada. Aqui essas mesmas funções são chamadas sem abrir janela,
porque uma janela de aviso trava o QGIS para o agente. Senha e token nunca saem daqui.
"""
import json
import re

ETAPA = re.compile(r"^(.*) - (Execução|Revisão/Correção|Revisão final|Revisão|Correção) - (\d+)$")


class ErroSap(Exception):
    pass


def _limpa(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", str(html))).strip()


class _Mudo:
    """No lugar das janelas do SAP_Operador: guarda o texto e responde "não" a perguntas."""

    def __init__(self, tipo, avisos):
        self.tipo, self.avisos = tipo, avisos

    def show(self, parent=None, titulo="", texto="", *resto):
        if self.tipo != "RuleMessageDialog":
            t = _limpa(texto)
            if t and t not in self.avisos:
                self.avisos.append(t)
        return False


class Sap:
    def __init__(self):
        from qgis.utils import plugins
        p = plugins.get("SAP_Operador")
        if p is None:
            raise ErroSap("O complemento SAP_Operador não está ativo neste QGIS. Peça ao operador para instalar ou ativar (no QGIS 4, a versão 3.31 ou mais nova).")
        self.ctrl = p.remoteProdToolsDockCtrl
        self.sap = self.ctrl.sap
        self.api = self.sap.sapApi
        self.silenciar()

    # -------------------------------------------------------------- janelas
    @staticmethod
    def _fabrica():
        from SAP_Operador.modules.utils.factories.messageFactory import MessageFactory
        return MessageFactory

    def silenciar(self):
        f = self._fabrica()
        if not hasattr(f, "_orq_original"):
            f._orq_original, f._orq_avisos = f.createMessage, []
            f.createMessage = lambda _, tipo: _Mudo(tipo, f._orq_avisos)

    def devolver_janelas(self):
        f = self._fabrica()
        if hasattr(f, "_orq_original"):
            f.createMessage = f._orq_original
            del f._orq_original

    def avisos(self):
        f = self._fabrica()
        a, f._orq_avisos = list(getattr(f, "_orq_avisos", [])), []
        if hasattr(f, "_orq_original"):
            f.createMessage = lambda _, tipo: _Mudo(tipo, f._orq_avisos)
        return a

    # --------------------------------------------------------------- acesso
    def conectado(self):
        return bool(self.api.getServer() and self.api.getToken())

    def entrar(self, config, servidor=None):
        """Entra com o perfil guardado nas Autenticações do QGIS (método Basic). A senha não aparece."""
        from qgis.core import QgsApplication, QgsAuthMethodConfig
        g = QgsApplication.authManager()
        ids = [i for i, c in g.availableAuthMethodConfigs().items() if config in (i, c.name())]
        if len(ids) != 1:
            raise ErroSap(f"Não achei uma única autenticação \"{config}\" no QGIS. O operador cria em Configurações > Opções > Autenticação, método Basic.")
        c = QgsAuthMethodConfig()
        ok = g.loadAuthenticationConfig(ids[0], c, True)
        if isinstance(ok, tuple):
            ok, c = ok[0], ok[1]
        if not ok or not c.config("username"):
            raise ErroSap("O QGIS não abriu a autenticação. A senha mestra foi digitada?")
        servidor = servidor or c.config("realm") or self.ctrl.qgis.getSettingsVariable("productiontools:server")
        if not servidor:
            raise ErroSap("Falta o endereço do servidor do SAP: informe em servidor=\"http://...\" ou no campo Realm da autenticação.")
        if not self.ctrl.authUser(c.config("username"), c.config("password"), servidor.rstrip("/")):
            raise ErroSap("O SAP recusou o acesso.")

    def _pedir(self, f, *a):
        if not self.conectado():
            raise ErroSap("Sem acesso ao SAP. Entre com o perfil do agente: o operador faz o login no SAP_Operador, ou use entrar(\"nome da autenticação do QGIS\").")
        try:
            return f(*a)
        except Exception as e:
            if "token" not in str(e).lower():
                raise ErroSap(str(e))
        # o token vale 10 h; o complemento guarda o acesso para renovar
        if not (hasattr(self.api, "_reAuth") and self.api._reAuth()):
            raise ErroSap("O acesso ao SAP expirou. Entre de novo.")
        try:
            return f(*a)
        except Exception as e:
            raise ErroSap(str(e))

    # ------------------------------------------------------------ atividade
    def atual(self):
        """Pacote da atividade em execução, ou None. Contém senha do banco: não imprimir."""
        r = self._pedir(self.api.getActivity)
        return r if r.get("dados") else None

    def iniciar_proxima(self):
        try:
            r = self._pedir(self.api.initActivity)
        except ErroSap as e:
            if "sem atividades" in str(e).lower():
                return None
            raise
        return r if r.get("dados") else None

    @staticmethod
    def resumo(pacote):
        """O que interessa da atividade, sem senha nem token."""
        a = pacote["dados"]["atividade"]
        m = ETAPA.match(a["nome"])
        return dict(id=a["id"], nome=a["nome"], subfase=m[1] if m else a["nome"], etapa=m[2] if m else None,
                    subfase_id=a["subfase_id"], tipo_etapa_id=a["tipo_etapa_id"], tipo_fase_id=a["tipo_fase_id"],
                    projeto=a.get("projeto"), lote=a.get("lote"), bloco=a.get("bloco"), escala=a.get("denominador_escala"),
                    observacoes=[a[k] for k in ("observacao_atividade", "observacao_unidade_trabalho") if a.get(k)],
                    requisitos=[r["descricao"] for r in a.get("requisitos") or []],
                    camadas=[c["nome"] for c in a.get("camadas") or []],
                    insumos=[dict(nome=i["nome"], tipo=i["tipo_insumo_id"]) for i in a.get("insumos") or []])

    def carregada(self, id_):
        from qgis.core import QgsProject
        m = self.ctrl.sapActivity
        return bool(m and m.getData() and m.getId() == id_ and QgsProject.instance().mapLayersByName("moldura")
                    and any(self.camada(c) for c in m.getLayers()))

    def _solta_dock(self):
        """Tira o painel da tarefa anterior sem levar junto o relógio, que o SAP_Operador reaproveita."""
        from qgis.PyQt import sip
        c = self.ctrl
        if sip.isdeleted(c.pomodoro):
            c.pomodoro = type(c.pomodoro)()
        c.pomodoro.setParent(None)
        c.removeDock()
        c.productionTools = None
        # o stop() do SAP_Operador apaga estes dois e o start() da tarefa seguinte dá erro
        for a in ("addFeatures", "changedGeometry"):
            if not hasattr(c.validateUserOperations, a):
                setattr(c.validateUserOperations, a, None)

    def carregar(self, pacote, pasta_insumos):
        """Abre as camadas e os insumos da atividade, como os botões do SAP_Operador."""
        c = self.ctrl
        self.sap.setupActivityDataModel(pacote)
        m = self.sap.getActivityDataModel()
        c.qgis.setProjectVariable("productiontools:activityName", m.getDescription())
        self._solta_dock()
        c.loadDockWidget(sapActivity=m)
        self._workflow_novo()
        c.loadActivityLayers()
        problemas = [f"Camada {x['nome']} não abriu." for x in m.getLayers() if not self.camada(x)]
        for l in self.camadas():
            try:
                self.legivel(l)
            except ErroSap as e:
                problemas.append(str(e))
        # 5 abre o navegador e 4 é insumo físico: não há o que carregar
        ins = [i for i in m.getInputs() if i["tipo_insumo_id"] not in (4, 5)]
        if ins:
            c.getPathDest = lambda: str(pasta_insumos)
            try:
                for i in ins:
                    for r in c.loadActivityInputs([i]) or []:
                        if isinstance(r, tuple) and not r[0]:
                            problemas.append(_limpa(r[1]))
            finally:
                del c.getPathDest
        return problemas

    def camada(self, c):
        return self.ctrl.qgis.getLayerFromTable(c["schema"], c["nome"])

    def camadas(self):
        return [x for x in (self.camada(c) for c in self.ctrl.sapActivity.getLayers()) if x]

    def legivel(self, l):
        """Garante que a camada vazia está vazia mesmo.

        Se a consulta falha, ou se o filtro da unidade de trabalho está em outro SRC, a camada abre
        sem feição e sem erro. Numa revisão isso viraria "nenhuma flag" e o SAP apagaria a etapa de
        correção.
        """
        from qgis.core import QgsDataSourceUri, QgsProviderConnectionException, QgsProviderRegistry
        srid, epsg = l.crs().postgisSrid(), int(self.ctrl.sapActivity.getEPSG())
        if srid != epsg:
            raise ErroSap(f"{l.name()} está em EPSG:{srid} e a unidade de trabalho, no SAP, em EPSG:{epsg}. Com isso as camadas abrem vazias. Avise o operador; não finalize.")
        u = QgsDataSourceUri(l.source())
        onde = f" WHERE {u.sql()}" if u.sql() else ""
        try:
            con = QgsProviderRegistry.instance().providerMetadata("postgres").createConnection(u.connectionInfo(True), {})
            con.executeSql(f"SELECT count(*) FROM {u.quotedTablename()}{onde}")
        except QgsProviderConnectionException:
            raise ErroSap(f"O banco recusou a leitura de {l.name()}: ela parece vazia, mas pode não estar. Avise o operador; não finalize.") from None

    def flags(self):
        """Flags da subfase nas camadas de apontamento da atividade."""
        n = dict(total=0, abertas=0)
        for c in self.ctrl.sapActivity.getNoteLayers():
            l = self.camada(c)
            if l is None:
                raise ErroSap(f"A camada de flags {c['nome']} não está aberta.")
            self.legivel(l)
            for f in l.getFeatures():
                n["total"] += 1
                j = f[c["atributo_justificativa_apontamento"]]
                n["abertas"] += not (f[c["atributo_situacao_correcao"]] in (1, True) or (j is not None and str(j) not in ("", "NULL")))
        return n

    # ---------------------------------------------------------- conferência
    def regras(self):
        """Estatística de regras do DSGTools: camadas com erro por tipo e, para corrigir, quais regras."""
        rot = self.ctrl.sapActivity.getRuleRoutines()
        if not rot:
            return dict(erros=0)
        # é o SAP_Operador que conta; a conta dele é a que libera a finalização
        tipos = {_limpa(k).split(":")[-1].strip(): v for k, v in (self.ctrl.runRuleStatistics(rot[0]) or {}).items() if v}
        r = dict(erros=self.ctrl.total_rule_violations, camadas=tipos)
        if tipos:
            r["detalhes"] = self._regras_quebradas(rot[0]["ruleStatistics"], tipos)
        return r

    def _regras_quebradas(self, regras, tipos):
        from fnmatch import fnmatch
        from qgis.core import QgsFeatureRequest
        esquema = {c["nome"]: c["schema"] for c in self.ctrl.sapActivity.getLayers()}
        d = json.loads(regras) if isinstance(regras, str) else regras
        out = []
        for g in d.get("regras", []) if isinstance(d, dict) else []:
            for l in self.camadas():
                if l.name() not in tipos.get(g["tipo_estilo"], []) or l.fields().indexOf(g["atributo"]) < 0:
                    continue
                if any(fnmatch(f"{esquema.get(l.name())}.{l.name()}", p) for p in g["camadas"]):
                    ids = [f.id() for f in l.getFeatures(QgsFeatureRequest().setFilterExpression(g["regra"]).setLimit(200))]
                    if ids:
                        out.append(dict(tipo=g["tipo_estilo"], camada=l.name(), atributo=g["atributo"], regra=g["descricao"], feicoes=len(ids), ids=ids[:10]))
        return out[:40]

    def _workflow_novo(self):
        """A caixa de workflow guarda o da tarefa anterior no projeto; começa vazia a cada tarefa."""
        c = self.ctrl
        from qgis.core import QgsExpressionContextUtils, QgsProject
        QgsExpressionContextUtils.setProjectVariable(QgsProject.instance(), "dsgtools_qatoolbox_state", "{}")
        if c.workflowToolbox is not None:
            c.workflowToolbox.refreshToolboxObject()
            c.workflowToolbox = None

    def _caixa(self):
        c = self.ctrl
        if not c.getDSGToolsQAWorkflows():
            return None
        if c.workflowToolbox is None:
            c.loadDsgToolsworkflowToolbox()
        return c.workflowToolbox.getTool()

    @staticmethod
    def _acabou(w):
        return all(str(i.getStatus().value) in ("finished", "ignore flags") for i in w.workflowItemList)

    def _informa_workflow(self):
        """Passa à caixa do DSGTools a situação real de cada passo.

        No DSGTools 5.4.1 a tabela que responde "terminou sem flags?" nunca é preenchida, e a resposta
        é sempre não: ninguém finaliza atividade que tenha workflow. Aqui ela recebe o que cada passo
        de fato registrou; passo com flag, falho ou não rodado continua impedindo a finalização.
        """
        cx = self._caixa()
        d = getattr(cx, "workflowStatusDict", None)
        novos = [n for n in cx.workflows if not d.get(n)] if isinstance(d, dict) else []
        for n in novos:
            d[n] = [(i.displayName, i.getStatus()) for i in cx.workflows[n].workflowItemList]
        # só vale para esta finalização: guardada, ficaria velha se o workflow rodasse de novo
        return lambda: [d.pop(n, None) for n in novos]

    def workflow(self, acao="situacao"):
        """acao: situacao, rodar, continuar ou falso_positivo (só no passo atual, se o DSGTools admitir)."""
        cx = self._caixa()
        if cx is None:
            return dict(existe=False, terminado=True)
        falta = [n for n, w in cx.workflows.items() if not self._acabou(w)]
        nome = (falta or list(cx.workflows))[0]
        if cx.comboBox.currentText() != nome:
            cx.comboBox.setCurrentText(nome)
        w = cx.workflows[nome]
        passo = w.getCurrentWorkflowItem()
        rodando = any(str(i.getStatus().value) == "running" for i in w.workflowItemList)
        if acao in ("rodar", "continuar") and rodando:
            raise ErroSap("O workflow ainda está rodando.")
        if acao in ("rodar", "continuar"):
            w.run(resumeFromStart=acao == "rodar" or passo is None)
        elif acao == "falso_positivo":
            if passo is None or str(passo.getStatus().value) != "finished with flags":
                raise ErroSap("O workflow não está parado em flags.")
            if not passo.flagsCanHaveFalsePositiveResults():
                raise ErroSap(f"O passo \"{passo.displayName}\" não admite falso positivo: corrija e use continuar.")
            cx.setCurrentWorkflowItemToIgnoreFlags(w.getCurrentWorkflowStepIndex())
        elif acao != "situacao":
            raise ErroSap("acao: situacao, rodar, continuar ou falso_positivo")
        sit = [(i.displayName, str(i.getStatus().value)) for i in w.workflowItemList]
        msg = {i.displayName: _limpa(i.executionOutput.executionMessage) for i in w.workflowItemList}
        msg = {k: m if len(m) < 700 else f"{m[:250]} [...] {m[-400:]}" for k, m in msg.items()}  # o motivo vem no fim
        r = dict(existe=True, workflow=nome, terminado=all(self._acabou(x) for x in cx.workflows.values()),
                    rodando=any(s == "running" for _, s in sit), passos=len(sit), prontos=sum(s in ("finished", "ignore flags") for _, s in sit),
                    parados=[dict(passo=n, situacao=s, mensagem=msg[n]) for n, s in sit if s not in ("initial", "finished", "ignore flags")],
                    falsos_positivos=[n for n, s in sit if s == "ignore flags"])
        if any(s == "finished with flags" for _, s in sit):
            r["flags"] = self._flags_do_passo(next(i for i in w.workflowItemList if str(i.getStatus().value) == "finished with flags"))
        return r

    @staticmethod
    def _flags_do_passo(item):
        """O que o passo apontou. Nem todo passo abre a camada de flags no projeto."""
        out = dict(admite_falso_positivo=bool(item.flagsCanHaveFalsePositiveResults()), camadas=[])
        for l in item.executionOutput.result.values():
            if l is not None and l.name() in item.flags.flagLayerNames and l.featureCount():
                ex = []
                for f in l.getFeatures():
                    g = f.geometry()
                    c = None if g.isEmpty() else g.pointOnSurface().asPoint()
                    ex.append(dict(atributos=[str(a) for a in f.attributes() if a is not None][:6], ponto=c and [round(c.x(), 6), round(c.y(), 6)]))
                    if len(ex) == 30:
                        break
                out["camadas"].append(dict(camada=l.name(), flags=l.featureCount(), src=l.crs().authid(), exemplos=ex))
        return out

    # -------------------------------------------------------------- entrega
    def fechar_tarefa(self):
        """Tira do QGIS a tarefa entregue, como o SAP_Operador faz, mas sem pedir a próxima."""
        c = self.ctrl
        if hasattr(c, "stopMicrocontrole"):
            c.stopMicrocontrole()
        c.validateUserOperations.stop()
        c.canvasMonitoring.stop()
        self._solta_dock()
        c.qgis.cleanProject()
        c.sapActivity = None

    def finalizar(self, observacao=None):
        """Passa pelas travas do próprio SAP_Operador e finaliza. Devolve o que foi enviado."""
        c, enviado = self.ctrl, {}

        def envia(sem_correcao, etapa):
            d = dict(atividade_id=c.sapActivity.getId(), sem_correcao=bool(sem_correcao))
            if observacao and etapa == 4:
                d["observacao_atividade"] = observacao
            elif observacao and etapa in (2, 5) and not sem_correcao:
                d["observacao_proxima_atividade"] = observacao
            try:
                self._pedir(self.sap.endActivity, d)
            except ErroSap as e:
                if "próxima atividade" not in str(e) or "observacao_proxima_atividade" not in d:
                    raise
                d.pop("observacao_proxima_atividade")
                self._pedir(self.sap.endActivity, d)
            enviado.update(d)
            return True

        self.avisos()
        desfaz = self._informa_workflow() if c.sapActivity.getStepTypeId() != 2 else lambda: None
        self.sap.showEndActivityDialog, c.resetProject = envia, self.fechar_tarefa
        try:
            c.showEndActivityDialog()
        finally:
            desfaz()
            del self.sap.showEndActivityDialog, c.resetProject
        if not enviado:
            raise ErroSap("O SAP_Operador não deixou finalizar: " + ("; ".join(self.avisos()) or "sem motivo informado"))
        return enviado

    def tipos_de_problema(self):
        return {t["tipo_problema_id"]: t["tipo_problema"] for t in self._pedir(self.api.getErrorsTypes)["dados"]}

    def problema(self, tipo, descricao):
        from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsGeometry, QgsProject
        m = self.ctrl.sapActivity
        g = QgsGeometry.fromWkt(m.getFrameWkt())
        # o SAP guarda o polígono do problema em 4326 e recusa outro SRC
        g.transform(QgsCoordinateTransform(QgsCoordinateReferenceSystem.fromEpsgId(int(m.getEPSG())), QgsCoordinateReferenceSystem.fromEpsgId(4326), QgsProject.instance()))
        r = self._pedir(self.sap.reportError, tipo, descricao, f"SRID=4326;{g.asWkt(8)}")
        self.fechar_tarefa()
        return r
