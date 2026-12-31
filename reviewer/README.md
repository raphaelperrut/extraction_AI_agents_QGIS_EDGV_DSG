# Reviewer

Agentes que revisam a extração, uma pasta por subfase da EDGV 3.0 Topo. O revisor marca os erros em uma camada auxiliar; quem corrige é o agente de [`extractor`](../extractor).

| Pasta | Subfase | Situação |
|---|---|---|
| [`orquestrador`](orquestrador/LEIA-ME.md) | Todas: recebe a tarefa de revisão do SAP e chama o revisor da subfase, 1:25.000 e 1:50.000 | 0.3.0, em teste |
| [`via-deslocamento`](via-deslocamento/LEIA-ME.md) | Via de deslocamento, com viadutos, túneis, dutos e demais transportes, 1:25.000 e 1:50.000 | 0.4.1, em teste |
| [`ferrovia`](ferrovia/LEIA-ME.md) | Ferrovia, com viadutos e túneis, 1:25.000 e 1:50.000 | 0.4.0, em teste |
| [`hidrografia`](hidrografia/LEIA-ME.md) | Hidrografia e curvas de nível, 1:25.000 e 1:50.000 | 0.3.0, em teste |
| [`area-edificada`](area-edificada/LEIA-ME.md) | Área edificada, 1:25.000 e 1:50.000 | 0.6.0, em teste |
| [`vegetacao`](vegetacao/LEIA-ME.md) | Vegetação e terreno sujeito a inundação, 1:25.000 e 1:50.000 | 0.5.0, em teste |
| [`edificacao`](edificacao/LEIA-ME.md) | Edificação, 1:25.000 e 1:50.000 | 0.3.0, em teste |
| [`intersecao`](intersecao/LEIA-ME.md) | Interseção de hidrografia com transporte, 1:25.000 e 1:50.000 | 0.3.0, em teste |
| [`toponimos`](toponimos/LEIA-ME.md) | Localidades e topônimos fisiográficos, 1:25.000 e 1:50.000 | 0.3.0, em teste |
| [`planimetria`](planimetria/LEIA-ME.md) | Planimetria, 1:25.000 e 1:50.000 | 0.3.0, em teste |
| [`limites`](limites/LEIA-ME.md) | Limite especial e legal, área sem dados e ponto de controle, 1:25.000 e 1:50.000 | 0.3.0, em teste |
| [`verificacao-final`](verificacao-final/LEIA-ME.md) | Verificação final, com todas as camadas, 1:25.000 e 1:50.000 | 0.2.0, em teste |
