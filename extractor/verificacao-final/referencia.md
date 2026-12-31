# Referência: abra só a parte de que precisar

Uma feição é `camada/fid` (`cobter_vegetacao_a/57`). Um problema é um número, que não muda enquanto o problema existir. `desfazer()` volta um passo.

## Como resolver os que mais aparecem
- **C01, buraco:** pode faltar uma lagoa ou um pedaço de área edificada: `prevalece()` ou o agente da subfase.
- **C04, dois centroides no polígono:** um está errado, ou falta o delimitador entre os dois. Depois de juntar blocos, costuma ser um centroide repetido do mesmo tipo: apague um.
- **C07, contorno ao lado da linha:** dê zoom. Se há duas linhas a centímetros uma da outra (via e delimitador), apague a que sobra e só depois aceite a proposta.
- **M01 e M04, menor que o mínimo:** a proposta junta ao vizinho ou apaga. Rua sem saída com nome ou que leva a algo importante: `manter()`.
- **K05, cruzam sem nó:** no mesmo nível, corrija. Um por cima do outro, falta o viaduto no atributo.
- **K09, rio ao contrário:** confira pelas curvas de nível antes de inverter.
- **K10, travessia sem obra:** é do agente `intersecao`.

`corrigir()` sem número leva ponta de linha a até 1 m, divide via no nó, fecha fresta, cobre buraco que tem centroide dentro, cria centroide e delimitador que faltam, tira vértice repetido.

## Pontos cotados
Usa `dsgtools:extractelevationpoints` ("Extract Spot Elevation") com a área, as curvas, as vias, os rios e a água da folha. Recusa se o MDT e as curvas discordam. Descarta e conta o ponto que contradiz a curva, cai na água ou tem cota de curva. `cota_mais_alta` só é Sim quando a área é a moldura inteira. `erros_do_modelo_do_terreno` traz o que a outra rotina do DSGTools achou nas curvas; ponta de curva solta na moldura não é defeito.

## Finalizar
A forma das feições não muda: entram vértices, e coordenadas a até 2 cm uma da outra viram a mesma. Isso toca camadas de todas as subfases; diga ao operador.

## Área grande
Rode sobre o banco já junto, folha por folha, e não em blocos vizinhos: a cobertura tem de fechar entre eles.
