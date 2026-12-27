# Agente executor de Ferrovia

Versão 0.3.0, 26/12/2026. Em teste.

Agente de IA que faz a subfase **Ferrovia** na EDGV 3.0 Topo, para 1:25.000, com o QGIS aberto. Também atua como corretor das flags do revisor. Ele olha a imagem carregada no projeto, desenha cada linha em cima dos trilhos e busca no DNIT a bitola, a concessionária e o nome. Divide a linha em cada viaduto e túnel ferroviário e preenche os atributos deles. **Ferrovia planejada e ainda não construída não entra no banco**: fica listada no relatório. Percorre também a área inteira na imagem, atrás de linhas que as fontes não têm. Depois valida pelas regras oficiais e grava na camada `infra_ferrovia_l`. Não usa segmentação nem aprendizado de máquina: um modelo que enxerga imagens (Claude, Codex ou outro) decide, e o código em Python do QGIS desenha.

## Imagem e fontes

- **Imagem:** use a imagem que está no projeto do QGIS, arquivo local ou WMS. O Google Satellite serve só para teste e exemplo, nunca para produção.
- **Geometria:** é sempre a da imagem em uso.
- **Atributos**, em ordem de prioridade: 1) dados oficiais (IBGE, DNIT, ANA e outros órgãos); 2) cartas antigas do Exército, que o operador fornece; 3) dados não oficiais, como o OpenStreetMap.
- **OpenStreetMap:** só para consulta, para tirar dúvida. Nenhuma geometria dele é copiada, nem ajustada: o agente olha a referência e desenha a feição sobre a imagem.
- **Conferência final com o DSGTools:** ao terminar, o agente roda duas rotinas do DSGTools na área em que trabalhou e corrige o que elas apontarem: geometrias inválidas (com vértices duplicados e afins) e vértices não compartilhados, inserindo os que faltam.

O relatório diz que imagem foi usada, de onde veio cada valor, cada consulta ao OpenStreetMap com a dúvida que a motivou, e o antes e depois do DSGTools.

## Novidades da 0.3.0

- O agente **desenha** a ferrovia sobre a imagem. Antes, partia da geometria do OpenStreetMap e a ajustava; isso acabou.
- Recusa Google e outros mapas de internet, salvo em teste declarado.
- Aceita **cartas antigas do Exército**, em vetor ou folha escaneada, e respeita a ordem das fontes: valor de fonte mais fraca não substitui o da mais forte sem motivo escrito.
- Roda as duas rotinas do DSGTools ao gravar, corrige e repete até zerar.
- Avisa quando uma linha acaba perto da moldura sem chegar nela.

A 0.2.0 trouxe os viadutos e túneis ferroviários.

## Viadutos e túneis no banco

Na Topo 2.0 não há camada própria. O trecho de `infra_ferrovia_l` é dividido nas pontas da obra e o pedaço recebe `tipo_elemento_viario` (302 viaduto, 101 túnel, 102 passagem sob via, 203 ponte), `material_construcao_elemento_viario`, `posicao_relativa` e `nome_elemento_viario`. A documentação da modelagem diz que `infra_elemento_viario_l` fica para o caso puro, então o agente não escreve nela.

Ponte sobre rio, bueiro e passagem em nível são da subfase de interseção de hidrografia com transporte. Se a imagem mostra a ponte ferroviária, este agente já a registra.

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
2. Complemento **DSGTools** instalado e ativo, para a conferência final. Sem ele o agente trabalha, mas avisa que a conferência não foi feita.
3. No QGIS: Complementos > Gerenciar e instalar complementos > **QGIS MCP** (de nkarasiak, 0.16.4). Clique em Start Server; a porta padrão é a 9876.
4. Instale o `uv` (https://docs.astral.sh/uv/). Depois ligue o servidor MCP ao seu cliente:
   - Claude Code: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Codex: `codex mcp add qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Outros: servidor stdio com o mesmo comando `uvx`.
5. Copie esta pasta. No Claude Code, para `.claude/skills/ferrovia` do seu usuário. No Codex, abra o Codex dentro dela.

Se o agente de via de deslocamento já funciona no seu computador, bastam os passos 2 e 5. O agente usa só a ferramenta `execute_code`, que executa código no seu QGIS: use-a só com o servidor local. O cliente precisa abrir imagens do disco, no mesmo computador do QGIS.

## Usar

> Use o agente ferrovia. Extraia as ferrovias na moldura selecionada, com a imagem "Ortoimagem" e o banco aberto. Pasta de trabalho: C:\trabalho\folha1_ferrovia.

> Use o agente ferrovia como corretor: resolva as flags abertas do revisor.

As linhas ficam em edição, para você conferir e salvar. O `relatorio.md`, na pasta de trabalho, diz de onde veio cada atributo, o que ficou fora e por quê.

## O que cada fonte tem

| | DNIT (`vgeo:vw_dif_ferrovias`) | Carta antiga | OpenStreetMap, só consulta |
|---|---|---|---|
| Prioridade nos atributos | 1ª | 2ª | 3ª |
| Traçado | grosseiro, até centenas de metros fora; não é usado | mostra onde procurar | mostra onde olhar; nunca é copiado |
| Bitola | métrica, larga, mista | conforme a carta | em milímetros |
| Concessionária | código (RMP, FCA...) | não traz a atual | quase sempre |
| Nome | da linha; errado em Guaramirim/SC | conforme a carta | da linha, ou nome popular |
| Planejadas | não traz | não traz | traz, marcadas como planejadas ou em obra |
| Viaduto, ponte, túnel | não traz | conforme a carta | traz, às vezes com nome; não separa viaduto de ponte |

## Regras usadas

- Modelagem **EDGV Topo 2.0 v1.1.0** (retirada do repositório público `dsgoficial/modelagens` em 16/12/2026; pode haver versão posterior) e **Topo 1.4.7**, reconhecidas pela camada.
- ET-ADGV 3.0, classe 1.11.5: trecho de no mínimo 10 mm (250 m); raio de topologia de 0,04 mm (1 m); concessionária obrigatória quando a administração é concessionada. Viaduto e túnel: a partir de 0,8 mm (20 m).
- Regras de atributação de `dsgoficial/configuracoes_producao`.
- Escolha nossa: viaduto menor que 20 m continua marcado no trecho, porque explica o cruzamento; o relatório avisa.
- Escolhas nossas, em `dados/parametros.json`: linhas a menos de 2 mm (50 m) viram uma só com `nr_linhas`, porque a norma manda separar só o que se distingue na escala, sem dizer a distância; quebra máxima de 12° na linha e de 25° no entroncamento. A linha dupla ou múltipla corre sobre um dos trilhos, não no meio do feixe.

## Resultado do teste

QGIS 4.2.3 em Linux, versão 0.3.0. As cinco áreas foram desenhadas do zero sobre a imagem. **Google Satellite, só por ser teste.**

| | Campinas/SP | Indubrasil, Campo Grande/MS | Guaramirim/SC | Viaduto Mula Preta/RS | Viaduto 13/RS |
|---|---|---|---|---|---|
| Área | 3,7 km² | 2,6 km² | 4,0 km² | 11,1 km² | 7,0 km² |
| Trechos | 19 (8,3 km) | 7 (3,6 km) | 2 (2,5 km) | 15 (5,4 km) | 11 (3,4 km) |
| Viadutos | 2 (66 e 14 m) | não há | não há | 3 (348, 293 e 127 m) | 3 (509, 271 e 266 m) |
| Túneis, só a parte dentro da área | 1 (147 m) | não há | não há | 5 (160 a 590 m) | 2 (127 e 805 m) |
| Consultas ao OpenStreetMap | 0 | 0 | 1 | 1 | 1 |
| Tempo, do desenho à gravação | cerca de 7 min | 4 min | 2 min 30 s | 8 min 30 s | 3 min 40 s |
| Erros nas regras oficiais | 0 | 0 | 0 | 0 | 0 |
| DSGTools, geometrias inválidas | 0 | 0 | 0 | 0 | 0 |
| DSGTools, vértices não compartilhados, antes e depois | 2 e 0 | 0 e 0 | 0 e 0 | 0 e 0 | 0 e 0 |

- O tempo não inclui baixar o DNIT nem um acerto posterior em Campinas.
- As consultas: em Guaramirim, que linha é esta e se havia ferrovia planejada (havia uma, de 929 m, que ficou fora); nas duas áreas do Rio Grande do Sul, onde ficam túneis escondidos pela sombra e pela mata.
- O revisor achou, em Campinas, uma linha que parava 37 m antes da moldura. Foi corrigida, e o validador passou a avisar.
- Campinas tinha 27 trechos na 0.2.0: linhas do pátio a menos de 50 m agora são uma só, com `nr_linhas`.
- Em relação à 0.2.0, metade de cada linha mudou menos de 0,7 a 2,7 m, conforme a área. O terceiro viaduto de Mula Preta tem 127 m na imagem; a versão anterior trazia 236 m, da fonte.

## Limites

- Viaduto alto aparece deslocado na imagem, porque ela não corrige a altura do tabuleiro: no Viaduto 13, cerca de 36 m em relação à base dos pilares, mais que os 12,5 m do PEC A. O agente segue o tabuleiro visto na imagem.
- O traçado dentro do túnel é estimado entre os dois emboques. Emboque na sombra ou na mata é estimado; no teste, com ajuda da consulta ao OpenStreetMap.
- Ferrovia e viaduto dependem de a IA vê-los na imagem. Linha sob mata fechada, ou coberta por trem parado, segue os trilhos visíveis dos dois lados.
- Carta antiga só foi testada com dado simulado, por falta de uma carta real com ferrovia.
- WMS foi testado com um serviço do IBGE, só para abrir e desenhar a imagem.
- Na Topo 1.4.7 a ferrovia não traz as quatro medidas da obra (vão, largura, extensão, carga); viaduto e túnel nela não foram testados.
- Ainda não testado pelo complemento MCP, no Windows, com Codex, nem com ortoimagem da DSG. Testado só com Claude. Do DSGTools rodaram as duas rotinas finais e as regras de atributação; o workflow completo de ferrovia, não.
- A imagem não mostra o terceiro trilho da bitola mista nem quem é a concessionária: isso é da fonte.
- Metrô, bonde e VLT têm suporte, mas não foram testados.
- O servidor do DNIT pode não responder; há caminho por arquivo.
- A concessão pode mudar: em 2026 as da Malha Oeste e da FCA estavam em prorrogação. Confira na ANTT.

## Licenças e créditos

- Este código: GPL 3 (`LICENSE`).
- Modelagem EDGV Topo: `dsgoficial/modelagens`, Apache 2.0. Regras de atributação: `dsgoficial/configuracoes_producao`, MIT, 1º Centro de Geoinformação. Convertidas para `ferrovia_dsg/dados/modelo_ferrovia.json`.
- OpenStreetMap: © contribuidores do OpenStreetMap, ODbL. O agente só o consulta para tirar dúvida; nenhuma geometria dele vai para o banco. Se um atributo vier dele, o relatório diz qual: confira a licença antes de distribuir.
- DNIT: camada pública de ferrovias. Nomes das empresas: Anuário Estatístico do Brasil 2024, IBGE, tabela 5.2.2.1.
- Google Satellite: os termos do Google restringem digitalizar a partir das imagens. O agente só a aceita em teste declarado.
