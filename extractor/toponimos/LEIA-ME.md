# Agente executor de Topônimos

Versão 0.1.1, 26/12/2026. Em teste.

Mudança em relação à 0.1.0: lê o arquivo real de localidades do Censo 2022 do IBGE. A 0.1.0 não achava a categoria, e cidade, vila e povoado entravam sem o tipo certo.

Agente de IA que faz a subfase **Localidade + Elemento Fisiográfico (topônimos)** na EDGV 3.0 Topo, para 1:25.000, com o QGIS aberto. Também atua como corretor das flags do revisor. Reúne nomes de **cartas antigas, IBGE e fontes abertas**, confere o lugar na imagem e preenche os atributos.

Um modelo que enxerga imagens (Claude, Codex ou outro) lê a carta e decide. O código em Python do QGIS junta as fontes, escreve por extenso, valida e grava, sem aprendizado de máquina.

## O que ele extrai

| Camada | Feições |
|---|---|
| `llp_localidade_p` | cidade, vila, núcleo, povoado, lugarejo, nome local; na Topo 2.0 também aldeia indígena, comunidade quilombola e bairro |
| `llp_localidade_a` | o contorno da localidade, só se o operador pedir |
| `elemnat_toponimo_fisiografico_natural_p` | morro, montanha, chapada, maciço, planalto, planície, península, ponta, cabo, praia, pico |
| `elemnat_toponimo_fisiografico_natural_l` | serra (a EDGV Topo só aceita serra em linha) |

Também preenche o campo `nome`, **só quando está vazio**, de ilhas, massa d'água, drenagem, elementos fisiográficos e outras feições já extraídas.

Não são desta subfase: praça e parque urbano (planimetria), fazenda e sítio (edificação), unidade de conservação e terra indígena (limite especial).

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente |
| `AGENTS.md` | entrada para o Codex e outros |
| `topo_dsg/` | ferramentas (Python do QGIS, sem instalar nada) |
| `topo_dsg/dados/` | atributos, domínios, regras oficiais e parâmetros |
| `testes/teste_sintetico.py` | teste sem internet |

## Instalar

1. QGIS 4 (testado no 4.2.3).
2. No QGIS: Complementos > Gerenciar e instalar complementos > **QGIS MCP** (de nkarasiak; os agentes anteriores usaram o 0.16.4). Clique em Start Server; a porta padrão é a 9876.
3. Instale o `uv` (https://docs.astral.sh/uv/). Depois ligue o servidor MCP ao seu cliente:
   - Claude Code: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Codex: `codex mcp add qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Outros: servidor stdio com o mesmo comando `uvx`.
4. Copie esta pasta. No Claude Code, para `.claude/skills/toponimos` do seu usuário. No Codex, abra o Codex dentro dela.

O agente usa só a ferramenta `execute_code`; outro servidor MCP do QGIS que a tenha deve servir. Essa ferramenta executa código no seu QGIS: use-a só com o servidor local. O cliente precisa abrir imagens do disco, no mesmo computador do QGIS.

## Usar

Pode ser feita desde o início da produção; com a área edificada e a hidrografia prontas, a conferência é melhor. Abra no QGIS a imagem, o banco, a moldura e as fontes e peça, por exemplo:

> Use o agente toponimos. Extraia as localidades e os topônimos na moldura selecionada. Imagem "Ortoimagem", carta antiga "SC-22-Z-B 1980" e a camada "localidades_ibge". Pasta de trabalho: C:\trabalho\folha1_topo.

> Use o agente toponimos como corretor: resolva as flags abertas do revisor.

As feições ficam em edição, para você conferir e salvar. O `relatorio.md` traz a lista de nomes com a fonte de cada um, a tabela de atributos e o que ficou de fora.

### As fontes fazem o resultado

1. **Carta antiga**, raster georreferenciado. A IA lê quadro a quadro.
2. **IBGE**: as [Localidades do Brasil do Censo 2022](https://geoftp.ibge.gov.br/organizacao_do_territorio/estrutura_territorial/localidades/Localidades_do_Brasil/2022/) (com categoria, sem população), os bairros do Censo e o Banco de Nomes Geográficos do Brasil. Baixe no site do IBGE e abra no projeto como camada.
3. **OpenStreetMap**, que o agente consulta sozinho pela internet.
4. O que houver: reambulação, FUNAI, INCRA, prefeitura.

Só com o OpenStreetMap falta a maior parte dos nomes (veja o teste).

## Regras usadas

- Modelagem **EDGV Topo 2.0 v1.1.0** (retirada do repositório público `dsgoficial/modelagens` em 16/12/2026; pode haver versão posterior) e **Topo 1.4.7**, reconhecidas pela camada de destino.
- Regras de atributação de `dsgoficial/configuracoes_producao`: nome obrigatório, inicial maiúscula, população obrigatória em cidade e capital e vazia nos outros tipos. Regras do fluxo de topônimos: linha não toca ponto, pontos não se sobrepõem, nada fora da moldura.
- ET-ADGV 3.0: praia em ponto. Nomes não têm tamanho mínimo.
- Escolhas nossas, em `topo_dsg/dados/parametros.json`: distâncias para juntar e repetir nomes; condomínio e loteamento como localidade; a fonte do nome no campo `observacao`, porque a EDGV Topo não tem campo próprio.

## Resultado do teste

Duas folhas 1:25.000 de Palmas/TO, 379 km² no total, QGIS 4.2.3 em Linux. A conta é contra os nomes do vetor oficial das mesmas folhas.

| | Folha do Jaú, 189,7 km² | Folha de Luzimangues, 189,6 km² |
|---|---|---|
| Topônimos gravados | 28 (27 localidades e 1 serra) | 51 (48 localidades e 3 praias) |
| Nomes no vetor oficial | 32 | 53 |
| Achados com carta e OpenStreetMap | 26 | 49 |
| Achados **só** com o OpenStreetMap | não medido | **12** |
| Erros nas regras | 0 | 0 |

- **A carta lida foi a própria carta oficial.** O teste mede a leitura, não a completude com uma carta antiga de verdade.
- Folha do Jaú: os seis que faltaram (quatro praias, um condomínio e Bom Jesus do Jaú) estão no vetor, mas não aparecem impressos nos quadros lidos. O último o OpenStreetMap trazia, e o agente recusou por não ver povoado no ponto. Foi um erro, e o roteiro hoje manda deixar como nome local e avisar.
- Folha de Luzimangues: os quatro que faltaram são duas praças e duas ilhas, lidas e deixadas para outras subfases. Nesta folha a leitura não foi às cegas: a lista do que faltava no teste só com OpenStreetMap já tinha sido vista.
- **IBGE real** (Localidades do Brasil, Censo 2022): nenhum lugar na folha do Jaú e 3 na de Luzimangues. Um confirmou o tipo da vila de Luzimangues, um confirmou Capivara e um era novo, Canto Grande, um povoado de beira de estrada que não está no vetor oficial com esse nome naquele ponto. Com ele, a folha passa a 52 topônimos. Em oito folhas de Palmas, o arquivo traz 11 lugares, contra 216 localidades e nomes locais do vetor oficial: **serve para o tipo e para a zona rural, não substitui a carta antiga nem a reambulação**.
- Leitura das categorias do IBGE conferida também em Boa Vista/RR, Brasília, Palmas e no Recôncavo Baiano: 626 lugares, com capital, cidade, vila, povoado, aldeia e quilombola.
- **Tempo:** 1,8 min e 1,2 min, do primeiro ao último passo registrado, para cerca de 190 km² cada. Não conta baixar a imagem antes nem os acertos feitos no programa durante o teste.
- Como corretor, fechou as 76 flags do teste do revisor e os bancos voltaram aos mesmos 28 e 51 topônimos, com os mesmos tipos.

## Limites

- Os bairros do Censo e o Banco de Nomes Geográficos não foram testados. Regiões administrativas do Distrito Federal, "Núcleo Urbano" e "Outras Localidades" do IBGE entram como nome local, escolha nossa.
- Nenhuma cidade ou capital no teste real; a regra da população foi testada só com dados simulados.
- Morro, pico e o uso do MDT, nome de ilha e localidade em polígono: só com dados simulados.
- Rodou com um processo por chamada, como faz o MCP. Ainda não testado pelo complemento MCP, no Windows, com Codex nem com ortoimagem da DSG. O DSGTools não foi rodado.
- Povoado, núcleo e lugarejo se distinguem por serviços e propriedade da terra. Sem o IBGE, o tipo é indicação e pede reambulação.

## Licenças e créditos

- Este código: GPL 3 (`LICENSE`).
- Modelagem EDGV Topo: `dsgoficial/modelagens`, Apache 2.0. Regras de atributação e fluxo: `dsgoficial/configuracoes_producao`, MIT, 1º Centro de Geoinformação.
- Nomes do OpenStreetMap: © colaboradores do OpenStreetMap, ODbL.
- Google Satellite: os termos do Google restringem digitalizar a partir das imagens. Sirva-se dela para teste; na produção, use imagem com licença para isso.
