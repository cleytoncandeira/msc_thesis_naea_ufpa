# Observatório RTRS

Base local para a pesquisa sobre certificação da soja e auditorias de produção responsável no NAEA/UFPA. Uma execução gera uma edição do banco DuckDB, as tabelas de rastreabilidade e um painel HTML que funciona offline. Os dados incorporados ao painel incluem nomes e trechos dos relatórios. Mantenha os resultados em ambiente privado até revisar sua divulgação.

## Executar no Windows

Use Python 3.12 e PowerShell na raiz do projeto. Se precisar criar o ambiente, execute `py -3.12 -m venv .venv` uma vez.

```powershell
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
& .\.venv\Scripts\python.exe .\pipeline.py
```

Por padrão a entrada é `outputs/extraction_v203`. A reprodução utiliza `pages.jsonl`, `rtrs_tables.zip` e `nc_registers.zip` da mesma extração. Quando faltam os ZIPs, a geração da geometria requer os PDFs nos caminhos registrados e, para as avaliações, `documents.csv`. Para trocar de corpus ou atualizar PDFs use a reconstrução completa. O modo padrão não monitora alterações dos originais.

```powershell
# Reconstruir a partir dos PDFs, incluindo a extração e a geometria
& .\.venv\Scripts\python.exe .\pipeline.py --pdfs .\data\external_data\audit_reports

# Reproduzir uma extração armazenada em outro diretório
& .\.venv\Scripts\python.exe .\pipeline.py --source .\minha_extracao

# Abrir a última edição válida, sem recalcular
& .\.venv\Scripts\python.exe .\pipeline.py --open
```

Para PDFs digitalizados, disponibilize o Tesseract com por, eng e spa. Confira o diagnóstico de OCR no resumo da extração. A análise de blocos requer pelo menos uma sequência completa reconhecida de 28 códigos. Relatórios fora desse padrão aparecem na cobertura quando há blocos no corpus.

## Estrutura

- `pipeline.py` coordena a execução. Use `--no-browser` para processamento em lote e `--output` para outro destino.
- `src/rtrs_pipeline/extract.py` e `extraction_v2.py` tratam leitura, hashes, OCR e geometria.
- `audit_blocks`, `audit_identity`, `audit_evidence` e `audit_cells` delimitam blocos e extraem textos.
- `audit_signals`, `audit_context`, `audit_events` e `audit_registers` identificam menções, referências e vínculos candidatos.
- `warehouse.py` verifica esquemas, chaves e cardinalidade antes de gerar o DuckDB e incorporar uma cópia dos dados de consulta em `dashboard.html`.

O programa publica em `outputs/observatorio/<edição UTC>/`. O ponteiro `LATEST` só muda após sucesso. Cada edição contém `rtrs.duckdb`, `Observatorio_RTRS.html`, `run.log`, `manifest.json`, contagens e intermediários. As revisões manuais devem ficar fora dos modelos gerados. A edição anterior permanece disponível. A execução com PDFs conserva os dados brutos extraídos em `outputs/observatorio/extraction`. Uma falha de leitura pode deixar essa extração para diagnóstico.

## Como ler a base

Selecione um critério ou uma gravidade no gráfico para filtrar a tabela. Os gráficos resumem todo o acervo. Nos detalhes de uma menção, os botões de associação permitem consultar as linhas correspondentes e voltar à evidência. O CSV exporta as colunas da lista filtrada, incluindo todas as páginas de resultados. Para análises completas use o banco.

| Tabela | Unidade e chave |
| --- | --- |
| documents, coverage | PDF pelo hash document_id. A visão coverage inclui os documentos sem bloco |
| blocks, identity_labels | Bloco candidato por block_id. Identidade, data e certificado são rótulos preliminares |
| evidence, signals | Uma posição por block_id e criterion_id |
| candidates | Uma menção selecionada por candidate_id |
| registers | Uma linha de origem por register_id, mesmo quando contém vários indicadores |
| matches | Associação candidata entre menção, indicador e linha |
| event_review | Visão expandida para conferência. Uma menção pode aparecer várias vezes |

```sql
SELECT pdf, blocks, positions, extracted FROM coverage ORDER BY blocks DESC;
SELECT criterion_id, count(*) AS mentions, count(DISTINCT wording_id) AS wording_positions
FROM candidates GROUP BY criterion_id ORDER BY mentions DESC;
SELECT level_terms, count(*) AS register_rows FROM registers GROUP BY level_terms;
```

Os nomes de organizações e propriedades são candidatos. Evite usá-los como chaves. A série completa de códigos não confirma uma auditoria efetivamente realizada. Texto repetido não permite decidir sozinho se houve reincidência. Uma ação declarada não comprova encerramento. A ausência da expressão NC não confirma conformidade. Escopo e gravidade podem divergir entre fontes. Preserve vínculos como hipóteses até validação independente. O painel não calcula taxas de infração.

## Testar e recuperar o histórico

```powershell
& .\.venv\Scripts\python.exe -m unittest discover -s tests
```

A linha atual substitui os protótipos de extração e as análises experimentais. O acervo completo anterior permanece em [arquivo-pre-plataforma](https://github.com/cleytoncandeira/msc_thesis_naea_ufpa/tree/arquivo-pre-plataforma), incluindo dados processados, notebooks, documentos e testes antigos. Para consultar sem trocar sua cópia de trabalho, use `git fetch origin` e `git worktree add --detach ..\rtrs_historico origin/arquivo-pre-plataforma`.
