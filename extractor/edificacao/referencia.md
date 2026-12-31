# Referência: abra só a parte de que precisar

Letras: `Q12` proposta, `E5` edificação, `D7` depósito, `F3` fonte. `desfazer()` volta um passo. Camadas com outro nome: `definir(area_edificada=..., linhas={"R": [...], "F": [...], "H": [...]})`.

## Atributos
- Trocar valor de fonte mais forte: só com `trocar="motivo"`. O que o programa não troca volta em `mantidos`.
- Obra em andamento é `situacao_fisica=4`. Tipo que termina em 95 ou 98 (misto, outros) exige `observacao`.
- Fonte não oficial exige `apoio="o que a imagem mostra"`: `e.da_fonte("F6", predio="E9", apoio="blocos com pátio e quadra")`. Se a imagem não apoia, fica genérica.
- `consultar_osm("que escola é o prédio grande da janela B2?")`: só dúvida, por último. Dá um ponto de referência, nunca o contorno.
- `justificar("E18", "situacao_fisica", "obra vista na imagem")` responde a um "incomum". `ficha()` e `tabela_atributos()` mostram o que está preenchido.

## Desenho
Prédio que não é em esquadro: `reto=False` com motivo. Tanque: `redondo=True`, centro e borda. O programa não propõe cobertura menor que 25 m²; se for edificação de verdade, inclua você. Prédio em cima de via: olhe qual está errado e registre `duvida`.

## Conferência final com o DSGTools
- `postos_em_outra_subfase`: vértices postos em via, rio ou área edificada, sem mudar a forma; diga ao operador. `vizinhas=False` não mexe nelas, só conta.
- `falsos_alarmes`: a rotina aponta, mas a forma está certa (o validador do QGIS perde precisão em graus).
- Sem o DSGTools, a conferência **não foi feita**: peça a instalação e não dê o trabalho como pronto.
- Se gravar outra mudança depois, chame de novo.
