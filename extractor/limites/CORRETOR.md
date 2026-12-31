# Modo corretor: resolver as flags do revisor

Abra a sessão com o banco revisado e a imagem, como em `SKILL.md`, e use as mesmas funções. Olhe só o lugar da flag; não revise o resto.

```python
t.definir(imagem=..., area=...)
t.carregar_do_destino()   # numa pasta nova
t.flags()                 # aux_revisao_p, _l e _a ainda abertas, com o que há por perto
```

- Buraco ou ponta solta: `t.tracar([[x1, y1], [x2, y2]], "legal", nivel=3)`.
- Feição sem a marca: `t.tracar(pontos, "legal", nivel=1, sobre="H")`.
- Nível errado: `t.identificar("P20", nivel=3)`.
- Centroide que falta, em cima da linha ou na face errada: `t.face([[x, y]], "T9")`, com um ponto dentro da face certa.
- Nome, tipo ou geocódigo: `t.identificar("T5", nome="...", fonte="...", origem="oficial")`.
- População: `t.censo()` acerta todos os municípios pelo Censo 2022.
- Território inventado: `t.recusar("T8", "motivo")` e `t.apagar()` do contorno que sobrou.
- Território que falta: `t.fontes()`, `t.aceitar()`, `t.limites()`; só acrescenta o novo.
- Centroide repetido, polígono ausente ou diferente, linha da carta errada: `gravar()` já refaz.

Depois, `t.validar()`, `t.gravar(salvar=True)` e `t.fechar_flag(camada, fid, "o que foi feito")`. Se discordar, não feche: diga ao operador por quê. Um erro pode esconder outro no mesmo lugar: sugira nova revisão.
