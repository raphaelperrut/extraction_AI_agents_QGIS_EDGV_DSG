# Referência: abra só a parte de que precisar

Códigos: trecho é número (`12`); as outras feições têm letra: `M3` massa d'água, `I4` ilha, `B5` barragem, `E6` elemento hidrográfico, `S7` sumidouro ou vertedouro, `X8` comporta. Outras funções: `ver_trechos(ids, lado=600)`, `ligar`, `dividir`, `inverter`, `ajustar`, `desfazer()`, `rotinas_dsgtools()`. Se o QGIS foi reaberto, `situacao()` avisa: abra as camadas e chame `definir()` de novo.

## Demais elementos
`h.novo(classe, pontos, vista=..., **atributos)`. Mínimos em 1:25.000:

| O que se vê | Classe e atributo |
|---|---|
| barragem | `barragem`, tipo 1. Linha a partir de 20 m; área a partir de 7.812 m² |
| dique | `barragem`, tipo 2, a partir de 125 m |
| vertedouro **de barragem**, com comportas | `elemento_infraestrutura`, tipo 901 (comporta) |
| água que some no terreno | `sumidouro_vertedouro`, tipo 3 ou 4 |
| água que **reaparece** no terreno | `sumidouro_vertedouro`, tipo 5. É isto que a EDGV chama de vertedouro |
| corredeira (água branca entre pedras) | `elemento_hidrografico`, tipo 12. Linha a partir de 50 m, senão ponto; larga, área com `geometria="a"` |
| queda d'água | `elemento_hidrografico`, 9 cachoeira, 10 salto, 11 catarata. Linha atravessada no rio a partir de 20 m, senão ponto |
| banco de areia | `elemento_hidrografico`, 14 fluvial, 16 lacustre, 15 marítimo, 17 cordão arenoso. Só área, a partir de 2.500 m² |
| rocha em água | `elemento_hidrografico`, 8, em área a partir de 2.500 m², senão ponto |
| ilha | `ilha`, 1 fluvial, 3 lacustre. Menor que 2.500 m² vira ponto sozinha |
| vala, terreno sujeito a inundação | `vala`, `terreno_sujeito_inundacao` |

Corredeira e queda aparecem também nos rios em linha. Queda baixa e banco coberto pela cheia podem não aparecer na imagem: carta antiga ajuda. Sumidouro quase nunca se vê: drenagem que termina de repente em região de calcário leva `duvida`.

## Fontes de nome
- Carta antiga (1:50.000, 1:100.000, 1:250.000) aberta: `ver(janela="B2", base="nome da camada")`, leia e grave com `fonte="carta antiga"`. Costuma ter afluentes que a ANA não tem. Em vetor: `nomes_da_fonte(camada, campo, fonte="carta antiga")`.
- Se as fontes divergirem, fica o nome da mais forte e a outra vai para o relatório.
- OpenStreetMap, em dúvida pontual: `ver(base="nome da camada")`.
- `atribuir(ids, fonte="imagem", ...)`; `fonte="operador"` só quando ele decidiu.

## DSGTools
Se vier que não está instalado, avise o operador: o trabalho não está concluído. Se alguém mexer no banco depois, `rotinas_dsgtools()` roda só isso.

## Área grande
Não divida em blocos: a rede e as curvas dependem do relevo da bacia inteira.
