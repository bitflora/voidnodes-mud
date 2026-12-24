"""An explorer who never plays the steward still has a game, and never gets stuck."""
import io
import random
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from engine import parser, recruit, save
from main import Game

PLACES = ("dead ship", "white steps", "blue light", "green light", "ice")
SCRAPS = ("metal_scraps", "wire", "torn_fabric", "resin")
MOVES = {"WHEEDLE": (-1, 0), "APPEAL": (0, -1), "SUGGEST": (1, 0), "DESCRIBE": (0, 1)}


class ExplorerAwayTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(random.setstate, random.getstate())
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        slots = patch.object(save, "SAVE_DIR", Path(temp.name))
        slots.start()
        self.addCleanup(slots.stop)
        self.start(14)

    def start(self, seed):
        random.seed(seed)
        self.g = Game()
        with redirect_stdout(io.StringIO()):
            self.g.new_game()
        self.play("skip")
        self.pad()

    def play(self, *lines):
        """Type each line the way the main loop would hand it over."""
        with redirect_stdout(io.StringIO()) as out:
            for line in lines:
                if self.g.in_recruit:
                    self.g._handle_recruit_input(line)
                else:
                    self.g.handle_command(*parser.parse(line))
                while self.g.in_compel:
                    self.g._handle_compel_input("accept")
        self.assertEqual(self.g.state["current_phase"], "explorer")
        return out.getvalue()

    def reload(self):
        self.play("save")
        with redirect_stdout(io.StringIO()):
            slot = save._slot_name_for(self.g.state["world_seed_name"])
            self.g = Game()
            self.g.load(slot)

    def pad(self):
        way = {"skerry_junkyard": ("east", "south"), "skerry_shelter": ("south", "south")}
        self.play(*way.get(self.g.current_room().id, ()))
        self.assertEqual(self.g.current_room().id, "skerry_landing")

    def talk(self, npc_id):
        """Step toward the spot with the most ways on. Return True if they join."""
        npc = self.g.npcs_db[npc_id]
        self.play("recruit " + npc["name"])
        while self.g.in_recruit:
            board = self.g.recruit_state
            if board["score"] >= board["threshold"]:
                self.play("done")
                break
            shut, (r, c) = board["visited"] | board["eliminated"], board["pos"]

            def ways_on(move):
                spot = (r + MOVES[move][0], c + MOVES[move][1])
                near = recruit.get_adjacent(*spot, board["grid_size"])
                return sum(n not in shut for n in near)

            self.play(max(recruit.get_available_directions(board), key=ways_on))
        return bool(npc.get("recruited"))

    def visit(self, light, plan):
        """Walk the rooms where nothing leaps out, do what the plan says, and come home."""
        self.pad()
        self.play("seek " + light)
        entry = self.g.current_room()
        self.assertNotEqual(entry.zone, "skerry")
        done, trail = set(), []
        while True:
            room = self.g.current_room()
            if room.id not in done:
                done.add(room.id)
                if plan == "people":
                    for npc_id in list(room.npcs):
                        self.talk(npc_id)
                elif not room.enemies:
                    self.play("scavenge", "scavenge", "take all")
                    for art_id, art in self.g._artifacts_in_room(room.id):
                        if art_id in self.g.state["artifacts_status"]:
                            self.play("take " + art["name"])
            ahead = [d for d, to in room.exits.items()
                     if self.g.rooms[to].zone == room.zone and to not in done
                     and not any(self.g.enemies_db[e].get("aggressive")
                                 for e in self.g.rooms[to].enemies)]
            if ahead:
                trail.append(room.id)
                self.play(ahead[0])
            elif trail:
                back = trail.pop()
                self.play(next(d for d, to in room.exits.items() if to == back))
            else:
                break
        self.assertEqual(self.g.current_room().id, entry.id)
        self.play("seek home")
        while self.g.seed.motes < 3:
            self.earn_fare()
        self.pad()

    def finds(self):
        return [i for i in self.g.explorer.inventory if i in self.g.artifacts_db]

    def follow(self, plan, goal=2, days=60, turn=lambda: None):
        """Go from place to place with real dice until the plan has paid off."""
        while self.g.state["day"] <= days:
            for light in PLACES:
                self.visit(light, plan)
                turn()
                if len(self.finds() if plan == "finds" else self.people()) >= goal:
                    return
        self.fail(f"{plan}: goal not met in {days} days")

    def earn_fare(self):
        """Search the junkyard for a day and feed the seed what turns up."""
        self.pad()
        self.play("north", "west", "scavenge", "scavenge", "scavenge")
        for item in [i for i in self.g.explorer.inventory if i in SCRAPS]:
            self.play("feed " + self.g.items_db[item]["name"])
        self.play("rest")

    def people(self):
        return self.g.state["recruited_npcs"]

    def assert_home_untouched(self):
        self.assertEqual(self.g.skerry.structures, [])
        self.assertEqual(self.g.skerry.get_garden_plots(), [])
        self.assertTrue(all(self.g.npcs_db[n]["assignment"] == "idle" for n in self.people()))

    def test_bringing_people_home_lasts(self):
        for seed in (5, 11, 16, 20):
            with self.subTest(seed=seed):
                self.start(seed)
                self.follow("people")
                friends = list(self.people())
                for npc_id in friends:
                    self.play("settle " + self.g.npcs_db[npc_id]["name"])
                self.visit("white steps", "people")
                self.reload()
                self.assertEqual(self.people(), friends)
                for npc_id in friends:
                    self.assertFalse(self.g.npcs_db[npc_id]["following"])
                    self.assertIn(npc_id, self.g.rooms["skerry_central"].npcs)
                self.assert_home_untouched()

    def test_finds_can_grow_the_seed_or_stay_in_the_pack(self):
        for seed in (5, 11, 16, 20):
            with self.subTest(seed=seed):
                self.start(seed)
                self.follow("finds")
                fed = "wax_feather"
                kept = next(i for i in self.finds() if i != fed)
                motes = self.g.seed.motes
                self.play("feed feather")
                self.assertEqual(self.g.seed.motes, motes + 6)
                self.play("keep " + self.g.artifacts_db[kept]["name"])
                self.assertEqual(self.g.seed.motes, motes + 6)
                self.reload()
                self.assertNotIn(fed, self.finds())
                self.assertIn(kept, self.finds())
                self.assertEqual(self.g.state["artifacts_status"][fed], "fed")
                self.assertEqual(self.g.state["artifacts_status"][kept], "kept")
                self.assertEqual(self.g.state["zones_cleared"], 2)
                self.assert_home_untouched()

    def test_a_lost_fight_that_takes_the_fare_can_be_made_up(self):
        """The seed is down to its last mote. Scraps from home pay for the next trip."""
        self.g.seed.motes = 7
        self.play("seek dead ship", "north")
        with patch("engine.dice.opposed_roll", return_value=(9, 0, 9, [1] * 4, [-1] * 4)):
            with redirect_stdout(io.StringIO()):
                self.g._start_combat("rat_swarm")
                self.g._enemy_turn()
        self.assertEqual(self.g.current_room().id, "skerry_landing")
        self.assertEqual((self.g.seed.motes, self.g.state["day"]), (1, 2))
        self.assertTrue(self.g.explorer.consequences["severe"])
        self.reload()
        self.assertIn("last mote", self.play("seek dead ship"))
        self.assertEqual(self.g.seed.motes, 1)

        self.play("north", "west")
        with patch("engine.dice.roll_4df", return_value=[0] * 4), \
                patch("commands.examine.random.choice", return_value="wire"):
            self.play("scavenge")
        self.play("feed wire")
        self.assertEqual(self.g.seed.motes, 2)
        self.pad()
        self.play("seek dead ship", "seek home")
        self.assertEqual((self.g.seed.motes, self.g.state["day"]), (1, 3))
        self.assertTrue(self.g.seed.alive)

    def test_a_month_without_a_steward_leaves_home_ready_for_one(self):
        self.follow("people", goal=1)
        while self.g.state["day"] < 31:
            self.play("rest")
        self.reload()
        self.assertTrue(self.g.seed.alive)
        self.assertFalse(any(self.g.steward.stress))
        self.assertFalse(any(self.g.steward.consequences.values()))
        self.assert_home_untouched()
        with redirect_stdout(io.StringIO()) as out:
            for line in ("switch steward", "build small garden north of junkyard"):
                self.g.handle_command(*parser.parse(line))
        self.assertLessEqual(out.getvalue().count("Night "), 10)
        self.assertEqual(len(self.g.skerry.get_garden_plots()), 1)

    def test_a_table_of_explorers_shares_one_trip(self):
        for players in (2, 3, 4):
            with self.subTest(players=players):
                self.start(players)
                self.play(f"players {players}")
                seats = set()

                def turn():
                    seats.add(self.g.state["shared_turns"]["active"])
                    self.play("pass")

                self.follow("finds", turn=turn)
                found = self.finds()
                self.assertGreater(len(seats), 1)
                self.reload()
                self.assertEqual(self.finds(), found)
                self.assertEqual(self.g.state["shared_turns"]["count"], players)
                self.assertEqual(self.g.state["current_phase"], "explorer")
                self.assert_home_untouched()


if __name__ == "__main__":
    unittest.main()
