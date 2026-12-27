# Agente revisor de Planimetria

Versão 0.1.0, 27/12/2026. Em teste.

Agente de IA que revisa a subfase **Planimetria** na EDGV 3.0 Topo, para 1:25.000, com o QGIS aberto. Ele **não corrige nada**: cria flags em `aux_revisao_p`, `aux_revisao_l` e `aux_revisao_a`, com a descrição do erro, para o corretor resolver. Confere geometria, mínimos, atributos, a rede de energia, as fontes e o que a imagem mostra. Não usa aprendizado de máquina: um modelo que enxerga imagens (Claude, Codex ou outro) decide, e o código em Python do QGIS mede e desenha.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente e lista dos códigos |
| `AGENTS.md` | entrada para o Codex e outros |
| `plan_rev/` | ferramentas (Python do QGIS, sem instalar nada) |
| `plan_rev/dados/` | atributos, domínios, regras oficiais e parâmetros |
| `testes/teste_sintetico.py` | teste sem internet; usa a pasta criada pelo teste do executor |
| `testes/erros_de_teste.py` | insere 41 tipos de erro numa cópia de um banco e confere as flags com o gabarito |

## Instalar

1. QGIS 4 (testado no 4.4.1).
2. No QGIS: Complementos > Gerenciar e instalar complementos > **QGIS MCP** (de nkarasiak; os agentes anteriores usaram o 0.16.4). Clique em Start Server; a porta padrão é a 9876.
3. Instale o `uv` (https://docs.astral.sh/uv/). Depois ligue o servidor MCP ao seu cliente:
   - Claude Code: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Codex: `codex mcp add qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Outros: servidor stdio com o mesmo comando `uvx`.
4. Copie esta pasta. No Claude Code, para `.claude/skills/revisor-planimetria` do seu usuário. No Codex, abra o Codex dentro dela.
5. O DSGTools é recomendado: o agente roda os algoritmos dele para conferir ângulos, repetições e geometria.

O agente usa só a ferramenta `execute_code`; outro servidor MCP do QGIS que a tenha deve servir. Essa ferramenta executa código no seu QGIS: use-a só com o servidor local. O cliente precisa abrir imagens do disco, no mesmo computador do QGIS.



## Usar

Abra no QGIS o projeto com a imagem, o banco, a moldura, as vias, a ferrovia, a hidrografia, a área edificada e as edificações e peça:

> Use o agente revisor-planimetria. Revise a planimetria na moldura selecionada, com a imagem "Ortoimagem". Pasta de trabalho: C:\trabalho\folha1_revisao.

As flags ficam em edição, para você conferir e salvar. O `relatorio_revisao.md` lista as flags, o que foi descartado e por quê. Depois, o executor pode agir como corretor: ele lê essas flags e as fecha uma a uma.

Para revisar uma cópia do banco, salve e feche o banco no QGIS antes de copiar o arquivo: com ele aberto, as últimas edições podem estar no arquivo `-wal` ao lado e não ir na cópia.

## Como a flag é preenchida

| Campo | Conteúdo |
|---|---|
| `descricao` | o que está errado |
| `corrigido` | 2 (Não) |
| `subfase_id` | o que o operador informar; senão, vazio |
| `observacao` | `plan_rev [pasta] código e feição` |

Regravar troca só as flags do agente ainda abertas. Flag de outra pessoa, corrigida ou com justificativa não é tocada. Uma impressão digital das camadas de planimetria, antes e depois, prova que nada mudou nelas.

## Resultado dos testes

Cópias dos bancos extraídos pelo executor, com erros sorteados. O agente revisou sem abrir o gabarito.

| Ordem | Área | km² | Erros | Achados | De regra | Só imagem ou fonte | Flags |
|---|---|---|---|---|---|---|---|
| 1 | Luzimangues/TO | 15,72 | 54 | 46 | 29 de 32 | 17 de 22 | 62 |
| 2 | Campo Grande/MS | 4,16 | 40 | 38 | 28 de 29 | 10 de 11 | 48 |
| 3 | Norte de Palmas/TO | 15,73 | 35 | 35 | 24 de 24 | 11 de 11 | 45 |

- **Os testes 1 e 2 serviram para consertar o programa.** O teste 3 é o único feito com a versão entregue, sem ajuste depois.
- Dos 8 perdidos no teste 1, um era campo apagado que ninguém viu. Três foram vistos, mas a flag não entrou por falha do programa; quatro foram apontados com código ou nome que o gabarito não reconheceu. Hoje o programa e o gabarito aceitam esses casos.
- No teste 2, outra vez um campo apagado escapou. A linha que parava antes da moldura foi apontada, mas com outro código. Por isso a busca de campo ficou mais sensível.
- O teste 3 não tinha campo inteiro apagado, porque não coube no sorteio. **Campo que falta segue sendo o ponto fraco:** 2 perdidos em 2.
- No teste 1 o revisor achou ainda dois campos e um píer que faltavam de verdade no banco do executor.
- Nenhuma feição de planimetria foi alterada em nenhum dos testes.
- Trabalho a mais, com a busca mais sensível, em banco sem erro plantado: 25 casos para olhar em Campo Grande e 84 em Luzimangues, com 0 erro de regra nos dois. A IA precisa olhar e descartar um a um.
- Tempo de máquina: uns 40 s em 4,16 km² e uns 2 min em 15,7 km². O tempo da IA olhando não foi medido.

**Leia o número com cuidado.** Quem escreveu o detector também escreveu a lista de erros e extraiu as áreas; o sorteio esconde o lugar, não o tipo. Erros de um operador real podem ser outros, e a medida é otimista.

## Limites

- Sem alguém olhando, falta muito: no terreno simulado, só com o programa, saíram os 19 erros de regra e 2 dos 9 de imagem.
- Torre de comunicação, corte e aterro que faltam só são notados se uma fonte os trouxer.
- Ainda não testado pelo complemento MCP, no Windows, com Codex nem com ortoimagem da DSG.

## Regras, licenças e créditos

- EDGV Topo 2.0 v1.1.0 e Topo 1.4.7 (`dsgoficial/modelagens`, Apache 2.0); regras de atributação e fluxo de `dsgoficial/configuracoes_producao` (MIT, 1º Centro de Geoinformação); mínimos da ET-ADGV 3.0; ET-RDG 2025. Escolhas nossas em `plan_rev/dados/parametros.json`.
- Este código: GPL 3 (`LICENSE`).
- OpenStreetMap: © colaboradores, ODbL. Google Satellite: os termos do Google restringem digitalizar a partir das imagens. Sirva-se dela para teste.
