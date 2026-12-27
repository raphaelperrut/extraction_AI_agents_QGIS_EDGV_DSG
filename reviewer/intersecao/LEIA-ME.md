# Agente revisor da Interseção de hidrografia com transporte

Versão 0.2.0, 27/12/2026. Em teste.

Agente de IA que revisa pontes, galerias/bueiros, vaus, túneis sob a água, vias sobre barragem e passagens em nível na EDGV 3.0 Topo, para 1:25.000, com o QGIS aberto. Ele **não corrige nada**: cria flags em `aux_revisao_p`, `aux_revisao_l` e `aux_revisao_a`, com a descrição do erro, para o corretor resolver. Refaz por conta própria a lista de cruzamentos e confere obra que falta ou sobra, pontas, divisão das linhas, vértice comum, atributos, fontes e o que a imagem mostra. Não usa aprendizado de máquina: um modelo que enxerga imagens (Claude, Codex ou outro) decide, e o código em Python do QGIS mede e desenha.

## Imagem e fontes

- **Imagem:** use a imagem que está no projeto do QGIS, arquivo local ou WMS. O Google Satellite serve só para teste e exemplo, nunca para produção: o agente o recusa, a não ser que o operador diga que é teste, e o relatório registra isso.
- **Geometria:** é sempre a da imagem em uso. O lugar da obra não se confere com fonte.
- **Atributos**, em ordem de prioridade: 1) dados oficiais (DNIT, IBGE, ANA e outros órgãos); 2) cartas antigas do Exército, que o operador fornece; 3) dados não oficiais. Quando discordam, vale a primeira, e a flag diz qual foi.
- **OpenStreetMap:** evitado, por causa da licença. Só para consulta, para tirar dúvida. Nenhuma geometria dele é copiada, e diferença com ele não é erro: é motivo para olhar a imagem de novo.

O revisor não roda as rotinas do DSGTools: elas são do executor, que é quem modifica o banco.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente e lista dos códigos |
| `AGENTS.md` | entrada para o Codex e outros |
| `inter_rev/` | ferramentas (Python do QGIS, sem instalar nada) |
| `inter_rev/dados/` | atributos, domínios, regras oficiais e parâmetros |
| `testes/teste_sintetico.py` | teste sem internet; precisa da pasta do executor (variável `INTERSECAO_EXECUTOR`, se ela não estiver ao lado) |
| `testes/erros_de_teste.py` | insere 29 tipos de erro numa cópia de um banco e confere as flags com o gabarito |

## Instalar

1. QGIS 4 (testado no 4.2.3).
2. No QGIS: Complementos > Gerenciar e instalar complementos > **QGIS MCP** (de nkarasiak; os agentes anteriores usaram o 0.16.4). Clique em Start Server; a porta padrão é a 9876.
3. Instale o `uv` (https://docs.astral.sh/uv/). Depois ligue o servidor MCP ao seu cliente:
   - Claude Code: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Codex: `codex mcp add qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Outros: servidor stdio com o mesmo comando `uvx`.
4. Copie esta pasta. No Claude Code, para `.claude/skills/revisor-intersecao` do seu usuário. No Codex, abra o Codex dentro dela.

O agente usa só a ferramenta `execute_code`; outro servidor MCP do QGIS que a tenha deve servir. Essa ferramenta executa código no seu QGIS: use-a só com o servidor local. O cliente precisa abrir imagens do disco, no mesmo computador do QGIS.

## Usar

Abra no QGIS o projeto com a imagem, a moldura, as vias, a ferrovia, a hidrografia e `infra_elemento_viario_l` e peça:

> Use o agente revisor-intersecao. Revise a interseção de hidrografia com transporte na moldura selecionada, com a imagem "Ortoimagem". Pasta de trabalho: C:\trabalho\folha1_revisao.

As flags ficam em edição, para você conferir e salvar. O `relatorio_revisao.md` lista as flags, o que foi descartado e por quê. Depois, o agente executor pode agir como corretor: ele lê essas flags e as fecha uma a uma.

Para revisar uma cópia do banco, salve e feche o banco no QGIS antes de copiar o arquivo: com ele aberto, as últimas edições podem estar no arquivo `-wal` ao lado e não ir na cópia.

## Como a flag é preenchida

| Campo | Conteúdo |
|---|---|
| `descricao` | o que está errado |
| `corrigido` | 2 (Não) |
| `subfase_id` | o que o operador informar; senão, vazio |
| `observacao` | `inter_rev [pasta] código e feição` |

Regravar troca só as flags do agente ainda abertas. Flag de outra pessoa, corrigida ou com justificativa não é tocada. Uma impressão digital das camadas, antes e depois, prova que nada mudou nelas.

## Resultado do teste

Números da **versão 0.1.0**, que lia o OpenStreetMap. Cópias de três bancos do agente executor, com erros sorteados. O agente revisou sem abrir o gabarito.

| Área | Cruzamentos | Erros plantados | Achados | Flags |
|---|---|---|---|---|
| Campo Grande/MS, 4,16 km² | 6 | 6 | 6 | 7 |
| Palmas/TO, 30,3 km² | 47 | 22 | 21 | 26 |
| Palmas/TO, 189,67 km² | 33 | 28 | 27 | 30 |
| **Total** | 86 | **56** | **54** | 63 |

- Erros de regra: 49 de 49. Erros que só a imagem ou a fonte mostram: 5 de 7.
- **Os dois perdidos são uma ponte e um vau trocados por bueiro**. Nenhuma regra, fonte ou medida da imagem levantou suspeita, e a IA também não viu ao olhar os cruzamentos.
- Duas contas foram acertadas depois de abrir o gabarito. No sorteio da segunda área havia um 23º erro, um `id` repetido cujo par outro erro apagou: ele não existia mais no banco e saiu da conta. Na terceira, a conferência automática deu 26, porque a flag do `id` repetido estava na outra feição do par.
- As flags além da lista são, na maioria, o mesmo erro visto por duas regras. Uma aponta um defeito real da hidrografia de Campo Grande.
- Em três bancos sem erro plantado (101 cruzamentos): 0 erro de regra e 25 suspeitas para olhar.
- **Tempo de máquina:** de 2 a 6 segundos por área, com a imagem já baixada. O tempo da IA olhando não foi medido.

**Versão 0.2.0:** nas mesmas três cópias, sem OpenStreetMap e sem fonte nenhuma, saíram de novo todas as 43 indicações de regra da 0.1.0, e os três nomes sem apoio foram para a triagem. A parte que depende de a IA olhar não foi repetida, porque o gabarito já era conhecido.

**Leia o número com cuidado.** Quem escreveu o detector também escreveu a lista de erros e extraiu as áreas; o sorteio esconde o lugar, não o tipo. Erros de um operador real podem ser outros, e a medida é otimista.

## Limites

- Rodou no QGIS 4.2.3 em Linux, com um processo por chamada, como faz o MCP. Ainda não testado pelo complemento MCP, no Windows, com Codex nem com ortoimagem da DSG. Testado só com Claude.
- Tipo trocado embaixo de mata só aparece com uma fonte boa de pontes.
- O revisor confia nas vias e na hidrografia do banco: rio que falta não gera cruzamento.

## Regras, licenças e créditos

- EDGV Topo 2.0 v1.1.0 e Topo 1.4.7 (`dsgoficial/modelagens`, Apache 2.0); regras de atributação e fluxo de `dsgoficial/configuracoes_producao` (MIT, 1º Centro de Geoinformação); ET-ADGV 3.0. Escolhas nossas em `inter_rev/dados/parametros.json`.
- Este código: GPL 3 (`LICENSE`).
- OpenStreetMap: © colaboradores, ODbL; só consultado para tirar dúvida. Google Satellite: os termos do Google restringem digitalizar a partir das imagens. Só para teste e exemplo; na produção, imagem local ou WMS do projeto.
