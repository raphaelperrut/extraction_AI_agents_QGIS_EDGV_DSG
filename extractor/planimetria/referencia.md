# Referência: abra só a parte de que precisar

Letras: `Q12` proposta, `F3` fonte. Feição leva a letra da classe: `O` ocupação do solo, `X` extração mineral, `U` área de uso específico, `N` fisiográfico natural, `A` corte e aterro, `E` energia, `I` infraestrutura, `V` obstáculo vertical, `P` pista de pouso, `D` duto, `H` hidroviário, `C` cerca e muro. `desfazer()` volta um passo; `excluir(ids, motivo)`.

## Janela
Quadro maior que 600 m esconde torre, quadra e antena: em 1:50.000, amplie onde houver cidade, indústria ou subestação. Campo sem contorno por cima é campo que falta, mesmo com outro desenhado ao lado.

## Energia e obstáculo vertical
- Num teste, metade das torres ficou de fora porque só um sentido da linha foi seguido. Ponto de `linha_de_energia` fora da área é aceito e só dá o rumo. Mover uma torre leva junto o vértice da linha.
- `obstaculo("I18", altura=62, fonte="ANATEL")`: só com 46 m ou mais.

## Fontes
- A origem sai do nome da fonte; se não sair, junte `origem=`. Fonte pior não troca o valor de uma melhor. O que o operador informar vale mais que todas.
- Arquivo local que saiu do Google o programa não reconhece: se souber que é, recuse.
- Dúvida que a imagem não resolve: `consultar_osm("a dúvida", vista="vista_B2")` mostra a referência ao lado da imagem e lista os nomes. Nada é gravado. Nome dali leva `fonte="OpenStreetMap"`. Desenho igual ao de fonte não oficial é recusado.

## Grupos e conferência
- `declarar(["cemiterio", "mineracao"], "16 janelas olhadas: não há")` responde a um grupo sem feição. Opcional: sem isso, o grupo vai para o revisor.
- `justificar("O28", "tipo", "pátio de caminhões visto na imagem")` responde a um "incomum".
- `propor()`, `ver_propostas()`, `aceitar(["Q3"], tipo=201)`, `recusar(["Q5"], "telhado")`.
- `ver_feicoes(pagina=1)`, `tabela_atributos()` e `ficha()` mostram o que foi feito.

## DSGTools
É obrigatório: sem ele, o retorno traz o erro e o trabalho não está pronto. Só feição de planimetria é mexida.
