# Modo corretor: resolver as flags do revisor

Abra a sessão com o banco revisado e a imagem, como em `SKILL.md`, e use as mesmas funções. Olhe só o lugar da flag; não revise o resto.

Cada flag traz a feição e o `fid` em `observacao`. Primeiro o que se acerta direto na feição, depois as obras:

```python
t.definir(imagem=..., area=...)
t.ligar("infra_via_deslocamento_l", 40, "ponta solta")              # leva a ponta até a vizinha
t.limpar("infra_via_deslocamento_l", 272, "não há obra")            # sobra de atributo; em_galeria vazio; linha sem geometria
t.carregar_do_destino()
t.flags()                # aux_revisao_p, _l e _a ainda abertas
```

- Falta obra, tipo trocado, vértice que falta, drenagem não dividida: `ponte()`, `bueiro()` ou `vau()` no cruzamento; a obra velha dali sai.
- Obra repetida, inventada ou fora do lugar: `excluir("O3", "motivo")` e, se for o caso, refaça no cruzamento.
- Nome ou material: `identificar()`; `nome=""` apaga.
- A flag pode ser do rio ou da via: não corrija aqui, avise.

Feito, `t.fechar_flag(camada, fid, "o que foi feito")`. Se discordar, não feche: diga ao operador por quê. No fim, `t.validar()` e `t.gravar(salvar=True)`.
