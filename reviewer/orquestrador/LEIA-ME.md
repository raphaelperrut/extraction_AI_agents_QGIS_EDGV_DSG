# Orquestrador de revisão

Versão 0.3.0, 31/12/2026. Em teste.

Agente de IA que trabalha na fila do **SAP** (Sistema de Apoio à Produção) com perfil próprio. Recebe a tarefa que o SAP distribuir, de qualquer subfase de Extração, escolhe o agente revisor (via de deslocamento, ferrovia, hidrografia, topônimos...), revisa pelo roteiro dele, finaliza e pergunta se pode iniciar a próxima; no modo autônomo, segue sozinho. A cada tarefa, escolhe de novo. Só cria flags; nunca altera feição. Execução e correção são do `orquestrador-extracao`.

## O que ele faz sozinho

- **Mantém os agentes em dia.** Ao iniciar, consulta as releases do [repositório](https://github.com/raphaelperrut/extraction_AI_agents_QGIS_EDGV_DSG) e deixa os especializados na mesma pasta em que ele está. Só baixa o que falta ou está mais antigo; confere o sha256 e se o pacote é mesmo o do agente. A versão trocada fica em `orquestrador-revisao/.anteriores`. Sem internet, usa o que já está na pasta.
- **Escolhe o agente** pela subfase e pela etapa da tarefa:

| Etapa no SAP | Quem faz |
|---|---|
| Revisão, Revisão final | o revisor da subfase |
| Execução, Correção, Revisão/Correção | não é dele: avisa o operador |

- **Confere antes de finalizar** o que o SAP_Operador cobra: flags salvas e nenhuma feição alterada. Exige também o relatório do especializado.
- **Não deixa passar revisão vazia sem olhar.** Sem nenhuma flag, o SAP apaga a etapa de correção, sem volta: ele exige uma confirmação explícita.
- **Para e avisa** quando a tarefa não é da fase de Extração, não é em 1:25.000 nem em 1:50.000, não tem agente ou não tem imagem.

## Modos de trabalho

| Modo | Finaliza no SAP | Inicia a próxima tarefa | Como pedir |
|---|---|---|---|
| **padrão** | sem perguntar | pergunta e espera o seu sim | não precisa pedir |
| **autônomo** | sem perguntar | sem perguntar, até acabar a fila | "ligue o modo autônomo" |
| **acompanhado** | pergunta antes | pergunta e espera o seu sim | "trabalhe no modo acompanhado" |

Finalizar no SAP não tem volta. Para conferir cada tarefa antes disso, use o acompanhado.

O **autônomo** é para adiantar a produção fora do expediente. Antes de sair:

- deixe o QGIS aberto, com o servidor do QGIS MCP ligado e o agente já com acesso ao SAP, e o computador sem suspensão automática;
- no Claude Code, no Codex ou no cliente que usar, permita a ferramenta `execute_code` do QGIS sem confirmação a cada chamada. Com a confirmação ligada, ele fica parado esperando;
- confira se os workflows das subfases da fila terminam (veja "Limites conhecidos"). O SAP só entrega outra tarefa quando a atual é finalizada: se uma tiver pendência que o agente não pode resolver, ele a deixa em execução, escreve o motivo e para ali.

Na volta, peça o resumo ou veja o histórico. O modo fica ligado até acabar a fila ou você dizer "volte ao modo padrão".

## Novidades da 0.3.0

- Acompanha os especializados novos: roteiro curto em `SKILL.md`. Continua no QGIS aberto, porque o SAP_Operador só existe ali; o modo sem janela dos especializados não se aplica à fila do SAP.
- Aceita também tarefa em 1:50.000. Testado só com dados simulados.

## Instalar

1. QGIS 4 (testado no 4.2.3) com os complementos **SAP_Operador** (versão para QGIS 4; testado o 3.31.5), **DSGTools** (testado o 5.4.1) e **QGIS MCP** (de nkarasiak). No QGIS MCP, clique em Start Server.
2. Instale o `uv` (https://docs.astral.sh/uv/) e ligue o servidor MCP ao seu cliente:
   - Claude Code: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Codex: `codex mcp add qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
3. Copie esta pasta para onde ficarão todos os agentes. No Claude Code, `.claude/skills/orquestrador-revisao` do seu usuário; os especializados serão baixados ao lado, em `.claude/skills/`. Agentes baixados com a sessão do Claude Code aberta são lidos pelo orquestrador direto da pasta; não é preciso reiniciar.
4. No SAP, o gerente cadastra o usuário do agente e dá a ele um perfil de produção com a etapa Revisão das subfases que ele vai fazer. Não ponha Execução nem Correção nesse perfil. Use um usuário diferente do extrator.
5. Acesso, de um destes modos:
   - o operador faz o login na janela do SAP_Operador com o usuário do agente; ou
   - em Configurações > Opções > Autenticação, crie uma configuração do tipo Basic com o usuário e a senha do agente e, em Realm, o endereço do servidor do SAP. O agente usa a configuração pelo nome e não vê a senha.

## Usar

> Use o orquestrador-revisao. Entre com a autenticação "SAP agente" e pegue a próxima tarefa. Pasta de trabalho: C:\trabalho\agente.

> Ligue o modo autônomo e trabalhe até acabar a fila.

> Use o orquestrador-revisao no modo acompanhado. Pegue uma tarefa só.

Na pasta de trabalho ficam `tarefas/<atividade>/<agente>/`, com o relatório de cada uma, e `historico_revisao.jsonl`, com modo, agente, versão, horários e número de flags de cada tarefa entregue.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente |
| `AGENTS.md` | entrada para o Codex e outros |
| `orq_rev/` | ferramentas (Python do QGIS, sem instalar nada) |
| `orq_rev/dados/subfases.json` | que agente faz cada subfase |
| `testes/teste_sem_qgis.py` | atualização dos agentes, escolha e modos, sem internet nem SAP |

## Resultado do teste

QGIS 4.2.3 em Linux, com o SAP_Operador 3.31.5, o DSGTools 5.4.1, o PostGIS na EDGV 3.0 Topo 1.4 e o servidor SAP 2.3.6 rodando de verdade, com projeto, usuários e fila de teste:

- **Atualização**, contra o repositório real: na primeira vez baixou os 10 agentes em 1,4 a 4,6 s; na segunda, nenhum, em 0,5 s. Com repositório simulado: versão nova, versão local mais nova, sem internet, sha256 errado e zip trocado (nesses dois, manteve o que já funcionava).
- **Fila**: recebeu a revisão de uma unidade, gravou a flag no banco e finalizou; pediu outra e manteve o agente; sem flag, recusou finalizar até a confirmação, e então o SAP retirou a etapa de correção. Sem mais tarefa, parou.
- **Com um revisor de verdade** (`revisor-via-deslocamento` 0.2.0) dentro da tarefa do SAP: achou o cruzamento sem nó plantado, e as flags foram para `aux_revisao_p` com a subfase certa.
- **Modos**: no padrão, finalizou e recusou iniciar a próxima até receber o sim, mesmo com o andamento retomado do zero; no autônomo, foi de uma tarefa à outra e parou no fim da fila; no acompanhado, recusou finalizar sem o sim. Quem conduziu foi um programa de teste: uma noite inteira com o agente de IA no comando ainda não foi testada.
- **Travas**: tentativa de salvar feição alterada, de rodar o workflow, etapa de outro perfil, outra fase, outra escala e banco em SRC diferente do SAP.
- **Escolha**: as 13 subfases de Extração das linhas de produção EDGV 3.0 Topo, nas 5 etapas.

As tarefas eram pequenas e o olhar sobre a imagem não foi feito: este teste mede o orquestrador, não a qualidade dos especializados, que está no `LEIA-ME.md` de cada um.

## Limites conhecidos

- Não foi testado no Windows, nem no SAP da DSG. Comece pelo modo acompanhado e com uma unidade de trabalho de teste.
- **Revisão final**: nessa etapa o SAP_Operador cobra também a estatística de regras e o workflow do DSGTools, que altera feições. O revisor não o roda: mostra a pendência ao operador.
- O EPSG da unidade de trabalho no SAP tem de ser o do banco (4674, por exemplo). Se for outro, as camadas abrem vazias; o orquestrador percebe e para.
- Só salva as camadas que o SAP mandou na tarefa. Se o especializado precisar de outra, ele avisa.
- Enquanto trabalha, cala as janelas de aviso do SAP_Operador e devolve o texto delas ao agente. `encerrar()` as devolve; reiniciar o QGIS também.
- A escolha usa o nome da subfase. Nome fora das linhas de produção oficiais: acrescente em `subfases.json` ou diga ao agente qual usar.
- Um QGIS por agente: os dois orquestradores não trabalham ao mesmo tempo no mesmo QGIS.
