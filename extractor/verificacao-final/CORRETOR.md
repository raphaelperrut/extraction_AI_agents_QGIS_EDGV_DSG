# Modo corretor: resolver as flags do revisor

Abra a sessão com o banco revisado e a imagem, como em `SKILL.md`, e use as mesmas funções. Olhe só o lugar da flag; não revise o resto.

```python
v.definir(imagem="...", mdt="...")
v.flags()        # aux_revisao_p, _l e _a ainda abertas
```

Cada flag traz o lugar, o código e a feição. Rode `v.verificar()` e `v.corrigir()`, resolva o resto pela imagem e `v.fechar_flag(camada, fid, "o que foi feito")`. "Confirmar:" no começo é pergunta do revisor: responda olhando. Se discordar, não feche: diga ao operador por quê.

No fim, `v.finalizar(salvar=True)`. Os hectares por tipo só podem mudar onde uma flag pediu.
