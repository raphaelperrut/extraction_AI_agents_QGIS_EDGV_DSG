# Códigos das flags


Vão no campo `observacao`, com o fid da via ou a letra e o fid das outras camadas.

| Código | Erro |
|---|---|
| G01 a G07 | multiparte; vértice duplicado; sem comprimento; laço; ziguezague; ângulo menor que 10°; id repetido |
| G08 | linha tortuosa: três ou mais viradas alternadas em 600 m |
| R01, R02, R03 | via repetida ou sobreposta; passa do cruzamento; não dividida no cruzamento |
| R04, R05 | não chega à moldura; ponta sem ligação |
| R06, R07, R08 | dividida sem motivo (veja na imagem se ali não falta uma via que chegava ao nó); nós quase juntos; cruzamento sem nó |
| R09 | sem saída ou isolada, menor que 10 mm (250 m em 1:25.000, 500 m em 1:50.000) |
| R10, R11 | dois eixos para pistas a menos de 2 mm (50 m); ligação curta que forma triângulo ilegível na escala |
| R12, R13 | grupo de vias sem ligação com a rede; contorno de talhão, que volta à mesma via sem chegar a casa |
| R14, R15, R16 | rotatória menor que 100 m desenhada como anel; duas linhas quase juntas para a mesma via; avenida com córrego no meio e uma linha só |
| A01, A02 | fora do domínio, vazio ou a preencher; contra as regras oficiais |
| A03, A04, A05 | combinação incoerente; obra não informada; diferente dos trechos vizinhos |
| N01, N02 | nome fora do padrão; duas grafias parecidas |
| F01, F02, F03 | falta via; via sem correspondente na fonte; atributo diferente da fonte |
| F05, F06 | falta duto ou outro transporte da fonte; tipo diferente da fonte |
| O02, O03 | obra sem via ou fora dela; tipo da obra diferente do da via |
| O04, O05 | via não dividida onde a obra termina; faixas, pistas, material ou modal diferentes |
| O06, O07, O08 | nada passa por baixo da obra; feição da obra que falta (1.4) ou sobra (2.0); via cruza ferrovia sem obra |
| T01, T02, T03 | feição repetida; em cima da via; não chega à moldura |
| T04, T05, T06 | ponta sem ligação; travessia ou passarela que não encontra via; dividida sem motivo |
| T07, T08 | duto muda de tipo no caminho; menor que o mínimo |
| I01, V01, D01 | linha fora da via na imagem; visto por você; dúvida que o executor deixou escrita |

Rua sem saída com menos de 250 m que não foi extraída está certa: não aponte. O mesmo vale para duto, caminho aéreo e funicular soltos com menos de 250 m.
