# Modo corretor: resolver as flags do revisor

Abra a sessão com o banco revisado e a imagem, como em `SKILL.md`, e use as mesmas funções. Olhe só o lugar da flag; não revise o resto.

```python
v.definir(imagem=..., destino="infra_ferrovia_l", area=...)
v.carregar_do_destino()
v.flags()        # aux_revisao_p, _l e _a ainda abertas
```

Para cada flag: veja o local, corrija e `v.fechar_flag(camada, fid, "o que foi feito")`. O número do trecho na flag é o `fid` do banco; `vias_proximas` traz os ids daqui. Se discordar, não feche: diga ao operador por quê.

No fim, `v.finalizar_geometria()` e `v.gravar(salvar=True)`.
