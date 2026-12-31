# Modo corretor: resolver as flags do revisor

Abra a sessão com o banco revisado e a imagem, como em `SKILL.md`, e use as mesmas funções. Olhe só o lugar da flag; não revise o resto.

```python
e.definir(imagem=..., area=..., banco=...)
e.carregar_do_destino()   # reconhece banco com áreas unidas ou com um centroide por quadra
e.flags()                 # aux_revisao_p, _l e _a ainda abertas
```

Cada flag traz a posição, as faces e os delimitadores próximos. Corrija e `e.fechar_flag(camada, fid, "o que foi feito")`. Se discordar, não feche: diga ao operador por quê.

- Ao mudar um delimitador, as faces ao lado podem voltar a ficar por decidir: decida-as antes de `limpar()`.
- Só parte da face é edificada: falta um delimitador. Desenhe-o, não marque a face inteira.
- O contorno só pode mudar onde uma flag pediu.

No fim, `e.furos()`, `e.passagens()`, `e.limpar()` e `e.gravar(salvar=True)`.
