"""Home choices from a fresh save, without supplies from a trip."""
import io
import random
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from engine import parser, save
from main import Game


class HomeStartTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(random.setstate, random.getstate())
        random.seed(14)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        slots = patch.object(save, "SAVE_DIR", Path(temp.name))
        slots.start()
        self.addCleanup(slots.stop)
        self.g = Game()
        with redirect_stdout(io.StringIO()):
            self.g.new_game()
        self.play("skip")

    def play(self, *lines):
        with redirect_stdout(io.StringIO()) as out:
            for line in lines:
                cmd, args = parser.parse(line)
                self.assertTrue(parser.is_valid_for_phase(cmd, self.g.state["current_phase"]), line)
                self.g.handle_command(cmd, args)
        return out.getvalue()

    def reload(self):
        self.play("save")
        with redirect_stdout(io.StringIO()):
            self.g = Game()
            self.g.load("tuft")

    def dig(self):
        self.play("switch steward", "build small garden north of junkyard", "north")
        self.assertEqual(len(self.g.skerry.get_garden_plots()), 1)

    def test_natural_words_at_white_steps(self):
        self.play("east", "south", "seek white steps")
        self.assertIn("rings twice", self.play("inspect the goat bell"))
        self.play("north")
        detail = self.play("look feather")
        self.assertIn("White Feather", detail)
        for line in ("look at feather", "examine the feather", "read the feather",
                     "inspect a feather", "LOOK  AT  THE  WHITE FEATHER"):
            self.assertEqual(self.play(line), detail, line)
        for take, drop in (("take the feather", "put down the feather"),
                           ("pick up a feather", "set down feather"),
                           ("get the white feather", "lay the feather down")):
            self.play(take)
            self.assertEqual(self.g.explorer.inventory.count("wax_feather"), 1)
            self.play(drop)
            self.reload()
            self.assertNotIn("wax_feather", self.g.explorer.inventory)
            self.assertEqual(self.g.current_room().items.count("wax_feather"), 1)
        self.play("pick up the white feather")
        self.reload()
        self.assertEqual(self.g.explorer.inventory.count("wax_feather"), 1)

    def test_object_words_are_local_to_the_action(self):
        for line in ("put feather", "set feather", "put feather in pack", "lay rope"):
            self.assertEqual(parser.parse(line)[0], "unknown")
        self.assertEqual(parser.parse("say pick up the rope"), ("say", ["pick", "up", "the", "rope"]))
        self.assertEqual(parser.parse("pick up"), ("take", []))
        self.assertEqual(parser.parse("drop a"), ("drop", []))
        self.assertEqual(parser.parse("take the"), ("take", []))
        self.assertEqual(parser.parse("look at an old bell"), ("look", ["old", "bell"]))
        self.assertEqual(parser.parse("down"), ("go", ["down"]))

    def test_vine_to_rope_and_handoff(self):
        self.dig()
        self.play("plant vine")
        self.assertNotIn("tangle_vine_cutting", self.g.current_room().items)
        self.reload()
        self.assertIn("full", self.play("plant tuber"))
        self.assertIn("feral_tuber", self.g.current_room().items)
        self.play("rest", "rest", "rest", "harvest", "craft rope")
        made = self.g.steward.inventory.count("rope")
        self.assertGreater(made, 0)
        self.play("south", "west", "give rope to explorer", "switch explorer")
        self.reload()
        self.assertIn("rope", self.g.explorer.inventory)
        self.assertEqual(self.g.steward.inventory.count("rope"), made - 1)

        self.play("east", "south", "seek white steps")
        self.assertIn("loop", self.play("look at the basket"))
        self.assertIn("tools", self.play("use rope on basket"))
        self.assertNotIn("rope", self.g.explorer.inventory)
        self.reload()
        self.assertIn("still", self.play("look"))
        self.play("take tools", "seek home", "north", "north", "give tools to steward")
        self.assertIn("basic_tools", self.g.steward.inventory)
        self.play("switch steward", "south", "west", "north")
        with patch("engine.dice.skill_check", return_value=(2, 2, [0]*4)):
            self.play("upgrade garden")
        self.reload()
        self.assertEqual(len(self.g.skerry.get_garden_plots()), 4)

    def test_island_sights_are_local_and_match_the_room(self):
        self.assertNotIn("hoof", self.play("look steps"))
        self.play("east", "south", "seek sun")
        self.assertIn("wet sand", self.play("look wave"))
        self.assertIn("rings twice", self.play("look at the goat bell"))
        self.assertIn("hoof", self.play("probe steps"))
        self.assertIn("basket", self.play("ih"))
        self.assertIn("stuck", self.play("pull the torn net"))
        self.assertNotIn("basic_tools", self.g.current_room().items)
        self.assertIn("loop", self.play("ih"))
        self.play("north")
        self.assertIn("small set", self.play("ih straps"))
        self.assertIn("dust", self.play("probe the bench"))
        self.assertNotIn("wet sand", self.play("look wave"))
        self.assertNotIn("stuck", self.play("pull net"))

    def test_pool_retries_and_no_second_reward(self):
        self.play("east", "south", "seek white steps")
        self.assertIn("basket", self.play("look"))
        self.assertIn("clink", self.play("probe pool"))
        self.assertIn("hand", self.play("pull the basket"))
        self.play("use rope on basket")
        self.assertNotIn("basic_tools", self.g.current_room().items)
        self.g.explorer.inventory.extend(["rope", "rope"])
        self.play("use rope on bell", "north", "use rope on basket", "south")
        self.assertEqual(self.g.explorer.inventory.count("rope"), 2)
        self.play("tie rope to the loop")
        self.reload()
        self.assertNotIn("basket", self.play("ih"))
        self.assertIn("net", self.play("ih"))
        self.assertIn("gone", self.play("use rope on basket"))
        self.assertEqual(self.g.explorer.inventory.count("rope"), 1)
        self.assertEqual(self.g.current_room().items.count("basic_tools"), 1)
        self.play("take tools")
        self.reload()
        self.play("use rope on pool")
        self.assertNotIn("basic_tools", self.g.current_room().items)

    def test_tuber_grows_back_without_storehouse(self):
        self.assertEqual(parser.parse("dig 1"), ("uproot", ["1"]))
        self.play("switch steward", "dig a garden north of junkyard", "north")
        self.play("take tuber", "plant tuber", *(["rest"] * 11), "harvest")
        self.reload()
        self.assertIn("Food at home", self.play("check stores"))
        self.assertEqual(self.g.skerry.food_stores[0]["item_id"], "feral_tuber_harvest")
        first = self.g.skerry.food_stores[0]["quantity"]
        self.play(*(["rest"] * 11), "harvest")
        self.assertGreater(sum(b["quantity"] for b in self.g.skerry.food_stores), first)

    def test_first_plot_only_and_upgrade(self):
        self.dig()
        self.play("plant vine", "build small garden south of junkyard")
        self.reload()
        self.assertEqual(len(self.g.skerry.gardens), 1)
        self.g.steward.inventory.append("basic_tools")
        with patch("engine.dice.skill_check", return_value=(2, 2, [0]*4)):
            self.play("upgrade garden")
        self.reload()
        self.assertEqual(len(self.g.skerry.get_garden_plots()), 4)
        self.assertTrue(self.g.skerry.get_plot(1)["plant"])
        self.assertEqual(self.g.current_room().garden_level, 0)

    def test_existing_world_learns_recipe_once(self):
        self.g.state["recipes"].pop("vine_rope")
        self.g.state["discovered_recipes"].remove("vine_rope")
        self.reload()
        self.reload()
        self.assertEqual(self.g.state["recipes"]["vine_rope"]["result"], "rope")
        self.assertEqual(self.g.state["discovered_recipes"].count("vine_rope"), 1)

    def test_find_stays_a_surprise_until_kept(self):
        self.play("east", "south", "seek sun")
        with patch("engine.dice.skill_check", return_value=(5, 3, [0]*4)):
            sight = self.play("north")
        self.assertIn("White Feather", sight)
        self.assertIn("honey", self.play("look feather"))
        self.play("take feather", "south")
        self.reload()
        pack = self.play("look feather", "probe feather", "inventory")
        self.assertIn("White Feather", pack)
        for leak in ("Feed to ", "Special:", "Mote value", "6 motes", "by the fire"):
            self.assertNotIn(leak, sight + pack)
        for item in ("feather", "white feather"):
            self.assertIn("no effect", self.play(f"use {item} on loop"))
        self.assertIn("don't have", self.play("use rope on loop"))
        self.assertEqual(self.g.explorer.inventory.count("wax_feather"), 1)
        self.assertNotIn("basic_tools", self.g.current_room().items)
        self.play("seek home")
        self.assertIn("by the fire", self.play("keep feather"))
        self.reload()
        self.assertIn("by the fire", self.play("look"))

    def test_search_keeps_reward_hidden_until_fed(self):
        self.play("east", "south", "seek sun")
        with patch("engine.dice.skill_check", return_value=(-3, -5, [0]*4)):
            self.play("north")
        with patch("engine.dice.skill_check", return_value=(4, 2, [0]*4)):
            found = self.play("scavenge")
        self.assertIn("White Feather", found)
        self.assertNotIn("Feed to ", found)
        self.assertNotIn("Special:", found)
        self.play("take feather", "south", "seek home")
        self.assertIn("6 motes", self.play("feed feather"))
        self.reload()
        self.assertIn("white blooms", self.play("look"))

    def test_repeat_trip_and_dawn_salvage_are_distinct(self):
        self.play("east", "south")
        self.assertIn("Home is free", self.play("help"))
        self.play("seek sun", "seek home")
        self.g.state["_seek_cost_explained"] = True  # old save
        self.reload()
        before = self.g.seed.motes
        outbound = self.play("seek sun")
        self.assertIn(f"1 mote. I have {before - 1} left", outbound)
        self.assertEqual(self.g.seed.motes, before - 1)
        self.g.state["steward_name"] = "Ash"
        self.g.events_db["steward_events"] = [
            e for e in self.g.events_db["steward_events"] if e["id"] == "void_debris"
        ]
        pack = list(self.g.steward.inventory)
        with patch("random.random", return_value=0), \
                patch("engine.dice.skill_check", return_value=(2, 1, [0]*4)):
            home = self.play("seek home")
        self.assertLess(home.index("free"), home.index("Void Debris"))
        self.assertEqual(self.g.seed.motes, before - 1)
        self.assertEqual(self.g.steward.inventory[:-1], pack)
        found = self.g.items_db[self.g.steward.inventory[-1]]["name"]
        self.assertIn("Ash", home)
        self.assertIn(found, home)
        self.reload()
        self.assertIn(found, self.play("switch steward"))

    def test_failed_salvage_and_legacy_return(self):
        self.play("east", "south", "seek sun")
        self.g.events_db["steward_events"] = [
            e for e in self.g.events_db["steward_events"] if e["id"] == "void_debris"
        ]
        pack = list(self.g.steward.inventory)
        before = self.g.seed.motes
        with patch("random.random", return_value=0), \
                patch("engine.dice.skill_check", return_value=(0, -1, [0]*4)):
            home = self.play("enter void")
        self.assertIn("free", home)
        self.assertIn("Void Debris", home)
        self.assertEqual(self.g.seed.motes, before)
        self.assertEqual(self.g.steward.inventory, pack)

    def test_partial_beacon_name_never_picks_the_first_wreck(self):
        self.g.seed.feed(150)
        self.play("switch steward")
        routes = [("frozen_wreck", "fw_entrance"), ("verdant_wreck", "vw_airlock"),
                  ("debris_field", "df_entrance")]
        for order in (routes, routes[::-1]):
            with self.subTest(first=order[0]):
                self.g.state["beacons"] = dict(order)
                self.reload()
                room, motes, day = self.g.current_room().id, self.g.seed.motes, self.g.state["day"]
                msg = self.play("seek wreck")
                self.assertEqual((self.g.current_room().id, self.g.seed.motes, self.g.state["day"]),
                                 (room, motes, day))
                self.assertIn("Frozen Wreck", msg)
                self.assertIn("Verdant Wreck", msg)
                self.assertNotIn("Debris Field", msg)
                self.play("seek cold")
                self.assertEqual(self.g.current_room().id, "fw_entrance")
                self.assertEqual(self.g.seed.motes, motes - 1)
                self.reload()
                self.assertNotIn("SEEK HOME", self.play("seek verdant"))
                self.play("seek home")
                self.assertEqual(self.g.current_room().id, "skerry_landing")
                self.play("seek verdant wreck")
                self.assertEqual(self.g.current_room().id, "vw_airlock")
                self.play("seek home")

    def test_beacon_with_wrong_room_does_not_charge(self):
        self.play("switch steward")
        self.g.state["beacons"] = {"frozen_wreck": "vw_airlock"}
        room, motes = self.g.current_room().id, self.g.seed.motes
        self.assertIn("dark", self.play("seek frozen"))
        self.assertEqual((self.g.current_room().id, self.g.seed.motes), (room, motes))

    def test_trip_errors_do_not_give_orders(self):
        log = self.play("seek", "east", "south")
        self.g.seed.motes = 1
        log += self.play("seek sun", "switch steward", "seek", "seek ice")
        for order in ("Type SEEK", "FEED me", "PLACE BEACON"):
            self.assertNotIn(order, log)
        self.assertEqual(self.g.seed.motes, 1)

    def test_beacon_trip_shows_each_fare_only_when_paid(self):
        self.g.state["beacons"] = {"debris_field": "df_entrance"}
        self.play("switch steward")
        self.assertIn("each way", self.play("help"))
        self.g.seed.motes = 2
        self.assertNotIn("cost 1 mote", self.play("seek debris"))
        self.assertEqual(self.g.seed.motes, 2)
        self.g.seed.motes = 3
        self.assertIn("1 mote. I have 2 left", self.play("seek debris"))
        self.reload()
        self.assertIn("1 mote. I have 1 left", self.play("seek home"))
        self.assertEqual(self.g.seed.motes, 1)

    def test_tend_or_wait_through_reload(self):
        self.dig()
        self.play("plant tuber")
        self.assertIn("1 mote", self.play("tend 1"))
        self.assertIn("3/11", self.play("tend 1 with mote"))
        self.reload()
        self.assertIn("today", self.play("tend 1 with mote"))
        self.assertEqual(self.g.seed.motes, 14)
        self.assertEqual(self.g.state["day"], 1)
        self.assertIn("7/11", self.play("rest", "tend 1 with mote"))
        self.assertIn("ripe", self.play("rest", "tend 1 with mote"))
        self.play("harvest")
        self.reload()
        self.assertEqual(self.g.state["day"], 3)
        self.assertEqual(self.g.seed.motes, 12)
        self.assertEqual(self.g.skerry.food_stores[0]["item_id"], "feral_tuber_harvest")
        self.assertIn("today", self.play("tend 1 with mote"))

    def test_tend_never_charges_for_a_miss(self):
        self.dig()
        paid = "tend 1 with mote"
        self.play(paid, "plant vine", "tend 2 with mote", "tend 1", "tend 1 with more",
                  "switch explorer", paid, "switch steward")
        self.assertEqual(self.g.seed.motes, 15)
        self.g.seed.motes = 3
        self.assertIn("keep", self.play(paid))
        self.assertEqual(self.g.seed.motes, 3)
        self.assertEqual(self.g.skerry.get_plot(1)["plant"]["growth"], 0)
        self.g.seed.motes = 4
        self.assertIn("ripe", self.play(paid))
        self.play("rest", paid)
        self.assertEqual(self.g.seed.motes, 3)
        self.assertEqual(self.g.skerry.get_plot(1)["plant"]["growth"], 3)

    def test_one_light_per_day_across_shared_turns(self):
        self.dig()
        self.play("plant tuber", "players 2", "tend 1 with a mote", "pass")
        self.assertIn("today", self.play("tend 1 with mote"))
        self.assertEqual(self.g.seed.motes, 14)
        self.assertEqual(self.g.skerry.get_plot(1)["plant"]["growth"], 3)

    def test_explorer_can_sleep_at_home_and_leave_again(self):
        self.play("east", "south", "seek sun")
        self.assertIn("home", self.play("rest"))
        self.assertEqual(self.g.state["day"], 1)
        self.assertEqual(self.g.current_room().id, "ws_shore")
        self.play("seek home")
        self.g.explorer.take_stress(2)
        self.g.steward.take_stress(2)
        self.assertIn("Day 3", self.play("sleep"))
        self.reload()
        self.assertEqual(self.g.state["current_phase"], "explorer")
        self.assertEqual(self.g.current_room().id, "skerry_shelter")
        self.assertFalse(any(self.g.explorer.stress))
        self.assertTrue(any(self.g.steward.stress))
        before = self.g.seed.motes
        self.play("south", "south", "seek sun")
        self.assertEqual(self.g.current_room().id, "ws_shore")
        self.assertEqual(self.g.seed.motes, before - 1)

    def test_rest_cannot_skip_a_fight(self):
        for role in ("explorer", "steward"):
            self.g.in_combat = True
            room = self.g.current_room()
            self.assertIn("fight", self.play("rest"))
            self.assertIs(self.g.current_room(), room)
            self.assertEqual(self.g.state["day"], 1)
            self.g.in_combat = False
            if role == "explorer":
                self.play("switch steward")

    def test_follower_has_one_location_after_sleep(self):
        self.g.state["recruited_npcs"] = ["emmy"]
        npc = self.g.npcs_db["emmy"]
        npc.update(recruited=True, following=True, location="skerry_central")
        self.g.rooms["skerry_central"].add_npc("emmy")
        self.play("east", "south", "seek sun", "seek home")
        self.assertEqual(npc["location"], "skerry_landing")
        self.play("rest")
        self.reload()
        self.assertEqual(self.g.npcs_db["emmy"]["location"], "skerry_shelter")
        self.assertFalse(any("emmy" in room.npcs for room in self.g.rooms.values()))
        self.play("south")
        self.assertEqual(self.g.npcs_db["emmy"]["location"], "skerry_central")

    def test_recipes_follow_the_active_pack_and_room(self):
        self.g.explorer.inventory.append("plant_fiber")
        self.g.current_room().items.append("plant_fiber")
        self.g.steward.inventory.extend(["torn_fabric"] * 2)
        self.play("east")
        self.assertNotIn("Vine Rope [Ready]", self.play("recipes"))
        self.play("west")
        before = list(self.g.current_room().items), list(self.g.explorer.inventory), self.g.seed.motes
        book = self.play("recipes")
        self.assertIn("Vine Rope [Ready]", book)
        self.assertNotIn("Bandages [Ready]", book)
        self.assertNotIn("Signal Beacon", book)
        self.assertEqual(before, (self.g.current_room().items, self.g.explorer.inventory, self.g.seed.motes))
        self.play("switch steward")
        book = self.play("recipes")
        self.assertIn("Bandages [Ready]", book)
        self.assertNotIn("Vine Rope [Ready]", book)
        self.play("switch explorer")
        self.reload()
        self.assertIn("Vine Rope [Ready]", self.play("recipes"))
        with patch("commands.building.dice.skill_check", return_value=(0, 1, [0]*4)):
            self.play("craft vine rope")
        self.assertIn("rope", self.g.explorer.inventory)
        self.assertNotIn("plant_fiber", self.g.current_room().items)
        self.assertNotIn("Vine Rope [Ready]", self.play("recipes"))
        self.assertEqual(self.g.steward.inventory.count("torn_fabric"), 2)

    def test_recipe_list_checks_the_work_room_and_food_stores(self):
        self.g.state["discovered_recipes"].extend(["signal_beacon", "hearty_stew"])
        self.g.explorer.inventory.extend(["ancient_alloys", "luminous_moss", "wire"])
        self.g.skerry.food_stores.extend([
            {"item_id": "biodome_wheat_harvest", "quantity": 2},
            {"item_id": "moss_leaf_harvest", "quantity": 1},
        ])
        book = self.play("recipes")
        self.assertIn("Signal Beacon [Needs Workshop]", book)
        self.assertIn("Hearty Stew [Ready]", book)
        self.assertEqual(self.g.skerry.food_stores[0]["quantity"], 2)
        self.g.skerry.food_stores[0]["quantity"] = 1
        self.assertNotIn("Hearty Stew [Ready]", self.play("recipes"))

    def test_unlearned_recipe_does_not_give_away_its_name(self):
        for line in ("craft signal", "craft moon cake"):
            self.assertIn("don't know", self.play(line))
        self.assertNotIn("Signal Beacon", self.play("craft signal", "recipes"))

    def test_bed_is_separate_from_job_and_private_home(self):
        self.play("switch steward")
        self.g.state["recruited_npcs"] = ["emmy", "varis"]
        for name in self.g.state["recruited_npcs"]:
            self.g.npcs_db[name].update(recruited=True, following=False)
        with patch("engine.dice.skill_check", return_value=(2, 1, [0]*4)):
            msg = self.play("assign Emmy salvage")
        self.assertNotIn("SETTLE", msg)
        self.assertIn("Bed: none", self.play("check Emmy"))
        self.assertIn("bed", self.play("settle Emmy in The Junkyard"))
        self.play("rest")
        self.reload()
        status = self.play("check Emmy")
        self.assertIn("Bed: The Junkyard", status)
        self.assertIn("Own tent or house: none", status)
        self.assertEqual(self.g.npcs_db["emmy"]["assignment"], "salvage")
        self.play("assign Emmy idle")
        self.assertIn("already", self.play("settle Emmy in The Junkyard"))
        self.assertEqual(self.g.npcs_db["emmy"]["assignment"], "idle")
        self.assertIn("full", self.play("settle Varis in The Junkyard"))
        self.assertIn("Bed: none", self.play("check Varis"))
        self.g.steward.inventory.extend(["rope"] + ["torn_fabric"] * 4 + ["metal_scraps"] * 3)
        for home in ("tent", "house"):
            self.play("build house Emmy")
            self.reload()
            status = self.play("check Emmy")
            self.assertIn("Bed: The Junkyard", status)
            self.assertIn("Own tent or house: " + home, status)
