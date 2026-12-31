# Modo corretor: resolver as flags do revisor

Abra a sessão com o banco revisado e a imagem, como em `SKILL.md`, e use as mesmas funções. Olhe só o lugar da flag; não revise o resto.

```python
v.definir(imagem=..., area=..., banco=...)
v.carregar_do_destino()
v.flags()        # aux_revisao_p, _l e _a ainda abertas
```

Cada flag traz a posição, a face e o delimitador mais próximo. Corrija e `v.fechar_flag(camada, fid, "o que foi feito")`. Se discordar, não feche: diga ao operador por quê.

- Limite fora do lugar: desenhe o novo com `delimitar()`, diga o tipo da face nova e use `limpar()` para tirar o velho.
- Ao mudar um delimitador, as faces ao lado podem voltar a ficar por decidir: decida-as antes de `limpar()`.
- P05, polígono fechado pela curva de nível: desenhe o delimitador ali, pela imagem, e diga o tipo dos dois lados.
- Dois centroides de tipos diferentes no polígono: olhe a imagem antes de apagar um. Pode faltar o delimitador.
- TSI: falta sobre brejo, sobreposição, polígono partido, água dentro e `visivel` vazio se resolvem sozinhos ao carregar e gravar. O que sobra fora do brejo aparece como `T`: mantenha com fonte ou `excluir_tsi()`.
- `sujeito_inundacao` Sim sem fonte: volte a Não com `v.tipo([id], mesmo_tipo, "sem fonte", 2)`, senão o polígono inteiro vira TSI.
- Os hectares por tipo só podem mudar onde uma flag pediu.

No fim, `v.gravar(salvar=True)`.
