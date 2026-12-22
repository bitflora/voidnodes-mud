"""Solo and shared talks must survive closing the terminal."""
import io
import random
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from engine import recruit, save
from main import Game


class ResumeTalkTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(random.setstate, random.getstate())
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        slots = patch.object(save, "SAVE_DIR", Path(folder.name))
        slots.start()
        self.addCleanup(slots.stop)

    def run_lines(self, game, lines):
        with redirect_stdout(io.StringIO()) as log, patch("builtins.input", side_effect=lines):
            game.run()
        return log.getvalue()

    def fresh(self, size):
        random.seed(17)
        game = Game()
        with redirect_stdout(io.StringIO()):
            game.new_game()
            game.cmd_skip([])
            if size > 1:
                game.cmd_players([str(size)])
                game.cmd_pass([str(size)])
        self.slot = save._slot_name_for(game.state["world_seed_name"])
        return game

    def resume(self):
        game = Game()
        with redirect_stdout(io.StringIO()):
            game.load(self.slot)
        return game

    def test_board_survives_closed_input_and_save(self):
        for size in range(1, 5):
            with self.subTest(size=size):
                game = self.fresh(size)

                def moves():
                    yield from ("east", "south", "seek dead ship")
                    yield "recruit " + game.current_room().npcs[0]
                    yield recruit.get_available_directions(game.recruit_state)[0]
                    raise EOFError

                self.run_lines(game, moves())
                board = game.recruit_state
                resumed = self.resume()
                self.assertTrue(resumed.in_recruit)
                restored = resumed.recruit_state
                self.assertIs(restored["npc_data"], resumed.npcs_db[board["npc_id"]])
                for field in ("pos", "visited", "eliminated", "score", "counters"):
                    self.assertEqual(restored[field], board[field])
                self.assertEqual(resumed.explorer.fate_points, game.explorer.fate_points)
                step = recruit.get_available_directions(restored)[0]
                log = self.run_lines(resumed, ["help", "pass", step, "save", "save and quit", EOFError])
                self.assertIn("SAVE AND QUIT", log)
                self.assertIn("Recruiting " + board["npc_name"], log)
                self.assertEqual(log.count("Game saved."), 2)
                continued = self.resume()
                self.assertNotEqual(continued.recruit_state["pos"], board["pos"])
                self.assertEqual(continued.state.get("shared_turns"), game.state.get("shared_turns"))
                self.run_lines(continued, ["abandon", "quit"])
                self.assertNotIn("live_choice", save.load_game(self.slot))

    def test_resume_paid_talk_at_current_step(self):
        encounters = save.load_data_file("encounters.json")
        for key, move in (("tool_dispute", "attempt"), ("skeptic_debate", "1")):
            with self.subTest(key=key):
                game = self.fresh(3)
                enc = encounters[key]
                with redirect_stdout(io.StringIO()):
                    game._start_encounter(key, enc, "dax", game.npcs_db["dax"])
                self.run_lines(game, [move, "invoke trust issues", "save and quit", EOFError])
                resumed = self.resume()
                self.assertTrue(resumed.in_social_encounter)
                self.assertEqual(resumed.social_encounter_state, game.social_encounter_state)
                prompt = enc["steps"][1]["prompt"] if move == "attempt" else "Round 2"
                log = self.run_lines(resumed, ["help", "pass", move, "save and quit", EOFError])
                self.assertIn(prompt, log.split("SAVE AND QUIT")[0])
                self.assertIn("SAVE AND QUIT", log)
                self.assertIn("Trust Issues", log)
                self.assertEqual(resumed.pending_invoke_bonus, 0)
                self.assertEqual(resumed.state["shared_turns"]["active"], 3)
                self.assertEqual(resumed.explorer.fate_points, game.explorer.fate_points)
