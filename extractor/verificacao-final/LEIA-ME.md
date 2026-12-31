# Agente executor de Verificação Final

Versão 0.2.0, 31/12/2026. Em teste.

Agente de IA que faz a subfase **Verificação Final** na EDGV 3.0 Topo, para 1:25.000 ou 1:50.000, sem abrir o QGIS ou com ele aberto. Também atua como corretor das flags do revisor. Trabalha depois das outras subfases, com **todas as camadas ao mesmo tempo**:

- **fecha a cobertura terrestre:** área edificada, massa d'água e vegetação cobrem toda a área de trabalho, sem buraco nem sobreposição;
- **confere as regras** da EDGV e da ADGV: mínimos, conectividade, relação entre as classes, atributos;
- **insere os pontos cotados** pela rotina do DSGTools;
- **corrige**, e diz no relatório o que fez, o que manteve e o que é de outro agente.

O programa resolve sozinho o que tem uma resposta só. O que depende do terreno, um modelo que enxerga imagens (Claude, Codex ou outro) olha e decide. Não usa aprendizado de máquina.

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

São 56 códigos, em `final_dsg/dados/codigos.json`. Quem abre o banco num projeto sem alguma camada recebe a lista do que faltou.

## Pontos cotados

A rotina é a **Extract Spot Elevation** do DSGTools (`dsgtools:extractelevationpoints`, grupo "QA Tools: Terrain Processes"). Ela usa o MDT, as curvas, a moldura, a água, os rios e as vias, e escolhe os pontos pela escala. O agente:

1. confere se o MDT é o mesmo de onde saíram as curvas (recusa se a diferença mediana passa de 15 m) e se está em metros;
2. roda a rotina na área de trabalho;
3. tira o que contradiz as curvas, cai na água ou tem a cota de uma curva;
4. grava em `elemnat_ponto_cotado_p`, com todos os atributos;
5. roda também a verificação do modelo do terreno do DSGTools e conta o que ela achou.

## Novidades da 0.2.0

- Roda no Python do QGIS, **sem janela e sem MCP**, com comando para abrir o banco pronto só para inspeção. Com o QGIS aberto, por MCP, continua funcionando.
- Roteiro curto; correção de flags e casos especiais em arquivos à parte. Janela aberta com `ver()` conta como vista.
- `finalizar()` avisa se ainda há "duvida: ..." de outro agente em `observacao`.

Teste da 0.2.0: só com dados simulados, em Linux (QGIS 4.4.1). Nenhuma área real foi refeita; os resultados abaixo são das versões anteriores.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente |
| `CORRETOR.md` e `referencia.md` | correção de flags e casos especiais; o agente abre só quando precisa |
| `sem_janela.py`, `sem_janela.bat` | rodam o agente no Python do QGIS, sem janela, e abrem o banco pronto para inspeção |
| `AGENTS.md` | entrada para o Codex e outros |
| `final_dsg/` | ferramentas (Python do QGIS) |
| `final_dsg/dados/` | atributos, domínios, regras oficiais, mínimos da norma e parâmetros |
| `testes/teste_sintetico.py` | teste sem internet |

## Instalar

1. QGIS 4 com o complemento **DSGTools** (Complementos > Gerenciar e instalar complementos).
2. Copie esta pasta. No Claude Code, para `.claude/skills/verificacao-final` do seu usuário. No Codex, abra o Codex dentro dela.
3. Confira, no Prompt de Comando, dentro da pasta: `sem_janela.bat testar`. No fim aparece `FUNCIONOU` ou `NÃO FUNCIONOU`, com o que mandar. Em Linux e macOS: `python3 sem_janela.py testar`.

O agente roda no Python do QGIS, sem abrir janela e sem servidor MCP. Se o QGIS não for achado, defina a variável `QGIS_PYTHON` com o caminho do `python-qgis.bat` (pasta `bin` do QGIS). O cliente precisa abrir imagens do disco, no mesmo computador.

**Com o QGIS aberto, por MCP** (opcional): instale o complemento **QGIS MCP** (de nkarasiak, testado o 0.16.4) e clique em Start Server; instale o `uv` (https://docs.astral.sh/uv/) e ligue o servidor ao cliente: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server` (no Codex, `codex mcp add qgis -- ...`). A ferramenta `execute_code` executa código no seu QGIS: use-a só com o servidor local.

## Usar

> Use o agente verificacao-final sem janela, em 1:50.000. Imagem: C:\trabalho\mosaico.tif. Banco: C:\trabalho\folha1.gpkg. Área: C:\trabalho\area.gpkg. Pasta de trabalho: C:\trabalho\folha1_verificacao.

Para ver o banco: `sem_janela.bat ver --pasta <sessão>`. Abre no QGIS uma **cópia** só de leitura; repetir o comando atualiza a cópia (F5 no QGIS).

Com o QGIS aberto, por MCP:

Abra no QGIS a atividade com todas as camadas, a imagem, a moldura e o MDT e peça, por exemplo:

> Use o agente verificacao-final. Faça a verificação final na moldura, com a imagem "Ortoimagem" e o MDT "mdt_folha". Pasta de trabalho: C:\trabalho\folha1_final.

> Use o agente verificacao-final como corretor: resolva as flags abertas do revisor.

Sem janela, o agente salva no banco. Com o QGIS aberto, as feições ficam em edição, para você conferir e salvar. O `relatorio.md`, na pasta de trabalho, traz os hectares por classe, o antes e o depois de cada regra e o motivo de cada decisão.

**Atenção:** este agente mexe em camadas de todas as subfases. Sozinho, leva ponta de linha a até 1 m, divide via no nó, junta trecho partido, fecha fresta de até 1 m e insere vértice. Mais que isso, só depois de olhar, com motivo. Ponte, nome e trecho que falta ele encaminha ao agente da subfase.

## Imagem e fontes

- **Imagem:** use a imagem que está no projeto do QGIS, arquivo local ou WMS. O Google Satellite serve só para teste e exemplo, nunca para produção: sem o pedido de teste, o agente recusa, e o relatório registra "TESTE".
- **Geometria:** é sempre a da imagem em uso.
- **Atributos**, em ordem de prioridade: 1) dados oficiais (IBGE, DNIT, ANA e outros órgãos); 2) cartas antigas do Exército, que o operador fornece; 3) dados não oficiais, como o OpenStreetMap.
- **OpenStreetMap:** só para consulta, para tirar dúvida. Nenhuma geometria dele é copiada, nem ajustada: o agente olha a referência e desenha a feição sobre a imagem.
- **Conferência final com o DSGTools:** ao terminar, o agente roda duas rotinas do DSGTools na área em que trabalhou e corrige o que elas apontarem: geometrias inválidas (com vértices duplicados e afins) e vértices não compartilhados, inserindo os que faltam. Depois roda de novo, e o relatório traz o antes e o depois.

## Regras usadas

- Modelagem **EDGV Topo 2.0 v1.1.0** (retirada do repositório público `dsgoficial/modelagens` em 16/12/2026; pode haver versão posterior) e **Topo 1.4.7**, reconhecidas pelos campos das vias e dos rios.
- ET-ADGV 3.0: mínimos da Tabela 1 e raio de topologia de 0,04 mm (1 m).
- Regras de atributo de `dsgoficial/configuracoes_producao`. As que usam geometria, ou um campo que o banco não tem, não rodam; o relatório diz quantas foram.
- Escolhas nossas, em `final_dsg/dados/parametros.json`, cada uma marcada "escolha": ponta a menos de 5 m é apontada para olhar; vão de até 1 mm é arredondamento; o mesmo erro de atributo em mais de 20 feições e em mais da metade da camada vira um apontamento só.
- Raio de 2 cm na rotina de vértices do DSGTools. Com o raio de 1 m dos modelos da DSG, a correção deformou a cobertura e criou sobreposições de até 0,5 m.

## Resultado do teste

Duas áreas com todas as camadas juntas, QGIS 4.2.3 em Linux. Curvas de nível e pontos cotados do MDT Copernicus de 30 m.

| | Campo Grande/MS | Palmas/TO, norte |
|---|---|---|
| Área | 4,16 km² | 10,92 km² |
| Feições | 657 | 705 |
| Buracos na cobertura, antes | 1 (0,6 m²) | 15 (31,4 m²) |
| depois | **0** | **0** |
| Soma das classes e área de trabalho | 416,12 ha e 416,12 ha | 1.092,42 ha e 1.092,42 ha |
| Vias divididas no nó que faltava | 0 | 215 |
| Pontos cotados inseridos | 4 | 10 |
| DSGTools, geometria inválida: antes e depois | 0 e 0 | 1 e 0 |
| DSGTools, vértice não compartilhado: antes e depois | 579 e 0 | 3.841 e 34 |
| Erros e dúvidas que ficaram para a IA decidir | 13 | 114 |
| Tempo de máquina, sem a IA | 16 s | 1 min |

- **Buracos grandes.** Os bancos já vinham quase fechados, então apagamos polígonos de propósito: 5 em cada área, até 29 ha em Campo Grande e 68 ha em Palmas. Os que tinham centroide foram refeitos sozinhos, o menor que o mínimo entrou no vizinho e os três maiores sem centroide foram preenchidos por nós. Buracos no fim: 0 nas duas.
- **Os 34 vértices que sobraram em Palmas** ficam em poucos lugares onde a via e o delimitador da carta oficial correm a menos de 20 cm um do outro. O agente os mostra, para alguém apagar a linha que sobra.
- **Os 114 de Palmas** são quase todos da carta de origem: 36 atributos vazios, 29 cruzamentos sem nó e 28 ruas curtas.
- **Como corretor**, numa cópia de Campo Grande com 42 erros plantados: os hectares por tipo de vegetação voltaram a ser os do banco original, sem buraco. Um dos pontos cotados saiu, porque a cota dele tinha virado cota de curva. As decisões foram nossas, com o gabarito à vista; não mede a IA sozinha.

O tempo da IA olhando e decidindo não foi medido.

## Limites

- O modo sem janela rodou no Windows (QGIS 4.2.3) só com a subfase de via; nesta, só em Linux, com dados simulados. 1:50.000 nesta subfase também não foi testado em área real.
- As ferramentas rodaram no QGIS 4.2.3 em Linux. Ainda não testado pelo complemento MCP, no Windows, com Codex, com banco PostGIS do SAP nem com ortoimagem da DSG.
- As vias e a ferrovia de Campo Grande vieram de versões dos agentes que partiam do OpenStreetMap; as linhas de Palmas são da carta oficial. Nenhuma das duas áreas tem todas as classes da EDGV.
- Tipo de vegetação errado, rua que falta e limite fora do lugar só aparecem para quem olha a imagem: nenhuma regra os vê.
- Os pontos cotados valem o que vale o MDT. Copa de árvore e telhado enganam o Copernicus.
- O contorno que corre ao lado da linha (C07) não se corrige sozinho: na carta oficial, há lugares com duas linhas a centímetros uma da outra, e o ajuste automático piorava.
- O QGIS 4.4 acusa como inválidos alguns polígonos em graus que são válidos; o agente os reconhece e ignora.

## Licenças e créditos

- Este código: GPL 3 (`LICENSE`).
- Modelagem EDGV Topo: `dsgoficial/modelagens`, Apache 2.0. Regras de atributação: `dsgoficial/configuracoes_producao`, MIT, 1º Centro de Geoinformação.
- DSGTools: `dsgoficial/DsgTools`, instalado à parte; nenhum código dele está aqui.
- Google Satellite: os termos do Google restringem digitalizar a partir das imagens. Só para teste e exemplo; na produção, use ortoimagem local ou WMS.
- OpenStreetMap: nenhum dado dele é copiado por este agente.
