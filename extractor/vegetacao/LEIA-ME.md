# Agente executor de Vegetação

Versão 0.5.0, 31/12/2026. Em teste.

**O que mudou da 0.3.0**
- Curva de nível não fecha polígono. O agente ignora as que estão abertas no projeto, recusa curva indicada como limite e, onde só ela passa, desenha o delimitador.

**O que mudou na 0.3.0**
- Imagem só local ou WMS, aberta no QGIS. O Google Satellite virou opção de teste, e o agente o recusa fora disso.
- Quando as fontes discordam num atributo, vale a oficial, depois a carta antiga, depois a não oficial. O agente recusa geometria do OpenStreetMap.
- No fim, roda duas rotinas do DSGTools na área de trabalho e corrige: geometria inválida e vértice não compartilhado.

**O que mudou na 0.2.0**
- Extrai também o **terreno sujeito a inundação** (TSI): onde há brejo ou pântano há TSI, e várzeas podem vir de uma fonte ou de desenho.
- Corrigido: sem a camada `delimitador_massa_dagua_l`, o delimitador que encostava no polígono de água não ganhava vértice comum, e o polígono de vegetação não fechava no DSGTools.

Agente de IA que faz a subfase **Vegetação** na EDGV 3.0 Topo, para 1:25.000 ou 1:50.000, sem abrir o QGIS ou com ele aberto. Também atua como corretor das flags do revisor. Separa a imagem por cor, brilho e textura, dá a cada pedaço um tipo da EDGV, desenha o delimitador só onde o tipo muda e nenhuma linha existente separa, e põe **um centroide, de um tipo só, em cada polígono**. Os polígonos são fechados pelos delimitadores, pela área edificada, pelas vias, pelas ferrovias e pela hidrografia. Não usa aprendizado de máquina nem redes neurais: as medidas são de visão computacional clássica, com limiares escritos num arquivo; um modelo que enxerga imagens (Claude, Codex ou outro) olha e decide.

## O que ele extrai

| Camada | Feições |
|---|---|
| `delimitador_vegetacao_l` | o limite entre dois tipos, só onde não há via, ferrovia, rio nem área edificada |
| `centroide_vegetacao_p` | um ponto em cada polígono, com `tipo` e `sujeito_inundacao` |
| `cobter_vegetacao_a` | os polígonos fechados, com `tipo` |
| `elemnat_terreno_sujeito_inundacao_a` | terreno sujeito a inundação, com `visivel` e a origem em `observacao` |

São os 26 tipos da EDGV Topo 2.0: floresta densa e esparsa, cerrado, caatinga, campo, vegetação arbustiva, restinga, mangue, brejo, campinarana, reflorestamento, oito classes de cultivo, seis de terreno exposto e neve.

**Curva de nível não fecha polígono**, porque é relevo e não linha no terreno. Se a mancha está bem fechada em três lados e no quarto só passa uma curva, o agente desenha ali o delimitador, pela imagem.

O mesmo tipo dos dois lados de uma via são dois polígonos, cada um com o seu centroide, como faz o workflow do DSGTools.

### Terreno sujeito a inundação

- **De onde vem.** Todo polígono de brejo/pântano (301), sozinho. Fora dele, só com fonte (camada de várzea ou de cheia) ou desenhado com motivo.
- **Forma.** O mesmo contorno do brejo. Pedaços encostados formam um polígono só, mesmo separados por via ou rio em linha. Massa d'água permanente fica de fora. Mínimo de 25 mm² (15.625 m²), salvo na moldura.
- **Atributos.** Na EDGV Topo a classe só tem `visivel`, que sai Sim. `observacao` diz a origem.
- **`sujeito_inundacao` da vegetação.** No brejo continua Não, porque a regra oficial não aceita Sim em brejo, mangue e arroz de inundação. Em outro tipo, vira Sim quando o terreno cobre mais da metade do polígono.
- **Mangue e arroz de inundação** não viram TSI sozinhos; dá para incluir em `veg_dsg/dados/parametros.json` (`tsi`).
- **TSI já existente no banco**, como o desenhado na hidrografia, é aproveitado e unido, sem duplicar. O que passa da moldura não é tocado.

## Novidades da 0.5.0

- **Executor só executa.** Extrai, preenche atributos, valida, roda o DSGTools e salva. `gravar()` só para no que é do executor; o que ninguém conferiu volta em `para_o_revisor` e vai para o relatório. `duvida()` deixa a pergunta escrita na feição, e o revisor a recebe na triagem.
- Roda no Python do QGIS, **sem janela e sem MCP**, com comando para abrir o banco pronto só para inspeção. Com o QGIS aberto, por MCP, continua funcionando.
- **Blocos em paralelo**, até 12 ao mesmo tempo e nunca vizinhos, nem pelo canto. Cada bloco recebe só o seu pedaço das camadas de outras subfases.
- 1:50.000 como opção: `escala=50000`. Mínimos e janelas acompanham a escala.
- Roteiro curto; correção de flags, casos especiais e blocos em arquivos à parte, que o agente abre só quando precisa.
- Janela aberta com `ver()` conta como vista. `definir()` aceita também o caminho do arquivo.

Teste da 0.5.0: só com dados simulados, em Linux (QGIS 4.4.1). Nenhuma área real foi refeita; os resultados abaixo são das versões anteriores.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente |
| `CORRETOR.md`, `BLOCOS.md`, `referencia.md` | correção de flags, área grande em blocos e casos especiais; o agente abre só quando precisa |
| `sem_janela.py`, `sem_janela.bat` | rodam o agente no Python do QGIS, sem janela, e abrem o banco pronto para inspeção |
| `blocos.py` | divide a área em blocos, recorta os insumos e junta os bancos |
| `AGENTS.md` | entrada para o Codex e outros |
| `veg_dsg/` | ferramentas (Python do QGIS, sem instalar nada) |
| `veg_dsg/dados/` | atributos, domínios, regras oficiais, mínimos da norma e parâmetros |
| `testes/teste_sintetico.py` | teste sem internet |

## Instalar

1. QGIS 4 com o complemento **DSGTools** (Complementos > Gerenciar e instalar complementos).
2. Copie esta pasta. No Claude Code, para `.claude/skills/vegetacao` do seu usuário. No Codex, abra o Codex dentro dela.
3. Confira, no Prompt de Comando, dentro da pasta: `sem_janela.bat testar`. No fim aparece `FUNCIONOU` ou `NÃO FUNCIONOU`, com o que mandar. Em Linux e macOS: `python3 sem_janela.py testar`.

O agente roda no Python do QGIS, sem abrir janela e sem servidor MCP. Se o QGIS não for achado, defina a variável `QGIS_PYTHON` com o caminho do `python-qgis.bat` (pasta `bin` do QGIS). O cliente precisa abrir imagens do disco, no mesmo computador.

**Com o QGIS aberto, por MCP** (opcional): instale o complemento **QGIS MCP** (de nkarasiak, testado o 0.16.4) e clique em Start Server; instale o `uv` (https://docs.astral.sh/uv/) e ligue o servidor ao cliente: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server` (no Codex, `codex mcp add qgis -- ...`). A ferramenta `execute_code` executa código no seu QGIS: use-a só com o servidor local.

## Usar

> Use o agente vegetacao sem janela, em 1:50.000. Imagem: C:\trabalho\mosaico.tif. Banco: C:\trabalho\folha1.gpkg. Área: C:\trabalho\area.gpkg. Pasta de trabalho: C:\trabalho\folha1_vegetacao.

> Use o agente vegetacao em blocos, em 1:50.000, com a grade C:\trabalho\grade.gpkg (campo nome), 4 ao mesmo tempo, e os insumos de C:\trabalho\folha1.gpkg. Junte no fim e abra o banco para eu ver.

Para ver o banco: `sem_janela.bat ver --pasta <sessão>`. Abre no QGIS uma **cópia** só de leitura; repetir o comando atualiza a cópia (F5 no QGIS).

Com o QGIS aberto, por MCP:

Extraia antes as vias, a ferrovia, a hidrografia e a área edificada. Abra no QGIS o projeto com elas, a imagem, o banco e a moldura e peça, por exemplo:

> Use o agente vegetacao. Extraia a vegetação na moldura selecionada, com a imagem "Ortoimagem" e o banco aberto. O bioma é cerrado. Pasta de trabalho: C:\trabalho\folha1_veg.

> Use o agente vegetacao como corretor: resolva as flags abertas do revisor.

Sem janela, o agente salva no banco. Com o QGIS aberto, as feições ficam em edição, para você conferir e salvar. O `relatorio.md`, na pasta de trabalho, traz os hectares por tipo e o motivo de cada decisão.

**Atenção:** ao gravar, o agente acrescenta à via, à ferrovia, ao rio, à massa d'água e à área edificada o vértice que falta onde a vegetação encosta, e tira vértice duplicado. A forma não muda, e o relatório diz quantos foram por camada. Para não tocar nessas camadas, peça para gravar com `vertices=False`; aí o fechamento pode falhar no DSGTools. Se alguma via ou rio para a menos de 5 m da linha vizinha, o agente avisa; só com o seu acordo ele leva a ponta até a linha.

## Imagem e fontes

- **Imagem:** use a imagem que está no projeto do QGIS, arquivo local ou WMS. O Google Satellite serve só para teste e exemplo, nunca para produção: sem o pedido de teste, o agente recusa, e o relatório registra "TESTE".
- **Geometria:** é sempre a da imagem em uso.
- **Atributos**, em ordem de prioridade: 1) dados oficiais (IBGE, DNIT, ANA e outros órgãos); 2) cartas antigas do Exército, que o operador fornece; 3) dados não oficiais, como o OpenStreetMap.
- **OpenStreetMap:** só para consulta, para tirar dúvida. Nenhuma geometria dele é copiada, nem ajustada: o agente olha a referência e desenha a feição sobre a imagem.
- **Conferência final com o DSGTools:** ao terminar, o agente roda duas rotinas do DSGTools na área em que trabalhou e corrige o que elas apontarem: geometrias inválidas (com vértices duplicados e afins) e vértices não compartilhados, inserindo os que faltam. Depois roda de novo, e o relatório traz o antes e o depois.

## Regras usadas

- Modelagem **EDGV Topo 2.0 v1.1.0** (retirada do repositório público `dsgoficial/modelagens` em 16/12/2026; pode haver versão posterior) e **Topo 1.4.7**, reconhecidas pela camada de destino.
- ET-ADGV 3.0: mancha de no mínimo 25 mm², ou 15.625 m² em 1:25.000. A mancha é a soma dos polígonos vizinhos do mesmo tipo, através de vias e rios.
- Terreno sujeito a inundação: classe da EDGV Topo 2.0 e 1.4.7; mínimo da ET-ADGV 3.0. A ET-ADGV da Força Terrestre (2016) pede contato com drenagem ou massa d'água, e a EDGV Topo aceita acúmulo de chuva: longe da água (100 m) e fora de brejo, o agente pergunta em vez de recusar.
- Fluxo de vegetação de `dsgoficial/configuracoes_producao`: as mesmas camadas de limite, máscaras e regras de atributação.
- Escolhas nossas, em `veg_dsg/dados/parametros.json`: limiares de cor, brilho e textura; faixa mínima de 25 m; tipo sugerido para a vegetação aberta de cada bioma; `sujeito_inundacao` é Não enquanto nenhuma fonte disser o contrário.

## Resultado do teste

Duas áreas de Palmas/TO, QGIS 4.2.3 em Linux, imagem Google Satellite. Vias, hidrografia e área edificada vieram da carta 1:25.000 oficial.

| | Norte | Sul |
|---|---|---|
| Área | 10,92 km² | 8,84 km² |
| Tipos encontrados | 9 | 7 |
| Brejo | 1 polígono, 6,1 ha | 4 polígonos, 98,2 ha |
| Terreno sujeito a inundação | 1 polígono, 6,1 ha | 3 polígonos, 98,2 ha |
| Polígonos e centroides | 133 | 39 |
| Delimitadores | 112 (39,2 km) | 36 (21,5 km) |
| Área sem tipo | 0 | 0 |
| Polígono com dois centroides | 0 | 0 |
| Erros nas regras | 0 | 0 |
| DSGTools, geometria inválida: antes e depois da correção | 5 e 0 | 2 e 0 |
| DSGTools, vértice não compartilhado: antes e depois | 3.710 e 0 | 402 e 0 |

O algoritmo oficial do DSGTools montou os mesmos 172 polígonos, sem delimitador sobrando, centroide em conflito ou ponta solta. Na área sul ele aponta 2 ângulos muito fechados, onde vias da carta oficial cruzam a moldura; a 0.1.0 dizia, por engano, que não havia nenhum.

**Rotinas finais (0.3.0).** Os defeitos existiam no resultado da 0.2.0 e só apareceram com essas duas rotinas. Na maioria, era a mesma coordenada com arredondamento diferente em duas camadas. Foram inseridos 2.054 vértices na área norte e 192 na sul, contando as camadas vizinhas; os hectares por tipo não mudaram. Sobraram na norte 2 apontamentos entre camadas de outras subfases, que o relatório lista. A tolerância é de 2 cm; com raio de 1 m, a rotina do DSGTools também aponta linhas densas que já compartilham os vértices.

**Comparação com a carta oficial**, de data diferente da imagem e com as classes agrupadas: 65% da área norte e 76% da área sul têm o mesmo tipo. As diferenças maiores são pasto dado como cultivo na carta, cerrado contra floresta e cerrado contra campo.

**Tempo.** Uns 40 s de máquina na área norte (10,92 km²) e 20 s na sul (8,84 km²), já com as rotinas finais, mais 25 a 40 s para baixar a imagem. O tempo da IA olhando e corrigindo não foi medido.

## Limites

- O modo sem janela e os blocos rodaram no Windows (QGIS 4.2.3) só com a subfase de via; nesta, só em Linux, com dados simulados. 1:50.000 nesta subfase também não foi testado em área real.
- As ferramentas rodaram no QGIS 4.2.3 em Linux, com um processo por chamada, como faz o MCP. Ainda não testado pelo complemento MCP, no Windows, com Codex nem com ortoimagem da DSG. Testado só com Claude, e só no cerrado.
- Uma imagem de uma data só não separa com certeza cerradão de floresta, campo de pasto, nem diz se a lavoura é irrigada ou se o terreno alaga. A várzea fora de brejo, por isso, só entra com fonte ou sinal claro. Nesses casos o agente decide pelo que vê e escreve a dúvida; uma fonte de campo vale mais.
- Os limiares foram acertados com as duas áreas do teste. Outra imagem ou estação pede ajuste.
- Terreno sujeito a inundação vindo de fonte ou de desenho só foi visto no teste sem internet; nas áreas reais, todo ele veio de brejo.
- Ferrovia como limite só foi vista no teste sem internet: não há ferrovia nas áreas reais usadas.
- O resultado depende das linhas de entrada: via que não toca a vizinha deixa um tipo vazar para o outro.

## Licenças e créditos

- Este código: GPL 3 (`LICENSE`).
- Modelagem EDGV Topo: `dsgoficial/modelagens`, Apache 2.0. Regras de atributação e fluxo: `dsgoficial/configuracoes_producao`, MIT, 1º Centro de Geoinformação.
- Google Satellite: os termos do Google restringem digitalizar a partir das imagens. Só para teste e exemplo; na produção, use ortoimagem local ou WMS.
- OpenStreetMap: nenhum dado dele é copiado por este agente.
