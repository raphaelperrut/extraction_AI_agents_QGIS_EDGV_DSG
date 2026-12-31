# Modo corretor: resolver as flags do revisor

Abra a sessão com o banco revisado e a imagem, como em `SKILL.md`, e use as mesmas funções. Olhe só o lugar da flag; não revise o resto.

```python
e.definir(imagem=..., area=..., banco=...)
e.carregar_do_destino()
e.flags()        # aux_revisao_p, _l e _a ainda abertas
```

Cada flag traz a posição e as edificações mais próximas. Corrija e `e.fechar_flag(camada, fid, "o que foi feito")`. Se discordar, não feche: diga ao operador por quê.

- "Não há construção aqui": olhe antes de excluir; o prédio pode estar sob árvores.
- "Telhado sem edificação": `marcar()` ou `desenhar()`.
- Feição de várias partes: `corrigir()` com a posição certa a deixa simples; a outra parte, se for prédio, entra com `marcar()`.
- `id` repetido: a cópia recebe um novo ao gravar.
- O que você não tocar não muda no banco. A contagem só pode mudar onde uma flag pediu.

No fim, `e.gravar(salvar=True)` e `e.conferencia_final(salvar=True)`.
