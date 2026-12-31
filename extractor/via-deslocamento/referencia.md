# Referência: abra só a parte de que precisar

## Funções de desenho
`mover_no(de, para, vista)`, `mover_nos({no: [px, py]})` depois de `ver_nos(janela=...)`, `juntar_nos(id)`, `ligar_ponta(id)`, `dividir(id, ponto, vista)`, `nova_via(pontos, vista, ...)`, `desfazer()`. Pixels valem para a última vista gerada com aquele nome; dê `arquivo="..."` diferente para guardar duas. `redesenhar` move os extremos: mantenha o cruzamento no lugar. `ajuste_fino` serve em rua reta e piora alça e curva: ponha em `ids` só as retas.

## Pista dupla
Pela ET-ADGV, pistas a menos de 2 mm (50 m em 1:25.000, 100 m em 1:50.000) são um eixo só, no meio, com o total de faixas, `nr_pistas` 2 e canteiro 1. `v.juntar_pistas(exceto=[...])`: ponha em `exceto` a avenida com canal ou ferrovia no meio e a rodovia de serra com pistas, viadutos ou túneis próprios.

## Rodovia
- `sigla` só com jurisdição federal ou estadual; federal antes: `BR-163;BR-262`. Alça não leva. `v.baixar_dnit()` e `v.rodovias_da_fonte(camada)`; se o servidor não responder, a função dá o endereço para baixar no navegador e abrir com `v.usar_dnit(arquivo)`.
- Conhecida só pela sigla fica sem nome. Concessão: administração 7 e `concessionaria` por fonte escrita.
- Rodovia que só circula dentro da área edificada vira arruamento, salvo via rápida que atravessa a cidade.
- Arruamento: jurisdição e administração 0. Tráfego: 1 em rodovia e arruamento; 2 em caminho carroçável e trilha.

## Outras fontes
- Vias em base oficial ou carta vetorizada: `v.montar_rede(camada, fonte, campos)`. Só para constar na completude: `v.usar_referencia(camada, fonte)`.
- Atributos: `v.atributos_da_fonte(camada, fonte, {"nome": "campo"})`; aceita lista de campos e mapa `("campo", {"valor": 3})`.
- OpenStreetMap: `v.varrer()` já o consulta, sem pôr nada na tela. Antes disso, só com dúvida que nada resolveu (classe, nome, via coberta por mata): `v.consultar_osm(mostrar=False)` e `v.osm_perto(id)`. Sem resposta, siga sem ele. A linha dele nunca é copiada; valor de lá leva `fonte="não oficial: OpenStreetMap"`.

## Obras na via
`v.obras_a_conferir(ferrovia=..., hidrografia=...)` lista cruzamentos em desnível. `v.obra(id, inicio, fim, tipo, vista=..., nome=..., material_construcao=2)`, das cabeceiras ou dos emboques; a via é dividida ali.

| tipo | Quando |
|---|---|
| 302 viaduto | sobre via, ferrovia ou vale seco |
| 301 passagem elevada, 102 passagem subterrânea | trecho urbano elevado ou rebaixado sob outra via |
| 101 túnel | o traçado entre os emboques vem de fonte oficial ou carta; sem ela, siga a pista e registre `duvida` de que é estimado |

Sobre água é ponte (203), do agente de interseção, junto com bueiro, vau, túnel sob rio e passagem em nível. Obra só ferroviária é do agente de ferrovia. Nome da obra em `nome_elemento_viario`. Viaduto e túnel curtos não são omitidos. Na Topo 1.4 a obra vai também em `infra_elemento_viario_l`; o pacote cuida disso.

## Demais transportes
Ids `T1`, `T2`...; `v.lista_transportes()` mostra.

| Camada | O que entra |
|---|---|
| `infra_trecho_duto_l` | água (301), oleoduto (302), gasoduto (308; na 2.0, 311 e 312), esgoto, minério, correia transportadora |
| `infra_travessia_hidroviaria_*`, `infra_trecho_hidroviario_l` | balsa, bote, hidrovia |
| `infra_pista_pouso_*` | é da planimetria; aqui só para corrigir flag |
| `infra_mobilidade_urbana_l` | calçadão |
| `infra_elemento_infraestrutura_*` | passarela, teleférico, funicular, atracadouro, eclusa |

- Desenhar: `v.novo_transporte(camada, pontos, vista=..., **atributos)`. De fonte oficial (BC250, ANP, ANAC): `v.usar_fonte(camada, classe, fonte, campos)` e `v.redesenhar_transporte(...)`.
- Aqueduto é duto de água, com `posicao_relativa` 3 quando elevado. Duto enterrado só entra com fonte oficial, carta ou operador.
- Também: `juntar_dutos()` (feixe a menos de 1 mm), `dividir_transporte`, `atribuir_transporte`, `excluir_transporte(ids, motivo)`, `manter_transporte(ids, motivo)` (abaixo do mínimo). `gravar` aplica os mínimos.

## DSGTools
`nos_vizinhos` é camada de outra subfase: não é alterada, só relatada. Para conferir junto com outra camada: `gravar(conferir_com=["infra_ferrovia_l"])`. Cruzamento em desnível acusado como "não segmentado" é falso positivo se uma das vias tem elemento viário.
