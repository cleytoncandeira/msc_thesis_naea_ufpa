import sys
import unittest
from pathlib import Path

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from rtrs_pipeline.analysis import classify, link, role, score, validate
from rtrs_pipeline.spatial import spatial


class Analysis(unittest.TestCase):
    def test_spatial(self):
        body = "Há registros de treinamento de funcionários."
        ctx = dict(
            criterion_id="1.1",
            layout="mixed_columns",
            raw_context="1.1. Regra\n" + body,
        )
        words = [
            [5, 2, 10, 4, "1.1."],
            [15, 2, 48, 4, "Regra"],
            [5, 10, 80, 12, body],
            [5, 20, 20, 22, "1.2."],
        ]
        page = dict(tables=[], words=words)
        self.assertEqual(spatial(ctx, page)[1], body)
        self.assertFalse(spatial(ctx, dict(page, words=words + [words[0]]))[1])
        self.assertFalse(spatial(dict(ctx, raw_context="1.1. Outra regra"), page)[1])

    def test_merged(self):
        ctx = dict(layout="overlapping_context", criterion_id="1.1")
        table = dict(rows=[["1.1\nAuditoria " + "texto " * 15]], cells=[[[1, 2, 3, 4]]])
        self.assertTrue(spatial(ctx, dict(tables=[table]))[1])
        self.assertFalse(spatial(ctx, dict(tables=[table, table]))[1])

    def test_screen(self):
        for t, v in [
            (None, "sem_texto"),
            ("Não houve NC", "negated"),
            ("Não se aplica", "na_candidato"),
            ("Criterio no cumple", "negativo_explicito"),
            ("Dados insuficientes", "indeterminado"),
            ("NC permanece aberta. NC encerrada", "sinais_mistos"),
        ]:
            self.assertEqual(classify(t), v)

    def test_identity(self):
        self.assertEqual(role("Grupo de produtores"), "grupo")
        self.assertEqual(link("fazendaverde", "agrofazendaverde"), "nome_contido")
        self.assertEqual(link("joao", "joaoltda"), "revisar_vinculo")

    def test_validate(self):
        r = dict(
            block_id="a",
            indicator="1.1.1",
            decision="C",
            reviewer="r",
            source="p4",
            entity_id="A",
            norm_confirmed="BR_SOJA_4.0",
        )
        keys = {("a", "1.1.1")}
        validate([r], keys)
        for rows in [
            [r, r],
            [dict(r, source="")],
            [dict(r, norm_confirmed="3.1")],
            [dict(r, indicator="4.1.1")],
        ]:
            with self.assertRaises(ValueError):
                validate(rows, keys)

    def test_score(self):
        with duckdb.connect() as db:
            db.execute(
                "create table review_indicators as select 'b' block_id,i indicator from range(108) t(i)"
            )
            db.execute(
                "create table adjudicated as select *, 'e' entity_id,case when indicator=0 then 'NC' when indicator=1 then 'NA' else 'C' end decision from review_indicators where indicator<107"
            )
            score(db)
            self.assertIsNone(
                db.execute("select balance from block_scores").fetchone()[0]
            )
            db.execute("insert into adjudicated values ('b',107,'e','C')")
            self.assertEqual(
                db.execute(
                    "select balance,compliance_pct from entity_scores"
                ).fetchone(),
                (105, 99.07),
            )
            db.execute("update adjudicated set decision='NA'")
            self.assertFalse(db.execute("select * from entity_scores").fetchall())

    def test_documentary_absence(self):
        from rtrs_pipeline.analysis import documentary

        with duckdb.connect() as db:
            db.execute(
                """create table assessment as select 'b' block_id,'p' pdf,c criterion_id,1 marker_page,false possible_blank,'3.1' version_hint,null org_key,'original' origin,v passage from (values ('1.1',null),('1.2',' '),('1.3','0'),('2.1','texto')) t(c,v)"""
            )
            db.execute(
                """create table cell_sources as select 'b' block_id,'1.1' criterion_id,'match' as role,'0' as "value" from range(2)"""
            )
            documentary(db)
            self.assertEqual(
                db.execute(
                    "select basis,points from criterion_scores order by criterion_id"
                ).fetchall(),
                [("zero", -1), ("vazio", -1), ("zero", -1), ("texto_pendente", None)],
            )
            self.assertEqual(
                db.execute(
                    "select partial_balance,balance from documentary_scores"
                ).fetchone(),
                (-3, None),
            )

    def test_se_not_nc(self):
        with duckdb.connect() as db:
            db.execute(
                "create table review_indicators as select 'b' block_id,i indicator from range(2) t(i)"
            )
            db.execute(
                "create table adjudicated as select *, 'e' entity_id,case when indicator=0 then 'SE' else 'C' end decision from review_indicators"
            )
            score(db)
            self.assertEqual(
                db.execute(
                    "select nc,se,balance,compliance_pct from entity_scores"
                ).fetchone(),
                (0, 1, 0, 50),
            )
