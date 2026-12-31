# Códigos das flags

Vão no campo `observacao`, com a feição.

| Código | Erro |
|---|---|
| G01, G02, G03 | sem geometria; contorno que se cruza; várias partes |
| G04, G06, G07 | canto fora de 90 graus; vértice repetido; linha que se cruza ou dobra sobre si mesma |
| G05 | `id` vazio ou repetido |
| M01, M02 | polígono ou linha menor que o mínimo |
| M03, M04 | não entra em 1:25.000; campo ou quadra em ponto, sem nome, na área edificada |
| E01, E04 | torre fora da linha; vértice da linha sem torre |
| E02, E03 | subestação em polígono sem o ponto; central eólica sem aerogerador |
| H01, H02 | dentro da água; fora da água |
| F01, C01 | fora da ferrovia; corte ou aterro de transporte sem via por perto |
| T01, T02 | polígonos repetidos ou sobrepostos; pontos repetidos |
| T03, T04 | via por dentro; em cima de edificação |
| V02, L02 | obstáculo vertical sem estrutura no lugar; linha que para antes da moldura |
| A01, A02, A03 | vazio, 9999 ou fora do domínio; contra a regra oficial; valor incomum, a conferir |
| S01 | a fonte traz, o banco não |
| S02, S03 | tipo ou nome diferente do da fonte |
| S04, S05 | sem apoio em nenhuma fonte; longe do lugar da fonte (vale o que a imagem mostra) |
| K01 | geometria copiada do OpenStreetMap: redesenhar pela imagem |
| I01 | parece haver campo, painel ou solo escavado sem feição |
| I02, I03 | a imagem não mostra o que a feição diz; há um sinal parecido ao lado |
| V01 | visto por você |
| Q01 | dúvida que o executor deixou em `observacao` |
