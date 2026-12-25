# Agente executor de Ferrovia

Versão 0.1.0, 25/12/2026. Em teste.

Agente de IA que faz a subfase **Ferrovia** na EDGV 3.0 Topo, para 1:25.000, com o QGIS aberto. Também atua como corretor das flags do revisor. Ele parte das ferrovias do OpenStreetMap, busca no DNIT a bitola, a concessionária e o nome, olha a imagem e põe cada linha em cima dos trilhos. **Ferrovia planejada e ainda não construída não entra no banco**: fica listada no relatório. Percorre também a área inteira na imagem, atrás de linhas que as fontes não têm. Depois valida pelas regras oficiais e grava na camada `infra_ferrovia_l`. Não usa segmentação nem aprendizado de máquina: um modelo que enxerga imagens (Claude, Codex ou outro) decide, e o código em Python do QGIS desenha.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente |
| `AGENTS.md` | entrada para o Codex e outros |
| `ferrovia_dsg/` | ferramentas (Python do QGIS, sem instalar nada) |
| `ferrovia_dsg/dados/` | atributos, domínios e 26 regras oficiais da ferrovia; mínimos da norma; códigos de concessionária do DNIT |
| `testes/teste_sintetico.py` | teste sem internet |

## Instalar

1. QGIS 4 (testado no 4.2.3).
2. No QGIS: Complementos > Gerenciar e instalar complementos > **QGIS MCP** (de nkarasiak, 0.16.4). Clique em Start Server; a porta padrão é a 9876.
3. Instale o `uv` (https://docs.astral.sh/uv/). Depois ligue o servidor MCP ao seu cliente:
   - Claude Code: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Codex: `codex mcp add qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Outros: servidor stdio com o mesmo comando `uvx`.
4. Copie esta pasta. No Claude Code, para `.claude/skills/ferrovia` do seu usuário. No Codex, abra o Codex dentro dela.

Se o agente de via de deslocamento já funciona no seu computador, basta o passo 4. O agente usa só a ferramenta `execute_code`, que executa código no seu QGIS: use-a só com o servidor local. O cliente precisa abrir imagens do disco, no mesmo computador do QGIS.

## Usar

> Use o agente ferrovia. Extraia as ferrovias na moldura selecionada, com a imagem "Ortoimagem" e o banco aberto. Pasta de trabalho: C:\trabalho\folha1_ferrovia.

> Use o agente ferrovia como corretor: resolva as flags abertas do revisor.

As linhas ficam em edição, para você conferir e salvar. O `relatorio.md`, na pasta de trabalho, diz de onde veio cada atributo, o que ficou fora e por quê.

## O que cada fonte tem

| | DNIT (`vgeo:vw_dif_ferrovias`) | OpenStreetMap |
|---|---|---|
| Traçado | grosseiro, vértices a centenas de metros | detalhado, com pátios e desvios; ainda assim até 7 m fora dos trilhos no teste |
| Bitola | métrica, larga, mista | em milímetros |
| Concessionária | código (RMP, FCA...) | quase sempre |
| Nome | da linha; errado em Guaramirim/SC | da linha ou nome popular |
| Planejadas | não traz | traz, marcadas como planejadas ou em obra |
| Eletrificada, ponte, túnel | não traz | traz |

## Regras usadas

- Modelagem **EDGV Topo 2.0 v1.1.0** (retirada do repositório público `dsgoficial/modelagens` em 16/12/2026; pode haver versão posterior) e **Topo 1.4.7**, reconhecidas pela camada.
- ET-ADGV 3.0, classe 1.11.5: trecho de no mínimo 10 mm (250 m); raio de topologia de 0,04 mm (1 m); concessionária obrigatória quando a administração é concessionada.
- Regras de atributação de `dsgoficial/configuracoes_producao`.
- Escolhas nossas, em `dados/parametros.json`: linhas a menos de 2 mm (50 m) viram uma só com `nr_linhas`, porque a norma manda separar só o que se distingue na escala, sem dizer a distância; quebra máxima de 12° na linha e de 25° no entroncamento. A linha dupla ou múltipla corre sobre um dos trilhos, não no meio do feixe.

## Resultado do teste

QGIS 4.2.3 em Linux, imagem Google Satellite:

| | Campinas/SP | Indubrasil, Campo Grande/MS | Guaramirim/SC |
|---|---|---|---|
| Área | 3,7 km² | 2,6 km² | 4,0 km² |
| Trechos | 27 (9,6 km) | 7 (3,5 km) | 2 (2,5 km) |
| O que há | pátio Boa Vista, 3 viadutos, 1 passagem coberta, bitolas larga e mista | linha e ramais abandonados sob casas e mato | linha dupla e simples, ao lado de uma ferrovia só planejada |
| Concessionária | Rumo Malha Paulista e FCA | Rumo Malha Oeste | Rumo Malha Sul |
| Planejada mantida fora | não há | não há | 929 m |
| Maior distância entre a linha entregue e a do OpenStreetMap | 7,4 m | 4,5 m | 6,9 m |
| Erros nas regras de atributação | 0 | 0 | 0 |
| Atributos presumidos que faltava conferir | 0 | 0 | 0 |

O revisor encontrou um viaduto que o executor tinha deixado sem dividir em Campinas; o banco foi corrigido. O tempo total não foi cronometrado: só a preparação (baixar, montar a rede, cruzar com o DNIT) foi medida, cerca de 20 s por área.

## Limites

- Ainda não testado pelo complemento MCP, no Windows, com Codex, nem com ortoimagem da DSG. Testado só com Claude. O workflow de ferrovia do DSGTools não foi rodado; as regras de atributação dele, sim.
- A imagem não mostra o terceiro trilho da bitola mista nem quem é a concessionária: isso é da fonte.
- Metrô, bonde e VLT têm suporte, mas não foram testados.
- Trecho coberto por túnel, árvore ou trem parado segue a fonte e os trilhos visíveis dos dois lados.
- O servidor do DNIT pode não responder; há caminho por arquivo.
- A concessão pode mudar: em 2026 as da Malha Oeste e da FCA estavam em prorrogação. Confira na ANTT.

## Licenças e créditos

- Este código: GPL 3 (`LICENSE`).
- Modelagem EDGV Topo: `dsgoficial/modelagens`, Apache 2.0. Regras de atributação: `dsgoficial/configuracoes_producao`, MIT, 1º Centro de Geoinformação. Convertidas para `ferrovia_dsg/dados/modelo_ferrovia.json`.
- OpenStreetMap: © contribuidores do OpenStreetMap, ODbL. Quem distribuir vetores derivados precisa creditar e observar a licença.
- DNIT: camada pública de ferrovias. Nomes das empresas: Anuário Estatístico do Brasil 2024, IBGE, tabela 5.2.2.1.
- Google Satellite: os termos do Google restringem digitalizar a partir das imagens. Sirva-se dela para teste; na produção, use imagem com licença para isso.
