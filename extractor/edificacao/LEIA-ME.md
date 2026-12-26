# Agente extrator de Edificação

Versão 0.1.0, 26/12/2026. Em teste.

Agente de IA que faz a subfase **Edificação** na EDGV 3.0 Topo, para 1:25.000, com o QGIS aberto. Também atua como corretor das flags do revisor. Ele consulta a **área edificada** do banco e muda de regra conforme o lugar:

- **fora dela**, extrai todas as edificações;
- **dentro dela**, só a edificação identificada (escola, saúde, templo, órgão público, indústria...) e os depósitos.

O programa procura telhados por cor, brilho, forma, borda e sombra, com limiares escritos num arquivo, sem aprendizado de máquina nem redes neurais. Um modelo que enxerga imagens (Claude, Codex ou outro) olha, decide e completa.

## O que ele extrai

| Camada | Feições |
|---|---|
| `constr_edificacao_p`, `constr_edificacao_a` | edificações, ponto ou polígono, com `tipo`, `nome`, `endereco`, `situacao_fisica` e os demais atributos |
| `constr_deposito_p`, `constr_deposito_a` | silo, tanque, reservatório, caixa d'água, com `tipo`, `finalidade`, `tipo_exposicao` e os demais |

Polígono a partir de 1 mm² (625 m²), com cantos de 90 graus; menor que isso, ponto.

### Dentro da área edificada

A Figura 1 da ET-ADGV lista as classes que definem a área construída. Desse quadro, esta subfase faz `Edificacao` e `Deposito_Geral`. As outras são de outras subfases: o agente anota o que viu, com a posição, e isso sai no relatório. Piscina, passeio e espelho d'água só existem em escalas maiores.

A edificação genérica fica de fora dentro da mancha por duas razões: a ET-RDG 2025 (2.2.18) diz que em área densamente edificada as edificações em geral não são representadas, salvo as de referência; e em oito cartas 1:25.000 oficiais que consultamos há 103 genéricas dentro da área edificada e 12.739 fora. Se a sua orientação for outra, troque `dentro_da_area_edificada` para `"todas"` em `parametros.json`.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente |
| `AGENTS.md` | entrada para o Codex e outros |
| `edificacao_dsg/` | ferramentas (Python do QGIS, sem instalar nada) |
| `edificacao_dsg/dados/` | atributos, domínios, regras oficiais, mínimos da norma e parâmetros |
| `testes/teste_sintetico.py` | teste sem internet |

## Instalar

1. QGIS 4 (testado no 4.4.1).
2. No QGIS: Complementos > Gerenciar e instalar complementos > **QGIS MCP** (de nkarasiak; os agentes anteriores usaram o 0.16.4). Clique em Start Server; a porta padrão é a 9876.
3. Instale o `uv` (https://docs.astral.sh/uv/). Depois ligue o servidor MCP ao seu cliente:
   - Claude Code: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Codex: `codex mcp add qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Outros: servidor stdio com o mesmo comando `uvx`.
4. Copie esta pasta. No Claude Code, para `.claude/skills/edificacao` do seu usuário. No Codex, abra o Codex dentro dela.
5. O DSGTools é recomendado: o agente roda os algoritmos dele para conferir ângulos, repetições e geometria.

O agente usa só a ferramenta `execute_code`; outro servidor MCP do QGIS que a tenha deve servir. Essa ferramenta executa código no seu QGIS: use-a só com o servidor local. O cliente precisa abrir imagens do disco, no mesmo computador do QGIS.


## Usar

No fluxo de produção, antes desta subfase vêm ferrovia, via de deslocamento, hidrografia e **área edificada**. Sem a última o agente não começa. Abra no QGIS o projeto com elas, a imagem, o banco e a moldura e peça, por exemplo:

> Use o agente edificacao. Extraia as edificações na moldura selecionada, com a imagem "Ortoimagem" e o banco aberto. Pasta de trabalho: C:\trabalho\folha1_edif.

> Use o agente edificacao como corretor: resolva as flags abertas do revisor.

As feições ficam em edição, para você conferir e salvar. O `relatorio.md`, na pasta de trabalho, traz a contagem dentro e fora, a tabela de atributos, o que ficou de fora e o que é de outra subfase.

**Tipo e nome precisam de fonte.** Sem camada sua, o agente consulta o OpenStreetMap, pela internet. O CNEFE do IBGE ou uma camada de escolas, saúde e órgãos públicos melhora muito o resultado: abra-a no projeto e diga o nome.

## Regras usadas

- Modelagem **EDGV Topo 2.0 v1.1.0** (retirada do repositório público `dsgoficial/modelagens` em 16/12/2026; pode haver versão posterior) e **Topo 1.4.7**, reconhecidas pela camada de destino.
- ET-ADGV 3.0, Tabela 1 e Figura 1; ET-RDG 2025, 2.2.18.
- Regras de atributação de `dsgoficial/configuracoes_producao` e os 90 graus com tolerância de 0,1 do DSGTools.
- Escolhas nossas, em `edificacao_dsg/dados/parametros.json`: depósito nesta subfase (o fluxo não diz de quem é); cobertura de menos de 25 m² não é proposta; limiares de imagem; valores iniciais `situacao_fisica` construída e `material_construcao` desconhecido.

## Resultado do teste

Oeste de Campo Grande/MS, 4,16 km² (1,51 km² de área edificada e 2,65 km² fora), QGIS 4.4.1 em Linux, imagem Google Satellite, vias, ferrovia, hidrografia e área edificada dos nossos próprios agentes.

| | Fora | Dentro | Total |
|---|---|---|---|
| Edificação, ponto | 62 | 1 | 63 |
| Edificação, polígono | 0 | 6 | 6 |
| Depósito, ponto | 4 | 11 | 15 |
| Depósito, polígono | 3 | 0 | 3 |

- 7 edificações com tipo especializado, 6 com nome, 4 com endereço, todas pelo OpenStreetMap; 18 depósitos com tipo, pela imagem.
- O programa propôs 103 telhados; a IA aceitou 46 e fez outros 45 olhando a imagem. Ou seja: sem alguém olhando, falta metade.
- 0 erro nas regras. DSGTools: 0 ângulo incorreto, 0 geometria repetida, 0 inválida.
- **Tempo:** cerca de 9 minutos para 4,16 km² (2,1 min por km²), com a IA olhando. Fora disso, uns 4 minutos para baixar a imagem na primeira vez.
- Como corretor, leu e fechou as 40 flags do teste do revisor e o banco voltou às 87 feições. Os pontos refeitos na imagem ficaram a no máximo 10 m da posição original.

## Limites

- Rodou no QGIS 4.4.1 em Linux, com um processo por chamada, como faz o MCP. Ainda não testado pelo complemento MCP, no Windows, com Codex nem com ortoimagem da DSG. Testado só com Claude e numa área real só.
- A leitura do CNEFE foi testada só com pontos simulados.
- Não houve comparação com carta oficial nem com campo: a completude foi conferida só na imagem, janela por janela.
- Casa sob árvores e telhado escuro escapam ao programa e dependem de a IA olhar.
- Dentro da área edificada, o que a fonte não traz não aparece. No teste o OpenStreetMap não tinha nenhum templo na área; pode haver.
- Uso de fábrica pela forma do prédio é palpite: o frigorífico do teste está marcado para confirmar em campo.

## Licenças e créditos

- Este código: GPL 3 (`LICENSE`).
- Modelagem EDGV Topo: `dsgoficial/modelagens`, Apache 2.0. Regras de atributação e fluxo: `dsgoficial/configuracoes_producao`, MIT, 1º Centro de Geoinformação.
- Tipos, nomes e endereços do OpenStreetMap: © colaboradores do OpenStreetMap, ODbL.
- Google Satellite: os termos do Google restringem digitalizar a partir das imagens. Sirva-se dela para teste; na produção, use imagem com licença para isso.
