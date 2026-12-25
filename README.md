# Agentes de IA para extração de feições (EDGV 3.0 Topo)

Agentes de IA que extraem e revisam feições cartográficas no QGIS, na modelagem EDGV 3.0 Topo. A IA se conecta ao QGIS por MCP (Model Context Protocol), olha a imagem e os vetores e edita as camadas com as ferramentas do QGIS. Não há treinamento de modelo nem segmentação por deep learning.

> **Em desenvolvimento.** Os dois primeiros agentes, executor e revisor de via de deslocamento, estão em teste. Este é um projeto pessoal, não um produto oficial da DSG, e o resultado dos agentes precisa da conferência de um operador.

## Agentes

Cada agente cuida de uma subfase da extração.

| Subfase | Extração ([`extractor`](extractor)) | Revisão ([`reviewer`](reviewer)) |
|---|---|---|
| Via de deslocamento | [0.1.2, em teste](extractor/via-deslocamento/LEIA-ME.md) | [0.1.0, em teste](reviewer/via-deslocamento/LEIA-ME.md) |

As demais subfases entram na tabela quando o trabalho nelas começar.

## Como os agentes se dividem

1. **Executor** (`extractor`): ajusta à imagem as feições das fontes disponíveis, desenha as que faltam nelas e preenche os atributos.
2. **Revisor** (`reviewer`): confere o trabalho e marca os erros em uma camada auxiliar, sem corrigir as feições.
3. **Corretor** (`extractor`): o agente que extraiu volta ao trabalho e corrige os erros marcados.

## Exemplos

Resultados de teste em Campo Grande/MS. Salvo indicação, a área é o trevo da BR-163 com a BR-262.

### Executor

O agente ajustou as vias do OpenStreetMap à imagem e desenhou os caminhos que não estavam na fonte.

![Vias do OpenStreetMap antes, em vermelho, e depois do ajuste do agente, em amarelo](docs/figuras/executor_antes_depois.jpg)

Cada via recebe os atributos da EDGV 3.0 Topo, como tipo e número de faixas.

![Mapas das vias extraídas, por tipo e por número de faixas](docs/figuras/executor_mapa_atributos.jpg)

![Tabela de atributos das vias aberta no QGIS](docs/figuras/executor_tabela_atributos.png)

### Revisor

Para testar o revisor, foram inseridos erros de propósito nas vias. As flags que ele criou estão em vermelho.

![Flags do revisor em pontos, linhas e áreas sobre as vias](docs/figuras/revisor_flags.jpg)

![Nove erros apontados pelo revisor, vistos de perto](docs/figuras/revisor_exemplos.jpg)

Cada flag traz a descrição do erro e a via a corrigir. A tabela mostra as 37 flags de outro teste, em um bairro de Campo Grande, também com erros inseridos de propósito. As colunas `id`, `geocodigo` e `subfase_id` estão ocultas. A flag 6 dos pontos era efeito de outro erro e não aparece mais na versão 0.1.0.

![Tabela das flags do revisor nas camadas aux_revisao_p, aux_revisao_l e aux_revisao_a](docs/figuras/revisor_tabela_flags.png)

Imagem de fundo: Google Satellite. Vias: contribuidores do OpenStreetMap, DNIT e interpretação da imagem.

## Começar

Baixe o zip do agente na [página de versões](https://github.com/raphaelperrut/extraction_AI_agents_QGIS_EDGV_DSG/releases), descompacte e siga o `LEIA-ME.md` que vem nele. Não use o "Source code" da release, que traz o repositório inteiro.

## Do que você vai precisar

- QGIS com um servidor MCP ativo. Os agentes de via de deslocamento foram testados no QGIS 4.2.3; só o executor já rodou pelo complemento QGIS MCP.
- Um cliente de IA que aceite MCP e enxergue imagens, como Claude ou Codex.
- Um banco ou arquivo com a estrutura da EDGV 3.0 Topo. As modelagens estão no [GitHub da DSG](https://github.com/dsgoficial).
- Uma imagem de fundo com licença para esse uso: arquivo local ou serviço, como WMS.

A versão do QGIS, o servidor MCP e os insumos de cada agente ficam no `LEIA-ME.md` da pasta dele.

## Organização

```
extractor/      agentes que extraem e corrigem feições, uma pasta por subfase
reviewer/       agentes que revisam a extração, uma pasta por subfase
docs/figuras/   figuras deste README
empacotar.py    gera em dist/ um zip para cada agente
```

Cada pasta de agente funciona sozinha e traz:

- `SKILL.md`: instruções que a IA segue;
- `LEIA-ME.md`: requisitos, instalação, uso, resultado dos testes e limites, para quem vai operar;
- as ferramentas e regras que o agente usa.

Para gerar os zips, rode `python empacotar.py` na raiz do repositório.

Fora as figuras deste README, imagens, vetores, bancos e resultados de teste não entram no repositório. O `.gitignore` já exclui os formatos mais comuns.

## Projetos relacionados

- [Generalizador de cartas topográficas](https://github.com/raphaelperrut/generalizador_cartas_topo_DSG)
- [Editor automático de cartas topográficas](https://github.com/raphaelperrut/editor_automatico_cartas_topo_DSG)

## Licença

[GNU GPL versão 3](LICENSE) para o código e a documentação. A licença não cobre a imagem do Google Satellite que aparece nas figuras, cujos direitos são do Google e de seus fornecedores; os dados do OpenStreetMap estão sob a ODbL. Código ou modelagem de terceiros mantém a licença de origem, indicada no `LEIA-ME.md` de cada agente.
