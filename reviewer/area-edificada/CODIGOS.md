# Códigos das flags

Vão no campo `observacao`, com a feição.

| Código | Erro |
|---|---|
| G01 a G06 | multiparte; vértice duplicado; laço; bico ou ziguezague; id repetido; sem geometria |
| D01, D02 | delimitador que não chega à linha vizinha; que passa do encontro |
| D03, D04 | não separa nada; corre ao lado de uma linha que já fecha o polígono |
| D08 | delimitador em cima de curva de nível, a conferir na imagem |
| D05, D07 | encosta ou cruza sem vértice; dois delimitadores sobrepostos |
| C01 | furo menor que o mínimo: quadra fora do polígono, ou sem centroide, dentro da mancha |
| C02, C03, C04 | dois centroides no mesmo polígono; centroide em cima da linha ou fora da área; em água ou área sem dados |
| C05 | área unida sem centroide |
| C06, C07 | vazio grande a conferir; pedaço pequeno de fora na beira de um vazio grande, a conferir |
| C08 | passagem fina, com menos de 50 m, ligando duas áreas edificadas |
| P01, P02 | polígonos um sobre o outro; vizinhos com os mesmos atributos, por unir |
| P03, P04 | contorno que não segue as linhas; atributo diferente do centroide |
| P05 | área fechada por curva de nível, sem delimitador |
| M01 | mancha isolada menor que 15.625 m² |
| A01, A02, A03 | vazio, 9999 ou fora do domínio; contra a regra oficial; precário Sim isolado, a conferir |
| F01 | `assentamento_precario` diferente da fonte mais forte, a conferir |
| I01, I02 | quadra com construções fora da área edificada; quadra sem construção dentro dela |
| I03, I04 | conjunto construído fora da mancha; vazio grande dentro dela |
| I05, I06 | delimitador deixa casas fora; delimitador folgado |
| V01 | visto por você |
| Q01 | dúvida que o executor deixou em `observacao` |
