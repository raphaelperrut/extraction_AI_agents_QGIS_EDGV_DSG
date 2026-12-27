# Agente revisor de Verificação Final

Versão 0.1.0, 27/12/2026. Em teste.

Agente de IA que revisa a subfase **Verificação Final** na EDGV 3.0 Topo, para 1:25.000, com o QGIS aberto. Confere **todas as camadas ao mesmo tempo** e **não corrige nada**: cria flags em `aux_revisao_p`, `aux_revisao_l` e `aux_revisao_a`, com a descrição do erro, para o corretor resolver. Procura buraco na cobertura terrestre, feição menor que o mínimo, rede desligada, classes que se contradizem, atributo errado, ponto cotado que não combina com as curvas e o que só a imagem mostra. Não usa aprendizado de máquina: um modelo que enxerga imagens (Claude, Codex ou outro) decide, e o código em Python do QGIS mede e desenha.

## O que ele confere

| Código | Regras |
|---|---|
| C | buraco e sobreposição na cobertura; polígono sem centroide, com dois, ou com atributo diferente do dele; contorno sem linha que o feche, ou ao lado dela; vizinhas iguais sem limite; delimitador que não limita nada |
| M | vegetação e área edificada menores que 25 mm² (15.625 m²), somadas as vizinhas iguais; área mínima das demais classes; massa d'água com menos de 0,8 mm (20 m); ramo de via, ferrovia ou rio com menos de 10 mm (250 m) |
| K | ponta que quase toca, que passa ou que para antes da moldura; falta de nó; trechos sobrepostos ou partidos sem motivo; trecho isolado; rio com o sentido trocado; via ou ferrovia sobre água sem ponte, bueiro, vau nem túnel |
| R | via sobre ferrovia; edificação ou localidade na água; via que atravessa edificação; edificação genérica na área edificada; cota e cruzamento de curvas; brejo sem terreno sujeito a inundação; pontos da mesma classe quase no mesmo lugar; torre fora da linha de energia |
| A | atributo obrigatório vazio ou a preencher, valor fora da lista, espaço a mais, e as regras oficiais de atributo da DSG |
| P | falta de ponto cotado; cota igual à de uma curva ou que contradiz as vizinhas; cota mais alta; ponto na água, diferente do MDT ou perto demais de outro |
| G | geometria vazia, inválida ou repetida; vértice duplicado; `id` repetido; feição fora da moldura; ângulo menor que 10° |

As regras são as mesmas do executor. Além delas, `V01` é o que a IA vê na imagem. A lista dos 56 códigos está no `SKILL.md`.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente e lista dos códigos |
| `AGENTS.md` | entrada para o Codex e outros |
| `final_rev/` | ferramentas (Python do QGIS, sem instalar nada) |
| `final_rev/dados/` | atributos, domínios, regras oficiais e parâmetros |
| `testes/teste_sintetico.py` | teste sem internet |
| `testes/erros_de_teste.py` | insere 36 tipos de erro numa cópia de um banco e confere as flags com o gabarito |

## Instalar

1. QGIS 4 (testado no 4.2.3).
2. No QGIS: Complementos > Gerenciar e instalar complementos > **QGIS MCP** (de nkarasiak; testado o 0.16.4). Clique em Start Server; a porta padrão é a 9876.
3. Instale o `uv` (https://docs.astral.sh/uv/). Depois ligue o servidor MCP ao seu cliente:
   - Claude Code: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Codex: `codex mcp add qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Outros: servidor stdio com o mesmo comando `uvx`.
4. Copie esta pasta. No Claude Code, para `.claude/skills/revisor-verificacao-final` do seu usuário. No Codex, abra o Codex dentro dela.

O agente usa só a ferramenta `execute_code`; outro servidor MCP do QGIS que a tenha deve servir. Essa ferramenta executa código no seu QGIS: use-a só com o servidor local. O cliente precisa abrir imagens do disco, no mesmo computador do QGIS.

## Usar

Abra no QGIS a atividade com todas as camadas, a imagem, a moldura e, se houver, o MDT e peça:

> Use o agente revisor-verificacao-final. Revise a folha na moldura, com a imagem "Ortoimagem" e o MDT "mdt_folha". Pasta de trabalho: C:\trabalho\folha1_revisao.

As flags ficam em edição, para você conferir e salvar. O `relatorio_revisao.md` lista as flags, o que foi descartado e por quê. Depois, o agente executor pode agir como corretor: ele lê essas flags e as fecha uma a uma.

## Imagem e fontes

- **Imagem:** use a imagem que está no projeto do QGIS, arquivo local ou WMS. O Google Satellite serve só para teste e exemplo, nunca para produção: sem o pedido de teste, o agente recusa, e o relatório registra "TESTE".
- **Geometria:** é sempre a da imagem em uso.
- **Atributos**, em ordem de prioridade: 1) dados oficiais (IBGE, DNIT, ANA e outros órgãos); 2) cartas antigas do Exército, que o operador fornece; 3) dados não oficiais, como o OpenStreetMap.
- **OpenStreetMap:** só para consulta, para tirar dúvida. Nenhuma geometria dele é copiada, nem ajustada: diferir dele não é erro.

Este agente não altera feição nenhuma e não roda as rotinas finais do DSGTools, que são do executor.

## Como a flag é preenchida

| Campo | Conteúdo |
|---|---|
| `descricao` | o que está errado; com "Confirmar:" na frente, é pergunta |
| `corrigido` | 2 (Não) |
| `subfase_id` | o que o operador ou o sistema informar; senão, vazio |
| `observacao` | `final_rev [pasta] códigos em feição` |

Os erros de atributo da mesma feição saem juntos, numa flag. O mesmo erro em mais da metade de uma camada grande vira uma flag só. Uma impressão digital de todas as camadas, antes e depois, prova que nada mudou nelas.

## Resultado do teste

Cópias de dois bancos com todas as camadas, já passados pelo executor, com erros inseridos em lugares sorteados.

**Com a IA olhando a imagem**, sem abrir o gabarito, numa cópia de Campo Grande/MS (4,16 km²):

| | |
|---|---|
| Erros inseridos | 42 |
| Achados | 42 |
| Desses, só a imagem mostra (tipo de vegetação trocado) | 2 de 2 |
| Flags criadas | 73 |
| Camadas alteradas | nenhuma |

**Só as regras**, sem ninguém olhar, em outras 6 cópias:

| | Campo Grande, 3 cópias | Palmas/TO, 3 cópias | Total |
|---|---|---|---|
| Área de cada cópia | 4,16 km² | 10,92 km² | |
| Erros de regra inseridos | 122 | 111 | 233 |
| Achados | 122 | 111 | 233 |
| Tipo de vegetação trocado | 0 de 6 | 0 de 6 | 0 de 12 |
| Flags criadas | 230 | 531 | 761 |
| Tempo por cópia | 1 s | 2 s | |

- Tipo de vegetação trocado no polígono e no centroide é um erro que regra nenhuma vê. Por isso o passo de olhar janela por janela não pode ser pulado.
- As flags a mais não são todas engano. Sem erro plantado, Campo Grande já tinha 13 flags e Palmas 110, quase todas defeitos ou dúvidas da origem: atributos vazios, cruzamentos sem nó e ruas curtas da carta oficial. O resto é efeito dos erros inseridos: um polígono apagado deixa também um contorno sem delimitador.
- Nas rodadas anteriores escaparam um rio com sentido trocado, uma rua curta e um brejo com o tipo trocado; as regras foram ajustadas, e os números acima são da versão ajustada, em parte nas mesmas cópias.

**Leia o número com cuidado.** Quem escreveu o detector também escreveu a lista de erros; o sorteio esconde o lugar, não o tipo. Erros de um operador real podem ser outros.

## Limites

- As ferramentas rodaram no QGIS 4.2.3 em Linux. Ainda não testado pelo complemento MCP, no Windows, com Codex, com banco PostGIS do SAP nem com ortoimagem da DSG.
- O teste com a imagem foi um só, com Google Satellite, feito por quem já conhecia a área.
- Rio com o sentido trocado só aparece quando o nó fica sem saída ou, com MDT, quando o trecho sobe mais de 5 m. Em terreno plano, pode passar.
- As vias e a ferrovia de Campo Grande vieram de versões dos agentes que partiam do OpenStreetMap; as linhas de Palmas são da carta oficial. Nenhuma das duas áreas tem todas as classes da EDGV.

## Regras, licenças e créditos

- EDGV Topo 2.0 v1.1.0 e Topo 1.4.7 (`dsgoficial/modelagens`, Apache 2.0); regras de atributação de `dsgoficial/configuracoes_producao` (MIT, 1º Centro de Geoinformação); mínimos da ET-ADGV 3.0. Escolhas nossas em `final_rev/dados/parametros.json`.
- Este código: GPL 3 (`LICENSE`).
- Google Satellite: os termos do Google restringem digitalizar a partir das imagens. Só para teste e exemplo; na produção, use ortoimagem local ou WMS.
