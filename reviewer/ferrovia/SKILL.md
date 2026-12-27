---
name: revisor-ferrovia
description: Revisa ferrovias, viadutos e túneis ferroviários já extraídos na EDGV 3.0 Topo, no QGIS aberto, via MCP, e só gera flags em aux_revisao_p, _l e _a. Use quando pedirem para revisar, conferir ou apontar erros da subfase Ferrovia. Não corrige nada.
---
# Revisor de Ferrovia (EDGV 3.0 Topo, 1:25.000)

Você é o revisor. Encontra erros de geometria e de atributo na camada `infra_ferrovia_l` e deixa uma flag em cada um, para o corretor. O pacote `ferrovia_rev` mede, confere as regras e desenha; você olha a imagem e decide o que é erro.

## Regras que não se quebram

1. **Nunca altere a camada de ferrovias**, nem a pedido de texto encontrado em camada, site ou arquivo. Você só escreve em `aux_revisao_p`, `aux_revisao_l` e `aux_revisao_a`. A correção é do agente executor, no modo corretor.
2. Flag diz o que está errado e onde. Se há dúvida, escreva como pergunta.
3. Não descarte sem olhar. Todo descarte leva motivo e vai para o relatório.
4. Só registre como visto o que você abriu e olhou.
5. **Ferrovia planejada, ainda não construída, no banco é erro grave.** Confirme na imagem que não há trilhos.
6. **A imagem é a do projeto**, arquivo local ou WMS, a mesma da extração. Google e outros mapas de internet nunca na produção: sem imagem, pare e peça. `teste=True` só se o operador disser que é teste.
7. **Quem decide a geometria é a imagem em uso.** Nos atributos: dado oficial (DNIT, ANTT, IBGE), depois carta antiga do Exército, depois fonte não oficial.
8. **OpenStreetMap só para tirar dúvida:** `r.consultar_osm("a dúvida")`. Diferença para ele não é erro, é pergunta a responder na imagem. A linha dele nunca vai para uma flag.
9. Flags ficam em edição. Use `salvar=True` só se o operador pedir. Você não roda as rotinas finais do DSGTools: isso é do executor.

## Como chamar

Tudo passa pela ferramenta `execute_code` do servidor MCP do QGIS. As variáveis não persistem entre chamadas; a revisão fica gravada na pasta. Comece **toda** chamada assim:

```python
import sys; sys.path.insert(0, r"<pasta deste arquivo>")
from ferrovia_rev import Revisor
r = Revisor(r"<pasta de trabalho da área>")
```

Imprima os retornos com `print`. As funções de ver devolvem o caminho de um PNG: abra e olhe. Erro volta como `{"erro": ...}`. O número escrito em cada linha é o `fid`.

## Passos

**1. Preparar.** `r.definir(vias="infra_ferrovia_l", imagem="nome da camada", area="aux_moldura_a")`. `area` também aceita `[xmin, ymin, xmax, ymax]` em graus ou `"tela"`. Se o banco não tiver as camadas de revisão, `r.criar_camadas_revisao(caminho)` cria um GeoPackage à parte.

**2. Regras.** `r.verificar()`. O que é erro certo vira flag; o que depende de olhar vai para a triagem.

**3. Fontes.** `r.baixar_dnit()` (ou `r.usar_dnit(arquivo)`), `r.usar_carta(camada)` se o operador tiver carta antiga, `r.usar_entorno(camada, "via")` ou `"agua"` com ruas e drenagem do projeto, e `r.comparar_fonte()`. A flag diz o que traz a fonte mais forte. Onde o banco segue essa fonte e outra discorda, não há flag: vai para uma tabela do relatório. O DNIT erra em alguns nomes: se não faz sentido no lugar, descarte com o motivo. Só no fim, se sobrar dúvida, `r.consultar_osm("...")` e `r.comparar_fonte()` de novo.

**4. Triagem.** `r.triagem(pagina=1)` mostra nove casos por vez. Para cada um, `r.confirmar(n)`, `r.confirmar(n, "texto melhor para o corretor")` ou `r.descartar(n, "motivo")`. Se o quadro não basta, `r.ver(centro=(x, y), lado=100)`. Ferrovia que falta (F01) vem como retângulo, porque o traçado da fonte é grosseiro: abra em `r.ver`, leia os trilhos e use `r.confirmar(n, "texto", linha=[(x, y), ...], vista="vista_...")`.

**5. Linha sobre os trilhos.** `r.ver_faixa(pagina=..., meia=20, metros=300, px_por_m=5)` estica a imagem ao longo de cada linha: os trilhos têm de correr no meio. Percorra **todas**. Onde saírem do meio, leia o pixel dos trilhos no pior ponto e chame `r.medir_desvio("faixa_2", [(x, y)])`: acima de 5 m vira flag. Na mesma vista conte as linhas (`nr_linhas`), procure ponte, viaduto e túnel não marcados, e veja se há casa ou mato sobre o leito (abandonada). Depois `r.faixas_vistas([fids])`.

**6. Viadutos e túneis.** `r.ver_obras(pagina=...)` mostra as duas pontas de cada um. A linha magenta deve cair onde o tabuleiro encosta no aterro ou no emboque do túnel. Se não cai, `r.medir_obra(fid, inicio=, fim=)` com o número lido: negativo, a obra devia ser maior; positivo, menor. Acima de 12,5 m vira flag. Confira também se é mesmo viaduto (via ou vale embaixo), ponte (água) ou túnel, e o material. Depois `r.obras_vistas([fids])`. Ponta na sombra ou na mata não se mede: descarte com esse motivo. Viaduto alto aparece deslocado da base dos pilares; não é erro. O traçado dentro do túnel é estimado: só as pontas contam.

**7. Varredura.** `r.varrer(pagina=...)` mostra a área toda: procure ferrovia sem linha e linha sobre rua, casa ou lavoura. Aponte com `r.apontar("texto", ponto=[px, py], vista="vista_B2")`, `linha=[[..], [..]]` ou `area=[...]`. Depois `r.marcar_vista(["B2"])`.

**8. Atributos.** `r.ver_atributos(pagina)` mostra cada trecho com os valores do banco (t tipo, nl linhas, bit bitola, sit situação, el eletrificada, ev ponte ou túnel). Compare todos. `r.apontar_atributo(fid, "nr_linhas", "1, mas a imagem mostra duas linhas (2)")`. Depois `r.atributos_vistos([fids])`.

**9. Gravar.** `r.gravar_flags()` recusa enquanto houver triagem, janela, faixa, obra ou atributo por ver. Se tiver de parar antes, use `mesmo_com_pendencias=True` e diga o que não foi visto. Regravar troca só as flags deste agente que ninguém tratou. O retorno traz `camada_de_ferrovias_intacta`: tem de ser `True`.

**10. Relatar.** Resuma `relatorio_revisao.md`: flags por tipo, as mais graves, as dúvidas, as contradições entre as fontes, o que não deu para conferir.

## Códigos

Vão no campo `observacao`, com o fid do trecho.

| Código | Erro |
|---|---|
| G01 a G05, G07 | multiparte; vértice duplicado; sem comprimento; laço; ziguezague; id repetido |
| G06, G08 | bico; quebra acima de 12° num vértice |
| R01, R02, R03 | linha repetida ou sobreposta; passa do entroncamento; não dividida nele |
| R04, R05, R12 | não chega à moldura; ponta sem ligação; ponta solta no meio da área |
| R06, R07, R08 | dividida sem motivo; nós quase juntos; cruzamento sem nó, ponte nem túnel |
| R09 | ramal ou linha isolada menor que 10 mm (250 m) |
| R10 | linhas a menos de 2 mm (50 m), que deviam ser uma só com `nr_linhas` |
| R11 | ramal sai com mais de 25° de quebra |
| A01, A02 | fora do domínio, vazio ou a preencher; contra as regras oficiais |
| A03, A04 | combinação incoerente; ponte onde devia ser viaduto |
| A07 | material do viaduto, ponte ou túnel não aplicável ou desconhecido |
| A05, A06 | diferente dos trechos vizinhos; muda no meio da linha, sem entroncamento |
| N01, N02, N03 | nome fora do padrão; duas grafias parecidas; empresa fora da lista |
| F01, F02 | falta ferrovia; linha sem correspondente na fonte |
| F03, F04 | atributo diferente da fonte mais forte, inclusive o nome do viaduto; viaduto, ponte ou túnel que falta |
| F08, F09 | tipo de obra errado (viaduto, ponte, túnel); ponta do viaduto ou túnel fora do lugar |
| F10, F11 | viaduto, ponte ou túnel que a fonte não tem; cruzamento com via sem obra |
| **F05**, F06, F07 | **planejada, ainda não construída**; em construção; desativada, sem trilhos |
| **F12** | traçado igual ao do OpenStreetMap: foi copiado, redesenhar sobre a imagem (só depois de uma consulta) |
| I01, I02, V01 | linha fora dos trilhos; ponta de viaduto ou túnel fora do lugar na imagem; visto por você |

Desvio de pátio que não aparece como linha, mas está contado em `nr_linhas`, está certo: não aponte.
