# Códigos das flags

Vão no campo `observacao`, com a feição.

| Código | Erro |
|---|---|
| G01, G02, G03 | sem geometria; contorno que se cruza; várias partes ou furo |
| G04, G06 | canto fora de 90 graus; vértice repetido |
| G05 | `id` vazio ou repetido |
| M01 | polígono menor que 625 m²: deve ser ponto |
| L01 | edificação genérica dentro da área edificada |
| T01, T02 | sobrepostas ou repetidas; dois pontos no mesmo prédio, ou ponto dentro de polígono |
| T03, T04 | em cima de via, ferrovia ou rio; dentro d'água |
| A01, A02 | vazio, 9999 ou fora do domínio; contra a regra oficial |
| A03 | valor incomum, a conferir |
| F01 | a fonte indica escola, saúde, indústria... e não há edificação assim por perto |
| F02, F03 | tipo ou nome diferente do da fonte mais forte que fala dele |
| F04 | tipo sem apoio em nenhuma fonte consultada |
| F05 | ponto ou contorno igual ao da fonte: geometria copiada, tem de ser desenhada na imagem |
| I01, I02 | telhado sem edificação; edificação sem telhado |
| I03, I05 | fora do lugar; contorno ou tamanho que não bate |
| I04 | ponto em telhado de 625 m² ou mais |
| V01 | visto por você |
| Q01 | dúvida que o executor deixou em `observacao` |
