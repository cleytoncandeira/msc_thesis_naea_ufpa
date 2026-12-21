# RTRS — extração documental V2.0.2

Camada paralela ao pipeline histórico. Não substitui scripts, PDFs, bases CSV ou
revisões existentes. O objetivo é construir evidências documentais rastreáveis,
não avaliar automaticamente o cumprimento de uma norma.

## Instalação no Windows (PowerShell)

Na raiz de msc_thesis_naea_ufpa, após descompactar o pacote:

    $py = ".\.venv\Scripts\python.exe"
    $env:PYTHONUTF8 = "1"
    & $py -m pip install -r requirements-extraction-v2.txt
    & $py -m unittest discover -s tests -p "test_extraction_v2.py" -v

PyMuPDF é utilizado para ler texto e coordenadas, renderizar só páginas que
precisam de OCR e detectar tabelas com linhas vetoriais. Verifique a licença
do componente se distribuir o projeto. Não requer Poppler para esta camada.

Para OCR, instale Tesseract com os pacotes de idioma por, eng e spa. Verifique
com tesseract --list-langs. Se não estiver no PATH, o código também procura a
instalação padrão do Windows (Program Files/Tesseract-OCR). Ausência de idioma
ou OCR não impede a extração nativa: páginas afetadas são sinalizadas.
Não instale modelos LLM ou LayoutLM neste estágio.

## Piloto e execução completa

    & $py scripts/extract_documents_v2.py --limit 12 --out-dir outputs/extraction_v2_pilot --workers 1
    & $py scripts/extract_documents_v2.py --out-dir outputs/extraction_v2 --workers 2

--limit seleciona hashes únicos distribuídos pelo nome dos arquivos, não uma
amostra probabilística nem estratificada por auditor. --max-pages permite um
teste parcial; deixe omitido para analisar todas as páginas. Por padrão a
busca de metadados cadastrais é limitada às primeiras 6 páginas, reduzindo a
mistura com dados de fazendas ou ciclos posteriores. Para ampliar:
--metadata-pages 12 ou --metadata-pages 0 (todas; escopo posterior é incerto).

--ocr auto (padrão) opera por página; --ocr off só lê texto digital. Use
--no-tables para diagnóstico veloz de palavras. --force invalida o cache da
configuração corrente. Use a mesma pasta e configurações para retomar. PDFs
são deduplicados por SHA-256 e a relação entre cada arquivo e seu conteúdo
permanece no manifesto; não há associação implícita com URL de origem.
Não execute duas instâncias na mesma pasta de saída simultaneamente.

## Saídas

- document_manifest.csv: arquivos físicos, hash, duplicidade, seleção.
- documents.csv: documentos únicos selecionados, páginas previstas/processadas.
- pages.jsonl: página física (base 1), dimensões, métodos, texto nativo,
  texto organizado por coordenadas, indicadores e flags.
- words.jsonl: palavras, bbox em pontos PDF no plano visual da página e
  bbox normalizada 0–1, origem native/ocr, grupo e seleção. O escore bruto
  do Tesseract não é probabilidade calibrada de acerto.
- lines.jsonl: linhas e segmentos de layout reconstruídos. Segmentos não são
  automaticamente células de tabela validada.
- table_cells.jsonl: tabela candidata, linha, coluna, bbox da célula, texto.
  Detecção vetorial é candidata; células vazias ou mescladas podem ser
  ambíguas. Não reconstrói tabelas digitalizadas sem vetores.
- metadata_candidates.jsonl: valor original, normalização quando segura,
  página, evidência, bbox, regra, método e escopo; candidatos não validados.
- metadata_fields.csv: consenso provisório por documento/campo. Dados
  ausentes não são zero. Áreas total, plantada, certificada, soja e milho
  permanecem distintas. Códigos e datas explicitamente de uma cultura
  são mantidos separados. Datas de auditoria podem ser intervalos brutos.
- criterion_evidence.jsonl/.csv: referência candidata ao critério e
  indicador histórico, linha/contexto (não classificação). Um cabeçalho
  ou índice numérico não se transforma automaticamente em evidência.
- page_quality.csv: cobertura, método e sinalizações.
- review_queue.csv: conflitos, candidatos críticos faltantes, OCR problemático,
  formatos ambíguos e seleção determinística de 5% de campos sem conflito.
- review_decisions.csv: arquivo **persistente** de decisões (não sobrescrito).
  Copie review_id da fila, preencha decision (accept/reject/correct/ambiguous),
  corrected_value se correct, reviewer e notes. A execução seguinte une
  decisões registradas à fila, sem alterar o candidato original. Decisões
  desatualizadas ou duplicadas são sinalizadas em review_decision_issues.csv.
  Isso não é promoção científica automática.
- pages_compatible.jsonl: esquema de PageText da camada anterior, útil como
  ponte para scripts existentes. Contém método real de cada página, incluindo
  OCR; não renomear como texto nativo.
- summary.json: contagens por método/status, cache, erros e fila, sem acurácia.
- cache/: artefatos intermediários por SHA-256 e configuração; removíveis,
  mas valiosos para não reprocessar. Não versionar com Git.

Arquivos CSV são UTF-8 com BOM para facilitar abertura no Excel. Para reduzir
risco de interpretar texto documental como fórmula, valores textuais que
começam com operadores são prefixados com apóstrofo nessa visualização.
Use JSONL para valores canônicos. Bboxes são em coordenadas da página
exibida; não se referem à numeração impressa. Nenhuma saída envia PDFs a
serviços externos.

## Validação realizada

- 8 testes unitários sintéticos, incluindo PDF duplicado, recuperação por
  cache, preservação de decisões, coordenadas de página rotacionada, datas,
  cultura, conflitos e ausência de duplicidade quando OCR e texto coincidem.
- Piloto real de 11 relatórios selecionados do acervo (Control Union, Genesis,
  FoodChain ID), 367 páginas. Na máquina de teste, Tesseract só tinha eng;
  365 páginas foram lidas pela camada nativa e 2 por OCR. A amostra não
  representa todo o acervo. Sem gabarito humano, acurácia não foi medida.
- O OCR não é validação independente; o denominador de campos existentes
  no documento não foi medido. Arquivos sem texto, aparentemente em branco
  ou com campos inconsistentes devem permanecer distinguíveis.

## Próxima etapa

Avaliar o piloto local por certificadora, versão e idioma. Construir amostra
adjudicada e escolher automaticamente uma rota mais especializada (por
exemplo, modelo de layout de documentos / VLM limitado a regiões difíceis).
Comparar WER/CER e acurácia de campos com gabarito; avaliar precisão/recall
por tipo de tabela e por critério. Só depois migrar a extração de evidências
para classificação de conformidade em separado. Nunca interpretar ausência
de evidência textual como descumprimento.
