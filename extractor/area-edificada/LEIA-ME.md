# Agente executor de Área Edificada

Versão 0.1.1, 25/12/2026. Em teste.

Agente de IA que faz a subfase **Área Edificada** na EDGV 3.0 Topo, para 1:25.000, com o QGIS aberto. Também atua como corretor das flags do revisor. Ele junta as vias, a ferrovia e a hidrografia já extraídas, desenha os delimitadores que faltam para fechar o contorno do conjunto de construções, confere se não há furos e põe um centroide em cada polígono. Não usa aprendizado de máquina: um modelo que enxerga imagens (Claude, Codex ou outro) decide, e o código em Python do QGIS desenha e mede.

## O que ele extrai

| Camada | Feições |
|---|---|
| `delimitador_area_edificada_l` | o limite entre o conjunto edificado e o resto, só onde não há via, ferrovia nem rio |
| `centroide_area_edificada_p` | um ponto em cada polígono fechado, com `assentamento_precario` |
| `cobter_area_edificada_a` | opcional: os polígonos unidos. No fluxo da DSG, o DSGTools os gera |

Cada quadra cercada de ruas é um polígono e leva o seu centroide. É assim que a ferramenta oficial de montar polígonos funciona: quadra sem centroide vira buraco.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente |
| `AGENTS.md` | entrada para o Codex e outros |
| `edif_dsg/` | ferramentas (Python do QGIS, sem instalar nada) |
| `edif_dsg/dados/` | atributos, domínios, regras oficiais, mínimos da norma e parâmetros |
| `testes/teste_sintetico.py` | teste sem internet |

## Instalar

1. QGIS 4 (testado no 4.2.3).
2. No QGIS: Complementos > Gerenciar e instalar complementos > **QGIS MCP** (de nkarasiak; testado o 0.16.4). Clique em Start Server; a porta padrão é a 9876.
3. Instale o `uv` (https://docs.astral.sh/uv/). Depois ligue o servidor MCP ao seu cliente:
   - Claude Code: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Codex: `codex mcp add qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Outros: servidor stdio com o mesmo comando `uvx`.
4. Copie esta pasta. No Claude Code, para `.claude/skills/area-edificada` do seu usuário. No Codex, abra o Codex dentro dela.
5. O DSGTools é recomendado: o agente roda os algoritmos dele para conferir o fechamento.

O agente usa só a ferramenta `execute_code`; outro servidor MCP do QGIS que a tenha deve servir. Essa ferramenta executa código no seu QGIS: use-a só com o servidor local. O cliente precisa abrir imagens do disco, no mesmo computador do QGIS.

## Usar

Extraia antes as vias, a ferrovia e a hidrografia. Abra no QGIS o projeto com elas, a imagem, o banco e a moldura e peça, por exemplo:

> Use o agente area-edificada. Extraia a área edificada na moldura selecionada, com a imagem "Ortoimagem" e o banco aberto. Pasta de trabalho: C:\trabalho\folha1_edif.

> Use o agente area-edificada como corretor: resolva as flags abertas do revisor.

As feições ficam em edição, para você conferir e salvar. O `relatorio.md`, na pasta de trabalho, diz o que entrou, o que ficou fora e por quê.

**Atenção:** ao gravar, o agente acrescenta à via, à ferrovia ou ao rio um vértice onde o delimitador encosta. A forma não muda. Para não tocar nessas camadas, peça para gravar com `vertices=False`; aí o fechamento pode falhar no DSGTools.

## Regras usadas

- Modelagem **EDGV Topo 2.0 v1.1.0** (retirada do repositório público `dsgoficial/modelagens` em 16/12/2026; pode haver versão posterior) e **Topo 1.4.7**, reconhecidas pela camada de destino.
- ET-ADGV 3.0: mancha de no mínimo 25 mm², ou 15.625 m² em 1:25.000.
- Fluxo `area_edificada` de `dsgoficial/configuracoes_producao`: as mesmas camadas de limite e os mesmos passos.
- Escolhas nossas, em `edif_dsg/dados/parametros.json`: furo só fica aberto se também tiver 25 mm² e um motivo; construções a menos de 20 m formam o mesmo conjunto; canteiro e pistas entre quadras edificadas entram na mancha; `assentamento_precario` é Não enquanto nenhuma fonte disser o contrário.

## Resultado do teste

Oeste de Campo Grande/MS, 4,16 km², QGIS 4.2.3 em Linux, imagem Google Satellite. Vias, ferrovia e hidrografia foram extraídas com os outros agentes.

| | |
|---|---|
| Polígonos fechados pelas linhas | 171 |
| Centroides de área edificada | 147 |
| Delimitadores | 11 (3,47 km) |
| Área edificada | 1,58 km², em 2 manchas |
| Contorno: vias, delimitador, moldura, ferrovia | 50%, 29%, 16%, 5% |
| Furos abertos, com motivo | 2 terrenos vazios, de 3,4 e 5,3 ha |
| Erros nas regras | 0 |

O algoritmo oficial do DSGTools, rodado sobre o resultado, montou a mesma área, sem delimitador sobrando, polígono inválido, centroide em conflito, ponta solta ou buraco menor que o mínimo.

**Tempo.** 25 s de máquina para os 4,16 km², com a imagem já baixada, dos quais 17 s são a leitura da imagem. O tempo da IA olhando e corrigindo não foi medido.

## Novidades da 0.1.1

- Correção: no modo corretor, gravar com `poligonos=True` deixava os polígonos antigos de `cobter_area_edificada_a` debaixo dos novos. Agora eles são substituídos. Quem usou a 0.1.0 assim deve conferir essa camada. Delimitadores e centroides não eram duplicados.
- Correção: no modo corretor, feição com o campo `id` vazio ou repetido podia levar junto outra de mesmo `id`, até fora da área. Agora a troca é pelo identificador interno da feição.
- `conferir()` também compara os polígonos do banco e acusa sobreposição.

## Limites

- As ferramentas rodaram no QGIS 4.2.3 em Linux, com um processo por chamada, como faz o MCP. Ainda não testado pelo complemento MCP, no Windows, com Codex nem com ortoimagem da DSG. Testado só com Claude, e numa única área real.
- O resultado depende das linhas de entrada: rua que falta junta quadras; rua fora do lugar corta casas.
- Na área de teste o córrego corre dentro da mata e não limita a mancha. O fechamento por rio só foi visto no teste sem internet.
- O indício de telhado confunde terra nua, pasto seco e tanque com construção. Por isso toda proposta precisa ser olhada.
- Assentamento precário não se decide pela imagem: precisa de fonte.

## Licenças e créditos

- Este código: GPL 3 (`LICENSE`).
- Modelagem EDGV Topo: `dsgoficial/modelagens`, Apache 2.0. Regras de atributação e fluxo: `dsgoficial/configuracoes_producao`, MIT, 1º Centro de Geoinformação.
- Google Satellite: os termos do Google restringem digitalizar a partir das imagens. Sirva-se dela para teste; na produção, use imagem com licença para isso.
