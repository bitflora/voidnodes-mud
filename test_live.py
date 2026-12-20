"""Local TCP sessions with isolated saves and real command handlers."""
import asyncio
import io
import json
import random
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from engine import save, recruit
from live import LiveGame, Session


class LiveTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.addCleanup(random.setstate, random.getstate())
        random.seed(0)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        slots = patch.object(save, "SAVE_DIR", Path(tmp.name))
        slots.start()
        self.addCleanup(slots.stop)

    def world(self, resume=False):
        g = LiveGame()
        with redirect_stdout(io.StringIO()):
            if resume:
                g.load(self.slot)
            else:
                g.new_game()
                g.cmd_skip([])
                self.slot = save._slot_name_for(g.state["world_seed_name"])
        g.running = True
        return Session(g)

    async def start(self, session):
        server = await asyncio.start_server(session.handle, "127.0.0.1", 0)
        self.port = server.sockets[0].getsockname()[1]
        self.session = session
        self.clients = {}
        self.addCleanup(server.close)
        return server

    async def connect(self, seat):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        self.addCleanup(writer.close)
        writer.write(f"{self.session.code} {seat}\n".encode())
        text, prompt = json.loads(await asyncio.wait_for(reader.readline(), 5))
        if prompt:
            self.clients[seat] = (reader, writer)
        return text + prompt

    async def send(self, seat, line):
        reader, writer = self.clients[seat]
        writer.write((line + "\n").encode())
        return "".join(json.loads(await asyncio.wait_for(reader.readline(), 5)))

    async def leave(self, seat):
        reader, writer = self.clients.pop(seat)
        writer.write(b"leave\n")
        self.assertEqual(await asyncio.wait_for(reader.read(), 5), b"")
        writer.close()
        await writer.wait_closed()

    async def test_same_role_look_and_smaller_restart(self):
        for size in (2, 3, 4):
            for role in ("explorer", "steward"):
                with self.subTest(size=size, role=role):
                    seats = range(1, size + 1)
                    server = await self.start(self.world())
                    for n in seats:
                        await self.connect(n)
                        if role == "steward":
                            await self.send(n, "switch steward")
                    await self.send(1, "east")
                    before = self.session.game
                    motes = before.seed.motes
                    for n in range(2, size + 1):
                        reply = await self.send(n, "LOOK" if n == 2 else "l")
                        self.assertIn("Four paths meet here", reply)
                        self.assertIs(self.session.game, before)
                    await self.send(size, "west")
                    self.assertIn("did not run", await self.send(1, "east"))
                    for n in seats:
                        await self.leave(n)
                    server.close()
                    await server.wait_closed()

                    server = await self.start(self.world(resume=True))
                    self.assertIn(f"{role} · Day 1 · The Junkyard", await self.connect(size))
                    self.assertEqual(self.session.game.seed.motes, motes)
                    self.assertIn("Four paths meet here", await self.send(size, "east"))
                    await self.leave(size)
                    server.close()
                    await server.wait_closed()

    async def test_live_groups(self):
        for size in (2, 3, 4):
            seats = range(1, size + 1)
            server = await self.start(self.world())
            for n in seats:
                self.assertIn("explorer", await self.connect(n))
            self.assertIn("in use", await self.connect(1))
            for n in seats:
                self.assertIn("steward", await self.send(n, "switch steward"))
            for n in seats:
                self.assertIn("explorer", await self.send(n, "switch explorer"))
            await self.send(1, "switch steward")
            self.assertIn("explorer", await self.send(2, "look"))
            await self.send(2, "switch steward")
            replies = await asyncio.gather(self.send(1, "rest"), self.send(2, "rest"))
            self.assertEqual(sum("did not run" in r for r in replies), 1)
            self.assertEqual(self.session.game.state["day"], 2)
            for n in seats:
                await self.leave(n)
            server.close()
            await server.wait_closed()
            server = await self.start(self.world(resume=True))
            for n in seats:
                role = "steward" if n <= 2 else "explorer"
                self.assertIn(f"{role} · Day 2", await self.connect(n))
                await self.leave(n)
            server.close()
            await server.wait_closed()

    async def test_one_item_one_cost_and_rejoin(self):
        s = self.world()
        s.game.state["explorer_location"] = "skerry_landing"
        motes = s.game.seed.motes
        await self.start(s)
        await self.connect(1)
        await self.connect(2)
        await asyncio.gather(*(self.send(n, "seek white steps") for n in (1, 2)))
        self.assertEqual(s.game.seed.motes, motes - 1)
        await self.send(1, "north")
        await self.send(2, "look")
        await asyncio.gather(*(self.send(n, "take feather") for n in (1, 2)))
        self.assertEqual(s.game.explorer.inventory.count("wax_feather"), 1)
        await self.leave(1)
        await self.connect(1)
        await self.send(1, "look")
        self.assertEqual(s.game.explorer.inventory.count("wax_feather"), 1)
        self.assertEqual(s.game.seed.motes, motes - 1)
        await self.leave(1)
        await self.leave(2)

    async def test_disk_failure_discards_move(self):
        s = self.world()
        await self.start(s)
        await self.connect(1)
        await self.send(1, "switch steward")
        with patch("os.replace", side_effect=OSError("full")):
            self.assertIn("Save failed", await self.send(1, "rest"))
        self.assertEqual(s.game.state["day"], 1)
        self.assertEqual(self.world(True).game.state["day"], 1)
        await self.leave(1)

    def test_mid_talk_save_and_return(self):
        s = self.world()
        s.game.state["explorer_location"] = "skerry_landing"
        s.turn("3", "seek dead ship", s.view("3"))
        npc = s.game.current_room().npcs[0]
        s.turn("3", "recruit " + npc, s.view("3"))
        self.assertTrue(s.game.in_recruit)
        old = s.game.recruit_state
        s = self.world(True)
        self.assertEqual(s.game.recruit_state["visited"], old["visited"])
        self.assertIs(s.game.recruit_state["npc_data"], s.game.npcs_db[npc])
        self.assertIn("Player 3", s.turn("2", "look", s.view("2")))
        step = recruit.get_available_directions(old)[0]
        s.turn("3", step, s.view("3"))
        self.assertNotEqual(s.game.recruit_state["pos"], old["pos"])

    def test_fight_keeps_its_seat_and_stress_after_reload(self):
        s = self.world()
        g = s.game
        g.state["explorer_location"] = "df_cargo_bay"
        with redirect_stdout(io.StringIO()):
            g._start_combat("rat_swarm")
        g.explorer.take_stress(2)
        s.turn("2", "switch steward", s.view("2"))
        s = self.world(True)
        self.assertTrue(s.game.in_combat)
        self.assertTrue(any(s.game.explorer.stress))
        self.assertEqual(s.role("2"), "explorer")
        self.assertIn("Player 2", s.turn("1", "switch steward", s.view("1")))

    def test_role_routing_does_not_heal_or_change_the_day(self):
        s = self.world()
        s.game.explorer.take_stress(2)
        s.game.steward.take_stress(2)
        s.turn("1", "switch steward", s.view("1"))
        s.turn("2", "look", s.view("2"))
        s.turn("1", "look", s.view("1"))
        self.assertTrue(any(s.game.explorer.stress))
        self.assertTrue(any(s.game.steward.stress))
        self.assertEqual(s.game.state["day"], 1)

    async def test_explorer_sleep_leaves_steward_in_place(self):
        await self.start(self.world())
        await self.connect(1)
        await self.connect(2)
        await self.send(2, "switch steward")
        before = self.session.view("2")[1]
        self.assertNotEqual(before, "skerry_shelter")
        self.assertIn("explorer · Day 2", await self.send(1, "rest"))
        self.assertIn("did not run", await self.send(2, "rest"))
        for seat in (1, 2):
            await self.leave(seat)
        resumed = self.world(resume=True)
        self.assertEqual(resumed.view("1"), (2, "skerry_shelter"))
        self.assertEqual(resumed.view("2"), (2, before))
        self.assertEqual(resumed.role("2"), "steward")

    async def test_return_keeps_live_garden_work_in_place(self):
        for size in (2, 3, 4):
            with self.subTest(size=size):
                server = await self.start(self.world())
                seats = range(1, size + 1)
                for seat in seats:
                    await self.connect(seat)
                for line in ("switch steward", "dig a garden north of junkyard",
                             "north", "plant vine"):
                    await self.send(2, line)
                for line in ("east", "south", "seek sun", "seek home"):
                    await self.send(1, line)
                self.assertIn("did not run", await self.send(2, "rest"))
                self.assertEqual(self.session.view("1"), (2, "skerry_landing"))
                self.assertEqual(self.session.view("2"), (2, "skerry_garden"))
                game = self.session.game
                self.assertEqual(game.agents_db[game.steward_name.lower()]["location"],
                                 "skerry_garden")
                for seat in seats:
                    await self.leave(seat)
                server.close()
                await server.wait_closed()
                server = await self.start(self.world(resume=True))
                for seat in seats:
                    room = "Small Garden" if seat == 2 else "Landing Pad"
                    self.assertIn(room, await self.connect(seat))
                self.assertIn("1/3", await self.send(2, "survey"))
                for seat in seats:
                    await self.leave(seat)
                server.close()
                await server.wait_closed()
