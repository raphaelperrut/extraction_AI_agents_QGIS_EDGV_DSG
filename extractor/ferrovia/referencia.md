# Referência: abra só a parte de que precisar

## Desenho
`redesenhar(id, pontos)`, `mover_no`, `ligar_ponta`, `dividir`, `excluir(ids, motivo)`, `desfazer()`. `existe(ids, "o que viu")` registra a prova na imagem. `ver(absorvidas=True)` mostra as linhas fundidas por `juntar_linhas()`; o eixo que fica corre sobre um dos trilhos. `ver_trilhos(pagina=...)` amplia trilho e lastro.

`montar_rede(camada)` parte de base oficial ou carta detalhada em vetor, e cada linha tem de ser levada aos trilhos; não serve para o DNIT e recusa o OpenStreetMap.

## Viadutos e túneis
Na Topo 2.0 não são outra camada: o pedaço da linha vira um trecho com `tipo_elemento_viario`, material, posição e nome próprios; sem obra: 97, 97 e vazio. `posicao_relativa`: 3 em ponte e viaduto, 6 em túnel, 2 no resto. Na 1.4 vão também em `infra_elemento_viario_l`; o pacote cuida disso.

- `ver_obras(pagina=...)` mostra as duas pontas. A linha magenta deve cair onde o tabuleiro encosta no aterro ou no emboque. Senão, `ajustar_obra(id, inicio=, fim=)`: negativo aumenta a obra, positivo encurta. Ponta na sombra ou na mata: estime e registre `duvida`.
- Material: 2 concreto, 3 metal; em túnel, 0. Nome só se fonte ou placa trouxer. Divida **cada** linha que passa sobre a obra.
- `sem_obra`: passagem em nível, rua que passa por cima, rodovia em túnel sob o aterro. Passagem em nível, ponte sobre rio e bueiro são conferidos na subfase de interseção.
- Dentro do morro nada se vê: ligue os emboques e chame `curvar_tunel(id)`; o traçado é estimado.
- Viaduto alto aparece deslocado da base dos pilares: a linha segue o tabuleiro que se vê.
- `suavizar_emendas()` cuida das pontas de viaduto e túnel. Quebra acima de 25° num entroncamento é erro.

## Fontes
- Nome: desconfie do DNIT. Em Guaramirim/SC a camada traz "Roca Sales - Passo Fundo", linha do Rio Grande do Sul. Confira em outra fonte oficial e use `decidir`.
- O código da empresa vira nome por `dados/concessionarias.json`; concessão muda: leia os avisos.
- Tráfego interrompido no DNIT não é abandonada: olhe. `divergencias()` lista o que o DNIT diz e o desenho não confirma.
- Carta antiga, vetor ou folha escaneada: `usar_carta(camada, campos={"nome": "nm_linha"})`, depois `atributos_carta()`.
- OpenStreetMap: `consultar_osm("a dúvida")` e `comparar_consulta()`, que só devolve perguntas: responda pela imagem, com `nova_via(...)` ou `descartar_consulta(n, motivo)`.

## DSGTools
`vizinhas`: vértices inseridos em vias e drenagem do mesmo banco; diga ao operador. `conferir_dsgtools(camadas=[])` não mexe em vizinha nenhuma. Sem o DSGTools instalado, o retorno avisa: repita ao operador que a conferência não foi feita.
