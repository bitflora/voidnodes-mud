"""Follow the clues on the landing pad without knowing any zone names."""
import io
import random
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from engine import parser, save
from main import Game


class LandingLightTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(random.setstate, random.getstate())
        random.seed(3)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        slots = patch.object(save, "SAVE_DIR", Path(tmp.name))
        slots.start()
        self.addCleanup(slots.stop)
        game = Game()
        with redirect_stdout(io.StringIO()):
            game.new_game()
            for line in ("skip", "east", "south", "save"):
                game.handle_command(*parser.parse(line))
        self.slot = save._slot_name_for(game.state["world_seed_name"])
        self.motes = game.seed.motes

    def travel(self, clue, setup=None):
        game = Game()
        with redirect_stdout(io.StringIO()):
            game.load(self.slot)
            if setup:
                setup(game)
            game.handle_command(*parser.parse("seek " + clue))
        return game.current_room().id, game.seed.motes

    def test_room_words_and_old_aspects_after_reload(self):
        for clue, room in (("the sun far below", "ws_shore"), ("sun", "ws_shore"),
                           ("bits of a ship", "df_entrance"), ("dead ship", "df_entrance"),
                           ("the blue light", "ct_entrance"), ("ice", "fw_entrance"),
                           ("green light in the void", "vw_airlock")):
            with self.subTest(clue=clue):
                self.assertEqual(self.travel(clue), (room, self.motes - 1))

    def test_no_guess_or_extra_crossing(self):
        for clue in ("light", "blue green light", "blue ship", "red light"):
            with self.subTest(clue=clue):
                self.assertEqual(self.travel(clue), ("skerry_landing", self.motes))
        self.assertEqual(self.travel("ice", lambda g: g.current_room().exits.pop("west")),
                         ("skerry_landing", self.motes))
        self.assertEqual(self.travel("ice", lambda g: g.seed.spend_motes(self.motes - 1)),
                         ("skerry_landing", 1))
