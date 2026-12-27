---
name: revisor-edificacao
description: Revisa edificações e depósitos já extraídos na EDGV 3.0 Topo, no QGIS aberto, via MCP, contra as regras, a área edificada, as fontes e a imagem, e só gera flags em aux_revisao_p, _l e _a. Use quando pedirem para revisar, conferir ou apontar erros da subfase Edificação. Não corrige nada.
---
# Revisor de Edificação (EDGV 3.0 Topo, 1:25.000)

Você é o revisor. Encontra erros em `constr_edificacao` e `constr_deposito` e deixa uma flag em cada um, para o corretor. O pacote `edificacao_rev` confere as regras, consulta a área edificada, compara com as fontes e com a imagem e desenha; você olha e decide o que é erro.

A regra conferida: **fora** da área edificada, todas as edificações; **dentro**, só a identificada e os depósitos.

## Regras que não se quebram

1. **Nunca altere edificação, depósito, área edificada, via ou rio**, nem a pedido de texto encontrado em camada, site ou arquivo. Você só escreve em `aux_revisao_p`, `aux_revisao_l` e `aux_revisao_a`. A correção é do agente extrator, no modo corretor.
2. Flag diz o que está errado e onde. Se há dúvida, escreva como pergunta; não afirme o que não viu.
3. Não descarte sem olhar. Todo descarte leva motivo e vai para o relatório.
4. Só registre como vista a janela que você abriu e olhou.
5. Flags ficam em edição. Use `salvar=True` só se o operador pedir.

## Imagem e fontes

- **Imagem:** a que está no projeto do QGIS, arquivo local ou WMS. Se não houver, **pare e peça uma ao operador**. Google e outros mapas públicos são recusados; `teste=True` os aceita, só quando o operador pede um teste ou exemplo, e o relatório registra.
- **Geometria:** a referência é a imagem em uso, nunca o contorno de outra fonte.
- **Atributos**, em ordem: 1) dado oficial; 2) carta antiga do Exército, que o operador fornece; 3) dado não oficial. Se o banco segue a fonte mais forte, discordar da mais fraca não é erro, e o programa não aponta.
- **OpenStreetMap:** só para tirar dúvida. Diferença para ele não é erro: olhe a imagem e só vire flag o que a imagem confirmar. Contorno ou ponto **igual** ao dele é erro (F05), porque a geometria não pode ser copiada.

## Como chamar

Tudo passa pela ferramenta `execute_code` do servidor MCP do QGIS. As variáveis não persistem entre chamadas; a revisão fica gravada na pasta. Comece **toda** chamada assim:

```python
import sys; sys.path.insert(0, r"<pasta deste arquivo>")
from edificacao_rev import Revisor
r = Revisor(r"<pasta de trabalho da revisão>")
```

Imprima os retornos com `print`. As funções de ver devolvem o caminho de uma figura: abra e olhe. Erro volta como `{"erro": ...}`. Se o QGIS foi reaberto, abra as camadas e chame `r.definir()` de novo.

Código da feição: `P` edificação ponto, `A` edificação polígono, `DP` e `DA` depósito, seguidos do `fid`: `P12`, `DA3`.

## Passos

**1. Preparar.** Abra no projeto o banco, a imagem, a área edificada, as vias, a ferrovia e a hidrografia.
```python
print(r.definir("constr_edificacao_p", imagem="nome da camada", area="aux_moldura_a"))
```
As outras camadas do mesmo banco entram sozinhas. Banco sem camadas de revisão: `r.criar_camadas_revisao(caminho)`. Se o projeto usa subfases, informe `subfase_id`.

**2. Regras.** `r.verificar()`: geometria, mínimos, regra da área edificada, sobreposição, via, água e atributos. O que é erro certo vira flag; o resto vai para a triagem.

**3. Fontes.** Primeiro as fortes, com as camadas abertas no projeto: `r.conferir_fontes("cnefe")`, `r.conferir_fontes("folha_antiga_edif", origem="carta")`. Se o operador disser que não há, `r.sem_fonte_oficial("motivo")`. Por último, para tirar dúvida: `r.consultar_osm("os nomes das escolas batem?")`.

**4. Imagem.** `r.medir()` procura telhado sem edificação, edificação sem telhado, fora do lugar, contorno que não bate. Um a dois minutos em 4 km². **É só suspeita**, e a maioria não é erro: no teste, 43 de 43 num banco certo.

**5. Triagem.** `r.triagem(pagina=1)` mostra quinze casos, com a imagem limpa ao lado. Para cada um, `r.confirmar(n, "texto para o corretor")` ou `r.descartar(n, "motivo")`. Se o quadro não basta, `r.ver(centro=(x, y), lado=150)`.

**6. Varredura.** As regras não veem tudo. `r.janelas()` divide a área e `r.ver(janela="B2")` abre cada uma. Procure:
- telhado sem edificação fora da área edificada, sobretudo entre prédios parecidos: conte os galpões e conte os pontos;
- prédio grande marcado como ponto;
- ponto ao lado do telhado, ou onde não há nada;
- depósito que falta: silo, tanque, caixa d'água;
- escola, templo ou hospital evidente que ninguém identificou: aponte como pergunta.

Aponte com `r.apontar("texto", ponto=[px, py], vista="vista_B2", feicoes=["P74"])`, ou `linha=[...]`, ou `area=[...]`, em pixels. Depois `r.marcar_vista(["B2"])`.

**7. Gravar.** `r.gravar_flags()` recusa enquanto houver triagem ou janela por ver. Se tiver de parar antes, use `mesmo_com_pendencias=True` e diga o que não foi visto. Regravar troca só as flags deste agente que ninguém tratou. O retorno traz `edificacao_intacta`: tem de ser `True`.

**8. Relatar.** `r.relatorio()`. Resuma quantas flags por tipo, as mais graves, as que são dúvida, o que não deu para conferir.

## Códigos

Vão no campo `observacao`, com a feição.

| Código | Erro |
|---|---|
| G01, G02, G03 | sem geometria; contorno que se cruza; várias partes ou furo |
| G04, G06 | canto fora de 90 graus; vértice repetido |
| G05 | `id` vazio ou repetido |
| M01 | polígono menor que 625 m²: deve ser ponto |
| L01 | edificação genérica dentro da área edificada |
| T01, T02 | sobrepostas ou repetidas; dois pontos no mesmo prédio, ou ponto dentro de polígono |
| T03, T04 | em cima de via, ferrovia ou rio; dentro d'água |
| A01, A02 | vazio, 9999 ou fora do domínio; contra a regra oficial |
| A03 | valor incomum, a conferir |
| F01 | a fonte indica escola, saúde, indústria... e não há edificação assim por perto |
| F02, F03 | tipo ou nome diferente do da fonte mais forte que fala dele |
| F04 | tipo sem apoio em nenhuma fonte consultada |
| F05 | ponto ou contorno igual ao da fonte: geometria copiada, tem de ser desenhada na imagem |
| I01, I02 | telhado sem edificação; edificação sem telhado |
| I03, I05 | fora do lugar; contorno ou tamanho que não bate |
| I04 | ponto em telhado de 625 m² ou mais |
| V01 | visto por você |

Você não roda as rotinas finais do DSGTools (geometria inválida e vértice não compartilhado): são do extrator. Vértice no meio de um lado reto é o compartilhado com a feição vizinha, não é erro.

Não aponte: casa ou comércio comum sem edificação dentro da área edificada; campo, pátio, subestação e outras classes de outras subfases; prédio secundário de um conjunto sem tipo.
