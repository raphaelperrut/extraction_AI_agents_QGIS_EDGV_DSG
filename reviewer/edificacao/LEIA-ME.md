# Agente revisor de Edificação

Versão 0.3.0, 31/12/2026. Em teste.

Agente de IA que revisa a subfase **Edificação** na EDGV 3.0 Topo, para 1:25.000 ou 1:50.000, sem abrir o QGIS ou com ele aberto. Ele **não corrige nada**: cria flags em `aux_revisao_p`, `aux_revisao_l` e `aux_revisao_a`, com a descrição do erro, para o corretor resolver. Confere geometria, mínimos, atributos, a regra da área edificada (fora, todas; dentro, só a identificada e os depósitos), as fontes de tipo e nome e o que a imagem mostra. Não usa aprendizado de máquina: um modelo que enxerga imagens (Claude, Codex ou outro) decide, e o código em Python do QGIS mede e desenha.

## Imagem e fontes

- **Imagem:** use a imagem que está no projeto do QGIS, arquivo local ou WMS. O Google Satellite serve só para teste e exemplo, nunca para produção: o programa o recusa, a não ser com um pedido explícito de teste, que fica no relatório.
- **Geometria:** é sempre a da imagem em uso.
- **Atributos**, em ordem de prioridade: 1) dados oficiais (CNEFE do IBGE, INEP, saúde e outros órgãos); 2) cartas antigas do Exército, que o operador fornece; 3) dados não oficiais, como o OpenStreetMap.
- **OpenStreetMap:** só para consulta, para tirar dúvida. Nenhuma geometria dele é copiada, nem ajustada: o agente olha a referência e desenha a feição sobre a imagem.

O revisor não trata diferença para o OpenStreetMap como erro: é dúvida, e só vira flag se a imagem confirmar. Se o banco segue a fonte mais forte, discordar da mais fraca não gera nada. Ponto ou contorno igual ao de uma fonte é apontado como geometria copiada (F05).

O revisor não roda as rotinas finais do DSGTools, que são do extrator: ele não modifica as feições.

## Novidades da 0.3.0

- **A conferência toda é do revisor.** As dúvidas que o executor deixou em `observacao` entram na triagem com o código Q01.
- Roda no Python do QGIS, **sem janela e sem MCP**, com comando para abrir o banco com as flags só para inspeção. Com o QGIS aberto, por MCP, continua funcionando.
- 1:50.000 como opção: `escala=50000`. Roteiro mais curto; os códigos das flags foram para `CODIGOS.md`.

Teste da 0.3.0: só com dados simulados, em Linux (QGIS 4.4.1). Nenhuma área real foi refeita; os resultados abaixo são das versões anteriores.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente |
| `CODIGOS.md` | significado dos códigos das flags |
| `sem_janela.py`, `sem_janela.bat` | rodam o agente no Python do QGIS, sem janela, e abrem o banco pronto para inspeção |
| `AGENTS.md` | entrada para o Codex e outros |
| `edificacao_rev/` | ferramentas (Python do QGIS, sem instalar nada) |
| `edificacao_rev/dados/` | atributos, domínios, regras oficiais e parâmetros |
| `testes/teste_sintetico.py` | teste sem internet; usa a pasta criada pelo teste do extrator |
| `testes/erros_de_teste.py` | insere 31 tipos de erro numa cópia de um banco e confere as flags com o gabarito |

## Instalar

1. QGIS 4. O DSGTools não é preciso para revisar.
2. Copie esta pasta. No Claude Code, para `.claude/skills/revisor-edificacao` do seu usuário. No Codex, abra o Codex dentro dela.
3. Confira, no Prompt de Comando, dentro da pasta: `sem_janela.bat testar`. No fim aparece `FUNCIONOU` ou `NÃO FUNCIONOU`, com o que mandar. Em Linux e macOS: `python3 sem_janela.py testar`.

O agente roda no Python do QGIS, sem abrir janela e sem servidor MCP. Se o QGIS não for achado, defina a variável `QGIS_PYTHON` com o caminho do `python-qgis.bat` (pasta `bin` do QGIS). O cliente precisa abrir imagens do disco, no mesmo computador.

**Com o QGIS aberto, por MCP** (opcional): instale o complemento **QGIS MCP** (de nkarasiak, testado o 0.16.4) e clique em Start Server; instale o `uv` (https://docs.astral.sh/uv/) e ligue o servidor ao cliente: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server` (no Codex, `codex mcp add qgis -- ...`). A ferramenta `execute_code` executa código no seu QGIS: use-a só com o servidor local.

## Usar

> Use o agente revisor-edificacao sem janela, em 1:50.000. Imagem: C:\trabalho\mosaico.tif. Banco: C:\trabalho\folha1.gpkg. Área: C:\trabalho\area.gpkg. Pasta de trabalho: C:\trabalho\folha1_edificacao.

Para ver o banco com as flags: `sem_janela.bat ver --pasta <sessão>`. Abre no QGIS uma **cópia** só de leitura; repetir o comando atualiza a cópia (F5 no QGIS).

Com o QGIS aberto, por MCP:

Abra no QGIS o projeto com a imagem, o banco, a moldura, a área edificada, as vias, a ferrovia e a hidrografia e peça:

> Use o agente revisor-edificacao. Revise as edificações na moldura selecionada, com a imagem "Ortoimagem". Pasta de trabalho: C:\trabalho\folha1_revisao.

Sem janela, o agente salva no banco. Com o QGIS aberto, as flags ficam em edição, para você conferir e salvar. O `relatorio_revisao.md` lista as flags, o que foi descartado e por quê. Depois, o agente extrator pode agir como corretor: ele lê essas flags e as fecha uma a uma.

Para revisar uma cópia do banco, salve e feche o banco no QGIS antes de copiar o arquivo: com ele aberto, as últimas edições podem estar no arquivo `-wal` ao lado e não ir na cópia.

## Como a flag é preenchida

| Campo | Conteúdo |
|---|---|
| `descricao` | o que está errado |
| `corrigido` | 2 (Não) |
| `subfase_id` | o que o operador informar; senão, vazio |
| `observacao` | `edificacao_rev [pasta] código e feição` |

Regravar troca só as flags do agente ainda abertas. Flag de outra pessoa, corrigida ou com justificativa não é tocada. Uma impressão digital das camadas de edificação e depósito, antes e depois, prova que nada mudou nelas.

## Resultado do teste

Cópia do banco de Campo Grande/MS, 4,16 km², extraído pelo agente extrator, com 38 erros de 26 tipos inseridos por sorteio. O agente revisou sem abrir o gabarito.

| | |
|---|---|
| Erros inseridos | 38 |
| Achados | 38 |
| Erros de regra | 21 de 21 |
| Erros que só a imagem ou a fonte mostram | 17 de 17 |
| Flags criadas | 40 |
| Edificação alterada | não |

- **O que foi refeito na 0.2.0:** regras, fontes e medida na imagem rodaram de novo e deram os mesmos 93 casos da 0.1.0, na mesma ordem. As decisões da IA sobre cada caso e os 4 erros vistos na varredura são os da 0.1.0, repetidos, não uma revisão nova às cegas. Não havia fonte oficial nem carta antiga; a consulta foi ao OpenStreetMap.
- Um dos 38, um contorno grande demais, foi apontado com o texto certo mas sob o código I03, e não I05 como o gabarito previa. Pela conta automática original seriam 37.
- Quatro dos 17 só apareceram porque a IA varreu as janelas: três telhados sem edificação e um prédio de 17 mil m² marcado como ponto. A medida automática sozinha não basta.
- Foram abertas 16 das 35 janelas, além dos 93 casos listados pelas regras, fontes e imagem. As outras 19 não foram varridas nesse teste.
- As duas flags além da lista são atributos vazios em feições que o próprio teste inseriu.
- No banco sem erros: 0 erro de regra e 48 suspeitas para olhar, todas descartadas. É trabalho a mais, uns quatro painéis para 4 km².
- **Tempo de máquina:** cerca de 100 s para 4,16 km². O tempo da IA olhando não foi medido.

**Leia o número com cuidado.** Quem escreveu o detector também escreveu a lista de erros e extraiu a área; o sorteio esconde o lugar, não o tipo. Erros de um operador real podem ser outros, e a medida é otimista.

## Limites

- O modo sem janela rodou no Windows (QGIS 4.2.3) só com a subfase de via; nesta, só em Linux, com dados simulados. 1:50.000 nesta subfase também não foi testado em área real.
- Rodou no QGIS 4.4.1 em Linux, com um processo por chamada, como faz o MCP. Ainda não testado pelo complemento MCP, no Windows, com Codex nem com ortoimagem da DSG. Testado só com Claude e numa área real só.
- Dentro da área edificada, uma escola que falta só é notada se a fonte a trouxer ou se a imagem não deixar dúvida.
- A ordem entre fontes e a acusação de geometria copiada (F05) foram testadas só com casos simulados.
- O revisor confia na área edificada do projeto: se o limite dela estiver errado, a regra de dentro e fora erra junto.

## Regras, licenças e créditos

- EDGV Topo 2.0 v1.1.0 e Topo 1.4.7 (`dsgoficial/modelagens`, Apache 2.0); regras de atributação e fluxo de `dsgoficial/configuracoes_producao` (MIT, 1º Centro de Geoinformação); mínimos da ET-ADGV 3.0; ET-RDG 2025. Escolhas nossas em `edificacao_rev/dados/parametros.json`.
- Este código: GPL 3 (`LICENSE`).
- OpenStreetMap: só consulta; © colaboradores, ODbL. Google Satellite: os termos do Google restringem digitalizar a partir das imagens. Só para teste e exemplo; na produção o agente não a usa.
