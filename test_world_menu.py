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

    def test_copy_keeps_its_own_turn_and_never_changes_original(self):
        original = save.SAVE_DIR / "blue-sky.json"
        before = original.read_bytes()
        copy = save.SAVE_DIR / "copy.json"
        copy.write_bytes(before)
        slots = [slot for slot, _ in save.list_saves()]
        game, out, runs, _ = self.menu("load Blue Sky", str(slots.index("copy") + 1))
        self.assertIn("More than one", out)
        self.assertEqual(runs, 1)
        with redirect_stdout(io.StringIO()), patch("builtins.input", side_effect=[
                "skip", "players 4", "pass 3", "quit"]):
            game.run()
        self.assertEqual(original.read_bytes(), before)
        resumed, _, _, _ = self.menu(str([s for s, _ in save.list_saves()].index("copy") + 1))
        self.assertEqual(resumed.state["shared_turns"], {"count": 4, "active": 3})

    def test_menu_does_not_rename_a_world(self):
        path = save.SAVE_DIR / "backup.json"
        (save.SAVE_DIR / "blue-sky.json").rename(path)
        game, _, runs, _ = self.menu("load Blue Sky")
        self.assertEqual(runs, 1)
        game.save_game(silent=True)
        self.assertEqual(list(save.SAVE_DIR.iterdir()), [path])
        self.assertTrue(save.seed_name_taken("BLUE SKY"))

    def test_bad_selection_can_retry_without_touching_files(self):
        path = save.SAVE_DIR / "broken.json"
        for data in (b"{", b"[]", b"{}", bytes([255])):
            with self.subTest(data=data):
                path.write_bytes(data)
                slots = [slot for slot, _ in save.list_saves()]
                game, out, runs, starts = self.menu(str(slots.index("broken") + 1), "load Blue Sky")
                self.assertIn("Pick another", out)
                self.assertEqual((runs, starts), (1, 0))
                self.assertEqual(game.seed_name, "Blue Sky")
                self.assertEqual(path.read_bytes(), data)

    def test_missing_slot_does_not_start_a_new_world(self):
        slots = save.list_saves()
        (save.SAVE_DIR / "blue-sky.json").unlink()
        with patch.object(save, "list_saves", return_value=slots):
            _, out, runs, starts = self.menu("load Blue Sky")
        self.assertIn("Pick another", out)
        self.assertEqual((runs, starts), (0, 0))

    def test_invalid_seat_cannot_leak_a_fight_into_next_world(self):
        state = save.new_game_state()
        state["world_seed_name"] = "Storm"
        state["shared_turns"] = {"count": 2, "active": 4}
        state["turn"] = {"in_combat": True}
        save.save_game(state)
        game, out, runs, _ = self.menu("Storm", "Blue Sky")
        self.assertIn("Pick another", out)
        self.assertEqual(runs, 1)
        self.assertFalse(game.in_combat)
        self.assertEqual(game.seed_name, "Blue Sky")

    def test_live_host_keeps_its_socket_owner_and_selected_copy(self):
        from live import LiveGame, Session

        original = save.SAVE_DIR / "blue-sky.json"
        before = original.read_bytes()
        copy = save.SAVE_DIR / "copy.json"
        copy.write_bytes(before)
        game = LiveGame()
        host = game.host = object()
        with redirect_stdout(io.StringIO()):
            self.assertTrue(game._open_slot("copy"))
            game.cmd_skip([])
        self.assertIs(game.host, host)
        del game.host
        game.running = True
        session = Session(game)
        session.turn("2", "switch steward", session.view("2"))
        self.assertEqual(save.load_game("copy")["live_roles"]["2"], "steward")
        self.assertEqual(original.read_bytes(), before)
