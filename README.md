# Agentes de IA para extração de feições (EDGV 3.0 Topo)

Agentes de IA que extraem e revisam feições cartográficas no QGIS, na modelagem EDGV 3.0 Topo. A IA olha a imagem e os vetores e edita as camadas com as ferramentas do QGIS, no Python dele, sem abrir janela, ou no QGIS aberto, por MCP (Model Context Protocol). Não há treinamento de modelo nem segmentação por deep learning.

> **Em desenvolvimento.** Os agentes de via de deslocamento, de ferrovia, de hidrografia, de área edificada, de vegetação, de edificação, de interseção de hidrografia com transporte, de topônimos, de planimetria, de limites e de verificação final e os dois orquestradores estão em teste. Este é um projeto pessoal, não um produto oficial da DSG, e o resultado dos agentes precisa da conferência de um operador.

## Agentes

Cada agente especializado cuida de uma subfase da extração. Para quem trabalha com o SAP, os orquestradores são a porta de entrada: recebem a tarefa e chamam o especializado certo.

| Subfase | Extração ([`extractor`](extractor)) | Revisão ([`reviewer`](reviewer)) |
|---|---|---|
| **Orquestrador** (todas, pela fila do SAP) | [0.3.0, em teste](extractor/orquestrador/LEIA-ME.md) | [0.3.0, em teste](reviewer/orquestrador/LEIA-ME.md) |
| Via de deslocamento | [0.6.1, em teste](extractor/via-deslocamento/LEIA-ME.md) | [0.6.0, em teste](reviewer/via-deslocamento/LEIA-ME.md) |
| Ferrovia | [0.4.0, em teste](extractor/ferrovia/LEIA-ME.md) | [0.4.0, em teste](reviewer/ferrovia/LEIA-ME.md) |
| Hidrografia | [0.3.0, em teste](extractor/hidrografia/LEIA-ME.md) | [0.3.0, em teste](reviewer/hidrografia/LEIA-ME.md) |
| Área edificada | [0.6.0, em teste](extractor/area-edificada/LEIA-ME.md) | [0.6.0, em teste](reviewer/area-edificada/LEIA-ME.md) |
| Vegetação | [0.5.0, em teste](extractor/vegetacao/LEIA-ME.md) | [0.5.0, em teste](reviewer/vegetacao/LEIA-ME.md) |
| Edificação | [0.3.0, em teste](extractor/edificacao/LEIA-ME.md) | [0.3.0, em teste](reviewer/edificacao/LEIA-ME.md) |
| Interseção de hidrografia com transporte | [0.3.0, em teste](extractor/intersecao/LEIA-ME.md) | [0.3.0, em teste](reviewer/intersecao/LEIA-ME.md) |
| Topônimos | [0.3.0, em teste](extractor/toponimos/LEIA-ME.md) | [0.3.0, em teste](reviewer/toponimos/LEIA-ME.md) |
| Planimetria | [0.3.0, em teste](extractor/planimetria/LEIA-ME.md) | [0.3.0, em teste](reviewer/planimetria/LEIA-ME.md) |
| Limite especial e legal, com área sem dados | [0.3.0, em teste](extractor/limites/LEIA-ME.md) | [0.3.0, em teste](reviewer/limites/LEIA-ME.md) |
| Verificação final, com todas as camadas | [0.2.0, em teste](extractor/verificacao-final/LEIA-ME.md) | [0.2.0, em teste](reviewer/verificacao-final/LEIA-ME.md) |

Os agentes trabalham em 1:25.000 ou 1:50.000. Áreas grandes podem ser divididas em blocos, extraídos em paralelo e nunca vizinhos ao mesmo tempo.

As demais subfases entram na tabela quando o trabalho nelas começar.

## Como os agentes se dividem

1. **Executor** (`extractor`): desenha as feições sobre a imagem, com apoio das fontes disponíveis, e preenche os atributos. Não revisa o próprio trabalho: as dúvidas ficam escritas para o revisor.
2. **Revisor** (`reviewer`): confere o trabalho e marca os erros em uma camada auxiliar, sem corrigir as feições.
3. **Corretor** (`extractor`): o agente que extraiu volta ao trabalho e corrige os erros marcados.

## Orquestradores

Os orquestradores trabalham na fila do SAP (Sistema de Apoio à Produção), cada um com perfil próprio. O de extração faz execução e correção; o de revisão só cria flags.

1. **Atualiza os agentes.** Consulta as releases deste repositório e baixa para a própria pasta só os especializados que faltam ou estão mais antigos.
2. **Recebe a tarefa** do SAP e escolhe o especializado pela subfase e pela etapa.
3. **Faz a tarefa** pelo roteiro do especializado, confere as pendências e finaliza.
4. **Pergunta se pode iniciar a próxima.** Com o seu sim, escolhe de novo: mantém o agente ou troca.

Há três modos de trabalho:

| Modo | Finaliza no SAP | Inicia a próxima tarefa |
|---|---|---|
| **Padrão** | sem perguntar | pergunta antes |
| **Autônomo**, para adiantar a produção fora do expediente | sem perguntar | sem perguntar, até acabar a fila |
| **Acompanhado** | pergunta antes | pergunta antes |

O autônomo só liga quando o operador pede: "ligue o modo autônomo".

Leia antes de usar:

- **Finalizar no SAP não tem volta.** Para aprovar cada tarefa antes, peça o modo acompanhado.
- No modo autônomo, uma tarefa com pendência que o agente não pode resolver para a fila: ele a deixa em execução e escreve o motivo. Uma noite inteira de trabalho ainda não foi testada.
- Foram testados com um servidor SAP de verdade, mas com projeto, fila e tarefas de teste. O trabalho de extração foi simulado.
- Não foram testados no Windows nem no SAP da DSG. Comece pelo modo acompanhado e com uma unidade de trabalho de teste.
- O workflow oficial de via de deslocamento para no passo 22 até ser acertado no SAP, e com ele a fila do modo autônomo. O conserto está no [`LEIA-ME.md`](extractor/orquestrador/LEIA-ME.md).

Quem não usa o SAP pode chamar cada especializado diretamente.

## Imagem e fontes

Todos os agentes, executores e revisores, seguem estas regras:

- **Imagem de produção.** O agente usa a imagem que está aberta no projeto do QGIS: arquivo local ou WMS. **O Google Satellite nunca é usado em produção.** Ele aparece aqui só nos testes e nos exemplos.
- **Geometria.** A feição precisa casar com a imagem em uso, seja qual for a fonte.
- **Atributos.** Quando as fontes discordam, vale esta ordem:
  1. dados oficiais, como IBGE, DNIT e ANA;
  2. cartas antigas do Exército, que o operador fornece como insumo;
  3. dados não oficiais, como OpenStreetMap e Google Buildings.
- **OpenStreetMap só para consulta.** Por causa da licença (ODbL), o agente o consulta apenas para tirar dúvidas. **Nenhuma geometria do OpenStreetMap é copiada.** Ela serve de referência visual, e o agente desenha a feição sobre a imagem.

## Conferência final do executor

Ao terminar, todo executor roda duas rotinas do DSGTools na área em que trabalhou e corrige o que elas apontam:

1. **Geometrias inválidas**, com vértices duplicados e problemas parecidos.
2. **Vértices não compartilhados.** O agente insere os que faltam.

Os revisores não rodam essas rotinas, porque não modificam as feições.

## Exemplos

### Via de deslocamento

Testes em Campo Grande/MS, na Serra do Mar e em Cubatão/SP.

#### Executor

**Campo Grande/MS.** Um bairro de 0,88 km², feito em 5 min 30 s: 177 vias, 176 delas com o nome oficial do IBGE. A fonte do IBGE traz os lados das quadras, não a rua. O agente calcula o eixo e o põe sobre a rua que vê na imagem. As vias que nenhuma fonte tem, ele desenha pela imagem, desde que atendam à EDGV.

![Lados de quadra do IBGE, à esquerda, e eixo das ruas traçado pelo agente, à direita](docs/figuras/via_executor_fonte_e_agente.jpg)

Cada via recebe os atributos da EDGV 3.0 Topo, como tipo e número de faixas.

![Mapas das vias extraídas, por tipo e por número de faixas](docs/figuras/via_executor_mapa_bairro.jpg)

![Tabela de atributos das vias aberta no QGIS](docs/figuras/via_executor_tabela_bairro.png)

**Cubatão/SP.** Além das vias, o agente extrai os outros transportes da EDGV. Em 1,47 km², são 37 vias, 4 trechos de duto, 2 funiculares e 2 passarelas. O trecho enterrado do gasoduto, tracejado no mapa, segue a base do IBGE de 1:250.000, porque não aparece na imagem. O resto foi desenhado sobre a imagem. O tipo do oleoduto e dos funiculares veio de consulta ao OpenStreetMap.

![Vias, dutos, funiculares e passarelas extraídos em Cubatão](docs/figuras/via_executor_mapa_cubatao.jpg)

![Tabelas de atributos das vias, dos dutos e dos funiculares e passarelas de Cubatão](docs/figuras/via_executor_tabela_cubatao.png)

**Serra do Mar/SP, na versão 0.2.0.** O agente divide a rodovia em cada túnel, viaduto e ponte e preenche tipo, nome e material. São 7 túneis, 5 viadutos e 2 pontes em 2,08 km². Esta área não foi refeita: naquela versão, o agente ainda partia da geometria do OpenStreetMap e a ajustava à imagem. A 0.3.0 não faz mais isso.

![Vias extraídas na Serra do Mar, com túneis em vermelho, viadutos em rosa e pontes em azul](docs/figuras/via_executor_mapa_serra.jpg)

![Tabela de atributos das vias da Serra do Mar aberta no QGIS](docs/figuras/via_executor_tabela_serra.png)

**Gasto.** Desde a 0.5, na área rural o modelo só marca pontos e o programa traça e preenche. Desde a 0.6, na área urbana o programa monta as ruas do IBGE e o modelo confere na imagem e corrige. O método em que o modelo desenha tudo continua, como opção. Desde a 0.5 do revisor, o programa confere as regras e o IBGE, e o modelo só responde a duas perguntas sobre as figuras.

| Bloco de cerca de 16 km², em 1:50.000, com o Claude Sonnet | Executor, antes | Executor, agora (0.6.0) | Revisor, antes (0.4.1) | Revisor, agora (0.5.0) |
|---|---|---|---|---|
| Rural, tokens | 1,7 a 2 milhões | 61 mil | 1,2 milhão | cerca de 125 mil |
| Rural, custo | US$ 0,53 a 0,59 | US$ 0,25 | US$ 0,67 | cerca de US$ 0,48 |
| Urbana, tokens | cerca de 35 milhões | 265 mil | 10,7 milhões | 185 mil |
| Urbana, custo | cerca de US$ 8 | cerca de US$ 1 | US$ 4,33 | US$ 0,79 |

Custo a preço de lista, com geometria e atributos, medido no Windows em Campo Grande/MS. Rural antes: versão 0.4.1, 140 blocos em dois lotes. Rural agora: 3 blocos, já com a consulta ao OpenStreetMap (sem ela, 56 mil tokens e US$ 0,23). Urbana antes: média de 17 quartos de bloco (cerca de 4 km², 9 milhões de tokens e US$ 2,04 cada) com a versão 0.3.0, vezes quatro. Urbana agora: média de 4 quartos (66 mil tokens e US$ 0,24 cada), vezes quatro, medida com o protótipo desta versão. Revisor antes: 4 blocos rurais e 4 quartos urbanos (média de 2,7 milhões de tokens e US$ 1,08 por quarto, vezes quatro). Revisor agora: média de 4 quartos urbanos (46 mil tokens e US$ 0,20 cada) e de 4 quartos rurais (31 mil tokens e US$ 0,12 cada), vezes quatro; nos mesmos quartos rurais, a versão anterior gastou 680 mil tokens e US$ 0,40. No executor de antes, quase tudo eram tokens lidos do cache, mais baratos.

**Conferência final com o DSGTools.** Nenhuma geometria inválida. Vértices não compartilhados: nenhum em Campo Grande; em Cubatão, 9 antes e nenhum depois da correção.

#### Revisor

**Campo Grande/MS.** Para testar o revisor, foram inseridos erros de propósito nas vias. As flags que ele criou estão em vermelho.

![Flags do revisor em pontos, linhas e áreas sobre as vias](docs/figuras/revisor_flags.jpg)

![Nove erros apontados pelo revisor, vistos de perto](docs/figuras/revisor_exemplos.jpg)

Cada flag traz a descrição do erro e a via a corrigir. A tabela mostra as 37 flags de outro teste, em um bairro de Campo Grande, também com erros inseridos de propósito. As colunas `id`, `geocodigo` e `subfase_id` estão ocultas. A flag 6 dos pontos era efeito de outro erro e não aparece mais na versão 0.1.0.

![Tabela das flags do revisor nas camadas aux_revisao_p, aux_revisao_l e aux_revisao_a](docs/figuras/revisor_tabela_flags.png)

**Serra do Mar e Cubatão/SP.** O teste da versão 0.3.0 inclui viadutos, túneis, dutos e demais transportes. O revisor achou 67 dos 70 erros inseridos, em 3,55 km². O número é otimista, porque o mesmo autor escreveu o detector e a lista de erros, e as áreas já eram conhecidas de outro teste.

O OpenStreetMap entrou só no fim, como consulta: quando ele indica uma via que falta, o revisor marca um retângulo onde olhar, sem copiar a linha. As vias e os dutos ao fundo das figuras são do executor 0.2.0, que ainda ajustava linhas do OpenStreetMap.

![Flags do revisor na Serra do Mar](docs/figuras/via_revisor_flags_serra.jpg)

![Seis casos da Serra do Mar vistos de perto](docs/figuras/via_revisor_exemplos_serra.jpg)

![Tabela com as 28 flags da Serra do Mar](docs/figuras/via_revisor_tabela_flags_serra.png)

![Flags do revisor em Cubatão](docs/figuras/via_revisor_flags_cubatao.jpg)

![Nove casos de Cubatão vistos de perto, com dutos, passarelas e uma passagem que talvez falte](docs/figuras/via_revisor_exemplos_cubatao.jpg)

![Tabela com as 50 flags de Cubatão](docs/figuras/via_revisor_tabela_flags_cubatao.png)

### Ferrovia

Testes em Guaramirim/SC, no pátio Boa Vista, em Campinas/SP, em Indubrasil, em Campo Grande/MS, e em duas áreas da Ferrovia do Trigo, no Rio Grande do Sul. Na versão 0.3.0, as cinco áreas, com 28,4 km², foram desenhadas do zero sobre a imagem.

#### Executor

O agente desenha a linha sobre os trilhos vistos na imagem e tira do DNIT a bitola, a concessionária e o nome. O traçado do DNIT não é usado, porque é grosseiro: neste trecho de Guaramirim, passa fora dos trilhos.

![Traçado do DNIT fora dos trilhos, à esquerda, e linha desenhada pelo agente, à direita](docs/figuras/ferrovia_executor_desenho.jpg)

**Guaramirim/SC.** Só entra no banco ferrovia construída. Aqui havia uma planejada, de 929 m, que ficou de fora e foi listada no relatório.

![Ferrovias extraídas em Guaramirim/SC](docs/figuras/ferrovia_executor_mapa.jpg)

![Tabela de atributos das ferrovias extraídas em Guaramirim/SC](docs/figuras/ferrovia_executor_tabela_guaramirim.png)

**Campinas/SP.** Pátio com linhas simples, duplas e múltiplas, dois viadutos, um túnel e bitolas larga e mista.

![Ferrovias extraídas no pátio Boa Vista, em Campinas/SP](docs/figuras/ferrovia_executor_mapa_campinas.jpg)

![Tabela de atributos das ferrovias extraídas em Campinas/SP](docs/figuras/ferrovia_executor_tabela.png)

**Indubrasil, Campo Grande/MS.** Em laranja, os trechos que o agente interpretou como abandonados, por haver casas ou mato sobre o leito.

![Ferrovias extraídas em Indubrasil, com os trechos abandonados em laranja](docs/figuras/ferrovia_executor_mapa_indubrasil.jpg)

![Tabela de atributos das ferrovias extraídas em Indubrasil](docs/figuras/ferrovia_executor_tabela_indubrasil.png)

**Ferrovia do Trigo/RS.** Duas áreas, com 18 km² no total, 6 viadutos e 7 túneis. O agente divide a linha nas pontas de cada um e preenche tipo, nome, material e posição. O traçado dentro do túnel é estimado entre as duas bocas. Os nomes dos três viadutos e a posição de parte das bocas, escondidas pela sombra e pela mata, tiveram ajuda de consulta ao OpenStreetMap.

![Ferrovia extraída na área do Viaduto Mula Preta, com viadutos em vermelho e túneis tracejados](docs/figuras/ferrovia_executor_mapa_mulapreta.jpg)

![Os três viadutos da área Mula Preta, com as pontas marcadas](docs/figuras/ferrovia_executor_viadutos_mulapreta.jpg)

![Tabela de atributos da área Mula Preta](docs/figuras/ferrovia_executor_tabela_mulapreta.png)

![Ferrovia extraída na área do Viaduto 13, com viadutos em vermelho e túneis tracejados](docs/figuras/ferrovia_executor_mapa_viaduto13.jpg)

![Os três viadutos da área Viaduto 13, com as pontas marcadas](docs/figuras/ferrovia_executor_viadutos_viaduto13.jpg)

![Tabela de atributos da área Viaduto 13](docs/figuras/ferrovia_executor_tabela_viaduto13.png)

A linha segue o tabuleiro visto na imagem. Como a imagem não corrige a altura, um viaduto alto aparece deslocado: no Viaduto 13, cerca de 36 m em relação à base dos pilares, mais que os 12,5 m do PEC A.

**Conferência final com o DSGTools.** Nenhuma geometria inválida nas cinco áreas. Só Campinas tinha vértices não compartilhados, 2, e não sobrou nenhum depois da correção.

#### Revisor

Também aqui os erros foram inseridos de propósito. O revisor achou 56 dos 61, sendo 14 dos 16 em viaduto, ponte ou túnel. O número é otimista, porque o mesmo autor escreveu o detector e os erros. O número no mapa é o da flag na tabela.

**Guaramirim/SC.** Um dos erros foi a ferrovia planejada, posta no banco como se estivesse construída. É a flag 1, que pergunta se há trilhos na imagem, porque o DNIT não marca linha planejada.

![Flags do revisor de ferrovia em Guaramirim/SC](docs/figuras/ferrovia_revisor_flags.jpg)

![Tabela com as 7 flags de Guaramirim/SC](docs/figuras/ferrovia_revisor_tabela_flags.png)

**Campinas/SP**

![Flags do revisor de ferrovia em Campinas/SP](docs/figuras/ferrovia_revisor_flags_campinas.jpg)

![Tabela com as 21 flags de Campinas/SP](docs/figuras/ferrovia_revisor_tabela_flags_campinas.png)

**Indubrasil, Campo Grande/MS**

![Flags do revisor de ferrovia em Indubrasil](docs/figuras/ferrovia_revisor_flags_indubrasil.jpg)

![Tabela com as 9 flags de Indubrasil](docs/figuras/ferrovia_revisor_tabela_flags_indubrasil.png)

**Ferrovia do Trigo/RS.** Os erros incluem viadutos e túneis com tipo, nome, material ou ponta errados.

![Flags do revisor na área Mula Preta](docs/figuras/ferrovia_revisor_flags_mulapreta.jpg)

![Tabela com as 15 flags da área Mula Preta](docs/figuras/ferrovia_revisor_tabela_flags_mulapreta.png)

![Flags do revisor na área Viaduto 13](docs/figuras/ferrovia_revisor_flags_viaduto13.jpg)

![Tabela com as 14 flags da área Viaduto 13](docs/figuras/ferrovia_revisor_tabela_flags_viaduto13.png)

### Hidrografia

Testes em duas áreas do Tocantins: Ribeirão Taquaruçu, em Palmas, e Barragem de Lajeado, no Rio Tocantins.

#### Executor

O agente acha os vales no modelo digital de terreno (MDT) e leva a linha para a mata ciliar na imagem.

![Drenagem ajustada à mata ciliar, com massas d'água e curvas de nível, em dois trechos](docs/figuras/hidrografia_executor_mata_ciliar.jpg)

**Ribeirão Taquaruçu**

![Drenagem, massas d'água, ilhas, barragem e curvas de nível no Ribeirão Taquaruçu](docs/figuras/hidrografia_executor_mapa_taquarucu.jpg)

![Tabela de atributos dos trechos de drenagem do Ribeirão Taquaruçu](docs/figuras/hidrografia_executor_tabela_drenagem_taquarucu.png)

![Tabela de atributos das demais feições do Ribeirão Taquaruçu](docs/figuras/hidrografia_executor_tabela_outras_taquarucu.png)

**Barragem de Lajeado.** Além da drenagem, há barragens, comporta, rocha em água e corredeira.

![Drenagem, reservatório, barragens e demais feições em Lajeado](docs/figuras/hidrografia_executor_mapa_lajeado.jpg)

![Tabela de atributos dos trechos de drenagem de Lajeado](docs/figuras/hidrografia_executor_tabela_drenagem_lajeado.png)

![Tabela de atributos das demais feições de Lajeado](docs/figuras/hidrografia_executor_tabela_outras_lajeado.png)

**Conferência final com o DSGTools.** A extração acima é da versão 0.1; as rotinas rodaram com a 0.2.0. Cada par mostra quantos pontos elas acusaram e quantos sobraram depois da correção:

| | Ribeirão Taquaruçu, 24,6 km² | Lajeado, 19,4 km² |
|---|---|---|
| Geometria inválida | 0 e 0 | 0 e 0 |
| Vértice não compartilhado em interseção | 20 e 0 | 86 e 0 |
| Vértice não compartilhado em segmento | 100 e 7 | 353 e 3 |

Os 10 pontos que sobraram ficam para o agente redesenhar. A prioridade entre as fontes de nomes só foi testada com camadas simuladas.

#### Revisor

Os erros foram inseridos de propósito. As flags estão em laranja. O teste é da versão 0.1.0; a 0.2.0 só mudou a comparação de nomes com as fontes.

**Ribeirão Taquaruçu.** O revisor achou os 35 erros inseridos.

![Flags do revisor de hidrografia no Ribeirão Taquaruçu](docs/figuras/hidrografia_revisor_flags_taquarucu.jpg)

![Tabela com as 45 flags do Ribeirão Taquaruçu](docs/figuras/hidrografia_revisor_tabela_flags_taquarucu.png)

**Barragem de Lajeado.** O revisor achou 33 dos 36 erros inseridos. Uma das flags está errada: a "soleira" é uma corredeira pequena.

![Flags do revisor de hidrografia em Lajeado](docs/figuras/hidrografia_revisor_flags_lajeado.jpg)

![Tabela com as 46 flags de Lajeado](docs/figuras/hidrografia_revisor_tabela_flags_lajeado.png)

### Área edificada

Teste em 4,16 km² no oeste de Campo Grande/MS. As vias que servem de limite vieram do agente de vias 0.1.2, que ainda aproveitava linhas do OpenStreetMap; os delimitadores foram desenhados sobre a imagem.

#### Executor

O agente fecha os polígonos com as vias, a ferrovia e a hidrografia já extraídas, desenha os delimitadores que faltam (em rosa), une as quadras vizinhas de mesmos atributos e põe um centroide em cada área unida. No teste, 121 quadras viraram 3 áreas.

**Curva de nível não fecha polígono**, porque é relevo e não uma linha no terreno. Onde só ela passa, o agente desenha o delimitador pela imagem. Com 174 curvas abertas no projeto, o resultado do teste foi o mesmo.

> O workflow de área edificada do DSGTools usa toda rua como limite e, com um centroide por área unida, fecha só a quadra do centroide. Para usá-lo, grave com `por_quadra=True`. Os detalhes estão no [`LEIA-ME.md`](extractor/area-edificada/LEIA-ME.md) do executor.

![Imagem e resultado da extração de área edificada em Campo Grande](docs/figuras/area-edificada_executor_mapa.jpg)

Avenida, alça ou canteiro sem construção não liga duas áreas: cada lado fecha o seu polígono.

![Avenida e canteiros que ligavam as áreas na versão 0.2.0 e ficam fora na 0.3.0](docs/figuras/area-edificada_executor_passagem.jpg)

![Tabela de atributos dos 3 centroides](docs/figuras/area-edificada_executor_tabela.png)

Na conferência final, as rotinas do DSGTools apontaram 1 geometria inválida e 177 vértices não compartilhados. Depois da correção restaram 21 vértices, nenhum nas camadas de área edificada: 19 entre a via e a ferrovia, de outras subfases, e 2 na moldura.

O executor também corrige as flags do revisor. Neste exemplo, a avenida e a mata estavam incluídas na área, e um delimitador tinha sido apagado.

![Área edificada antes e depois da correção pelo executor](docs/figuras/area-edificada_executor_correcao.jpg)

#### Revisor

O revisor apontou os 32 erros inseridos de propósito, com 41 flags (em círculos). Em dois deles, o lugar estava certo, mas o código não era o previsto na lista de acertos. Sem esses dois, seriam 30. Essa revisão é da versão 0.3.0; as regras e a leitura da imagem não mudaram na 0.4.0.

A versão 0.5.0 aponta também a área fechada por curva de nível e manda conferir o delimitador que corre em cima de uma. As duas regras novas só foram testadas com dados simulados.

![Banco sem erros e banco com os erros inseridos e as flags do revisor de área edificada](docs/figuras/area-edificada_revisor_flags.jpg)

![Tabela com as 41 flags do revisor de área edificada](docs/figuras/area-edificada_revisor_tabela_flags.png)

### Vegetação

Testes em duas cidades:

- **Campo Grande/MS**, 4,16 km², com as vias, a ferrovia, a hidrografia e a área edificada extraídas por versões anteriores dos agentes deste repositório. Nelas, as linhas de via e de ferrovia que fecham parte dos polígonos ainda partiam do OpenStreetMap.
- **Palmas/TO**, duas áreas, com 19,76 km² no total. Esses limites vieram da carta oficial 1:25.000, por isso aqui só entram as tabelas e um recorte sem linhas dela.

#### Executor

O agente separa a imagem por cor, brilho e textura, dá a cada pedaço um tipo da EDGV e desenha o delimitador onde o tipo muda e nenhuma linha existente separa. Cada polígono fechado leva um centroide, de um tipo só.

**Curva de nível não fecha polígono**, porque é relevo e não uma linha no terreno. Onde só ela passa, o agente desenha o delimitador pela imagem.

**Campo Grande.** São 61 polígonos, de 9 tipos. O tipo de 2 deles veio do polígono vizinho, e o dos outros, da imagem.

![Imagem e vegetação extraída no oeste de Campo Grande](docs/figuras/vegetacao_executor_mapa_campo-grande.jpg)

![Tabela com os tipos, os atributos e os hectares dos 61 centroides de Campo Grande](docs/figuras/vegetacao_executor_tabela_campo-grande.png)

**Palmas.** São 172 polígonos nas duas áreas.

![Tabela com os tipos, os atributos e os hectares dos 172 centroides de Palmas](docs/figuras/vegetacao_executor_tabela_palmas.png)

Onde há brejo ou pântano, o agente cria também o polígono de **terreno sujeito a inundação**, com o mesmo contorno. Fora do brejo, esse terreno só entra com uma fonte ou com um motivo escrito.

![Imagem de um brejo em Palmas e, ao lado, o terreno sujeito a inundação extraído sobre ele](docs/figuras/vegetacao_executor_tsi_palmas.jpg)

![Tabela com os atributos e os hectares dos quatro terrenos sujeitos a inundação de Palmas](docs/figuras/vegetacao_executor_tabela_tsi_palmas.jpg)

**Conferência final com o DSGTools, em Palmas.** Cada par mostra quantos pontos as rotinas acusaram e quantos sobraram na vegetação depois da correção. Os hectares por tipo não mudaram.

| | Área norte, 10,92 km² | Área sul, 8,84 km² |
|---|---|---|
| Geometria inválida | 5 e 0 | 2 e 0 |
| Vértice não compartilhado | 3.710 e 0 | 402 e 0 |

Na área norte restaram 2 pontos entre camadas de outras subfases, que o relatório lista.

#### Revisor

**Campo Grande.** O revisor achou os 22 erros inseridos de propósito. O número é otimista, porque ele já conhecia a área e a lista de erros.

![Flags do revisor de vegetação em Campo Grande](docs/figuras/vegetacao_revisor_flags_campo-grande.jpg)

![Tabela com as 25 flags de Campo Grande](docs/figuras/vegetacao_revisor_tabela_flags_campo-grande.png)

**Palmas.** Sem abrir a lista de erros, o revisor achou 61 dos 64: os 51 que as regras alcançam e 10 dos 13 que só a imagem mostra.

![Tabela com as 78 flags das duas áreas de Palmas](docs/figuras/vegetacao_revisor_tabela_flags_palmas.png)

**Terreno sujeito a inundação.** Num teste à parte, também em Palmas, o revisor 0.3.0 achou os 46 erros inseridos:

| | Área sul | Área norte | Total |
|---|---|---|---|
| Erros inseridos | 36 | 10 | 46 |
| Achados | 36 | 10 | 46 |
| Flags criadas | 49 | 12 | 61 |

São erros que uma regra pega, e o mesmo autor escreveu o detector e a lista de erros. O teste não mede a várzea que só um olho treinado vê.

**Polígono fechado por curva de nível.** A versão 0.4.0 aponta esse erro e cobra o delimitador. Em Palmas, delimitadores foram trocados por curvas simuladas, e o revisor apontou os 15 trechos. Falta testar com as curvas de uma carta.

### Edificação

Teste no oeste de Campo Grande/MS, 4,16 km², com as vias, a ferrovia, a hidrografia e a área edificada extraídas pelos agentes deste repositório.

#### Executor

O agente consulta a área edificada do banco. Fora dela, extrai todas as edificações. Dentro dela, só as identificadas, como escolas, unidades de saúde e indústrias, e os depósitos. A partir de 625 m² a feição é polígono, com cantos de 90 graus; menor que isso, é ponto.

São 69 edificações e 18 depósitos. O programa propõe telhados pela cor, forma e sombra, e a IA olha a imagem, aceita, descarta e desenha o que faltou: neste teste, cerca de metade.

![Imagem e edificações extraídas no oeste de Campo Grande](docs/figuras/edificacao_executor_antes_depois.jpg)

![Detalhe com a indústria e os tanques de tratamento em polígono e as edificações menores em ponto](docs/figuras/edificacao_executor_detalhe.jpg)

Não havia fonte oficial nem carta antiga para esta área. Por isso, o tipo de 7 edificações e o nome de 6 vieram de consulta ao OpenStreetMap, conferida na imagem, e saem na lista para confirmar em campo. O endereço ficou vazio, porque só entra de fonte oficial ou do operador. Os contornos foram desenhados sobre a imagem.

![Tabela com os atributos das 87 feições](docs/figuras/edificacao_executor_atributos.png)

Na conferência final com o DSGTools não havia geometria inválida. Os 6 vértices não compartilhados, onde três prédios cruzam o limite da área edificada, foram inseridos, e a segunda rodada não achou nenhum. Duas ressalvas: a rotina de ângulos aponta esses vértices, que ficam no meio de lados retos, e a de geometria inválida dá 2 alarmes falsos quando o banco está em graus.

#### Revisor

O revisor achou os 38 erros inseridos de propósito numa cópia do banco: 21 que as regras alcançam e 17 que só a imagem ou a fonte mostram. O número é otimista, porque o mesmo autor escreveu o detector e a lista de erros. Na 0.2.0, as checagens rodaram de novo, com os mesmos casos, mas as decisões da IA são as da 0.1.0, repetidas.

![Flags do revisor de edificação, numeradas](docs/figuras/edificacao_revisor_flags.jpg)

![Tabela com as 40 flags, com a mesma numeração](docs/figuras/edificacao_revisor_tabela_flags.png)

Antes de criar a flag, a IA olha cada suspeita em pares de recortes, sem e com os vetores. Este exemplo é da versão 0.1.0.

![Painel de recortes que a IA usa para conferir as suspeitas](docs/figuras/edificacao_revisor_triagem.jpg)

### Interseção de hidrografia com transporte

Testes em duas cidades:

- **Campo Grande/MS**, 4,16 km², com as vias, a ferrovia e a hidrografia extraídas por versões anteriores dos agentes deste repositório. Nelas, as linhas de via e de ferrovia que aparecem nos mapas ainda partiam do OpenStreetMap.
- **Palmas/TO**, quatro áreas, com 281 km² no total. As vias e a drenagem vieram da carta oficial 1:25.000, sem as obras, por isso só as tabelas da maior área estão aqui.

#### Executor

O agente acha cada cruzamento de via ou ferrovia com água, olha a imagem e decide entre ponte, galeria ou bueiro, vau, túnel sob a água e via sobre barragem. Depois divide as linhas nas pontas da obra e preenche os atributos.

A EDGV Topo não tem classe para passagem em nível. Ela vai para uma camada auxiliar de pontos, `aux_passagem_nivel_p`.

**Campo Grande.** Só pela imagem, sem outra fonte, os 6 cruzamentos deram uma galeria de 67 m sob quatro pistas, uma ponte ferroviária, que já estava no banco, e uma passagem em nível. Um cruzamento ficou sem obra, porque a drenagem do banco está cerca de 100 m fora do lugar.

![Galeria, ponte ferroviária e passagem em nível no oeste de Campo Grande](docs/figuras/intersecao_executor_mapa.jpg)

![Tabela de atributos das obras de Campo Grande](docs/figuras/intersecao_executor_tabela.png)

**Palmas.** A tabela compara o resultado com a carta oficial. As duas colunas medem coisas diferentes: na 0.2.0, é a sugestão do programa aceita sem conferência na imagem e sem fonte nenhuma; na 0.1.0, é a decisão da IA, que olhava a imagem e lia o OpenStreetMap. A decisão da IA sem o OpenStreetMap ainda não foi medida.

| Obra na carta oficial | 0.2.0, só a sugestão do programa | 0.1.0, IA com OpenStreetMap |
|---|---|---|
| Bueiro | 38 de 45 | 43 de 45 |
| Ponte | 13 de 18 | 8 de 18 |
| Vau | 0 de 4 | 1 de 4 |

Ponte pequena e vau são o ponto fraco, porque a mata os esconde na imagem. Uma camada de pontes do DNIT ou uma carta antiga deve ajudar, mas nenhuma das duas foi testada em área real.

Em outros 41 cruzamentos, a carta não tem obra, e o agente lançou uma, como pede a regra.

Na conferência final, as rotinas do DSGTools não deixaram nenhum apontamento, nem em Campo Grande nem em Palmas. Uma ressalva: em cerca de 145 execuções do teste automático, uma parou sem mensagem durante essas rotinas, e a causa não foi achada. No primeiro uso, trabalhe numa cópia do banco.

Atributos da maior área de Palmas, com a sugestão do programa, sem conferência na imagem:

![Tabela de atributos das 33 obras da maior área de Palmas, com a sugestão do programa](docs/figuras/intersecao_executor_tabela_palmas.png)

#### Revisor

O revisor achou 54 dos 56 erros inseridos de propósito em três áreas. Os dois perdidos são uma ponte e um vau trocados por bueiro. O número é otimista, porque o mesmo autor escreveu o detector e a lista de erros. Ele e as figuras são da versão 0.1.0, que lia o OpenStreetMap. Na 0.2.0, só a parte de regra foi repetida, e as 43 indicações saíram de novo.

**Campo Grande.** Os números do mapa não são os da tabela.

![Flags do revisor de interseção em Campo Grande e recortes dos casos duvidosos](docs/figuras/intersecao_revisor_flags.jpg)

![Tabela com as 7 flags de Campo Grande](docs/figuras/intersecao_revisor_tabela_flags.png)

**Palmas**

![Tabela com as 30 flags da maior área de Palmas](docs/figuras/intersecao_revisor_tabela_flags_palmas.png)

### Topônimos

Teste em duas folhas 1:25.000 de Palmas/TO, com 379 km² no total. Os mapas desse teste mostram linhas da carta oficial, por isso só as tabelas estão aqui. Os nomes nelas vêm da carta 1:25.000 da DSG e do IBGE. O OpenStreetMap não entrou no teste.

#### Executor

O agente reúne nomes do IBGE, de outros dados oficiais e de cartas antigas, nessa ordem de prioridade, confere o lugar na imagem e grava localidades e topônimos fisiográficos, como serra, morro e praia. A fonte de cada nome vai para o campo `observacao`. Nome que só o OpenStreetMap traz não entra no banco: vai para o relatório, como nome a confirmar.

| | Folha do Jaú | Folha de Luzimangues |
|---|---|---|
| Topônimos gravados | 27 | 49 |
| Nomes no vetor oficial | 32 | 53 |
| Achados | 26 | 49 |

- **A carta lida foi a própria carta oficial.** O teste mede a leitura, não a completude com uma carta antiga de verdade.
- **O IBGE não substitui a carta antiga.** Nas oito folhas 1:25.000 de Palmas, o arquivo de localidades do Censo 2022 traz 11 lugares, contra 216 localidades e nomes locais do vetor oficial. Ele serve para o tipo do lugar e para a zona rural.
- Sem carta antiga, falta a maior parte dos nomes.
- O IBGE trouxe 3 lugares na folha de Luzimangues, um deles ausente do vetor oficial, e nenhum na do Jaú.

![Tabela com os atributos e a fonte dos 27 topônimos da folha do Jaú](docs/figuras/toponimos_executor_tabela.png)

#### Revisor

O revisor achou 61 dos 64 erros inseridos de propósito. Para os três perdidos, o programa ganhou checagens novas, e a repetição achou os 64. O número é otimista, porque o mesmo autor escreveu o detector e a lista de erros, e a leitura da carta foi a mesma do executor.

![Tabela com as 42 flags da folha de Luzimangues](docs/figuras/toponimos_revisor_tabela_flags.png)

### Planimetria

Testes no oeste de Campo Grande/MS, 4,16 km², e no leste de Palmas/TO, 9,17 km². A versão 0.2.0 trabalhou só pela imagem: sem dado oficial, sem carta antiga e sem copiar nada do OpenStreetMap.

#### Executor

O agente extrai campos, quadras e pistas de competição, pátios, cemitérios, extração mineral, energia, comunicação, pistas de pouso, atracadouros, dutos, cortes e aterros, elementos fisiográficos e outras feições da planimetria. Desenha pela imagem e tira os atributos das fontes que o operador abrir no projeto.

**Campo Grande.** São 29 feições. Sem fonte, nenhuma saiu com nome.

![Campos, pátio, subestação, linhas e torres de energia extraídos no oeste de Campo Grande](docs/figuras/planimetria_executor_mapa.jpg)

![Tabela com os atributos das 29 feições](docs/figuras/planimetria_executor_tabela.png)

**Palmas.** O agente trabalhou sem ver a planimetria da carta oficial, que depois serviu de gabarito:

| Feição | Na carta | Achadas às cegas | Depois de comparar e completar |
|---|---|---|---|
| Linha de energia | 2 | 2 | 2 |
| Torre de energia | 26 | 11 | 26 |
| Subestação | 1 | 1 | 1 |
| Campo e quadra | 3 | 2 | 2 |
| Torre de comunicação | 1 | 0 | 0 |

O mapa mostra as 49 feições do agente, já com as torres desenhadas depois da comparação.

![Campos, quadras, subestação, linhas e torres de energia extraídos no leste de Palmas](docs/figuras/planimetria_executor_mapa_palmas.jpg)

- **O agente achou só 11 das 26 torres às cegas,** porque seguiu a linha para um lado só. O roteiro passou a mandar seguir os dois sentidos, mas essa regra ainda não foi provada em outra área.
- **Torre de comunicação, corte e aterro saem mal sem fonte.** Na imagem de cima, eles quase não aparecem. Use dados da ANATEL, carta antiga ou campo.
- Cemitério, extração mineral, pista de pouso, duto, farol, eclusa e outras feições não apareceram nas áreas desta versão.
- Na conferência final com o DSGTools, sobrou 1 apontamento, na subestação de Palmas: o validador vê um laço em graus que em metros não existe.

#### Revisor

| Área | Erros inseridos | Achados | Flags |
|---|---|---|---|
| Oeste de Campo Grande | 40 | 40 | 52 |
| Leste de Palmas | 44 | 44 | 55 |

O número é otimista: o mesmo agente tinha acabado de extrair as duas áreas, e o mesmo autor escreveu o detector e a lista de erros. Na versão 0.1.0, os campos inteiros apagados escaparam, e eles seguem pedindo atenção.

O revisor também aponta geometria copiada do OpenStreetMap, para ser redesenhada pela imagem.

![Flags do revisor de planimetria no oeste de Campo Grande](docs/figuras/planimetria_revisor_flags.jpg)

![Tabela com as 52 flags](docs/figuras/planimetria_revisor_tabela_flags.png)

### Limite especial e legal, com área sem dados

Testes em Foz do Iguaçu/PR, 174 km², na fronteira com a Argentina, e em Palmas/TO, 1.138 km². O mapa de Palmas mostra linhas da carta oficial, por isso só a tabela está aqui.

#### Executor

O agente extrai limites internacionais, estaduais e municipais, unidades de conservação, terras indígenas e outros limites especiais, a área sem dados e os pontos de controle. Quando a divisa acompanha um rio, uma via ou uma cerca, ele a leva para cima dessa feição.

A área sem dados fora do Brasil é delimitada a partir do limite internacional. Nos demais casos, como nuvem ou falta de imagem, quem delimita é o operador.

Em Foz do Iguaçu são 20,6 km de limite internacional: 18,9 km sobre o Rio Iguaçu, com o eixo da ANA, e 1,8 km desenhados sobre a imagem nas cataratas, onde esse eixo se afasta do canal da divisa. O eixo da ANA é generalizado; na produção, use a hidrografia já extraída da imagem.

![Limite internacional sobre o Rio Iguaçu, Parque Nacional do Iguaçu e área sem dados na Argentina](docs/figuras/limites_executor_mapa.jpg)

![Tabelas de atributos de Foz do Iguaçu](docs/figuras/limites_executor_tabela.png)

![Tabelas de atributos de Palmas](docs/figuras/limites_executor_tabela_palmas.png)

**Conferência final com o DSGTools.** Pontos que as rotinas acusaram e que sobraram depois da correção:

| | Foz do Iguaçu | Palmas |
|---|---|---|
| Geometria inválida | 0 e 0 | 10 e 0 |
| Vértice não compartilhado | 57 e 0 | 1.651 e 0 |

As rotinas olham o traçado dos limites e o que encosta nele. O que é só entre feições de outras subfases vai para o relatório, sem correção.

- **Quilombola, assentamento, unidade de conservação estadual e área militar precisam de camada do operador** para sair completos. A fonte da ANA também não traz APA.
- Em Palmas, as unidades de conservação vieram da camada oficial. Ali o teste mede o traçado, não a fonte.
- O limite internacional oficial é o da comissão demarcadora. Confira a linha antes de publicar a carta.
- Fronteira seca não foi testada. Ponto de controle e costa só passaram por cena simulada.

#### Revisor

O revisor achou 49 dos 55 erros inseridos de propósito, sem ver a lista: 18 de 20 em Foz do Iguaçu e 31 de 35 em Palmas. Os 6 que faltaram estão encobertos por outro erro no mesmo território; por isso, revise de novo depois de corrigir. O número é otimista, porque o mesmo autor escreveu o detector e a lista de erros.

![Flags do revisor de limites em Foz do Iguaçu, numeradas](docs/figuras/limites_revisor_flags.jpg)

![Tabela com as 8 flags, com a mesma numeração](docs/figuras/limites_revisor_tabela_flags.png)

### Verificação final

É a última subfase: confere todas as camadas ao mesmo tempo. Testes no oeste de Campo Grande/MS, 4,16 km², e no norte de Palmas/TO, 10,92 km². O teste de Palmas usa linhas da carta oficial, por isso só os números estão aqui. O mapa de Campo Grande também ficou de fora: os limites seguem vias de versões antigas dos agentes, que partiam do OpenStreetMap. Ele entra quando o teste for refeito com vias novas.

#### Executor

- **Fecha a cobertura terrestre.** Área edificada, massa d'água e vegetação cobrem toda a área de trabalho, sem buraco nem sobreposição.
- **Confere 56 regras** da EDGV e da ADGV: mínimos, conectividade, relação entre as classes e atributos.
- **Insere os pontos cotados** pela rotina *Extract Spot Elevation* do DSGTools, a partir do modelo de terreno e das curvas. Tira os que contradizem as curvas ou caem na água.
- **Corrige**, e diz no relatório o que fez, o que manteve e o que é de outro agente.

| | Campo Grande | Palmas, norte |
|---|---|---|
| Feições | 657 | 705 |
| Buracos na cobertura, antes e depois | 1 e 0 | 15 e 0 |
| Vias divididas no nó que faltava | 0 | 215 |
| Pontos cotados inseridos | 4 | 10 |
| DSGTools, geometria inválida, antes e depois | 0 e 0 | 1 e 0 |
| DSGTools, vértice não compartilhado, antes e depois | 579 e 0 | 3.841 e 34 |
| Dúvidas que ficaram para a IA ou o operador | 13 | 114 |

- **Ele altera camadas de todas as subfases.** Sozinho, leva ponta de linha a até 1 m, divide via no nó, junta trecho partido, fecha fresta de até 1 m e insere vértice. Mais que isso, só depois de olhar a imagem, com motivo.
- Os bancos já vinham quase fechados. Por isso, 5 polígonos foram apagados de propósito em cada área, e nenhum buraco ficou no fim. Os três maiores sem centroide foram preenchidos por quem fazia o teste.
- Os 34 vértices de Palmas ficam onde a via e o delimitador da carta oficial correm a menos de 20 cm um do outro.
- Os pontos cotados valem o que vale o modelo de terreno. O teste usou o Copernicus de 30 m, que copa de árvore e telhado enganam.

#### Revisor

O revisor achou os 42 erros inseridos de propósito em Campo Grande. Dois deles, tipos de vegetação trocados, só a imagem mostra. Criou 73 flags e não alterou nenhuma camada. Das flags a mais, 13 já existiam no banco sem erros, e as outras são efeito dos erros inseridos.

O número é otimista: o mesmo autor escreveu o detector e a lista de erros, já conhecia a área, e as regras foram ajustadas depois da primeira rodada. Só com as regras, sem olhar a imagem, ele não achou nenhum dos 12 tipos de vegetação trocados em outras 6 cópias.

![Tabela com exemplos das flags do revisor de verificação final, pelo menos uma de cada código](docs/figuras/verificacao_final_revisor_tabela_flags.png)

### Créditos das figuras

- Imagem de fundo: Google Satellite.
- Vias, dutos e demais transportes: interpretação da imagem, com IBGE (Faces de Logradouros 2022 e BC250 2025). Nos exemplos feitos com versões anteriores, como a Serra do Mar e o fundo das figuras do revisor de via, contribuidores do OpenStreetMap.
- Ferrovias: interpretação da imagem, com atributos do DNIT. Nomes dos viadutos do Rio Grande do Sul: contribuidores do OpenStreetMap.
- Tipos e nomes das edificações, e fontes do teste do revisor de interseção: contribuidores do OpenStreetMap.
- Limites: municípios e população do IBGE, unidades de conservação do ICMBio, drenagem e publicação da ANA.
- Nomes das tabelas de topônimos: carta 1:25.000 da DSG e IBGE, Localidades do Brasil 2022.
- Relevo e curvas de nível: FathomDEM v1-0, da Fathom, licença [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/), doi [10.5281/zenodo.14523356](https://doi.org/10.5281/zenodo.14523356). As curvas foram derivadas desse modelo.
- Nomes de rios: Agência Nacional de Águas e Saneamento Básico (ANA).

## Começar

Com o SAP, comece por um orquestrador, que baixa os especializados sozinho. Sem o SAP, comece pelo especializado da subfase.

Baixe o zip do agente na [página de versões](https://github.com/raphaelperrut/extraction_AI_agents_QGIS_EDGV_DSG/releases), descompacte e siga o `LEIA-ME.md` que vem nele. Não use o "Source code" da release, que traz o repositório inteiro.

## Do que você vai precisar

- QGIS 4 com o DSGTools. Os agentes rodam no Python do QGIS, sem abrir janela; o servidor MCP é opcional (os orquestradores precisam dele). Testados no QGIS 4.2.3 e no 4.4.1 em Linux, com Claude. No Windows, só o de via de deslocamento já extraiu área real, por MCP e sem janela. Nenhum foi testado com Codex nem com ortoimagem da DSG.
- Um cliente de IA que rode comandos no computador e enxergue imagens, como Claude ou Codex.
- Um banco ou arquivo com a estrutura da EDGV 3.0 Topo. As modelagens estão no [GitHub da DSG](https://github.com/dsgoficial).
- Uma imagem com licença para esse uso, já carregada no projeto do QGIS: arquivo local ou WMS. Não use o Google Satellite em produção.
- Para a verificação final: o DSGTools e o modelo digital de terreno de onde saíram as curvas.
- Para os orquestradores: os complementos SAP_Operador e DSGTools e um usuário no SAP com perfil próprio para cada um.
- As cartas antigas do Exército da área, se houver, também carregadas no projeto.

A instalação e os insumos de cada agente ficam no `LEIA-ME.md` da pasta dele.

## Organização

```
extractor/      orquestrador de extração e agentes que extraem e corrigem feições, uma pasta por subfase
reviewer/       orquestrador de revisão e agentes que revisam a extração, uma pasta por subfase
docs/figuras/   figuras deste README
empacotar.py    gera em dist/ um zip para cada agente
```

Cada pasta de agente funciona sozinha e traz:

- `SKILL.md`: instruções que a IA segue;
- `LEIA-ME.md`: requisitos, instalação, uso, resultado dos testes e limites, para quem vai operar;
- as ferramentas e regras que o agente usa.

Para gerar os zips, rode `python empacotar.py` na raiz do repositório.

Fora as figuras deste README, imagens, vetores, bancos e resultados de teste não entram no repositório. O `.gitignore` já exclui os formatos mais comuns.

## Projetos relacionados

- [Generalizador de cartas topográficas](https://github.com/raphaelperrut/generalizador_cartas_topo_DSG)
- [Editor automático de cartas topográficas](https://github.com/raphaelperrut/editor_automatico_cartas_topo_DSG)

## Licença

[GNU GPL versão 3](LICENSE) para o código e a documentação. A licença não cobre a imagem do Google Satellite que aparece nas figuras, cujos direitos são do Google e de seus fornecedores; os dados do OpenStreetMap estão sob a ODbL. As curvas de nível das figuras de hidrografia derivam do FathomDEM e seguem a CC BY-NC-SA 4.0, que proíbe uso comercial. Código ou modelagem de terceiros mantém a licença de origem, indicada no `LEIA-ME.md` de cada agente.
