# Agente revisor de Limite especial e legal, com área sem dados

Versão 0.1.1, 26/12/2026. Em teste.

Agente de IA que revisa limite legal, limite especial, área sem dados e ponto de controle na EDGV 3.0 Topo, para 1:25.000, com o QGIS aberto. Ele **não corrige nada**: cria flags em `aux_revisao_p`, `aux_revisao_l` e `aux_revisao_a`, com a descrição do erro, para o corretor resolver. Refaz por conta própria as faces e confere pontas, níveis, centroides, polígonos, linha da carta, atributos, marcos e as fontes oficiais. Não usa aprendizado de máquina: um modelo que enxerga imagens (Claude, Codex ou outro) decide, e o código em Python do QGIS mede e desenha.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente e lista dos códigos |
| `AGENTS.md` | entrada para o Codex e outros |
| `lim_rev/` | ferramentas (Python do QGIS, sem instalar nada) |
| `lim_rev/dados/` | atributos, domínios, regras oficiais e parâmetros |
| `testes/teste_sintetico.py` | teste sem internet; precisa da pasta do executor (variável `LIMITES_EXECUTOR`, se ela não estiver ao lado) |
| `testes/erros_de_teste.py` | insere 42 tipos de erro numa cópia de um banco e confere as flags com o gabarito |

## Instalar

1. QGIS 4 (testado no 4.2.3).
2. No QGIS: Complementos > Gerenciar e instalar complementos > **QGIS MCP** (de nkarasiak; os agentes anteriores usaram o 0.16.4). Clique em Start Server; a porta padrão é a 9876.
3. Instale o `uv` (https://docs.astral.sh/uv/). Depois ligue o servidor MCP ao seu cliente:
   - Claude Code: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Codex: `codex mcp add qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Outros: servidor stdio com o mesmo comando `uvx`.
4. Copie esta pasta. No Claude Code, para `.claude/skills/revisor-limites` do seu usuário. No Codex, abra o Codex dentro dela.

O agente usa só a ferramenta `execute_code`; outro servidor MCP do QGIS que a tenha deve servir. Essa ferramenta executa código no seu QGIS: use-a só com o servidor local. O cliente precisa abrir imagens do disco, no mesmo computador do QGIS.

## Usar

Abra no QGIS o projeto com as camadas de limite e de área sem dados, a hidrografia, as vias, a ferrovia, a imagem e a moldura e peça:

> Use o agente revisor-limites. Revise os limites e a área sem dados na moldura selecionada, com a imagem "Ortoimagem". As UCs estaduais estão na camada "ucs_estado". Pasta de trabalho: C:\trabalho\folha1_revisao.

As flags ficam em edição, para você conferir e salvar. O `relatorio_revisao.md` lista as flags, o que foi descartado e por quê. Depois, o agente executor pode agir como corretor: ele lê essas flags e as fecha uma a uma.

Para revisar uma cópia do banco, salve e feche o banco no QGIS antes de copiar o arquivo: com ele aberto, as últimas edições podem estar no arquivo `-wal` ao lado e não ir na cópia.

## Como a flag é preenchida

| Campo | Conteúdo |
|---|---|
| `descricao` | o que está errado |
| `corrigido` | 2 (Não) |
| `subfase_id` | o que o operador informar; senão, vazio |
| `observacao` | `lim_rev [pasta] código e feição` |

Regravar troca só as flags do agente ainda abertas. Flag de outra pessoa, corrigida ou com justificativa não é tocada. Uma impressão digital das camadas, antes e depois, prova que nada mudou nelas.

## Resultado do teste

Cópias de dois bancos do agente executor, com erros sorteados. O agente revisou sem abrir o gabarito.

| Rodada | Área | Bancos | Erros plantados | Achados às cegas | Flags |
|---|---|---|---|---|---|
| 1 | Foz do Iguaçu/PR, 173,9 km² | 4 | 20 | 16 | 22 |
| 1 | Palmas/TO, 1.137,7 km² | 4 | 36 | 28 | 48 |
| 2, sorteio novo | Foz do Iguaçu/PR | 4 | 19 | 18 | 24 |
| 2, sorteio novo | Palmas/TO | 4 | 36 | 31 | 52 |
| | **Total da rodada 2** | 8 | **55** | **49** | 76 |

- Na rodada 1 foram 44 de 56. As regras foram acertadas e a rodada 2 usou outro sorteio: 49 de 55.
- Depois de novo acerto, os mesmos bancos deram 54 de 56 e 52 de 55. Esse número não é às cegas.
- **Os que ainda faltam estão escondidos por outro erro no mesmo lugar.** Por isso, revise de novo depois de corrigir.
- Na rodada 2, 16 das 76 flags não casam com a lista: são consequência de um erro plantado.
- Nos dois bancos sem erro plantado: 0 erro e 6 suspeitas para olhar, todas de limite que segue o rio enquanto a malha do IBGE, 1:250.000, passa ao lado.
- Dois bancos corrigidos pelo executor voltaram ao revisor sem nenhum erro.
- A conferência da população com o Censo 2022 entrou depois das rodadas, na 0.1.1. Num banco com a população antiga, apontou os 3 municípios de Palmas; nos bancos certos, nenhum.
- **Tempo de programa:** cerca de 7 segundos para 174 km² e 9 segundos para 1.138 km², com a consulta às fontes. O tempo da IA não foi medido.

**Leia o número com cuidado.** Quem escreveu o detector também escreveu a lista de erros e extraiu as áreas; o sorteio esconde o lugar, não o tipo. Erros de um operador real podem ser outros, e a medida é otimista.

## Limites

- Rodou no QGIS 4.2.3 em Linux, com um processo por chamada, como faz o MCP. Ainda não testado pelo complemento MCP, no Windows, com Codex nem com ortoimagem da DSG. Testado só com Claude.
- No teste foram usadas as regras, as fontes e a triagem. A folha de limites sobre a imagem (`ver_limites`) funciona, mas não entrou na conta.
- A ANA não traz APA. APA, quilombo, assentamento ou área militar que falta só aparece com uma fonte que os tenha.
- Só em cena simulada: ponto de controle, área sem dados do operador, costa, EDGV Topo 1.4.

## Regras, licenças e créditos

- EDGV Topo 2.0 v1.1.0 e Topo 1.4.7 (`dsgoficial/modelagens`, Apache 2.0); regras de atributação de `dsgoficial/configuracoes_producao` (MIT, 1º Centro de Geoinformação). Escolhas nossas em `lim_rev/dados/parametros.json`.
- Este código: GPL 3 (`LICENSE`).
- Municípios e população: IBGE. UCs: ICMBio. Terras indígenas: FUNAI. Publicação: ANA/SNIRH. OpenStreetMap: © colaboradores, ODbL.
- Google Satellite: os termos do Google restringem digitalizar a partir das imagens. Sirva-se dela para teste.
