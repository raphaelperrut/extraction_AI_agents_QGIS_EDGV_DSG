# Agente revisor de Topônimos

Versão 0.1.1, 26/12/2026. Em teste.

Mudança em relação à 0.1.0: lê o arquivo real de localidades do Censo 2022 do IBGE, com a categoria.

Agente de IA que revisa **localidades e topônimos fisiográficos** na EDGV 3.0 Topo, para 1:25.000, com o QGIS aberto. Ele **não corrige nada**: cria flags em `aux_revisao_p`, `aux_revisao_l` e `aux_revisao_a`, com a descrição do erro, para o corretor resolver. Confere a escrita do nome, o tipo, a posição, a repetição, os atributos, o que falta e a concordância com carta antiga, IBGE e OpenStreetMap. Não usa aprendizado de máquina: um modelo que enxerga imagens lê a carta e decide, e o código em Python do QGIS compara e desenha.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente e lista dos códigos |
| `AGENTS.md` | entrada para o Codex e outros |
| `topo_rev/` | ferramentas (Python do QGIS, sem instalar nada) |
| `topo_rev/dados/` | atributos, domínios, regras oficiais e parâmetros |
| `testes/teste_sintetico.py` | teste sem internet; usa a pasta criada pelo teste do executor |
| `testes/erros_de_teste.py` | insere 23 tipos de erro numa cópia de um banco e confere as flags com o gabarito |

## Instalar

1. QGIS 4 (testado no 4.2.3).
2. No QGIS: Complementos > Gerenciar e instalar complementos > **QGIS MCP** (de nkarasiak; os agentes anteriores usaram o 0.16.4). Clique em Start Server; a porta padrão é a 9876.
3. Instale o `uv` (https://docs.astral.sh/uv/). Depois ligue o servidor MCP ao seu cliente:
   - Claude Code: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Codex: `codex mcp add qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Outros: servidor stdio com o mesmo comando `uvx`.
4. Copie esta pasta. No Claude Code, para `.claude/skills/revisor-toponimos` do seu usuário. No Codex, abra o Codex dentro dela.

O agente usa só a ferramenta `execute_code`; outro servidor MCP do QGIS que a tenha deve servir. Essa ferramenta executa código no seu QGIS: use-a só com o servidor local. O cliente precisa abrir imagens do disco, no mesmo computador do QGIS.

## Usar

Abra no QGIS o projeto com a imagem, o banco, a moldura, a área edificada, a massa d'água e as fontes e peça:

> Use o agente revisor-toponimos. Revise os topônimos na moldura selecionada, com a carta antiga "SC-22-Z-B 1980" e a camada "localidades_ibge". Pasta de trabalho: C:\trabalho\folha1_revisao.

As flags ficam em edição, para você conferir e salvar. O `relatorio_revisao.md` lista as flags, o que foi descartado e por quê. Depois, o agente executor pode agir como corretor: ele lê essas flags e as fecha uma a uma.

Para revisar uma cópia do banco, salve e feche o banco no QGIS antes de copiar o arquivo: com ele aberto, as últimas edições podem estar no arquivo `-wal` ao lado e não ir na cópia.

## Como a flag é preenchida

| Campo | Conteúdo |
|---|---|
| `descricao` | o que está errado |
| `corrigido` | 2 (Não) |
| `subfase_id` | o que o operador informar; senão, vazio |
| `observacao` | `topo_rev [pasta] código e feição` |

Regravar troca só as flags do agente ainda abertas. Flag de outra pessoa, corrigida ou com justificativa não é tocada. Uma impressão digital das camadas de topônimos, antes e depois, prova que nada mudou nelas.

## Resultado do teste

Cópias dos bancos das duas folhas do teste do executor (379 km², 79 topônimos), com 65 erros de 22 tipos inseridos por sorteio.

| | |
|---|---|
| Erros inseridos | 65 |
| Achados na primeira versão | 62 |
| Achados depois de corrigir o programa | 65 |
| Erros de regra (versão final) | 36 de 36 |
| Erros que só a fonte ou a imagem mostram (versão final) | 29 de 29 |
| Flags criadas | 76 |
| Topônimos alterados | nenhum |

- **O número que vale como medida é 62 de 65.** Os três perdidos mostraram dois defeitos: o programa jogava fora a flag de ponto fora da moldura, e calava sobre um bairro chamado Laguna I por achar que era água. Corrigidos, a repetição já não é às cegas.
- As flags a mais que os erros são avisos em dobro sobre o mesmo erro (por exemplo, fora da moldura e também sem fonte).
- Nos bancos sem erros: 0 erro de regra e 9 casos para conferir: oito já decididos na extração e um, Bom Jesus do Jaú, que faltava mesmo.

**Leia o número com cuidado.** Quem escreveu o detector também escreveu a lista de erros e extraiu as folhas, e a leitura da carta foi a mesma do executor: um nome lido errado nas duas pontas passaria. Na produção, o revisor deve ler a carta por conta própria.

## Limites

- Sem carta antiga e sem IBGE, o revisor quase não vê nome que falta: o OpenStreetMap trouxe 12 dos 53 nomes de uma das folhas.
- Com o IBGE real (Censo 2022) na folha de Luzimangues, os 3 lugares do arquivo casaram com o banco sem gerar suspeita falsa. Os erros plantados foram testados sem o IBGE.
- Leia a carta antiga junto. Só com o IBGE, quase todo topônimo da cidade aparece como "nenhuma fonte lida traz este nome", porque o arquivo tem poucos lugares.
- Rodou no QGIS 4.2.3 em Linux, com um processo por chamada, como faz o MCP. Ainda não testado pelo complemento MCP, no Windows, com Codex nem com ortoimagem da DSG.

## Regras, licenças e créditos

- EDGV Topo 2.0 v1.1.0 e Topo 1.4.7 (`dsgoficial/modelagens`, Apache 2.0); regras de atributação e fluxo de `dsgoficial/configuracoes_producao` (MIT, 1º Centro de Geoinformação); ET-ADGV 3.0. Escolhas nossas em `topo_rev/dados/parametros.json`.
- Este código: GPL 3 (`LICENSE`).
- OpenStreetMap: © colaboradores, ODbL. Google Satellite: os termos do Google restringem digitalizar a partir das imagens. Sirva-se dela para teste.
