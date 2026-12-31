# Referência: abra só a parte de que precisar

Códigos: `F12` nome trazido por uma fonte; `T5` topônimo aceito; `C-A1` quadro da carta. `tipos("L")` e `tipos("R")` trazem códigos e definições. `desfazer()` volta um passo. O nome é gravado por extenso, com iniciais maiúsculas ("Pov. Sto." vira "Povoado Santo"); acento que a fonte não traz, só com outra fonte.

## Camadas de nomes
- Campos não reconhecidos: `fontes(..., campo_nome=, campo_tipo=, campo_populacao=, mapa={"valor": tipo})`. Origem não reconhecida pelo `rotulo`: `origem="oficial"`, `"carta"` ou `"outra"`.
- Censo 2022 do IBGE: o programa une as linhas repetidas do mesmo lugar. "Outras Localidades" e "Núcleo Urbano" entram como nome local. Não traz população: busque no Censo para cidade e capital. O ponto pode estar a quilômetros do lugar: se a lista avisar "longe, mas pode ser o mesmo lugar", olhe os dois antes de criar outro. Tem poucos nomes dentro da cidade.
- Servem também o Banco de Nomes Geográficos, os bairros do Censo, FUNAI, INCRA e prefeitura. Camada do OpenStreetMap é recusada.
- `criar("Vila Nova", [600, 420], "L", 8, fonte="reambulação 2025", vista="...")` para nome que não está em camada.

## Grafias
Vale a oficial; depois, a carta mais recente. `grafias` mostra como cada fonte escreve; divergência vira `duvida`. Nome escrito duas vezes na carta pode ser dois pedaços do lugar: aceite o segundo com `repetido=True`. Nome cortado na borda do quadro se lê no vizinho.

## Lugar
`ver(fundo="relevo")` mostra a crista da serra. `ver_toponimos()` mostra todos; `mover("T5", [px, py], vista=...)`. `llp_localidade_a` só se pedirem.

## Dúvida
`consultar_osm("há nome para o bairro ao norte da ponte?", centro=(x, y), raio=1500)` mostra os nomes que o OpenStreetMap tem por ali. Nada entra no trabalho. O que estiver em `so_no_osm`, procure no IBGE e na carta; se não achar, leve ao operador como nome a confirmar em campo.

`S01` é área edificada sem nome: procure de novo na carta e no IBGE; se não achar, `justificar("T12", "N02", "motivo")` com o código que ele mostra.
