# Modo corretor: resolver as flags do revisor

Abra a sessão com o banco revisado e a imagem, como em `SKILL.md`, e use as mesmas funções. Olhe só o lugar da flag; não revise o resto.

```python
h.definir(imagem=..., area=..., banco=...)
h.usar_mdt(...)
h.carregar_do_destino()
h.flags()        # aux_revisao_p, _l e _a ainda abertas
```

Para cada flag: veja o local, corrija e `h.fechar_flag(camada, fid, "o que foi feito")`. Se discordar, não feche: diga ao operador por quê. Flag de curva de nível: `h.usar_curvas()` se as curvas são do banco; só refaça com autorização.

No fim, o passo 5 de `SKILL.md`, só no que a correção mudou, e `h.gravar(salvar=True)`.
