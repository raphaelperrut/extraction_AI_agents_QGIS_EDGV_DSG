# Referência: abra só a parte de que precisar

Letras: `T3` território, `P12` trecho de limite, `X1` região fora de todos os municípios, `C2` ponto de controle. `situacao()` diz onde você está; `desfazer()` volta um passo; `tipos()` traz classes e códigos.

## O que a EDGV pede

| Caso | EDGV Topo 2.0 | EDGV Topo 1.4 |
|---|---|---|
| Divisa que não corre sobre feição | `delimitador_limite_legal_l`, `delimitador_limite_especial_l` | `llp_limite_legal_l`, `delimitador_limite_especial_l` |
| Divisa sobre rio, margem, via, ferrovia, cerca | **sem delimitador**: a própria feição leva `limite_legal` (1 a 4), `limite_especial` (Sim) e `em_litigio` | a 1.4 não tem esses atributos; a linha é desenhada em cima |
| Dono da face | `centroide_limite_legal_p` (um por nível), `centroide_limite_especial_p` | só o especial |
| Linha da carta e polígonos | `llp_limite_legal_l`, `llp_limite_legal_a`, `llp_limite_especial_a` | `llp_limite_legal_l`, `llp_pais_a`, `llp_unidade_federacao_a`, `llp_limite_especial_a` |
| Área sem dados | `centroide_area_sem_dados_p`, `delimitador_area_sem_dados_l`, `llp_area_sem_dados_a` | igual |
| Marcos | `llp_ponto_controle_p` | igual |

- Limite legal é hierárquico: cada trecho entra uma vez, no nível mais alto.
- Especiais de regimes diferentes podem se sobrepor. Do mesmo tipo, o menor vai só como polígono; o programa avisa.
- `llp_delimitacao_fisica_l` (cerca, muro) é da planimetria; aqui só é marcada.

## Área sem dados
O exterior do Brasil é o caso comum e o programa o fecha. Os outros quem delimita é o operador: trecho sem imagem, nuvem, área não mapeada, acesso proibido. `procurar_sem_imagem()` sugere manchas de cor única; com o acordo dele, `area_sem_dados("nuvem", pontos=[[px, py], ...], vista="vista_...")` ou `camada="desenho_do_operador"`. No exterior, ela começa no limite (padrão); com `sem_dados="margem"`, na margem de lá.

## Fontes
- Onde duas discordam, fica a que manda mais, em qualquer ordem de leitura; a diferença vai para o relatório. Também lê WFS com `url=` e `camada=`.
- População do operador: `identificar("T1", populacao=..., fonte="estimativa IBGE 2025", origem="oficial")`. `origem` aceita também `"operador"`.
- Sem versão digital: `novo_territorio(tipo, nome, fonte, pontos, vista=..., origem=...)`.
- `consultar_osm()` lista o que o OpenStreetMap registra na área e falta no trabalho. Nada entra no banco: peça a fonte oficial.

## Traçado e marcos
- `so(..., alcance=2)` aceita o dobro do desvio, para fonte grosseira. `justificar("T3", "parte do texto", "motivo")` responde a um aviso da validação.
- `pontos_controle(camada="marcos_ibge", campos={"cod_ponto": "nome"}, fixos={...})` e `identificar_ponto("C2", fonte="monografia", ...)`.

## DSGTools
`em_camada_de_outra_subfase`: vértices postos ou tirados em rio, margem ou via que o limite usa; diga ao operador. `conferir(dsgtools=True)` compara os polígonos com os do algoritmo da DSG: só se o operador pedir.

## Área grande
Não precisa de blocos: rode uma vez sobre o banco já junto.
