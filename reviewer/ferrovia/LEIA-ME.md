# Agente revisor de Ferrovia

Versão 0.2.0, 26/12/2026. Em teste.

Agente de IA que revisa a subfase **Ferrovia** na EDGV 3.0 Topo, para 1:25.000, com o QGIS aberto. Ele **não corrige nada**: cria flags em `aux_revisao_p`, `aux_revisao_l` e `aux_revisao_a`, com a descrição do erro, para o corretor resolver. Confere geometria, rede, atributos e posição sobre os trilhos, compara com o OpenStreetMap e o DNIT e acusa ferrovia planejada que tenha entrado como construída. Confere também os **viadutos e túneis ferroviários**: o que falta, sobra, tem o tipo ou o nome errado, ou acaba no lugar errado. Não usa aprendizado de máquina: um modelo que enxerga imagens (Claude, Codex ou outro) decide, e o código em Python do QGIS mede e desenha.

## Novidades da 0.2.0

Códigos novos para viaduto, ponte e túnel (A07, F08 a F11, I02), conferência das duas pontas de cada um na imagem e oito tipos novos de erro no teste.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente e lista dos códigos |
| `AGENTS.md` | entrada para o Codex e outros |
| `ferrovia_rev/` | ferramentas (Python do QGIS, sem instalar nada) |
| `ferrovia_rev/dados/` | atributos, domínios, regras oficiais, concessionárias e parâmetros |
| `testes/teste_sintetico.py` | teste sem internet |
| `testes/erros_de_teste.py` | insere 50 tipos de erro numa cópia de um banco e confere as flags com o gabarito |

## Instalar

1. QGIS 4 (testado no 4.2.3).
2. No QGIS: Complementos > Gerenciar e instalar complementos > **QGIS MCP** (de nkarasiak, 0.16.4). Clique em Start Server; a porta padrão é a 9876.
3. Instale o `uv` (https://docs.astral.sh/uv/). Depois ligue o servidor MCP ao seu cliente:
   - Claude Code: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Codex: `codex mcp add qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Outros: servidor stdio com o mesmo comando `uvx`.
4. Copie esta pasta. No Claude Code, para `.claude/skills/revisor-ferrovia` do seu usuário. No Codex, abra o Codex dentro dela.

Se outro agente desta coleção já funciona no seu computador, basta o passo 4. O agente usa só a ferramenta `execute_code`, que executa código no seu QGIS: use-a só com o servidor local. O cliente precisa abrir imagens do disco, no mesmo computador do QGIS.

## Usar

> Use o agente revisor-ferrovia. Revise as ferrovias na moldura selecionada, com a imagem "Ortoimagem". Pasta de trabalho: C:\trabalho\folha1_revisao.

As flags ficam em edição, para você conferir e salvar. O `relatorio_revisao.md` lista as flags, o que foi descartado e por quê, e onde o DNIT e o OpenStreetMap se contradizem. Depois, o agente executor pode agir como corretor.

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

Ferrovias extraídas pelo agente executor em Campinas/SP, Indubrasil (Campo Grande/MS) e Guaramirim/SC. Os erros foram inseridos em lugares sorteados, em seis cópias (duas por área), e o agente revisou sem abrir o gabarito.

| | Campinas | Indubrasil | Guaramirim | Total |
|---|---|---|---|---|
| Erros inseridos | 41 | 19 | 11 | 71 |
| Achados | 40 | 18 | 11 | 69 |
| Flags criadas | 51 | 20 | 14 | 85 |
| Camada de ferrovias alterada | não | não | não | |

- A ferrovia planejada de Guaramirim, inserida como construída, foi apontada.
- Não achou: um nome trocado pelo de outra linha vizinha, e uma linha dividida sem motivo cujas metades tinham também recebido atributos diferentes.
- O nome trocado revelou uma falha: o DNIT era consultado com o nome que estava no banco. Foi corrigido.
- As flags fora do gabarito são consequência dos erros inseridos (quebra onde a linha foi deslocada, cruzamento sem nó onde o túnel foi apagado, resto de linha curto). Nenhuma caiu em trecho são.
- Um dos 69 (id repetido) a conferência automática tinha contado como perdido: a flag estava na outra feição do par.
- Segunda rodada, depois da correção, com 44 erros novos e **só a parte automática**, sem olhar a imagem: 39 achados. Dos cinco que faltaram, três dependem da imagem (dois números de linhas e uma linha abandonada).
- Nos três bancos sem erros inseridos: nenhuma flag automática e 12 casos para triagem, todos descartáveis pela imagem ou pelo DNIT.

### Viadutos e túneis (0.2.0)

Três cópias novas, com 50 erros sorteados, revisadas sem abrir o gabarito:

| | Mula Preta/RS | Viaduto 13/RS | Campinas/SP | Total |
|---|---|---|---|---|
| Erros inseridos | 20 | 14 | 16 | 50 |
| Achados | 18 | 14 | 15 | 47 |
| Dos quais em viaduto, ponte ou túnel | 8 de 9 | 6 de 6 | 4 de 5 | 18 de 20 |
| Flags criadas | 18 | 14 | 18 | 50 |

- Passaram um viaduto curto apagado ao lado de outro que ficou no banco (corrigido depois do teste) e uma linha dividida sem motivo. O terceiro, a ponta de um viaduto, foi apontado, mas a 53 m do lugar do gabarito, e a conferência contou como perdido.
- Outras duas rodadas, com 102 erros novos e **só a parte automática**: 89 achados. Mais da metade do que faltou só se vê na imagem.
- Bancos sem erros inseridos, cinco áreas: nenhuma flag automática.

**Leia o número com cuidado.** Quem escreveu o detector também escreveu a lista de erros; o sorteio esconde o lugar, não o tipo. Os bancos vieram do executor, que usa as mesmas fontes que o revisor. Erros de um operador real podem ser outros.

## Limites

- As ferramentas rodaram no QGIS 4.2.3 em Linux, com um processo novo a cada chamada, como faz o MCP. Ainda não testado pelo complemento MCP, no Windows, com Codex, nem com ortoimagem da DSG. Testado só com Claude.
- Linha fora dos trilhos, número de linhas e linha abandonada dependem de a IA olhar com atenção.
- Se o viaduto falta no banco e também no OpenStreetMap, só a imagem o denuncia. Ponta de viaduto ou túnel na sombra ou na mata não dá para medir.
- A imagem não mostra a bitola mista nem a concessionária: aí o revisor só compara com as fontes. Se o OpenStreetMap não marcar uma linha como planejada, só a imagem a denuncia.

## Licenças e créditos

- Este código: GPL 3 (`LICENSE`).
- Modelagem EDGV Topo: `dsgoficial/modelagens`, Apache 2.0. Regras de atributação: `dsgoficial/configuracoes_producao`, MIT, 1º Centro de Geoinformação. Convertidas para `ferrovia_rev/dados/modelo_ferrovia.json`.
- OpenStreetMap: © contribuidores do OpenStreetMap, ODbL. DNIT: camada pública de ferrovias. Nomes das empresas: IBGE, Anuário Estatístico do Brasil 2024.
- Google Satellite: os termos do Google restringem digitalizar a partir das imagens. Sirva-se dela para teste; na produção, use imagem com licença para isso.
