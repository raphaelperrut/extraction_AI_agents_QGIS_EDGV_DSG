# Agente executor da Interseção de hidrografia com transporte

Versão 0.2.0, 27/12/2026. Em teste.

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

## Imagem e fontes

- **Imagem:** use a imagem que está no projeto do QGIS, arquivo local ou WMS. O Google Satellite serve só para teste e exemplo, nunca para produção: o agente o recusa, a não ser que o operador diga que é teste, e o relatório registra isso.
- **Geometria:** é sempre a da imagem em uso.
- **Atributos**, em ordem de prioridade: 1) dados oficiais (DNIT, IBGE, ANA e outros órgãos); 2) cartas antigas do Exército, que o operador fornece; 3) dados não oficiais. O relatório diz a fonte de cada valor e onde elas discordam.
- **OpenStreetMap:** evitado, por causa da licença. Só para consulta, para tirar dúvida. Nenhuma geometria dele é copiada, nem ajustada: o agente lê a indicação (tipo, nome e distância, sem posição), olha a imagem e desenha a obra sobre ela. A consulta não escreve nada no banco, e camada do OpenStreetMap aberta no projeto é recusada como fonte.

## Rotinas finais do DSGTools

Ao gravar, o agente roda duas rotinas do DSGTools sobre o que toca a área de trabalho, em vias, ferrovia, drenagem, massas d'água e elemento viário, e corrige:

- **Geometrias inválidas:** tira vértice repetido e laço ou bico com menos de 5 m², e apaga linha sem comprimento.
- **Vértices não compartilhados:** põe o mesmo vértice em todas as linhas e contornos que se cruzam ali ou correm juntos (as duas rotinas do DSGTools para isso, a dos cruzamentos e a das bordas em comum).

Repete até não sobrar apontamento. O que não se corrige sozinho fica no relatório.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente |
| `AGENTS.md` | entrada para o Codex e outros |
| `inter_dsg/` | ferramentas (Python do QGIS, sem instalar nada) |
| `inter_dsg/dados/` | atributos, domínios, regras oficiais e parâmetros |
| `testes/teste_sintetico.py` | teste sem internet, nas versões 2.0 e 1.4; com a variável `DSGTOOLS` (pasta que contém `DsgTools`), testa também as rotinas finais |

## Instalar

1. QGIS 4 (testado no 4.2.3).
2. No QGIS: Complementos > Gerenciar e instalar complementos > **QGIS MCP** (de nkarasiak; os agentes anteriores usaram o 0.16.4). Clique em Start Server; a porta padrão é a 9876.
3. Instale o `uv` (https://docs.astral.sh/uv/). Depois ligue o servidor MCP ao seu cliente:
   - Claude Code: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Codex: `codex mcp add qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Outros: servidor stdio com o mesmo comando `uvx`.
4. Copie esta pasta. No Claude Code, para `.claude/skills/intersecao` do seu usuário. No Codex, abra o Codex dentro dela.
5. Instale e ative o **DSGTools** (testado com o código da versão 5.4.1). As duas rotinas finais são obrigatórias e vêm dele.

O agente usa só a ferramenta `execute_code`; outro servidor MCP do QGIS que a tenha deve servir. Essa ferramenta executa código no seu QGIS: use-a só com o servidor local. O cliente precisa abrir imagens do disco, no mesmo computador do QGIS.

## Usar

No fluxo de produção, antes desta etapa vêm ferrovia, via de deslocamento e hidrografia. Abra no QGIS o projeto com elas, a imagem e a moldura e peça, por exemplo:

> Use o agente intersecao. Extraia pontes, bueiros, vaus, túneis e passagens em nível na moldura selecionada, com a imagem "Ortoimagem". Pasta de trabalho: C:\trabalho\folha1_inter.

> Use o agente intersecao como corretor: resolva as flags abertas do revisor.

As feições ficam em edição, para você conferir e salvar. O `relatorio.md`, na pasta de trabalho, traz cada obra, a tabela de atributos e o que ficou sem obra, com o motivo.

Uma camada de pontes do DNIT ou a carta antiga melhora o resultado: abra-a no projeto e diga o nome e a origem. Sem nenhuma, o agente decide pela imagem e escreve isso no relatório.

## Regras usadas

- Modelagem **EDGV Topo 2.0 v1.1.0** (retirada do repositório público `dsgoficial/modelagens` em 16/12/2026; pode haver versão posterior) e **Topo 1.4.7**, reconhecidas pela camada de destino.
- ET-ADGV 3.0, Tabela 1. Ponte, travessia e túnel menores que 20 m seriam ponto, mas a EDGV Topo só tem linha para eles: entram com o comprimento real.
- Regras de atributação de `dsgoficial/configuracoes_producao`.
- Escolhas nossas, em `inter_dsg/dados/parametros.json`: comprimento padrão quando a imagem não mostra as pontas (ponte 12 m, vau 10 m, bueiro 4 m além da plataforma) e limiares de imagem. Ponte sem detalhe do subtipo entra como ponte fixa (203).

## Resultado do teste

QGIS 4.2.3 em Linux, com imagem Google Satellite, por ser teste. Nenhuma fonte: nem OpenStreetMap, nem camada de pontes.

**Campo Grande/MS, 4,16 km²**, sobre vias, ferrovia e hidrografia extraídas pelas versões anteriores dos nossos agentes, em que vias e ferrovia partiam do OpenStreetMap: 6 cruzamentos, que deram 1 galeria de 67 m sob quatro pistas, 1 ponte ferroviária e 1 passagem em nível. Um cruzamento ficou sem obra, porque a drenagem do banco está uns 100 m fora do lugar. O resultado é o mesmo da versão 0.1.0, que lia o OpenStreetMap. As rotinas do DSGTools apontaram 9 vértices não compartilhados, todos corrigidos.

**Palmas/TO, quatro áreas, 281 km²**, contra a carta 1:25.000 oficial. São 108 cruzamentos; em 67 deles a carta tem obra. A coluna da versão 0.2.0 é a **sugestão do programa aceita sem olhar**, sem fonte nenhuma; a da 0.1.0 é a decisão da IA, que via a imagem e lia o OpenStreetMap:

| Obra na carta oficial | 0.2.0, só a sugestão | 0.1.0, IA com OpenStreetMap |
|---|---|---|
| Bueiro | 38 de 45 | 43 de 45 |
| Ponte | 13 de 18 | 8 de 18 |
| Vau | 0 de 4 | 1 de 4 |
| Total | 51 de 67 | 52 de 67 |

- **As duas colunas não medem a mesma coisa.** Nas três primeiras áreas a 0.1.0 ainda não sugeria ponte quando o rio tem nome; daí vêm 3 das 5 pontes a mais, ao custo de alguns bueiros. A decisão da IA sem o OpenStreetMap não foi repetida, porque o gabarito já era conhecido.
- **Ponte pequena e vau continuam o ponto fraco**: sob mata a imagem não mostra. Uma camada de pontes do DNIT ou a carta antiga resolve o que a imagem não mostra; nenhuma das duas foi testada em área real.
- Nos outros 41 cruzamentos a carta não tem obra nenhuma. O agente sempre lança uma, porque a regra pede.
- **DSGTools:** nas quatro áreas as rotinas apontaram 13 geometrias inválidas, todas de vértices repetidos que já estavam nas vias, e 72 vértices não compartilhados. Depois da correção, nenhum. Quatro linhas de via sem comprimento foram apagadas.
- **Tempo:** na maior área, de 189,67 km² e 33 cruzamentos, a 0.1.0 levou cerca de 3 minutos do primeiro ao último passo, com a IA olhando; 100 segundos foram do programa baixando e medindo a imagem. Na 0.2.0, gravar essa área, com as rotinas do DSGTools, leva 8 segundos. O tempo depende do número de cruzamentos, não da área.
- Como corretor, a 0.1.0 leu e fechou as 30 flags do teste do revisor, sem erro de regra depois. Não foi refeito em área real; o teste sintético passa.

## Limites

- Rodou no QGIS 4.2.3 em Linux, com um processo por chamada, como faz o MCP. Ainda não testado pelo complemento MCP, no Windows, com Codex nem com ortoimagem da DSG. Testado só com Claude.
- O que a hidrografia e as vias não trazem não vira cruzamento. Em Palmas, 4 bueiros oficiais ficaram de fora por isso.
- Túnel sob a água não apareceu em área real, só no teste sintético. O agente exige as duas bocas e a fonte.
- Material e nome ficam vazios ou desconhecidos quando não há fonte: a imagem não mostra.
- A ordem de prioridade das fontes só foi testada com dados simulados.

## Licenças e créditos

- Este código: GPL 3 (`LICENSE`).
- Modelagem EDGV Topo: `dsgoficial/modelagens`, Apache 2.0. Regras de atributação e fluxo: `dsgoficial/configuracoes_producao`, MIT, 1º Centro de Geoinformação.
- OpenStreetMap: © colaboradores, ODbL. Só consultado para tirar dúvida; nenhuma geometria dele entra no banco.
- Google Satellite: os termos do Google restringem digitalizar a partir das imagens. Só para teste e exemplo; na produção, imagem local ou WMS do projeto.
