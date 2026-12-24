"""A better junkyard helps the person who built it, not only hired hands."""
import io
import random
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from engine import parser, save
from main import Game


class YardSearchTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(random.setstate, random.getstate())
        random.seed(14)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        slots = patch.object(save, "SAVE_DIR", Path(temp.name))
        slots.start()
        self.addCleanup(slots.stop)
        self.g = Game()
        with redirect_stdout(io.StringIO()):
            self.g.new_game()
        self.play("skip", "switch steward")

    def play(self, *lines):
        with redirect_stdout(io.StringIO()) as out:
            for line in lines:
                self.g.handle_command(*parser.parse(line))
        return out.getvalue()

    def reload(self):
        self.play("save")
        with redirect_stdout(io.StringIO()):
            self.g = Game()
            self.g.load("tuft")

    def upgrade(self, *cost):
        self.g.steward.inventory.extend(cost)
        with patch("engine.dice.roll_4df", return_value=[1] * 4):
            self.assertIn("Upgraded", self.play("upgrade junkyard"))
        self.g.steward.inventory.clear()

    def search(self):
        """A search with flat dice, so only skill and the yard count."""
        with patch("engine.dice.roll_4df", return_value=[0] * 4):
            return self.play("scavenge")

    def test_each_upgrade_adds_one_more_find_a_day(self):
        # Miria's skill is 1 and each search that day is one harder.
        # Flat dice find something once, then twice, then three times.
        for finds, cost in ((1, ()), (2, ("metal_scraps", "metal_scraps", "rope")),
                            (3, ("ancient_alloys", "basic_tools", "wire"))):
            with self.subTest(finds=finds):
                if cost:
                    self.upgrade(*cost)
                    self.reload()
                    self.play("south", "west")
                log = [self.search() for _ in range(4)]
                self.assertEqual(["Found" in line for line in log],
                                 [n < finds for n in range(4)])
                self.assertEqual("sorted scrap" in log[0], finds > 1)
                self.play("rest", "south", "west")

    def test_yard_helps_the_explorer_at_home_but_not_away(self):
        self.upgrade("metal_scraps", "metal_scraps", "rope")
        self.play("switch explorer")
        self.assertIn("(+1)", self.search())
        self.play("east", "south", "seek dead ship")
        self.assertEqual(self.g.current_room().zone, "debris_field")
        self.assertNotIn("sorted scrap", self.search())


if __name__ == "__main__":
    unittest.main()
