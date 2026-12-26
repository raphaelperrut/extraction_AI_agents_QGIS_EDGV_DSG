# Agente executor de Hidrografia

Versão 0.1.2, 25/12/2026. Em teste.

Agente de IA que faz a subfase **Hidrografia** na EDGV 3.0 Topo, para 1:25.000, com o QGIS aberto. Também atua como corretor das flags do revisor. Ele acha os vales no MDT, leva cada linha para a mata ciliar na imagem, contorna rios de margem dupla, lagos e represas, desenha barragens, ilhas, corredeiras e demais elementos, traça as curvas de nível (ou usa as do banco) e preenche os atributos. Os nomes vêm da base de rios da ANA e, se houver, de cartas antigas abertas no QGIS. Não usa aprendizado de máquina: um modelo que enxerga imagens (Claude, Codex ou outro) decide, e o código em Python do QGIS desenha e mede.

## O que ele extrai

| Camada | Feições |
|---|---|
| `elemnat_trecho_drenagem_l` | rios, córregos e canais, em rede e no sentido do fluxo |
| `cobter_massa_dagua_a`, com delimitador e centroide | rio de margem dupla, lago, lagoa, represa, açude |
| `elemnat_ilha_a` e `_p` | ilhas |
| `infra_barragem_l` e `_a` | barragens e diques |
| `infra_elemento_infraestrutura_l` e `_p` | comportas (vertedouro de barragem) |
| `elemnat_elemento_hidrografico_p`, `_l`, `_a` | corredeira, queda d'água (cachoeira, salto, catarata), banco de areia, rocha em água, olho d'água |
| `elemnat_sumidouro_vertedouro_p` | sumidouro (a água some) e vertedouro (a água reaparece) |
| `infra_vala_l`, `elemnat_terreno_sujeito_inundacao_a` | vala, terreno sujeito a inundação |
| `elemnat_curva_nivel_l` | curvas de 10 m, se o banco não as tiver |

Atenção: na EDGV, "vertedouro" é o ponto em que a água reaparece depois de um sumidouro. O vertedouro de uma barragem entra como comporta.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente |
| `AGENTS.md` | entrada para o Codex e outros |
| `hid_dsg/` | ferramentas (Python do QGIS, sem instalar nada) |
| `hid_dsg/dados/` | atributos, domínios, regras oficiais, mínimos da norma e parâmetros |
| `testes/teste_sintetico.py` | teste sem internet |

## Instalar

1. QGIS 4 (testado no 4.2.3).
2. No QGIS: Complementos > Gerenciar e instalar complementos > **QGIS MCP** (de nkarasiak; testado o 0.16.4). Clique em Start Server; a porta padrão é a 9876.
3. Instale o `uv` (https://docs.astral.sh/uv/). Depois ligue o servidor MCP ao seu cliente:
   - Claude Code: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Codex: `codex mcp add qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Outros: servidor stdio com o mesmo comando `uvx`.
4. Copie esta pasta. No Claude Code, para `.claude/skills/hidrografia` do seu usuário. No Codex, abra o Codex dentro dela.
5. O DSGTools é recomendado para rodar o workflow oficial no fim.

O agente usa só a ferramenta `execute_code`; outro servidor MCP do QGIS que a tenha deve servir. Essa ferramenta executa código no seu QGIS: use-a só com o servidor local. O cliente precisa abrir imagens do disco, no mesmo computador do QGIS.

## Usar

Abra no QGIS o projeto com a imagem, o banco, a moldura e o MDT e peça, por exemplo:

> Use o agente hidrografia. Extraia a hidrografia na moldura selecionada, com a imagem "Ortoimagem", o MDT da pasta D:\mdt e o banco aberto. Os nomes que faltarem na ANA, procure na carta "MI 1644 100k". Pasta de trabalho: C:\trabalho\folha1_hid.

> Use o agente hidrografia como corretor: resolva as flags abertas do revisor.

As feições ficam em edição, para você conferir e salvar. O `relatorio.md`, na pasta de trabalho, diz de onde veio cada atributo, o que saiu e por quê.

## Regras usadas

- Modelagem **EDGV Topo 2.0 v1.1.0** (retirada do repositório público `dsgoficial/modelagens` em 16/12/2026; pode haver versão posterior) e **Topo 1.4.7**, reconhecidas pela camada de destino.
- ET-ADGV 3.0, em 1:25.000: nascente de no mínimo 250 m; massa d'água a partir de 20 m de largura; ilha em área a partir de 2.500 m²; barragem a partir de 20 m; dique, 125 m; corredeira em linha, 50 m.
- Equidistância de 10 m, com mestra a cada 50 m.
- Regras de atributação de `dsgoficial/configuracoes_producao`, menos as do regime.
- **Regime sempre 0 (desconhecido)**, em trechos, massas d'água e centroides, por decisão do projeto. A regra oficial R10_V pede 1 (permanente) em oceano, baía, enseada e laguna: ali o DSGTools vai acusar.
- Escolhas nossas, em `hid_dsg/dados/parametros.json`: curso candidato a partir de 20 ha de contribuição e segunda passada com 8 ha; a linha pode andar até 70 m do vale do MDT para achar a mata ciliar.

## Resultado do teste

QGIS 4.2.3 em Linux, imagem Google Satellite, FathomDEM, nomes da ANA, sem carta antiga:

| | Ribeirão Taquaruçu, Palmas/TO | Barragem de Lajeado/TO |
|---|---|---|
| Área | 24,6 km² | 19,4 km² |
| Trechos de drenagem | 38 (25,8 km) | 47 (24,5 km) |
| Massas d'água, ilhas | 13 e 4 | 8 e 3 |
| Barragens, comporta | 1 e 0 | 5 e 1 |
| Rocha em água, corredeira | 0 | 3 e 2 |
| Curvas de nível | 68 | 45 |
| Drenagem no fundo do vale do MDT | 100% | 96% |
| Curso que cruza a mesma curva duas vezes | 0 | 0 |
| Indício de mata na linha e a 80 m dela (0 a 100) | 75 e 52 | 62 e 19 |
| Erros nas regras | 0 | 0 |

**Tempo.** A primeira extração, sem os nomes, levou 5 min em Taquaruçu; a de Lajeado, com os nomes, 8 min. Depois houve correções apontadas pelo revisor e a segunda passada, que não estão nesse tempo.

**Contra a carta oficial 1:25.000**, em Taquaruçu, sem que o agente a usasse: 85% da rede oficial tem linha do agente a até 50 m, e 91% a até 100 m; da rede do agente, 92% tem linha oficial a até 50 m. Faltam sobretudo nascentes pequenas. A carta pode ser de outra época que a imagem. As curvas do MDT diferem das oficiais em 2,8 m (erro médio quadrático); 95% ficam a até 5 m. Isto não é avaliação de PEC.

## Novidades da 0.1.2

- Ilha, corredeira, queda d'água e banco de areia: a ferramenta escolhe ponto, linha ou área pelo tipo, e o roteiro manda procurá-los em todas as janelas com rio. Antes, banco de areia só saía se a geometria fosse informada.
- O eixo do rio contorna a ilha desenhada à mão.
- O teste sintético cria os quatro elementos.

## Novidades da 0.1.1

- O regime é sempre gravado como desconhecido. A ferramenta recusa outro valor, e o modo corretor troca o que vier diferente do banco.

## Limites

- As ferramentas rodaram no QGIS 4.2.3 em Linux, com um processo por chamada, como faz o MCP. Ainda não testado pelo complemento MCP, no Windows, com Codex, com ortoimagem da DSG, nem com carta antiga. Testado só com Claude.
- Queda d'água, banco de areia, sumidouro, vertedouro, vala e terreno sujeito a inundação têm ferramenta e regra, mas nenhum foi extraído nas áreas de teste. Queda d'água e banco de areia passaram só pelo teste sintético.
- Sob mata fechada o leito não aparece: a linha segue o meio da mata e o fundo do vale, com o erro de um MDT de 30 m.
- A ANA não tem o nome de todos os afluentes. Em Taquaruçu, três córregos com nome na carta oficial não o têm na ANA. Carta antiga ajuda.
- O servidor da ANA às vezes não responde; há caminho por arquivo.

## Licenças e créditos

- Este código: GPL 3 (`LICENSE`).
- Modelagem EDGV Topo: `dsgoficial/modelagens`, Apache 2.0. Regras de atributação: `dsgoficial/configuracoes_producao`, MIT, 1º Centro de Geoinformação.
- Nomes: Base Hidrográfica Ottocodificada Multiescalas 2017 50k (BHO 2017 50k) e massas d'água, Agência Nacional de Águas e Saneamento Básico (ANA).
- FathomDEM v1-0: Fathom, licença **CC BY-NC-SA 4.0**, que proíbe uso comercial e obriga a dar crédito e a manter a mesma licença em produto derivado, como curva de nível (doi 10.5281/zenodo.14523356). Para produto com outra licença, use outro MDT.
- Google Satellite: os termos do Google restringem digitalizar a partir das imagens. Sirva-se dela para teste; na produção, use imagem com licença para isso.
