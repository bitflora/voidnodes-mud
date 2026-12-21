"""The steward's building economy: craft, recipes, build, craft queue, and upgrades.

These are the home-base commands behind the "put them to work, build, keep this
place running" half of the loop, and until now they had almost no direct coverage
(only a single craft and a garden upgrade elsewhere). They matter: a bug here
breaks crafting, base-building, and the workshop queue every time a steward uses
them.

Every test drives the real commands through the parser from a fresh, isolated save
(never a player's), with fixed seeds so the recruit talk and the world come out the
same. Dice are patched so the craft/upgrade outcome is decided independently of the
implementation's arithmetic, per the test-coverage playbook:

* shifts >= 0 succeeds, shifts 3-4 add a bonus item, shifts >= 4 is a masterwork,
  shifts < 0 fails and loses a material.

No production code changes.
"""
import io
import random
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from main import Game
from engine import parser, save
import engine.recruit as recruit_mod


# Patched skill_check returns: (total, shifts, four 4dF results).
PASS = (3, 2, [1, 1, 0, 0])          # shifts 2: a plain success
BONUS = (4, 3, [1, 1, 1, 0])         # shifts 3: a second item
MASTERWORK = (5, 4, [1, 1, 1, 1])    # shifts 4: a masterwork
FAIL = (0, -1, [-1, 0, 0, 0])        # shifts -1: fail, lose a material


def handle(g, *lines):
    """Run commands through the parser and return everything they printed.

    Does not assert phase validity, so a command that is rightly refused in the
    wrong phase still returns its refusal message.
    """
    buf = io.StringIO()
    with redirect_stdout(buf):
        for line in lines:
            g.handle_command(*parser.parse(line))
    return buf.getvalue()


def recruit_varis(g):
    """Play the recruit talk at the dead-ship entrance until it ends; return the id."""
    npc = g.current_room().npcs[0]
    with redirect_stdout(io.StringIO()):
        g.handle_command(*parser.parse("recruit " + g.npcs_db[npc]["name"]))
        guard = 0
        while g.in_recruit and guard < 1000:
            guard += 1
            dirs = recruit_mod.get_available_directions(g.recruit_state)
            g._handle_recruit_input(dirs[0] if dirs else "quit")
    return npc


class BuildingTestBase(unittest.TestCase):
    def setUp(self):
        self.addCleanup(random.setstate, random.getstate())
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        slots = patch.object(save, "SAVE_DIR", Path(tmp.name))
        slots.start()
        self.addCleanup(slots.stop)

    # ── fresh worlds ────────────────────────────────────────────────

    def new_steward(self, seed=0):
        """Fresh game, tutorial skipped, focus on the steward at home. No recruit."""
        random.seed(seed)
        g = Game()
        with redirect_stdout(io.StringIO()):
            g.new_game()
            g.handle_command(*parser.parse("skip"))
            g.handle_command(*parser.parse("switch steward"))
        return g

    def new_home(self, seed=0):
        """Fresh game, one recruit rescued and brought home, focus on the steward."""
        random.seed(seed)
        g = Game()
        with redirect_stdout(io.StringIO()):
            g.new_game()
            g.handle_command(*parser.parse("skip"))
            g.state["explorer_location"] = "skerry_landing"
            g.handle_command(*parser.parse("south"))
            g.handle_command(*parser.parse("south"))
            g.handle_command(*parser.parse("seek dead ship"))
            npc = recruit_varis(g)
            g.handle_command(*parser.parse("seek home"))
            g.handle_command(*parser.parse("switch steward"))
        return g, npc

    def give(self, char, item_id, n=1):
        for _ in range(n):
            char.add_to_inventory(item_id)


class CraftTests(BuildingTestBase):
    """cmd_craft — materials, skill roll, bonus tiers, and room requirements."""

    def test_craft_with_no_target_asks_what(self):
        g = self.new_steward()
        self.assertIn("What do you want to make?", handle(g, "craft"))

    def test_unknown_and_unlearned_recipes_are_refused(self):
        g = self.new_steward()
        # A word with no recipe at all.
        self.assertIn("You don't know how to make that.", handle(g, "craft widget"))
        # A real recipe the steward has not discovered yet reads the same.
        self.assertNotIn("signal_beacon", g.state["discovered_recipes"])
        self.assertIn("You don't know how to make that.", handle(g, "craft signal beacon"))

    def test_missing_materials_are_listed(self):
        g = self.new_steward()
        out = handle(g, "craft rope")
        self.assertIn("Missing materials", out)
        self.assertIn("Torn Fabric", out)
        self.assertIn("Resin", out)
        self.assertEqual(g.steward.inventory.count("rope"), 0)

    def test_partial_materials_still_refused(self):
        g = self.new_steward()
        self.give(g.steward, "torn_fabric")  # resin still missing
        self.assertIn("Missing materials", handle(g, "craft rope"))
        self.assertEqual(g.steward.inventory.count("torn_fabric"), 1)  # nothing spent

    def test_successful_craft_makes_one_and_spends_materials(self):
        g = self.new_steward()
        self.give(g.steward, "torn_fabric")
        self.give(g.steward, "resin")
        with patch("engine.dice.skill_check", return_value=PASS):
            out = handle(g, "craft rope")
        self.assertIn("Crafted: Rope!", out)
        self.assertEqual(g.steward.inventory.count("rope"), 1)
        self.assertEqual(g.steward.inventory.count("torn_fabric"), 0)
        self.assertEqual(g.steward.inventory.count("resin"), 0)

    def test_failed_craft_loses_a_material_and_makes_nothing(self):
        g = self.new_steward()
        self.give(g.steward, "torn_fabric")
        self.give(g.steward, "resin")
        with patch("engine.dice.skill_check", return_value=FAIL):
            out = handle(g, "craft rope")
        self.assertIn("Crafting failed", out)
        self.assertIn("Lost 1x Torn Fabric", out)
        self.assertEqual(g.steward.inventory.count("rope"), 0)
        self.assertEqual(g.steward.inventory.count("torn_fabric"), 0)  # one spent
        self.assertEqual(g.steward.inventory.count("resin"), 1)        # only the first mat

    def test_excellent_roll_yields_a_second_item(self):
        g = self.new_steward()
        self.give(g.steward, "torn_fabric")
        self.give(g.steward, "resin")
        with patch("engine.dice.skill_check", return_value=BONUS):
            out = handle(g, "craft rope")
        self.assertIn("second", out)
        self.assertEqual(g.steward.inventory.count("rope"), 2)

    def test_masterwork_roll_creates_a_masterwork_item(self):
        g = self.new_steward()
        self.give(g.steward, "torn_fabric")
        self.give(g.steward, "resin")
        with patch("engine.dice.skill_check", return_value=MASTERWORK):
            out = handle(g, "craft rope")
        self.assertIn("Masterwork", out)
        self.assertIn("masterwork:rope", g.steward.inventory)
        self.assertEqual(g.steward.inventory.count("rope"), 1)

    def test_plant_fibre_redirects_rope_to_vine_rope(self):
        g = self.new_steward()
        self.give(g.steward, "plant_fiber", 2)  # no fabric or resin
        with patch("engine.dice.skill_check", return_value=PASS):
            out = handle(g, "craft rope")
        self.assertIn("Crafted", out)
        self.assertEqual(g.steward.inventory.count("rope"), 1)

    def test_workshop_recipe_refused_outside_the_workshop(self):
        g = self.new_steward()
        g.state["discovered_recipes"].append("signal_beacon")
        self.give(g.steward, "ancient_alloys")
        self.give(g.steward, "luminous_moss")
        self.give(g.steward, "wire")
        # Standing in the shelter/central, not the workshop.
        self.assertIn("You need the Workshop to make this.", handle(g, "craft signal beacon"))


class RecipeTests(BuildingTestBase):
    """cmd_recipes — the known-recipe list and its readiness status."""

    def test_recipe_shows_need_more_when_short(self):
        g = self.new_steward()
        out = handle(g, "recipes")
        self.assertIn("Rope", out)
        self.assertIn("Need more", out)

    def test_recipe_shows_ready_when_materials_are_held(self):
        g = self.new_steward()
        self.give(g.steward, "torn_fabric")
        self.give(g.steward, "resin")
        out = handle(g, "recipes")
        self.assertIn("[Ready]", out)

    def test_recipe_names_a_required_workroom(self):
        g = self.new_steward()
        g.state["discovered_recipes"].append("signal_beacon")
        out = handle(g, "recipes")
        self.assertIn("Needs Workshop", out)


class BuildTests(BuildingTestBase):
    """cmd_build — digging a plot by hand, raising rooms, and NPC housing."""

    def test_build_menu_lists_options(self):
        g, npc = self.new_home()
        out = handle(g, "build")
        self.assertIn("Buildable", out)

    def test_dig_a_small_garden_by_hand(self):
        g, npc = self.new_home()
        out = handle(g, "build small garden north of junkyard", "north")
        self.assertIn("Built: Small Garden", out)
        self.assertEqual(len(g.skerry.get_garden_plots()), 1)

    def test_second_small_garden_points_to_upgrading(self):
        g, npc = self.new_home()
        handle(g, "build small garden north of junkyard", "north")
        self.assertIn("make it bigger", handle(g, "build small garden west of hollow"))

    def test_building_is_refused_in_explorer_phase(self):
        random.seed(0)
        g = Game()
        with redirect_stdout(io.StringIO()):
            g.new_game()
            g.handle_command("skip", [])
        out = handle(g, "build small garden north of junkyard")
        self.assertIn("handles the building", out)

    def test_unknown_structure_is_named(self):
        g, npc = self.new_home()
        self.assertIn("Nothing called 'florble'", handle(g, "build florble"))

    def test_build_without_a_location_lists_sites(self):
        g, npc = self.new_home()
        self.give(g.steward, "metal_scraps", 3)
        self.give(g.steward, "basic_tools")
        out = handle(g, "build workshop")
        self.assertIn("Where should the Workshop go", out)
        self.assertIn("of Basic Shelter", out)

    def test_build_with_an_unparseable_location(self):
        g, npc = self.new_home()
        self.give(g.steward, "metal_scraps", 3)
        self.give(g.steward, "basic_tools")
        out = handle(g, "build workshop sideways of shelter")
        self.assertIn("Couldn't understand that location", out)

    def test_build_into_an_occupied_direction_is_refused(self):
        g, npc = self.new_home()
        self.give(g.steward, "metal_scraps", 3)
        self.give(g.steward, "basic_tools")
        handle(g, "build workshop north of shelter")  # takes the shelter's north exit
        # A different structure aimed at the same occupied direction is refused.
        self.give(g.steward, "torn_fabric", 2)
        self.give(g.steward, "rope")
        self.assertIn("already has an exit", handle(g, "build apothecary north of shelter"))

    def test_build_room_places_it_and_spends_materials(self):
        g, npc = self.new_home()
        self.give(g.steward, "metal_scraps", 3)
        self.give(g.steward, "basic_tools")
        out = handle(g, "build workshop north of shelter", "north")
        self.assertIn("Built: Workshop", out)
        ids = [r.id for r in g.skerry.get_all_rooms()]
        self.assertIn("skerry_workshop", ids)
        self.assertEqual(g.steward.inventory.count("metal_scraps"), 0)
        self.assertEqual(g.steward.inventory.count("basic_tools"), 0)

    def test_built_room_survives_save_and_reload(self):
        g, npc = self.new_home()
        self.give(g.steward, "metal_scraps", 3)
        self.give(g.steward, "basic_tools")
        handle(g, "build workshop north of shelter", "north", "save", "quit")
        slot = save._slot_name_for(g.state["world_seed_name"])
        g2 = Game()
        with redirect_stdout(io.StringIO()):
            g2.load(slot)
        ids = [r.id for r in g2.skerry.get_all_rooms()]
        self.assertIn("skerry_workshop", ids)

    def test_build_a_tent_for_a_rescued_npc(self):
        g, npc = self.new_home()
        self.give(g.steward, "torn_fabric", 2)
        self.give(g.steward, "rope")
        out = handle(g, "build house " + g.npcs_db[npc]["name"])
        self.assertIn("Built a tent", out)
        self.assertEqual(g.skerry.get_house_level(npc), 1)

    def test_build_house_without_materials_lists_the_cost(self):
        g, npc = self.new_home()
        out = handle(g, "build house " + g.npcs_db[npc]["name"])
        self.assertIn("Need", out)
        self.assertIn("Torn Fabric", out)


class QueueTests(BuildingTestBase):
    """cmd_queue / cmd_unqueue — the workshop craft queue."""

    def setUp(self):
        super().setUp()
        self.g, self.npc = self.new_home()
        self.give(self.g.steward, "metal_scraps", 3)
        self.give(self.g.steward, "basic_tools")
        # Workshop north of the shelter; step inside it.
        handle(self.g, "build workshop north of shelter", "north")
        self.assertEqual(self.g.current_room().id, "skerry_workshop")

    def test_empty_queue_says_so(self):
        self.assertIn("Queue is empty", handle(self.g, "queue"))

    def test_queue_requires_the_workshop(self):
        handle(self.g, "south")  # back to the shelter
        self.assertIn("need to be in the workshop", handle(self.g, "queue rope"))

    def test_unknown_recipe_cannot_be_queued(self):
        self.assertIn("Unknown recipe", handle(self.g, "queue widget"))

    def test_unlearned_recipe_is_rejected(self):
        # Poultice needs the apothecary, which this world has not built, so it is
        # still unlearned even after the workshop auto-discovered its own recipes.
        self.assertNotIn("poultice", self.g.state["discovered_recipes"])
        self.assertIn("haven't learned", handle(self.g, "queue poultice"))

    def test_queue_a_quantity_and_show_it(self):
        out = handle(self.g, "queue 2 rope")
        self.assertIn("x2", out)
        shown = handle(self.g, "queue")
        self.assertIn("Rope", shown)
        self.assertIn("x2", shown)

    def test_unqueue_removes_then_reports_absence(self):
        handle(self.g, "queue rope")
        # A recipe that is not queued, while the queue is non-empty, is named.
        self.assertIn("isn't in the queue", handle(self.g, "unqueue torch"))
        self.assertIn("Removed Rope", handle(self.g, "unqueue rope"))


class UpgradeTests(BuildingTestBase):
    """cmd_upgrade — raising skerry rooms through their tiers."""

    def test_upgrade_with_no_target_gives_usage(self):
        g = self.new_steward()
        self.assertIn("Usage: UPGRADE <structure>", handle(g, "upgrade"))

    def test_upgrade_an_unbuilt_room(self):
        g = self.new_steward()
        self.assertIn("hasn't been built yet", handle(g, "upgrade apothecary"))

    def test_upgrade_without_materials_lists_them(self):
        g = self.new_steward()
        out = handle(g, "upgrade junkyard")
        self.assertIn("Missing materials", out)
        self.assertIn("Metal Scraps", out)

    def test_successful_upgrade_raises_the_room(self):
        g = self.new_steward()
        self.give(g.steward, "metal_scraps", 2)
        self.give(g.steward, "rope")
        room = g.skerry.get_room("skerry_junkyard")
        self.assertEqual(room.salvage_level, 0)
        with patch("engine.dice.skill_check", return_value=PASS):
            out = handle(g, "upgrade junkyard")
        self.assertIn("Upgraded to Salvage Yard", out)
        self.assertEqual(room.salvage_level, 1)
        self.assertEqual(room.max_workers, 2)

    def test_failed_upgrade_loses_a_material_and_keeps_the_level(self):
        g = self.new_steward()
        self.give(g.steward, "metal_scraps", 2)
        self.give(g.steward, "rope")
        room = g.skerry.get_room("skerry_junkyard")
        with patch("engine.dice.skill_check", return_value=FAIL):
            out = handle(g, "upgrade junkyard")
        self.assertIn("Upgrade failed", out)
        self.assertEqual(room.salvage_level, 0)
        self.assertEqual(g.steward.inventory.count("metal_scraps"), 1)

    def test_upgrade_reports_a_maxed_room(self):
        g = self.new_steward()
        room = g.skerry.get_room("skerry_junkyard")
        room.salvage_level = 2  # junkyard's max_level
        self.assertIn("already at maximum", handle(g, "upgrade junkyard"))

    def test_upgrade_garden_without_a_garden(self):
        g = self.new_steward()
        self.assertIn("No garden built yet", handle(g, "upgrade garden"))

    def test_upgrade_garden_adds_plots(self):
        g = self.new_steward()
        self.give(g.steward, "basic_tools")
        handle(g, "build small garden north of junkyard", "north")
        self.assertEqual(len(g.skerry.get_garden_plots()), 1)
        with patch("engine.dice.skill_check", return_value=PASS):
            handle(g, "upgrade garden")
        self.assertEqual(len(g.skerry.get_garden_plots()), 4)


if __name__ == "__main__":
    unittest.main()