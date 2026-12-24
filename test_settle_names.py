"""An upgrade gives a room a new name. The old name should still find it."""
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from engine import parser, save
from main import Game


class SettleNameTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        slots = patch.object(save, "SAVE_DIR", Path(temp.name))
        slots.start()
        self.addCleanup(slots.stop)
        self.g = Game()
        with redirect_stdout(io.StringIO()):
            self.g.new_game()
        self.play("skip", "switch steward")
        self.emmy = self.g.npcs_db["emmy"]
        self.emmy.update(recruited=True, following=False, location="skerry_central")
        self.g.state["recruited_npcs"].append("emmy")

    def play(self, *lines):
        with redirect_stdout(io.StringIO()) as out:
            for line in lines:
                self.g.handle_command(*parser.parse(line))
        return out.getvalue()

    def upgrade(self, name, *pack):
        self.g.steward.inventory[:] = pack
        with patch("engine.dice.roll_4df", return_value=[1] * 4):
            self.assertIn("Upgraded", self.play(f"upgrade {name}"))

    def test_the_first_name_still_works_after_an_upgrade(self):
        self.upgrade("junkyard", "metal_scraps", "metal_scraps", "rope")
        self.upgrade("shelter", *["metal_scraps"] * 3, *["torn_fabric"] * 2)
        for words, room in (("junkyard", "skerry_junkyard"), ("shelter", "skerry_shelter"),
                            ("salvage yard", "skerry_junkyard"), ("barracks", "skerry_shelter")):
            with self.subTest(words=words):
                self.emmy["settled_room"] = None
                self.assertIn("Emmy settles into", self.play(f"settle emmy in {words}"))
                self.assertEqual(self.emmy["settled_room"], room)
        self.play("save")
        with redirect_stdout(io.StringIO()):
            slot = save._slot_name_for(self.g.state["world_seed_name"])
            self.g = Game()
            self.g.load(slot)
        self.assertEqual(self.g.npcs_db["emmy"]["settled_room"], "skerry_shelter")
        self.assertIn("moves from Barracks to Salvage Yard", self.play("settle emmy in junkyard"))

    def test_other_words_still_find_nothing(self):
        for words in ("skerry", "workshop", "ship"):
            with self.subTest(words=words):
                self.assertIn("No skerry room", self.play(f"settle emmy in {words}"))
                self.assertIsNone(self.emmy.get("settled_room"))


if __name__ == "__main__":
    unittest.main()
