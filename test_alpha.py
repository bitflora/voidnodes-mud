"""Regression tests for the first trip. Never use a player's saves."""
import io
import random
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from main import Game
from engine import parser, save


class AlphaTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(random.setstate, random.getstate())
        random.seed(17)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        slots = patch.object(save, "SAVE_DIR", Path(tmp.name))
        slots.start()
        self.addCleanup(slots.stop)
        quiet = redirect_stdout(io.StringIO())
        quiet.__enter__()
        self.addCleanup(quiet.__exit__, None, None, None)
        self.g = Game()
        self.g.new_game()
        self.play("skip")
        self.g.state["explorer_location"] = "skerry_landing"
        self.art = self.g.state["zone_artifacts"]["debris_field"]
        self.name = self.g.artifacts_db[self.art]["name"]

    def play(self, *lines):
        for line in lines:
            cmd, args = parser.parse(line)
            self.assertTrue(parser.is_valid_for_phase(cmd, self.g.state["current_phase"]), line)
            self.g.handle_command(cmd, args)

    def carry(self):
        self.g.explorer.add_to_inventory(self.art)
        self.g._move_artifact(self.art, "inventory", "explorer")

    def test_typo_matches_terminal_once_and_survives_reload(self):
        typo = "Frobnicate this"
        message = f"Unknown command: {typo}. Type HELP for commands."
        day = self.g.state["day"]
        with redirect_stdout(io.StringIO()) as direct:
            self.g.handle_command(*parser.parse(typo))
        self.assertIn(message, direct.getvalue())
        with patch("builtins.input", side_effect=["3x " + typo, "quit"]):
            with redirect_stdout(io.StringIO()) as terminal:
                self.g.run()
        self.assertEqual(terminal.getvalue().count(message), 1)
        slot = save._slot_name_for(self.g.state["world_seed_name"])
        resumed = Game()
        resumed.load(slot)
        self.assertEqual(resumed.state["day"], day)
        with redirect_stdout(io.StringIO()) as after:
            resumed.handle_command(*parser.parse(typo))
        self.assertEqual(after.getvalue(), direct.getvalue())

    def test_skip_and_early_quit_preserve_saves(self):
        self.g.state["day"] = 12
        self.play("save")
        for lines in [("skip", "quit"), ("quit",)]:
            self.g = Game()
            self.g.new_game()
            self.play(*lines)
        self.assertEqual(len(save.list_saves()), 3)
        self.assertEqual(save.load_game("tuft")["day"], 12)

    def test_failed_write_keeps_last_save(self):
        self.play("save")
        self.g.state["bad"] = object()
        with self.assertRaises(TypeError):
            self.play("save")
        self.assertEqual(save.load_game("tuft")["day"], 1)
        self.assertEqual(len(list(save.SAVE_DIR.iterdir())), 1)

    def test_no_switch_during_fight(self):
        g = self.g
        g.state["explorer_location"] = "df_cargo_bay"
        g._start_combat("rat_swarm")
        g.explorer.take_stress(2)
        self.play("switch miria")
        self.assertTrue(g.in_combat)
        self.assertEqual(g.combat_target, "rat_swarm")
        self.assertEqual(g.state["current_phase"], "explorer")
        self.assertTrue(any(g.explorer.stress))

    def test_switch_away_from_home(self):
        g = self.g
        g.state["explorer_location"] = "df_entrance"
        g.state["recruited_npcs"] = ["emmy"]
        npc = g.npcs_db["emmy"]
        npc.update(location="df_entrance", following=True)
        self.play("switch miria")
        self.assertEqual(g.agents_db["sevarik"]["location"], "df_entrance")
        self.assertEqual(npc["location"], "df_entrance")
        self.assertTrue(npc["following"])
        self.play("switch sevarik", "seek home", "switch miria")
        self.assertEqual(npc["location"], "skerry_central")

    def test_keep_and_store_count_once(self):
        self.carry()
        self.play("keep " + self.name, "keep " + self.name, "drop all", "save")
        self.g = Game()
        self.g.load("tuft")
        self.play("take " + self.name, "keep " + self.name)
        self.assertIn(self.art, self.g.explorer.inventory)
        self.assertEqual(self.g.state["zones_cleared"], 1)

    def test_field_drops(self):
        self.carry()
        self.play("seek dead ship")
        for what in [self.name, "all"]:
            self.play("drop " + what)
            self.assertNotIn(self.art, self.g.explorer.inventory)
            self.assertFalse(self.g._is_zone_depleted("debris_field"))
            self.play("take " + self.name)
            self.assertIn(self.art, self.g.explorer.inventory)
        self.assertEqual(self.g.state["zones_cleared"], 0)

    def test_noticing_does_not_grant_possession(self):
        self.g.state["artifacts_status"][self.art] = "discovered"
        self.play("keep " + self.name, "feed " + self.name)
        self.assertEqual(self.g.state["zones_cleared"], 0)
        self.assertNotIn(self.art, self.g.explorer.inventory)

    def test_cleared_steps_after_both_choices(self):
        for choice in ("keep", "feed"):
            with self.subTest(choice=choice):
                self.g = Game()
                self.g.new_game()
                self.play("skip", "east", "south", "seek sun", "north", "take feather",
                          "south", "seek home", choice + " feather", "save")
                slot = save._slot_name_for(self.g.state["world_seed_name"])
                self.g = Game()
                self.g.load(slot)
                self.assertEqual(self.g.seed.max_beacons, 1)
                fare = self.g.seed.motes
                for command in ("seek", "down", "seek sun"):
                    self.g._destinations_shown_this_turn = False
                    with redirect_stdout(io.StringIO()) as out:
                        self.play(command)
                    self.assertIn("You need a beacon in your pack.", out.getvalue())
                    self.assertEqual(self.g.current_room().id, "skerry_landing")
                    self.assertEqual(self.g.seed.motes, fare)

    def test_beacon_limits_before_paying_for_a_trip(self):
        self.play("seek sun", "north", "take feather", "south", "seek home", "keep feather")
        self.g.explorer.add_to_inventory("signal_beacon")
        # A small seed in an older world with only one crossing.
        self.g.seed.growth_stage = 0
        self.g.seed.total_motes_fed = 0
        self.g.current_room().exits = {"down": "ws_shore"}
        for reason in ("must grow", "All my beacons are in use"):
            fare = self.g.seed.motes
            for command in ("enter void", "seek sun", "down"):
                with redirect_stdout(io.StringIO()) as out:
                    self.play(command)
                self.assertIn(reason, out.getvalue())
                self.assertEqual(self.g.current_room().id, "skerry_landing")
                self.assertEqual(self.g.seed.motes, fare)
            if self.g.seed.max_beacons == 0:
                self.g.seed.feed(30)
                self.g.state["beacons"] = {"debris_field": "df_entrance"}

        self.g.seed.feed(45)
        fare = self.g.seed.motes
        self.play("enter void", "place beacon", "seek home", "save")
        self.g = Game()
        self.g.load("tuft")
        self.assertEqual(len(self.g.state["beacons"]), self.g.seed.max_beacons)
        with redirect_stdout(io.StringIO()) as out:
            self.play("seek", "down", "seek sun", "place beacon", "reclaim beacon")
        self.assertIn("A beacon shines here.", out.getvalue())
        self.assertIn("There's already a beacon here.", out.getvalue())
        self.assertEqual(self.g.current_room().id, "ws_shore")
        self.assertEqual(self.g.seed.motes, fare - 2)
        self.assertEqual(self.g.explorer.inventory.count("signal_beacon"), 1)
        self.assertEqual(self.g.state["beacons"], {"debris_field": "df_entrance"})

    def test_beacon_round_trip_and_reload(self):
        self.carry()
        self.play("keep " + self.name, "seek dead ship")
        self.assertEqual(self.g.current_room().id, "skerry_landing")
        self.g.seed.feed(160)
        self.g.explorer.add_to_inventory("signal_beacon")
        self.play("seek dead ship", "place beacon", "north")
        self.assertEqual(self.g.current_room().id, "df_entrance")
        self.assertIn("debris_field", self.g.state["beacons"])
        self.play("seek home", "switch miria", "seek debris", "north", "save")
        self.g = Game()
        self.g.load("tuft")
        self.assertEqual(self.g.current_room().id, "df_cargo_bay")
        self.assertFalse(self.g.current_room().enemies)
        self.play("take wire", "seek home")
        self.assertIn("wire", self.g.steward.inventory)
        self.assertEqual(self.g.current_room().zone, "skerry")
        self.play("switch sevarik", "seek dead ship", "reclaim beacon")
        self.assertFalse(self.g.state["beacons"])
        self.assertIn("signal_beacon", self.g.explorer.inventory)

    def test_legacy_clear(self):
        self.carry()
        self.play("keep " + self.name)
        self.g.state.pop("cleared_zones")
        self.g.state["unloaded_zones"] = ["debris_field"]
        self.play("save")
        self.g = Game()
        self.g.load("tuft")
        self.assertIn("df_cargo_bay", self.g.rooms)
        self.play("drop all")
        self.assertEqual(self.g.state["zones_cleared"], 1)

    def test_safe_spawns(self):
        for seed in range(50):
            random.seed(seed)
            state = save.new_game_state()
            for zone in state["zones"].values():
                for room in zone["rooms"]:
                    for npc in room["npcs"]:
                        self.assertFalse(room["enemies"], room["id"])
                        self.assertEqual(state["npcs"][npc]["location"], room["id"])

    def test_full_tutorial_through_first_trip(self):
        self.g = Game()
        steps = ["2", "bond", "Fern", "look", "invoke trash", "scavenge", "scavenge",
                 "east", "north", "check skerry", "switch focus to sevarik",
                 "south", "south", "seek dead ship", "seek home", "quit"]
        with patch("builtins.input", side_effect=steps):
            self.g.start()
        state = save.load_game("fern")
        self.assertTrue(state["tutorial_complete"])
        self.assertEqual(state["explorer_location"], "skerry_landing")
        self.assertEqual(state["day"], 2)

    def test_combat_survives_reload(self):
        self.g.state["explorer_location"] = "df_cargo_bay"
        self.g._start_combat("rat_swarm")
        self.g.explorer.take_stress(2)
        self.play("quit")
        self.g = Game()
        self.g.load("tuft")
        self.play("switch miria")
        self.assertTrue(self.g.in_combat)
        self.assertEqual(self.g.combat_target, "rat_swarm")
        self.assertTrue(any(self.g.explorer.stress))
        self.assertEqual(self.g.state["current_phase"], "explorer")

    def test_temporary_enemy_survives_reload(self):
        self.g.state["explorer_location"] = "vw_greenhouse"
        self.g._lira_attacks(self.g.current_room())
        self.play("quit")
        self.g = Game()
        self.g.load("tuft")
        self.assertEqual(self.g.enemies_db[self.g.combat_target]["name"], "Lira")

    def test_earned_beacon_trip(self):
        # Replay player input from a fresh start. No inventory or skill edits.
        random.seed(0)
        self.g = Game()
        # Choose New Game after the fixture's initial save.
        steps = [
            "2", "skip", "east", "south", "seek dead ship", "recruit varis", "WHEEDLE",
            "WHEEDLE", "WHEEDLE", "APPEAL", "APPEAL", "APPEAL", "SUGGEST", "SUGGEST",
            "SUGGEST", "SUGGEST", "SUGGEST", "DESCRIBE", "WHEEDLE", "WHEEDLE", "WHEEDLE",
            "WHEEDLE", "DESCRIBE", "SUGGEST", "SUGGEST", "SUGGEST", "SUGGEST", "DESCRIBE",
            "WHEEDLE", "DESCRIBE", "WHEEDLE", "WHEEDLE", "WHEEDLE", "WHEEDLE", "DESCRIBE",
            "SUGGEST", "SUGGEST", "SUGGEST", "SUGGEST", "SUGGEST", "APPEAL", "take all",
            "scavenge", "scavenge", "seek home", "seek cold", "take all", "seek home",
            "seek hungry", "take all", "seek home", "drop materials", "switch miria", "south",
            "south", "take all", "north", "west", "invoke trash", "scavenge", "scavenge",
            "scavenge", "rest", "south", "west", "invoke trash", "scavenge", "scavenge",
            "scavenge", "rest", "south", "west", "invoke trash", "scavenge", "scavenge",
            "scavenge", "craft basic tools", "build workshop north of junkyard", "north",
            "invoke right tool", "craft signal beacon", "south", "east", "south",
            "drop signal beacon", "assign varis salvage", "switch sevarik",
            "take signal beacon", "save", "seek dead ship", "north", "attack rat_swarm",
            "north", "attack hound_of_annwn", "attack hound_of_annwn", "accept",
            "attack hound_of_annwn", "take Stabilization Engine", "south", "south",
            "seek home", "keep Stabilization Engine", "seek dead ship", "place beacon",
            "seek home", "switch miria", "seek debris", "north", "take wire", "seek home",
            "save", "quit",
        ]
        with patch("builtins.input", side_effect=steps):
            self.g.start()
        self.g = Game()
        self.g.load("tuft-2")
        self.assertEqual(self.g.state["day"], 9)
        self.assertEqual(self.g.npcs_db["varis"]["assignment"], "salvage")
        self.assertIn("skerry_workshop", self.g.rooms)
        self.assertEqual(self.g.state["beacons"], {"debris_field": "df_entrance"})
        self.assertEqual(self.g.current_room().id, "skerry_landing")
        self.assertIn("wire", self.g.steward.inventory)

    def test_steward_can_afford_return(self):
        self.g.state["beacons"] = {"debris_field": "df_entrance"}
        self.g.seed.motes = 2
        self.play("switch miria", "seek debris")
        self.assertEqual(self.g.current_room().zone, "skerry")
        self.assertEqual(self.g.seed.motes, 2)
        self.g.seed.motes = 3
        self.play("seek debris", "rest")
        self.assertEqual(self.g.current_room().id, "df_entrance")
        self.play("seek home")
        self.assertEqual(self.g.current_room().id, "skerry_landing")
        self.assertTrue(self.g.seed.alive)
        self.assertEqual(self.g.seed.motes, 1)

    def test_failed_craft_uses_room_material(self):
        room = self.g.current_room()
        room.items.extend(["metal_scraps", "metal_scraps", "wire"])
        with patch("commands.building.dice.skill_check", return_value=(0, -2, [0]*4)):
            self.play("craft basic tools")
        self.assertEqual(room.items.count("metal_scraps"), 1)
        self.assertIn("wire", room.items)

    def test_launch_preserves_seed_and_return_fare(self):
        g = self.g
        g.seed.motes = 1
        self.play("seek cold")
        self.assertEqual(g.current_room().id, "skerry_landing")
        self.assertTrue(g.seed.alive)
        g.seed.motes = 3
        g.state["beacons"] = {"debris_field": "df_entrance"}
        self.play("switch miria", "seek debris", "switch sevarik", "seek cold")
        self.assertEqual(g.current_room().id, "skerry_landing")
        self.play("switch miria", "seek home")
        self.assertEqual(g.seed.motes, 1)
        self.assertTrue(g.seed.alive)

    def test_old_world_gets_steps_once(self):
        self.g.state["zones"].pop("white_steps")
        self.g.state["zone_artifacts"].pop("white_steps")
        self.g.artifacts_db.pop("wax_feather")
        del self.g.current_room().exits["down"]
        self.play("save")
        self.g = Game()
        self.g.load("tuft")
        self.play("seek white", "north", "take feather", "south", "seek home",
                  "feed feather", "save")
        self.g = Game()
        self.g.load("tuft")
        self.assertIsNone(self.g.artifacts_db["wax_feather"]["location"])
        self.assertEqual(self.g.state["artifacts_status"]["wax_feather"], "fed")
        self.assertEqual(self.g.state["zones_cleared"], 1)

    def test_heat_hint_applies_once_and_only_on_roll(self):
        self.play("seek steps", "north", "take feather", "south", "seek home",
                  "keep feather", "feed feather", "switch miria", "craft basic tools")
        self.assertNotIn("feather_used_day", self.g.state)
        self.assertEqual(self.g.state["artifacts_status"]["wax_feather"], "kept")
        self.g.current_room().items.extend(["metal_scraps"] * 5 + ["wire"] * 3)
        base = self.g.steward.get_skill("Crafts")
        with patch("commands.building.dice.skill_check", return_value=(2, 0, [0]*4)) as roll:
            self.play("craft basic tools", "save")
            self.g = Game()
            self.g.load("tuft")
            self.play("craft basic tools")
            self.assertEqual([x.args[0] for x in roll.call_args_list], [base + 1, base])

    def test_first_story_from_tutorial(self):
        for seed in range(12):
            with self.subTest(seed=seed), tempfile.TemporaryDirectory() as tmp, patch.object(
                save, "SAVE_DIR", Path(tmp)
            ), redirect_stdout(io.StringIO()) as out:
                random.seed(seed)
                game = Game()
                choice = "feed" if seed % 2 else "keep"
                steps = ["bond", "Fern", "look", "invoke trash", "scavenge", "scavenge",
                         "east", "north", "check seed", "check skerry", "switch explorer",
                         "south", "south", "seek white steps", "north", "map", "look feather",
                         "take feather", "south", "seek home", choice + " feather", "quit"]
                with patch("builtins.input", side_effect=steps):
                    game.start()
                self.g = Game()
                self.g.load("fern")
                self.assertEqual(self.g.state["zones_cleared"], 1)
                self.assertNotIn("wax_feather", self.g.explorer.inventory)
                self.assertNotIn("TAKE FEATHER", out.getvalue())
                self.assertNotIn("KEEP FEATHER", out.getvalue())
                self.assertIn("You smell honey.", out.getvalue())
                self.assertIn("The White Steps", out.getvalue())
                self.play("look")
                self.assertIn("white blooms" if seed % 2 else "feather hangs", out.getvalue())
                self.play("seek cold", "seek home")
                self.assertEqual(self.g.state["day"], 3)
                self.assertTrue(self.g.seed.alive)

    def test_rescue_job_and_second_trip_after_tutorial(self):
        from engine import recruit

        for seed in (5, 11, 16, 20):
            with self.subTest(seed=seed), tempfile.TemporaryDirectory() as tmp, patch.object(
                save, "SAVE_DIR", Path(tmp)
            ):
                random.seed(seed)
                game = Game()

                def commands():
                    yield from ["bond", "Fern", "look", "invoke trash", "scavenge",
                                "scavenge", "east", "north", "check skerry",
                                "switch explorer", "south", "south", "seek dead ship"]
                    npc = game.current_room().npcs[0]
                    yield "recruit " + npc
                    while game.in_recruit:
                        yield recruit.get_available_directions(game.recruit_state)[0]
                    yield from ["take all", "seek home", "switch steward",
                                "assign " + npc + " salvage", "rest", "save",
                                "switch explorer", "seek white steps", "north",
                                "take feather", "south", "seek home", "keep feather", "quit"]

                with patch("builtins.input", side_effect=commands()):
                    game.start()
                state = save.load_game("fern")
                self.assertEqual(state["day"], 4)
                self.assertEqual(len(state["recruited_npcs"]), 1)
                npc = state["recruited_npcs"][0]
                self.assertEqual(state["npcs"][npc]["assignment"], "salvage")
                self.assertEqual(state["artifacts_status"]["wax_feather"], "kept")
                self.assertEqual(state["explorer_location"], "skerry_landing")

    def test_recruit_retry_after_reload_and_dawn(self):
        random.seed(0)
        self.g = Game()
        self.g.new_game()
        self.play("skip", "east", "south", "seek dead ship")
        self.g.explorer.fate_points = 1
        self.play("recruit varis")
        self.assertTrue(self.g.in_recruit)
        self.assertEqual(self.g.explorer.fate_points, 1)
        self.g._handle_recruit_input("quit")
        self.play("save")
        slot = save._slot_name_for(self.g.state["world_seed_name"])
        self.g = Game()
        self.g.load(slot)
        self.play("recruit varis")
        self.assertTrue(self.g.in_recruit)
        self.assertEqual(self.g.explorer.fate_points, 0)
        with redirect_stdout(io.StringIO()) as loss:
            self.g._handle_recruit_input("quit")
        with redirect_stdout(io.StringIO()) as refusal:
            self.play("recruit varis")
        self.assertFalse(self.g.in_recruit)
        self.assertEqual(self.g.explorer.fate_points, 0)
        self.assertEqual(self.g.npcs_db["varis"]["recruit_attempts"], 2)
        self.play("seek home")
        points = self.g.explorer.fate_points
        self.assertGreater(points, 0)
        self.play("seek dead ship", "recruit varis")
        self.assertTrue(self.g.in_recruit)
        self.assertEqual(self.g.explorer.fate_points, points - 1)
        for msg in (loss, refusal):
            self.assertIn("1 fate point", msg.getvalue())
            self.assertIn("dawn", msg.getvalue())
            self.assertNotIn("SEEK HOME", msg.getvalue())

    def test_recruit_clue_is_optional_even_after_reload(self):
        from copy import deepcopy

        random.seed(0)
        self.g = Game()
        self.g.new_game()
        self.play("skip", "east", "south", "seek dead ship")
        with redirect_stdout(io.StringIO()) as entry:
            self.play("recruit varis")
        for word in ("You could", "Move with", "Type HELP", "INVOKE", "variant"):
            self.assertNotIn(word, entry.getvalue())
        self.play("save")
        slot = save._slot_name_for(self.g.state["world_seed_name"])
        self.g = Game()
        self.g.load(slot)
        self.assertTrue(self.g.in_recruit)
        before = deepcopy(self.g.recruit_state)
        points = self.g.explorer.fate_points
        with redirect_stdout(io.StringIO()) as quiet:
            for cmd in ("hinted", "done", "stop", "help"):
                self.g._handle_recruit_input(cmd)
        self.assertIn("HINT", quiet.getvalue())
        self.assertIn("Up", quiet.getvalue())
        self.assertNotIn("Which color", quiet.getvalue())
        with redirect_stdout(io.StringIO()) as clue:
            self.g._handle_recruit_input("  HiNt ")
        self.assertIn("Which color", clue.getvalue())
        self.assertEqual(before, self.g.recruit_state)
        self.assertEqual(points, self.g.explorer.fate_points)
        with redirect_stdout(io.StringIO()) as loss:
            self.g._handle_recruit_input("quit")
        self.assertIn("1 fate point", loss.getvalue())
        for word in ("Watch the low", "Try RECRUIT", "Which color"):
            self.assertNotIn(word, loss.getvalue())

    def test_recruit_board_accepts_direction_words_from_help(self):
        from engine import recruit

        random.seed(0)
        self.g = Game()
        self.g.new_game()
        self.play("skip", "east", "south", "seek dead ship", "recruit varis")
        state = self.g.recruit_state
        for word, tactic in (("up", "WHEEDLE"), ("left", "APPEAL"),
                             ("down", "SUGGEST"), ("right", "DESCRIBE")):
            with self.subTest(word=word):
                with patch.object(recruit, "apply_move", return_value=(False, [])) as move:
                    self.g._handle_recruit_input(word)
                    move.assert_called_once_with(state, tactic)

    def test_end_talk_keeps_earned_win(self):
        from engine import recruit

        for finish in ("done", "quit", "stop"):
            with self.subTest(finish=finish):
                random.seed(0)
                self.g = Game()
                self.g.new_game()
                self.play("skip", "east", "south", "seek dead ship", "recruit varis")
                self.assertTrue(self.g.in_recruit)
                self.g._handle_recruit_input("done")
                self.assertTrue(self.g.in_recruit)
                self.g._handle_recruit_input("help")
                state = self.g.recruit_state
                with redirect_stdout(io.StringIO()) as win:
                    while self.g.in_recruit and state["score"] < state["threshold"]:
                        self.g._handle_recruit_input(recruit.get_available_directions(state)[0])
                self.assertIn("will join", win.getvalue())
                self.assertNotIn("Type DONE", win.getvalue())
                self.assertNotIn("bonus", win.getvalue())
                self.assertTrue(self.g.in_recruit)
                self.g._handle_recruit_input(finish)
                self.assertFalse(self.g.in_recruit)
                self.assertIn("varis", self.g.state["recruited_npcs"])
