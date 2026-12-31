# Agente revisor de Hidrografia

Versão 0.3.0, 31/12/2026. Em teste.

Agente de IA que revisa a subfase **Hidrografia** na EDGV 3.0 Topo, para 1:25.000 ou 1:50.000, sem abrir o QGIS ou com ele aberto. Ele **não corrige nada**: cria flags em `aux_revisao_p`, `aux_revisao_l` e `aux_revisao_a`, com a descrição do erro, para o corretor resolver. Confere drenagem, massas d'água, ilhas, barragens, demais elementos e curvas de nível: geometria, rede, atributos, nomes, posição sobre a imagem e coerência com o relevo. Não usa aprendizado de máquina: um modelo que enxerga imagens (Claude, Codex ou outro) decide, e o código em Python do QGIS mede e desenha.

## Novidades da 0.3.0

- **A conferência toda é do revisor.** As dúvidas que o executor deixou em `observacao` entram na triagem com o código Q01.
- Roda no Python do QGIS, **sem janela e sem MCP**, com comando para abrir o banco com as flags só para inspeção. Com o QGIS aberto, por MCP, continua funcionando.
- 1:50.000 como opção: `escala=50000`. Roteiro mais curto; os códigos das flags foram para `CODIGOS.md`.
- Equidistância de 20 m em 1:50.000.

Teste da 0.3.0: só com dados simulados, em Linux (QGIS 4.4.1). Nenhuma área real foi refeita; os resultados abaixo são das versões anteriores.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente |
| `CODIGOS.md` | significado dos códigos das flags |
| `sem_janela.py`, `sem_janela.bat` | rodam o agente no Python do QGIS, sem janela, e abrem o banco pronto para inspeção |
| `AGENTS.md` | entrada para o Codex e outros |
| `hid_rev/` | ferramentas (Python do QGIS, sem instalar nada) |
| `hid_rev/dados/` | atributos, domínios, regras oficiais e parâmetros |
| `testes/teste_sintetico.py` | teste sem internet; usa a pasta criada pelo teste do executor |
| `testes/erros_de_teste.py` | insere 43 tipos de erro numa cópia de um banco e confere as flags com o gabarito |

## Instalar

1. QGIS 4. O DSGTools não é preciso para revisar.
2. Copie esta pasta. No Claude Code, para `.claude/skills/revisor-hidrografia` do seu usuário. No Codex, abra o Codex dentro dela.
3. Confira, no Prompt de Comando, dentro da pasta: `sem_janela.bat testar`. No fim aparece `FUNCIONOU` ou `NÃO FUNCIONOU`, com o que mandar. Em Linux e macOS: `python3 sem_janela.py testar`.

O agente roda no Python do QGIS, sem abrir janela e sem servidor MCP. Se o QGIS não for achado, defina a variável `QGIS_PYTHON` com o caminho do `python-qgis.bat` (pasta `bin` do QGIS). O cliente precisa abrir imagens do disco, no mesmo computador.

**Com o QGIS aberto, por MCP** (opcional): instale o complemento **QGIS MCP** (de nkarasiak, testado o 0.16.4) e clique em Start Server; instale o `uv` (https://docs.astral.sh/uv/) e ligue o servidor ao cliente: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server` (no Codex, `codex mcp add qgis -- ...`). A ferramenta `execute_code` executa código no seu QGIS: use-a só com o servidor local.

## Usar

> Use o agente revisor-hidrografia sem janela, em 1:50.000. Imagem: C:\trabalho\mosaico.tif. Banco: C:\trabalho\folha1.gpkg. Área: C:\trabalho\area.gpkg. Pasta de trabalho: C:\trabalho\folha1_hidrografia.

Para ver o banco com as flags: `sem_janela.bat ver --pasta <sessão>`. Abre no QGIS uma **cópia** só de leitura; repetir o comando atualiza a cópia (F5 no QGIS).

Com o QGIS aberto, por MCP:

Abra no QGIS o projeto com a imagem, o banco, a moldura e o MDT e peça:

> Use o agente revisor-hidrografia. Revise a hidrografia na moldura selecionada, com a imagem "Ortoimagem" e o MDT da pasta D:\mdt. Pasta de trabalho: C:\trabalho\folha1_revisao.

Sem janela, o agente salva no banco. Com o QGIS aberto, as flags ficam em edição, para você conferir e salvar. O `relatorio_revisao.md` lista as flags, o que foi descartado e por quê. Depois, o agente executor pode agir como corretor: ele lê essas flags e as fecha uma a uma.

## Imagem e fontes

- **Imagem:** use a imagem que está no projeto do QGIS, arquivo local ou WMS. O Google Satellite serve só para teste e exemplo, nunca para produção: a ferramenta o recusa, salvo com `teste=True`, e aí o relatório sai marcado como teste.
- **Geometria:** é sempre a da imagem em uso.
- **Atributos**, em ordem de prioridade: 1) dados oficiais (ANA, IBGE, DNIT e outros órgãos); 2) cartas antigas do Exército, que o operador fornece; 3) dados não oficiais, como o OpenStreetMap. A flag de nome diz a fonte e compara sempre com a mais forte que nomeia o trecho.
- **OpenStreetMap:** deve ser evitado, por causa da licença (ODbL). Só para consulta, para tirar dúvida. Nenhuma geometria dele é copiada, nem ajustada: o agente olha a referência e confere na imagem; diferença com ele não é erro. Este agente não baixa nada do OpenStreetMap e recusa camada dele como fonte.

O revisor não roda as rotinas do DSGTools: quem as roda e corrige é o agente executor, ao gravar.

## Como a flag é preenchida

| Campo | Conteúdo |
|---|---|
| `descricao` | o que está errado |
| `corrigido` | 2 (Não) |
| `subfase_id` | o que o operador informar; senão, vazio |
| `observacao` | `hid_rev [pasta] código e feição` |

Regravar troca só as flags do agente ainda abertas. Flag de outra pessoa, corrigida ou com justificativa não é tocada. Uma impressão digital das camadas de hidrografia, antes e depois, prova que nada mudou nelas.

## Resultado do teste

Bancos extraídos pelo agente executor, com erros inseridos em lugares sorteados. O agente revisou sem abrir o gabarito. Imagem Google Satellite, só por ser teste. Teste feito com a 0.1.0; a 0.2.0 não mudou as regras de geometria, só a comparação de nomes com as fontes.

| | Ribeirão Taquaruçu (24,6 km²) | Barragem de Lajeado (19,4 km²) |
|---|---|---|
| Erros inseridos | 35 | 36 |
| Achados | 35 | 33 |
| Flags criadas | 45 | 46 |
| Flags fora do gabarito | 9 | 11 |
| Hidrografia alterada | não | não |

- Total: 68 de 71. Vetor, 47 de 49; atributo, 21 de 22.
- Não achou: um curso de 439 m apagado no canto da moldura; uma barragem de 171 m apagada; um nome apagado no meio do Rio Tocantins, ao lado de outro trecho com nome trocado.
- As 20 flags a mais são, na maioria, consequência dos erros inseridos ou defeito real da extração de origem, depois corrigido. Uma está errada: a "soleira" em Lajeado é uma corredeira pequena.
- Tempo de máquina das regras, da imagem e da ANA: 6 a 11 s por área, com a imagem já baixada. O tempo da IA olhando não foi medido em separado.
- Nos dois bancos sem erros inseridos, já corrigidos, as regras não acusam erro nenhum; sobram 15 e 12 itens a confirmar, todos julgados corretos ou sem solução nas fontes.

**Leia o número com cuidado.** Quem escreveu o detector também escreveu a lista de erros e extraiu as áreas; o sorteio esconde o lugar, não o tipo. Erros de um operador real podem ser outros.

## Novidades da 0.2.0

- Google Satellite só com pedido explícito de teste, e o relatório registra.
- Nomes comparados com a fonte mais forte: dado oficial, carta antiga do Exército, dado não oficial.
- OpenStreetMap só para consulta; camada dele é recusada na comparação.

## Novidades da 0.1.2

- O roteiro manda procurar ilha, corredeira, queda d'água e banco de areia que faltam ou têm o tipo trocado. As regras deles (mínimos, posição na água) já existiam e foram testadas com cinco casos errados em área simulada; os cinco foram apontados.

## Novidades da 0.1.1

- Regime diferente de 0 (desconhecido) é sempre erro, em trechos, massas d'água e centroides; desconhecido nunca é apontado. É decisão do projeto e substitui as regras oficiais do regime.
- O teste acima foi feito com a 0.1.0. Depois, os bancos foram passados para a regra nova e as seis flags de regime, refeitas: os mesmos 68 erros continuam achados.

## Limites

- O modo sem janela rodou no Windows (QGIS 4.2.3) só com a subfase de via; nesta, só em Linux, com dados simulados. 1:50.000 nesta subfase também não foi testado em área real.
- As ferramentas rodaram no QGIS 4.2.3 em Linux, com um processo por chamada, como faz o MCP. Ainda não testado pelo complemento MCP, no Windows, com Codex, com ortoimagem da DSG, nem com carta antiga. A prioridade entre fontes foi testada com camadas simuladas. Testado só com Claude.
- Regra acha erro de rede, de medida e de preenchimento. Feição que falta e atributo errado mas possível dependem de a IA olhar com atenção.
- Com MDT de 30 m, "longe do fundo do vale" e "trecho sobe" são sempre itens para conferir.
- A ANA é de escala menor e pode estar errada. O agente aponta a diferença; não diz quem tem razão.

## Regras, licenças e créditos

- EDGV Topo 2.0 v1.1.0 e Topo 1.4.7 (`dsgoficial/modelagens`, Apache 2.0); regras de atributação de `dsgoficial/configuracoes_producao` (MIT, 1º Centro de Geoinformação); mínimos da ET-ADGV 3.0. Escolhas nossas em `hid_rev/dados/parametros.json`.
- Este código: GPL 3 (`LICENSE`).
- Nomes: BHO 2017 50k e massas d'água, Agência Nacional de Águas e Saneamento Básico (ANA).
- FathomDEM v1-0: Fathom, CC BY-NC-SA 4.0 (doi 10.5281/zenodo.14523356).
- Google Satellite: os termos do Google restringem digitalizar a partir das imagens. Só nos testes e figuras; na produção, use a imagem do projeto.
- OpenStreetMap (ODbL): não é usado neste agente.
