# Modo corretor: resolver as flags do revisor

Abra a sessão com o banco revisado e a imagem, como em `SKILL.md`, e use as mesmas funções. Olhe só o lugar da flag; não revise o resto.

```python
p.definir(imagem=..., area=..., banco=...)     # traz as feições do banco
p.carregar_do_destino()                        # só se a pasta já tinha trabalho
p.flags()                                      # aux_revisao_p, _l e _a ainda abertas
```

Cada flag traz a posição, a feição citada e as mais próximas. Corrija e `p.fechar_flag(camada, fid, "o que foi feito")`. Se discordar, não feche: diga ao operador por quê.

- "Não há isto aqui": olhe antes de excluir.
- Dois pontos no mesmo lugar: apague o que está fora da linha, não o que está nela.
- Linha que dobra: refaça com `corrigir()`, vértices em ordem.
- Feição de várias partes: `corrigir()` a deixa simples.
- `id` repetido: a cópia recebe um novo ao gravar.
- O que você não tocar não muda no banco. A contagem só pode mudar onde uma flag pediu.

No fim, `p.gravar(salvar=True)`.
