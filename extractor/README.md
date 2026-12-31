# Extractor

Agentes que extraem feições, uma pasta por subfase da EDGV 3.0 Topo. O mesmo agente atua como executor, na primeira extração, e como corretor, quando recebe os erros marcados na revisão.

| Pasta | Subfase | Situação |
|---|---|---|
| [`orquestrador`](orquestrador/LEIA-ME.md) | Todas: recebe a tarefa do SAP e chama o agente da subfase, 1:25.000 e 1:50.000 | 0.3.0, em teste |
| [`via-deslocamento`](via-deslocamento/LEIA-ME.md) | Via de deslocamento, com viadutos, túneis, dutos e demais transportes, 1:25.000 e 1:50.000 | 0.4.2, em teste |
| [`ferrovia`](ferrovia/LEIA-ME.md) | Ferrovia, com viadutos e túneis, 1:25.000 e 1:50.000 | 0.4.0, em teste |
| [`hidrografia`](hidrografia/LEIA-ME.md) | Hidrografia e curvas de nível, 1:25.000 e 1:50.000 | 0.3.0, em teste |
| [`area-edificada`](area-edificada/LEIA-ME.md) | Área edificada, 1:25.000 e 1:50.000 | 0.6.0, em teste |
| [`vegetacao`](vegetacao/LEIA-ME.md) | Vegetação e terreno sujeito a inundação, 1:25.000 e 1:50.000 | 0.5.0, em teste |
| [`edificacao`](edificacao/LEIA-ME.md) | Edificação, 1:25.000 e 1:50.000 | 0.3.0, em teste |
| [`intersecao`](intersecao/LEIA-ME.md) | Interseção de hidrografia com transporte, 1:25.000 e 1:50.000 | 0.3.0, em teste |
| [`toponimos`](toponimos/LEIA-ME.md) | Localidades e topônimos fisiográficos, 1:25.000 e 1:50.000 | 0.3.0, em teste |
| [`planimetria`](planimetria/LEIA-ME.md) | Planimetria, 1:25.000 e 1:50.000 | 0.3.0, em teste |
| [`limites`](limites/LEIA-ME.md) | Limite especial e legal, área sem dados e ponto de controle, 1:25.000 e 1:50.000 | 0.3.0, em teste |
| [`verificacao-final`](verificacao-final/LEIA-ME.md) | Verificação final, com todas as camadas: cobertura terrestre, regras e pontos cotados, 1:25.000 e 1:50.000 | 0.2.0, em teste |
