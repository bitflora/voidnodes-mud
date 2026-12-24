"""A steward who never leaves home and never meets a recruit still has a game."""
import io
import random
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from engine import parser, save
from main import Game

GOOD, BAD = [1] * 4, [-1] * 4
WAY_BACK = {"skerry_shelter": ("south", "west"), "skerry_garden": ("south",)}


class StewardHomeTests(unittest.TestCase):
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
        self.play("skip", "switch steward")

    def play(self, *lines):
        with redirect_stdout(io.StringIO()) as out:
            for line in lines:
                self.g.handle_command(*parser.parse(line))
        return out.getvalue()

    def roll(self, dice, *lines):
        with patch("engine.dice.roll_4df", return_value=dice):
            return self.play(*lines)

    def reload(self):
        self.play("save")
        with redirect_stdout(io.StringIO()):
            slot = save._slot_name_for(self.g.state["world_seed_name"])
            self.g = Game()
            self.g.load(slot)

    def count(self, item):
        return self.g.steward.inventory.count(item)

    def plots(self):
        return len(self.g.skerry.get_garden_plots())

    def to_yard(self):
        self.play(*WAY_BACK.get(self.g.current_room().id, ()))
        self.assertEqual(self.g.current_room().id, "skerry_junkyard")

    def assert_stayed_home(self):
        self.assertEqual(self.g.state["recruited_npcs"], [])
        away = [r.id for r in self.g.rooms.values() if r.discovered and r.zone != "skerry"]
        self.assertEqual(away, [])

    def work_on(self, plan, days=40, turn=lambda: None):
        """Follow one plan with real dice and typed commands. Return the day it is done."""
        self.play("build small garden north of junkyard", "north",
                  "take vine", "plant vine", "south")
        while self.g.state["day"] <= days:
            self.to_yard()
            self.play("scavenge", "scavenge", "scavenge")
            turn()
            if plan == "shelter":
                ready = self.count("metal_scraps") >= 3 and self.count("torn_fabric") >= 2
            elif plan == "junkyard":
                self.play("north", "harvest", "plant vine", "south")
                if self.count("plant_fiber") >= 2 and not self.count("rope"):
                    self.play("craft vine rope")
                ready = self.count("metal_scraps") >= 2 and self.count("rope")
            else:
                if self.count("metal_scraps") >= 2 and self.count("wire"):
                    self.play("craft basic tools")
                ready = self.count("basic_tools")
            if ready and "Upgraded" in self.play(f"upgrade {plan}"):
                return self.g.state["day"]
            self.play("rest")
        self.fail(f"no {plan} after {days} days")

    def assert_changed(self, plan):
        rooms = self.g.rooms
        built = {"junkyard": rooms["skerry_junkyard"].salvage_level,
                 "shelter": rooms["skerry_shelter"].shelter_level,
                 "garden": self.plots() == 4}
        self.assertEqual(built, {p: p == plan for p in built})
        self.assertEqual((rooms["skerry_junkyard"].name, rooms["skerry_shelter"].name),
                         ("Salvage Yard" if plan == "junkyard" else "The Junkyard",
                          "Barracks" if plan == "shelter" else "Basic Shelter"))

    def test_each_plan_changes_home_and_lasts(self):
        """Luck changes how long a plan takes. It never blocks one."""
        for plan in ("garden", "junkyard", "shelter"):
            for seed in (5, 11, 16, 20):
                with self.subTest(plan=plan, seed=seed):
                    self.start(seed)
                    self.work_on(plan)
                    self.assert_changed(plan)
                    self.assert_stayed_home()
                    self.reload()
                    self.assert_changed(plan)

    def test_the_same_scraps_cannot_pay_for_two_plans(self):
        """Three metal scraps start any one plan. Each choice closes the others for now."""
        pack = ["metal_scraps"] * 3 + ["torn_fabric"] * 2 + ["wire", "rope"]
        after = {"upgrade junkyard": ("upgrade shelter", "craft basic tools"),
                 "upgrade shelter": ("upgrade junkyard", "craft basic tools"),
                 "craft basic tools": ("upgrade junkyard", "upgrade shelter")}
        for choice, others in after.items():
            with self.subTest(choice=choice):
                self.start(14)
                self.g.steward.inventory[:] = pack
                self.roll(GOOD, choice)
                left = list(self.g.steward.inventory)
                self.assertLess(self.count("metal_scraps"), 2)
                self.reload()
                self.roll(GOOD, *others)
                self.assertEqual(self.g.steward.inventory, left)

    def test_a_bad_roll_costs_one_scrap_and_can_be_made_up(self):
        self.g.steward.inventory[:] = ["metal_scraps", "metal_scraps", "rope"]
        self.assertIn("failed", self.roll(BAD, "upgrade junkyard"))
        self.assertEqual(self.g.steward.inventory, ["metal_scraps", "rope"])
        self.reload()
        self.assertIn("Missing", self.play("upgrade junkyard"))
        self.play("rest")
        self.to_yard()
        with patch("commands.examine.random.choice", return_value="metal_scraps"):
            self.roll([0] * 4, "scavenge")
        self.assertEqual(self.count("metal_scraps"), 2)
        self.assertIn("Upgraded", self.roll(GOOD, "upgrade junkyard"))
        self.assertEqual(self.g.steward.inventory, [])

    def test_buildings_that_need_people_take_nothing(self):
        pack = ["metal_scraps"] * 3 + ["basic_tools", "rope"] + ["torn_fabric"] * 2
        self.g.steward.inventory[:] = pack
        for name in ("storehouse", "workshop", "apothecary"):
            with self.subTest(name=name):
                self.assertIn("NPC", self.play(f"build {name} north of central clearing"))
                self.assertFalse(self.g.skerry.has_structure(name))
        self.assertEqual(self.g.steward.inventory, pack)

    def test_a_month_at_home_never_drains_the_seed_or_the_steward(self):
        motes = self.g.seed.motes
        self.play("build small garden north of junkyard", "north",
                  "take tuber", "plant tuber")
        for _ in range(30):
            self.play("rest", "harvest")
            self.assertGreaterEqual(self.g.seed.motes, motes)
        self.reload()
        self.assertEqual(self.g.state["day"], 31)
        self.assertTrue(self.g.seed.alive)
        self.assertFalse(any(self.g.steward.stress))
        self.assertTrue(self.g.skerry.get_plot(1)["plant"])
        self.assert_stayed_home()

    def test_a_table_of_stewards_shares_one_plan(self):
        for players in (2, 3, 4):
            with self.subTest(players=players):
                self.start(players)
                self.play(f"players {players}")
                seats = set()

                def turn():
                    seats.add(self.g.state["shared_turns"]["active"])
                    self.play("pass")
                    self.assertEqual(self.g.state["current_phase"], "steward")

                self.work_on("junkyard", turn=turn)
                self.assertGreater(len(seats), 1)
                self.reload()
                self.assert_changed("junkyard")
                self.assertEqual(self.g.state["shared_turns"]["count"], players)
                self.assert_stayed_home()


if __name__ == "__main__":
    unittest.main()
