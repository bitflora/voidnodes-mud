"""A night at home cannot spend a friend's trip back."""
import io
import random
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from engine import save
from live import LiveGame, Session
from main import Game
from models.world_seed import FEELINGS
from test_combat import handle


class DawnReserveTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(random.setstate, random.getstate())
        random.seed(3)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        slots = patch.object(save, "SAVE_DIR", Path(tmp.name))
        slots.start()
        self.addCleanup(slots.stop)
        luck = patch("commands.story.random.random", return_value=0.99)
        luck.start()
        self.addCleanup(luck.stop)
        game = self.game = LiveGame()
        with redirect_stdout(io.StringIO()):
            game.new_game()
            game.cmd_skip([])
        game.running = True
        game.state["beacons"] = {"debris_field": "df_entrance"}
        game.skerry.dynamic_aspects.append("Unresolved Dispute")
        game.seed.motes = 3

    def resume(self, cls=Game):
        game = cls()
        with redirect_stdout(io.StringIO()):
            game.load("tuft")
        game.running = True
        return game

    def test_last_mote_at_home_survives_dawn_and_reload(self):
        log = handle(self.game, "switch steward", "seek debris", "seek home", "save")
        home = self.resume()
        self.assertEqual(home.current_room().id, "skerry_landing")
        self.assertEqual(home.seed.motes, 1)
        self.assertTrue(home.seed.alive)
        self.assertIn("Unresolved Dispute", home.skerry.dynamic_aspects)
        self.assertNotIn("(-1 mote)", log)

    def test_explorer_return_leaves_live_steward_a_fare(self):
        self.game.seed.motes = 4
        session = Session(self.game)

        def play(seat, line):
            return session.turn(seat, line, session.view(seat))

        play("2", "switch steward")
        play("2", "seek debris")
        for line in ("east", "south", "seek sun", "seek home"):
            play("1", line)
        session = Session(self.resume(LiveGame))
        self.assertEqual(session.view("1"), (2, "skerry_landing"))
        self.assertEqual(session.view("2"), (2, "df_entrance"))
        self.assertEqual(session.game.seed.motes, 2)
        self.assertIn("cost 1 mote", play("2", "seek home"))
        self.assertEqual(session.view("2"), (3, "skerry_landing"))
        self.assertEqual(session.game.seed.motes, 1)
        self.assertTrue(session.game.seed.alive)

    def test_report_only_counts_motes_paid(self):
        self.game.seed.motes = 2
        self.game.skerry.dynamic_aspects.extend(["Neglected Garden", "Doubts About Leadership"])
        log = handle(self.game, "rest")
        self.assertEqual(self.game.seed.motes, 1)
        self.assertIn("(-1 mote)", log)
        self.assertNotIn("(-3 motes)", log)

    def test_seed_voice_does_not_issue_commands(self):
        for lines in FEELINGS.values():
            for line in lines:
                self.assertNotIn("CHECK", line)
