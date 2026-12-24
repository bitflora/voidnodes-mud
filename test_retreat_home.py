"""RETREAT with no foe near is a trip home. It takes the same day SEEK HOME does."""
import io
import random
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from engine import parser, save
from main import Game


class RetreatHomeTests(unittest.TestCase):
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
        self.play("skip", "east", "south")
        self.assertEqual(self.g.current_room().id, "skerry_landing")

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

    def test_both_ways_home_take_one_day_and_no_motes(self):
        for way in ("seek home", "retreat"):
            with self.subTest(way=way):
                self.start()
                self.play("seek dead ship", "scavenge")
                motes = self.g.seed.motes
                self.g.explorer.fate_points = 0
                with patch("commands.story.random.random", return_value=0.99):
                    text = self.play(way)
                self.assertIn("You reach home at dawn. It is day 2.", text)
                self.reload()
                self.assertEqual(self.g.state["explorer_location"], "skerry_landing")
                self.assertEqual(self.g.state["day"], 2)
                self.assertEqual(self.g.seed.motes, motes)
                # A new day brings back fate and lets old rooms be searched again.
                self.assertEqual(self.g.explorer.fate_points, self.g.explorer.refresh)
                self.assertEqual(self.g.state["scavenge_counts"], {})

    def test_retreat_works_from_deep_in_a_place_and_brings_a_friend(self):
        self.play("seek dead ship", "north", "east")
        self.assertEqual(self.g.current_room().id, "df_control_room")
        emmy = self.g.npcs_db["emmy"]
        emmy.update(recruited=True, following=True, location="df_control_room")
        self.g.state["recruited_npcs"].append("emmy")
        self.play("retreat")
        self.reload()
        self.assertEqual(self.g.state["day"], 2)
        self.assertEqual(self.g.state["explorer_location"], "skerry_landing")
        self.assertEqual(self.g.npcs_db["emmy"]["location"], "skerry_landing")

    def test_retreat_at_home_moves_no_one_and_takes_no_time(self):
        self.play("north", "north")
        room = self.g.current_room().id
        self.assertNotEqual(room, "skerry_landing")
        self.assertIn("already home", self.play("retreat"))
        self.assertEqual(self.g.current_room().id, room)
        self.assertEqual(self.g.state["day"], 1)

    def test_retreat_from_a_fight_still_costs_motes_and_one_day(self):
        self.play("seek dead ship", "north")
        motes = self.g.seed.motes
        with redirect_stdout(io.StringIO()):
            self.g._start_combat("rat_swarm")
        with patch("commands.story.random.random", return_value=0.99):
            self.play("retreat")
        self.assertEqual(self.g.seed.motes, motes - 5)
        self.assertEqual(self.g.state["day"], 2)
        self.assertFalse(self.g.in_combat)


if __name__ == "__main__":
    unittest.main()
