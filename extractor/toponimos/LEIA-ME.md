# Agente executor de Topônimos

Versão 0.2.0, 26/12/2026. Em teste.

Mudanças em relação à 0.1.1: o Google Satellite só abre em teste declarado; o nome oficial tem prioridade sobre o da carta antiga; o OpenStreetMap deixou de ser fonte e virou consulta; ao gravar, o agente roda o DSGTools e corrige o que ele aponta.

Agente de IA que faz a subfase **Localidade + Elemento Fisiográfico (topônimos)** na EDGV 3.0 Topo, para 1:25.000, com o QGIS aberto. Também atua como corretor das flags do revisor. Reúne nomes do **IBGE, de outros dados oficiais e de cartas antigas**, confere o lugar na imagem e preenche os atributos.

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
4. Instale e ative o complemento **DSGTools**, em versão para o QGIS 4. O agente usa as rotinas dele no fim do trabalho; sem ele, grava e avisa que a conferência não foi feita.
5. Copie esta pasta. No Claude Code, para `.claude/skills/toponimos` do seu usuário. No Codex, abra o Codex dentro dela.

O agente usa só a ferramenta `execute_code`; outro servidor MCP do QGIS que a tenha deve servir. Essa ferramenta executa código no seu QGIS: use-a só com o servidor local. O cliente precisa abrir imagens do disco, no mesmo computador do QGIS.

## Usar

Pode ser feita desde o início da produção; com a área edificada e a hidrografia prontas, a conferência é melhor. Abra no QGIS a imagem, o banco, a moldura e as fontes e peça, por exemplo:

> Use o agente toponimos. Extraia as localidades e os topônimos na moldura selecionada. Imagem "Ortoimagem", carta antiga "SC-22-Z-B 1980" e a camada "localidades_ibge". Pasta de trabalho: C:\trabalho\folha1_topo.

> Use o agente toponimos como corretor: resolva as flags abertas do revisor.

As feições ficam em edição, para você conferir e salvar. O `relatorio.md` traz a lista de nomes com a fonte de cada um, a tabela de atributos e o que ficou de fora.

## Imagem e fontes

- **Imagem:** use a imagem que está no projeto do QGIS, arquivo local ou WMS. O Google Satellite serve só para teste e exemplo, nunca para produção.
- **Geometria:** é sempre a da imagem em uso.
- **Atributos**, em ordem de prioridade: 1) dados oficiais (IBGE, ANA, DNIT, FUNAI, INCRA, prefeitura e outros órgãos); 2) cartas antigas do Exército, que o operador fornece; 3) dados não oficiais.
- **OpenStreetMap:** só para consulta, para tirar dúvida. Nenhuma geometria dele é copiada, nem ajustada: o agente olha a referência e desenha a feição sobre a imagem.
- **Conferência final com o DSGTools:** ao terminar, o agente roda duas rotinas do DSGTools na área em que trabalhou e corrige o que elas apontarem: geometrias inválidas (com vértices duplicados e afins) e vértices não compartilhados, inserindo os que faltam.

Nesta subfase, na prática:

1. **IBGE**: as [Localidades do Brasil do Censo 2022](https://geoftp.ibge.gov.br/organizacao_do_territorio/estrutura_territorial/localidades/Localidades_do_Brasil/2022/) (com categoria, sem população), os bairros do Censo e o Banco de Nomes Geográficos do Brasil. Baixe no site do IBGE e abra no projeto como camada.
2. O que houver de oficial: FUNAI, INCRA, prefeitura, reambulação.
3. **Carta antiga**, raster georreferenciado. A IA lê quadro a quadro. É dela que vem a maior parte dos nomes.
4. **OpenStreetMap**: nome que só ele traz não entra no banco. Vai para o relatório como nome a confirmar. É escolha nossa, por causa da licença; muda com `aceitar_nome_so_do_osm` em `topo_dsg/dados/parametros.json`.

Quando o IBGE e a carta escrevem o mesmo nome de formas diferentes, vale a do IBGE. O relatório traz a fonte de cada nome.

## Regras usadas

- Modelagem **EDGV Topo 2.0 v1.1.0** (retirada do repositório público `dsgoficial/modelagens` em 16/12/2026; pode haver versão posterior) e **Topo 1.4.7**, reconhecidas pela camada de destino.
- Regras de atributação de `dsgoficial/configuracoes_producao`: nome obrigatório, inicial maiúscula, população obrigatória em cidade e capital e vazia nos outros tipos. Regras do fluxo de topônimos: linha não toca ponto, pontos não se sobrepõem, nada fora da moldura.
- ET-ADGV 3.0: praia em ponto. Nomes não têm tamanho mínimo.
- Escolhas nossas, em `topo_dsg/dados/parametros.json`: distâncias para juntar e repetir nomes; condomínio e loteamento como localidade; a fonte do nome no campo `observacao`, porque a EDGV Topo não tem campo próprio.

## Resultado do teste

Duas folhas 1:25.000 de Palmas/TO, 379 km² no total, QGIS 4.2.3 em Linux, com o Google ao fundo por ser teste. A conta é contra os nomes do vetor oficial das mesmas folhas. Fontes: a carta e o IBGE, sem o OpenStreetMap.

| | Folha do Jaú, 189,7 km² | Folha de Luzimangues, 189,6 km² |
|---|---|---|
| Topônimos gravados | 27 (26 localidades e 1 serra) | 49 (46 localidades e 3 praias) |
| Nomes no vetor oficial | 32 | 53 |
| Achados | 26 | 49 |
| Erros nas regras | 0 | 0 |
| DSGTools: apontamentos | 0 | 0 |

- **A carta lida foi a própria carta oficial.** O teste mede a leitura, não a completude com uma carta antiga de verdade.
- A versão 0.1.1 gravava 28 e 51 topônimos. Saíram quatro nomes que só o OpenStreetMap trazia: Sonho Novo, na folha do Jaú; Barcelona Residencial, Jardim Madri e Poção, na de Luzimangues. Nenhum está no vetor oficial. Entrou Canto Grande, povoado de beira de estrada que só o IBGE traz.
- A leitura da carta foi a mesma da 0.1.1; a decisão dos nomes, a posição, a validação e a gravação foram refeitas.
- Folha do Jaú: os seis que faltaram são quatro praias, um condomínio e Bom Jesus do Jaú. Estão no vetor, mas não aparecem impressos nos quadros lidos.
- Folha de Luzimangues: os quatro que faltaram são duas praças e duas ilhas, lidas e deixadas para outras subfases. A leitura desta folha não foi às cegas.
- **IBGE** (Localidades do Brasil, Censo 2022): nenhum lugar na folha do Jaú e 3 na de Luzimangues. Em oito folhas de Palmas são 11 lugares, contra 216 do vetor oficial: **serve para o tipo e para a zona rural, não substitui a carta antiga nem a reambulação**.
- Leitura das categorias do IBGE conferida também em Boa Vista/RR, Brasília, Palmas e no Recôncavo Baiano: 626 lugares.
- **DSGTools:** as folhas quase só têm pontos, e a rotina não achou nada. Num teste com defeitos plantados (vértice duplicado, laço, vizinhos sem vértice em comum), o agente corrigiu todos e a segunda rodada deu zero.
- **Tempo**, medido na 0.1.1: 1,8 min e 1,2 min para cerca de 190 km² cada, do primeiro ao último passo registrado, sem contar baixar a imagem.
- Como corretor, fechou as 79 flags do teste do revisor, e os bancos voltaram aos mesmos 27 e 49 topônimos, com os mesmos tipos.

## Limites

- Os bairros do Censo e o Banco de Nomes Geográficos não foram testados. Regiões administrativas do Distrito Federal, "Núcleo Urbano" e "Outras Localidades" do IBGE entram como nome local, escolha nossa.
- Nenhuma cidade ou capital no teste real; a regra da população foi testada só com dados simulados.
- Morro, pico e o uso do MDT, nome de ilha e localidade em polígono: só com dados simulados.
- Rodou com um processo por chamada, como faz o MCP. Ainda não testado pelo complemento MCP, no Windows, com Codex nem com ortoimagem da DSG. As rotinas do DSGTools rodaram pelo código do complemento, carregado sem a interface.
- O DSGTools roda só nas camadas de topônimos: vértice entre serra e rio ou estrada não é exigido, porque a linha da serra é apoio do nome, não limite.
- Povoado, núcleo e lugarejo se distinguem por serviços e propriedade da terra. Sem o IBGE, o tipo é indicação e pede reambulação.

## Licenças e créditos

- Este código: GPL 3 (`LICENSE`).
- Modelagem EDGV Topo: `dsgoficial/modelagens`, Apache 2.0. Regras de atributação e fluxo: `dsgoficial/configuracoes_producao`, MIT, 1º Centro de Geoinformação.
- OpenStreetMap, só consultado: © colaboradores do OpenStreetMap, ODbL.
- Google Satellite: os termos do Google restringem digitalizar a partir das imagens. Por isso ele só abre em teste ou exemplo; na produção, a imagem é a do projeto.
