"""The full rescue and job loop for one to four people who stop on the way.

Each run is a rescue, the trip home, a job, a night's sleep and a second trip.
The group stops twice with the explorer far from home, and a different number
of people comes back each time. Everything goes through the real menu and
prompt, or through live seats on local sockets, with throwaway saves.
"""
import asyncio
import io
import json
import random
import tempfile
import unittest
from contextlib import asynccontextmanager, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from engine import recruit, save
from live import LiveGame, Session
from main import Game

FARE = "That trip cost 1 mote"


def talk_step(game):
    """The next open step on the recruit board. QUIT ends a talk with none left."""
    return (recruit.get_available_directions(game.recruit_state) or ["quit"])[0]


class RescueBase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.addCleanup(random.setstate, random.getstate())
        self.fresh_folder()

    def fresh_folder(self):
        random.seed(0)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        slots = patch.object(save, "SAVE_DIR", Path(tmp.name))
        slots.start()
        self.addCleanup(slots.stop)
        self.log = ""

    def assert_out_together(self, game, room, day):
        """One friend, on the road with the explorer, and nowhere else."""
        npc = game.npcs_db[self.npc]
        self.assertEqual(game.state["recruited_npcs"], [self.npc])
        self.assertEqual((game.state["explorer_location"], game.state["day"]), (room, day))
        self.assertEqual((npc["location"], npc["following"]), (room, True))
        self.assertEqual([r.id for r in game.rooms.values() if self.npc in r.npcs], [])

    def assert_loop_done(self, cls):
        """Read the world back from disk and count everything once."""
        game = cls()
        with redirect_stdout(io.StringIO()):
            game.load("tuft")
        state, npc = game.state, game.npcs_db[self.npc]
        self.assertEqual(state["recruited_npcs"], [self.npc])
        self.assertEqual((npc["assignment"], npc["location"], npc["following"]),
                         ("salvage", "skerry_junkyard", False))
        self.assertEqual([r.id for r in game.rooms.values() if self.npc in r.npcs],
                         ["skerry_junkyard"])
        self.assertEqual(state["explorer_location"], "skerry_landing")
        # Two trips home and one night's sleep, starting on day one.
        self.assertEqual(state["day"], 4)
        self.assertEqual(self.log.count(FARE), 2)
        self.assertEqual((state["artifacts_status"]["wax_feather"], state["zones_cleared"]), ("kept", 1))
        self.assertNotIn("wax_feather", game.explorer.inventory + game.steward.inventory)
        self.assertTrue(game.seed.alive)
        counts = [e["type"] for e in state["event_log"]]
        for event, times in (("recruit_success", 1), ("npc_assigned", 1), ("day_transition", 3)):
            self.assertEqual(counts.count(event), times, event)
        return game


class OneKeyboardTests(RescueBase):
    def sit_down(self, moves):
        """Start the program, play some moves, then QUIT."""
        game = Game()
        lines = moves(game)

        def ask(prompt):
            return talk_step(game) if game.in_recruit else next(lines, "quit")

        with patch("builtins.input", ask), redirect_stdout(io.StringIO()) as out:
            game.start()
        self.log += out.getvalue()
        return game

    def test_rescue_loop_with_a_new_group_size_each_time(self):
        for first in range(1, 5):
            for second in range(1, 5):
                with self.subTest(first=first, second=second):
                    self.fresh_folder()
                    self.run_loop(first, second)

    def run_loop(self, first, second):
        def leave_home(game):
            yield "skip"
            yield f"players {first}"
            yield from ("east", "south", "seek dead ship")
            self.npc = game.current_room().npcs[0]
            if first > 1:
                yield f"pass {first}"
            yield "recruit " + self.npc

        def come_home(game):
            yield "tuft"
            self.assertEqual(game.state.get("shared_turns"),
                             {"count": first, "active": first} if first > 1 else None)
            yield f"players {second}"
            self.assert_out_together(game, "df_entrance", 1)
            yield "seek home"
            self.assertEqual(game.state["day"], 2)
            # A lone steward sleeps in the shelter. In a group they stay put.
            self.assertEqual(game.state["steward_location"],
                             "skerry_shelter" if second == 1 else "skerry_junkyard")
            if second > 1:
                yield "pass"
            yield from ("switch steward", f"assign {self.npc} salvage", "rest")

        def second_trip(game):
            yield "tuft"
            yield f"players {first}"
            self.assertEqual(game.npcs_db[self.npc]["assignment"], "salvage")
            yield from ("switch explorer", "seek white steps", "north", "take feather")

        def last_leg(game):
            yield "tuft"
            yield f"players {second}"
            self.assertEqual(game.state["explorer_location"], "ws_loft")
            self.assertEqual(game.explorer.inventory.count("wax_feather"), 1)
            yield from ("south", "seek home", "keep feather")

        self.assert_out_together(self.sit_down(leave_home), "df_entrance", 1)
        for moves in (come_home, second_trip, last_leg):
            self.sit_down(moves)
        game = self.assert_loop_done(Game)
        self.assertEqual(game.state.get("shared_turns", {"count": 1})["count"], second)


class LiveSeatTests(RescueBase):
    @asynccontextmanager
    async def host(self, seats, new=False):
        """Run a host for some seats. Everyone leaves before it stops."""
        game = LiveGame()
        with redirect_stdout(io.StringIO()):
            if new:
                game.new_game()
                game.cmd_skip([])
            else:
                self.assertTrue(game._open_slot("tuft"))
        game.running = True
        self.session = Session(game)
        self.lines, self.joined = {}, {}
        async with await asyncio.start_server(self.session.handle, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            try:
                for seat in seats:
                    self.lines[seat] = await asyncio.open_connection("127.0.0.1", port)
                    self.joined[seat] = await self.say(seat, f"{self.session.code} {seat}")
                yield
            finally:
                # Leave even when a check fails, or the server never closes.
                for reader, writer in self.lines.values():
                    writer.write(b"leave\n")
                    await asyncio.wait_for(reader.read(), 5)
                    writer.close()
                    await writer.wait_closed()

    async def say(self, seat, *lines):
        reader, writer = self.lines[seat]
        for line in lines:
            writer.write((line + "\n").encode())
            reply = "".join(json.loads(await asyncio.wait_for(reader.readline(), 5)))
            self.log += reply
        return reply

    async def play_as(self, seat, role):
        if self.session.role(str(seat)) != role:
            self.assertIn(f"You are the {role}", await self.say(seat, "switch " + role))

    async def test_rescue_loop_with_a_new_group_size_each_time(self):
        for first, second in ((2, 4), (3, 1), (4, 2), (4, 3)):
            with self.subTest(first=first, second=second):
                self.fresh_folder()
                await self.run_loop(first, second)

    async def run_loop(self, first, second):
        async with self.host(range(1, first + 1), new=True):
            await self.play_as(first, "steward")
            await self.say(1, "east", "south", "seek dead ship")
            self.npc = self.session.game.current_room().npcs[0]
            await self.say(1, "recruit " + self.npc)
            while self.session.game.in_recruit:
                await self.say(1, talk_step(self.session.game))

        async with self.host(range(1, second + 1)):
            self.assert_out_together(self.session.game, "df_entrance", 1)
            # Old seats keep their role. A new seat joins the explorer.
            for seat, reply in self.joined.items():
                self.assertIn("steward · Day 1 · The Junkyard" if seat == first else
                              "explorer · Day 1 · Edge of the Debris Field", reply)
            keeper = min(first, second)
            others = [seat for seat in range(1, second + 1) if seat != keeper] or [1]
            # Friends who all call for home at once still make one trip.
            replies = await asyncio.gather(*(self.say(seat, "seek home") for seat in others[:2]
                                             if self.session.role(str(seat)) == "explorer"))
            self.assertEqual(sum("It is day 2" in reply for reply in replies), 1)
            if second > 1:
                # The keeper still has a day one prompt. The old move must not run.
                self.assertIn("did not run", await self.say(keeper, f"assign {self.npc} salvage"))
                self.assertEqual(self.session.game.npcs_db[self.npc]["assignment"], "idle")
            await self.play_as(keeper, "steward")
            self.assertIn("Assigned", await self.say(keeper, f"assign {self.npc} salvage"))
            await self.say(keeper, "rest")

        async with self.host(range(1, first + 1)):
            await self.play_as(1, "explorer")
            self.assertEqual(self.session.view("1"), (3, "skerry_landing"))
            await self.say(1, "seek white steps", "north", "take feather")

        async with self.host(range(1, second + 1)):
            # The last seat may be new. It can bring the feather home.
            await self.play_as(second, "explorer")
            self.assertEqual(self.session.view(str(second)), (3, "ws_loft"))
            await self.say(second, "south", "seek home", "keep feather")
        self.assert_loop_done(LiveGame)


class StopAnywhereTests(RescueBase):
    """Stopping after every single move must leave the same world as playing on."""

    MOVES = (("explorer", "east", "south", "seek dead ship", "recruit"),
             ("explorer", "seek home"),
             ("steward", "assign", "rest"),
             ("explorer", "seek white steps", "north", "take feather", "south", "seek home", "keep feather"))

    DICE = 10  # Each step rolls the same dice in every run. This start wins the talk.

    def script(self):
        """Yield (role, line) for the loop, reading the board as it changes."""
        for role, *lines in self.MOVES:
            for line in lines:
                self.dice += 1
                if line == "recruit":
                    self.npc = self.game.rooms["df_entrance"].npcs[0]
                    yield role, "recruit " + self.npc
                    while self.game.in_recruit:
                        yield role, talk_step(self.game)
                elif line == "assign":
                    yield role, f"assign {self.npc} salvage"
                else:
                    yield role, line

    def one_keyboard(self, size, stop):
        self.fresh_folder()

        def moves():
            yield "skip"
            yield f"players {size}"
            for role, line in self.script():
                if self.game.state["current_phase"] != role:
                    yield "switch " + role
                if size > 1 and not self.game.in_recruit:
                    yield "pass"
                yield line

        def sitting(first):
            if not first:
                yield "tuft"
            for line in todo:
                self.moves += 1
                random.seed(self.dice)
                yield line
                if stop:
                    break
            yield "save and quit" if self.game.in_recruit else "quit"

        todo, self.moves, self.dice, self.game = moves(), 0, self.DICE, None
        while not self.game or self.game.state["artifacts_status"].get("wax_feather") != "kept":
            lines = sitting(first=not self.game)
            self.game = Game()
            with patch("builtins.input", side_effect=lines), redirect_stdout(io.StringIO()) as out:
                self.game.start()
            self.log += out.getvalue()
        return self.assert_loop_done(Game)

    def live(self, size, stop):
        self.fresh_folder()
        self.moves, self.dice, self.game = 0, self.DICE, LiveGame()
        with redirect_stdout(io.StringIO()):
            self.game.new_game()
            self.game.cmd_skip([])
        self.game.running = True
        session = Session(self.game)
        for role, line in self.script():
            # A talk stays with its seat. Every other move goes to the next one.
            seat = self.game.state.get("live_owner") or str(self.moves % size + 1)
            for step in (["switch " + role] if session.role(seat) != role else []) + [line]:
                if stop:
                    game = LiveGame()
                    with redirect_stdout(io.StringIO()):
                        self.assertTrue(game._open_slot("tuft"))
                    game.running = True
                    session = Session(game)
                self.moves += 1
                random.seed(self.dice)
                self.log += session.turn(seat, step, session.view(seat))
                self.game = session.game
        return self.assert_loop_done(LiveGame)

    def test_stopping_after_each_move_changes_nothing(self):
        for play, sizes in ((self.one_keyboard, range(1, 5)), (self.live, (4,))):
            for size in sizes:
                with self.subTest(play=play.__name__, size=size):
                    played_on, moves = play(size, stop=False), self.moves
                    stopped = play(size, stop=True)
                    self.assertEqual(self.moves, moves)
                    for game in (played_on, stopped):
                        game._dehydrate()
                    # The save's first copies of rooms and foes are never read back.
                    changed = [key for key in played_on.state.keys() | stopped.state.keys()
                               if key not in ("rooms", "enemies_db")
                               and played_on.state.get(key) != stopped.state.get(key)]
                    self.assertEqual(changed, [])


if __name__ == "__main__":
    unittest.main()
