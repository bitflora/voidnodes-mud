"""Exercise the real world picker and local seats with throwaway saves."""
import asyncio
import io
import json
import random
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from engine import save
from live import LiveGame, Session
from main import Game


class RestartTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.addCleanup(random.setstate, random.getstate())
        random.seed(17)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        slots = patch.object(save, "SAVE_DIR", Path(tmp.name))
        slots.start()
        self.addCleanup(slots.stop)

    def world(self):
        game = LiveGame()
        with redirect_stdout(io.StringIO()):
            game.new_game()
            game.cmd_skip([])
        game.running = True
        return Session(game)

    def test_old_day_one_boost_without_any_seat_history(self):
        # Rebuild the old opening, where SKIP could leave a paid roll behind.
        game = LiveGame()
        with redirect_stdout(io.StringIO()):
            game.new_game()
            game.cmd_invoke(["healer"])
            game.state.update(tutorial_complete=True, tutorial_step="complete", bonded_with_seed=True)
            game._transition_to_day1()
        points = game.steward.fate_points
        before = (save.SAVE_DIR / "tuft.json").read_bytes()
        resumed = LiveGame()
        with redirect_stdout(io.StringIO()):
            self.assertTrue(resumed._open_slot("tuft"))
        self.assertEqual((save.SAVE_DIR / "tuft.json").read_bytes(), before)
        resumed.running = True
        session = Session(resumed)
        self.assertEqual(session.role("1"), "steward")
        self.assertIn("Seat 1 is free", session.turn("2", "scavenge", session.view("2")))
        self.assertIn("Investigate+1", session.turn("1", "scavenge", session.view("1")))
        self.assertEqual(session.game.steward.fate_points, points)
        self.assertNotIn("live_owner", save.load_game("tuft"))

    def test_broken_seats_do_not_start_a_host(self):
        session = self.world()
        session.turn("4", "switch steward", session.view("4"))
        session.turn("4", "invoke healer", session.view("4"))
        good = save.load_game("tuft")
        for change in ({"live_owner": "5"}, {"live_owner": None},
                       {"live_owner": "1"}, {"live_roles": {"4": "unknown"}},
                       {"live_roles": {"4": "explorer"}}, {"live_roles": []},
                       {"explorer_location": "missing"}):
            with self.subTest(change=change):
                broken = save.save_game(dict(good, **change, world_seed_name="Broken"))
                before = broken.read_bytes()
                host = LiveGame()
                with patch("builtins.input", side_effect=["Broken", "Tuft"]), \
                        patch.object(host, "run") as run, redirect_stdout(io.StringIO()) as out:
                    host.start()
                self.assertIn("Pick another world", out.getvalue())
                run.assert_called_once()
                self.assertEqual(host.seed_name, "Tuft")
                self.assertEqual(broken.read_bytes(), before)

    def test_first_handoff_waits_for_the_paid_roll(self):
        for name, path, handoff in (("Ash", [], "skip"),
                                    ("Elm", ["east", "north"], "switch explorer")):
            with self.subTest(name=name):
                game = LiveGame()
                lines = ["bond", name, "invoke healer", *path, handoff, "quit"]
                with redirect_stdout(io.StringIO()) as out, patch("builtins.input", side_effect=lines):
                    game.new_game()
                    Game.run(game)
                self.assertEqual(game.state["current_phase"], "prologue")
                self.assertIn("Use your boost", out.getvalue())
                points = game.steward.fate_points
                resumed = LiveGame()
                with redirect_stdout(io.StringIO()) as out, \
                        patch("builtins.input", side_effect=["scavenge", handoff]):
                    resumed.load(name.lower())
                    Game.run(resumed)
                self.assertIn("Investigate+1", out.getvalue())
                self.assertEqual(resumed.steward.fate_points, points)
                self.assertEqual(resumed.state["current_phase"], "explorer")
                self.assertEqual(resumed.pending_invoke_bonus, 0)

    async def test_smaller_group_can_finish_the_open_seats_move(self):
        async def join(session, port, seat):
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            self.addCleanup(writer.close)
            async def send(line):
                writer.write((line + "\n").encode())
                data = await asyncio.wait_for(reader.readline(), 5)
                return "".join(json.loads(data)) if data else ""
            return send, await send(f"{session.code} {seat}")

        for size in (2, 3, 4):
            with self.subTest(size=size):
                session = self.world()
                async with await asyncio.start_server(session.handle, "127.0.0.1", 0) as server:
                    port = server.sockets[0].getsockname()[1]
                    seats = [await join(session, port, i) for i in range(1, size + 1)]
                    send = seats[-1][0]
                    await send("switch steward")
                    await send("invoke healer")
                    points = session.game.steward.fate_points
                    for send, _ in seats:
                        await send("leave")

                game = LiveGame()
                with redirect_stdout(io.StringIO()):
                    self.assertTrue(game._open_slot(save._slot_name_for(session.game.seed_name)))
                game.running = True
                session = Session(game)
                async with await asyncio.start_server(session.handle, "127.0.0.1", 0) as server:
                    port = server.sockets[0].getsockname()[1]
                    send, reply = await join(session, port, 1)
                    self.assertIn(f"Seat {size} is free", reply)
                    self.assertNotIn("Healer", reply)
                    self.assertIn("is away", await send("scavenge"))
                    await send("leave")
                    send, reply = await join(session, port, size)
                    self.assertIn("Healer", reply)
                    self.assertIn("Investigate+1", await send("scavenge"))
                    self.assertNotIn("Investigate+1", await send("scavenge"))
                    self.assertEqual(session.game.steward.fate_points, points)
                    self.assertNotIn("live_owner", session.game.state)
                    await send("leave")
