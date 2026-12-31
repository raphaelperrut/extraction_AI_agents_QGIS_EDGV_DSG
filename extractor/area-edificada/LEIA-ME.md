# Agente executor de Área Edificada

Versão 0.6.0, 31/12/2026. Em teste.

Agente de IA que faz a subfase **Área Edificada** na EDGV 3.0 Topo, para 1:25.000 ou 1:50.000, sem abrir o QGIS ou com ele aberto. Também atua como corretor das flags do revisor. Ele junta as vias, a ferrovia e a hidrografia já extraídas, desenha os delimitadores que faltam para fechar o contorno do conjunto de construções, confere se não há furos, une as quadras vizinhas de mesmos atributos e põe um centroide em cada área unida. Não usa aprendizado de máquina: um modelo que enxerga imagens (Claude, Codex ou outro) decide, e o código em Python do QGIS desenha e mede.

## O que ele extrai

| Camada | Feições |
|---|---|
| `delimitador_area_edificada_l` | o limite entre o conjunto edificado e o resto, só onde não há via, ferrovia nem rio |
| `cobter_area_edificada_a` | as áreas edificadas: quadras vizinhas com os mesmos atributos, unidas |
| `centroide_area_edificada_p` | um ponto em cada área unida, com `assentamento_precario` |

**Atenção a quem usa o workflow de área edificada do DSGTools.** Ele monta os polígonos com toda rua como limite: com um centroide por área unida, fecha só a quadra do centroide e perde o resto (no teste da 0.2.0, 12,6 ha em vez de 158). Use os polígonos que o agente grava, ou peça a gravação com `por_quadra=True`, que põe um centroide em cada quadra.

## Novidades da 0.6.0

- **Executor só executa.** Extrai, preenche atributos, valida, roda o DSGTools e salva. `gravar()` só para no que é do executor; o que ninguém conferiu volta em `para_o_revisor` e vai para o relatório. `duvida()` deixa a pergunta escrita na feição, e o revisor a recebe na triagem.
- Roda no Python do QGIS, **sem janela e sem MCP**, com comando para abrir o banco pronto só para inspeção. Com o QGIS aberto, por MCP, continua funcionando.
- **Blocos em paralelo**, até 12 ao mesmo tempo e nunca vizinhos, nem pelo canto. Cada bloco recebe só o seu pedaço das camadas de outras subfases.
- 1:50.000 como opção: `escala=50000`. Mínimos e janelas acompanham a escala.
- Roteiro curto; correção de flags, casos especiais e blocos em arquivos à parte, que o agente abre só quando precisa.
- Janela aberta com `ver()` conta como vista. `definir()` aceita também o caminho do arquivo.

Teste da 0.6.0: só com dados simulados, em Linux (QGIS 4.4.1). Nenhuma área real foi refeita; os resultados abaixo são das versões anteriores.

## Conteúdo

| Arquivo | Para quê |
|---|---|
| `SKILL.md` | roteiro do agente |
| `CORRETOR.md`, `BLOCOS.md`, `referencia.md` | correção de flags, área grande em blocos e casos especiais; o agente abre só quando precisa |
| `sem_janela.py`, `sem_janela.bat` | rodam o agente no Python do QGIS, sem janela, e abrem o banco pronto para inspeção |
| `blocos.py` | divide a área em blocos, recorta os insumos e junta os bancos |
| `AGENTS.md` | entrada para o Codex e outros |
| `edif_dsg/` | ferramentas (Python do QGIS, sem instalar nada) |
| `edif_dsg/dados/` | atributos, domínios, regras oficiais, mínimos da norma e parâmetros |
| `testes/teste_sintetico.py` | teste sem internet |

## Instalar

1. QGIS 4 com o complemento **DSGTools** (Complementos > Gerenciar e instalar complementos).
2. Copie esta pasta. No Claude Code, para `.claude/skills/area-edificada` do seu usuário. No Codex, abra o Codex dentro dela.
3. Confira, no Prompt de Comando, dentro da pasta: `sem_janela.bat testar`. No fim aparece `FUNCIONOU` ou `NÃO FUNCIONOU`, com o que mandar. Em Linux e macOS: `python3 sem_janela.py testar`.

O agente roda no Python do QGIS, sem abrir janela e sem servidor MCP. Se o QGIS não for achado, defina a variável `QGIS_PYTHON` com o caminho do `python-qgis.bat` (pasta `bin` do QGIS). O cliente precisa abrir imagens do disco, no mesmo computador.

**Com o QGIS aberto, por MCP** (opcional): instale o complemento **QGIS MCP** (de nkarasiak, testado o 0.16.4) e clique em Start Server; instale o `uv` (https://docs.astral.sh/uv/) e ligue o servidor ao cliente: `claude mcp add -s user qgis -- uvx --from https://github.com/nkarasiak/qgis-mcp/archive/refs/heads/main.zip qgis-mcp-server` (no Codex, `codex mcp add qgis -- ...`). A ferramenta `execute_code` executa código no seu QGIS: use-a só com o servidor local.

## Usar

> Use o agente area-edificada sem janela, em 1:50.000. Imagem: C:\trabalho\mosaico.tif. Banco: C:\trabalho\folha1.gpkg. Área: C:\trabalho\area.gpkg. Pasta de trabalho: C:\trabalho\folha1_area.

> Use o agente area-edificada em blocos, em 1:50.000, com a grade C:\trabalho\grade.gpkg (campo nome), 4 ao mesmo tempo, e os insumos de C:\trabalho\folha1.gpkg. Junte no fim e abra o banco para eu ver.

Para ver o banco: `sem_janela.bat ver --pasta <sessão>`. Abre no QGIS uma **cópia** só de leitura; repetir o comando atualiza a cópia (F5 no QGIS).

Com o QGIS aberto, por MCP:

Extraia antes as vias, a ferrovia e a hidrografia. Abra no QGIS o projeto com elas, a imagem (local ou WMS), o banco e a moldura. Se tiver, abra também a carta antiga do Exército e a camada oficial de favelas. Depois peça, por exemplo:

> Use o agente area-edificada. Extraia a área edificada na moldura selecionada, com a imagem "Ortoimagem" e o banco aberto. Pasta de trabalho: C:\trabalho\folha1_edif.

> Use o agente area-edificada como corretor: resolva as flags abertas do revisor.

**No fim, o agente roda as duas rotinas do DSGTools na área de trabalho:** geometrias inválidas, com vértices duplicados, e vértices não compartilhados. Ele corrige nas camadas de área edificada e insere o vértice que falta na via, na ferrovia ou no rio. O que é só entre vias, ferrovia e rios fica para o agente daquela subfase, e o relatório diz quantos são.

Sem janela, o agente salva no banco. Com o QGIS aberto, as feições ficam em edição, para você conferir e salvar. O `relatorio.md`, na pasta de trabalho, diz o que entrou, o que ficou fora e por quê.

**Atenção:** ao gravar, o agente acrescenta à via, à ferrovia ou ao rio um vértice onde o delimitador ou o polígono encosta. A forma não muda. Para não tocar nessas camadas, peça para gravar com `vertices=False`; aí o fechamento pode falhar no DSGTools.

## Imagem e fontes

- **Imagem:** use a imagem que está no projeto do QGIS, arquivo local ou WMS. O Google Satellite serve só para teste e exemplo, nunca para produção. O agente recusa o Google e quadros XYZ da internet, a não ser que você diga que é um teste; aí o relatório sai marcado como TESTE.
- **Geometria:** é sempre a da imagem em uso.
- **Atributos**, em ordem de prioridade: 1) dados oficiais (IBGE, DNIT, ANA, prefeitura e outros órgãos); 2) cartas antigas do Exército, que você fornece; 3) dados não oficiais, como o OpenStreetMap e o Google Buildings. Aqui a ordem vale para `assentamento_precario` e, na 1.4.7, `nome`. A fonte de cada valor e as divergências vão para o relatório.
- **OpenStreetMap:** só para consulta, para tirar dúvida, por causa da licença. Nenhuma geometria dele é copiada, nem ajustada: o agente olha a referência e desenha a feição sobre a imagem. Camada do OpenStreetMap é recusada como limite da área edificada.

## Regras usadas

- Modelagem **EDGV Topo 2.0 v1.1.0** (retirada do repositório público `dsgoficial/modelagens` em 16/12/2026; pode haver versão posterior) e **Topo 1.4.7**, reconhecidas pela camada de destino.
- ET-ADGV 3.0: mancha de no mínimo 25 mm², ou 15.625 m² em 1:25.000.
- Fluxo `area_edificada` de `dsgoficial/configuracoes_producao`: as mesmas camadas de limite e os mesmos passos.
- Só fecham o polígono via, ferrovia, hidrografia, as outras linhas de limite do fluxo oficial e o delimitador. Curva de nível nunca fecha: onde só há a curva, o agente desenha o delimitador.
- Escolhas nossas, em `edif_dsg/dados/parametros.json`: furo só fica aberto se também tiver 25 mm² e um motivo; construções a menos de 20 m formam o mesmo conjunto; canteiro e pistas com quadras coladas dos dois lados entram na mancha; trecho com menos de 50 m de largura (2 mm na carta), sem construção, não liga duas áreas: cada lado fecha o seu polígono; quadras com atributos diferentes não se unem; `assentamento_precario` é Não enquanto nenhuma fonte disser o contrário.

## Resultado do teste

Oeste de Campo Grande/MS, 4,16 km², QGIS 4.2.3 em Linux, imagem Google Satellite. Vias, ferrovia e hidrografia foram extraídas com os outros agentes. As vias deste teste vieram da versão 0.1.2 do agente de vias, que ainda aproveitava a geometria do OpenStreetMap. Os delimitadores foram desenhados sobre a imagem. O contorno que segue vias (47%) ainda não foi medido com vias refeitas pela regra nova.

| | |
|---|---|
| Polígonos fechados pelas linhas | 171 |
| Deles, área edificada | 121, unidos em 3 áreas |
| Centroides | 3, um por área |
| Delimitadores | 12 (3,78 km) |
| Área edificada | 1,51 km² |
| Contorno: vias, delimitador, moldura, ferrovia | 47%, 32%, 15%, 5% |
| Furos | 0 |
| Erros nas regras | 0 |
| Vértices não compartilhados, antes e depois da correção | 177 e 21 |
| Geometrias inválidas, antes e depois | 1 e 0 |

Dos 21 vértices que restaram, 19 são entre a via e a ferrovia, de outras subfases, e 2 ficam na moldura, onde a via sai da área em ângulo fechado. Nas camadas de área edificada não restou nenhum.

O algoritmo oficial do DSGTools, rodado com o contorno das áreas como limite, montou os mesmos 3 polígonos, sem delimitador sobrando, polígono inválido, centroide em conflito, ponta solta ou buraco menor que o mínimo.

**Tempo.** 15 s de máquina para os 4,16 km², com a imagem já baixada e as rotinas do DSGTools incluídas; 20 s com as curvas de nível também abertas no projeto. Com 174 curvas de 10 em 10 m, tiradas do modelo de elevação Copernicus, o resultado foi o mesmo: nenhuma fechou polígono. O tempo da IA olhando e corrigindo não foi medido.

## Novidades das versões anteriores

**0.5.0**
- Curva de nível não fecha polígono. Se um lado só tem a curva, o agente desenha o delimitador ali, pela imagem. Camada de curva é ignorada e recusada como limite; delimitador que corre em cima de uma curva volta para conferência.

**0.4.0**
- Produção só com imagem local ou WMS do projeto. O Google Satellite exige pedido explícito de teste.
- Fontes dos atributos em ordem: dado oficial, carta antiga do Exército, dado não oficial. A mais fraca não troca o valor da mais forte, e a divergência vai para o relatório.
- OpenStreetMap só para consulta; recusado como limite.
- Ao gravar, roda as duas rotinas do DSGTools (geometria inválida e vértice não compartilhado) e corrige.
- Mudou a chamada: `precario_da_fonte(camada, fonte, tipo)`; em `edificada()`, `precario` e `nome` pedem `fonte` e `tipo`.

**0.3.0**
- Avenida, alça ou canteiro sem construção não liga mais duas áreas edificadas. `passagens()` acha os trechos finos e a validação cobra uma decisão sobre cada um.
- No modo corretor, a instrução pede delimitador quando só parte do polígono é edificada, em vez de marcar tudo.
- Avisa pedaço pequeno que sobrou encostado na moldura.

**0.2.0**
- Quadras vizinhas com os mesmos atributos saem unidas num polígono só, com um centroide. `por_quadra=True` mantém um centroide por quadra, para quem monta os polígonos com o workflow do DSGTools.
- `limpar()` não apaga mais delimitador ao lado de face por decidir.
- Vértice duplicado em delimitador sai ao gravar.

**0.1.1**
- No modo corretor, os polígonos antigos de `cobter_area_edificada_a` ficavam debaixo dos novos. Agora são substituídos.
- Feição com `id` vazio ou repetido podia levar junto outra de mesmo `id`. Agora a troca é pelo identificador interno.

## Limites

- O modo sem janela e os blocos rodaram no Windows (QGIS 4.2.3) só com a subfase de via; nesta, só em Linux, com dados simulados. 1:50.000 nesta subfase também não foi testado em área real.
- As ferramentas rodaram no QGIS 4.2.3 em Linux, com um processo por chamada, como faz o MCP. Ainda não testado pelo complemento MCP, no Windows, com Codex nem com ortoimagem da DSG. Testado só com Claude, e numa única área real.
- O resultado depende das linhas de entrada: rua que falta junta quadras; rua fora do lugar corta casas.
- Na área de teste o córrego corre dentro da mata e não limita a mancha. O fechamento por rio só foi visto no teste sem internet.
- O indício de telhado confunde terra nua, pasto seco e tanque com construção. Por isso toda proposta precisa ser olhada.
- Assentamento precário não se decide pela imagem: precisa de fonte. A ordem das fontes só foi testada com camadas simuladas, sem carta antiga nem dado oficial reais.
- O agente reconhece camada do OpenStreetMap pelo nome, pela origem e pelos campos. Se alguém copiar as linhas para uma camada nova, ele não tem como saber.
- Imagem local só passa por conferência de nome e origem: quem abre a imagem responde pela licença dela.

## Licenças e créditos

- Este código: GPL 3 (`LICENSE`).
- Modelagem EDGV Topo: `dsgoficial/modelagens`, Apache 2.0. Regras de atributação e fluxo: `dsgoficial/configuracoes_producao`, MIT, 1º Centro de Geoinformação.
- Google Satellite: os termos do Google restringem digitalizar a partir das imagens. Serve só para teste e exemplo; o agente não as usa em produção.
- OpenStreetMap: dados © colaboradores do OpenStreetMap, licença ODbL. Só para consulta; nada dele é copiado.
