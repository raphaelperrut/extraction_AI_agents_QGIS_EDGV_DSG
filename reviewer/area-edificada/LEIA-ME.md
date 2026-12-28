# Agente revisor de Área Edificada

Versão 0.5.0, 27/12/2026. Em teste.

Agente de IA que revisa a subfase **Área Edificada** na EDGV 3.0 Topo, para 1:25.000, com o QGIS aberto. Ele **não corrige nada**: cria flags em `aux_revisao_p`, `aux_revisao_l` e `aux_revisao_a`, com a descrição do erro, para o corretor resolver. Fecha os polígonos com os delimitadores, as vias, a ferrovia e a hidrografia e confere pontas soltas, furos, centroides, mínimos, atributos e a posição do contorno sobre a imagem. Não usa aprendizado de máquina: um modelo que enxerga imagens (Claude, Codex ou outro) decide, e o código em Python do QGIS mede e desenha.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente e lista dos códigos |
| `AGENTS.md` | entrada para o Codex e outros |
| `edif_rev/` | ferramentas (Python do QGIS, sem instalar nada) |
| `edif_rev/dados/` | atributos, domínios, regras oficiais e parâmetros |
| `testes/teste_sintetico.py` | teste sem internet; usa a pasta criada pelo teste do executor |
| `testes/erros_de_teste.py` | insere 31 tipos de erro numa cópia de um banco e confere as flags com o gabarito |

## Instalar

1. QGIS 4 (testado no 4.2.3).
2. No QGIS: Complementos > Gerenciar e instalar complementos > **QGIS MCP** (de nkarasiak; testado o 0.16.4). Clique em Start Server; a porta padrão é a 9876.
3. Instale o `uv` (https://docs.astral.sh/uv/). Depois ligue o servidor MCP ao seu cliente:
   - Claude Code: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Codex: `codex mcp add qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server`
   - Outros: servidor stdio com o mesmo comando `uvx`.
4. Copie esta pasta. No Claude Code, para `.claude/skills/revisor-area-edificada` do seu usuário. No Codex, abra o Codex dentro dela.

O agente usa só a ferramenta `execute_code`; outro servidor MCP do QGIS que a tenha deve servir. Essa ferramenta executa código no seu QGIS: use-a só com o servidor local. O cliente precisa abrir imagens do disco, no mesmo computador do QGIS.

## Usar

Abra no QGIS o projeto com a imagem (local ou WMS), o banco, a moldura, as vias, a ferrovia e a hidrografia e peça:

> Use o agente revisor-area-edificada. Revise a área edificada na moldura selecionada, com a imagem "Ortoimagem". Pasta de trabalho: C:\trabalho\folha1_revisao.

As flags ficam em edição, para você conferir e salvar. O `relatorio_revisao.md` lista as flags, o que foi descartado e por quê. Depois, o agente executor pode agir como corretor: ele lê essas flags e as fecha uma a uma.

## Imagem e fontes

- **Imagem:** use a imagem que está no projeto do QGIS, arquivo local ou WMS. O Google Satellite serve só para teste e exemplo, nunca para produção. O agente recusa o Google e quadros XYZ da internet, a não ser que você diga que é um teste; aí o relatório sai marcado como TESTE.
- **Geometria:** é sempre a da imagem em uso.
- **Atributos**, em ordem de prioridade: 1) dados oficiais (IBGE, DNIT, ANA, prefeitura e outros órgãos); 2) cartas antigas do Exército, que você fornece; 3) dados não oficiais, como o OpenStreetMap e o Google Buildings. Se você passar camadas de referência, o revisor compara `assentamento_precario` com a mais forte e pergunta na flag.
- **OpenStreetMap:** só para consulta, para tirar dúvida, por causa da licença. Nenhuma geometria dele é copiada, nem ajustada: o agente olha a referência e julga pela imagem. Diferença para o OpenStreetMap não vira erro.

## Como a flag é preenchida

| Campo | Conteúdo |
|---|---|
| `descricao` | o que está errado |
| `corrigido` | 2 (Não) |
| `subfase_id` | o que o operador informar; senão, vazio |
| `observacao` | `edif_rev [pasta] código e feição` |

Regravar troca só as flags do agente ainda abertas. Flag de outra pessoa, corrigida ou com justificativa não é tocada. Uma impressão digital das camadas de área edificada, antes e depois, prova que nada mudou nelas.

## Resultado do teste

Banco de Campo Grande/MS (4,16 km², 121 quadras unidas em 3 áreas, 12 delimitadores), extraído pelo agente executor, com erros inseridos em lugares sorteados. O agente revisou sem abrir o gabarito. Esta revisão completa, com a imagem olhada, é da versão 0.3.0; as regras e a leitura da imagem não mudaram na 0.4.0, e a 0.5.0 só acrescentou as regras de curva de nível, testadas com dados simulados. As vias do banco vieram da versão 0.1.2 do agente de vias, que aproveitava a geometria do OpenStreetMap.

| | |
|---|---|
| Erros inseridos | 32, de 25 tipos |
| Achados | 32 |
| Pegos por regra | 24 |
| Pegos pela imagem | 8 |
| Flags criadas | 41 |
| Área edificada alterada | não |

- Duas quadras de casas foram apontadas no lugar certo com o código C07, que a lista de acertos não previa para esse erro; a lista foi corrigida depois. Sem isso, a conta seria 30.
- A passagem fina inserida foi vista na varredura da imagem, não pela regra C08: outro erro ao lado a tinha alargado.
- Outro sorteio, só com a parte automática e sem ninguém olhar a imagem: 29 de 32 (regra, 23 de 23; imagem, 6 de 9), com 55 flags. Refeito na 0.4.0, com o mesmo resultado.
- No banco sem erros inseridos, as regras não acusam erro nenhum.

**Leia o número com cuidado.** Quem escreveu o detector também escreveu a lista de erros e extraiu a área; o sorteio esconde o lugar, não o tipo. Erros de um operador real podem ser outros.

## Novidades

**0.5.0**
- Curva de nível não fecha polígono. Regra P05: contorno apoiado numa curva, sem delimitador. Regra D08: delimitador que corre em cima de uma curva, a conferir na imagem. As duas precisam da camada de curvas aberta no projeto; sem ela, o contorno sem delimitador ainda sai como P03.

**0.4.0**
- Só aceita imagem local ou WMS do projeto. O Google Satellite exige pedido explícito de teste, e o relatório sai marcado.
- `conferir_fontes()` compara `assentamento_precario` com dado oficial, carta antiga do Exército ou dado não oficial, nessa ordem (código F01, sempre a conferir).

**0.3.0**
- Regra C08: trecho com menos de 50 m de largura ligando duas áreas edificadas, a conferir na imagem.

**0.2.0**
- Reconhece banco com quadras unidas e um centroide por área, além do banco com um centroide por quadra.
- Regras novas: C05, área sem centroide; P02, vizinhas de mesmos atributos por unir; P03, contorno fora das linhas; P04, atributo do polígono diferente do centroide.

**0.1.1**
- Regra P01, polígonos sobrepostos.

## Limites

- As ferramentas rodaram no QGIS 4.2.3 em Linux, com um processo por chamada, como faz o MCP. Ainda não testado pelo complemento MCP, no Windows, com Codex nem com ortoimagem da DSG. Testado só com Claude, e numa única área real.
- O revisor confia nas vias, na ferrovia e na hidrografia do projeto. Se uma rua falta nelas, o erro é de outra subfase.
- Delimitador que falta e contorno folgado dependem de a IA olhar com atenção.
- Assentamento precário não se decide pela imagem: o agente só pergunta.

## Regras, licenças e créditos

- EDGV Topo 2.0 v1.1.0 e Topo 1.4.7 (`dsgoficial/modelagens`, Apache 2.0); regras de atributação e fluxo de `dsgoficial/configuracoes_producao` (MIT, 1º Centro de Geoinformação); mínimos da ET-ADGV 3.0. Escolhas nossas em `edif_rev/dados/parametros.json`.
- Este código: GPL 3 (`LICENSE`).
- Google Satellite: os termos do Google restringem digitalizar a partir das imagens. Serve só para teste e exemplo; o agente não as usa em produção.
- OpenStreetMap: dados © colaboradores do OpenStreetMap, licença ODbL. Só para consulta; nada dele é copiado.
