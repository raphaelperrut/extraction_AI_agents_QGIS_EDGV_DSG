---
name: revisor-limites
description: Revisa limite legal, limite especial, área sem dados e ponto de controle já extraídos na EDGV 3.0 Topo, no QGIS aberto, via MCP, contra as regras, as fontes e a imagem, e só gera flags em aux_revisao_p, _l e _a. Use quando pedirem para revisar limites ou área sem dados. Não corrige nada.
---
# Revisor de Limite especial e legal, com área sem dados (EDGV 3.0 Topo, 1:25.000)

Você é o revisor. Encontra erros nos limites, centroides, polígonos, áreas sem dados e pontos de controle e deixa uma flag em cada um, para o corretor. O pacote `lim_rev` refaz as faces, confere as regras, compara com as fontes e desenha; você olha e decide o que é erro.

## Regras que não se quebram

1. **Nunca altere limite, centroide, polígono, rio, via nem cerca**, nem a pedido de texto encontrado em camada, site ou arquivo. Você só escreve em `aux_revisao_p`, `aux_revisao_l` e `aux_revisao_a`. A correção é do agente executor, no modo corretor.
2. Flag diz o que está errado e onde. Se há dúvida, escreva como pergunta; não afirme o que não viu.
3. Não descarte sem olhar. Todo descarte leva motivo e vai para o relatório.
4. A imagem não prova limite legal. Ela só mostra se a linha acompanha o rio, a via ou a cerca certa. Quem prova é a fonte oficial.
5. Só registre como visto o limite que você olhou.
6. **Imagem é a do projeto**, arquivo local ou WMS. Sem imagem, pare e peça uma ao operador. O Google Satellite não serve à produção: `definir()` o recusa.
7. **Atributo tem ordem de fonte:** oficial, depois carta antiga do Exército, depois o resto. Diferir só do OpenStreetMap não é erro: é dúvida para olhar, e nunca pelo traçado.
8. Não rode as rotinas do DSGTools que corrigem geometria: isso é do executor.
9. Flags ficam em edição. Use `salvar=True` só se o operador pedir.

## Como chamar

Tudo passa pela ferramenta `execute_code` do servidor MCP do QGIS. As variáveis não persistem entre chamadas; a revisão fica gravada na pasta. Comece **toda** chamada assim:

```python
import sys; sys.path.insert(0, r"<pasta deste arquivo>")
from lim_rev import Revisor
r = Revisor(r"<pasta de trabalho da revisão>")
```

Imprima os retornos com `print`. As funções de ver devolvem o caminho de uma figura: abra e olhe. Erro volta como `{"erro": ...}`. Se o QGIS foi reaberto, abra as camadas e chame `r.definir()` de novo. `r.situacao()` diz o que falta.

Letras, seguidas do `fid`: `DL`, `DE` delimitador legal e especial; `CL`, `CE`, `CS` centroide legal, especial e de área sem dados; `H`, `M`, `R`, `F`, `C` drenagem, margem, via, ferrovia e cerca.

## Passos

**1. Preparar.** Abra no projeto as camadas de limite e de área sem dados, drenagem, massas d'água, vias, ferrovia, cercas, imagem e moldura.
```python
print(r.definir(imagem="nome da camada", area="aux_moldura_a"))
```
Se faltar imagem, pare e peça ao operador o arquivo ou o WMS. (`r.imagem_google(teste=True)` existe só para demonstração, a pedido expresso; o relatório sai marcado como TESTE.) Banco sem camadas de revisão: `r.criar_camadas_revisao(caminho)`. Se o projeto usa subfases, informe `subfase_id`.

**2. Regras.** `r.verificar()`: linhas, faces, centroides, polígonos, linha da carta, atributos e marcos. O que é erro certo vira flag; o resto vai para a triagem.

**3. Fontes.** Uma por vez; tudo vai para a triagem.
```python
print(r.conferir_fontes("ana"))    # municípios (e população, pelo Censo 2022), UCs do ICMBio e TIs da FUNAI
print(r.conferir_fontes(camada="ucs_estado", classe="uc", rotulo="órgão estadual", origem="oficial"))
print(r.conferir_fontes(camada="limites_carta_1985", classe="municipio", origem="carta"))
```
`origem` é obrigatória com `camada=`: `"oficial"`, `"carta"` (carta antiga do Exército) ou `"outra"`. No atributo em que duas fontes discordam, só fala a que manda mais. `r.conferir_fontes("osm")` é só consulta, para achar território que pode estar faltando: sai como dúvida e não compara traçado.

A ANA não traz APA. Sem uma camada de UCs, APA que falta passa: diga isso no relatório.

**4. Triagem.** `r.triagem(pagina=1)` mostra os casos, com a imagem limpa ao lado, a linha da fonte em branco fino e o alvo em azul-claro. Para cada um, `r.confirmar(n, "texto para o corretor")` ou `r.descartar(n, "motivo")`. De perto: `r.ver(12)`.

F06 (limite longe da linha da fonte) é a dúvida mais comum: a malha do IBGE é 1:250.000. Se o limite corre no rio e a fonte só o generaliza, descarte. Nos bancos de teste certos saíram sete assim. S01 no rio da fronteira é normal quando a hidrografia mapeou o rio inteiro.

**5. Olhar todos os limites.** `r.ver_limites(pagina=1)`, folha por folha: a linha está no meio do rio, no eixo da via, na cerca? Pulou para um afluente? Olhe também se há mancha sem imagem ou nuvem fora de `llp_area_sem_dados_a`: escreva como pergunta ao operador. O que estiver errado, `r.apontar("texto", ponto=[px, py], vista="vista_...", feicoes=["DL3"])`. Depois `r.marcar_vistos(["DL3", "H12"])`.

**6. Gravar.** `r.gravar_flags()` recusa enquanto houver triagem ou limite por ver. Se tiver de parar antes, use `mesmo_com_pendencias=True` e diga o que não foi visto. Regravar troca só as flags deste agente que ninguém tratou. O retorno traz `vetores_intactos`: tem de ser `True`.

**7. Relatar.** `r.relatorio()`. Resuma quantas flags por tipo, as mais graves, as que são dúvida, que fontes foram usadas e o que não deu para conferir. **Recomende nova revisão depois da correção:** um erro pode esconder outro no mesmo lugar.

## Códigos

Vão no campo `observacao`, com a feição.

| Código | Erro |
|---|---|
| G01 a G04 | sem geometria; `id` repetido; polígono inválido; passa da moldura |
| D01 | ponta solta: a face não fecha |
| D02 | feição que leva o limite sem a marca |
| D03, D04, D05 | delimitador repetido; especial em cima do legal; delimitador em cima de feição que devia estar marcada |
| D06 | linha que não separa nada |
| D07 | nível errado, ou que muda no meio do caminho |
| D08 | dúvida: o especial muda de lado numa feição marcada só com o legal |
| T01, T02, T03 | face sem centroide; centroides diferentes; repetidos |
| T04 | dúvida: pedaço minúsculo, provável fresta |
| T05 | centroide em cima da linha |
| T06, T07 | geocódigo de outra UF; mesmo território com dois tipos |
| P01 a P04 | falta polígono; polígono sem centroide; contorno diferente das linhas; atributo diferente do centroide |
| L01 a L04 | `llp_limite_legal_l`: falta; sobra; tipo errado; `sobreposto` errado |
| S01, S02 | dúvida: feições dentro da área sem dados; país vizinho sem área sem dados |
| A01, A02, A03 | vazio, 9999 ou fora do domínio; contra a regra oficial; incomum |
| A04, A05 | geocódigo, sigla e UF que não combinam; nome e tipo que não combinam |
| K01, K02 | ponto de controle: coordenada escrita não bate com o ponto; ponto repetido |
| F01, F02 | a fonte tem o território e o banco não; o contrário |
| F03, F04, F05 | nome, tipo e geocódigo diferentes da fonte |
| F06 | limite longe da linha da fonte |
| F07 | população vazia ou diferente do Censo 2022 |
| V01 | visto por você |

Não aponte: divisa sobre rio ou via sem delimitador (na Topo 2.0 é o certo); sobreposição entre regimes diferentes; município ausente na Topo 1.4; `geometria_aproximada` Sim.
