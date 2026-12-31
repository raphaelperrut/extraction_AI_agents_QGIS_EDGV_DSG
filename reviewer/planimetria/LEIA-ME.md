# Agente revisor de Planimetria

Versão 0.3.0, 31/12/2026. Em teste.

Agente de IA que revisa a subfase **Planimetria** na EDGV 3.0 Topo, para 1:25.000 ou 1:50.000, sem abrir o QGIS ou com ele aberto. Ele **não corrige nada**: cria flags em `aux_revisao_p`, `aux_revisao_l` e `aux_revisao_a`, com a descrição do erro, para o corretor resolver. Confere geometria, mínimos, atributos, a rede de energia, as fontes e o que a imagem mostra. Não usa aprendizado de máquina: um modelo que enxerga imagens (Claude, Codex ou outro) decide, e o código em Python do QGIS mede e desenha.

## Imagem e fontes

- **Imagem:** use a imagem que está no projeto do QGIS, arquivo local ou WMS. O Google Satellite serve só para teste e exemplo, nunca para produção: o programa o recusa, a não ser num teste declarado, que o relatório registra.
- **Geometria:** é sempre a da imagem em uso.
- **Atributos**, em ordem de prioridade: 1) dados oficiais (IBGE, DNIT, ANA, ANEEL, ANM, ANAC e outros órgãos); 2) cartas antigas do Exército, que o operador fornece; 3) dados não oficiais, como o OpenStreetMap e o Google Buildings.
- **OpenStreetMap:** só para consulta, para tirar dúvida, por causa da licença. Nenhuma geometria dele é copiada, nem ajustada: geometria copiada dele vira flag (K01), para ser redesenhada pela imagem. Diferir do OpenStreetMap não é erro: é dúvida para olhar na imagem.
- **DSGTools:** o revisor não roda as rotinas dele nem altera feições. Quem roda e corrige é o executor.

## Novidades da 0.3.0

- **A conferência toda é do revisor.** As dúvidas que o executor deixou em `observacao` entram na triagem com o código Q01.
- Roda no Python do QGIS, **sem janela e sem MCP**, com comando para abrir o banco com as flags só para inspeção. Com o QGIS aberto, por MCP, continua funcionando.
- 1:50.000 como opção: `escala=50000`. Roteiro mais curto; os códigos das flags foram para `CODIGOS.md`.

Teste da 0.3.0: só com dados simulados, em Linux (QGIS 4.4.1). Nenhuma área real foi refeita; os resultados abaixo são das versões anteriores.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente |
| `CODIGOS.md` | significado dos códigos das flags |
| `sem_janela.py`, `sem_janela.bat` | rodam o agente no Python do QGIS, sem janela, e abrem o banco pronto para inspeção |
| `AGENTS.md` | entrada para o Codex e outros |
| `plan_rev/` | ferramentas (Python do QGIS, sem instalar nada) |
| `plan_rev/dados/` | atributos, domínios, regras oficiais e parâmetros |
| `testes/teste_sintetico.py` | teste sem internet; usa a pasta criada pelo teste do executor |
| `testes/erros_de_teste.py` | insere 41 tipos de erro numa cópia de um banco e confere as flags com o gabarito |

## Instalar

1. QGIS 4. O DSGTools não é preciso para revisar.
2. Copie esta pasta. No Claude Code, para `.claude/skills/revisor-planimetria` do seu usuário. No Codex, abra o Codex dentro dela.
3. Confira, no Prompt de Comando, dentro da pasta: `sem_janela.bat testar`. No fim aparece `FUNCIONOU` ou `NÃO FUNCIONOU`, com o que mandar. Em Linux e macOS: `python3 sem_janela.py testar`.

O agente roda no Python do QGIS, sem abrir janela e sem servidor MCP. Se o QGIS não for achado, defina a variável `QGIS_PYTHON` com o caminho do `python-qgis.bat` (pasta `bin` do QGIS). O cliente precisa abrir imagens do disco, no mesmo computador.

**Com o QGIS aberto, por MCP** (opcional): instale o complemento **QGIS MCP** (de nkarasiak, testado o 0.16.4) e clique em Start Server; instale o `uv` (https://docs.astral.sh/uv/) e ligue o servidor ao cliente: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server` (no Codex, `codex mcp add qgis -- ...`). A ferramenta `execute_code` executa código no seu QGIS: use-a só com o servidor local.

## Usar

> Use o agente revisor-planimetria sem janela, em 1:50.000. Imagem: C:\trabalho\mosaico.tif. Banco: C:\trabalho\folha1.gpkg. Área: C:\trabalho\area.gpkg. Pasta de trabalho: C:\trabalho\folha1_planimetria.

Para ver o banco com as flags: `sem_janela.bat ver --pasta <sessão>`. Abre no QGIS uma **cópia** só de leitura; repetir o comando atualiza a cópia (F5 no QGIS).

Com o QGIS aberto, por MCP:

Abra no QGIS o projeto com a imagem, o banco, a moldura, as vias, a ferrovia, a hidrografia, a área edificada e as edificações e peça:

> Use o agente revisor-planimetria. Revise a planimetria na moldura selecionada, com a imagem "Ortoimagem". Pasta de trabalho: C:\trabalho\folha1_revisao.

Sem janela, o agente salva no banco. Com o QGIS aberto, as flags ficam em edição, para você conferir e salvar. O `relatorio_revisao.md` lista as flags, o que foi descartado e por quê. Depois, o executor pode agir como corretor: ele lê essas flags e as fecha uma a uma.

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

- O modo sem janela rodou no Windows (QGIS 4.2.3) só com a subfase de via; nesta, só em Linux, com dados simulados. 1:50.000 nesta subfase também não foi testado em área real.
- Sem alguém olhando, falta muito: no terreno simulado, só com o programa, saíram os 20 erros de regra e 1 dos 9 de imagem.
- Torre de comunicação, corte e aterro que faltam só são notados se uma fonte os trouxer.
- A comparação com dado oficial e carta antiga só foi testada com camadas simuladas.
- Ainda não testado pelo complemento MCP, no Windows, com Codex nem com ortoimagem da DSG.

## Regras, licenças e créditos

- EDGV Topo 2.0 v1.1.0 e Topo 1.4.7 (`dsgoficial/modelagens`, Apache 2.0); regras de atributação e fluxo de `dsgoficial/configuracoes_producao` (MIT, 1º Centro de Geoinformação); mínimos da ET-ADGV 3.0; ET-RDG 2025. Escolhas nossas em `plan_rev/dados/parametros.json`.
- Este código: GPL 3 (`LICENSE`).
- O pacote não traz nenhum dado do OpenStreetMap (© colaboradores do OpenStreetMap, ODbL); ele só é lido, na hora, para dúvida e para achar cópia.
- Google Satellite: só em teste e exemplo. Os termos do Google restringem digitalizar a partir das imagens.
