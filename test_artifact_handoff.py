"""A handoff is still a choice, even after the group leaves and returns."""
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
from test_combat import handle


class ArtifactHandoffTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(random.setstate, random.getstate())
        random.seed(14)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        slots = patch.object(save, "SAVE_DIR", Path(tmp.name))
        slots.start()
        self.addCleanup(slots.stop)
        self.game = Game()
        with redirect_stdout(io.StringIO()):
            self.game.new_game()
        handle(self.game, "skip", "east", "south", "seek sun", "north", "take feather", "south")
        self.assertIn("wax_feather", self.game.explorer.inventory)
        self.assertNotIn("FEED", handle(self.game, "hint"))
        handle(self.game, "seek home", "north", "north")

    def reload(self, cls=Game):
        game = cls()
        with redirect_stdout(io.StringIO()):
            game.load("tuft")
        game.running = True
        return game

    def check_holder(self, game, role):
        self.assertEqual(game._locate_artifact("wax_feather"), ("inventory", "skerry", role))
        for name in ("steward", "explorer"):
            self.assertEqual(getattr(game, name).inventory.count("wax_feather"), int(name == role))

    def test_shared_pass_back_before_keeping(self):
        game = self.game
        handle(game, "players 4", "give feather to steward", "pass 4", "switch steward", "save")
        game = self.reload()
        self.check_holder(game, "steward")
        self.assertEqual(game.state["shared_turns"]["active"], 4)
        self.assertNotIn("white_steps", game.state["cleared_zones"])
        self.assertFalse(game._is_zone_depleted("white_steps"))
        hint = handle(game, "hint")
        for word in ("KEEP", "FEED"):
            self.assertIn(word, hint)
        for leak in ("motes", "craft", "fire"):
            self.assertNotIn(leak, hint.lower())
        handle(game, "give feather to explorer", "save")
        game = self.reload()
        self.check_holder(game, "explorer")
        self.assertNotIn("FEED", handle(game, "hint"))
        handle(game, "switch explorer", "keep feather", "save")
        self.assertEqual(self.reload().state["artifacts_status"]["wax_feather"], "kept")

    def test_other_pack_does_not_spoil_the_choice_at_the_pad(self):
        game = self.game
        handle(game, "switch steward", "south", "south")
        self.assertEqual(game.current_room().id, "skerry_landing")
        self.assertNotIn("FEED", handle(game, "hint"))

    def test_live_receiver_can_feed_once(self):
        self.game.save_game(silent=True)
        session = Session(self.reload(LiveGame))

        def move(seat, line):
            return session.turn(seat, line, session.view(seat))

        move("2", "switch steward")
        move("1", "give feather to steward")
        session = Session(self.reload(LiveGame))
        self.check_holder(session.game, "steward")
        self.assertNotIn("white_steps", session.game.state["cleared_zones"])
        before = session.game.seed.motes
        move("1", "feed feather")
        self.assertEqual(session.game.seed.motes, before)
        move("2", "feed feather")
        move("2", "feed feather")
        game = self.reload(LiveGame)
        self.assertEqual(game.seed.motes, before + 6)
        self.assertEqual(game.state["zones_cleared"], 1)
        self.assertIsNone(game.artifacts_db["wax_feather"]["location"])

    def test_old_handoff_repairs_location_without_reversing_credit(self):
        game = self.game
        handle(game, "give feather to steward")
        game._move_artifact("wax_feather", "inventory", "explorer")
        game.state["artifacts_status"]["wax_feather"] = "given"
        game._on_artifact_resolved("wax_feather")
        game.save_game(silent=True)
        game = self.reload()
        self.check_holder(game, "steward")
        handle(game, "switch steward", "keep feather")
        self.assertEqual(game.state["zones_cleared"], 1)
