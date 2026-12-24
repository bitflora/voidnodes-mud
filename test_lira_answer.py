"""When Lira asks about tools, she hears the answer wherever she is."""
import io
import random
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from engine import parser, save
from main import Game


class LiraAnswerTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(random.setstate, random.getstate())
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        slots = patch.object(save, "SAVE_DIR", Path(temp.name))
        slots.start()
        self.addCleanup(slots.stop)
        self.start()

    def start(self):
        random.seed(5)
        self.g = Game()
        with redirect_stdout(io.StringIO()):
            self.g.new_game()
        self.play("skip", "east", "south", "seek green light", "north", "north")
        self.assertEqual(self.g.current_room().id, "vw_greenhouse")

    def play(self, *lines):
        with redirect_stdout(io.StringIO()) as out:
            for line in lines:
                self.g.handle_command(*parser.parse(line))
        return out.getvalue()

    def reload(self):
        self.play("save")
        slot = save._slot_name_for(self.g.state["world_seed_name"])
        self.g = Game()
        with redirect_stdout(io.StringIO()):
            self.g.load(slot)

    def join(self):
        """She said yes on the recruit board before anyone asked about tools."""
        self.g.current_room().remove_npc("lira")
        self.g.npcs_db["lira"].update(recruited=True, following=True, location="vw_greenhouse")
        self.g.state["recruited_npcs"].append("lira")

    def quest(self):
        return self.g.state.get("quests", {}).get("verdant_bloom", {}).get("status")

    def test_a_friend_on_the_road_hears_the_answer(self):
        for answer in ("yes", "no"):
            with self.subTest(answer=answer):
                self.start()
                self.join()
                self.play("north")
                self.assertEqual(self.g.current_room().id, "vw_root_wall")
                self.assertIn("SAY YES or SAY NO", self.play("greet lira"))
                self.reload()
                self.assertIn("Quest started", self.play(f"say {answer}"))
                self.assertEqual(self.quest(), "active")
                self.play("west")
                self.assertEqual(self.g.current_room().id, "vw_control")

    def test_she_still_hears_the_answer_in_her_greenhouse(self):
        self.assertIn("SAY YES or SAY NO", self.play("greet lira"))
        self.assertIn("Quest started", self.play("say yes"))
        self.assertEqual(self.quest(), "active")

    def test_walking_off_drops_the_question(self):
        self.join()
        self.play("north", "greet lira", "south")
        self.assertNotIn("Quest started", self.play("say yes"))
        self.assertIsNone(self.quest())


if __name__ == "__main__":
    unittest.main()
