# Agente revisor de Vegetação

Versão 0.5.0, 31/12/2026. Em teste.

**O que mudou da 0.3.0:** curva de nível não fecha polígono. O código novo P05 aponta o polígono que só fecha por uma curva e cobra o delimitador; com a camada de curvas aberta no projeto, a checagem é automática.

**O que mudou na 0.3.0:** a imagem é só local ou WMS, com o Google Satellite restrito a teste; o código novo T11 acusa terreno sujeito a inundação copiado de fonte não oficial, como o OpenStreetMap; diferir do OpenStreetMap não é erro.

**O que mudou na 0.2.0:** revisa também o **terreno sujeito a inundação** (TSI). Onde a vegetação é brejo ou pântano tem de haver um polígono de TSI por cima; os códigos novos são T01 a T10.

Agente de IA que revisa a subfase **Vegetação** na EDGV 3.0 Topo, para 1:25.000 ou 1:50.000, sem abrir o QGIS ou com ele aberto. Ele **não corrige nada**: cria flags em `aux_revisao_p`, `aux_revisao_l` e `aux_revisao_a`, com a descrição do erro, para o corretor resolver. Fecha os polígonos com os delimitadores, as vias, a ferrovia, a hidrografia e a área edificada e confere se cada um tem um centroide só, de um tipo só, além de pontas, mínimos, atributos, terreno sujeito a inundação e o que a imagem mostra. Não usa aprendizado de máquina: um modelo que enxerga imagens (Claude, Codex ou outro) decide, e o código em Python do QGIS mede e desenha.

## Novidades da 0.5.0

- **A conferência toda é do revisor.** As dúvidas que o executor deixou em `observacao` entram na triagem com o código Q01.
- Roda no Python do QGIS, **sem janela e sem MCP**, com comando para abrir o banco com as flags só para inspeção. Com o QGIS aberto, por MCP, continua funcionando.
- 1:50.000 como opção: `escala=50000`. Roteiro mais curto; os códigos das flags foram para `CODIGOS.md`.

Teste da 0.5.0: só com dados simulados, em Linux (QGIS 4.4.1). Nenhuma área real foi refeita; os resultados abaixo são das versões anteriores.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente |
| `CODIGOS.md` | significado dos códigos das flags |
| `sem_janela.py`, `sem_janela.bat` | rodam o agente no Python do QGIS, sem janela, e abrem o banco pronto para inspeção |
| `AGENTS.md` | entrada para o Codex e outros |
| `veg_rev/` | ferramentas (Python do QGIS, sem instalar nada) |
| `veg_rev/dados/` | atributos, domínios, regras oficiais e parâmetros |
| `testes/teste_sintetico.py` | teste sem internet; usa a pasta criada pelo teste do executor |
| `testes/erros_de_teste.py` | insere 45 tipos de erro numa cópia de um banco e confere as flags com o gabarito |

## Instalar

1. QGIS 4. O DSGTools não é preciso para revisar.
2. Copie esta pasta. No Claude Code, para `.claude/skills/revisor-vegetacao` do seu usuário. No Codex, abra o Codex dentro dela.
3. Confira, no Prompt de Comando, dentro da pasta: `sem_janela.bat testar`. No fim aparece `FUNCIONOU` ou `NÃO FUNCIONOU`, com o que mandar. Em Linux e macOS: `python3 sem_janela.py testar`.

O agente roda no Python do QGIS, sem abrir janela e sem servidor MCP. Se o QGIS não for achado, defina a variável `QGIS_PYTHON` com o caminho do `python-qgis.bat` (pasta `bin` do QGIS). O cliente precisa abrir imagens do disco, no mesmo computador.

**Com o QGIS aberto, por MCP** (opcional): instale o complemento **QGIS MCP** (de nkarasiak, testado o 0.16.4) e clique em Start Server; instale o `uv` (https://docs.astral.sh/uv/) e ligue o servidor ao cliente: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server` (no Codex, `codex mcp add qgis -- ...`). A ferramenta `execute_code` executa código no seu QGIS: use-a só com o servidor local.

## Usar

> Use o agente revisor-vegetacao sem janela, em 1:50.000. Imagem: C:\trabalho\mosaico.tif. Banco: C:\trabalho\folha1.gpkg. Área: C:\trabalho\area.gpkg. Pasta de trabalho: C:\trabalho\folha1_vegetacao.

Para ver o banco com as flags: `sem_janela.bat ver --pasta <sessão>`. Abre no QGIS uma **cópia** só de leitura; repetir o comando atualiza a cópia (F5 no QGIS).

Com o QGIS aberto, por MCP:

Abra no QGIS o projeto com a imagem, o banco, a moldura, as vias, a ferrovia, a hidrografia e a área edificada e peça:

> Use o agente revisor-vegetacao. Revise a vegetação na moldura selecionada, com a imagem "Ortoimagem". O bioma é cerrado. Pasta de trabalho: C:\trabalho\folha1_revisao.

Sem janela, o agente salva no banco. Com o QGIS aberto, as flags ficam em edição, para você conferir e salvar. O `relatorio_revisao.md` lista as flags, o que foi descartado e por quê. Depois, o agente executor pode agir como corretor: ele lê essas flags e as fecha uma a uma.

## Imagem e fontes

- **Imagem:** use a imagem que está no projeto do QGIS, arquivo local ou WMS. O Google Satellite serve só para teste e exemplo, nunca para produção: sem o pedido de teste, o agente recusa, e o relatório registra "TESTE".
- **Geometria:** é sempre a da imagem em uso.
- **Atributos**, em ordem de prioridade: 1) dados oficiais (IBGE, DNIT, ANA e outros órgãos); 2) cartas antigas do Exército, que o operador fornece; 3) dados não oficiais, como o OpenStreetMap.
- **OpenStreetMap:** só para consulta, para tirar dúvida. Nenhuma geometria dele é copiada, nem ajustada: diferir dele não é erro, e ter copiado a geometria dele é.

Este agente não altera feição nenhuma.

## Como a flag é preenchida

| Campo | Conteúdo |
|---|---|
| `descricao` | o que está errado |
| `corrigido` | 2 (Não) |
| `subfase_id` | o que o operador informar; senão, vazio |
| `observacao` | `veg_rev [pasta] código e feição` |

Regravar troca só as flags do agente ainda abertas. Flag de outra pessoa, corrigida ou com justificativa não é tocada. Uma impressão digital das camadas de vegetação e de TSI, antes e depois, prova que nada mudou nelas.

## Resultado do teste

### Terreno sujeito a inundação (0.3.0)

Sete cópias dos bancos de Palmas/TO, com erros de TSI e de atributo ligados a ele em lugares sorteados: brejo sem TSI, TSI que não acompanha o brejo, repetido, partido, pequeno, por cima da água, com laço, `visivel` errado, sem fonte, copiado do OpenStreetMap, `sujeito_inundacao` que não combina.

| | Área sul, 5 cópias | Área norte, 2 cópias | Total |
|---|---|---|---|
| Erros inseridos | 36 | 10 | 46 |
| Achados | 36 | 10 | 46 |
| Flags criadas | 49 | 12 | 61 |
| Camadas alteradas | não | não | |

São erros que uma regra pega; não medem a várzea que só um olho treinado vê. Nos bancos sem erro, nenhuma flag de TSI. O executor, como corretor, leu as 14 flags de uma cópia, e o banco voltou aos mesmos polígonos e hectares do original. As demais checagens deram o mesmo resultado da 0.2.0 nas cópias antigas. As 15 flags a mais são efeito dos erros inseridos, quase todas perguntas sobre a distância da água.

### Curva de nível (0.4.0)

Em cópias das mesmas áreas, trocamos delimitadores por curvas de nível no mesmo lugar e pusemos mais cinco curvas atravessando cada área. Os 15 trechos (5 na sul, 10 na norte) foram apontados com P05. Com as curvas abertas e os delimitadores no lugar, nenhuma flag nova. As curvas são simuladas; falta testar com curvas de uma carta.

### Vegetação (0.1.0)

Cópias dos bancos de duas áreas de Palmas/TO, extraídas pelo agente executor, com erros inseridos em lugares sorteados. O agente revisou sem abrir o gabarito.

| | Norte | Sul | Total |
|---|---|---|---|
| Área | 10,92 km² | 8,84 km² | 19,76 km² |
| Erros inseridos | 42 | 22 | 64 |
| Achados | 41 | 20 | 61 |
| Erros de regra | 35 de 35 | 16 de 16 | 51 de 51 |
| Erros que só a imagem mostra | 6 de 7 | 4 de 6 | 10 de 13 |
| Flags criadas | 53 | 25 | 78 |
| Vegetação alterada | não | não | |

- Perdidos: dois tipos engolidos pelo vizinho, com o delimitador e o centroide apagados, e um delimitador deslocado 64 m.
- As 12 flags sem par direto na lista são, pela leitura delas, efeito dos erros inseridos (por exemplo, polígono sem centroide ao lado do centroide posto em cima da linha).
- Antes disso, o revisor achou no nosso próprio resultado da área norte 9 pontos a corrigir, entre eles uma floresta cortada no meio da copa fechada. O executor, como corretor, leu e fechou as 9 flags, e a concordância com a carta oficial subiu de 62% para 65%.
- Depois da correção, as regras não acusam erro em nenhum dos dois bancos.

**Leia o número com cuidado.** Quem escreveu o detector também escreveu a lista de erros e extraiu as áreas; o sorteio esconde o lugar, não o tipo. Erros de um operador real podem ser outros.

## Limites

- O modo sem janela rodou no Windows (QGIS 4.2.3) só com a subfase de via; nesta, só em Linux, com dados simulados. 1:50.000 nesta subfase também não foi testado em área real.
- As ferramentas rodaram no QGIS 4.2.3 em Linux, com um processo por chamada, como faz o MCP. Ainda não testado pelo complemento MCP, no Windows, com Codex nem com ortoimagem da DSG. Testado só com Claude, e só no cerrado.
- Tipo trocado entre classes parecidas (cerradão e floresta, campo e pasto, brejo e campo úmido) depende de a IA olhar com atenção, e às vezes de fonte.
- O revisor confia nas vias, na ferrovia, na hidrografia e na área edificada do projeto. Só avisa quando uma ponta quase toca a vizinha.

## Regras, licenças e créditos

- EDGV Topo 2.0 v1.1.0 e Topo 1.4.7 (`dsgoficial/modelagens`, Apache 2.0); regras de atributação e fluxo de `dsgoficial/configuracoes_producao` (MIT, 1º Centro de Geoinformação); mínimos da ET-ADGV 3.0. Escolhas nossas em `veg_rev/dados/parametros.json`.
- Este código: GPL 3 (`LICENSE`).
- Google Satellite: os termos do Google restringem digitalizar a partir das imagens. Só para teste e exemplo; na produção, use ortoimagem local ou WMS.
