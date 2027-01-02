# Agente executor de Via de Deslocamento

Versão 0.6.1, 02/01/2027. Em teste.

Agente de IA que faz a subfase **Via de Deslocamento** na EDGV 3.0 Topo, para 1:25.000 ou 1:50.000, sem abrir o QGIS ou com ele aberto. Também atua como corretor das flags do revisor. Ele olha a imagem do projeto e põe cada linha em cima da via, com apoio de dados oficiais (IBGE, DNIT) para nomes, siglas e completude. Percorre a área inteira na imagem e desenha também as vias que nenhuma fonte tem, desde que atendam à EDGV 3.0 Topo e aos mínimos da ET-ADGV 3.0. Depois preenche os atributos, valida pelas regras oficiais, passa duas rotinas do DSGTools e grava na camada `infra_via_deslocamento_l`. Extrai também viadutos e túneis rodoviários, aquedutos, oleodutos, gasodutos e outros dutos, balsas e hidrovias, calçadões, passarelas, teleféricos e funiculares, cada um na sua classe. Não usa segmentação nem treina modelo: um modelo que enxerga imagens (Claude, Codex ou outro) decide, e o código em Python do QGIS desenha.

## Dois métodos

| | Área urbana ou mista | Área rural |
|---|---|---|
| **Padrão** | o programa monta as ruas do IBGE; o modelo confere na imagem, corrige e dá os atributos | o modelo marca pontos e o programa traça, com nome, sigla e jurisdição do IBGE |
| **Completo** (opcional) | o modelo desenha e preenche | o modelo desenha e preenche |

O completo gasta muito mais e serve para a área em que só o desenho do modelo dá a qualidade pedida; peça "método completo" ao agente.

- **Rural ou urbana:** sai dos endereços do Censo 2022 (CNEFE), sem gastar tokens. A área é dividida em quadrículas de uns 500 m; a parte com mais de 200 endereços por km² decide: abaixo de 5% é rural, de 5 a 25% mista, acima urbana. Os limites são escolha nossa.
- **Malha urbana:** as Faces de Logradouros do IBGE são lados de quadra; o programa calcula o eixo das ruas, liga e leva à imagem. O modelo olha cada quadro com e sem a malha e corrige rua deslocada, ligação que falta, rua que o IBGE não tem e viaduto. Bloco com cidade maior que 6 km² é dividido em quartos.
- **Traçado rural:** o programa procura na imagem o que tem cara de via e liga os pontos marcados pelo caminho de menor custo. Os pontos são só guia: a linha fica no meio da faixa, com as curvas que a via tem. Os trajetos de GPS dos recenseadores do IBGE ajudam. O modelo vê o resultado uma vez e corrige.
- **Quarto urbano com muita terra rural:** se 20% ou mais da área não tem rua, o método rural completa essa parte, sem mexer nas ruas já feitas. São mais três perguntas.
- **Lavoura, pasto e mata:** carreador, trilha e contorno de talhão ficam de fora. Um caminho ali só entra se leva a uma sede, liga duas vias ou tem trajeto do IBGE.

## Imagem e fontes

- **Imagem:** use a imagem que está no projeto do QGIS, arquivo local ou WMS. O Google Satellite serve só para teste e exemplo, nunca para produção.
- **Geometria:** é sempre a da imagem em uso.
- **Atributos**, em ordem de prioridade: 1) dados oficiais (IBGE, DNIT, ANA e outros órgãos); 2) cartas antigas do Exército, que o operador fornece; 3) dados não oficiais, como o OpenStreetMap.
- **OpenStreetMap:** só para consulta, para tirar dúvida. Nenhuma geometria dele é copiada, nem ajustada: o agente olha a referência e desenha a feição sobre a imagem.
- **Conferência final com o DSGTools:** ao terminar, o agente roda duas rotinas do DSGTools na área em que trabalhou e corrige o que elas apontarem: geometrias inválidas (com vértices duplicados e afins) e vértices não compartilhados, inserindo os que faltam.

Como o pacote garante isso:

- Sem imagem no projeto, o agente para e pede uma. O Google Satellite só abre com `Via(pasta, teste=True)`, e o relatório sai marcado como teste.
- Cada atributo guarda a origem. Se duas fontes discordam, fica a de maior peso e a outra aparece no relatório.
- Escolha nossa: no que se vê (revestimento, faixas, pistas, canteiro, tipo de obra), a imagem vale mais que a fonte, porque a fonte pode ser antiga. Nome, sigla, jurisdição, administração e concessionária nunca vêm da imagem.
- As funções que trazem geometria recusam o OpenStreetMap, e a validação acusa linha igual à dele.
- Feição de outra subfase não é alterada: o problema aparece no relatório.
- Sem o DSGTools instalado, o relatório avisa que a conferência não foi feita.

As Faces de Logradouros 2022 e a BC250 2025, os endereços do Censo 2022 e os trajetos dos recenseadores, do IBGE, são baixados pelo próprio agente. As faces dizem o nome das ruas, mas são lados de quadra: o eixo é calculado e levado à imagem.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente |
| `CORRETOR.md`, `BLOCOS.md`, `referencia.md` | correção de flags, área grande em blocos e casos especiais; o agente abre só quando precisa |
| `sem_janela.py`, `sem_janela.bat` | rodam o agente no Python do QGIS, sem janela, e abrem o banco pronto para inspeção |
| `blocos.py` | divide a área em blocos e junta os bancos |
| `padrao.py`, `padrao.bat` | classificam os blocos e os fazem pelo método padrão, em paralelo |
| `rural_marcar.md`, `rural_atributos.md` | as perguntas feitas ao modelo no rural |
| `urbano_conferir.md`, `urbano_atributos.md` | as perguntas feitas ao modelo no urbano |
| `estilos/` | simbologia da EDGV Topo, usada só com `ver --estilo-dsg` |
| `AGENTS.md` | entrada para o Codex e outros |
| `via_dsg/` | ferramentas (Python do QGIS, sem instalar nada) |
| `via_dsg/dados/` | atributos, domínios e regras oficiais da via e dos demais transportes; mínimos da norma |
| `testes/` | testes sem internet: `teste_sintetico.py` (vias) e `teste_transportes.py` (obras, dutos e demais, na Topo 2.0 e na 1.4) `teste_blocos.py` (blocos em paralelo) e `teste_fontes_e_varredura.py` (IBGE fora do ar, varredura e pontas) `teste_rural.py` (área rural pelos pontos) , `teste_urbano.py` (área urbana pelas ruas do IBGE) e `teste_malha.py` (rotatória, linha repetida, contorno, avenida em duas pistas e grupo isolado). Com `DSGTOOLS_DIR` apontando para a pasta do DSGTools, testam também a conferência final |

## Instalar

1. QGIS 4 com o complemento **DSGTools** (Complementos > Gerenciar e instalar complementos).
2. Copie esta pasta. No Claude Code, para `.claude/skills/via-deslocamento` do seu usuário. No Codex, abra o Codex dentro dela.
3. Confira, no Prompt de Comando, dentro da pasta: `sem_janela.bat testar`. No fim aparece `FUNCIONOU` ou `NÃO FUNCIONOU`, com o que mandar. Em Linux e macOS: `python3 sem_janela.py testar`.

O agente roda no Python do QGIS, sem abrir janela e sem servidor MCP. Se o QGIS não for achado, defina a variável `QGIS_PYTHON` com o caminho do `python-qgis.bat` (pasta `bin` do QGIS). O cliente precisa abrir imagens do disco, no mesmo computador.

**Com o QGIS aberto, por MCP** (opcional): instale o complemento **QGIS MCP** (de nkarasiak, testado o 0.16.4) e clique em Start Server; instale o `uv` (https://docs.astral.sh/uv/) e ligue o servidor ao cliente: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server` (no Codex, `codex mcp add qgis -- ...`). A ferramenta `execute_code` executa código no seu QGIS: use-a só com o servidor local.

## Usar

> Use o agente via-deslocamento sem janela, em 1:50.000. Imagem: C:\trabalho\mosaico.tif. Área: C:\trabalho\area.gpkg. Pasta de trabalho: C:\trabalho\folha1.

> Use o agente via-deslocamento em blocos, em 1:50.000, com a grade C:\trabalho\grade.gpkg (campo nome), só os blocos A01-1, A01-3, B02-1 e B02-3, 4 ao mesmo tempo. Junte no fim e abra o banco para eu ver.

> Use o agente via-deslocamento, **método completo**, em blocos, com o plano C:\trabalho\plano.

Pelo método padrão, os blocos também rodam direto no Prompt de Comando, com a conta do Claude ligada:

```
sem_janela.bat blocos criar --plano C:\trabalho\plano --grade C:\trabalho\grade.gpkg --campo nome --escala 50000 --simultaneos 4 --imagem C:\trabalho\mosaico.tif
padrao.bat classificar --plano C:\trabalho\plano
padrao.bat rodar --plano C:\trabalho\plano --teto 15
```

Blocos vizinhos, mesmo só pelo canto, nunca rodam ao mesmo tempo; se só restarem vizinhos, rodam menos. O máximo é 12, e uma sessão nova só abre se sobrar 1 GB de memória depois dela.

Para ver o banco: `sem_janela.bat ver --pasta <sessão>`. Abre no QGIS uma **cópia** só de leitura, com a imagem ao fundo e linhas finas, uma cor por tipo (`--estilo-dsg` usa a simbologia da EDGV); repetir o comando atualiza a cópia (F5 no QGIS), sem duplicar camadas. Antes da primeira gravação da sessão em cada banco, uma cópia dele vai para `copias/`, na pasta da sessão.

> Use o agente via-deslocamento como corretor: resolva as flags abertas do revisor.

Sem janela, o agente salva no banco. Com o QGIS aberto, as linhas ficam em edição, para você conferir e salvar. O `relatorio.md`, na pasta de trabalho, diz a imagem usada, de onde veio cada atributo, as fontes que discordam, o que saiu e por quê, e o antes e depois das rotinas do DSGTools.

## Regras usadas

- Modelagem: **EDGV Topo 2.0 v1.1.0**, a mais nova que esteve no repositório público `dsgoficial/modelagens` (de lá foi retirada em 16/12/2026; pode haver versão posterior), e **Topo 1.4.7**. O modelo é reconhecido pela camada de destino.
- ET-ADGV 3.0: ponta solta de no mínimo 10 mm (250 m), menos a que toca a moldura; um eixo por pista só a partir de 2 mm (50 m) entre elas; raio de topologia 0,04 mm (1 m).
- Regras de atributação de `dsgoficial/configuracoes_producao`.
- ET-ADGV 3.0, Tabela 1: duto, funicular e caminho aéreo de no mínimo 10 mm; travessia, passarela, pista de pouso e eclusa 0,8 mm.
- Topo 2.0: viaduto e túnel são atributos do trecho de via. Topo 1.4: também em `infra_elemento_viario_l`.
- Fica com outros agentes: ponte, bueiro, vau, túnel sob rio e passagem em nível (interseção com hidrografia); obra ferroviária (ferrovia).
- Escolhas nossas: dutos iguais a menos de 1 mm (25 m) viram uma linha, com a conta em `observacao`; corrigir desvio acima de 2 m; simplificação de 0,6 m; avenida com canal no meio fica com um eixo por pista.

## Resultado do teste

### Versão 0.3.0, sem geometria do OpenStreetMap

QGIS 4.2.3 em Linux, por MCP, Topo 2.0. A imagem foi o Google Satellite, só porque é teste.

| | Bairro em Campo Grande/MS | Cubatão/SP |
|---|---|---|
| Área | 0,88 km² | 1,47 km² |
| Tempo, do download ao banco gravado | 5 min 30 s | não medido (o código foi corrigido no meio) |
| Vias | 177 (15,4 km) | 37 (6,5 km), todas desenhadas sobre a imagem |
| Com nome oficial do IBGE | 176 | 28 |
| Demais transportes | nenhum | 4 trechos de duto (1,9 km), 2 funiculares, 2 passarelas |
| Erros nas regras de atributação | 0 | 0 |
| Rotinas finais do DSGTools, antes e depois | 0 e 0 | 9 vértices não compartilhados, 0 depois |
| Workflow do DSGTools | só pontas cortadas na moldura | nenhum apontamento |
| Via do IBGE sem explicação de por que ficou fora | 0 | 0 |

- Em Campo Grande, quase todo o traçado partiu das faces de quadra do IBGE. O agente refez cruzamentos e canteiros pela imagem.
- Em Cubatão as faces deram traçado ruim (morro, ocupação irregular), e o agente desenhou tudo. O primeiro traçado, feito em quadro largo, tinha trechos até 6 m fora e ruas de uma faixa marcadas com duas. A revisão em quadros de 130 m corrigiu os que foram vistos. O roteiro agora manda fazer essa revisão.
- As 9 vias sem nome em Cubatão são acessos da usina e caminhos que o IBGE não nomeia.
- O gasoduto aparece à superfície na imagem até a rodovia. Dali em diante é subterrâneo e segue o traçado da BC250, de 1:250.000. O tipo do oleoduto e dos funiculares veio do OpenStreetMap, como dado não oficial: o desenho é da imagem.
- As ruas sem saída com menos de 250 m saíram, pelo mínimo da ET-ADGV.

### Versões anteriores

Estes números são das versões 0.1.x e 0.2.0, que **aproveitavam a geometria do OpenStreetMap** como ponto de partida. A 0.3.0 não faz mais isso, e estas áreas não foram refeitas.

| | Centro de Campo Grande | Trevo BR-163 com BR-262 | Serra do Mar/SP |
|---|---|---|---|
| Área | 0,88 km² | 0,79 km² | 2,08 km² |
| Vias | 125 (12,7 km) | 93 (10,8 km) | 37 (12,6 km) |
| Obras | nenhuma | 1 viaduto | 7 túneis, 5 viadutos, 2 pontes |
| Erros nas regras de atributação | 0 | 0 | 0 |
| Workflow do DSGTools | 0 | 2, no viaduto (falso positivo) | só cruzamentos sobre túneis (falso positivo) |

Rodaram 16 das 18 etapas de identificação do workflow; as duas de ortografia exigem baixar o dicionário no menu do DSGTools.

### Versão 0.5.0, método rural

Mosaico de satélite de 4,8 m em Campo Grande/MS, 1:50.000, blocos de 16 km², QGIS 4.4.1 em Linux. Oito blocos do começo ao fim, com o Claude Sonnet marcando os pontos:

- os oito gravaram sem erro de validação e sem pendência nas rotinas do DSGTools, em cerca de 2 a 3 minutos cada;
- em seis deles havia uma extração anterior pelo mesmo método, que ainda aceitava trilhas. A versão nova confirma o que desenhou (91 a 99% a até 25 m) e cobre de 60 a 93% da anterior. A diferença é, em boa parte, trilha de pasto e beira de mata, que agora ficam de fora;
- as linhas de dois blocos vizinhos se emendaram na divisa.

No Windows (QGIS 4.2.3), a 0.5.1 fez outros quatro blocos rurais em 3 minutos, sem erro.

**Gasto**

| Bloco de cerca de 16 km², em 1:50.000, com o Claude Sonnet | Antes | Agora (0.6.0) |
|---|---|---|
| Rural, tokens | 1,7 a 2 milhões | 61 mil |
| Rural, custo | US$ 0,53 a 0,59 | US$ 0,25 |
| Urbana, tokens | cerca de 35 milhões | 265 mil |
| Urbana, custo | cerca de US$ 8 | cerca de US$ 1 |

Custo a preço de lista, com geometria e atributos, medido no Windows em Campo Grande/MS. Rural antes: versão 0.4.1, 140 blocos em dois lotes. Rural agora: 3 blocos, já com a consulta ao OpenStreetMap (sem ela, 56 mil tokens e US$ 0,23). Urbana antes: média de 17 quartos de bloco (cerca de 4 km², 9 milhões de tokens e US$ 2,04 cada) com a versão 0.3.0, vezes quatro. Urbana agora: média de 4 quartos (66 mil tokens e US$ 0,24 cada), vezes quatro, medida com o protótipo desta versão. Antes, quase tudo eram tokens lidos do cache, mais baratos.

## Novidades da 0.6.1

- **Linha menos tortuosa.** Os pontos do modelo são só guia, e cada curva da linha tem um custo.
- **Avenida com córrego no meio** ganha uma linha em cada pista. A rua liga só na pista do seu lado e atravessa só onde há ponte.
- **Quarto urbano com 20% ou mais de terra sem rua** passa também pelo método rural, só no que falta.
- **Grupo de vias isolado:** o programa propõe a ligação, e o modelo diz se ela existe na imagem. O que continuar solto sai no relatório.
- **Ficam de fora:** contorno de talhão que volta à mesma via sem chegar a casa, corredor entre currais de confinamento e a segunda linha da mesma via.
- **Rotatória com menos de 100 m** vira cruzamento simples. A maior fica como anel, sem os triângulos das entradas. O limite é escolha nossa: as normas não tratam disso.
- Pontas de blocos vizinhos se juntam até 0,6 mm na carta (era 0,4 mm). Falta momentânea de memória não conta mais como erro do bloco.

Teste: em Linux (QGIS 4.4.1), refazendo blocos reais de Campo Grande/MS com as respostas que o modelo já tinha dado. Em dois deles, as curvas por quilômetro caíram de 301 para 93 graus e de 190 para 62, com quase a mesma extensão. As perguntas novas não foram feitas ao modelo de verdade, o gasto não foi medido de novo, e esta versão ainda não rodou no Windows.

## Novidades da 0.6.0

- **Área urbana e mista com método próprio**, no lugar do desenho pelo modelo: `urbano_partida()`, `urbano_corrigir()` e `urbano_fechar()`, com duas perguntas. O jeito anterior continua, no método completo.
- `padrao.bat` substitui `rural.bat` e faz blocos rurais, mistos e urbanos. Bloco grande com cidade é dividido em quartos.
- Viaduto passa por cima sem nó com a via de baixo, também quando a malha do IBGE o parte em dois.
- Cortar de novo na moldura não troca mais o número das vias; ruas que entram pela borda sumiam na poda.
- Se o Windows prender o arquivo do banco ao criar, o programa tenta de novo.

Teste: quatro quartos de bloco em Campo Grande/MS, 1:50.000, mosaico de 4,8 m. No Windows (QGIS 4.2.3), com o protótipo: 4 a 5 minutos por quarto, sem defeito nas rotinas do DSGTools, e cerca de 1,5 km de traçado errado em 124 km nos três últimos. Depois das correções, em Linux (QGIS 4.4.1), os quatro gravaram sem erro de validação e cobrem de 91 a 99% da extração anterior a até 15 m; a anterior partiu das mesmas ruas do IBGE, então isso não é prova independente. Esta versão ainda não rodou no Windows, nem a área urbana em 1:25.000. Ponto fraco: avenida em curva e pistas separadas podem ficar uns 25 m fora.

## Novidades da 0.5.3

- **Área rural com consulta ao OpenStreetMap.** Na segunda olhada, o modelo recebe os lugares onde o OpenStreetMap tem via e a rede não (só o ponto, a extensão e a classe), e nos atributos a classe e a superfície que ele dá, para desempatar dúvida. A linha dele não entra na rede nem nas figuras. Sem resposta do servidor, o trabalho segue sem a consulta.
- Bloco rural cujo banco não pôde ser criado volta para a fila, e repetir `rural.bat rodar` refaz os que falharam.

## Novidades da 0.5.2

- Área rural: faixa clara na mata, na beira dela ou entre talhões entra quando liga duas vias ou leva a uma sede. A 0.5.1 deixava muitas de fora: em três blocos refeitos, um passou de 20,7 para 30,0 km e outro de 5,9 para 9,8 km. Trilha de lavoura e de pasto continua fora.

## Novidades da 0.5.1

- `rural.bat` no Windows: `classificar` parava com "No module named 'processing'", e `rodar` não acharia o comando `claude`, porque o Python do QGIS troca o PATH.

## Novidades da 0.5.0

- **Método por área**, descrito em "Dois métodos": `escolher_metodo()`, `rural_marcar()`, `rural_tracar()`, `rural_atributos()`; `rural.bat` para os blocos.
- Trilha de lavoura e de pasto fora.
- Rodovia asfaltada que a BC250 não tem vira dúvida para o revisor, em vez de ficar sem sigla em silêncio.
- Via com nome de rua que veio como estrada passa a arruamento.
- Linha em cima de ferrovia da BC250 é apontada.
- Mais acentos repostos nos nomes, e "Rodovia Br 163" vira "Rodovia BR-163".

## Novidades da 0.4.2

- **Inspeção com traço simples.** `ver` mostra linhas finas, uma cor por tipo. A simbologia da EDGV só entra com `--estilo-dsg`.
- **Até 12 blocos ao mesmo tempo** (padrão 4), sempre com a conferência da memória livre e nunca vizinhos. `blocos criar --imagem` guarda a imagem no plano, e `--insumo banco.gpkg` recorta para cada bloco as camadas de outras subfases.
- **Junção.** Avisa quando a mesma rodovia ou rua muda de revestimento, faixas, pistas ou jurisdição de um bloco para outro. Une também áreas iguais cortadas na divisa.
- **Divisa.** Com vizinho pronto, `casar_divisa()` passa a ser exigido antes de gravar; as pontas sem par vão para o revisor.
- Concessionária que nenhuma fonte informou não impede mais a gravação: vai para o revisor.
- Pista de pouso saiu do roteiro: é da planimetria.

## Novidades da 0.4.1

Primeiro teste em blocos no Windows (QGIS 4.2.3, dois blocos de 16 km² em 1:50.000): cada bloco levou cerca de 10 minutos e 465 MB. Ele mostrou o que esta versão corrige:

- **IBGE fora do ar.** Se o servidor da BC250 falha, a mesma base vem do arquivo do IBGE no geoftp. Se os dois falham, o agente para, diz o erro e não desenha nem grava só pela imagem. O operador pode mandar seguir (`seguir_sem_fontes`).
- **Cópia de inspeção.** Sai no sistema de coordenadas da imagem e já com ela ao fundo. Antes saía sem sistema, e a imagem aparecia longe das vias. `ver --camada <imagem>` escolhe outra.
- **Rede picotada.** Ponta que para pouco antes de outra via (até 3 mm na carta) tem de ser decidida antes de gravar: `prolongar()` ou `ponta_certa()`. `podar()` não a corta mais.
- **Estrada que faltou.** `varrer()` mostra a área inteira uma vez, com pontos onde o IBGE ou o OpenStreetMap têm via e a rede não. Do OpenStreetMap vai só o ponto para olhar, nunca a linha. `gravar()` exige a varredura e todas as janelas abertas.
- `definir()` aceita também o caminho do arquivo.

Teste da 0.4.1: dados simulados e download real do IBGE pelos dois caminhos, em Linux (QGIS 4.4.1). A extração em área real com esta versão ainda não foi feita.

## Novidades da 0.4.0

- **Executor só executa.** Completude, posição e atributos são conferidos pelo revisor. `gravar()` só para por erro de validação; o que ninguém conferiu volta em `para_o_revisor` e vai para o relatório. `duvida()` deixa a pergunta escrita na feição.
- Roda no Python do QGIS, sem janela e sem MCP; blocos em paralelo; comando para inspecionar o banco.
- 1:50.000 como opção oficial. Janelas de 24 mm na carta (600 m ou 1,2 km), no lugar de 300 m fixos.
- Ligação curta sem nome que forma triângulo ilegível na escala é retirada (escolha nossa: até 3 mm de lado e 2 mm² de área).
- O revestimento da BC250 não vale mais como conferido: decide a imagem. A completude da BC250 não aparece mais repetida. O relatório diz se o DNIT foi consultado.
- Linha desenhada além da moldura é sempre cortada ao gravar.
- Roteiro com menos da metade do tamanho.

Teste da 0.4.0: só com dados simulados, em Linux (QGIS 4.4.1). `testes/teste_blocos.py` roda nove blocos em paralelo, junta e confere que nenhum vizinho rodou junto e que as linhas se emendaram na divisa. Nenhuma área real foi refeita.

## Novidades da 0.3.0

- Imagem do projeto obrigatória; Google Satellite só em modo de teste.
- Ordem das fontes aplicada em cada atributo, com quadro "Fontes que discordam" no relatório.
- OpenStreetMap só para consulta: `consultar_osm()` e `consultar_transportes()` no lugar das funções que baixavam a rede dele.
- `baixar_ibge()`, `ruas_das_faces()`, `atributos_da_fonte()` e `usar_referencia()`.
- `desenhar()`: várias vias de uma vez sobre a imagem.
- Conferência final com o DSGTools dentro de `gravar()`.
- Completude por fonte, com `dispensar(ids, motivo)`; avisa se a camada de uma fonte foi fechada.
- `podar()` tira uma ponta por vez em cada cruzamento, para não perder a rua que, emendada, passa do mínimo.

## Novidades da 0.2.0

- Viadutos, passagens e túneis rodoviários; dutos e demais transportes da EDGV Topo.
- `centrar_na_mata()` para rodovia em mata ou serra; `remendar()` para corrigir só um pedaço da linha.
- Ponta curta mantida por decisão do agente não volta como erro.
- Nome de túnel ou viaduto não ocupa mais o nome da rodovia. Inicial no meio do nome ("Rua José A Lima") fica maiúscula.

## Novidades da 0.1.2

- Via dividida não repete mais o identificador (`id`) no banco.
- "Rua A", "Rua E" e "Rua O" mantêm a letra maiúscula.
- O roteiro manda dividir a via também onde o asfalto vira terra.

## Novidades da 0.1.1

- `completude()`: compara cada via do OpenStreetMap com o resultado e diz o que ficou de fora e por quê; o roteiro manda procurar na imagem o que a fonte não tem.
- `tabela_atributos()` e novo quadro no relatório: preenchidas, vazias, valores e origem de cada atributo.
- A tabela do banco de teste mostra os nomes dos domínios em qualquer QGIS.
- Viaduto (302) separado de ponte (203); aviso de via principal sem nome.
- Imagens montadas sem quadros em branco quando a rede falha.

## Limites

- Método rural: testado só em 1:50.000, com um mosaico, em uma região. Não procura ponte, viaduto, túnel nem os demais transportes, e o relatório avisa. Asfalto entre árvores é onde ele mais falha. Em bairro denso o traçado sai ruim, por isso a área mista fica com o modelo.

- Duto enterrado depende de fonte oficial, carta ou operador. Os dados da ANP e da ANAC precisam ser baixados e abertos no QGIS; `usar_fonte` só foi testada com camadas simuladas.
- Carta antiga e DNIT ainda não foram usados como fonte em área real: a ordem de prioridade foi conferida com dados simulados.
- As Faces de Logradouros do IBGE cobrem bem cidade; em área rural e rodovia quase tudo é desenhado pela imagem. Rua nova pode não ter nome nelas.
- Balsa, hidrovia, pista de pouso, calçadão e viaduto sobre outra via só foram testados com dados simulados.
- O traçado dentro do túnel vem de fonte oficial ou é estimado entre os emboques. A diferença entre viaduto sobre vale seco e ponte sobre córrego coberto pela mata pede conferência com a hidrografia.
- Falta testar com Codex e com ortoimagem da DSG. Testado só com Claude.
- Sem janela, a área "tela" não existe: use uma camada ou as coordenadas.
- A posição final é tão boa quanto a imagem usada.
- O ajuste automático ajuda em rua reta e pode piorar alça e curva; por isso o agente confere e redesenha.
- O servidor do DNIT pode não responder; há caminho por arquivo.
- Em cruzamento coberto por árvore, o número de faixas vem do trecho visível mais próximo.
- As faces do IBGE vêm em maiúsculas e sem acento. O pacote repõe os acentos mais comuns; nome próprio raro pode ficar sem.

## Licenças e créditos

- Este código: GPL 3 (`LICENSE`).
- Modelagem EDGV Topo: `dsgoficial/modelagens`, Apache 2.0. Regras de atributação: `dsgoficial/configuracoes_producao`, MIT, 1º Centro de Geoinformação. Os trechos usados foram convertidos para `via_dsg/dados/modelo_via.json`.
- IBGE: Faces de Logradouros 2022 e BC250 2025, dados públicos; cite a fonte. Não são distribuídos aqui.
- OpenStreetMap: © contribuidores do OpenStreetMap, ODbL. Só para consulta: nenhuma geometria é copiada. Atributo tirado de lá sai marcado como não oficial; quem o mantiver precisa creditar.
- DNIT: Sistema Nacional de Viação, dado público.
- Google Satellite: os termos do Google restringem digitalizar a partir das imagens. Serve só para teste e exemplo; na produção, use a imagem do projeto.
