# Agente executor de Limite especial e legal, com área sem dados

Versão 0.3.0, 31/12/2026. Em teste.

Agente de IA que extrai, na EDGV 3.0 Topo, para 1:25.000 ou 1:50.000, sem abrir o QGIS ou com ele aberto: **limite legal** (internacional, estadual, municipal), **limite especial** (unidade de conservação, terra indígena, quilombola, assentamento, área militar), **área sem dados** e **ponto de controle**. Também atua como corretor das flags do revisor.

O programa lê as fontes oficiais, traça cada divisa uma vez, no nível mais alto, leva-a para cima do rio, da margem, da via ou da cerca que ela acompanha e preenche os atributos. Não usa aprendizado de máquina nem redes neurais. Um modelo que enxerga imagens (Claude, Codex ou outro) confere os territórios e olha cada trecho.

## Área sem dados

- **Fora do Brasil:** o agente delimita sozinho, a partir do limite internacional. Se a carta mapeia o rio da fronteira inteiro, começa na margem de lá (`sem_dados="margem"`).
- **Demais casos** (sem imagem, nuvem, área não mapeada, acesso proibido): o operador delimita, com um desenho ou uma camada. O agente só sugere manchas sem imagem.

## Imagem e fontes

- **Imagem:** use a imagem que está no projeto do QGIS, arquivo local ou WMS. O Google Satellite serve só para teste e exemplo, nunca para produção.
- **Geometria:** é sempre a da imagem em uso.
- **Atributos**, em ordem de prioridade: 1) dados oficiais (IBGE, DNIT, ANA e outros órgãos); 2) cartas antigas do Exército, que o operador fornece; 3) dados não oficiais, como o OpenStreetMap.
- **OpenStreetMap:** só para consulta, para tirar dúvida. Nenhuma geometria dele é copiada, nem ajustada: o agente olha a referência e desenha a feição sobre a imagem.
- **Conferência final com o DSGTools:** ao terminar, o agente roda duas rotinas do DSGTools na área em que trabalhou e corrige o que elas apontarem: geometrias inválidas (com vértices duplicados e afins) e vértices não compartilhados, inserindo os que faltam.

Nesta subfase, o traçado legal vem da fonte oficial, e a imagem diz qual feição ele acompanha. O relatório traz a fonte de cada atributo.

## Onde cada coisa é gravada

| O quê | EDGV Topo 2.0 | EDGV Topo 1.4 |
|---|---|---|
| Divisa fora de feição | `delimitador_limite_legal_l`, `delimitador_limite_especial_l` | `llp_limite_legal_l`, `delimitador_limite_especial_l` |
| Divisa sobre rio, margem, via, ferrovia ou cerca | na própria feição: `limite_legal`, `limite_especial`, `em_litigio` | linha desenhada em cima |
| Dono de cada face | `centroide_limite_legal_p`, `centroide_limite_especial_p` | só o especial |
| Linha da carta | `llp_limite_legal_l` | igual |
| Polígonos | `llp_limite_legal_a`, `llp_limite_especial_a` | `llp_pais_a`, `llp_unidade_federacao_a`, `llp_limite_especial_a` |
| Área sem dados | `llp_area_sem_dados_a`, com delimitador e centroide | igual |
| Marcos | `llp_ponto_controle_p` | igual |

A Topo 1.4 não tem limite municipal.

## Novidades da 0.3.0

- **Executor só executa.** Extrai, preenche atributos, valida, roda o DSGTools e salva. `gravar()` só para no que é do executor; o que ninguém conferiu volta em `para_o_revisor` e vai para o relatório. `duvida()` deixa a pergunta escrita na feição, e o revisor a recebe na triagem.
- Roda no Python do QGIS, **sem janela e sem MCP**, com comando para abrir o banco pronto só para inspeção. Com o QGIS aberto, por MCP, continua funcionando.
- 1:50.000 como opção: `escala=50000`. Mínimos e janelas acompanham a escala.
- Roteiro curto; correção de flags, casos especiais em arquivos à parte, que o agente abre só quando precisa.
- Janela aberta com `ver()` conta como vista. `definir()` aceita também o caminho do arquivo.

Teste da 0.3.0: só com dados simulados, em Linux (QGIS 4.4.1). Nenhuma área real foi refeita; os resultados abaixo são das versões anteriores.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente |
| `CORRETOR.md` e `referencia.md` | correção de flags e casos especiais; o agente abre só quando precisa |
| `sem_janela.py`, `sem_janela.bat` | rodam o agente no Python do QGIS, sem janela, e abrem o banco pronto para inspeção |
| `AGENTS.md` | entrada para o Codex e outros |
| `lim_dsg/` | ferramentas (Python do QGIS, sem instalar nada) |
| `lim_dsg/dados/` | atributos, domínios, regras oficiais e parâmetros |
| `testes/teste_sintetico.py` | teste sem internet, nas versões 2.0 e 1.4 |

## Instalar

1. QGIS 4 com o complemento **DSGTools** (Complementos > Gerenciar e instalar complementos).
2. Copie esta pasta. No Claude Code, para `.claude/skills/limites` do seu usuário. No Codex, abra o Codex dentro dela.
3. Confira, no Prompt de Comando, dentro da pasta: `sem_janela.bat testar`. No fim aparece `FUNCIONOU` ou `NÃO FUNCIONOU`, com o que mandar. Em Linux e macOS: `python3 sem_janela.py testar`.

O agente roda no Python do QGIS, sem abrir janela e sem servidor MCP. Se o QGIS não for achado, defina a variável `QGIS_PYTHON` com o caminho do `python-qgis.bat` (pasta `bin` do QGIS). O cliente precisa abrir imagens do disco, no mesmo computador.

**Com o QGIS aberto, por MCP** (opcional): instale o complemento **QGIS MCP** (de nkarasiak, testado o 0.16.4) e clique em Start Server; instale o `uv` (https://docs.astral.sh/uv/) e ligue o servidor ao cliente: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server` (no Codex, `codex mcp add qgis -- ...`). A ferramenta `execute_code` executa código no seu QGIS: use-a só com o servidor local.

## Usar

> Use o agente limites sem janela, em 1:50.000. Imagem: C:\trabalho\mosaico.tif. Banco: C:\trabalho\folha1.gpkg. Área: C:\trabalho\area.gpkg. Pasta de trabalho: C:\trabalho\folha1_limites.

Para ver o banco: `sem_janela.bat ver --pasta <sessão>`. Abre no QGIS uma **cópia** só de leitura; repetir o comando atualiza a cópia (F5 no QGIS).

Com o QGIS aberto, por MCP:

Antes desta etapa vêm hidrografia, via de deslocamento e ferrovia. Abra no QGIS o projeto com elas, a imagem (arquivo local ou WMS) e a moldura e peça, por exemplo:

> Use o agente limites. Extraia limites e área sem dados na moldura selecionada, com a imagem "Ortoimagem". As UCs estaduais estão na camada "ucs_estado". Pasta de trabalho: C:\trabalho\folha1_limites.

> Use o agente limites como corretor: resolva as flags abertas do revisor.

Sem janela, o agente salva no banco. Com o QGIS aberto, as feições ficam em edição, para você conferir e salvar. O `relatorio.md`, na pasta de trabalho, traz cada território, cada trecho com o afastamento da fonte e a tabela de atributos.

## Fontes

| Fonte | Traz | Falta |
|---|---|---|
| ANA/SNIRH, pela internet | municípios do IBGE (base 1:250.000), UCs do ICMBio, terras indígenas da FUNAI | APA |
| API do IBGE, pela internet | população do Censo 2022, pelo geocódigo | sem rede, fica vazia, com aviso |
| Camada do projeto ou WFS | o que você tiver: dado de órgão, carta antiga | você diz se é oficial, carta ou outra |
| OpenStreetMap | **só consulta**: aponta o que pode estar faltando | não entra no banco |

A camada da ANA também traz população, mas é uma estimativa antiga (os valores batem com a de 2014): o agente não a usa.

**Quilombola, assentamento, UC estadual e área militar precisam de camada sua** para sair completos.

## Regras usadas

- Modelagem **EDGV Topo 2.0 v1.1.0** (retirada do repositório público `dsgoficial/modelagens` em 16/12/2026; pode haver versão posterior) e **Topo 1.4.7**, reconhecidas pela camada de destino. Regras de atributação de `dsgoficial/configuracoes_producao`.
- A ET-ADGV não dá tamanho mínimo para limites. Pedaço menor que 1 mm² na carta (625 m²) é apontado, porque costuma ser fresta entre duas linhas.
- Escolhas nossas, em `lim_dsg/dados/parametros.json`: até onde a linha da fonte pode estar da feição que ela acompanha (125 m para município, 60 m para UC, 50 m para terra indígena).

## Resultado do teste

QGIS 4.2.3 em Linux, DSGTools 5.4.1, imagem Google Satellite (é teste). Números da versão 0.2.0, sem nenhuma geometria do OpenStreetMap.

**Foz do Iguaçu/PR, 173,9 km²**, na fronteira com a Argentina: 20,6 km de limite internacional, que também é o do Parque Nacional do Iguaçu, 18,9 km deles marcados no Rio Iguaçu; Foz do Iguaçu, Paraná, Brasil e Argentina; 14.279 ha de área sem dados, a partir do limite. O rio é o da ANA. Nas cataratas, 1,8 km foram desenhados sobre a imagem, porque ali o eixo do rio da ANA se afasta do canal da divisa.

**Palmas/TO, 1.137,7 km²:** 3 municípios, 2 APAs e 1 parque estadual. 67,1 km de limite municipal (17,5 sobre drenagem) e 127,6 km de limite especial (67,1 sobre drenagem). As UCs vieram de uma camada oficial, porque a ANA não traz APA: aqui elas testam o traçado, não a fonte.

| Rotina do DSGTools | Foz do Iguaçu, antes e depois | Palmas, antes e depois |
|---|---|---|
| Geometrias inválidas | 0 e 0 | 10 e 0 |
| Vértices não compartilhados | 57 e 0 | 1.651 e 0 |

- Validação do agente sem erro nas duas áreas; gravar de novo não muda nada.
- Os polígonos construídos pelo algoritmo do DSGTools batem com os do agente: a maior diferença é de 0,2 ha em Foz do Iguaçu e de 10 ha em Palmas (0,01% da área).
- **Tempo de programa:** 0,2 minuto para 174 km² e 0,9 minuto para 1.138 km². O tempo da IA olhando os trechos não foi medido.
- Como corretor, resolveu 13 das 14 flags de dois bancos de Foz do Iguaçu com erros plantados, e os atributos voltaram aos de antes. A que ficou é uma via desenhada na área sem dados, da subfase de vias. O revisor não achou mais erro.

## Limites

- O modo sem janela rodou no Windows (QGIS 4.2.3) só com a subfase de via; nesta, só em Linux, com dados simulados. 1:50.000 nesta subfase também não foi testado em área real.
- Rodou no QGIS 4.2.3 em Linux, com um processo por chamada, como faz o MCP. Ainda não testado pelo complemento MCP, no Windows, com Codex nem com ortoimagem da DSG. Testado só com Claude.
- O DSGTools rodou sem a janela do QGIS, só com os algoritmos carregados.
- As rotinas do DSGTools olham o traçado dos limites e o que encosta nele. Vértice solto só entre feições de outras subfases é contado no relatório, não corrigido.
- Só em cena simulada: ponto de controle, costa e mar, área sem dados do operador, terras indígenas sobrepostas, EDGV Topo 1.4.
- Sem teste: fronteira seca, WFS, terra indígena sobre UC em área real.
- O limite municipal da fonte é generalizado. Onde ele não segue feição nenhuma, herda esse erro, e `geometria_aproximada` fica Sim.
- Limite internacional oficial é da comissão demarcadora (CBDL). Confira a linha antes de publicar a carta.

## Licenças e créditos

- Este código: GPL 3 (`LICENSE`).
- Modelagem EDGV Topo: `dsgoficial/modelagens`, Apache 2.0. Regras de atributação: `dsgoficial/configuracoes_producao`, MIT, 1º Centro de Geoinformação.
- Municípios e população: IBGE. UCs: ICMBio. Terras indígenas: FUNAI. Publicação: ANA/SNIRH.
- OpenStreetMap (© colaboradores, ODbL): só consultado na tela. Este pacote não contém nem grava dados dele.
- DSGTools: `dsgoficial/DsgTools`, GPL. O agente chama os algoritmos do complemento instalado; não os inclui.
- Google Satellite: os termos do Google restringem digitalizar a partir das imagens. Só para teste e exemplo, nunca para produção.
