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

## Empresas e escore histórico

A seção Empresas permite explorar duas populações separadas. No acervo atual, a chave de nome remove espaços, pontuação, caixa e acentos. Homônimos podem coincidir. Grupos, fazendas e pessoas jurídicas não são intercambiáveis. O campo indirect conta nomes atribuídos a partir da capa. Blocos sem nome ou com rótulos inválidos permanecem na base com chave nula. Menções candidatas podem repetir um caso. O campo distinct_wording conta combinações de critério, texto e ordem da menção. A ausência de menção não recebe ponto positivo.

O escore da dissertação (pp. 24–25) agrega respostas por exigência demonstrada (+1) ou não demonstrada (−1). A tabela histórica vem de data/processed_data/brazil_rtrs_sentiment_analysis.csv no commit 934b2da80e541ba7e265573e0333c5b1b18bbc2d. A soma dos 28 campos daquele CSV diverge do escore arquivado pela contribuição do critério 1.1. Os resultados não reproduzem a distribuição publicada. A média por organização dá peso igual a cada linha do arquivo, sem ponderação por área. Não há imputação nem união automática com nomes do acervo atual.

O código lê o arquivo histórico diretamente do histórico Git, sem trocar de ramo. Em clone raso use git fetch origin arquivo-pre-plataforma e execute de novo. Se o histórico estiver indisponível, o painel atual funciona e a série antiga fica vazia. Tabelas exportadas ao lado do banco e em DuckDB: company_stats, company_criteria, org_map, historical_rows e historical_companies.

## Triagem de indicadores e reconstrução histórica

A versão brasileira V4.0 foi usada como referência de comparação para 108 códigos de três níveis nos 28 critérios de produção. A unidade é o código, sem contar alíneas como pontos independentes. O teto de 135 pontos descrito na dissertação não foi reconciliado com essa unidade. Ver [interpretação brasileira V4.0, páginas 6 a 48](https://responsiblesoy.org/wp-content/uploads/2024/01/Interpretacao-Nacional-Brasileira-RTRS-Standard-Responsible-Soy-production-V4.0-22-2.pdf).

- indicator_catalog compara os códigos da referência com a coluna Describe do prompt legado. A ausência da numeração não prova ausência do conteúdo.
- block_version busca citações explícitas de versão da soja entre o fim do bloco anterior e a página inicial do bloco atual. Uma única versão citada é uma hipótese. Isso não resolve o país, a aplicabilidade nem a abrangência de cada exigência.
- indicator_screen aplica o catálogo apenas aos blocos com referência exclusiva a 4.0 nessa janela. Exige código citado no critério correspondente e exclui referências explicitamente sinalizadas como padrão grupal. Não há inferência de cumprimento por falta de texto nem atribuição de infração à empresa inteira.
- score_readiness mostra quantos códigos têm menção, linguagem de constatação e falta de texto no critério. Nenhuma dessas contagens é um escore de cumprimento.
- historical_votes e historical_balance auditam os pares explícitos de código e yes/no nas respostas arquivadas. Uma única resposta reconhecida vale +1 ou −1 só para o saldo parcial do modelo antigo. Conflitos e ausências ficam nulos. O saldo completo requer resposta única em todos os 108 códigos. O arquivo original reinicia o índice após 64 linhas. Não há vínculo empresarial inferido pela posição.

Fontes históricas adicionais no mesmo commit do CSV empresarial: prompt_eng_rtrs.csv e llama2_result.csv. Os três arquivos podem ser recuperados pelo histórico local do Git. São conferidos pelo identificador de conteúdo. Se não estiverem disponíveis, a parte histórica correspondente fica sem dados.
