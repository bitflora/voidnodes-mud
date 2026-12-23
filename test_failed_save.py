"""A failed save must not close a solo or shared game or lose the session."""
import io
import json
import os
import random
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from engine import recruit, save
from main import Game

STASIS = "Placing you in stasis"


class FailedSaveTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(random.setstate, random.getstate())
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        slots = patch.object(save, "SAVE_DIR", self.folder)
        slots.start()
        self.addCleanup(slots.stop)

        # Fail at the last step of a save, as a full disk or a locked file can.
        self.broken = False
        replace = os.replace

        def maybe_replace(src, dst):
            if self.broken:
                raise OSError("disk full")
            return replace(src, dst)

        disk = patch("os.replace", side_effect=maybe_replace)
        disk.start()
        self.addCleanup(disk.stop)

    def fresh(self, size=1):
        """Day one with the last of `size` players holding the turn, saved once."""
        random.seed(17)
        self.broken = False
        for old in self.folder.iterdir():
            old.unlink()
        game = Game()
        with redirect_stdout(io.StringIO()):
            game.new_game()
            game.cmd_skip([])
            if size > 1:
                game.cmd_players([str(size)])
                game.cmd_pass([str(size)])
            game.save_game()
        self.file = self.folder / f"{save._slot_name_for(game.state['world_seed_name'])}.json"
        self.good = self.file.read_bytes()
        return game

    def play(self, game, lines):
        """Run the real loop. `lines` may be a generator that breaks the disk."""
        with redirect_stdout(io.StringIO()) as log, patch("builtins.input", side_effect=lines):
            game.run()
        self.log = log.getvalue()
        return self.log

    def resume(self):
        game = Game()
        with redirect_stdout(io.StringIO()):
            game.load(self.file.stem)
        return game

    def assertOldSaveIntact(self):
        self.assertEqual(self.file.read_bytes(), self.good)
        self.assertEqual([p.name for p in self.folder.iterdir()], [self.file.name])

    def test_save_can_be_tried_again(self):
        for size in range(1, 5):
            with self.subTest(size=size):
                game = self.fresh(size)

                def lines():
                    yield "east"
                    self.broken = True
                    yield "save"
                    self.assertOldSaveIntact()
                    self.broken = False
                    yield "save"
                    # Read the disk here. Leaving the loop would save again.
                    resumed = self.resume()
                    self.assertEqual(resumed.state["explorer_location"], "skerry_central")
                    self.assertEqual(resumed.state.get("shared_turns"),
                                     {"count": size, "active": size} if size > 1 else None)
                    yield "quit"

                log = self.play(game, lines())
                self.assertEqual(log.count("Save failed"), 1)
                self.assertIn("Type SAVE to try again", log)

    def test_quit_waits_for_a_good_save(self):
        for size in range(1, 5):
            with self.subTest(size=size):
                game = self.fresh(size)

                def lines():
                    yield "east"
                    self.broken = True
                    yield "quit"
                    self.assertTrue(game.running)
                    self.assertOldSaveIntact()
                    yield "west"
                    self.broken = False
                    yield "quit"
                    self.fail("QUIT did not end the game after a good save.")

                log = self.play(game, lines())
                self.assertEqual(log.count("Save failed"), 1)
                self.assertEqual(log.count(STASIS), 1)
                self.assertEqual(self.resume().state["explorer_location"], "skerry_junkyard")

    def test_ctrl_c_warns_once_then_leaves(self):
        for first in ("quit", KeyboardInterrupt):
            with self.subTest(first=first):
                game = self.fresh(2)

                def lines():
                    self.broken = True
                    yield first
                    self.assertTrue(game.running)
                    # Playing on asks again, so one slip later is safe too.
                    yield "east"
                    yield KeyboardInterrupt
                    self.assertTrue(game.running)
                    yield KeyboardInterrupt
                    self.fail("A second Ctrl-C did not leave.")

                log = self.play(game, lines())
                self.assertIn("press Ctrl-C", log)
                self.assertNotIn(STASIS, log)
                self.assertOldSaveIntact()

    def test_ctrl_c_still_saves_and_leaves_at_once(self):
        game = self.fresh(2)
        log = self.play(game, ["east", KeyboardInterrupt])
        self.assertEqual(log.count(STASIS), 1)
        self.assertEqual(self.resume().state["explorer_location"], "skerry_central")

    def test_ctrl_c_during_a_write_keeps_the_turn(self):
        game = self.fresh(2)
        dump, stops = json.dump, [KeyboardInterrupt]

        def cut_short(state, file, **options):
            if stops:
                file.write('{"day": ')
                raise stops.pop()
            dump(state, file, **options)

        with patch("json.dump", side_effect=cut_short):
            self.play(game, ["east", "save"])
        self.assertEqual(self.resume().state["explorer_location"], "skerry_central")
        self.assertEqual([p.name for p in self.folder.iterdir()], [self.file.name])

    def test_closed_input_ends_without_a_false_promise(self):
        game = self.fresh(2)

        def lines():
            yield "east"
            self.broken = True
            raise EOFError

        log = self.play(game, lines())
        self.assertIn("Save failed", log)
        self.assertNotIn(STASIS, log)
        self.assertNotIn("You can still play", log)
        self.assertOldSaveIntact()

    def test_switch_works_once_when_its_save_fails(self):
        for size in range(1, 5):
            for start, target in (("explorer", "steward"), ("steward", "explorer")):
                with self.subTest(size=size, target=target):
                    game = self.fresh(size)
                    if start == "steward":
                        with redirect_stdout(io.StringIO()):
                            game.cmd_switch(["steward"])
                        self.good = self.file.read_bytes()
                    switches = sum(e["type"] == "character_switched"
                                   for e in game.state["event_log"])

                    def lines():
                        self.broken = True
                        yield "switch " + target
                        self.assertEqual(game.state["current_phase"], target)
                        self.assertOldSaveIntact()
                        self.broken = False
                        yield "quit"

                    log = self.play(game, lines())
                    self.assertEqual(log.count("Save failed"), 1)
                    resumed = self.resume()
                    self.assertEqual(resumed.state["current_phase"], target)
                    self.assertEqual(sum(e["type"] == "character_switched"
                                         for e in resumed.state["event_log"]), switches + 1)
                    if size > 1:
                        self.assertEqual(resumed.state["shared_turns"]["active"], size)

    def test_open_board_survives_a_failed_save_and_quit(self):
        for size in range(1, 5):
            with self.subTest(size=size):
                game = self.fresh(size)

                def lines():
                    yield from ("east", "south", "seek dead ship")
                    yield "recruit " + game.current_room().npcs[0]
                    yield recruit.get_available_directions(game.recruit_state)[0]
                    pos = game.recruit_state["pos"]
                    self.broken = True
                    for line in ("save", "save and quit"):
                        yield line
                        self.assertTrue(game.in_recruit)
                        self.assertEqual(game.recruit_state["pos"], pos)
                    yield recruit.get_available_directions(game.recruit_state)[0]
                    self.assertNotEqual(game.recruit_state["pos"], pos)
                    self.broken = False
                    yield "save and quit"

                log = self.play(game, lines())
                self.assertEqual(log.count("Save failed"), 2)
                board = self.resume().recruit_state
                self.assertEqual(board["pos"], game.recruit_state["pos"])
                self.assertEqual(board["visited"], game.recruit_state["visited"])

    def test_paid_boost_is_charged_once_across_a_retry(self):
        game = self.fresh(3)
        points = game.explorer.fate_points

        def lines():
            yield "invoke leader"
            self.assertEqual(game.explorer.fate_points, points - 1)
            self.broken = True
            yield "save"
            yield "invoke leader"
            self.broken = False
            yield "quit"

        self.play(game, lines())
        resumed = self.resume()
        self.assertEqual(resumed.explorer.fate_points, points - 1)
        self.assertEqual(resumed.pending_invoke_bonus, game.pending_invoke_bonus)
        self.assertTrue(resumed.pending_invoke_bonus)

    def test_day_one_starts_when_the_first_save_fails(self):
        random.seed(17)
        game = Game()
        with redirect_stdout(io.StringIO()):
            game.new_game()

        def lines():
            self.broken = True
            yield "skip"
            self.assertEqual(game.state["current_phase"], "explorer")
            self.assertEqual(list(self.folder.iterdir()), [])
            yield "players 4"
            self.broken = False
            yield "quit"

        self.assertEqual(self.play(game, lines()).count("Save failed"), 1)
        self.file = self.folder / f"{save._slot_name_for(game.state['world_seed_name'])}.json"
        self.assertEqual(self.resume().state["shared_turns"]["count"], 4)

    def test_naming_keeps_its_prompt_after_a_failed_save(self):
        for fixed in (False, True):
            with self.subTest(fixed=fixed):
                random.seed(17)
                game = Game()
                with redirect_stdout(io.StringIO()):
                    game.new_game()

                def lines():
                    yield "bond"
                    self.broken = True
                    yield KeyboardInterrupt
                    self.assertTrue(game.state["awaiting_world_seed_name"])
                    self.assertEqual(list(self.folder.iterdir()), [])
                    if not fixed:
                        yield KeyboardInterrupt
                        self.fail("A second Ctrl-C did not leave.")
                    yield "moss"
                    self.assertEqual(game.state["world_seed_name"], "Moss")
                    self.assertFalse(game.state["awaiting_world_seed_name"])
                    # A named seed is back at the command prompt.
                    yield "save"
                    self.broken = False
                    yield "save"
                    yield "quit"

                log = self.play(game, lines())
                naming = log.split("Save failed", 2)[1]
                self.assertNotIn("SAVE", naming)
                self.assertIn("Press Ctrl-C to try the save again", naming)
                self.assertIn("What will you call me?", naming)
                if fixed:
                    self.assertIn("Type SAVE to try again", log)
                    self.file = self.folder / "moss.json"
                    self.assertEqual(self.resume().state["world_seed_name"], "Moss")
                else:
                    self.assertIn("Play since your last save is lost", log)
                    self.assertEqual(list(self.folder.iterdir()), [])
                self.broken = False

    def test_ctrl_c_can_save_an_unnamed_seed_on_the_retry(self):
        random.seed(17)
        game = Game()
        with redirect_stdout(io.StringIO()):
            game.new_game()

        def lines():
            yield "bond"
            self.broken = True
            yield KeyboardInterrupt
            self.broken = False
            yield KeyboardInterrupt
            self.fail("A good save did not end the game.")

        self.assertEqual(self.play(game, lines()).count(STASIS), 1)
        self.file = next(self.folder.iterdir())
        resumed = self.resume()
        self.play(resumed, ["moss", "quit"])
        self.assertEqual(resumed.state["world_seed_name"], "Moss")

    def test_compel_keeps_its_prompt_after_a_failed_save(self):
        game = self.fresh(2)
        with redirect_stdout(io.StringIO()):
            game._present_compel({"aspect": "Loose Rock", "text": "The path shifts.",
                                  "accept_text": "Stones hit your arm.", "stress": 1},
                                 environmental=True)

        def lines():
            self.broken = True
            yield KeyboardInterrupt
            self.assertTrue(game.in_compel)
            yield "accept"
            self.assertFalse(game.in_compel)
            self.broken = False
            yield "quit"

        log = self.play(game, lines())
        self.assertEqual(log.count("Save failed"), 1)
        self.assertNotIn("SAVE", log)
        self.assertIn("Press Ctrl-C to try the save again", log)
        self.assertTrue(self.resume().explorer.stress[0])


if __name__ == "__main__":
    unittest.main()
