# Agente executor de Via de Deslocamento

Versão 0.2.0, 26/12/2026. Em teste.

Agente de IA que faz a subfase **Via de Deslocamento** na EDGV 3.0 Topo, para 1:25.000, com o QGIS aberto. Também atua como corretor das flags do revisor. Ele parte das vias do OpenStreetMap e das rodovias do DNIT (ou de camadas já abertas), olha a imagem e põe cada linha em cima da via. Percorre também a área inteira na imagem e desenha as vias que faltam nessas fontes, desde que atendam à EDGV 3.0 Topo e aos mínimos da ET-ADGV 3.0. Depois preenche os atributos, valida pelas regras oficiais e grava na camada `infra_via_deslocamento_l`. Extrai também viadutos e túneis rodoviários, aquedutos, oleodutos, gasodutos e outros dutos, balsas e hidrovias, pistas de pouso, calçadões, passarelas, teleféricos e funiculares, cada um na sua classe. Não usa segmentação nem aprendizado de máquina: um modelo que enxerga imagens (Claude, Codex ou outro) decide, e o código em Python do QGIS desenha.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente |
| `AGENTS.md` | entrada para o Codex e outros |
| `via_dsg/` | ferramentas (Python do QGIS, sem instalar nada) |
| `via_dsg/dados/` | atributos, domínios e regras oficiais da via e dos demais transportes; mínimos da norma |
| `testes/` | testes sem internet: `teste_sintetico.py` (vias) e `teste_transportes.py` (obras, dutos e demais, na Topo 2.0 e na 1.4) |

## Instalar

1. QGIS 4 (testado no 4.2.3).
2. No QGIS: Complementos > Gerenciar e instalar complementos > **QGIS MCP** (de nkarasiak; testado o 0.16.4). Clique em Start Server; a porta padrão é a 9876.
3. Instale o `uv` (https://docs.astral.sh/uv/). Depois ligue o servidor MCP ao seu cliente:
   - Claude Code: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Codex: `codex mcp add qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Outros: servidor stdio com o mesmo comando `uvx`.
4. Copie esta pasta. No Claude Code, para `.claude/skills/via-deslocamento` do seu usuário. No Codex, abra o Codex dentro dela.
5. O DSGTools é recomendado para rodar o workflow oficial no fim.

O agente usa só a ferramenta `execute_code`; outro servidor MCP do QGIS que a tenha deve servir. Essa ferramenta executa código no seu QGIS: use-a só com o servidor local. O cliente precisa abrir imagens do disco, no mesmo computador do QGIS.

## Usar

Abra no QGIS o projeto com a imagem, o banco e a moldura e peça, por exemplo:

> Use o agente via-deslocamento. Extraia as vias na moldura selecionada, com a imagem "Ortoimagem" e o banco aberto. Pasta de trabalho: C:\trabalho\folha1.

> Use o agente via-deslocamento como corretor: resolva as flags abertas do revisor.

As linhas ficam em edição, para você conferir e salvar. O `relatorio.md`, na pasta de trabalho, diz de onde veio cada atributo, o que saiu e por quê.

## Regras usadas

- Modelagem: **EDGV Topo 2.0 v1.1.0**, a mais nova que esteve no repositório público `dsgoficial/modelagens` (de lá foi retirada em 16/12/2026; pode haver versão posterior), e **Topo 1.4.7**. O modelo é reconhecido pela camada de destino.
- ET-ADGV 3.0: ponta solta de no mínimo 10 mm (250 m), menos a que toca a moldura; um eixo por pista só a partir de 2 mm (50 m) entre elas; raio de topologia 0,04 mm (1 m).
- Regras de atributação de `dsgoficial/configuracoes_producao`.
- ET-ADGV 3.0, Tabela 1: duto, funicular e caminho aéreo de no mínimo 10 mm; travessia, passarela, pista de pouso e eclusa 0,8 mm.
- Topo 2.0: viaduto e túnel são atributos do trecho de via. Topo 1.4: também em `infra_elemento_viario_l`.
- Fica com outros agentes: ponte, bueiro, vau, túnel sob rio e passagem em nível (interseção com hidrografia); obra ferroviária (ferrovia).
- Escolhas nossas: dutos iguais a menos de 1 mm (25 m) viram uma linha, com a conta em `observacao`; corrigir desvio acima de 2 m; simplificação de 0,6 m; avenida com canal no meio fica com um eixo por pista.

## Resultado do teste

QGIS 4.2.3 em Linux, por MCP, imagem Google Satellite, Campo Grande/MS:

| | Centro | Trevo da BR-163 com a BR-262 | Bairro (cronometrado) |
|---|---|---|---|
| Área | 0,88 km² | 0,79 km² | 0,88 km² |
| Vias | 125 (12,7 km) | 93 (10,8 km) | 188 (15,4 km) |
| Desvio mediano antes do ajuste | 2,5 m | 1,5 m | 1,5 m |
| Desvio mediano depois | 1,5 m | 1,0 m | 1,0 m |
| Erros nas regras de atributação | 0 | 0 | 0 |
| Apontamentos do workflow do DSGTools | 0 | 2, no viaduto (falso positivo) | 5, em vias cortadas na moldura |

No trevo, três caminhos carroçáveis (1,5 km) só apareciam na imagem e foram desenhados pelo agente.

No bairro, do download dos insumos até gravar, o agente levou 6 min 9 s. A conexão e o modelo de IA mudam esse tempo.

O desvio é medido pela própria ferramenta, no perfil transversal da imagem; sombra, árvore e carro estacionado atrapalham a medida, e 10% delas passam de 5 m. Não é avaliação de PEC. Rodaram 16 das 18 etapas de identificação do workflow; as duas de ortografia exigem baixar o dicionário no menu do DSGTools.

### Viadutos, túneis e dutos (0.2.0)

QGIS 4.2.3 em Linux, por MCP, imagem Google Satellite, Topo 2.0:

| | Cubatão/SP | Serra do Mar/SP (cronometrado) |
|---|---|---|
| Área | 1,47 km² | 2,08 km² |
| Vias | 85 (9,9 km) | 37 (12,6 km) |
| Obras | 5 pontes | 7 túneis, 5 viadutos, 2 pontes |
| Demais transportes | 5 trechos de duto (2,3 km), 2 funiculares, 2 passarelas | nenhum nas fontes |
| Erros nas regras de atributação | 0 | 0 |
| Workflow do DSGTools | só pontas cortadas na moldura | só cruzamentos sobre túneis (falso positivo) |

Na Serra do Mar, do download até gravar, foram 9 min 30 s, inclusive o tempo de criar e testar `centrar_na_mata` e `remendar`. Os eixos do OpenStreetMap nos viadutos estavam até 11 m fora da pista. Uma estrada de terra de 588 m não estava no OpenStreetMap e foi desenhada pela imagem.

## Novidades da 0.2.0

- Viadutos, passagens e túneis rodoviários; dutos e demais transportes da EDGV Topo.
- `centrar_na_mata()` para rodovia em mata ou serra; `remendar()` para corrigir só um pedaço da linha.
- Ponta curta mantida por decisão do agente não volta como erro.
- Nome de túnel ou viaduto não ocupa mais o nome da rodovia. Inicial no meio do nome ("Rua José A Lima") fica maiúscula.

## Novidades da 0.1.2

- Via dividida não repete mais o identificador (`id`) no banco.
- "Rua A", "Rua E" e "Rua O" mantêm a letra maiúscula.
- O roteiro manda dividir a via também onde o asfalto vira terra.

## Novidades da 0.1.1

- `completude()`: compara cada via do OpenStreetMap com o resultado e diz o que ficou de fora e por quê; o roteiro manda procurar na imagem o que a fonte não tem.
- `tabela_atributos()` e novo quadro no relatório: preenchidas, vazias, valores e origem de cada atributo.
- A tabela do banco de teste mostra os nomes dos domínios em qualquer QGIS.
- Viaduto (302) separado de ponte (203); aviso de via principal sem nome.
- Imagens montadas sem quadros em branco quando a rede falha.

## Limites

- Duto enterrado depende de fonte. O OpenStreetMap é incompleto; os dados do IBGE, da ANP e da ANAC precisam ser baixados e abertos no QGIS, e `usar_fonte` só foi testada com camadas simuladas.
- Balsa, hidrovia, pista de pouso, calçadão e viaduto sobre outra via só foram testados com dados simulados.
- O traçado dentro do túnel é o da fonte. A diferença entre viaduto sobre vale seco e ponte sobre córrego coberto pela mata pede conferência com a hidrografia.
- Ainda não testado no Windows, com Codex, com ortoimagem da DSG, nem em área rural. Testado só com Claude.
- A posição final é tão boa quanto a imagem usada.
- O ajuste automático ajuda em rua reta e pode piorar alça e curva; por isso o agente confere e redesenha.
- O servidor do DNIT pode não responder; há caminho por arquivo.
- Em cruzamento coberto por árvore, o número de faixas vem do trecho visível mais próximo.
- Nomes vêm do OpenStreetMap e podem ter erro: o agente aponta grafias parecidas, mas não sabe qual é a certa.

## Licenças e créditos

- Este código: GPL 3 (`LICENSE`).
- Modelagem EDGV Topo: `dsgoficial/modelagens`, Apache 2.0. Regras de atributação: `dsgoficial/configuracoes_producao`, MIT, 1º Centro de Geoinformação. Os trechos usados foram convertidos para `via_dsg/dados/modelo_via.json`.
- OpenStreetMap: © contribuidores do OpenStreetMap, ODbL. Quem distribuir vetores derivados precisa creditar e observar a licença.
- DNIT: Sistema Nacional de Viação, dado público.
- Google Satellite: os termos do Google restringem digitalizar a partir das imagens. Sirva-se dela para teste; na produção, use imagem com licença para isso.
