-- Execute no consolidado.duckdb com DuckDB 2.0.1.
SELECT * FROM catalogo ORDER BY esquema,tabela;
SELECT * FROM auditoria.saldos ORDER BY year,version,criterion;
SELECT * FROM brasil.resumo WHERE uf='BR' ORDER BY year;
SELECT name,uf,tonnes FROM brasil.sem_ponto WHERE year=2024 ORDER BY tonnes DESC LIMIT 20;
SELECT layer, count(*) recortes, count(*) FILTER (WHERE anos_prodes>0) com_intersecao
FROM ambiente.por_recorte GROUP BY layer;
