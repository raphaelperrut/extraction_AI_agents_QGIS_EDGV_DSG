# Área grande em blocos

O número de blocos simultâneos é um **máximo**. Dois vizinhos nunca rodam juntos, nem os que só encostam pelo canto: se só restarem vizinhos, rodam menos.

```
sem_janela.bat blocos criar --plano <pasta> --grade grade.gpkg --campo nome --escala 50000 --simultaneos 2 [--so A01-1,A01-2]
sem_janela.bat blocos ajustar --plano <pasta> --simultaneos 4      muda o máximo (1 a 4) no meio do trabalho
sem_janela.bat blocos situacao --plano <pasta>
sem_janela.bat blocos juntar --plano <pasta> --saida <pasta>\tudo.gpkg
sem_janela.bat ver --pasta <pasta>\ver --banco <pasta>\tudo.gpkg   abre no QGIS, com a imagem dos blocos ao fundo; repetir atualiza (F5 no QGIS)
```

**Quem coordena** cria o plano e mantém até N trabalhadores (subagentes ou terminais), cada um com **um** bloco e contexto limpo. Quando um termina, abre outro. Comece com 2; suba para 4 depois de ver em `sessao.json` o `pico_mb` de cada sessão. Se `abrir` recusar por memória, rode menos. Instrução para cada trabalhador:

> Leia SKILL.md em <esta pasta> e faça um bloco do plano <pasta>, conforme "Um bloco" em BLOCOS.md. Responda em até 8 linhas.

## Um bloco

1. `blocos proximo --plano <pasta>` reserva o bloco. `ESPERE`: peça de novo depois. `ACABOU`: termine.
2. `abrir --pasta <pasta>\<bloco>\sessao --camada <imagem> --camada <pasta>\<bloco>\area.gpkg`. Se faltar memória: `blocos liberar --bloco <bloco>` e termine.
3. Siga `SKILL.md` com `Via(r"<pasta>\<bloco>\tarefa", escala=...)`, `v.criar_banco(r"<pasta>\<bloco>\<bloco>.gpkg")` e `area="area_do_bloco"`. Não esqueça `v.casar_divisa()`.
4. Se `baixar_ibge()` ou `gravar()` responder `PARE`: `fechar --descartar`, `blocos falhou --bloco <bloco> --motivo "IBGE: <erro>"` e termine, sem pegar outro bloco. Quem coordena avisa o operador e não abre novos.
5. `fechar`, depois `blocos pronto --bloco <bloco>`. Se não deu: `blocos falhou --bloco <bloco> --motivo "..."`.

O que vem do IBGE é baixado uma vez, para `<pasta>\fontes_ibge`. `juntar` leva as pontas da divisa ao mesmo ponto, une a linha cortada quando os atributos são iguais e lista em `_divisas.csv` as que não continuam do outro lado. Ele refaz o banco de saída a cada vez e guarda cópia do anterior: correção à mão se faz nos bancos dos blocos ou depois da última junção.
