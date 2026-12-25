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
empacotar.py    gera em dist/ um zip para cada agente
```

Cada pasta de agente funciona sozinha e traz:

- `SKILL.md`: instruções que a IA segue;
- `LEIA-ME.md`: requisitos, instalação, uso, resultado dos testes e limites, para quem vai operar;
- as ferramentas e regras que o agente usa.

Para gerar os zips, rode `python empacotar.py` na raiz do repositório.

Imagens, vetores, bancos e resultados de teste não entram no repositório. O `.gitignore` já exclui os formatos mais comuns.

## Projetos relacionados

- [Generalizador de cartas topográficas](https://github.com/raphaelperrut/generalizador_cartas_topo_DSG)
- [Editor automático de cartas topográficas](https://github.com/raphaelperrut/editor_automatico_cartas_topo_DSG)

## Licença

[GNU GPL versão 3](LICENSE). Código ou modelagem de terceiros mantém a licença de origem, indicada no `LEIA-ME.md` de cada agente.
