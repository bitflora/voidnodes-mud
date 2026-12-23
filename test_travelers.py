"""A rescued person is in one place at a time, on the road or at home."""
import io
import random
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from engine import parser, recruit, save
from live import LiveGame, Session
from main import Game


class TravelerTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(random.setstate, random.getstate())
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        slots = patch.object(save, "SAVE_DIR", Path(tmp.name))
        slots.start()
        self.addCleanup(slots.stop)

    def rescue(self, cls=Game, size=1):
        """Skip the opening, win over one person and stay out at the wreck."""
        random.seed(0)
        game = cls()
        with redirect_stdout(io.StringIO()):
            game.new_game()
            game.cmd_skip([])
        if size > 1:
            self.play(game, f"players {size}")
        self.play(game, "east", "south", "seek dead ship")
        self.npc = game.current_room().npcs[0]
        self.play(game, "recruit " + self.npc)
        with redirect_stdout(io.StringIO()):
            while game.in_recruit:
                steps = recruit.get_available_directions(game.recruit_state)
                game._handle_recruit_input(steps[0] if steps else "quit")
        self.assertEqual(game.state["recruited_npcs"], [self.npc])
        return game

    def play(self, game, *lines):
        with redirect_stdout(io.StringIO()) as log:
            for line in lines:
                game.handle_command(*parser.parse(line))
        return log.getvalue()

    def reload(self, game):
        resumed = type(game)()
        with redirect_stdout(io.StringIO()):
            resumed.load(save._slot_name_for(game.seed_name))
        return resumed

    def assert_on_the_road(self, game):
        npc = game.npcs_db[self.npc]
        self.assertTrue(npc["following"])
        self.assertEqual(npc["assignment"], "idle")
        self.assertIsNone(npc.get("settled_room"))
        self.assertEqual(npc["location"], game.state["explorer_location"])
        self.assertEqual([r.id for r in game.rooms.values() if self.npc in r.npcs], [])

    def test_home_cannot_give_a_traveler_a_job_or_bed(self):
        for size in range(1, 5):
            with self.subTest(size=size):
                game = self.rescue(size=size)
                self.play(game, *(["pass"] if size > 1 else []), "switch steward")
                for line in ("assign {} salvage", "assign {} sort salvage",
                             "settle {}", "settle {} in junkyard"):
                    self.assertIn("is out with Sevarik", self.play(game, line.format(self.npc)), line)
                    self.assert_on_the_road(game)
                self.play(game, "rest", "save")
                self.assert_on_the_road(self.reload(game))

                # The same words work once they are both home.
                self.play(game, "switch explorer", "seek home", "switch steward")
                self.assertIn("Junkyard", self.play(game, f"settle {self.npc} in junkyard"))
                npc = game.npcs_db[self.npc]
                self.assertEqual((npc["location"], npc["assignment"]), ("skerry_junkyard", "salvage"))

    def test_explorer_can_still_settle_a_friend_at_home(self):
        game = self.rescue()
        self.play(game, "seek home")
        self.assertIn("settles in", self.play(game, "settle " + self.npc))
        self.assertEqual(game.npcs_db[self.npc]["location"], "skerry_central")

    def test_friend_who_leaves_again_is_not_left_behind(self):
        for trip in ("seek white steps", "north"):
            with self.subTest(trip=trip):
                game = self.rescue()
                self.play(game, "seek home", "switch steward", "switch explorer", trip)
                self.assert_on_the_road(game)

    def test_live_steward_cannot_call_a_traveler_home(self):
        for seat in ("2", "3", "4"):
            with self.subTest(seat=seat):
                game = self.rescue(LiveGame)
                game.running = True
                session = Session(game)

                def turn(who, line):
                    return session.turn(who, line, session.view(who))

                turn(seat, "switch steward")
                self.assertIn("is out with Sevarik", turn(seat, f"assign {self.npc} salvage"))
                turn("1", "look")
                self.assert_on_the_road(session.game)
                turn("1", "seek home")
                self.assertIn("settles into", turn(seat, f"settle {self.npc} in junkyard"))
                turn("1", "seek white steps")
                npc = session.game.npcs_db[self.npc]
                self.assertEqual((npc["location"], npc["following"]), ("skerry_junkyard", False))
                self.assertIn(self.npc, session.game.rooms["skerry_junkyard"].npcs)
