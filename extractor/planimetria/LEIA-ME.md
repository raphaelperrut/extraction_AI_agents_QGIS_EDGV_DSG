# Agente executor de Planimetria

Versão 0.3.0, 31/12/2026. Em teste.

Agente de IA que faz a subfase **Planimetria** na EDGV 3.0 Topo, para 1:25.000 ou 1:50.000, sem abrir o QGIS ou com ele aberto. Também atua como corretor das flags do revisor. Ele desenha pela imagem e tira os atributos das fontes que o operador abrir.

O programa procura campo, painel solar e solo escavado por cor, textura, forma e borda, com limiares escritos num arquivo, sem aprendizado de máquina nem redes neurais. Um modelo que enxerga imagens (Claude, Codex ou outro) olha, decide e completa.

## O que ele extrai

O pedido de origem trazia ocupação do solo, elemento de infraestrutura, pista de pouso, elemento de transportes, extração mineral e elemento fisiográfico natural e antrópico. Da leitura da EDGV entraram também energia, comunicação, obstáculo vertical, cerca e muro, dutos, hidrovia e obras navais, estações de medição e farol, equipamento agropecuário, área de uso específico, teleférico, funicular e girador.

| Grupo | Feição | Mínimo em 1:25.000 |
|---|---|---|
| Campo, quadra, pista de competição e arquibancada | campo ou quadra | área 625 m²; ponto |
| Campo, quadra, pista de competição e arquibancada | pista de competição | área 7.812 m²; linha 62,5 m; ponto |
| Campo, quadra, pista de competição e arquibancada | arquibancada | área 7.812 m²; linha 62,5 m |
| Cemitério | cemitério | área 2.500 m²; ponto |
| Pátio e estacionamento | pátio | área 7.812 m² |
| Pátio e estacionamento | estacionamento | área 7.812 m² |
| Ruína e sítio arqueológico | ruína | área 625 m²; ponto; só com fonte |
| Ruína e sítio arqueológico | sítio arqueológico | área 7.812 m²; só com fonte |
| Ruína e sítio arqueológico | piscina | não entra em 1:25.000 |
| Equipamento agropecuário | equipamento agropecuário | área 625 m²; ponto |
| Estação de medição e farol | estação de medição | ponto; só com fonte |
| Estação de medição e farol | farol ou farolete | ponto |
| Extração mineral | mina, pedreira ou garimpo | área 15.625 m²; ponto |
| Extração mineral | salina | área 15.625 m²; ponto |
| Extração mineral | poço de petróleo ou gás | área 15.625 m²; ponto |
| Extração mineral | poço de água subterrânea | área 15.625 m²; ponto; só com fonte |
| Área de uso específico | área agropecuária, de extrativismo vegetal ou de pesca | área 62.500 m² |
| Área de uso específico | outra área de uso específico | não entra em 1:25.000 |
| Elemento fisiográfico natural | escarpa, falésia, talude natural ou falha | linha 50 m |
| Elemento fisiográfico natural | dolina | área 15.625 m² |
| Elemento fisiográfico natural | duna | área 15.625 m² |
| Elemento fisiográfico natural | rocha | área 15.625 m²; ponto |
| Elemento fisiográfico natural | gruta ou caverna | ponto; só com fonte |
| Corte e aterro | corte ou aterro | linha 50 m |
| Energia | linha de energia | linha 1250 m |
| Energia | torre de energia | ponto |
| Energia | subestação | área 625 m²; ponto |
| Energia | aerogerador | ponto |
| Energia | central eólica | área 7.812 m²; ponto |
| Energia | geração solar | área 625 m²; ponto |
| Energia | outra estação geradora de energia | área 625 m²; ponto |
| Comunicação | torre ou antena de comunicação | ponto |
| Comunicação | trecho de comunicação | linha 1250 m; só com fonte |
| Pista de pouso, de táxi e heliponto | pista de pouso ou de táxi | área 625 m²; linha 20 m |
| Pista de pouso, de táxi e heliponto | heliponto | ponto |
| Atracadouro, eclusa, comporta, molhe, plataforma e hidrovia | atracadouro | área 7.812 m²; linha 62,5 m; ponto |
| Atracadouro, eclusa, comporta, molhe, plataforma e hidrovia | eclusa | área 7.812 m²; linha 20 m; ponto |
| Atracadouro, eclusa, comporta, molhe, plataforma e hidrovia | comporta | linha 20 m; ponto |
| Atracadouro, eclusa, comporta, molhe, plataforma e hidrovia | fundeadouro | área 7.812 m²; ponto; só com fonte |
| Atracadouro, eclusa, comporta, molhe, plataforma e hidrovia | quebramar ou molhe | área 3.125 m²; linha 125 m |
| Atracadouro, eclusa, comporta, molhe, plataforma e hidrovia | plataforma | área 2.500 m²; ponto |
| Atracadouro, eclusa, comporta, molhe, plataforma e hidrovia | obstáculo de navegação | área 2.500 m²; linha 50 m; ponto; só com fonte |
| Atracadouro, eclusa, comporta, molhe, plataforma e hidrovia | trecho hidroviário | linha 50 m; só com fonte |
| Dutos, calhas e correias | duto, calha ou correia transportadora | linha 250 m |
| Passarela, funicular, cremalheira, teleférico e girador | travessia de pedestre | linha 20 m |
| Passarela, funicular, cremalheira, teleférico e girador | funicular ou cremalheira | linha 125 m; ponto |
| Passarela, funicular, cremalheira, teleférico e girador | teleférico ou outro caminho aéreo | linha 125 m |
| Passarela, funicular, cremalheira, teleférico e girador | girador ferroviário | ponto |
| Cerca e muro | cerca ou muro | linha 50 m |
| Obstáculo vertical | obstáculo vertical | ponto |

Ponto não tem tamanho mínimo na norma. Campo e quadra em ponto, dentro da área edificada, só entram com nome (ET-RDG 2025). O mínimo da linha de energia vale para a rede ligada, não para cada trecho.

**De outras subfases:** edificação e depósito; ponte, bueiro, vau e passagem em nível; viaduto e túnel; barragem, lagoa e demais feições de água; localidade e nomes de relevo; terreno sujeito a inundação e cultivo; ponto cotado e curvas; limites legais. O agente anota o que viu e isso sai no relatório.

## Imagem e fontes

- **Imagem:** use a imagem que está no projeto do QGIS, arquivo local ou WMS. O Google Satellite serve só para teste e exemplo, nunca para produção: o programa o recusa, a não ser num teste declarado, que o relatório registra.
- **Geometria:** é sempre a da imagem em uso.
- **Atributos**, em ordem de prioridade: 1) dados oficiais (IBGE, DNIT, ANA, ANEEL, ANM, ANAC e outros órgãos); 2) cartas antigas do Exército, que o operador fornece; 3) dados não oficiais, como o OpenStreetMap e o Google Buildings.
- **OpenStreetMap:** só para consulta, para tirar dúvida, por causa da licença. Nenhuma geometria dele é copiada, nem ajustada: o agente olha a referência e desenha a feição sobre a imagem. Desenho com vértices iguais aos de fonte não oficial é recusado.
- **Conferência final com o DSGTools:** ao terminar, o agente roda duas rotinas do DSGTools na área em que trabalhou e corrige o que elas apontarem: geometrias inválidas (com vértices duplicados e afins) e vértices não compartilhados, inserindo os que faltam. Repete até zerar, e o relatório traz o que foi achado e corrigido.

## Novidades da 0.3.0

- **Executor só executa.** Extrai, preenche atributos, valida, roda o DSGTools e salva. `gravar()` só para no que é do executor; o que ninguém conferiu volta em `para_o_revisor` e vai para o relatório. `duvida()` deixa a pergunta escrita na feição, e o revisor a recebe na triagem.
- Roda no Python do QGIS, **sem janela e sem MCP**, com comando para abrir o banco pronto só para inspeção. Com o QGIS aberto, por MCP, continua funcionando.
- **Blocos em paralelo**, até 12 ao mesmo tempo e nunca vizinhos, nem pelo canto. Cada bloco recebe só o seu pedaço das camadas de outras subfases.
- 1:50.000 como opção: `escala=50000`. Mínimos e janelas acompanham a escala.
- Roteiro curto; correção de flags, casos especiais e blocos em arquivos à parte, que o agente abre só quando precisa.
- Janela aberta com `ver()` conta como vista. `definir()` aceita também o caminho do arquivo.

Teste da 0.3.0: só com dados simulados, em Linux (QGIS 4.4.1). Nenhuma área real foi refeita; os resultados abaixo são das versões anteriores.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente |
| `CORRETOR.md`, `BLOCOS.md`, `referencia.md` | correção de flags, área grande em blocos e casos especiais; o agente abre só quando precisa |
| `sem_janela.py`, `sem_janela.bat` | rodam o agente no Python do QGIS, sem janela, e abrem o banco pronto para inspeção |
| `blocos.py` | divide a área em blocos, recorta os insumos e junta os bancos |
| `AGENTS.md` | entrada para o Codex e outros |
| `plan_dsg/` | ferramentas (Python do QGIS, sem instalar nada) |
| `plan_dsg/dados/` | atributos, domínios, regras oficiais, mínimos da norma e parâmetros |
| `testes/teste_sintetico.py` | teste sem internet |

## Instalar

1. QGIS 4 com o complemento **DSGTools** (Complementos > Gerenciar e instalar complementos).
2. Copie esta pasta. No Claude Code, para `.claude/skills/planimetria` do seu usuário. No Codex, abra o Codex dentro dela.
3. Confira, no Prompt de Comando, dentro da pasta: `sem_janela.bat testar`. No fim aparece `FUNCIONOU` ou `NÃO FUNCIONOU`, com o que mandar. Em Linux e macOS: `python3 sem_janela.py testar`.

O agente roda no Python do QGIS, sem abrir janela e sem servidor MCP. Se o QGIS não for achado, defina a variável `QGIS_PYTHON` com o caminho do `python-qgis.bat` (pasta `bin` do QGIS). O cliente precisa abrir imagens do disco, no mesmo computador.

**Com o QGIS aberto, por MCP** (opcional): instale o complemento **QGIS MCP** (de nkarasiak, testado o 0.16.4) e clique em Start Server; instale o `uv` (https://docs.astral.sh/uv/) e ligue o servidor ao cliente: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server` (no Codex, `codex mcp add qgis -- ...`). A ferramenta `execute_code` executa código no seu QGIS: use-a só com o servidor local.

## Usar

> Use o agente planimetria sem janela, em 1:50.000. Imagem: C:\trabalho\mosaico.tif. Banco: C:\trabalho\folha1.gpkg. Área: C:\trabalho\area.gpkg. Pasta de trabalho: C:\trabalho\folha1_planimetria.

> Use o agente planimetria em blocos, em 1:50.000, com a grade C:\trabalho\grade.gpkg (campo nome), 4 ao mesmo tempo, e os insumos de C:\trabalho\folha1.gpkg. Junte no fim e abra o banco para eu ver.

Para ver o banco: `sem_janela.bat ver --pasta <sessão>`. Abre no QGIS uma **cópia** só de leitura; repetir o comando atualiza a cópia (F5 no QGIS).

Com o QGIS aberto, por MCP:

Abra no QGIS a imagem, o banco, a moldura e o que já foi feito antes no fluxo (vias, ferrovia, hidrografia, área edificada, edificação) e peça, por exemplo:

> Use o agente planimetria. Extraia a planimetria na moldura selecionada, com a imagem "Ortoimagem" e o banco aberto. Pasta de trabalho: C:\trabalho\folha1_plan.

> Use o agente planimetria como corretor: resolva as flags abertas do revisor.

Sem janela, o agente salva no banco. Com o QGIS aberto, as feições ficam em edição, para você conferir e salvar. O `relatorio.md`, na pasta de trabalho, traz a contagem por grupo, a tabela de atributos e o que ficou de fora.

Abra também as fontes que tiver e diga o nome e a origem delas: linhas da ANEEL, processos da ANM, aeródromos da ANAC, dutos da ANP, sítios do IPHAN, torres da ANATEL, cartas antigas. Sem elas o agente trabalha só com a imagem, e quase nada sai com nome.

## Resultado dos testes

Medidos com esta versão, só pela imagem: sem dado oficial, sem carta antiga e sem copiar nada do OpenStreetMap. QGIS 4.4.1 em Linux, DSGTools 5.5.0, imagem Google Satellite (teste).

| Área | km² | Feições | Tempo |
|---|---|---|---|
| Oeste de Campo Grande/MS | 4,16 | 29 | cerca de 6 min |
| Leste de Palmas/TO | 9,17 | 49 | cerca de 12 min |

O tempo é o que o relatório registra entre os passos, sem pausas longas. Não conta toda a leitura prévia das janelas, então é estimativa por baixo.

Em Palmas o agente trabalhou sem ver a planimetria da carta oficial, que depois serviu de gabarito. Sabíamos de antemão quantas feições a carta tinha na região, mas não onde estavam.

| Feição | Na carta | Achadas às cegas | Depois de comparar e completar |
|---|---|---|---|
| Linha de energia | 2 | 2 | 2 |
| Torre de energia | 26 | 11 | 26 |
| Subestação | 1 | 1 | 1 |
| Campo e quadra | 3 | 2 | 2 |
| Torre de comunicação | 1 | 0 | 0 |

- **As 15 torres que faltaram** estão no trecho da linha ao norte da subestação e ao lado dela: o agente seguiu a linha só para o sul. Foram desenhadas pela imagem depois da comparação, e o roteiro passou a mandar seguir cada saída nos dois sentidos. Essa regra ainda não foi provada em outra área.
- O campo que faltou não aparece na imagem: no lugar há uma quadra coberta. A torre de comunicação é uma sombra num quintal, que o agente não viu.
- O agente trouxe também 13 campos e quadras, uma pista de atletismo e uma passarela que a carta não tem. Vimos todos na imagem, mas ninguém conferiu em campo.
- **DSGTools**, nas duas áreas: 6 vértices não compartilhados e 2 geometrias inválidas em Palmas, 1 vértice em Campo Grande. Os vértices e uma das inválidas foram corrigidos. A outra é um apontamento na subestação: em metros o contorno está certo, mas o validador do QGIS toma por laço, em graus, um canto de lados curtos.

**Versão anterior (0.1.0), que aproveitava geometria do OpenStreetMap:** em Luzimangues e no norte de Palmas (31,45 km²), torre de energia 46 de 46, linha 4 de 4, geração solar 10 de 12, campo e quadra 3 de 5, extração mineral 2 de 2, pista de pouso 1 de 1, pista de competição 2 de 4, torre de comunicação 1 de 9, corte e aterro 0 de 3. Esses números não valem para esta versão, que não copia nada.

## Limites

- O modo sem janela e os blocos rodaram no Windows (QGIS 4.2.3) só com a subfase de via; nesta, só em Linux, com dados simulados. 1:50.000 nesta subfase também não foi testado em área real.
- **Sai mal sem fonte:** torre de comunicação, corte e aterro, vaquejada. Na imagem de cima quase não aparecem. Use ANATEL, DECEA, carta antiga ou campo.
- Nome quase sempre depende de fonte: nos dois testes, nenhuma feição saiu com nome.
- Dado oficial e carta antiga só foram testados com camadas simuladas; WMS, com um servidor local de teste.
- Cemitério, extração mineral, pista de pouso, duto, escarpa, farol, eclusa, cerca, obstáculo vertical e outros não apareceram nas áreas desta versão.
- A busca automática erra muito: serviram 3 de 297 propostas. É lembrete, não extração.
- O programa reconhece o Google pelo endereço da camada. Um arquivo local exportado de lá passa: cabe ao operador não usar.
- Ainda não testado pelo complemento MCP, no Windows, com Codex nem com ortoimagem da DSG.

## Regras usadas

- **EDGV Topo 2.0 v1.1.0** (retirada do repositório público `dsgoficial/modelagens` em 16/12/2026; pode haver versão posterior) e **Topo 1.4.7**, reconhecidas pela camada de destino.
- ET-ADGV 3.0, Tabela 1; ET-RDG 2025; regras de atributação de `dsgoficial/configuracoes_producao`; 90 graus com tolerância de 0,1 do DSGTools.
- Escolhas nossas, marcadas em `plan_dsg/dados/parametros.json`: mínimo de linha de escarpa, hidrovia, passarela e arquibancada, que a norma não dá; painel em telhado ou vaga fica de fora; valor inicial `situacao_fisica` construída.

## Licenças e créditos

- Este código: GPL 3 (`LICENSE`).
- Modelagem EDGV Topo: `dsgoficial/modelagens`, Apache 2.0. Regras de atributação e fluxo: `dsgoficial/configuracoes_producao`, MIT, 1º Centro de Geoinformação.
- O pacote não traz nenhum dado do OpenStreetMap (© colaboradores do OpenStreetMap, ODbL), e o agente não grava geometria dele. Ele só é lido, na hora, em consulta de dúvida e para recusar cópia.
- Google Satellite: só em teste e exemplo. Os termos do Google restringem digitalizar a partir das imagens.
