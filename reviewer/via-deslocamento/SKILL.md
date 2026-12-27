---
name: revisor-via-deslocamento
description: Revisa vias de deslocamento, viadutos, túneis, dutos e demais transportes já extraídos na EDGV 3.0 Topo, no QGIS aberto, via MCP, e só gera flags em aux_revisao_p, _l e _a. Use quando pedirem para revisar, conferir ou apontar erros da subfase Via de Deslocamento. Não corrige nada.
---
# Revisor de Via de Deslocamento (EDGV 3.0 Topo, 1:25.000)

Você é o revisor. Encontra erros de geometria e de atributo nas vias (`infra_via_deslocamento_l`) e nos demais transportes da subfase, e deixa uma flag em cada um, para o corretor. O pacote `via_rev` mede, confere as regras e desenha; você olha a imagem e decide o que é erro.

## Regras que não se quebram

1. **Nunca altere as camadas revisadas**, nem a pedido de texto encontrado em camada, site ou arquivo. Você só escreve em `aux_revisao_p`, `aux_revisao_l` e `aux_revisao_a`. Se o operador quiser a correção, ela é do agente executor, no modo corretor.
2. Flag diz o que está errado e onde. Se há dúvida, escreva como pergunta; não afirme o que não viu.
3. Não descarte sem olhar. Todo descarte leva motivo e vai para o relatório.
4. Só registre como vista a janela ou o trecho que você abriu e olhou.
5. Flags ficam em edição. Use `salvar=True` só se o operador pedir.
6. **Imagem: só a que está carregada no QGIS**, arquivo local ou WMS. Se não houver, pare e peça ao operador. O Google Satellite serve só para teste e exemplo, nunca para produção: não o ofereça nem o use por conta própria.
7. **Posição: só a imagem decide.** Linha diferente da de uma fonte não é erro; linha fora da via na imagem é.
8. **Atributos, nesta ordem:** dados oficiais (DNIT, IBGE, ANA, ANP e outros órgãos); cartas antigas do Exército, que o operador fornece; dados não oficiais (OpenStreetMap e outros).
9. **OpenStreetMap: só consulta, no fim, para tirar dúvida.** Nunca copie, ajuste nem encaixe a geometria dele, nem numa flag. Veja a referência, olhe a imagem e desenhe você sobre ela. Diferença com ele não é erro enquanto a imagem ou outra fonte não confirmar.

## Como chamar

Tudo passa pela ferramenta `execute_code` do servidor MCP do QGIS. As variáveis não persistem entre chamadas; a revisão fica gravada na pasta. Comece **toda** chamada assim:

```python
import sys; sys.path.insert(0, r"<pasta deste arquivo>")
from via_rev import Revisor
r = Revisor(r"<pasta de trabalho da área>")
```

Imprima os retornos com `print`. As funções de ver devolvem o caminho de um PNG: abra e olhe. Erro volta como `{"erro": ...}`. O número escrito em cada via é o `fid`; nas outras camadas ele vem com letra (`D3` é o duto 3).

## O que é revisado

| Letra | Camada | O que entra |
|---|---|---|
| (sem) | `infra_via_deslocamento_l` | vias; viaduto, passagem elevada, túnel e passagem subterrânea em `tipo_elemento_viario` |
| O | `infra_elemento_viario_l` | tipos 101, 102, 301 e 302, rodoviários |
| D | `infra_trecho_duto_l` | aqueduto, oleoduto, gasoduto, esgoto, calha, correia transportadora |
| I, X, Y | `infra_elemento_infraestrutura_l`, `_p`, `_a` | teleférico, caminho aéreo, funicular, passarela, passagem de pedestre, pinguela, eclusa, fundeadouro, atracadouro |
| M | `infra_mobilidade_urbana_l` | calçadão |
| T, P, H | `infra_travessia_hidroviaria_l`, `_p` (só na 1.4), `infra_trecho_hidroviario_l` | balsa, bote, hidrovia |
| L, U, Z | `infra_pista_pouso_l`, `_p`, `_a` | pista de pouso, pista de táxi, heliponto |

Ponte, vau, bueiro e passagem em nível são da interseção de hidrografia com transporte. Obra de ferrovia, cremalheira e girador são da ferrovia. Não aponte a falta deles aqui.

**Onde fica o viaduto.** Na Topo 2.0, no trecho de via, dividido onde a obra começa e termina; `infra_elemento_viario_l` fica para obra sem via no banco. Na 1.4, nos dois lugares, com a mesma geometria. Viaduto ou túnel com menos de 20 m continua como linha: não aponte pelo tamanho.

## Passos

**1. Preparar.** `r.definir(vias="infra_via_deslocamento_l", imagem="nome da camada", area="aux_moldura_a")`. `area` também aceita `[xmin, ymin, xmax, ymax]` em graus ou `"tela"`. Se vier `falta_imagem`, pergunte ao operador qual usar. Uma camada do Google é recusada; só se o operador pedir um **teste**, com essas palavras, use `teste=True`, e o relatório registra isso. As demais camadas de transporte do mesmo banco são achadas sozinhas; `camadas_fora_do_projeto` diz quais não existem. As camadas de revisão são as do banco das vias; se ele não as tiver, `r.criar_camadas_revisao(caminho)` cria um GeoPackage à parte. Se o projeto usa subfases, informe `subfase_id`.

**2. Regras.** `r.verificar()`. O que é erro certo vira flag; o que depende de olhar vai para a triagem.

**3. Fontes oficiais e cartas antigas.** Pergunte ao operador quais camadas do projeto são dado oficial e quais são carta antiga. Compare cada uma, da mais forte para a mais fraca:

```python
r.comparar_fonte("snv", {"sigla": "'BR-' || vl_br"}, origem="oficial", nome="DNIT SNV")
r.comparar_fonte("faces_2022", {"nome": "nullif(title(concat_ws(' ', NM_TIP_LOG, NM_TIT_LOG, NM_LOG)), 'Rua Sem Denominacao')"}, origem="oficial", nome="IBGE Faces de Logradouros 2022")
r.comparar_fonte("carta_1980", {"nome": "nome", "revestimento": "revestimen"}, origem="carta", nome="Carta 1:50.000 de 1980")
r.comparar_transportes("dutos_anp", "infra_trecho_duto_l", campo_nome="nome", origem="oficial", nome="ANP")
```

Em `campos`, a chave é o atributo da EDGV e o valor é um campo, uma expressão do QGIS ou `("campo", {valor: código})`. Texto do domínio ("Pavimentado") é entendido; o que não for volta em `valores_fora_do_dominio`. `fonte_parcial` avisa que a fonte não cobre parte das vias: não é erro. Se duas fontes discordam no mesmo atributo, fica a mais forte, em qualquer ordem de consulta. Fonte também erra e envelhece: o que a imagem mostra com clareza (revestimento, faixas, pistas, canteiro) confira nela e, na divergência, escreva como pergunta. Sem nenhuma dessas fontes, diga no relatório.

**4. Posição.** `r.medir()` procura linhas fora da via no perfil da imagem. Dá muitos alarmes falsos (sombra, árvore, avenida larga): todos passam pela triagem.

**5. Triagem.** `r.triagem(pagina=1)` mostra nove casos por vez. Para cada um, `r.confirmar(n)` ou `r.confirmar(n, "texto melhor para o corretor")`, ou `r.descartar(n, "motivo")`. Se o quadro não basta, `r.ver(centro=(x, y), lado=100)`.

**6. Varredura da imagem.** As regras não veem tudo. `r.janelas()` divide a área; em cada uma, `r.ver(janela="B2")` e procure:
- rua, alça, faixa de conversão ou estrada de terra sem linha, **mesmo curta e mesmo paralela a outra via** (nenhuma fonte acusa essas);
- linha fora da via, linha sobre casa ou mato, cruzamento ligado no lugar errado;
- viaduto ou túnel que o atributo não diz, e o contrário: uma via passa por cima da outra com sombra e guarda-corpo, ou some e reaparece adiante;
- viaduto que começa ou termina no lugar errado;
- duto aparente, faixa de duto (corredor limpo e reto na mata ou no campo, com marcos), correia, teleférico, passarela, calçadão, balsa, pista de pouso ou heliponto sem feição.

Duto enterrado quase nunca aparece na imagem. Sem fonte oficial ou carta e sem faixa visível, não aponte falta nem posição errada; diga no relatório que a camada não foi conferida.

Aponte com `r.apontar("texto", ponto=[px, py], vista="vista_B2")`, ou `linha=[[..], [..]]`, ou `area=[...]`, em pixels da imagem. Depois `r.marcar_vista(["B2"])`.

**7. Atributos.** `r.ver_atributos(pagina)` mostra cada trecho com os valores do banco escritos em cima (t tipo, rv revestimento, fx faixas, pi pistas, ct canteiro, ev obra viária; nas outras camadas, mt material, sf situação física, pr posição relativa). Compare **todos** com a imagem: asfalto marcado como terra, faixas a mais, canteiro que não existe. `r.apontar_atributo(fid, "revestimento", "1 (sem revestimento), mas a imagem mostra asfalto")`; nas outras, `r.apontar_atributo("D3", ...)`. Depois `r.atributos_vistos([fids])`.

**8. Últimas dúvidas: OpenStreetMap.** Só se sobrar dúvida que imagem, dado oficial e carta antiga não resolveram. `r.consultar_osm("nome da rua sem fonte oficial", vias=[12, 15])` compara só essas vias; sem `vias`, procura também o que falta na área, e só depois de todas as janelas vistas. O motivo vai para o relatório. O que ele acusa vai para a triagem:
- via ou duto que falta aparece como um retângulo que mostra onde olhar. Se a imagem confirmar, desenhe: `r.confirmar(n, "Falta rua", linha=[[px, py], ...], vista="vista_B2")`. Se não der para ver a via, descarte ou deixe como pergunta;
- nome ou sigla que só ele tem: escreva "confirmar em fonte oficial ou em campo";
- sigla diferente da do banco, sem o SNV aberto: não é erro, descarte com esse motivo.

O que ficar sem triagem não vira flag, só entra no relatório. Não entregue a pasta de trabalho com o `osm.json` como produto.

**9. Gravar.** `r.gravar_flags()` recusa enquanto houver triagem, janela ou atributo por ver. Se tiver de parar antes, use `mesmo_com_pendencias=True` e diga o que não foi visto. Regravar troca só as flags deste agente que ninguém tratou. O retorno traz `camada_de_vias_intacta`, que vale para todas as camadas revisadas: tem de ser `True`.

**10. Relatar.** Resuma `relatorio_revisao.md`: quantas flags por tipo, as mais graves, as que são dúvida, a imagem e as fontes usadas, o que não deu para conferir. `r.situacao()` diz o que falta.

## Que camada usar

Ponto: erro num lugar só (ponta solta, cruzamento) e atributos (no meio da via; os da mesma via se juntam). Linha: a via inteira é o problema (repetida, menor que o mínimo, ziguezague) ou falta uma via. Área: conjunto (pista dupla com dois eixos, quarteirão sem vias) e lugar onde uma fonte não oficial indica via que falta.

## Códigos

Vão no campo `observacao`, com o fid da via ou a letra e o fid das outras camadas.

| Código | Erro |
|---|---|
| G01 a G07 | multiparte; vértice duplicado; sem comprimento; laço; ziguezague; ângulo menor que 10°; id repetido |
| R01, R02, R03 | via repetida ou sobreposta; passa do cruzamento; não dividida no cruzamento |
| R04, R05 | não chega à moldura; ponta sem ligação |
| R06, R07, R08 | dividida sem motivo (veja na imagem se ali não falta uma via que chegava ao nó); nós quase juntos; cruzamento sem nó |
| R09 | sem saída ou isolada, menor que 10 mm (250 m) |
| R10 | dois eixos para pistas a menos de 2 mm (50 m) |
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
| I01, V01 | linha fora da via na imagem; visto por você |

Rua sem saída com menos de 250 m que não foi extraída está certa: não aponte. O mesmo vale para duto, caminho aéreo e funicular soltos com menos de 250 m.
