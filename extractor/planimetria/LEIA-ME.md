# Agente executor de Planimetria

Versão 0.1.0, 27/12/2026. Em teste.

Agente de IA que faz a subfase **Planimetria** na EDGV 3.0 Topo, para 1:25.000, com o QGIS aberto. Também atua como corretor das flags do revisor. Ele ajusta à imagem o que as fontes trazem e desenha o que nenhuma fonte tem.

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

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente |
| `AGENTS.md` | entrada para o Codex e outros |
| `plan_dsg/` | ferramentas (Python do QGIS, sem instalar nada) |
| `plan_dsg/dados/` | atributos, domínios, regras oficiais, mínimos da norma e parâmetros |
| `testes/teste_sintetico.py` | teste sem internet |

## Instalar

1. QGIS 4 (testado no 4.4.1).
2. No QGIS: Complementos > Gerenciar e instalar complementos > **QGIS MCP** (de nkarasiak; os agentes anteriores usaram o 0.16.4). Clique em Start Server; a porta padrão é a 9876.
3. Instale o `uv` (https://docs.astral.sh/uv/). Depois ligue o servidor MCP ao seu cliente:
   - Claude Code: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Codex: `codex mcp add qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Outros: servidor stdio com o mesmo comando `uvx`.
4. Copie esta pasta. No Claude Code, para `.claude/skills/planimetria` do seu usuário. No Codex, abra o Codex dentro dela.
5. O DSGTools é recomendado: o agente roda os algoritmos dele para conferir ângulos, repetições e geometria.

O agente usa só a ferramenta `execute_code`; outro servidor MCP do QGIS que a tenha deve servir. Essa ferramenta executa código no seu QGIS: use-a só com o servidor local. O cliente precisa abrir imagens do disco, no mesmo computador do QGIS.



## Usar

Abra no QGIS a imagem, o banco, a moldura e o que já foi feito antes no fluxo (vias, ferrovia, hidrografia, área edificada, edificação) e peça, por exemplo:

> Use o agente planimetria. Extraia a planimetria na moldura selecionada, com a imagem "Ortoimagem" e o banco aberto. Pasta de trabalho: C:\trabalho\folha1_plan.

> Use o agente planimetria como corretor: resolva as flags abertas do revisor.

As feições ficam em edição, para você conferir e salvar. O `relatorio.md`, na pasta de trabalho, traz a contagem por grupo, a tabela de atributos e o que ficou de fora.

Sem camada sua, o agente consulta o OpenStreetMap. Linhas da ANEEL, processos da ANM, aeródromos da ANAC, dutos da ANP e sítios do IPHAN melhoram muito o resultado: abra-os no projeto e diga o nome.

## Resultado dos testes

QGIS 4.4.1 em Linux, imagem Google Satellite.

| Área | km² | Feições | Tempo |
|---|---|---|---|
| Oeste de Campo Grande/MS | 4,16 | 28 | 3,7 min |
| Luzimangues/TO, às cegas | 15,72 | 73 | 8,1 min |
| Norte de Palmas/TO, às cegas | 15,73 | 24 | 7,7 min |

O tempo vai do primeiro ao último passo da extração, com a IA olhando; correções posteriores não contam.

Nas duas áreas de Palmas o agente trabalhou sem ver a planimetria da carta oficial, que depois serviu de gabarito:

| Feição | Na carta | Achadas |
|---|---|---|
| Linha de energia | 4 | 4 |
| Torre de energia | 46 | 46 |
| Subestação | 1 | 1 |
| Geração solar | 12 | 10 |
| Extração mineral | 2 | 2 |
| Pista de pouso | 1 | 1 |
| Campo e quadra | 5 | 3 |
| Pista de competição | 4 | 2 |
| Torre de comunicação | 9 | 1 |
| Corte e aterro | 3 | 0 |

- O agente trouxe também 11 píeres, 7 usinas solares, 4 campos e uma extração mineral que a carta não tem. Vimos todos na imagem, mas ninguém conferiu em campo.
- Um pátio de 5.196 m² da carta ficou de fora por estar abaixo do mínimo.
- A revisão feita depois achou em Luzimangues mais dois campos e um píer que o executor não tinha visto. O banco foi deixado como estava.
- DSGTools: nenhuma geometria repetida nem inválida nas três áreas.
- Como corretor, em Campo Grande, o agente leu e fechou 48 flags. As posições corrigidas vieram do banco original: o teste prova o mecanismo, não a pontaria.

## Limites

- **Sai mal sem fonte:** torre de comunicação (1 de 9), corte e aterro (0 de 3), vaquejada. Na imagem de cima elas quase não aparecem. Use ANATEL, DECEA, carta antiga ou campo.
- Torre e linha de energia vieram quase todas do OpenStreetMap. Onde ele não tiver, dependem de a IA seguir a faixa.
- Cemitério, duto, escarpa, duna, farol, eclusa, molhe, cerca, obstáculo vertical e outros não apareceram nas áreas reais: só passaram por dados simulados ou nem isso.
- A busca automática erra muito: em Campo Grande serviu 1 de 21 propostas. É lembrete, não extração.
- Os limiares de painel solar foram ajustados olhando as próprias áreas de Palmas.
- Ainda não testado pelo complemento MCP, no Windows, com Codex nem com ortoimagem da DSG.

## Regras usadas

- **EDGV Topo 2.0 v1.1.0** (retirada do repositório público `dsgoficial/modelagens` em 16/12/2026; pode haver versão posterior) e **Topo 1.4.7**, reconhecidas pela camada de destino.
- ET-ADGV 3.0, Tabela 1; ET-RDG 2025; regras de atributação de `dsgoficial/configuracoes_producao`; 90 graus com tolerância de 0,1 do DSGTools.
- Escolhas nossas, marcadas em `plan_dsg/dados/parametros.json`: mínimo de linha de escarpa, hidrovia, passarela e arquibancada, que a norma não dá; painel em telhado ou vaga fica de fora; valor inicial `situacao_fisica` construída.

## Licenças e créditos

- Este código: GPL 3 (`LICENSE`).
- Modelagem EDGV Topo: `dsgoficial/modelagens`, Apache 2.0. Regras de atributação e fluxo: `dsgoficial/configuracoes_producao`, MIT, 1º Centro de Geoinformação.
- Feições, tipos e nomes do OpenStreetMap: © colaboradores do OpenStreetMap, ODbL.
- Google Satellite: os termos do Google restringem digitalizar a partir das imagens. Sirva-se dela para teste; na produção, use imagem com licença para isso.
