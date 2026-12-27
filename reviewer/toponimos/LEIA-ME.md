# Agente revisor de Topônimos

Versão 0.2.0, 26/12/2026. Em teste.

Mudanças em relação à 0.1.1: o Google Satellite só abre em teste declarado; o nome oficial tem prioridade sobre o da carta antiga; o OpenStreetMap deixou de entrar na comparação e virou consulta; checagens novas para núcleo, para nome que a fonte traz em dois lugares e para fonte anotada que não serve.

Agente de IA que revisa **localidades e topônimos fisiográficos** na EDGV 3.0 Topo, para 1:25.000, com o QGIS aberto. Ele **não corrige nada**: cria flags em `aux_revisao_p`, `aux_revisao_l` e `aux_revisao_a`, com a descrição do erro, para o corretor resolver. Confere a escrita do nome, o tipo, a posição, a repetição, os atributos, o que falta e a concordância com o IBGE e a carta antiga. Não usa aprendizado de máquina: um modelo que enxerga imagens lê a carta e decide, e o código em Python do QGIS compara e desenha.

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

## Imagem e fontes

- **Imagem:** use a imagem que está no projeto do QGIS, arquivo local ou WMS. O Google Satellite serve só para teste e exemplo, nunca para produção.
- **Geometria:** é sempre a da imagem em uso.
- **Atributos**, em ordem de prioridade: 1) dados oficiais (IBGE, ANA, DNIT, FUNAI, INCRA, prefeitura e outros órgãos); 2) cartas antigas do Exército, que o operador fornece; 3) dados não oficiais.
- **OpenStreetMap:** só para consulta, para tirar dúvida. Nenhuma geometria dele é copiada, nem ajustada: o agente olha a referência e desenha a feição sobre a imagem.

O revisor não aponta erro por diferença em relação ao OpenStreetMap. Também **não roda as rotinas do DSGTools** de geometria inválida e de vértice não compartilhado: quem roda e corrige é o executor.

## Como a flag é preenchida

| Campo | Conteúdo |
|---|---|
| `descricao` | o que está errado |
| `corrigido` | 2 (Não) |
| `subfase_id` | o que o operador informar; senão, vazio |
| `observacao` | `topo_rev [pasta] código e feição` |

Regravar troca só as flags do agente ainda abertas. Flag de outra pessoa, corrigida ou com justificativa não é tocada. Uma impressão digital das camadas de topônimos, antes e depois, prova que nada mudou nelas.

## Resultado do teste

Cópias dos bancos das duas folhas do teste do executor 0.2.0 (379 km², 76 topônimos), com 64 erros inseridos por sorteio. Fontes: a carta e o IBGE, sem o OpenStreetMap. Google ao fundo, por ser teste.

| | |
|---|---|
| Erros inseridos | 64 |
| Achados na primeira passada | 61 |
| Achados depois de completar o programa | 64 |
| Erros de regra | 36 de 36 nas duas passadas |
| Erros que só a fonte ou a imagem mostram | 25 de 28 na primeira, 28 de 28 na segunda |
| Flags criadas | 79 |
| Topônimos alterados | nenhum |

- **O número que vale como medida é 61 de 64.** Os três perdidos foram dois povoados marcados como núcleo e um loteamento que a carta escreve em dois lugares e do qual sobrou um só. O programa ganhou uma checagem para cada caso; a repetição já não é às cegas.
- As flags a mais que os erros são, na maior parte, avisos em dobro sobre o mesmo erro (por exemplo, fora da moldura e também sem fonte).
- Nos bancos sem erros: 0 erro de regra e 5 casos para conferir, todos já decididos na extração.
- Na versão 0.1.1, com o OpenStreetMap entre as fontes, tinham sido 62 de 65.

**Leia o número com cuidado.** Quem escreveu o detector também escreveu a lista de erros e extraiu as folhas, e a leitura da carta foi a mesma do executor: um nome lido errado nas duas pontas passaria. Na produção, o revisor deve ler a carta por conta própria.

## Limites

- Sem carta antiga e sem IBGE, o revisor quase não vê nome que falta. O OpenStreetMap não resolve: na versão anterior, sozinho, ele trouxe 12 dos 53 nomes de uma das folhas.
- Com o IBGE real (Censo 2022) na folha de Luzimangues, os 3 lugares do arquivo casaram com o banco sem gerar suspeita falsa.
- Leia a carta antiga junto. Só com o IBGE, quase todo topônimo da cidade aparece como "nenhuma fonte lida traz este nome", porque o arquivo tem poucos lugares.
- Rodou no QGIS 4.2.3 em Linux, com um processo por chamada, como faz o MCP. Ainda não testado pelo complemento MCP, no Windows, com Codex nem com ortoimagem da DSG.

## Regras, licenças e créditos

- EDGV Topo 2.0 v1.1.0 e Topo 1.4.7 (`dsgoficial/modelagens`, Apache 2.0); regras de atributação e fluxo de `dsgoficial/configuracoes_producao` (MIT, 1º Centro de Geoinformação); ET-ADGV 3.0. Escolhas nossas em `topo_rev/dados/parametros.json`.
- Este código: GPL 3 (`LICENSE`).
- OpenStreetMap, só consultado: © colaboradores, ODbL. Google Satellite: os termos do Google restringem digitalizar a partir das imagens; por isso só abre em teste ou exemplo.
