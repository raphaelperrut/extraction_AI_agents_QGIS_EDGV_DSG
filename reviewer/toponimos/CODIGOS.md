# Códigos das flags

Vão no campo `observacao`, com a feição.

| Código | Erro |
|---|---|
| G01, G02, G03 | sem geometria; linha que se cruza; várias partes |
| G05, G06, G07 | `id` vazio ou repetido; vértice repetido; vértices demais |
| T01 | fora da moldura |
| T02, T03 | dois pontos sobrepostos; pontos perto demais para os nomes caberem |
| T04 | linha de serra que toca ponto ou outra linha |
| T05 | nome repetido |
| A01, A02, A03 | vazio, 9999 ou fora do domínio; contra a regra oficial; valor incomum |
| A04 | a fonte anotada em `observacao` é o OpenStreetMap ou o Google |
| N01 | nome abreviado, em caixa errada, com espaço ou caractere sobrando |
| N02, N03 | o nome não combina com o tipo, ou está como núcleo e pode ser povoado; dois nomes quase iguais |
| P01, P02 | localidade na água; praia longe da água |
| P03, P04 | morro ou pico fora do alto; cidade ou vila longe de área edificada |
| S01, S02 | área edificada sem nome; ilha ou limite sem nome |
| F01 | a fonte traz um nome que não está no banco, ou o traz em dois lugares e o banco só tem um |
| F02, F03 | nome ou tipo diferente do da fonte que manda mais |
| F04, F05 | nome sem apoio em nenhuma fonte lida; longe de onde a fonte o põe |
| V01 | visto por você |
| Q01 | dúvida que o executor deixou em `observacao` |
