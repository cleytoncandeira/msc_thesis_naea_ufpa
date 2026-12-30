import unittest

import numpy as np

from rtrs_pipeline import farms, fetch_national


class Reply:
    def __init__(self, doc):
        self.doc = doc

    def raise_for_status(self):
        pass

    def json(self):
        return self.doc


class Truncating:
    """Servidor que devolve no máximo duas feições por consulta."""

    points = [("a", -55.9, -12.9), ("b", -55.1, -12.9), ("c", -55.9, -12.1), ("d", -55.1, -12.1)]

    def get(self, url, params, timeout):
        assert params["version"] == "1.0.0" and "typeName" in params
        box = [float(v) for v in params["CQL_FILTER"].split("BBOX(geom,")[1].split(")")[0].split(",")]
        hit = [{"id": i} for i, x, y in self.points if box[0] <= x <= box[2] and box[1] <= y <= box[3]]
        return Reply({"numberMatched": len(hit), "features": hit[:2]})


class FarmTests(unittest.TestCase):
    def test_cluster_joins_only_close_points(self):
        sites = farms.cluster({(-55.0, -12.0): {"a"}, (-55.0, -12.005): {"b"}, (-55.0, -12.1): {"c"}})
        self.assertEqual(sorted(len(s["blocks"]) for s in sites), [1, 2])

    def test_prodes_area_and_missing_coverage(self):
        site = dict(lon=-55.0, lat=-12.0)
        ring = farms.disk(-55.0, -12.0, 80)
        polys = farms.features(
            {"features": [{"properties": {"year": 2020}, "geometry": {"type": "Polygon", "coordinates": ring}}]}
        )
        out = farms.rings_prodes(site, polys, farms.bbox(-55.0, -12.0, 30))
        self.assertAlmostEqual(out[10][farms.YEARS.index(2020)] / (np.pi * 100 * 100), 1, places=2)
        self.assertEqual(out[10][farms.YEARS.index(2019)], 0.0)
        self.assertIsNone(out[50])

    def test_truncated_wfs_is_split_until_complete(self):
        found = fetch_national.wfs_features(Truncating(), "x", [-56, -13, -55, -12])
        self.assertEqual(sorted(found), ["a", "b", "c", "d"])

    def test_empty_probe_aborts_and_old_files_are_ignored(self):
        class Empty:
            def get(self, url, params, timeout):
                return Reply({"numberMatched": 0, "features": []})

        with self.assertRaises(ValueError):
            fetch_national.probe(Empty(), {"amazon": "a", "cerrado": "c"})
        self.assertFalse(farms.current({"features": []}))

    def test_request_retries_before_giving_up(self):
        calls = []

        def flaky():
            calls.append(1)
            if len(calls) < 3:
                raise OSError("rede")
            return Reply({})

        fetch_national.request(flaky, wait=0)
        self.assertEqual(len(calls), 3)

    def test_every_biome_layer_is_required(self):
        xml = "".join(f"<Name>prodes-{b}-nb:yearly_deforestation</Name>" for b in fetch_national.BIOMES)
        self.assertEqual(len(fetch_national.biome_layers(xml)), 6)
        with self.assertRaises(ValueError):
            fetch_national.biome_layers("<Name>prodes-amazon-nb:yearly_deforestation_biome</Name>")

    def test_ndvi_and_offset(self):
        value, valid = fetch_national.ndvi_value(
            np.array([[2000, 0]]), np.array([[4000, 0]]), np.array([[4, 9]]), -1000
        )
        self.assertEqual((value, valid), (0.5, 50.0))
        self.assertEqual(fetch_national.boa_offset({"s2:processing_baseline": "05.00"}), -1000)
        self.assertEqual(fetch_national.boa_offset({"earthsearch:boa_offset_applied": True}), 0)

    def test_ndvi_resumes_only_missing_season(self):
        sites = [{"lon": -55.0, "lat": -12.0}]
        key = farms.site_key(-55.0, -12.0)
        all_jobs = fetch_national.ndvi_jobs(sites, [])
        self.assertEqual(len(all_jobs), len(fetch_national.NDVI_YEARS) * len(fetch_national.SEASONS))
        year, season = all_jobs[0][1:]
        left = fetch_national.ndvi_jobs(sites, [{"site": key, "year": str(year), "season": season}])
        self.assertEqual(left, all_jobs[1:])


if __name__ == "__main__":
    unittest.main()
