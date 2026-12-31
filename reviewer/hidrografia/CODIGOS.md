# Códigos das flags

Vão no campo `observacao`, com a feição.

| Código | Erro |
|---|---|
| G01 a G08 | multiparte; vértice duplicado; sem medida; laço ou polígono inválido; ziguezague; bico; id repetido; feição repetida |
| R01, R02, R03 | trecho sobreposto; passa do encontro; não dividido na confluência |
| R04, R05, R06 | não chega à moldura; ponta sem ligação; dividido sem motivo |
| R07 a R10 | cruzamento sem nó; nascente menor que 250 m; sentido invertido; bifurcação a conferir |
| P01 a P05 | massas sobrepostas; com fluxo sem eixo; tipo sem fluxo com rio dentro; trecho não dividido na margem; situação em polígono errada |
| P06 a P15 | abaixo do mínimo; ilha sem furo na massa; ilha fora da água; buraco sem ilha; trecho sobre ilha; barragem longe da água; represa sem barragem; sumidouro fora de ponta; centroide; delimitador |
| A01 a A04 | fora do domínio ou a preencher; contra a regra oficial; combinação incoerente; diferente dos vizinhos |
| N01, N02 | nome fora do padrão; duas grafias parecidas |
| C01 a C04 | curvas se cruzam; cota diferente do MDT; curva interrompida; curva atravessa água parada |
| C05, C06, C07 | trecho sobe; longe do fundo do vale; cruza a mesma curva mais de uma vez |
| F01 a F04 | rio da fonte sem trecho; nome diferente da fonte; massa da fonte sem polígono; vale com mata sem drenagem |
| I01, I02, V01 | linha fora da mata; contorno fora da água; visto por você |
| Q01 | dúvida que o executor deixou em `observacao` |
