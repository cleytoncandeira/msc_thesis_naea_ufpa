# Arquitetura de dados

| Camada | Local | No Git | Regra |
| --- | --- | --- | --- |
| Bruta: relatórios | `data/external_data/audit_reports/` | não | imutável, um PDF por arquivo |
| Bruta: geodados | `outputs/observatorio/territory_sources/` | não | cache de fontes públicas |
| Catálogo | `data/catalog/raw_manifest.csv` | sim | camada, caminho, bytes, SHA-256, duplicata |
| Referência | `src/rtrs_pipeline/reference/`, `*.csv` de regras | sim | tabelas editoriais versionadas, com a justificativa |
| Revisão humana | `data/history/` | não | decisões e rótulos; faça cópia de segurança |
| Extração | `outputs/extraction_v203/` | não | derivada dos PDFs |
| Edição | `outputs/observatorio/<UTC>/` | não | derivada e publicada por `LATEST` |
| Resultados | `<edição>/results/<hash>/` | não | derivada; o hash identifica o conteúdo |

`python pipeline.py --catalog-data` registra as fontes. `--verify-data` interrompe se algum arquivo mudou, sumiu ou apareceu. Atualize o catálogo somente quando a mudança das fontes for intencional e revise a diferença no Git.

`outputs/Observatorio_RTRS.html` é, nesta máquina, a única cópia conhecida dos resultados orbitais e longitudinais do piloto. Guarde-o até regenerar essas etapas.

## Camadas do painel

`municipal.py` monta a camada nacional (posição do município pela mediana dos focos; não há malha nacional). `satellite.py` preserva em `outputs/observatorio/orbital_snapshot` os resultados Sentinel-2 que só existiam no painel antigo. `geodata.py` lê as fontes de `territory_sources` (hashes conferidos contra o manifesto territorial) e recalcula as variáveis com numpy. `geo_checks.csv` registra cada comparação com a edição anterior.
