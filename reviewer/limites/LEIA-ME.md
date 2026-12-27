# Agente revisor de Limite especial e legal, com área sem dados

Versão 0.2.0, 26/12/2026. Em teste.

Agente de IA que revisa limite legal, limite especial, área sem dados e ponto de controle na EDGV 3.0 Topo, para 1:25.000, com o QGIS aberto. Ele **não corrige nada**: cria flags em `aux_revisao_p`, `aux_revisao_l` e `aux_revisao_a`, com a descrição do erro, para o corretor resolver. Refaz por conta própria as faces e confere pontas, níveis, centroides, polígonos, linha da carta, atributos, marcos e as fontes oficiais. Não usa aprendizado de máquina: um modelo que enxerga imagens (Claude, Codex ou outro) decide, e o código em Python do QGIS mede e desenha.

## Imagem e fontes

- **Imagem:** use a imagem que está no projeto do QGIS, arquivo local ou WMS. O Google Satellite serve só para teste e exemplo, nunca para produção.
- **Geometria:** é sempre a da imagem em uso.
- **Atributos**, em ordem de prioridade: 1) dados oficiais (IBGE, DNIT, ANA e outros órgãos); 2) cartas antigas do Exército, que o operador fornece; 3) dados não oficiais, como o OpenStreetMap.
- **OpenStreetMap:** só para consulta, para tirar dúvida. Nenhuma geometria dele é copiada, nem ajustada: o agente olha a referência e desenha a feição sobre a imagem.

Para o revisor isso quer dizer: a flag de atributo sai da fonte que manda mais, com o nome dela na descrição. Diferença só com o OpenStreetMap é dúvida para olhar, nunca erro, e o traçado dele não é comparado. O revisor não roda as rotinas do DSGTools que o executor roda no fim, porque não modifica as feições.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente e lista dos códigos |
| `AGENTS.md` | entrada para o Codex e outros |
| `lim_rev/` | ferramentas (Python do QGIS, sem instalar nada) |
| `lim_rev/dados/` | atributos, domínios, regras oficiais e parâmetros |
| `testes/teste_sintetico.py` | teste sem internet; precisa da pasta do executor (variável `LIMITES_EXECUTOR`, se ela não estiver ao lado) |
| `testes/erros_de_teste.py` | insere 42 tipos de erro numa cópia de um banco e confere as flags com o gabarito |

## Instalar

1. QGIS 4 (testado no 4.2.3).
2. No QGIS: Complementos > Gerenciar e instalar complementos > **QGIS MCP** (de nkarasiak; os agentes anteriores usaram o 0.16.4). Clique em Start Server; a porta padrão é a 9876.
3. Instale o `uv` (https://docs.astral.sh/uv/). Depois ligue o servidor MCP ao seu cliente:
   - Claude Code: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Codex: `codex mcp add qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Outros: servidor stdio com o mesmo comando `uvx`.
4. Copie esta pasta. No Claude Code, para `.claude/skills/revisor-limites` do seu usuário. No Codex, abra o Codex dentro dela.

O agente usa só a ferramenta `execute_code`; outro servidor MCP do QGIS que a tenha deve servir. Essa ferramenta executa código no seu QGIS: use-a só com o servidor local. O cliente precisa abrir imagens do disco, no mesmo computador do QGIS.

## Usar

Abra no QGIS o projeto com as camadas de limite e de área sem dados, a hidrografia, as vias, a ferrovia, a imagem e a moldura e peça:

> Use o agente revisor-limites. Revise os limites e a área sem dados na moldura selecionada, com a imagem "Ortoimagem". As UCs estaduais estão na camada "ucs_estado". Pasta de trabalho: C:\trabalho\folha1_revisao.

As flags ficam em edição, para você conferir e salvar. O `relatorio_revisao.md` lista as flags, o que foi descartado e por quê. Depois, o agente executor pode agir como corretor: ele lê essas flags e as fecha uma a uma.

Para revisar uma cópia do banco, salve e feche o banco no QGIS antes de copiar o arquivo: com ele aberto, as últimas edições podem estar no arquivo `-wal` ao lado e não ir na cópia.

## Como a flag é preenchida

| Campo | Conteúdo |
|---|---|
| `descricao` | o que está errado |
| `corrigido` | 2 (Não) |
| `subfase_id` | o que o operador informar; senão, vazio |
| `observacao` | `lim_rev [pasta] código e feição` |

Regravar troca só as flags do agente ainda abertas. Flag de outra pessoa, corrigida ou com justificativa não é tocada. Uma impressão digital das camadas, antes e depois, prova que nada mudou nelas.

## Resultado do teste

Cópias de dois bancos do agente executor 0.2.0, com erros sorteados. O agente revisou sem abrir o gabarito.

| Área | Bancos | Erros plantados | Achados às cegas | Flags |
|---|---|---|---|---|
| Foz do Iguaçu/PR, 173,9 km² | 4 | 20 | 18 | 23 |
| Palmas/TO, 1.137,7 km² | 4 | 35 | 31 | 50 |
| **Total** | 8 | **55** | **49** | 73 |

- Erros que só a fonte mostra (nome, tipo, população, território que falta): 7 de 7. Erros de regra: 42 de 48.
- **Os 6 que faltaram estão encobertos por outro erro plantado no mesmo território:** some a flag ou sai com outro código. Por isso, revise de novo depois de corrigir.
- 21 das 73 flags não casam com a lista: são consequência de um erro plantado.
- Nos dois bancos sem erro plantado: 0 erro e 11 suspeitas para olhar. São limite que segue o rio enquanto a malha do IBGE, 1:250.000, passa ao lado, e o rio da fronteira mapeado dos dois lados.
- Dois bancos corrigidos pelo executor voltaram ao revisor sem nenhum erro.
- O serviço da ANA parou durante a rodada. Usamos a leitura dele feita pelo executor na mesma noite.
- **Tempo de programa:** cerca de 1 segundo para 174 km² e 6 segundos para 1.138 km², sem contar a espera pela internet. O tempo da IA não foi medido.
- Nas versões anteriores, com outros sorteios e bancos: 44 de 56 e 49 de 55.

**Leia o número com cuidado.** Quem escreveu o detector também escreveu a lista de erros e extraiu as áreas; o sorteio esconde o lugar, não o tipo. Erros de um operador real podem ser outros, e a medida é otimista.

## Limites

- Rodou no QGIS 4.2.3 em Linux, com um processo por chamada, como faz o MCP. Ainda não testado pelo complemento MCP, no Windows, com Codex nem com ortoimagem da DSG. Testado só com Claude.
- No teste foram usadas as regras, as fontes e a triagem. A folha de limites sobre a imagem (`ver_limites`) funciona, mas não entrou na conta.
- A ANA não traz APA. APA, quilombo, assentamento ou área militar que falta só aparece com uma fonte que os tenha.
- Só em cena simulada: ponto de controle, área sem dados do operador, costa, EDGV Topo 1.4.

## Regras, licenças e créditos

- EDGV Topo 2.0 v1.1.0 e Topo 1.4.7 (`dsgoficial/modelagens`, Apache 2.0); regras de atributação de `dsgoficial/configuracoes_producao` (MIT, 1º Centro de Geoinformação). Escolhas nossas em `lim_rev/dados/parametros.json`.
- Este código: GPL 3 (`LICENSE`).
- Municípios e população: IBGE. UCs: ICMBio. Terras indígenas: FUNAI. Publicação: ANA/SNIRH. OpenStreetMap (© colaboradores, ODbL): só consultado; este pacote não contém nem grava dados dele.
- Google Satellite: os termos do Google restringem digitalizar a partir das imagens. Só para teste e exemplo, nunca para produção.
