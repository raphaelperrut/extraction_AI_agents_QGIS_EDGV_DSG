# Agente revisor de Via de Deslocamento

Versão 0.6.0, 02/01/2027. Em teste.

Agente de IA que revisa a subfase **Via de Deslocamento** na EDGV 3.0 Topo, para 1:25.000 ou 1:50.000, sem abrir o QGIS ou com ele aberto: vias, viadutos, túneis, aquedutos, oleodutos, gasodutos, teleféricos, passarelas, calçadões, travessias, hidrovias e pistas de pouso. Ele **não corrige nada**: cria flags em `aux_revisao_p`, `aux_revisao_l` e `aux_revisao_a`, com a descrição do erro, para o corretor resolver. Confere a geometria, a rede, os atributos e a posição sobre a imagem. Não usa aprendizado de máquina: um modelo que enxerga imagens (Claude, Codex ou outro) decide, e o código em Python do QGIS mede e desenha.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md`, `CODIGOS.md` | roteiro do agente e lista dos códigos |
| `padrao.py`, `padrao.bat` | método padrão, do banco às flags, com duas perguntas curtas ao modelo |
| `sem_janela.py`, `sem_janela.bat` | rodam o agente no Python do QGIS, sem janela, e abrem o banco pronto para inspeção |
| `estilos/` | simbologia da EDGV Topo para a cópia de inspeção |
| `AGENTS.md` | entrada para o Codex e outros |
| `via_rev/` | ferramentas (Python do QGIS, sem instalar nada) |
| `via_rev/dados/` | atributos, domínios, regras oficiais e parâmetros |
| `testes/teste_sintetico.py`, `testes/teste_do_que_vem_do_executor.py` | testes sem internet |
| `testes/teste_padrao.py` | método padrão com um modelo de mentira, sem internet e sem gasto |
| `testes/teste_tracado.py` | linha tortuosa, grupo isolado, contorno, rotatória, linha repetida e avenida com córrego, sem internet |
| `testes/erros_de_teste.py` | insere 37 tipos de erro nas vias de uma cópia de um banco e confere as flags com o gabarito |
| `testes/erros_de_transportes.py` | insere outros 20 tipos, em viadutos, dutos e demais transportes |

## Instalar

1. QGIS 4 com o complemento **DSGTools** (Complementos > Gerenciar e instalar complementos).
2. Copie esta pasta. No Claude Code, para `.claude/skills/revisor-via-deslocamento` do seu usuário. No Codex, abra o Codex dentro dela.
3. Confira, no Prompt de Comando, dentro da pasta: `sem_janela.bat testar`. No fim aparece `FUNCIONOU` ou `NÃO FUNCIONOU`, com o que mandar. Em Linux e macOS: `python3 sem_janela.py testar`.

O agente roda no Python do QGIS, sem abrir janela e sem servidor MCP. Se o QGIS não for achado, defina a variável `QGIS_PYTHON` com o caminho do `python-qgis.bat` (pasta `bin` do QGIS). O cliente precisa abrir imagens do disco, no mesmo computador.

**Com o QGIS aberto, por MCP** (opcional): instale o complemento **QGIS MCP** (de nkarasiak, testado o 0.16.4) e clique em Start Server; instale o `uv` (https://docs.astral.sh/uv/) e ligue o servidor ao cliente: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server` (no Codex, `codex mcp add qgis -- ...`). A ferramenta `execute_code` executa código no seu QGIS: use-a só com o servidor local.

## Dois métodos

| | Padrão | Completo |
|---|---|---|
| Como é | o programa aplica as regras, compara com o IBGE, mede e monta as figuras; o modelo responde a duas perguntas | o modelo olha cada janela, cada caso e cada atributo |
| Quando usar | sempre, rural ou urbano | quando você pedir; para procurar dutos, teleféricos e outros transportes que faltam |
| Gasto por quarto urbano (cerca de 4 km²) | 46 mil tokens, US$ 0,20 | 2,7 milhões de tokens, US$ 1,08 |
| Gasto por quarto rural | 31 mil tokens, US$ 0,12 | 680 mil tokens, US$ 0,40 |

Medido no Windows, em Campo Grande/MS, 1:50.000, com o Claude Sonnet, a preço de lista, na versão 0.5.0. A 0.6.0 mostra alguns casos a mais ao modelo; o gasto dela não foi medido.

O método padrão usa o comando `claude`, com a conta já ligada. Para um banco:

```
padrao.bat rodar --banco C:\trabalho\folha1.gpkg --imagem C:\trabalho\mosaico.tif --area C:\trabalho\area.gpkg --saida C:\trabalho\folha1_revisao --fonte C:\trabalho\ibge_faces.gpkg --escala 50000
```

Para todos os blocos prontos do agente executor, quatro ao mesmo tempo:

```
padrao.bat rodar --plano C:\trabalho\plano
padrao.bat resumo --plano C:\trabalho\plano
```

O comando grava só as flags, no próprio banco. O gasto total para em US$ 15 (`--teto` muda). Sem o comando `claude`, o agente faz as mesmas etapas pelo `SKILL.md`. Sem as ruas do IBGE o método roda, mas acha menos ruas que faltam e menos linhas fora da via.

## Usar

> Use o agente revisor-via-deslocamento sem janela, em 1:50.000. Banco: C:\trabalho\folha1.gpkg. Imagem: C:\trabalho\mosaico.tif. Área: C:\trabalho\area.gpkg. Pasta de trabalho: C:\trabalho\folha1_revisao.

Para ver as flags sobre o banco: `sem_janela.bat ver --pasta <sessão>` abre no QGIS uma cópia só de leitura; repetir atualiza.

Sem janela, o agente salva as flags. Com o QGIS aberto, elas ficam em edição, para você conferir e salvar. O `relatorio_revisao.md` lista as flags, o que foi descartado e por quê. Depois, o agente executor pode agir como corretor: ele lê essas flags e as fecha uma a uma.

## Imagem e fontes

- **Imagem:** use a imagem que está no projeto do QGIS, arquivo local ou WMS. O Google Satellite serve só para teste e exemplo, nunca para produção. O agente recusa a camada do Google, a não ser que o operador peça um teste, e o relatório registra isso.
- **Geometria:** é sempre a da imagem em uso. Linha diferente da de uma fonte não é erro; linha fora da via na imagem é.
- **Atributos**, em ordem de prioridade: 1) dados oficiais (DNIT, IBGE, ANA, ANP e outros órgãos); 2) cartas antigas do Exército, que o operador fornece; 3) dados não oficiais, como o OpenStreetMap. Quando duas fontes discordam, fica a mais forte, e a flag diz qual foi.
- **OpenStreetMap:** só para consulta, no fim da revisão, para tirar dúvida, com o motivo no relatório. Nenhuma geometria dele é copiada, nem ajustada: ele só marca um retângulo onde olhar, e o agente desenha a feição sobre a imagem. Diferença com ele só vira flag depois de conferida.

## Como a flag é preenchida

| Campo | Conteúdo |
|---|---|
| `descricao` | o que está errado |
| `corrigido` | 2 (Não) |
| `subfase_id` | o que o operador informar; senão, vazio |
| `observacao` | `via_rev [pasta] código via fid`; fora das vias, letra e fid (`D3` é o duto 3) |

Regravar troca só as flags do agente ainda abertas. Flag de outra pessoa, corrigida ou com justificativa não é tocada. Uma impressão digital das camadas revisadas, antes e depois, prova que nada mudou nelas.

## Regras usadas

- Modelagem EDGV Topo 2.0 v1.1.0 e Topo 1.4.7, reconhecida pela camada.
- ET-ADGV 3.0: via sem saída de no mínimo 10 mm (250 m); um eixo por pista só a partir de 2 mm (50 m) entre elas; raio de topologia de 0,04 mm (1 m); duto, caminho aéreo e funicular de no mínimo 10 mm (250 m); travessia, passarela e pista de pouso de 0,8 mm (20 m); viaduto e túnel ficam mesmo quando menores.
- Na Topo 2.0, viaduto e túnel são atributo do trecho de via; na 1.4, também feição em `infra_elemento_viario_l`. Ponte, vau, bueiro e passagem em nível são de outro agente, e obra de ferrovia também.
- Regras de atributação de `dsgoficial/configuracoes_producao` e ângulo mínimo de 10° do workflow do DSGTools.
- Escolhas nossas, em `via_rev/dados/parametros.json`: linha a mais de 5 m do eixo ganha flag; ponta a menos de 10 m de outra via é falta de ligação; ziguezague é virada alternada acima de 20°; linha tortuosa tem três ou mais viradas alternadas em 600 m; rotatória com menos de 100 m é cruzamento simples.

## Novidades da 0.6.0

Aponta seis problemas que antes passavam. O programa acha o lugar e o modelo decide pela imagem:

- linha tortuosa (G08);
- grupo de vias sem ligação com a rede, de qualquer extensão a partir do mínimo (R12);
- contorno de talhão ou de mata, que volta à mesma via sem chegar a casa (R13);
- rotatória pequena desenhada como anel (R14);
- duas linhas quase juntas para a mesma via (R15);
- avenida com córrego no meio e uma linha só (R16).

O modelo também passa a procurar acesso que para antes da casa, corredor entre currais de confinamento e rua que atravessa córrego sem ponte.

Teste: em Linux (QGIS 4.4.1), só a parte do programa, sobre as vias de 384 células de Campo Grande/MS, antes e depois de uma correção feita à mão.

| | Antes da correção | Depois |
|---|---|---|
| Grupos isolados | 206 | 35 |
| Linhas quase juntas | 65 | 33 |
| Avenida com faixa escura no meio | 72 | 68 |
| Linhas tortuosas | 131 | 90 |
| Contornos | 98 | 114 |

Os trechos das quatro avenidas com córrego que estavam errados aparecem antes, e quase todos somem depois. Dos outros, a maioria tem canteiro arborizado ou sombra, não córrego: por isso a decisão é do modelo. As linhas tortuosas são o ponto fraco: o programa apontou 38 das 185 que foram endireitadas, e o resto depende de o modelo ver nas janelas. As perguntas novas ainda não foram feitas ao modelo de verdade.

## Novidades da 0.5.0

- Método padrão novo, com duas perguntas curtas por área. O de antes continua, como método completo.
- As ruas do IBGE têm os dois lados da quadra: o programa usa isso para achar linha fora da rua e rua que falta, sem gastar tokens.
- Aponta revestimento e número de faixas que destoam do resto da mesma rua.
- `ver` abre o banco com linha simples; `--estilo-dsg` mostra a simbologia. Até 12 sessões ao mesmo tempo.
- Corrigida a falha que às vezes impedia abrir duas sessões no mesmo instante.

## Novidades da 0.4.1

- A cópia de inspeção (`ver`) sai no sistema de coordenadas da imagem e já com ela ao fundo. O resto não mudou.

## Novidades da 0.4.0

- Toda a conferência é do revisor: completude, posição, atributos e as dúvidas que o executor deixou em `observacao` (código D01), que entram na triagem.
- Roda no Python do QGIS, sem janela e sem MCP. 1:50.000 como opção oficial.
- Janelas de 24 mm na carta (600 m ou 1,2 km), no lugar de 300 m fixos. `ver_atributos()` mostra uma vez os trechos iguais da mesma via.
- R11: ligação curta que forma triângulo ilegível na escala.
- `medir()` trata a rua de terra pelo contraste com a margem, não pela falta de cor. Conferido só com dados simulados.
- Roteiro com metade do tamanho; os códigos foram para `CODIGOS.md`.

A 0.4.0 foi testada só com dados simulados, em Linux (QGIS 4.4.1). Os resultados abaixo são das versões anteriores. No Windows, só o comando `testar`.

## Resultado do teste

### Versão 0.5.0: método padrão

Oito quartos de bloco de Campo Grande/MS em 1:50.000, com vias do executor 0.6.0 e erros inseridos em lugares sorteados. Rodado no Windows, com o mosaico do operador e o Claude Sonnet.

| | 4 quartos urbanos | 4 quartos rurais |
|---|---|---|
| Erros inseridos | 275 | 33 |
| Achados, método padrão | 267 | 33 |
| Achados, versão 0.4.1 | não rodada nestes quatro | 33 |
| Camada de vias alterada | não | não |

- Em dois dos quartos urbanos, a 0.4.1 foi rodada à parte, em Linux: achou 128 de 131 erros. O método padrão achou 128 de 131 nos mesmos dois.
- Não achou, nos urbanos: três números de faixas errados, duas ruas curtas que faltavam, duas vias inventadas e uma pista dupla.
- Além dos erros inseridos, fez 100 flags: 36 eram erros reais do banco, 22 diferenças de nome ou atributo com o IBGE, 22 efeito dos erros inseridos e 20 não deu para confirmar na imagem.
- O teste foi feito com o protótipo. Depois dele, o programa passou a juntar flags repetidas da mesma rua; com as mesmas respostas do modelo, os acertos não mudaram.

### Versão 0.3.0: imagem, ordem das fontes e OpenStreetMap só como consulta

Mesmas áreas da 0.2.0, com erros novos em lugares sorteados. O agente revisou sem abrir o gabarito: primeiro só pelas regras e pela imagem, e no fim uma consulta ao OpenStreetMap.

| | Cubatão (1,47 km²) | Serra do Mar (2,08 km²) | Total (3,55 km²) |
|---|---|---|---|
| Vias | 85 | 38 | 123 |
| Outras feições de transporte | 14 | 3 | 17 |
| Erros inseridos | 44 | 26 | 70 |
| Achados | 41 | 26 | 67 |
| Erros de obra, duto e demais transportes, achados | 12 de 13 | 6 de 6 | 18 de 19 |
| Flags criadas | 50 | 28 | 78 |
| Flags fora do gabarito | 8 | 2 | 10 |
| Camada de vias alterada | não | não | não |

- Tempo: 3 min 33 s para as duas áreas, 3,55 km², da abertura do banco às flags salvas.
- Não achou, em Cubatão: um duto enterrado de 425 m que faltava ao lado de outro; uma rua pavimentada anotada como terra; e uma ponta que passa 6,4 m do cruzamento. Nesta última há flag no lugar certo, mas com a causa errada ("ponta sem ligação"), e por isso não conta.
- O OpenStreetMap decidiu um dos 67 acertos: levou o agente a olhar de novo uma estrada anotada como terra, e a imagem mostrou pavimento.
- Das 10 flags a mais, três são consequência de erros inseridos (a ponta citada acima e dois ângulos da passarela deslocada). Três são alarmes falsos: ziguezague em trilhas de mata, que o agente devia ter descartado. Quatro são dúvidas dos dados de origem: dois trechos de pista dupla com eixos a menos de 50 m, uma rua sem nome e uma passagem que talvez falte.
- O teste usou o Google Satellite, em modo de teste. O agente revisou sem dado oficial e sem carta antiga.
- Os bancos revisados são do executor 0.2.0, que ainda aproveitava a geometria do OpenStreetMap. As áreas eram conhecidas do teste anterior; o lugar dos erros, não.

**Dado oficial real, em separado.** As faces de logradouros do Censo 2022 (IBGE) foram comparadas com as 85 vias de Cubatão, no banco sem erros inseridos, em 0,3 s. O agente trouxe para conferir 19 diferenças de nome (12 em ruas sem nome no banco) e 6 lugares onde talvez falte via. O IBGE não cobre 22 das vias, e isso não é apontado como erro. Essas diferenças não foram conferidas na imagem nem em campo. O teste levou a três ajustes: "Rua 2" e "Rua Dois" passaram a valer como o mesmo nome, as duas faces de uma rua contam uma vez, e a fonte que cobre só parte da malha não serve para dizer que uma via não existe. Com o OpenStreetMap, as respostas nos bancos do teste ficaram iguais às de antes dos ajustes. DNIT e carta antiga do Exército só foram testados com dados simulados, em `testes/teste_sintetico.py`.


### Versão 0.2.0: vias, viadutos, túneis, dutos e demais transportes

Números das versões 0.2.0 e 0.1.0, não refeitos. Elas comparavam a área inteira com o OpenStreetMap, e a flag de via ou duto que falta trazia a linha dele. A 0.3.0 não faz mais isso.

Bancos do agente executor 0.2.0 em Cubatão/SP e na Serra do Mar/SP, com erros inseridos em lugares sorteados. O agente revisou sem abrir o gabarito.

| | Cubatão (1,47 km²) | Serra do Mar (2,08 km²) | Total (3,55 km²) |
|---|---|---|---|
| Vias | 87 | 38 | 125 |
| Outras feições de transporte | 14 | 3 | 17 |
| Erros inseridos | 43 | 25 | 68 |
| Achados | 42 | 24 | 66 |
| Erros de obra, duto e demais transportes, achados | 13 de 13 | 6 de 6 | 19 de 19 |
| Flags criadas | 49 | 30 | 79 |
| Flags fora do gabarito | 6 | 6 | 12 |
| Camada de vias alterada | não | não | não |

- Tempo: 7 min 24 s para as duas áreas, 3,55 km², da abertura do banco às flags salvas.
- Não achou: uma rua de asfalto anotada como terra (Cubatão) e uma via de 118 m que faltava na Serra. Nas duas pontas dessa via o agente apontou "via dividida sem motivo", sem perceber que faltava a via; o roteiro passou a avisar disso.
- Das 12 flags a mais, três são consequência de erros inseridos. Nove estão nos dados de origem: três pistas duplas com dois eixos a menos de 50 m, duas dúvidas sobre a sigla BR-050, uma rua sem nome, uma linha até 10 m fora da via, um revestimento duvidoso e uma passagem de 134 m que talvez falte.
- Obras e transportes tiveram tipos de erro próprios, 20 no total: viaduto onde não há, viaduto apagado, túnel no lugar de viaduto, passarela não extraída, vão no duto, duto repetido, duto abaixo do mínimo, tipo errado e outros.
- Ajustes feitos com os mesmos bancos: nomes como "José A Barbosa" e siglas de duto, antes de inserir os erros; dutos paralelos e linhas repetidas, durante a revisão e antes de abrir o gabarito. Depois do gabarito mudaram só o aviso do roteiro e o conferidor, que ficou mais rigoroso; o total de achados não mudou.

### Versão 0.1.0: vias urbanas e trevo

Vias extraídas pelo agente executor em Campo Grande/MS, com erros inseridos em lugares sorteados. O agente revisou sem abrir o gabarito.

| | Bairro (0,88 km²) | Trevo da BR-163 com a BR-262 (0,79 km²) |
|---|---|---|
| Vias | 185 | 93 |
| Erros inseridos | 35 | 36 |
| Achados | 35 | 35 |
| Flags criadas | 37 | 43 |
| Flags fora do gabarito | 1 | 7 |
| Camada de vias alterada | não | não |

- Não achou: uma faixa de conversão de 76 m, paralela a outra via, que faltava no trevo.
- Das oito flags a mais, uma era consequência de outro erro e deixou de aparecer nesta versão. As outras sete estão nos dados de origem: dois ids repetidos, um revestimento que muda no meio da via e quatro dúvidas de nome ou sigla.
- No bairro, a conferência automática marcou 34: a flag da linha deslocada estava na via certa, a 43 m do ponto do gabarito, além da tolerância de 25 m.
- Depois do teste foram ajustados três pontos (nome com letra, como "Rua A"; via curta em cruzamento não dividido; a flag repetida acima) e as provas foram refeitas em cinco bancos.
- Nos bancos sem erros inseridos, as regras acusaram só os dois ids repetidos, que são erro de verdade.

**Leia o número com cuidado.** Quem escreveu o detector também escreveu a lista de erros; o sorteio esconde o lugar, não o tipo. Erros de um operador real podem ser outros.

## Limites

- O método padrão foi testado só em Campo Grande/MS, em 1:50.000, com o Claude Sonnet. Falta testar em 1:25.000, com imagem de alta resolução, com o Codex e com a carta antiga do Exército.
- Ele não procura duto, teleférico nem outro transporte que falte. Use o método completo.
- As ferramentas rodaram no QGIS 4.2.3 em Linux, com um processo novo a cada chamada, como faz o MCP. Ainda não testado pelo complemento MCP, no Windows, com Codex, com ortoimagem da DSG, nem em área rural de lavoura. Testado só com Claude.
- Pista de pouso, hidrovia, balsa em uso, calçadão, oleoduto e a EDGV Topo 1.4 foram conferidos só com dados simulados.
- Duto enterrado não aparece na imagem: sem fonte, o agente não tem como dizer que falta.
- Trecho dentro de túnel também não se confere na imagem; o agente compara com a fonte e olha as bocas.
- Regra acha erro de rede e de preenchimento. Linha fora da via, faixas e revestimento errados dependem de a IA olhar com atenção.
- `medir()` acusa muita coisa certa; por isso nada dela vira flag sem conferência.
- As fontes também podem estar erradas ou velhas, sobretudo o OpenStreetMap. O agente aponta a diferença; não diz quem tem razão.

## Licenças e créditos

- Este código: GPL 3 (`LICENSE`).
- Modelagem EDGV Topo: `dsgoficial/modelagens`, Apache 2.0. Regras de atributação: `dsgoficial/configuracoes_producao`, MIT, 1º Centro de Geoinformação. Convertidas para `via_rev/dados/modelo_via.json`.
- OpenStreetMap: © contribuidores do OpenStreetMap, ODbL. Só consulta; nenhuma geometria é copiada.
- Google Satellite: só em teste e nas figuras de exemplo. Na produção, use a imagem local ou o WMS carregado no projeto.
