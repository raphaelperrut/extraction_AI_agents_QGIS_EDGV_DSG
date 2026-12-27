# Agente revisor de Planimetria

Versão 0.2.0, 27/12/2026. Em teste.

Agente de IA que revisa a subfase **Planimetria** na EDGV 3.0 Topo, para 1:25.000, com o QGIS aberto. Ele **não corrige nada**: cria flags em `aux_revisao_p`, `aux_revisao_l` e `aux_revisao_a`, com a descrição do erro, para o corretor resolver. Confere geometria, mínimos, atributos, a rede de energia, as fontes e o que a imagem mostra. Não usa aprendizado de máquina: um modelo que enxerga imagens (Claude, Codex ou outro) decide, e o código em Python do QGIS mede e desenha.

## Imagem e fontes

- **Imagem:** use a imagem que está no projeto do QGIS, arquivo local ou WMS. O Google Satellite serve só para teste e exemplo, nunca para produção: o programa o recusa, a não ser num teste declarado, que o relatório registra.
- **Geometria:** é sempre a da imagem em uso.
- **Atributos**, em ordem de prioridade: 1) dados oficiais (IBGE, DNIT, ANA, ANEEL, ANM, ANAC e outros órgãos); 2) cartas antigas do Exército, que o operador fornece; 3) dados não oficiais, como o OpenStreetMap e o Google Buildings.
- **OpenStreetMap:** só para consulta, para tirar dúvida, por causa da licença. Nenhuma geometria dele é copiada, nem ajustada: geometria copiada dele vira flag (K01), para ser redesenhada pela imagem. Diferir do OpenStreetMap não é erro: é dúvida para olhar na imagem.
- **DSGTools:** o revisor não roda as rotinas dele nem altera feições. Quem roda e corrige é o executor.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente e lista dos códigos |
| `AGENTS.md` | entrada para o Codex e outros |
| `plan_rev/` | ferramentas (Python do QGIS, sem instalar nada) |
| `plan_rev/dados/` | atributos, domínios, regras oficiais e parâmetros |
| `testes/teste_sintetico.py` | teste sem internet; usa a pasta criada pelo teste do executor |
| `testes/erros_de_teste.py` | insere 41 tipos de erro numa cópia de um banco e confere as flags com o gabarito |

## Instalar

1. QGIS 4 (testado no 4.4.1).
2. No QGIS: Complementos > Gerenciar e instalar complementos > **QGIS MCP** (de nkarasiak; os agentes anteriores usaram o 0.16.4). Clique em Start Server; a porta padrão é a 9876.
3. Instale o `uv` (https://docs.astral.sh/uv/). Depois ligue o servidor MCP ao seu cliente:
   - Claude Code: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Codex: `codex mcp add qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Outros: servidor stdio com o mesmo comando `uvx`.
4. Copie esta pasta. No Claude Code, para `.claude/skills/revisor-planimetria` do seu usuário. No Codex, abra o Codex dentro dela.

O agente usa só a ferramenta `execute_code`; outro servidor MCP do QGIS que a tenha deve servir. Essa ferramenta executa código no seu QGIS: use-a só com o servidor local. O cliente precisa abrir imagens do disco, no mesmo computador do QGIS.



## Usar

Abra no QGIS o projeto com a imagem, o banco, a moldura, as vias, a ferrovia, a hidrografia, a área edificada e as edificações e peça:

> Use o agente revisor-planimetria. Revise a planimetria na moldura selecionada, com a imagem "Ortoimagem". Pasta de trabalho: C:\trabalho\folha1_revisao.

As flags ficam em edição, para você conferir e salvar. O `relatorio_revisao.md` lista as flags, o que foi descartado e por quê. Depois, o executor pode agir como corretor: ele lê essas flags e as fecha uma a uma.

Para revisar uma cópia do banco, salve e feche o banco no QGIS antes de copiar o arquivo: com ele aberto, as últimas edições podem estar no arquivo `-wal` ao lado e não ir na cópia.

## Como a flag é preenchida

| Campo | Conteúdo |
|---|---|
| `descricao` | o que está errado |
| `corrigido` | 2 (Não) |
| `subfase_id` | o que o operador informar; senão, vazio |
| `observacao` | `plan_rev [pasta] código e feição` |

Regravar troca só as flags do agente ainda abertas. Flag de outra pessoa, corrigida ou com justificativa não é tocada. Uma impressão digital das camadas de planimetria, antes e depois, prova que nada mudou nelas.

## Resultado dos testes

Medidos com esta versão, em cópias dos dois bancos que o executor 0.2.0 fez só pela imagem, com erros sorteados. O agente revisou sem abrir o gabarito.

| Área | km² | Erros | Achados | De regra | Só imagem | Flags |
|---|---|---|---|---|---|---|
| Oeste de Campo Grande/MS | 4,16 | 40 | 40 | 30 de 30 | 10 de 10 | 52 |
| Leste de Palmas/TO | 9,17 | 44 | 44 | 31 de 31 | 13 de 13 | 55 |

- **O resultado é otimista.** O mesmo agente tinha acabado de extrair as duas áreas e as conhecia bem; quem escreveu o detector também escreveu a lista de erros. O sorteio esconde o lugar, não o tipo. Um campo apagado de Palmas, por exemplo, foi apontado por quem lembrava dele.
- As flags a mais, 12 e 11, são segundas flags de feições que o sorteio tinha mexido, não alarme em feição boa.
- A IA olhou e descartou 21 e 46 suspeitas da busca automática. É trabalho a mais, mas o programa não deve decidir isso sozinho.
- **Cópia do OpenStreetMap (K01):** nos bancos da 0.1.0, que aproveitavam geometria dele, o revisor apontou 18 de 28 feições em Campo Grande e 38 de 73 em Luzimangues. Nos bancos da 0.2.0, nenhuma.
- Nenhuma feição de planimetria foi alterada.
- Tempo de máquina: 29 s em 4,16 km² e 68 s em 9,17 km². O tempo da IA olhando não foi medido.

**Versão anterior (0.1.0):** 46 de 54 em Luzimangues, 38 de 40 em Campo Grande e 35 de 35 no norte de Palmas. Os dois campos inteiros apagados nesses testes escaparam; continua sendo o que mais pede atenção.

## Limites

- Sem alguém olhando, falta muito: no terreno simulado, só com o programa, saíram os 20 erros de regra e 1 dos 9 de imagem.
- Torre de comunicação, corte e aterro que faltam só são notados se uma fonte os trouxer.
- A comparação com dado oficial e carta antiga só foi testada com camadas simuladas.
- Ainda não testado pelo complemento MCP, no Windows, com Codex nem com ortoimagem da DSG.

## Regras, licenças e créditos

- EDGV Topo 2.0 v1.1.0 e Topo 1.4.7 (`dsgoficial/modelagens`, Apache 2.0); regras de atributação e fluxo de `dsgoficial/configuracoes_producao` (MIT, 1º Centro de Geoinformação); mínimos da ET-ADGV 3.0; ET-RDG 2025. Escolhas nossas em `plan_rev/dados/parametros.json`.
- Este código: GPL 3 (`LICENSE`).
- O pacote não traz nenhum dado do OpenStreetMap (© colaboradores do OpenStreetMap, ODbL); ele só é lido, na hora, para dúvida e para achar cópia.
- Google Satellite: só em teste e exemplo. Os termos do Google restringem digitalizar a partir das imagens.
