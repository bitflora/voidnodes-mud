"""Two, three and four live seats that reach for the same thing at once.

Every seat sends its move over its own local socket without waiting for the
others. Each thing must be won once and paid for once, whoever gets there first.
While one friend is mid-move, nobody else can switch, sleep, leave or spend.
Costs come from the game's own words: a trip or garden light costs 1 mote, a
fed feather gives 6, and a new vine needs 3 days of growth. Throwaway saves only.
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

STALE = "Your move did not run"


class ContentionBase(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.addCleanup(random.setstate, random.getstate())

    def new_world(self):
        random.seed(0)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        slots = patch.object(save, "SAVE_DIR", Path(tmp.name))
        slots.start()
        self.addCleanup(slots.stop)
        game = LiveGame()
        with redirect_stdout(io.StringIO()):
            game.new_game()
            game.cmd_skip([])
        game.running = True
        return game

    @property
    def game(self):
        # Each good move swaps in a new game, so always ask the session.
        return self.session.game

    def saved(self):
        game = LiveGame()
        with redirect_stdout(io.StringIO()):
            game.load("tuft")
        return game

    @asynccontextmanager
    async def table(self, game, size):
        """Seat a group. Everyone leaves, even after a failed check."""
        self.session, self.lines = Session(game), {}
        self.seats = range(1, size + 1)
        async with await asyncio.start_server(self.session.handle, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            try:
                for seat in self.seats:
                    self.lines[seat] = await asyncio.open_connection("127.0.0.1", port)
                    await self.say(seat, f"{self.session.code} {seat}")
                yield
            finally:
                for _, writer in self.lines.values():
                    writer.close()

    async def say(self, seat, *lines):
        reader, writer = self.lines[seat]
        for line in lines:
            writer.write((line + "\n").encode())
            reply = await asyncio.wait_for(reader.readline(), 5)
            self.assertTrue(reply, f"{line} closed seat {seat}")
        return json.loads(reply)[0]

    async def race(self, moves, won, times=1):
        """Send one move per seat at the same time. Count who was told they won."""
        if isinstance(moves, str):
            moves = {seat: moves for seat in self.seats}
        replies = await asyncio.gather(*(self.say(seat, line) for seat, line in moves.items()))
        self.assertEqual(sum(won in reply for reply in replies), times, replies)
        for reply in replies:
            self.assertTrue(reply.strip(), f"No answer to {moves}")
        return dict(zip(moves, replies))

    async def everyone(self, role):
        for seat in self.seats:
            await self.say(seat, "switch " + role)

    def copies(self, item):
        """Every copy of an item, in a pack or on the ground."""
        held = self.game.explorer.inventory + self.game.steward.inventory
        return (held + [i for room in self.game.rooms.values() for i in room.items]).count(item)


class SameThingTests(ContentionBase):
    async def test_one_garden_one_plant_and_one_harvest(self):
        for size in (2, 3, 4):
            with self.subTest(size=size):
                async with self.table(self.new_world(), size):
                    motes = self.game.seed.motes
                    await self.everyone("steward")
                    await self.race("dig a garden north of junkyard", "Built")
                    self.assertEqual(self.game.skerry.gardens.keys(), {"skerry_garden"})
                    # One step north for the steward, however many friends push.
                    await self.race("north", STALE, times=size - 1)

                    await self.race("plant vine", "Planted")
                    plots = self.game.skerry.get_garden_plots()
                    self.assertEqual([p["plant"]["specimen_id"] for p in plots if p["plant"]],
                                     ["tangle_vine_cutting"])
                    self.assertEqual(self.copies("tangle_vine_cutting"), 0)
                    self.assertEqual(self.copies("feral_tuber"), 1)

                    await self.race("tend 1 with mote", "That cost 1 mote")
                    self.assertEqual(self.game.seed.motes, motes - 1)
                    await self.race("harvest 1", "Harvested")
                    self.assertEqual(self.copies("plant_fiber"), 2)

                after = self.saved()
                self.assertEqual(after.seed.motes, motes - 1)
                self.assertEqual(after.steward.inventory.count("plant_fiber"), 2)
                self.assertEqual([food["quantity"] for food in after.skerry.food_stores], [2])

    async def test_one_trip_one_find_and_one_gift_to_the_seed(self):
        for size in (2, 3, 4):
            with self.subTest(size=size):
                async with self.table(self.new_world(), size):
                    motes = self.game.seed.motes
                    await self.say(1, "east", "south")
                    await self.race("look", "Landing Pad", times=size)
                    await self.race("seek white steps", "That trip cost 1 mote")
                    await self.race("north", STALE, times=size - 1)
                    await self.race("take feather", "You pick up")
                    self.assertEqual(self.copies("wax_feather"), 1)
                    await self.race("south", STALE, times=size - 1)
                    await self.race("seek home", "It is day 2")
                    self.assertEqual((self.game.state["day"], self.game.seed.motes), (2, motes - 1))
                    # Friends want different things for it. It is never doubled or fed twice.
                    choices = ["feed feather", "keep feather", "drop feather", "give feather to tuft"]
                    await asyncio.gather(*(self.say(seat, choices[seat - 1]) for seat in self.seats))
                    after = self.saved()
                    fate = after.state["artifacts_status"]["wax_feather"]
                    self.assertIn(fate, ("fed", "kept", "stored"))
                    self.assertEqual(after.seed.motes, motes + (5 if fate == "fed" else -1))
                    self.assertEqual(self.copies("wax_feather"), 0 if fate == "fed" else 1)

    async def test_one_talk_one_recruit_and_one_job(self):
        for size in (2, 3, 4):
            with self.subTest(size=size):
                async with self.table(self.new_world(), size):
                    await self.say(1, "east", "south", "seek dead ship")
                    npc, = self.game.current_room().npcs
                    replies = await self.race("recruit " + npc, "must finish this move first",
                                              times=size - 1)
                    owner = next(s for s, reply in replies.items() if "must finish" not in reply)
                    others = [seat for seat in self.seats if seat != owner]
                    while self.game.in_recruit:
                        # A friend's word in the middle of the talk is not a step.
                        step = (recruit.get_available_directions(self.game.recruit_state) or ["quit"])[0]
                        score = self.game.recruit_state["score"]
                        if score < 3:
                            await self.race({others[0]: step}, "must finish this move first")
                            self.assertEqual(self.game.recruit_state["score"], score)
                        await self.say(owner, step)
                    self.assertEqual(self.game.state["recruited_npcs"], [npc])
                    await self.race("recruit " + npc, "will join", times=0)
                    await self.race("seek home", "It is day 2")

                    await self.everyone("steward")
                    jobs = ["salvage", "communal", "salvage", "communal"]
                    with patch("engine.dice.roll_4df", return_value=[1, 1, 1, 1]):
                        await self.race({seat: f"assign {npc} {jobs[seat - 1]}" for seat in self.seats},
                                        "Assigned", times=size)
                after = self.saved()
                self.assertEqual(after.state["recruited_npcs"], [npc])
                # The last word wins. One person is in one place, doing that job.
                place = {"salvage": "skerry_junkyard", "communal": "skerry_shelter"}
                self.assertEqual([room.id for room in after.rooms.values() if npc in room.npcs],
                                 [place[after.npcs_db[npc]["assignment"]]])


class DawnTests(ContentionBase):
    async def test_bed_and_the_trip_home_make_one_dawn(self):
        """The explorer calls for home as the steward goes to bed."""
        for size in (2, 3, 4):
            for first in (1, 2):
                with self.subTest(size=size, first=first):
                    async with self.table(self.new_world(), size):
                        stewards = [seat for seat in self.seats if seat % 2 == 0]
                        for seat in stewards:
                            await self.say(seat, "switch steward")
                        await self.say(2, "dig a garden north of junkyard", "north", "plant vine")
                        await self.say(1, "east", "south", "seek white steps")
                        motes = self.game.seed.motes
                        for seat in self.seats:
                            await self.say(seat, "look")

                        moves = {seat: "rest" if seat in stewards else "seek home" for seat in self.seats}
                        order = sorted(moves, key=lambda seat: seat != first)
                        await self.race({seat: moves[seat] for seat in order}, STALE, times=size - 1)
                        self.assertEqual(self.game.state["day"], 2)
                        self.assertEqual(self.vine_growth(), 1)
                        self.assertEqual(self.game.seed.motes, motes)

                        # A second try is a new choice, so it brings a second dawn.
                        await self.say(1, "seek home" if self.game.state["explorer_location"]
                                       == "ws_shore" else "rest")
                        self.assertEqual(self.game.state["day"], 3)
                        self.assertEqual(self.vine_growth(), 2)
                    after = self.saved()
                    self.assertEqual(after.state["day"], 3)
                    self.assertEqual(sum(e["type"] == "day_transition" for e in after.state["event_log"]), 2)

    def vine_growth(self):
        return next(p["plant"]["growth"] for p in self.game.skerry.get_garden_plots() if p["plant"])


class RiskyMoveTests(ContentionBase):
    """Seat 2 is mid-move. The rest of the table tries to act anyway."""

    def start(self, kind):
        """A world with one open choice, then the owner's way out of it."""
        game = self.new_world()
        game.state["explorer_location"] = "df_cargo_bay"
        with redirect_stdout(io.StringIO()):
            if kind == "fight":
                game._start_combat("rat_swarm")
                finish = "concede"
            elif kind == "hazard":
                game._present_compel(dict(aspect="Loose Rock", text="The path shifts.",
                                          accept_text="You slip."), environmental=True)
                finish = "refuse"
            elif kind == "talk":
                encounter = save.load_data_file("encounters.json")["skeptic_debate"]
                game._start_encounter("skeptic_debate", encounter, "dax", game.npcs_db["dax"])
                finish = "concede"
            elif kind == "board":
                game.state["explorer_location"] = "df_entrance"
                game.cmd_recruit([game.current_room().npcs[0]])
                finish = "quit"
            else:
                size = game._get_item_size("wire")
                game.explorer.slot_capacity[size] = game._count_slots_used(game.explorer)[size]
                game.cmd_take(["wire"])
                finish = "look"
        self.assertTrue(game.holds_turn(), kind)
        game.state["live_roles"] = {"1": "explorer", "2": "explorer", "3": "steward", "4": "steward"}
        game.state["live_owner"] = "2"
        game.save_game(silent=True)
        return game, finish

    async def test_no_one_else_can_switch_sleep_travel_or_spend(self):
        tries = {"explorer": ("switch steward", "seek home", "take wire", "refuse", "concede", "attack"),
                 "steward": ("switch explorer", "rest", "scavenge", "refuse", "concede", "accept")}
        for size in (2, 3, 4):
            for kind in ("fight", "hazard", "talk", "board", "pack"):
                with self.subTest(size=size, kind=kind):
                    game, finish = self.start(kind)
                    path = next(save.SAVE_DIR.glob("*.json"))
                    before = path.read_bytes()
                    async with self.table(game, size):
                        others = [seat for seat in self.seats if seat != 2]
                        for i in range(len(tries["explorer"])):
                            await self.race({seat: tries[self.session.role(str(seat))][i] for seat in others},
                                            "Player 2 must finish this move first", times=len(others))
                        # Nothing ran, so nothing was paid, moved or saved.
                        self.assertIs(self.game, game)
                        self.assertEqual(path.read_bytes(), before)

                        # The owner can't walk off to the other role either.
                        await self.say(2, "switch steward")
                        self.assertEqual(self.session.role("2"), "explorer")
                        self.assertEqual(self.game.state["live_owner"], "2")

                        await self.say(2, finish)
                        self.assertNotIn("live_owner", self.game.state)
                        self.assertEqual(self.game.state["day"], 1)
                        for seat in others:
                            await self.say(seat, "look")
                            self.assertIn("You are the", await self.say(
                                seat, "switch " + ("explorer" if seat > 2 else "steward")))


if __name__ == "__main__":
    unittest.main()
