# Área grande em blocos

O número de blocos simultâneos é um **máximo**. Dois vizinhos nunca rodam juntos, nem os que só encostam pelo canto: se só restarem vizinhos, rodam menos.

```
sem_janela.bat blocos criar --plano <pasta> --grade grade.gpkg --campo nome --escala 50000 --simultaneos 4 --imagem mosaico.tif [--so A01-1,A01-2]
sem_janela.bat blocos ajustar --plano <pasta> --simultaneos 8      muda o máximo (1 a 12) no meio do trabalho
sem_janela.bat blocos situacao --plano <pasta>
sem_janela.bat blocos juntar --plano <pasta> --saida <pasta>\tudo.gpkg
sem_janela.bat ver --pasta <pasta>\ver --banco <pasta>\tudo.gpkg   abre no QGIS, com a imagem dos blocos ao fundo; repetir atualiza (F5 no QGIS)
```

## Método padrão

Depois de criar o plano, faça os blocos por programa, com duas ou três perguntas curtas ao Claude por bloco:

```
padrao.bat classificar --plano <pasta>                    rural, mista ou urbana, pelos endereços do Censo 2022; não gasta tokens
padrao.bat rodar --plano <pasta> [--so A01-1] [--teto 15]      faz os blocos, em paralelo, nunca vizinhos; para no teto em dólares
padrao.bat resumo --plano <pasta>                         vias, quilômetros, dúvidas, tokens e custo por bloco
```

`classificar` divide em quatro (A01-1-NO, -NE, -SO, -SE) o bloco com cidade maior que 6 km², para as figuras caberem nas perguntas, e classifica cada quarto. `--so A01-1` vale para os quartos dele, e `juntar` emenda tudo.

**Método completo** (o modelo desenha e preenche tudo; gasta muito mais): `padrao.bat classificar --plano <pasta> --metodo completo`, ou não classifique; siga a seção abaixo. Para um bloco só: `sem_janela.bat blocos liberar --plano <pasta> --bloco A01-1`, e o trabalhador chama `v.escolher_metodo("completo")`.

`padrao.bat rodar` precisa do comando `claude` com a conta ligada. Sem ele (Codex, por exemplo), libere os blocos e cada trabalhador segue a seção "Área rural" ou "Área urbana ou mista" do `SKILL.md`.

## Blocos com o modelo desenhando

**Quem coordena** cria o plano e mantém até N trabalhadores (subagentes ou terminais), cada um com **um** bloco e contexto limpo. Quando um termina, abre outro. Cada sessão usa perto de 500 MB; se `abrir` recusar por memória, rode menos. Instrução para cada trabalhador:

> Leia SKILL.md em <esta pasta> e faça um bloco do plano <pasta>, conforme "Um bloco" em BLOCOS.md. Responda em até 8 linhas.

## Um bloco

1. `blocos proximo --plano <pasta>` reserva o bloco e diz como abrir a sessão. `ESPERE`: peça de novo depois. `ACABOU`: termine.
2. `abrir --pasta <pasta>\<bloco>\sessao --camada <imagem> --camada <pasta>\<bloco>\area.gpkg`. Se faltar memória: `blocos liberar --bloco <bloco>` e termine.
3. Siga `SKILL.md` com `Via(r"<pasta>\<bloco>\tarefa", escala=...)`, `criar_banco(r"<pasta>\<bloco>\<bloco>.gpkg")` e `area="area_do_bloco"`. Se algum vizinho já está pronto, `v.casar_divisa()` é obrigatório.
4. Se `baixar_ibge()` ou `gravar()` responder `PARE`: `fechar --descartar`, `blocos falhou --bloco <bloco> --motivo "IBGE: <erro>"` e termine, sem pegar outro bloco. Quem coordena avisa o operador e não abre novos. O que vem do IBGE é baixado uma vez, para `<pasta>\fontes_ibge`.
5. `fechar`, depois `blocos pronto --bloco <bloco>`. Se não deu: `blocos falhou --bloco <bloco> --motivo "..."`; bloco sem nenhuma feição: `--motivo "sem feição"`.

`juntar` leva as pontas da divisa ao mesmo ponto, une a linha cortada quando os atributos são iguais, avisa da rodovia que muda de atributo de um bloco para outro e lista em `_divisas.csv` as pontas que não continuam do outro lado. Ele refaz o banco de saída a cada vez e guarda cópia do anterior: correção à mão se faz nos bancos dos blocos ou depois da última junção.
