import json
import unittest

import tiles
from tiles import Tile


def noop():
    pass


class TileTests(unittest.TestCase):
    def test_defaults_keep_order_and_map_sizes_to_columns(self):
        ts = [Tile("a", "A", noop, "L"), Tile("b", "B", noop, "S"), Tile("c", "C", noop, show=False),
              Tile("d", "D", noop)]
        self.assertEqual(tiles.defaults(ts), [{"id": "a", "title": "A", "w": 8}, {"id": "b", "title": "B", "w": 4},
                                              {"id": "d", "title": "D", "w": 12}])

    def test_bar_carries_defaults_as_escaped_json(self):
        html = tiles._bar("overview", [Tile("x", 'Say "hi" <b>', noop, "M")])
        self.assertIn('data-page="overview"', html)
        self.assertNotIn("<b>", html.split('data-def="')[1].split('"')[0])

    def test_script_embeds_the_grid_code_without_closing_the_tag_early(self):
        inner = tiles.SCRIPT[len("<script>"):-len("</script>")]
        self.assertNotIn("</script", inner)
        self.assertIn(json.dumps("tradotx.layout.v2")[1:-1], inner)


if __name__ == "__main__":
    unittest.main()
