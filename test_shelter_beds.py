"""The shelter has recruit beds even when both leads are home."""
import io
import random
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from engine import parser, save
from main import Game


class ShelterBeds(unittest.TestCase):
    def setUp(self):
        self.addCleanup(random.setstate, random.getstate())
        random.seed(4)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        slots = patch.object(save, "SAVE_DIR", Path(tmp.name))
        slots.start()
        self.addCleanup(slots.stop)
        self.g = Game()
        with redirect_stdout(io.StringIO()):
            self.g.new_game()
        self.play("skip")
        self.play("switch steward")

    def play(self, line):
        with redirect_stdout(io.StringIO()) as log:
            self.g.handle_command(*parser.parse(line))
        return log.getvalue()

    def recruit(self, key):
        npc = self.g.npcs_db[key]
        npc.update(recruited=True, following=False, location="skerry_central")
        self.g.state["recruited_npcs"].append(key)

    def reload(self):
        self.play("save")
        slot = save._slot_name_for(self.g.seed_name)
        self.g = Game()
        with redirect_stdout(io.StringIO()):
            self.g.load(slot)

    def upgrade(self, materials):
        self.g.steward.inventory[:] = materials
        with patch("engine.dice.roll_4df", return_value=[1] * 4):
            self.assertIn("Upgraded", self.play("upgrade shelter"))

    def counts(self, used, total):
        line = f"Beds taken: {used}/{total}"
        self.assertIn(line, self.play("check shelter"))
        name = self.g.skerry.get_room("skerry_shelter").name
        report = self.play("check skerry").split(name, 1)[1]
        self.assertIn(line, report.split("Working:", 1)[0])

    def test_leads_do_not_use_recruit_beds(self):
        self.counts(0, 2)
        self.assertIn("Population: 2/", self.play("check skerry"))
        self.recruit("emmy")
        self.assertNotIn("Use SETTLE", self.play("check skerry"))
        self.play("settle emmy in shelter")
        self.counts(1, 2)
        self.play("settle emmy in junkyard")
        self.counts(0, 2)
        self.recruit("dax")
        self.assertIn("full", self.play("settle dax in junkyard"))
        self.assertIsNone(self.g.npcs_db["dax"].get("settled_room"))

    def test_upgrades_keep_beds_and_add_two_each(self):
        people = ["emmy", "dax", "varis", "tilly", "chris", "callum", "lira"]
        self.recruit(people[0])
        for i, name in enumerate(("shelter", "barracks", "commons")):
            if i == 1:
                self.upgrade(["metal_scraps"] * 3 + ["torn_fabric"] * 2)
            if i == 2:
                self.upgrade(["ancient_alloys", "crystal_shards", "torn_fabric", "torn_fabric"])
            total = 2 * (i + 1)
            for person in people[total - 2:total]:
                if person not in self.g.state["recruited_npcs"]:
                    self.recruit(person)
                self.play(f"settle {person} in {name}")
                self.assertEqual(self.g.npcs_db[person].get("settled_room"), "skerry_shelter")
            extra = people[total]
            self.recruit(extra)
            self.play(f"settle {extra} in junkyard")
            self.assertIn("full", self.play(f"settle {extra} in {name}"))
            self.reload()
            self.assertEqual(self.g.npcs_db[extra]["settled_room"], "skerry_junkyard")
            self.assertEqual(self.g.npcs_db[extra]["assignment"], "salvage")
            self.assertEqual(self.g.skerry.get_room("skerry_shelter").max_workers, i + 2)
            self.counts(total, total)
            self.assertIn(f"{total} beds", self.play("tasks"))
