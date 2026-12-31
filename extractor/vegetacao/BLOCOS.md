# Área grande em blocos

O número de blocos simultâneos é um **máximo**. Dois vizinhos nunca rodam juntos, nem os que só encostam pelo canto: se só restarem vizinhos, rodam menos.

```
sem_janela.bat blocos criar --plano <pasta> --grade grade.gpkg --campo nome --escala 50000 --simultaneos 4 --imagem mosaico.tif --insumo insumos.gpkg [--so A01-1,A01-2]
sem_janela.bat blocos ajustar --plano <pasta> --simultaneos 8      muda o máximo (1 a 12) no meio do trabalho
sem_janela.bat blocos situacao --plano <pasta>
sem_janela.bat blocos juntar --plano <pasta> --saida <pasta>\tudo.gpkg
sem_janela.bat ver --pasta <pasta>\ver --banco <pasta>\tudo.gpkg   abre no QGIS, com a imagem dos blocos ao fundo; repetir atualiza (F5 no QGIS)
```

`--insumo` é o banco com vias, ferrovia, hidrografia e área edificada já extraídas; cada bloco recebe só o seu pedaço, em `insumos.gpkg`, e a linha `Abrir:` de `proximo` já o inclui. O banco original não é tocado: vértice que o DSGTools pôs nas camadas de outras subfases fica só no recorte, e o agente de verificação final o repõe.

**Quem coordena** cria o plano e mantém até N trabalhadores (subagentes ou terminais), cada um com **um** bloco e contexto limpo. Quando um termina, abre outro. Cada sessão usa perto de 500 MB; se `abrir` recusar por memória, rode menos. Instrução para cada trabalhador:

> Leia SKILL.md em <esta pasta> e faça um bloco do plano <pasta>, conforme "Um bloco" em BLOCOS.md. Responda em até 8 linhas.

## Um bloco

1. `blocos proximo --plano <pasta>` reserva o bloco e diz como abrir a sessão. `ESPERE`: peça de novo depois. `ACABOU`: termine.
2. `abrir --pasta <pasta>\<bloco>\sessao --camada <imagem> --camada <pasta>\<bloco>\area.gpkg --camada <pasta>\<bloco>\insumos.gpkg`. Se faltar memória: `blocos liberar --bloco <bloco>` e termine.
3. Siga `SKILL.md` com `Vegetacao(r"<pasta>\<bloco>\tarefa", escala=...)`, `criar_banco(r"<pasta>\<bloco>\<bloco>.gpkg")` e `area="area_do_bloco"`. O polígono que passa da divisa continua no vizinho: trate a borda do bloco como moldura e não desenhe delimitador nela. Mancha pequena que toca a borda não se absorve: pode passar do mínimo do outro lado. Se houver vizinho pronto, `v.pontos_da_divisa()` dá onde os delimitadores dele chegam: comece o seu ali.
4. Na dúvida entre dois tipos junto à divisa, registre `v.duvida(...)`: o vizinho pode ter escolhido o outro.
5. `fechar`, depois `blocos pronto --bloco <bloco>`. Se não deu: `blocos falhou --bloco <bloco> --motivo "..."`; bloco sem nenhuma feição: `--motivo "sem feição"`.

`juntar` emenda os delimitadores e une os polígonos de mesmo tipo cortados na divisa. O polígono unido pode ficar com um centroide de cada bloco: o agente de verificação final acerta. Ele refaz o banco de saída a cada vez e guarda cópia do anterior: correção à mão se faz nos bancos dos blocos ou depois da última junção.
