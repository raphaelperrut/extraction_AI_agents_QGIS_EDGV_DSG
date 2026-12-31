# Códigos das flags

Vão no campo `observacao`, com o fid do trecho.

| Código | Erro |
|---|---|
| G01 a G05, G07 | multiparte; vértice duplicado; sem comprimento; laço; ziguezague; id repetido |
| G06, G08 | bico; quebra acima de 12° num vértice |
| R01, R02, R03 | linha repetida ou sobreposta; passa do entroncamento; não dividida nele |
| R04, R05, R12 | não chega à moldura; ponta sem ligação; ponta solta no meio da área |
| R06, R07, R08 | dividida sem motivo; nós quase juntos; cruzamento sem nó, ponte nem túnel |
| R09 | ramal ou linha isolada menor que 10 mm (250 m) |
| R10 | linhas a menos de 2 mm (50 m), que deviam ser uma só com `nr_linhas` |
| R11 | ramal sai com mais de 25° de quebra |
| A01, A02 | fora do domínio, vazio ou a preencher; contra as regras oficiais |
| A03, A04 | combinação incoerente; ponte onde devia ser viaduto |
| A07 | material do viaduto, ponte ou túnel não aplicável ou desconhecido |
| A05, A06 | diferente dos trechos vizinhos; muda no meio da linha, sem entroncamento |
| N01, N02, N03 | nome fora do padrão; duas grafias parecidas; empresa fora da lista |
| F01, F02 | falta ferrovia; linha sem correspondente na fonte |
| F03, F04 | atributo diferente da fonte mais forte, inclusive o nome do viaduto; viaduto, ponte ou túnel que falta |
| F08, F09 | tipo de obra errado (viaduto, ponte, túnel); ponta do viaduto ou túnel fora do lugar |
| F10, F11 | viaduto, ponte ou túnel que a fonte não tem; cruzamento com via sem obra |
| **F05**, F06, F07 | **planejada, ainda não construída**; em construção; desativada, sem trilhos |
| **F12** | traçado igual ao do OpenStreetMap: foi copiado, redesenhar sobre a imagem (só depois de uma consulta) |
| I01, I02, V01 | linha fora dos trilhos; ponta de viaduto ou túnel fora do lugar na imagem; visto por você |
| Q01 | dúvida que o executor deixou em `observacao` |
