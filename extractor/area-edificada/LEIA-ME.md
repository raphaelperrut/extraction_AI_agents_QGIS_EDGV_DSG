# Agente executor de Área Edificada

Versão 0.3.0, 26/12/2026. Em teste.

Agente de IA que faz a subfase **Área Edificada** na EDGV 3.0 Topo, para 1:25.000, com o QGIS aberto. Também atua como corretor das flags do revisor. Ele junta as vias, a ferrovia e a hidrografia já extraídas, desenha os delimitadores que faltam para fechar o contorno do conjunto de construções, confere se não há furos, une as quadras vizinhas de mesmos atributos e põe um centroide em cada área unida. Não usa aprendizado de máquina: um modelo que enxerga imagens (Claude, Codex ou outro) decide, e o código em Python do QGIS desenha e mede.

## O que ele extrai

| Camada | Feições |
|---|---|
| `delimitador_area_edificada_l` | o limite entre o conjunto edificado e o resto, só onde não há via, ferrovia nem rio |
| `cobter_area_edificada_a` | as áreas edificadas: quadras vizinhas com os mesmos atributos, unidas |
| `centroide_area_edificada_p` | um ponto em cada área unida, com `assentamento_precario` |

**Atenção a quem usa o workflow de área edificada do DSGTools.** Ele monta os polígonos com toda rua como limite: com um centroide por área unida, fecha só a quadra do centroide e perde o resto (no teste da 0.2.0, 12,6 ha em vez de 158). Use os polígonos que o agente grava, ou peça a gravação com `por_quadra=True`, que põe um centroide em cada quadra.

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
- Escolhas nossas, em `edif_dsg/dados/parametros.json`: furo só fica aberto se também tiver 25 mm² e um motivo; construções a menos de 20 m formam o mesmo conjunto; canteiro e pistas com quadras coladas dos dois lados entram na mancha; trecho com menos de 50 m de largura (2 mm na carta), sem construção, não liga duas áreas: cada lado fecha o seu polígono; quadras com atributos diferentes não se unem; `assentamento_precario` é Não enquanto nenhuma fonte disser o contrário.

## Resultado do teste

Oeste de Campo Grande/MS, 4,16 km², QGIS 4.2.3 em Linux, imagem Google Satellite. Vias, ferrovia e hidrografia foram extraídas com os outros agentes.

| | |
|---|---|
| Polígonos fechados pelas linhas | 171 |
| Deles, área edificada | 121, unidos em 3 áreas |
| Centroides | 3, um por área |
| Delimitadores | 12 (3,78 km) |
| Área edificada | 1,51 km² |
| Contorno: vias, delimitador, moldura, ferrovia | 47%, 32%, 15%, 5% |
| Furos | 0 |
| Erros nas regras | 0 |

O algoritmo oficial do DSGTools, rodado com o contorno das áreas como limite, montou os mesmos 3 polígonos, sem delimitador sobrando, polígono inválido, centroide em conflito, ponta solta ou buraco menor que o mínimo.

**Tempo.** 22 s de máquina para os 4,16 km², com a imagem já baixada. O tempo da IA olhando e corrigindo não foi medido.

## Novidades

**0.3.0**
- Avenida, alça ou canteiro sem construção não liga mais duas áreas edificadas. `passagens()` acha os trechos finos e a validação cobra uma decisão sobre cada um.
- No modo corretor, a instrução pede delimitador quando só parte do polígono é edificada, em vez de marcar tudo.
- Avisa pedaço pequeno que sobrou encostado na moldura.

**0.2.0**
- Quadras vizinhas com os mesmos atributos saem unidas num polígono só, com um centroide. `por_quadra=True` mantém um centroide por quadra, para quem monta os polígonos com o workflow do DSGTools.
- `limpar()` não apaga mais delimitador ao lado de face por decidir.
- Vértice duplicado em delimitador sai ao gravar.

**0.1.1**
- No modo corretor, os polígonos antigos de `cobter_area_edificada_a` ficavam debaixo dos novos. Agora são substituídos.
- Feição com `id` vazio ou repetido podia levar junto outra de mesmo `id`. Agora a troca é pelo identificador interno.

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
