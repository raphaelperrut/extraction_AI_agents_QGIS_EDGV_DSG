# Agente revisor de Ferrovia

Versão 0.4.0, 31/12/2026. Em teste.

Agente de IA que revisa a subfase **Ferrovia** na EDGV 3.0 Topo, para 1:25.000 ou 1:50.000, sem abrir o QGIS ou com ele aberto. Ele **não corrige nada**: cria flags em `aux_revisao_p`, `aux_revisao_l` e `aux_revisao_a`, com a descrição do erro, para o corretor resolver. Confere geometria, rede, atributos e posição sobre os trilhos, compara com o DNIT e com cartas antigas e acusa ferrovia planejada que tenha entrado como construída. Confere também os **viadutos e túneis ferroviários**: o que falta, sobra, tem o tipo ou o nome errado, ou acaba no lugar errado. Não usa aprendizado de máquina: um modelo que enxerga imagens (Claude, Codex ou outro) decide, e o código em Python do QGIS mede e desenha.

## Imagem e fontes

- **Imagem:** use a imagem que está no projeto do QGIS, arquivo local ou WMS. O Google Satellite serve só para teste e exemplo, nunca para produção.
- **Geometria:** é sempre a da imagem em uso.
- **Atributos**, em ordem de prioridade: 1) dados oficiais (IBGE, DNIT, ANA e outros órgãos); 2) cartas antigas do Exército, que o operador fornece; 3) dados não oficiais, como o OpenStreetMap.
- **OpenStreetMap:** só para consulta, para tirar dúvida. Nenhuma geometria dele é copiada, nem ajustada: o agente olha a referência e desenha a feição sobre a imagem.

O revisor não modifica feições e por isso não roda as rotinas finais do DSGTools: quem roda é o executor.

## Novidades da 0.4.0

- **A conferência toda é do revisor.** As dúvidas que o executor deixou em `observacao` entram na triagem com o código Q01.
- Roda no Python do QGIS, **sem janela e sem MCP**, com comando para abrir o banco com as flags só para inspeção. Com o QGIS aberto, por MCP, continua funcionando.
- 1:50.000 como opção: `escala=50000`. Roteiro mais curto; os códigos das flags foram para `CODIGOS.md`.

Teste da 0.4.0: só com dados simulados, em Linux (QGIS 4.4.1). Nenhuma área real foi refeita; os resultados abaixo são das versões anteriores.

## Novidades da 0.3.0

- Trabalha sem o OpenStreetMap. Ele só entra por consulta, com a dúvida escrita, e o que sai dela é pergunta.
- Recusa Google e outros mapas de internet, salvo em teste declarado.
- Aceita cartas antigas do Exército e segue a ordem das fontes: oficial, carta, não oficial.
- Ferrovia que falta vira um retângulo, e o agente desenha a linha que vê na imagem. Antes, a flag levava a linha da fonte.
- Códigos novos: F12 (traçado copiado do OpenStreetMap) e R12 (ponta solta no meio da área). Exige olhar cada linha de ponta a ponta antes de gravar.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente |
| `CODIGOS.md` | significado dos códigos das flags |
| `sem_janela.py`, `sem_janela.bat` | rodam o agente no Python do QGIS, sem janela, e abrem o banco pronto para inspeção |
| `AGENTS.md` | entrada para o Codex e outros |
| `ferrovia_rev/` | ferramentas (Python do QGIS, sem instalar nada) |
| `ferrovia_rev/dados/` | atributos, domínios, regras oficiais, concessionárias e parâmetros |
| `testes/teste_sintetico.py` | teste sem internet |
| `testes/erros_de_teste.py` | insere 50 tipos de erro numa cópia de um banco e confere as flags com o gabarito |

## Instalar

1. QGIS 4. O DSGTools não é preciso para revisar.
2. Copie esta pasta. No Claude Code, para `.claude/skills/revisor-ferrovia` do seu usuário. No Codex, abra o Codex dentro dela.
3. Confira, no Prompt de Comando, dentro da pasta: `sem_janela.bat testar`. No fim aparece `FUNCIONOU` ou `NÃO FUNCIONOU`, com o que mandar. Em Linux e macOS: `python3 sem_janela.py testar`.

O agente roda no Python do QGIS, sem abrir janela e sem servidor MCP. Se o QGIS não for achado, defina a variável `QGIS_PYTHON` com o caminho do `python-qgis.bat` (pasta `bin` do QGIS). O cliente precisa abrir imagens do disco, no mesmo computador.

**Com o QGIS aberto, por MCP** (opcional): instale o complemento **QGIS MCP** (de nkarasiak, testado o 0.16.4) e clique em Start Server; instale o `uv` (https://docs.astral.sh/uv/) e ligue o servidor ao cliente: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server` (no Codex, `codex mcp add qgis -- ...`). A ferramenta `execute_code` executa código no seu QGIS: use-a só com o servidor local.

## Usar

> Use o agente revisor-ferrovia sem janela, em 1:50.000. Imagem: C:\trabalho\mosaico.tif. Banco: C:\trabalho\folha1.gpkg. Área: C:\trabalho\area.gpkg. Pasta de trabalho: C:\trabalho\folha1_ferrovia.

Para ver o banco com as flags: `sem_janela.bat ver --pasta <sessão>`. Abre no QGIS uma **cópia** só de leitura; repetir o comando atualiza a cópia (F5 no QGIS).

Com o QGIS aberto, por MCP:

> Use o agente revisor-ferrovia. Revise as ferrovias na moldura selecionada, com a imagem "Ortoimagem". Pasta de trabalho: C:\trabalho\folha1_revisao.

Sem janela, o agente salva no banco. Com o QGIS aberto, as flags ficam em edição, para você conferir e salvar. O `relatorio_revisao.md` lista as flags, o que foi descartado e por quê, a imagem e as fontes usadas, e onde elas se contradizem. Depois, o agente executor pode agir como corretor.

## Como a flag é preenchida

| Campo | Conteúdo |
|---|---|
| `descricao` | o que está errado |
| `corrigido` | 2 (Não) |
| `subfase_id` | o que o operador informar; senão, vazio |
| `observacao` | `ferrovia_rev [pasta] código trecho fid` |

Regravar troca só as flags do agente ainda abertas. Flag de outra pessoa, corrigida ou com justificativa não é tocada. Uma impressão digital da camada de ferrovias, antes e depois, prova que nada mudou nela.

## Regras usadas

- Modelagem EDGV Topo 2.0 v1.1.0 e Topo 1.4.7, reconhecida pela camada.
- ET-ADGV 3.0, classe 1.11.5: trecho de no mínimo 10 mm (250 m); raio de topologia de 0,04 mm (1 m).
- Regras de atributação de `dsgoficial/configuracoes_producao`.
- Escolhas nossas, em `ferrovia_rev/dados/parametros.json`: linha a mais de 5 m dos trilhos ganha flag; quebra máxima de 12° na linha e 25° no entroncamento; linhas a menos de 2 mm (50 m) deviam ser uma só; ponta de viaduto ou túnel a mais de 12,5 m (PEC A) vai para conferência.

## Resultado do teste

Versão 0.3.0, imagem Google Satellite, só por ser teste. Cinco bancos do executor receberam 61 erros em lugares sorteados. O agente revisou sem abrir o gabarito.

| | Campinas/SP | Indubrasil/MS | Guaramirim/SC | Mula Preta/RS | Viaduto 13/RS | Total |
|---|---|---|---|---|---|---|
| Erros inseridos | 18 | 9 | 6 | 16 | 12 | 61 |
| Achados | 18 | 8 | 5 | 14 | 11 | 56 |
| Flags criadas | 21 | 9 | 7 | 15 | 14 | 66 |
| Camada de ferrovias alterada | não | não | não | não | não | |

- Dos 16 erros em viaduto, ponte e túnel, achou 14.
- Não achou: duas linhas divididas sem motivo cujas metades também tinham atributos trocados; uma ponta de viaduto 36 m fora; um viaduto de concreto dado como de metal; um número de linhas errado.
- A ferrovia planejada de Guaramirim, inserida como construída, foi apontada como linha sem trilhos. A conferência só aceitava o código de linha planejada e passou a aceitar este, porque sem o OpenStreetMap o DNIT não diz o que é planejado.
- As flags a mais são consequência dos erros inseridos, menos uma: em Campinas, o revisor achou um erro verdadeiro do executor, uma linha 37 m curta. Foi corrigido.
- O OpenStreetMap foi consultado só em Mula Preta.
- Outra rodada, com 114 erros novos e **só a parte automática**, sem olhar a imagem e só com o DNIT: 94 achados. Quase tudo o que faltou depende da imagem.
- Nos cinco bancos sem erros inseridos: nenhuma flag automática e 18 casos para confirmar.
- O teste cego veio antes do código R12 e do aviso de linha que acaba perto da moldura; a rodada automática, depois.
- Na 0.2.0, com o OpenStreetMap como fonte: 47 de 50 às cegas. Na 0.1.0: 69 de 71.

**Leia o número com cuidado.** Quem escreveu o detector também escreveu a lista de erros; o sorteio esconde o lugar, não o tipo. Os bancos vieram do executor, que usa as mesmas fontes que o revisor. Erros de um operador real podem ser outros.

## Limites

- O modo sem janela rodou no Windows (QGIS 4.2.3) só com a subfase de via; nesta, só em Linux, com dados simulados. 1:50.000 nesta subfase também não foi testado em área real.
- As ferramentas rodaram no QGIS 4.2.3 em Linux, com um processo novo a cada chamada, como faz o MCP. Ainda não testado pelo complemento MCP, no Windows, com Codex, nem com ortoimagem da DSG. Testado só com Claude.
- Linha fora dos trilhos, número de linhas e linha abandonada dependem de a IA olhar com atenção.
- Viaduto ou túnel que falta no banco só a imagem denuncia, salvo se a carta antiga o trouxer.
- Carta antiga só foi testada com dado simulado. Ponta de viaduto ou túnel na sombra ou na mata não dá para medir.
- A imagem não mostra a bitola mista nem a concessionária: aí o revisor só compara com as fontes. O DNIT não marca linha planejada: ela aparece como linha que nenhuma fonte traz, e a imagem decide.

## Licenças e créditos

- Este código: GPL 3 (`LICENSE`).
- Modelagem EDGV Topo: `dsgoficial/modelagens`, Apache 2.0. Regras de atributação: `dsgoficial/configuracoes_producao`, MIT, 1º Centro de Geoinformação. Convertidas para `ferrovia_rev/dados/modelo_ferrovia.json`.
- OpenStreetMap: © contribuidores do OpenStreetMap, ODbL; só consulta, nenhuma geometria dele vai para as flags. DNIT: camada pública de ferrovias. Nomes das empresas: IBGE, Anuário Estatístico do Brasil 2024.
- Google Satellite: os termos do Google restringem digitalizar a partir das imagens. O agente só a aceita em teste declarado.
