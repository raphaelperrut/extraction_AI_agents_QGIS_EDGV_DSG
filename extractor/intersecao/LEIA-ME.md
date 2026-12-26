# Agente executor da Interseção de hidrografia com transporte

Versão 0.1.0, 26/12/2026. Em teste.

Agente de IA que extrai as obras onde a água cruza via e ferrovia, na EDGV 3.0 Topo, para 1:25.000, com o QGIS aberto: **ponte, galeria/bueiro, vau, túnel sob a água, via sobre barragem ou dique** e as **passagens em nível**. Também atua como corretor das flags do revisor.

O programa acha todos os cruzamentos do banco, mede cor, borda e textura na imagem, sugere a obra, divide as linhas nas duas pontas e preenche os atributos. Não usa aprendizado de máquina nem redes neurais. Um modelo que enxerga imagens (Claude, Codex ou outro) olha cada cruzamento e decide.

## Onde cada obra é gravada

| Obra | EDGV Topo 2.0 | EDGV Topo 1.4 |
|---|---|---|
| Ponte, vau, túnel sob a água, via sobre barragem | no trecho de `infra_via_deslocamento_l` ou `infra_ferrovia_l`, em `tipo_elemento_viario` | no trecho e em `infra_elemento_viario_l` |
| Galeria ou bueiro | linha em `infra_elemento_viario_l` e trecho de `elemnat_trecho_drenagem_l` com `em_galeria_bueiro` = Sim | igual |
| Passagem em nível | camada auxiliar `aux_passagem_nivel_p` | igual |

**A EDGV Topo não tem classe nem código para passagem em nível**: a própria modelagem registra que não é feição de interesse. Por isso ela vai para uma camada auxiliar de pontos, que você usa ou apaga.

Viaduto e túnel sem água são dos agentes de via de deslocamento e de ferrovia.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente |
| `AGENTS.md` | entrada para o Codex e outros |
| `inter_dsg/` | ferramentas (Python do QGIS, sem instalar nada) |
| `inter_dsg/dados/` | atributos, domínios, regras oficiais e parâmetros |
| `testes/teste_sintetico.py` | teste sem internet, nas versões 2.0 e 1.4 |

## Instalar

1. QGIS 4 (testado no 4.2.3).
2. No QGIS: Complementos > Gerenciar e instalar complementos > **QGIS MCP** (de nkarasiak; os agentes anteriores usaram o 0.16.4). Clique em Start Server; a porta padrão é a 9876.
3. Instale o `uv` (https://docs.astral.sh/uv/). Depois ligue o servidor MCP ao seu cliente:
   - Claude Code: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Codex: `codex mcp add qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Outros: servidor stdio com o mesmo comando `uvx`.
4. Copie esta pasta. No Claude Code, para `.claude/skills/intersecao` do seu usuário. No Codex, abra o Codex dentro dela.
5. O DSGTools é recomendado: o agente roda os algoritmos dele para conferir vértices em comum e linhas repetidas.

O agente usa só a ferramenta `execute_code`; outro servidor MCP do QGIS que a tenha deve servir. Essa ferramenta executa código no seu QGIS: use-a só com o servidor local. O cliente precisa abrir imagens do disco, no mesmo computador do QGIS.

## Usar

No fluxo de produção, antes desta etapa vêm ferrovia, via de deslocamento e hidrografia. Abra no QGIS o projeto com elas, a imagem e a moldura e peça, por exemplo:

> Use o agente intersecao. Extraia pontes, bueiros, vaus, túneis e passagens em nível na moldura selecionada, com a imagem "Ortoimagem". Pasta de trabalho: C:\trabalho\folha1_inter.

> Use o agente intersecao como corretor: resolva as flags abertas do revisor.

As feições ficam em edição, para você conferir e salvar. O `relatorio.md`, na pasta de trabalho, traz cada obra, a tabela de atributos e o que ficou sem obra, com o motivo.

Uma camada de pontes do DNIT ou do município, ou a carta antiga, melhora o resultado: abra-a no projeto e diga o nome. Sem ela, o agente consulta o OpenStreetMap, pela internet.

## Regras usadas

- Modelagem **EDGV Topo 2.0 v1.1.0** (retirada do repositório público `dsgoficial/modelagens` em 16/12/2026; pode haver versão posterior) e **Topo 1.4.7**, reconhecidas pela camada de destino.
- ET-ADGV 3.0, Tabela 1. Ponte, travessia e túnel menores que 20 m seriam ponto, mas a EDGV Topo só tem linha para eles: entram com o comprimento real.
- Regras de atributação de `dsgoficial/configuracoes_producao`.
- Escolhas nossas, em `inter_dsg/dados/parametros.json`: comprimento padrão quando a imagem não mostra as pontas (ponte 12 m, vau 10 m, bueiro 4 m além da plataforma) e limiares de imagem. Ponte sem detalhe do subtipo entra como ponte fixa (203).

## Resultado do teste

QGIS 4.2.3 em Linux, imagem Google Satellite.

**Campo Grande/MS, 4,16 km²**, sobre vias, ferrovia e hidrografia dos nossos agentes: 6 cruzamentos, que deram 1 galeria de 67 m sob quatro pistas, 1 ponte ferroviária e 1 passagem em nível. Um cruzamento ficou sem obra, porque a drenagem do banco está uns 100 m fora do lugar. O programa levou 12 segundos.

**Palmas/TO, quatro áreas, 281 km²**, comparadas depois com a carta 1:25.000 oficial, que o agente não viu durante a decisão. São 108 cruzamentos; em 67 deles a carta tem obra:

| Obra na carta oficial | Com o mesmo tipo no nosso resultado |
|---|---|
| Bueiro | 43 de 45 |
| Ponte | 8 de 18 |
| Vau | 1 de 4 |
| Total | 52 de 67 |

- **Bueiro sai bem; ponte e vau, não.** As pontes perdidas têm de 10 a 27 m, quase sempre sob mata ou em estrada de terra, e viraram bueiro. Uma camada de pontes confiável resolve o que a imagem não mostra.
- Nos outros 41 cruzamentos a carta não tem obra nenhuma. O agente sempre lança uma, porque a regra pede.
- Depois das três primeiras áreas a sugestão passou a ser ponte quando o rio tem nome. Na quarta área, que não entrou no ajuste, ponte foi de 2 em 7 para 6 em 11.
- Na quarta área, de 189,67 km² e 33 cruzamentos, o DSGTools não apontou vértice sem par nem linha repetida.
- **Tempo:** na maior área, cerca de 3 minutos do primeiro ao último passo para 189,67 km², com a IA olhando os 33 cruzamentos; 100 segundos foram do programa baixando e medindo a imagem. O tempo depende do número de cruzamentos, não da área: 30 km² com 47 cruzamentos tomaram 2 minutos de programa.
- Como corretor, leu e fechou as 30 flags do teste do revisor, sem erro de regra depois.

## Limites

- Rodou no QGIS 4.2.3 em Linux, com um processo por chamada, como faz o MCP. Ainda não testado pelo complemento MCP, no Windows, com Codex nem com ortoimagem da DSG. Testado só com Claude.
- O que a hidrografia e as vias não trazem não vira cruzamento. Em Palmas, 4 bueiros oficiais ficaram de fora por isso.
- Túnel sob a água não apareceu em área real, só no teste sintético. O agente exige as duas bocas e a fonte.
- Material e nome quase sempre ficam vazios ou desconhecidos: a imagem não mostra, e o OpenStreetMap raramente traz.

## Licenças e créditos

- Este código: GPL 3 (`LICENSE`).
- Modelagem EDGV Topo: `dsgoficial/modelagens`, Apache 2.0. Regras de atributação e fluxo: `dsgoficial/configuracoes_producao`, MIT, 1º Centro de Geoinformação.
- Obras do OpenStreetMap: © colaboradores do OpenStreetMap, ODbL.
- Google Satellite: os termos do Google restringem digitalizar a partir das imagens. Sirva-se dela para teste; na produção, use imagem com licença para isso.
