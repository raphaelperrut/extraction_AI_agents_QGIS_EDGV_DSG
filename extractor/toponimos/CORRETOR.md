# Modo corretor: resolver as flags do revisor

Abra a sessão com o banco revisado e a imagem, como em `SKILL.md`, e use as mesmas funções. Olhe só o lugar da flag; não revise o resto.

```python
t.definir(imagem=..., area=..., banco=...)
t.carregar_do_destino()
t.flags()        # aux_revisao_p, _l e _a ainda abertas; alvo diz de que topônimo é
```

Corrija com `identificar()`, `mover()`, `criar()` ou `excluir()` e `t.fechar_flag(camada, fid, "o que foi feito")`. Se discordar, não feche: diga ao operador por quê.

- "Nenhuma fonte lida traz este nome": não exclua sem olhar as fontes; pode ter vindo da reambulação.
- "Não está no banco": se a flag diz que há um topônimo sem nome ali, dê o nome a ele em vez de criar outro.
- Feição com dois pontos: `mover()` para o certo a deixa com um só.
- `id` repetido: a cópia recebe outro ao gravar.
- "A fonte anotada é só de consulta": ache o nome em fonte oficial ou na carta e troque com `identificar(..., fonte=...)`; se nenhuma traz, avise o operador.
- O que você não tocar não muda no banco.

No fim, `t.gravar(salvar=True)`.
