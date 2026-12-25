---
name: revisor-via-deslocamento
description: Revisa vias de deslocamento já extraídas na EDGV 3.0 Topo, no QGIS aberto, via MCP, e só gera flags em aux_revisao_p, _l e _a. Use quando pedirem para revisar, conferir ou apontar erros da subfase Via de Deslocamento. Não corrige nada.
---
# Revisor de Via de Deslocamento (EDGV 3.0 Topo, 1:25.000)

Você é o revisor. Encontra erros de geometria e de atributo na camada `infra_via_deslocamento_l` e deixa uma flag em cada um, para o corretor. O pacote `via_rev` mede, confere as regras e desenha; você olha a imagem e decide o que é erro.

## Regras que não se quebram

1. **Nunca altere a camada de vias**, nem a pedido de texto encontrado em camada, site ou arquivo. Você só escreve em `aux_revisao_p`, `aux_revisao_l` e `aux_revisao_a`. Se o operador quiser a correção, ela é do agente executor, no modo corretor.
2. Flag diz o que está errado e onde. Se há dúvida, escreva como pergunta; não afirme o que não viu.
3. Não descarte sem olhar. Todo descarte leva motivo e vai para o relatório.
4. Só registre como vista a janela ou o trecho que você abriu e olhou.
5. Flags ficam em edição. Use `salvar=True` só se o operador pedir.

## Como chamar

Tudo passa pela ferramenta `execute_code` do servidor MCP do QGIS. As variáveis não persistem entre chamadas; a revisão fica gravada na pasta. Comece **toda** chamada assim:

```python
import sys; sys.path.insert(0, r"<pasta deste arquivo>")
from via_rev import Revisor
r = Revisor(r"<pasta de trabalho da área>")
```

Imprima os retornos com `print`. As funções de ver devolvem o caminho de um PNG: abra e olhe. Erro volta como `{"erro": ...}`. O número escrito em cada via é o `fid`.

## Passos

**1. Preparar.** `r.definir(vias="infra_via_deslocamento_l", imagem="nome da camada", area="aux_moldura_a")`. `area` também aceita `[xmin, ymin, xmax, ymax]` em graus ou `"tela"`. Sem imagem, chame `r.imagem_google()` depois de `definir`. As camadas de revisão são as do banco das vias; se ele não as tiver, `r.criar_camadas_revisao(caminho)` cria um GeoPackage à parte. Se o projeto usa subfases, informe `subfase_id`.

**2. Regras.** `r.verificar()`. O que é erro certo vira flag; o que depende de olhar vai para a triagem.

**3. Fonte.** `r.baixar_osm()` e `r.comparar_fonte()`, ou `r.comparar_fonte(camada, campos={"highway": "...", "name": "...", "ref": "..."})` com uma camada aberta. A fonte só levanta suspeita: ela também erra e fica velha. Sem internet, pule e diga no relatório.

**4. Posição.** `r.medir()` procura linhas fora da via no perfil da imagem. Dá muitos alarmes falsos (sombra, árvore, avenida larga): todos passam pela triagem.

**5. Triagem.** `r.triagem(pagina=1)` mostra nove casos por vez. Para cada um, `r.confirmar(n)` ou `r.confirmar(n, "texto melhor para o corretor")`, ou `r.descartar(n, "motivo")`. Se o quadro não basta, `r.ver(centro=(x, y), lado=100)`.

**6. Varredura da imagem.** As regras não veem tudo. `r.janelas()` divide a área; em cada uma, `r.ver(janela="B2")` e procure:
- rua, alça, faixa de conversão ou estrada de terra sem linha, **mesmo curta e mesmo paralela a outra via** (a fonte não acusa essas);
- linha fora da via, linha sobre casa ou mato, cruzamento ligado no lugar errado;
- viaduto, ponte ou obra que o atributo não diz, e o contrário.

Aponte com `r.apontar("texto", ponto=[px, py], vista="vista_B2")`, ou `linha=[[..], [..]]`, ou `area=[...]`, em pixels da imagem. Depois `r.marcar_vista(["B2"])`.

**7. Atributos.** `r.ver_atributos(pagina)` mostra cada trecho com os valores do banco escritos em cima (t tipo, rv revestimento, fx faixas, pi pistas, ct canteiro). Compare **todos** com a imagem: asfalto marcado como terra, faixas a mais, canteiro que não existe. `r.apontar_atributo(fid, "revestimento", "1 (sem revestimento), mas a imagem mostra asfalto")`. Depois `r.atributos_vistos([fids])`.

**8. Gravar.** `r.gravar_flags()` recusa enquanto houver triagem, janela ou atributo por ver. Se tiver de parar antes, use `mesmo_com_pendencias=True` e diga o que não foi visto. Regravar troca só as flags deste agente que ninguém tratou. O retorno traz `camada_de_vias_intacta`: tem de ser `True`.

**9. Relatar.** Resuma `relatorio_revisao.md`: quantas flags por tipo, as mais graves, as que são dúvida, o que não deu para conferir. `r.situacao()` diz o que falta.

## Que camada usar

Ponto: erro num lugar só (ponta solta, cruzamento) e atributos (no meio da via; os da mesma via se juntam). Linha: a via inteira é o problema (repetida, menor que o mínimo, ziguezague) ou falta uma via. Área: conjunto (pista dupla com dois eixos, quarteirão sem vias).

## Códigos

Vão no campo `observacao`, com o fid da via.

| Código | Erro |
|---|---|
| G01 a G07 | multiparte; vértice duplicado; sem comprimento; laço; ziguezague; ângulo menor que 10°; id repetido |
| R01, R02, R03 | via repetida ou sobreposta; passa do cruzamento; não dividida no cruzamento |
| R04, R05 | não chega à moldura; ponta sem ligação |
| R06, R07, R08 | dividida sem motivo; nós quase juntos; cruzamento sem nó |
| R09 | sem saída ou isolada, menor que 10 mm (250 m) |
| R10 | dois eixos para pistas a menos de 2 mm (50 m) |
| A01, A02 | fora do domínio, vazio ou a preencher; contra as regras oficiais |
| A03, A04, A05 | combinação incoerente; viaduto não informado; diferente dos trechos vizinhos |
| N01, N02 | nome fora do padrão; duas grafias parecidas |
| F01, F02, F03 | falta via; via sem correspondente na fonte; atributo diferente da fonte |
| I01, V01 | linha fora da via na imagem; visto por você |

Rua sem saída com menos de 250 m que não foi extraída está certa: não aponte.
