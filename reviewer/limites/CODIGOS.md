# Códigos das flags

Vão no campo `observacao`, com a feição.

| Código | Erro |
|---|---|
| G01 a G04 | sem geometria; `id` repetido; polígono inválido; passa da moldura |
| D01 | ponta solta: a face não fecha |
| D02 | feição que leva o limite sem a marca |
| D03, D04, D05 | delimitador repetido; especial em cima do legal; delimitador em cima de feição que devia estar marcada |
| D06 | linha que não separa nada |
| D07 | nível errado, ou que muda no meio do caminho |
| D08 | dúvida: o especial muda de lado numa feição marcada só com o legal |
| T01, T02, T03 | face sem centroide; centroides diferentes; repetidos |
| T04 | dúvida: pedaço minúsculo, provável fresta |
| T05 | centroide em cima da linha |
| T06, T07 | geocódigo de outra UF; mesmo território com dois tipos |
| P01 a P04 | falta polígono; polígono sem centroide; contorno diferente das linhas; atributo diferente do centroide |
| L01 a L04 | `llp_limite_legal_l`: falta; sobra; tipo errado; `sobreposto` errado |
| S01, S02 | dúvida: feições dentro da área sem dados; país vizinho sem área sem dados |
| A01, A02, A03 | vazio, 9999 ou fora do domínio; contra a regra oficial; incomum |
| A04, A05 | geocódigo, sigla e UF que não combinam; nome e tipo que não combinam |
| K01, K02 | ponto de controle: coordenada escrita não bate com o ponto; ponto repetido |
| F01, F02 | a fonte tem o território e o banco não; o contrário |
| F03, F04, F05 | nome, tipo e geocódigo diferentes da fonte |
| F06 | limite longe da linha da fonte |
| F07 | população vazia ou diferente do Censo 2022 |
| V01 | visto por você |
| Q01 | dúvida que o executor deixou em `observacao` |
