"""Exercise the real start menu without a player's save folder."""
import io
import random
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from engine import save
from main import Game


class WorldMenuTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(random.setstate, random.getstate())
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        slots = patch.object(save, "SAVE_DIR", Path(temp.name))
        slots.start()
        self.addCleanup(slots.stop)
        state = save.new_game_state()
        state["world_seed_name"] = "Blue Sky"
        save.save_game(state)

    def menu(self, *answers):
        game = Game()
        output = io.StringIO()
        with redirect_stdout(output), patch("builtins.input", side_effect=[*answers, EOFError()]), \
                patch.object(game, "run") as run, patch.object(game, "new_game") as new:
            game.start()
        return game, output.getvalue(), run.call_count, new.call_count

    def test_bad_guesses_retry_by_name_without_writes(self):
        slot = save.SAVE_DIR / "blue-sky.json"
        before = slot.read_bytes()
        for answer in ("blue SKY", "LOAD Blue Sky", "1"):
            game, out, runs, starts = self.menu("0", "99", "load", "lost", answer)
            self.assertEqual(out.count("Pick a number"), 4)
            self.assertEqual((runs, starts), (1, 0))
            self.assertEqual(game.seed_name, "Blue Sky")
            self.assertEqual(slot.read_bytes(), before)

    def test_ambiguous_name_and_eof(self):
        choices = [("a", {"seed_name": "Oak", "phase": "explorer", "day": 1}),
                   ("b", {"seed_name": "OAK", "phase": "steward", "day": 3})]
        with patch.object(save, "list_saves", return_value=choices):
            _, out, runs, starts = self.menu("oak")
            self.assertIn("More than one world", out)
            self.assertEqual((runs, starts), (0, 0))

    def test_load_number_is_a_name_and_menu_number_still_works(self):
        self.assertEqual(self.menu("load 2")[2:], (0, 0))
        self.assertEqual(self.menu("2")[2:], (1, 1))
        state = save.new_game_state()
        state["world_seed_name"] = "3"
        save.save_game(state)
        game, _, runs, starts = self.menu("load 3")
        self.assertEqual((runs, starts), (1, 0))
        self.assertEqual(game.seed_name, "3")
