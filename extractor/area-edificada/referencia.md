# Referência: abra só a parte de que precisar

`desfazer()` volta um passo. Se o QGIS foi reaberto, `situacao()` avisa: abra as camadas e chame `definir()` de novo. `linhas()["curvas_de_nivel_ignoradas"]` lista as curvas abertas, que não entram; `definir(linhas=...)` as recusa.

## Passagens finas
Siga a pista também onde ela alarga (`ligadas` ajuda), até a área de fora de um lado e as quadras coladas do outro. Se só parte da face sai, `delimitar()` rente às casas antes. Olhe `faces` e `ligadas` antes de tirar: pode haver quadra com casas no meio. Dois vazios que se ligam assim deixam de ser furos.

## Assentamento precário
```python
e.precario_da_fonte("favelas", "IBGE 2022", "oficial")
e.precario_da_fonte("vila_carta", "Carta MI 2566-1, 1985", "carta")      # tipos: "oficial", "carta", "nao_oficial"
e.edificada([12], precario=1, fonte="operador", tipo="operador")
```
Vale a fonte mais forte, em qualquer ordem. Elas só marcam o atributo; a geometria não entra. Sem fonte, fica Não. Na 1.4.7 há também `nome`: `e.edificada(ids, nome="...", fonte="...", tipo="...")`.

## Gravação
- `vertices=False` não põe na via, ferrovia ou rio o vértice em que o delimitador encosta; o DSGTools precisa dele.
- As áreas unidas vão para `cobter_area_edificada_a`; os polígonos que já estavam na área são refeitos. Polígono que passa da moldura fica como está e volta em `aviso`.
- `erro` em `rotinas_dsgtools`: o DSGTools não está ativo. Peça ao operador que ative e chame `e.rotinas_dsgtools()`; o trabalho não termina sem isso.
- O workflow oficial do DSGTools usa toda rua como limite: com um centroide por área unida, abriria buracos. Se o operador for remontar por ele, grave com `por_quadra=True`.
- `conferir(dsgtools=True)` relê o banco e roda os algoritmos oficiais: só se o operador pedir.
