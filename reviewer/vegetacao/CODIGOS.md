# Códigos das flags

Vão no campo `observacao`, com a feição.

| Código | Erro |
|---|---|
| G01 a G06 | multiparte; vértice duplicado; laço; bico ou ziguezague; id repetido; sem geometria |
| D01, D02 | delimitador que não chega à linha vizinha; que passa do encontro |
| D03, D04 | não separa nada (mesmo tipo dos dois lados); corre ao lado de uma linha que já fecha o polígono |
| D05, D07 | encosta ou cruza sem vértice; dois delimitadores sobrepostos |
| D08 | via, ferrovia ou rio que quase toca a linha vizinha: o defeito é da subfase dela |
| C01 | polígono sem centroide |
| C02 | mais de um centroide no mesmo polígono, de tipos diferentes ou iguais |
| C03, C04 | centroide em cima da linha; em água, área edificada ou área sem dados |
| P01, P02 | polígonos sobrepostos; tipo do polígono diferente do tipo do centroide |
| P03, P04 | polígono que não segue as linhas; centroide sem polígono |
| P05 | polígono fechado pela curva de nível: falta o delimitador |
| M01, M02 | mancha menor que 15.625 m²; faixa com menos de 25 m, a conferir |
| A01, A02 | vazio, 9999 ou fora do domínio; contra a regra oficial |
| A03, A04 | sujeito_inundacao Sim, a conferir a fonte; tipo que não é do bioma informado |
| I01, I02, I03 | a imagem mostra outra coisa; delimitador fora do lugar; aspecto diferente dos outros polígonos do tipo |
| T01 | brejo ou pântano sem TSI por cima, inteiro ou em parte |
| T02 | TSI por cima de massa d'água permanente |
| T03, T05 | TSI sobreposto ou repetido; dois encostados que deviam ser um |
| T04, T06 | TSI menor que 15.625 m²; contorno inválido |
| T07 | `visivel` vazio, 9999 ou fora do domínio; Não (2), a conferir |
| T08 | `sujeito_inundacao` da vegetação e TSI não combinam |
| T09, T10 | TSI fora de brejo sem fonte; com fonte, mas longe de qualquer água: a conferir |
| T11 | TSI com fonte não oficial (OpenStreetMap e afins): a geometria não pode ser copiada |
| V01 | visto por você |
| Q01 | dúvida que o executor deixou em `observacao` |
