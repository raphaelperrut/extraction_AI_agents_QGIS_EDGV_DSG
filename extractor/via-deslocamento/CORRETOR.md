# Modo corretor: resolver as flags do revisor

Abra a sessão com o banco revisado e a imagem, como em `SKILL.md`, e use as mesmas funções de desenho e atributo.

```python
v.definir(imagem=..., destino="infra_via_deslocamento_l", area=...)
v.carregar_do_destino()     # vias e demais transportes que já estão no banco
v.flags()                   # aux_revisao_p, _l e _a ainda abertas, com o centro e as vias próximas
```

Para cada flag: `v.ver(centro=..., lado=...)`, corrija e `v.fechar_flag(camada, fid, "o que foi feito")`. Olhe só o lugar da flag; não revise o resto. Flags de atributo com a mesma causa podem ser corrigidas juntas. Se discordar, não feche: diga ao operador por quê.

No fim, `v.finalizar_geometria()` e `v.gravar(salvar=True)`. Regravar troca só o que foi carregado; o que já estava no banco e passa da moldura não é cortado.
