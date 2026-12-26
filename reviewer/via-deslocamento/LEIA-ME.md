# Agente revisor de Via de Deslocamento

Versão 0.2.0, 26/12/2026. Em teste.

Agente de IA que revisa a subfase **Via de Deslocamento** na EDGV 3.0 Topo, para 1:25.000, com o QGIS aberto: vias, viadutos, túneis, aquedutos, oleodutos, gasodutos, teleféricos, passarelas, calçadões, travessias, hidrovias e pistas de pouso. Ele **não corrige nada**: cria flags em `aux_revisao_p`, `aux_revisao_l` e `aux_revisao_a`, com a descrição do erro, para o corretor resolver. Confere a geometria, a rede, os atributos e a posição sobre a imagem. Não usa aprendizado de máquina: um modelo que enxerga imagens (Claude, Codex ou outro) decide, e o código em Python do QGIS mede e desenha.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente e lista dos códigos |
| `AGENTS.md` | entrada para o Codex e outros |
| `via_rev/` | ferramentas (Python do QGIS, sem instalar nada) |
| `via_rev/dados/` | atributos, domínios, regras oficiais e parâmetros |
| `testes/teste_sintetico.py` | teste sem internet |
| `testes/erros_de_teste.py` | insere 37 tipos de erro nas vias de uma cópia de um banco e confere as flags com o gabarito |
| `testes/erros_de_transportes.py` | insere outros 20 tipos, em viadutos, dutos e demais transportes |

## Instalar

1. QGIS 4 (testado no 4.2.3).
2. No QGIS: Complementos > Gerenciar e instalar complementos > **QGIS MCP** (de nkarasiak, 0.16.4). Clique em Start Server; a porta padrão é a 9876.
3. Instale o `uv` (https://docs.astral.sh/uv/). Depois ligue o servidor MCP ao seu cliente:
   - Claude Code: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Codex: `codex mcp add qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Outros: servidor stdio com o mesmo comando `uvx`.
4. Copie esta pasta. No Claude Code, para `.claude/skills/revisor-via-deslocamento` do seu usuário. No Codex, abra o Codex dentro dela.

Se o agente executor já funciona no seu computador, basta o passo 4. O agente usa só a ferramenta `execute_code`, que executa código no seu QGIS: use-a só com o servidor local. O cliente precisa abrir imagens do disco, no mesmo computador do QGIS.

## Usar

Abra no QGIS o projeto com a imagem, o banco e a moldura e peça:

> Use o agente revisor-via-deslocamento. Revise as vias na moldura selecionada, com a imagem "Ortoimagem". Pasta de trabalho: C:\trabalho\folha1_revisao.

As flags ficam em edição, para você conferir e salvar. O `relatorio_revisao.md` lista as flags, o que foi descartado e por quê. Depois, o agente executor pode agir como corretor: ele lê essas flags e as fecha uma a uma.

## Como a flag é preenchida

| Campo | Conteúdo |
|---|---|
| `descricao` | o que está errado |
| `corrigido` | 2 (Não) |
| `subfase_id` | o que o operador informar; senão, vazio |
| `observacao` | `via_rev [pasta] código via fid`; fora das vias, letra e fid (`D3` é o duto 3) |

Regravar troca só as flags do agente ainda abertas. Flag de outra pessoa, corrigida ou com justificativa não é tocada. Uma impressão digital das camadas revisadas, antes e depois, prova que nada mudou nelas.

## Regras usadas

- Modelagem EDGV Topo 2.0 v1.1.0 e Topo 1.4.7, reconhecida pela camada.
- ET-ADGV 3.0: via sem saída de no mínimo 10 mm (250 m); um eixo por pista só a partir de 2 mm (50 m) entre elas; raio de topologia de 0,04 mm (1 m); duto, caminho aéreo e funicular de no mínimo 10 mm (250 m); travessia, passarela e pista de pouso de 0,8 mm (20 m); viaduto e túnel ficam mesmo quando menores.
- Na Topo 2.0, viaduto e túnel são atributo do trecho de via; na 1.4, também feição em `infra_elemento_viario_l`. Ponte, vau, bueiro e passagem em nível são de outro agente, e obra de ferrovia também.
- Regras de atributação de `dsgoficial/configuracoes_producao` e ângulo mínimo de 10° do workflow do DSGTools.
- Escolhas nossas, em `via_rev/dados/parametros.json`: linha a mais de 5 m do eixo ganha flag; ponta a menos de 10 m de outra via é falta de ligação; ziguezague é virada alternada acima de 20°.

## Resultado do teste

### Versão 0.2.0: vias, viadutos, túneis, dutos e demais transportes

Bancos do agente executor 0.2.0 em Cubatão/SP e na Serra do Mar/SP, com erros inseridos em lugares sorteados. O agente revisou sem abrir o gabarito.

| | Cubatão (1,47 km²) | Serra do Mar (2,08 km²) | Total (3,55 km²) |
|---|---|---|---|
| Vias | 87 | 38 | 125 |
| Outras feições de transporte | 14 | 3 | 17 |
| Erros inseridos | 43 | 25 | 68 |
| Achados | 42 | 24 | 66 |
| Erros de obra, duto e demais transportes, achados | 13 de 13 | 6 de 6 | 19 de 19 |
| Flags criadas | 49 | 30 | 79 |
| Flags fora do gabarito | 6 | 6 | 12 |
| Camada de vias alterada | não | não | não |

- Tempo: 7 min 24 s para as duas áreas, 3,55 km², da abertura do banco às flags salvas.
- Não achou: uma rua de asfalto anotada como terra (Cubatão) e uma via de 118 m que faltava na Serra. Nas duas pontas dessa via o agente apontou "via dividida sem motivo", sem perceber que faltava a via; o roteiro passou a avisar disso.
- Das 12 flags a mais, três são consequência de erros inseridos. Nove estão nos dados de origem: três pistas duplas com dois eixos a menos de 50 m, duas dúvidas sobre a sigla BR-050, uma rua sem nome, uma linha até 10 m fora da via, um revestimento duvidoso e uma passagem de 134 m que talvez falte.
- Obras e transportes tiveram tipos de erro próprios, 20 no total: viaduto onde não há, viaduto apagado, túnel no lugar de viaduto, passarela não extraída, vão no duto, duto repetido, duto abaixo do mínimo, tipo errado e outros.
- Ajustes feitos com os mesmos bancos: nomes como "José A Barbosa" e siglas de duto, antes de inserir os erros; dutos paralelos e linhas repetidas, durante a revisão e antes de abrir o gabarito. Depois do gabarito mudaram só o aviso do roteiro e o conferidor, que ficou mais rigoroso; o total de achados não mudou.

### Versão 0.1.0: vias urbanas e trevo

Vias extraídas pelo agente executor em Campo Grande/MS, com erros inseridos em lugares sorteados. O agente revisou sem abrir o gabarito.

| | Bairro (0,88 km²) | Trevo da BR-163 com a BR-262 (0,79 km²) |
|---|---|---|
| Vias | 185 | 93 |
| Erros inseridos | 35 | 36 |
| Achados | 35 | 35 |
| Flags criadas | 37 | 43 |
| Flags fora do gabarito | 1 | 7 |
| Camada de vias alterada | não | não |

- Não achou: uma faixa de conversão de 76 m, paralela a outra via, que faltava no trevo.
- Das oito flags a mais, uma era consequência de outro erro e deixou de aparecer nesta versão. As outras sete estão nos dados de origem: dois ids repetidos, um revestimento que muda no meio da via e quatro dúvidas de nome ou sigla.
- No bairro, a conferência automática marcou 34: a flag da linha deslocada estava na via certa, a 43 m do ponto do gabarito, além da tolerância de 25 m.
- Depois do teste foram ajustados três pontos (nome com letra, como "Rua A"; via curta em cruzamento não dividido; a flag repetida acima) e as provas foram refeitas em cinco bancos.
- Nos bancos sem erros inseridos, as regras acusaram só os dois ids repetidos, que são erro de verdade.

**Leia o número com cuidado.** Quem escreveu o detector também escreveu a lista de erros; o sorteio esconde o lugar, não o tipo. Erros de um operador real podem ser outros.

## Limites

- As ferramentas rodaram no QGIS 4.2.3 em Linux, com um processo novo a cada chamada, como faz o MCP. Ainda não testado pelo complemento MCP, no Windows, com Codex, com ortoimagem da DSG, nem em área rural de lavoura. Testado só com Claude.
- Pista de pouso, hidrovia, balsa em uso, calçadão, oleoduto e a EDGV Topo 1.4 foram conferidos só com dados simulados.
- Duto enterrado não aparece na imagem: sem fonte, o agente não tem como dizer que falta.
- Trecho dentro de túnel também não se confere na imagem; o agente compara com a fonte e olha as bocas.
- Regra acha erro de rede e de preenchimento. Linha fora da via, faixas e revestimento errados dependem de a IA olhar com atenção.
- `medir()` acusa muita coisa certa; por isso nada dela vira flag sem conferência.
- O OpenStreetMap pode estar errado ou velho. O agente aponta a diferença; não diz quem tem razão.

## Licenças e créditos

- Este código: GPL 3 (`LICENSE`).
- Modelagem EDGV Topo: `dsgoficial/modelagens`, Apache 2.0. Regras de atributação: `dsgoficial/configuracoes_producao`, MIT, 1º Centro de Geoinformação. Convertidas para `via_rev/dados/modelo_via.json`.
- OpenStreetMap: © contribuidores do OpenStreetMap, ODbL.
- Google Satellite: os termos do Google restringem digitalizar a partir das imagens. Sirva-se dela para teste; na produção, use imagem com licença para isso.
