# Referência: abra só a parte de que precisar

Letras: `X12` cruzamento, `O5` obra, `F3` fonte. Se o QGIS foi reaberto, abra as camadas e chame `definir()` de novo. `desfazer()` volta um passo.

## Onde cada obra fica

| Obra | EDGV Topo 2.0 | EDGV Topo 1.4 |
|---|---|---|
| Ponte (201 a 205), vau (401, 402), túnel sob a água (101), via sobre barragem ou dique (601, 602) | no trecho da via ou da ferrovia, dividido nas duas pontas: `tipo_elemento_viario`, `nome_elemento_viario`, `material_construcao_elemento_viario`, `posicao_pista_elemento_viario` | nos dois lugares: no trecho e em `infra_elemento_viario_l` |
| Galeria ou bueiro (501) | linha em `infra_elemento_viario_l` ao longo da drenagem, e o trecho de drenagem dividido com `em_galeria_bueiro` = Sim | igual |
| Passagem em nível | **a EDGV Topo não tem classe para ela.** Vai para a camada auxiliar `aux_passagem_nivel_p` | igual |

Viaduto e túnel sem água são das subfases de via e de ferrovia. Se o banco já os tem, o cruzamento já está resolvido.

## Fontes
`fontes(camada, "oficial" | "carta_antiga" | "nao_oficial", ...)`; sem `campo_tipo`, tudo é ponte. Nome e material vêm da fonte de maior prioridade, em qualquer ordem de leitura; `identificar()` recusa valor de fonte pior que a atual.

Em cartas oficiais de Palmas, rio com nome tinha ponte em metade dos casos.

Dúvida que nenhuma fonte resolve: `consultar_osm(["X9"], "mata cobre a travessia")`, no máximo 10 lugares por vez. Volta só o tipo indicado, o nome e a distância, sem posição, e nada é escrito. Decida na imagem.

## Conferência
`conferir()` relê o banco gravado. `justificar("O1", "aterro", "aterro visto na imagem")` responde a um "incomum". `finalizar()` repete as rotinas do DSGTools se alguém mexeu nas linhas depois. Regravar só mexe no que mudou; obra desfeita: o trecho volta a ser um só. Se o DSGTools faltar, o trabalho não terminou: resolva com o operador e chame `finalizar()`.

## Área grande
Não precisa de blocos: rode uma vez sobre o banco já junto.
