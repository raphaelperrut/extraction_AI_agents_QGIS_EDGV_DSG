# Orquestrador de extração

Versão 0.3.0, 31/12/2026. Em teste.

Agente de IA que trabalha na fila do **SAP** (Sistema de Apoio à Produção) com perfil próprio. Recebe a tarefa que o SAP distribuir, de qualquer subfase de Extração, escolhe o agente especializado (via de deslocamento, ferrovia, hidrografia, topônimos...), faz a tarefa pelo roteiro dele, finaliza e pergunta se pode iniciar a próxima; no modo autônomo, segue sozinho. A cada tarefa, escolhe de novo: a primeira pode ser correção de via e a segunda, execução de topônimos. As etapas de revisão são do `orquestrador-revisao`.

## O que ele faz sozinho

- **Mantém os agentes em dia.** Ao iniciar, consulta as releases do [repositório](https://github.com/raphaelperrut/extraction_AI_agents_QGIS_EDGV_DSG) e deixa os especializados na mesma pasta em que ele está. Só baixa o que falta ou está mais antigo; confere o sha256 e se o pacote é mesmo o do agente. A versão trocada fica em `orquestrador-extracao/.anteriores`. Sem internet, usa o que já está na pasta.
- **Escolhe o agente** pela subfase e pela etapa da tarefa:

| Etapa no SAP | Quem faz |
|---|---|
| Execução | o executor da subfase |
| Correção | o mesmo agente, no modo corretor |
| Revisão/Correção | o revisor e depois o corretor |
| Revisão, Revisão final | não é dele: avisa o operador |

- **Confere antes de finalizar** o que o SAP_Operador cobra: camadas salvas, regras de atributação, workflow do DSGTools e flags resolvidas. Exige também o relatório do especializado.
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

- Acompanha os especializados novos: roteiro curto em `SKILL.md`, correção em `CORRETOR.md`. Continua no QGIS aberto, porque o SAP_Operador só existe ali; o modo sem janela dos especializados não se aplica à fila do SAP.
- Aceita também tarefa em 1:50.000. Testado só com dados simulados.

## Instalar

1. QGIS 4 (testado no 4.2.3) com os complementos **SAP_Operador** (versão para QGIS 4; testado o 3.31.5), **DSGTools** (testado o 5.4.1) e **QGIS MCP** (de nkarasiak). No QGIS MCP, clique em Start Server.
2. Instale o `uv` (https://docs.astral.sh/uv/) e ligue o servidor MCP ao seu cliente:
   - Claude Code: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Codex: `codex mcp add qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
3. Copie esta pasta para onde ficarão todos os agentes. No Claude Code, `.claude/skills/orquestrador-extracao` do seu usuário; os especializados serão baixados ao lado, em `.claude/skills/`. Agentes baixados com a sessão do Claude Code aberta são lidos pelo orquestrador direto da pasta; não é preciso reiniciar.
4. No SAP, o gerente cadastra o usuário do agente e dá a ele um perfil de produção com as etapas Execução e Correção das subfases que ele vai fazer. Não ponha etapas de Revisão nesse perfil.
5. Acesso, de um destes modos:
   - o operador faz o login na janela do SAP_Operador com o usuário do agente; ou
   - em Configurações > Opções > Autenticação, crie uma configuração do tipo Basic com o usuário e a senha do agente e, em Realm, o endereço do servidor do SAP. O agente usa a configuração pelo nome e não vê a senha.

## Usar

> Use o orquestrador-extracao. Entre com a autenticação "SAP agente" e pegue a próxima tarefa. Pasta de trabalho: C:\trabalho\agente.

> Ligue o modo autônomo e trabalhe até acabar a fila.

> Use o orquestrador-extracao no modo acompanhado. Pegue uma tarefa só.

Na pasta de trabalho ficam `tarefas/<atividade>/<agente>/`, com o relatório de cada uma, e `historico_extracao.jsonl`, com modo, agente, versão, horários, flags e falsos positivos de cada tarefa entregue.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente |
| `AGENTS.md` | entrada para o Codex e outros |
| `orq_ext/` | ferramentas (Python do QGIS, sem instalar nada) |
| `orq_ext/dados/subfases.json` | que agente faz cada subfase |
| `testes/teste_sem_qgis.py` | atualização dos agentes, escolha e modos, sem internet nem SAP |

## Resultado do teste

QGIS 4.2.3 em Linux, com o SAP_Operador 3.31.5, o DSGTools 5.4.1, o PostGIS na EDGV 3.0 Topo 1.4 e o servidor SAP 2.3.6 rodando de verdade, com projeto, usuários e fila de teste:

- **Atualização**, contra o repositório real: na primeira vez baixou os 10 agentes em 1,4 a 4,6 s; na segunda, nenhum, em 0,5 s. Com repositório simulado: versão nova, versão local mais nova, sem internet, sha256 errado e zip trocado (nesses dois, manteve o que já funcionava).
- **Fila**: recebeu a correção de Vias de Deslocamento, viu a flag aberta, recusou finalizar antes da hora, finalizou depois de resolvida, pediu outra, recebeu a execução de Topônimos e trocou `via-deslocamento` por `toponimos`. Sem mais tarefa, parou.
- **Modos**: no padrão, finalizou e recusou iniciar a próxima até receber o sim, mesmo com o andamento retomado do zero; no autônomo, foi de uma tarefa à outra e parou no fim da fila; no acompanhado, recusou finalizar sem o sim. Quem conduziu foi um programa de teste: uma noite inteira com o agente de IA no comando ainda não foi testada.
- **Travas**: edição não salva, regra de atributo quebrada, recusa do banco, workflow que não terminou, token vencido, etapa de outro perfil, outra fase e outra escala.
- **Escolha**: as 13 subfases de Extração das linhas de produção EDGV 3.0 Topo, nas 5 etapas.
- **Workflow oficial de vias** (26 passos, 1.4), com três vias de teste: 24 passos rodaram, com a correção do passo 22 descrita em "Limites conhecidos". O 23 e o 24 (ortografia) pedem o dicionário que se baixa no menu do DSGTools e não rodaram. O ciclo até a finalização foi feito com versões curtas dos workflows de via e de topônimos (4 e 2 passos). O passo 9 falhou às vezes na primeira execução e passou ao continuar.

As tarefas eram pequenas e o trabalho de extração foi simulado: este teste mede o orquestrador, não a qualidade dos especializados, que está no `LEIA-ME.md` de cada um.

## Limites conhecidos

- Não foi testado no Windows, nem no SAP da DSG. Comece pelo modo acompanhado e com uma unidade de trabalho de teste.
- No DSGTools 5.4.1, a função que diz ao SAP_Operador se o workflow terminou responde sempre "não", porque a tabela que ela consulta nunca é preenchida: nem um operador humano finaliza uma atividade que tenha workflow. Na hora de finalizar, o orquestrador informa a essa função a situação real de cada passo. Passo com flag, com falha ou não rodado continua impedindo.
- **Workflow oficial de vias** (`via_deslocamento.workflow`, nas versões 1.4 e 2.0 de `dsgoficial/configuracoes_producao`): o passo 22, "Linha para multilinha", trata a própria saída como flag e não admite falso positivo. Havendo uma via, ele sempre para ali, e a tarefa não finaliza, seja o operador pessoa ou agente. O agente para e avisa. Conserto, no workflow cadastrado no SAP: deixar vazia a lista `flagLayerNames` desse passo.
- O EPSG da unidade de trabalho no SAP tem de ser o do banco (4674, por exemplo). Se for outro, as camadas abrem vazias; o orquestrador percebe e para.
- Só salva as camadas que o SAP mandou na tarefa. Se o especializado precisar de outra, ele avisa.
- Enquanto trabalha, cala as janelas de aviso do SAP_Operador e devolve o texto delas ao agente. `encerrar()` as devolve; reiniciar o QGIS também.
- A escolha usa o nome da subfase. Nome fora das linhas de produção oficiais: acrescente em `subfases.json` ou diga ao agente qual usar.
- Um QGIS por agente: os dois orquestradores não trabalham ao mesmo tempo no mesmo QGIS.
