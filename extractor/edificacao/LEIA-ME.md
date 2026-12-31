# Agente extrator de Edificação

Versão 0.3.0, 31/12/2026. Em teste.

Agente de IA que faz a subfase **Edificação** na EDGV 3.0 Topo, para 1:25.000 ou 1:50.000, sem abrir o QGIS ou com ele aberto. Também atua como corretor das flags do revisor. Ele consulta a **área edificada** do banco e muda de regra conforme o lugar:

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

## Imagem e fontes

- **Imagem:** use a imagem que está no projeto do QGIS, arquivo local ou WMS. O Google Satellite serve só para teste e exemplo, nunca para produção: o programa o recusa, a não ser com um pedido explícito de teste, que fica no relatório.
- **Geometria:** é sempre a da imagem em uso.
- **Atributos**, em ordem de prioridade: 1) dados oficiais (CNEFE do IBGE, INEP, saúde e outros órgãos); 2) cartas antigas do Exército, que o operador fornece; 3) dados não oficiais, como o OpenStreetMap.
- **OpenStreetMap:** só para consulta, para tirar dúvida. Nenhuma geometria dele é copiada, nem ajustada: o agente olha a referência e desenha a feição sobre a imagem.
- **Conferência final com o DSGTools:** ao terminar, o agente roda duas rotinas do DSGTools na área em que trabalhou e corrige o que elas apontarem: geometrias inválidas (com vértices duplicados e afins) e vértices não compartilhados, inserindo os que faltam.

Quando duas fontes discordam, o valor da mais forte fica e o relatório diz de onde veio cada um. O que só tem fonte não oficial sai numa lista à parte, para confirmar.

## Novidades da 0.3.0

- **Executor só executa.** Extrai, preenche atributos, valida, roda o DSGTools e salva. `gravar()` só para no que é do executor; o que ninguém conferiu volta em `para_o_revisor` e vai para o relatório. `duvida()` deixa a pergunta escrita na feição, e o revisor a recebe na triagem.
- Roda no Python do QGIS, **sem janela e sem MCP**, com comando para abrir o banco pronto só para inspeção. Com o QGIS aberto, por MCP, continua funcionando.
- **Blocos em paralelo**, até 12 ao mesmo tempo e nunca vizinhos, nem pelo canto. Cada bloco recebe só o seu pedaço das camadas de outras subfases.
- 1:50.000 como opção: `escala=50000`. Mínimos e janelas acompanham a escala.
- Roteiro curto; correção de flags, casos especiais e blocos em arquivos à parte, que o agente abre só quando precisa.
- Janela aberta com `ver()` conta como vista. `definir()` aceita também o caminho do arquivo.

Teste da 0.3.0: só com dados simulados, em Linux (QGIS 4.4.1). Nenhuma área real foi refeita; os resultados abaixo são das versões anteriores.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente |
| `CORRETOR.md`, `BLOCOS.md`, `referencia.md` | correção de flags, área grande em blocos e casos especiais; o agente abre só quando precisa |
| `sem_janela.py`, `sem_janela.bat` | rodam o agente no Python do QGIS, sem janela, e abrem o banco pronto para inspeção |
| `blocos.py` | divide a área em blocos, recorta os insumos e junta os bancos |
| `AGENTS.md` | entrada para o Codex e outros |
| `edificacao_dsg/` | ferramentas (Python do QGIS, sem instalar nada) |
| `edificacao_dsg/dados/` | atributos, domínios, regras oficiais, mínimos da norma e parâmetros |
| `testes/teste_sintetico.py` | teste sem internet; com o DSGTools ativo, testa também a conferência final |

## Instalar

1. QGIS 4 com o complemento **DSGTools** (Complementos > Gerenciar e instalar complementos).
2. Copie esta pasta. No Claude Code, para `.claude/skills/edificacao` do seu usuário. No Codex, abra o Codex dentro dela.
3. Confira, no Prompt de Comando, dentro da pasta: `sem_janela.bat testar`. No fim aparece `FUNCIONOU` ou `NÃO FUNCIONOU`, com o que mandar. Em Linux e macOS: `python3 sem_janela.py testar`.

O agente roda no Python do QGIS, sem abrir janela e sem servidor MCP. Se o QGIS não for achado, defina a variável `QGIS_PYTHON` com o caminho do `python-qgis.bat` (pasta `bin` do QGIS). O cliente precisa abrir imagens do disco, no mesmo computador.

**Com o QGIS aberto, por MCP** (opcional): instale o complemento **QGIS MCP** (de nkarasiak, testado o 0.16.4) e clique em Start Server; instale o `uv` (https://docs.astral.sh/uv/) e ligue o servidor ao cliente: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server` (no Codex, `codex mcp add qgis -- ...`). A ferramenta `execute_code` executa código no seu QGIS: use-a só com o servidor local.

## Usar

> Use o agente edificacao sem janela, em 1:50.000. Imagem: C:\trabalho\mosaico.tif. Banco: C:\trabalho\folha1.gpkg. Área: C:\trabalho\area.gpkg. Pasta de trabalho: C:\trabalho\folha1_edificacao.

> Use o agente edificacao em blocos, em 1:50.000, com a grade C:\trabalho\grade.gpkg (campo nome), 4 ao mesmo tempo, e os insumos de C:\trabalho\folha1.gpkg. Junte no fim e abra o banco para eu ver.

Para ver o banco: `sem_janela.bat ver --pasta <sessão>`. Abre no QGIS uma **cópia** só de leitura; repetir o comando atualiza a cópia (F5 no QGIS).

Com o QGIS aberto, por MCP:

No fluxo de produção, antes desta subfase vêm ferrovia, via de deslocamento, hidrografia e **área edificada**. Sem a última o agente não começa. Abra no QGIS o projeto com elas, a imagem, o banco e a moldura e peça, por exemplo:

> Use o agente edificacao. Extraia as edificações na moldura selecionada, com a imagem "Ortoimagem" e o banco aberto. Pasta de trabalho: C:\trabalho\folha1_edif.

> Use o agente edificacao como corretor: resolva as flags abertas do revisor.

Sem janela, o agente salva no banco. Com o QGIS aberto, as feições ficam em edição, para você conferir e salvar. O `relatorio.md`, na pasta de trabalho, traz a contagem dentro e fora, a tabela de atributos, o que ficou de fora e o que é de outra subfase.

**Tipo e nome precisam de fonte.** Abra no projeto o CNEFE do IBGE, camadas oficiais de escolas, saúde e órgãos públicos e a carta antiga da área, e diga os nomes. Sem nada disso o agente pergunta; se você confirmar que não há, ele registra e só então consulta o OpenStreetMap para as dúvidas.

**Na conferência final** o agente pode inserir vértices na via, no rio ou na área edificada que a edificação cruza ou encosta. A forma não muda, o relatório diz quantos e onde, e a camada fica em edição para você salvar ou desfazer.

## Regras usadas

- Modelagem **EDGV Topo 2.0 v1.1.0** (retirada do repositório público `dsgoficial/modelagens` em 16/12/2026; pode haver versão posterior) e **Topo 1.4.7**, reconhecidas pela camada de destino.
- ET-ADGV 3.0, Tabela 1 e Figura 1; ET-RDG 2025, 2.2.18.
- Regras de atributação de `dsgoficial/configuracoes_producao` e os 90 graus com tolerância de 0,1 do DSGTools.
- Escolhas nossas, em `edificacao_dsg/dados/parametros.json`: depósito nesta subfase (o fluxo não diz de quem é); cobertura de menos de 25 m² não é proposta; limiares de imagem; 10 cm (0,004 mm na carta) como distância em que dois vértices são o mesmo lugar na conferência final; valores iniciais `situacao_fisica` construída e `material_construcao` desconhecido.

## Resultado do teste

Oeste de Campo Grande/MS, 4,16 km² (1,51 km² de área edificada e 2,65 km² fora), QGIS 4.4.1 em Linux, imagem Google Satellite, vias, ferrovia, hidrografia e área edificada dos nossos próprios agentes.

| | Fora | Dentro | Total |
|---|---|---|---|
| Edificação, ponto | 62 | 1 | 63 |
| Edificação, polígono | 0 | 6 | 6 |
| Depósito, ponto | 4 | 11 | 15 |
| Depósito, polígono | 3 | 0 | 3 |

- 7 edificações com tipo especializado e 6 com nome. Não havia fonte oficial ao alcance (a BC250 do IBGE não tem edificação nessa área) nem carta antiga, então o nome e o tipo vieram de consulta ao OpenStreetMap, com o que a imagem mostra anotado em cada uma, e estão na lista para confirmar. 18 depósitos com tipo, pela imagem. Endereço ficou vazio: só entra de fonte oficial ou do operador.
- O programa propôs 103 telhados; a IA aceitou 46 e fez outros 45 olhando a imagem. Ou seja: sem alguém olhando, falta metade.
- 0 erro nas regras. DSGTools: 0 geometria repetida e 0 canto fora de 90 graus.
- **Conferência final:** 0 geometria inválida e 6 vértices não compartilhados, onde três prédios cruzam o limite da área edificada. O agente inseriu os 6 nos prédios e 6 no limite; na segunda rodada, 0. Sobram dois efeitos das rotinas oficiais: a de ângulos aponta esses 6 vértices, que ficam no meio de lados retos (180 graus), e a de geometria inválida aponta 2 prédios que estão certos (falso alarme em graus; em metros passam).
- **O que é da versão anterior:** os contornos e pontos são os da 0.1.0, já desenhados na imagem e não copiados do OpenStreetMap. Na 0.2.0 foram refeitos as fontes, os atributos, a gravação e a conferência final. O tempo e as duas linhas seguintes também são da 0.1.0.
- **Tempo:** cerca de 9 minutos para 4,16 km² (2,1 min por km²), com a IA olhando. Fora disso, uns 4 minutos para baixar a imagem na primeira vez.
- Como corretor, leu e fechou as 40 flags do teste do revisor e o banco voltou às 87 feições. Os pontos refeitos na imagem ficaram a no máximo 10 m da posição original.

## Limites

- O modo sem janela e os blocos rodaram no Windows (QGIS 4.2.3) só com a subfase de via; nesta, só em Linux, com dados simulados. 1:50.000 nesta subfase também não foi testado em área real.
- Rodou no QGIS 4.4.1 em Linux, com um processo por chamada, como faz o MCP. Ainda não testado pelo complemento MCP, no Windows, com Codex nem com ortoimagem da DSG. Testado só com Claude e numa área real só.
- A leitura do CNEFE, das cartas antigas e a ordem entre as fontes foram testadas só com pontos simulados.
- O conserto de vértice duplicado e de prédio encostado foi testado só com casos simulados: na área real não havia nenhum.
- Para prédios, inserir vértice compartilhado no meio de um lado e exigir só cantos de 90 graus são regras oficiais que se contradizem. O agente segue a primeira e conta a segunda em separado.
- Não houve comparação com carta oficial nem com campo: a completude foi conferida só na imagem, janela por janela.
- Casa sob árvores e telhado escuro escapam ao programa e dependem de a IA olhar.
- Dentro da área edificada, o que a fonte não traz não aparece. No teste o OpenStreetMap não tinha nenhum templo na área; pode haver.
- Uso de fábrica pela forma do prédio é palpite: o frigorífico do teste está marcado para confirmar em campo.

## Licenças e créditos

- Este código: GPL 3 (`LICENSE`).
- Modelagem EDGV Topo: `dsgoficial/modelagens`, Apache 2.0. Regras de atributação e fluxo: `dsgoficial/configuracoes_producao`, MIT, 1º Centro de Geoinformação.
- OpenStreetMap: só consulta. Os tipos e nomes confirmados com ele no teste: © colaboradores do OpenStreetMap, ODbL. Nenhuma geometria é copiada.
- Google Satellite: os termos do Google restringem digitalizar a partir das imagens. Só para teste e exemplo; na produção o agente não a usa.
