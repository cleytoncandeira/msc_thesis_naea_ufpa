import unittest

from rtrs_pipeline import coordinates, members


class MembersTest(unittest.TestCase):
    def test_name_and_coordinate_of_the_same_row(self):
        page = (
            "Nome da Fazenda\n46°39’57,3  08°40’44,5\nFazenda Chapadão  Tasso Fragoso  4.435,72\n"
            "45°46’48,4  08°17’31,1\nFazenda Sapucaí  Tasso Fragoso  3.694,37\nFazenda Sem Ponto  Balsas"
        )
        out = {name: point for name, _, point in members.read_page(page)}
        self.assertEqual(out["Chapadão"], (-46.6659, -8.679))
        self.assertEqual(out["Sapucaí"], (-45.7801, -8.292))
        self.assertIsNone(out["Sem Ponto"])

    def test_town_glued_to_the_name_is_removed(self):
        self.assertEqual(members.trim("BAIXÃO PRETO RIACHÃO", {"riachao"}), "BAIXÃO PRETO")
        self.assertEqual(members.trim("Santa Maria", {"santamaria"}), "Santa Maria")

    def test_row_without_coordinate_does_not_take_the_neighbour(self):
        page = (
            "Nome da Fazenda\nFazenda Um  Latitude: 12°10'00\" S Longitude: 55°10'00\" W\n"
            "Fazenda Dois  sem dado\nFazenda Tres  Latitude: 12.30’00” S Longitude: 55.30’00” O"
        )
        out = {name: point for name, _, point in members.read_page(page)}
        self.assertIsNone(out["Dois"])
        self.assertEqual(out["Tres"], (-55.5, -12.5))

    def test_numbered_table_without_the_word_farm(self):
        page = (
            '#  Nome da Fazenda  Coordenadas\n09°45\'52,79" S\n1  Buriti  Arilton  9.893,6\n53°34\'30,86" W\n'
            '12°19\'47\'\' S\n2  Damo  Fabiano  100,0\n54°10\'00\'\' W'
        )
        rows, after = members.numbered_rows(members.cells(page), 1)
        self.assertEqual(after, 3)
        out = {name: point for name, _, point in members.read_page(page, rows=rows)}
        self.assertEqual(out["Buriti"], (-53.5752, -9.7647))
        self.assertEqual(out["Damo"], (-54.1667, -12.3297))

    def test_stray_angle_at_the_end_does_not_shift_the_rows(self):
        page = (
            "12°20'03,3'' | 1 | Serrinha | S 55°58'27,3'' W | 1714 | 13°12'11,05\" | 2 | Magiana | "
            "S 55°13'09,06\"W | 5779,7 | Hilário | 12,818297"
        )
        points = [p[:2] for p in coordinates.parse(page, members.municipal.BRAZIL, loose=True)]
        self.assertEqual(points, [(-55.974250, -12.334250), (-55.219183, -13.203069)])

    def test_narrative_page_is_not_a_list(self):
        self.assertEqual(members.read_page("Na Fazenda Ouro Branco foi verificado o e-mail."), [])


if __name__ == "__main__":
    unittest.main()
