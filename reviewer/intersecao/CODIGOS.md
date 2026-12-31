# Códigos das flags

Vão no campo `observacao`, com a feição.

| Código | Erro |
|---|---|
| G01, G03, G05 | sem geometria; várias partes; `id` vazio ou repetido |
| C01 | cruzamento com água sem ponte, bueiro nem vau |
| C02 | obra sem água embaixo |
| C03, C04 | falta a passagem em nível; passagem fora do lugar, ou onde há viaduto |
| C05 | bueiro que não passa por baixo de nenhuma via |
| C06 | duas obras no mesmo cruzamento |
| C07 | ponta da obra solta |
| C08 | não vai de uma margem à outra, comprida demais ou fora do lugar |
| C09 | bueiro e drenagem em desacordo: linha fora do rio, `em_galeria_bueiro`, divisão |
| C10 | obra na camada errada para a versão da EDGV |
| C11 | falta o vértice comum no cruzamento |
| C12 | viaduto só sobre água: é ponte |
| A01, A02, A03 | vazio, 9999 ou fora do domínio; contra a regra oficial; incomum |
| F01, F02, F03, F04 | a fonte indica obra e não há; outro tipo; outro nome; nome sem apoio |
| I01 | a imagem lembra outro tipo de obra |
| V01 | visto por você |
| Q01 | dúvida que o executor deixou em `observacao` |
