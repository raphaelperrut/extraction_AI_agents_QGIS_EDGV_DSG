# Referência: abra só a parte de que precisar

Letras: `R12` região (rascunho da imagem), `12` face (o polígono final), `L4` delimitador, `T2` TSI desenhado, de fonte ou já no banco. `desfazer()` volta um passo.

## Regiões
`regioes(["R12"])` dá as medidas, com `fileiras` e `retangular` para cultivo. Se mistura tipos demais, `segmentar(escala=2)`. Limite de talhão é reto; limite natural é sinuoso. Faixa com menos de 25 m criada por delimitador não se justifica. Pedaço pequeno que já nasce fechado por vias ou rios fica, com o tipo dele.

## Linhas de limite
Camadas com outro nome: `definir(linhas={"R": ["minhas_vias"], "F": [...], "H": [...], "A": [...]})`. Curvas de nível são ignoradas (`linhas()` diz quais) e recusadas em `linhas=`. `fechar_linhas()` leva até a linha vizinha a ponta que para a menos de 5 m; só com o acordo do operador, porque mexe em outra subfase.

## Fonte do tipo
`tipo([ids], 195, "motivo", fonte="IBGE 2023")`. O agente recusa trocar um valor por outro de fonte pior.

## Terreno sujeito a inundação fora de brejo
```python
v.tsi()                                               # o que vai para o banco
v.inundacao_da_fonte("camada", "ANA 2024")            # várzea ou mancha de cheia de uma fonte
v.conferir_tsi(["T1"])                                # só depois de ver que o contorno casa com a imagem
v.desenhar_tsi([[px, py], ...], "várzea: meandro velho e terreno plano e úmido junto ao rio", vista="vista_B2")
v.excluir_tsi(["T2"], "motivo")
```
Procure terreno plano junto a rio, com meandro abandonado, manchas úmidas ou marca de cheia. Uma imagem de uma data só engana: na dúvida, `duvida` e siga. `gravar()` recusa contorno de fonte não conferido. A face coberta em mais da metade passa a `sujeito_inundacao` Sim. Mangue e arroz de inundação não viram TSI sozinhos. TSI que já estava no banco é aproveitado e unido, sem duplicar; massa d'água permanente sai.

## Gravação
- O mesmo tipo dos dois lados de uma via são dois polígonos, como no workflow do DSGTools. `vertices=False` não põe o vértice em que o delimitador encosta na via ou no rio; `poligonos=False` grava só linhas e pontos.
- `rotinas_finais` com `rodou` False: o DSGTools não está ativo. Diga ao operador que a conferência **não foi feita**; com ele ativo, `rotinas_finais()`.
- `justificar(centro, "pasto com árvores")` responde a um "imagem" ou "incomum" da validação.
- `conferir(dsgtools=True)` relê o banco e roda os algoritmos oficiais: só se o operador pedir.
