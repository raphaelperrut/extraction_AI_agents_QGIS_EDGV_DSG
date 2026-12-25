# Agente revisor de Via de Deslocamento

Versão 0.1.0, 25/12/2026. Em teste.

Agente de IA que revisa a subfase **Via de Deslocamento** na EDGV 3.0 Topo, para 1:25.000, com o QGIS aberto. Ele **não corrige nada**: cria flags em `aux_revisao_p`, `aux_revisao_l` e `aux_revisao_a`, com a descrição do erro, para o corretor resolver. Confere a geometria, a rede, os atributos e a posição sobre a imagem. Não usa aprendizado de máquina: um modelo que enxerga imagens (Claude, Codex ou outro) decide, e o código em Python do QGIS mede e desenha.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente e lista dos códigos |
| `AGENTS.md` | entrada para o Codex e outros |
| `via_rev/` | ferramentas (Python do QGIS, sem instalar nada) |
| `via_rev/dados/` | atributos, domínios, regras oficiais e parâmetros |
| `testes/teste_sintetico.py` | teste sem internet |
| `testes/erros_de_teste.py` | insere 37 tipos de erro numa cópia de um banco e confere as flags com o gabarito |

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
| `observacao` | `via_rev [pasta] código via fid` |

Regravar troca só as flags do agente ainda abertas. Flag de outra pessoa, corrigida ou com justificativa não é tocada. Uma impressão digital da camada de vias, antes e depois, prova que nada mudou nela.

## Regras usadas

- Modelagem EDGV Topo 2.0 v1.1.0 e Topo 1.4.7, reconhecida pela camada.
- ET-ADGV 3.0: via sem saída de no mínimo 10 mm (250 m); um eixo por pista só a partir de 2 mm (50 m) entre elas; raio de topologia de 0,04 mm (1 m).
- Regras de atributação de `dsgoficial/configuracoes_producao` e ângulo mínimo de 10° do workflow do DSGTools.
- Escolhas nossas, em `via_rev/dados/parametros.json`: linha a mais de 5 m do eixo ganha flag; ponta a menos de 10 m de outra via é falta de ligação; ziguezague é virada alternada acima de 20°.

## Resultado do teste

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

- As ferramentas rodaram no QGIS 4.2.3 em Linux, com um processo novo a cada chamada, como faz o MCP. Ainda não testado pelo complemento MCP, no Windows, com Codex, com ortoimagem da DSG, nem em área rural. Testado só com Claude.
- Regra acha erro de rede e de preenchimento. Linha fora da via, faixas e revestimento errados dependem de a IA olhar com atenção.
- `medir()` acusa muita coisa certa; por isso nada dela vira flag sem conferência.
- O OpenStreetMap pode estar errado ou velho. O agente aponta a diferença; não diz quem tem razão.

## Licenças e créditos

- Este código: GPL 3 (`LICENSE`).
- Modelagem EDGV Topo: `dsgoficial/modelagens`, Apache 2.0. Regras de atributação: `dsgoficial/configuracoes_producao`, MIT, 1º Centro de Geoinformação. Convertidas para `via_rev/dados/modelo_via.json`.
- OpenStreetMap: © contribuidores do OpenStreetMap, ODbL.
- Google Satellite: os termos do Google restringem digitalizar a partir das imagens. Sirva-se dela para teste; na produção, use imagem com licença para isso.
