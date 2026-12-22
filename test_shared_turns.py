"""Play through the terminal with throwaway worlds."""
import io
import random
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from engine import parser, save
from main import Game


class SharedTurnTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(random.setstate, random.getstate())
        random.seed(17)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        slots = patch.object(save, "SAVE_DIR", Path(folder.name))
        slots.start()
        self.addCleanup(slots.stop)

    def terminal(self, *lines, slot=None):
        game = Game()
        with redirect_stdout(io.StringIO()) as out:
            if slot:
                game.load(slot)
            else:
                game.new_game()
            with patch("builtins.input", side_effect=[*lines, "quit"]):
                game.run()
        return game, out.getvalue()

    def test_aspects_shows_the_same_skills_and_cost_as_invoke(self):
        for role, aspect in (("explorer", "leader"), ("steward", "healer")):
            with self.subTest(role=role):
                setup = ["skip"] if role == "explorer" else ["skip", "switch steward"]
                game, _ = self.terminal(*setup)
                points = game.current_character().fate_points
                with redirect_stdout(io.StringIO()) as menu:
                    game.handle_command("aspects", [])
                with redirect_stdout(io.StringIO()) as invoke:
                    game.handle_command("invoke", [])
                self.assertEqual(menu.getvalue(), invoke.getvalue())
                self.assertIn("Other skills get +1", menu.getvalue())
                self.assertEqual(game.current_character().fate_points, points)
                with redirect_stdout(io.StringIO()):
                    game.handle_command("invoke", [aspect])
                with redirect_stdout(io.StringIO()) as pending:
                    game.handle_command("aspects", [])
                self.assertIn("boost from", pending.getvalue())
                self.assertEqual(game.current_character().fate_points, points - 1)

    def test_solo_boost_without_a_skill_list(self):
        game, log = self.terminal("skip", "invoke", "invoke trash", "invoke",
                                  "scavenge", "scavenge")
        self.assertIn("+2 for any skill", log)
        self.assertEqual(log.count("Investigate+2"), 1)
        self.assertEqual(game.explorer.fate_points, 2)
        self.assertEqual(game.pending_invoke_bonus, 0)

    def test_shared_boost_is_paid_once_and_keeps_its_skill(self):
        game, log = self.terminal("skip", "players 2", "invoke leader", "pass",
                                  "invoke warrior", "invoke")
        self.assertEqual(game.explorer.fate_points, 2)
        self.assertEqual(game.pending_invoke_aspect, "Reluctant Leader")
        self.assertIn("Rapport", game.pending_invoke_affinity)
        self.assertIn("+1", log)
        game, log = self.terminal("east", "south", "seek dead ship", slot="tuft")
        npc = game.current_room().npcs[0]
        with redirect_stdout(io.StringIO()) as out:
            game.handle_command("recruit", [npc])
        self.assertIn("Rapport+2", out.getvalue())
        self.assertEqual(game.pending_invoke_bonus, 0)

    def test_paid_roll_stays_with_its_role_until_used(self):
        for size in range(1, 5):
            for role, aspect, other in (("explorer", "leader", "steward"),
                                        ("steward", "healer", "explorer")):
                with self.subTest(size=size, role=role):
                    setup = ["skip"]
                    if size > 1:
                        setup.append(f"players {size}")
                    if role == "steward":
                        setup.append("switch steward")
                    setup.append(f"invoke {aspect}")
                    if size > 1:
                        setup.append(f"pass {size}")
                    game, log = self.terminal(*setup, f"switch {other}")
                    self.assertEqual(game.state["current_phase"], role)
                    self.assertIn("before you switch", log)
                    if size > 1:
                        self.assertEqual(game.state["shared_turns"]["active"], size)
                        self.assertIn(game.pending_invoke_aspect, log.rsplit(f"Player {size} of", 1)[-1])
                    points = game.current_character().fate_points
                    slot = save._slot_name_for(game.state["world_seed_name"])
                    boost = game.pending_invoke_aspect
                    game, log = self.terminal(f"switch {other}", "scavenge",
                                              f"switch {other}", "scavenge", slot=slot)
                    self.assertIn(f"boost from {boost}", log)
                    self.assertIn("before you switch", log)
                    self.assertEqual(log.count("Investigate+1"), 1)
                    self.assertEqual(game.state["current_phase"], other)
                    self.assertEqual(getattr(game, role).fate_points, points)
                    self.assertEqual(game.pending_invoke_bonus, 0)

    def test_one_role_through_handoffs_and_smaller_restart(self):
        for size in (2, 3, 4):
            for role in ("explorer", "steward"):
                with self.subTest(size=size, role=role):
                    lines = ["skip", f"players {size}"]
                    if role == "steward":
                        lines.append("switch steward")
                    for seat in range(size):
                        lines.extend(["east" if seat % 2 == 0 else "west", "pass"])
                    game, _ = self.terminal(*lines)
                    slot = save._slot_name_for(game.state["world_seed_name"])
                    move = "west" if size % 2 else "east"
                    resumed, log = self.terminal("players 1", "look", move, slot=slot)
                    self.assertIn(game.current_room().name, log)
                    self.assertNotEqual(game.current_room().id, resumed.current_room().id)
                    self.assertNotIn("shared_turns", resumed.state)
                    self.assertEqual(resumed.state["current_phase"], role)
                    self.assertEqual(resumed.state["day"], 1)
                    self.assertEqual(resumed.seed.motes, game.seed.motes)

    def test_each_group_stays_switches_and_resumes(self):
        for size in (2, 3, 4):
            with self.subTest(size=size):
                lines = ["skip", f"players {size}"]
                for role in ("explorer", "steward"):
                    if role == "steward":
                        lines.append("switch steward")
                    lines.extend(["pass"] * size)
                for seat in range(1, size + 1):
                    lines.extend([f"pass {seat}", "switch explorer", "switch steward"])
                game, log = self.terminal(*lines, "rest", "players")
                for seat in range(1, size + 1):
                    for role in ("explorer", "steward"):
                        self.assertIn(f"Player {seat} of {size} · {role}", log)
                self.assertEqual(game.state["day"], 2)
                self.assertEqual(game.state["shared_turns"], {"active": size, "count": size})
                slot = save._slot_name_for(game.state["world_seed_name"])
                resumed, log = self.terminal("3x pass", slot=slot)
                self.assertIn(f"Player {size} of {size} · steward · {game.current_room().name}", log)
                self.assertEqual(resumed.state["shared_turns"]["active"], 1)
                self.assertEqual(resumed.state["day"], 2)
                self.assertEqual(resumed.seed.motes, game.seed.motes)
                self.assertEqual(resumed.state["current_phase"], "steward")
                self.assertEqual(resumed.current_room().id, game.current_room().id)

    def test_old_solo_save_can_add_and_drop_seats(self):
        game, _ = self.terminal("skip")
        self.assertNotIn("shared_turns", game.state)
        slot = save._slot_name_for(game.state["world_seed_name"])
        game, _ = self.terminal("players 4", "pass 4", "players 2", slot=slot)
        self.assertEqual(game.state["shared_turns"], {"count": 2, "active": 1})
        game, _ = self.terminal("players 1", slot=slot)
        self.assertNotIn("shared_turns", game.state)
        game, log = self.terminal("pass", slot=slot)
        self.assertIn("You play alone", log)

    def test_bad_input_and_risky_turns_keep_the_seat(self):
        game, _ = self.terminal("skip", "players 3", "pass 2", "pass 4",
                                "players 5", "pass 1 3", "pass 12", "players 0")
        with redirect_stdout(io.StringIO()):
            for flag in ("in_combat", "in_recruit", "in_compel", "in_social_encounter",
                         "_overflow_confirmed"):
                setattr(game, flag, True)
                for line in ("pass", "players 1"):
                    game.handle_command(*parser.parse(line))
                    self.assertEqual(game.state["shared_turns"], {"count": 3, "active": 2})
                setattr(game, flag, False)

    def test_pass_does_not_repeat_an_item_or_a_cost(self):
        game, _ = self.terminal("skip", "players 2")
        with redirect_stdout(io.StringIO()):
            game.state["explorer_location"] = "skerry_landing"
            before = game.seed.motes
            for line in ("seek white steps", "north", "take feather", "pass", "take feather"):
                game.handle_command(*parser.parse(line))
        self.assertEqual(game.state["shared_turns"]["active"], 2)
        self.assertEqual(game.seed.motes, before - 1)
        self.assertEqual(game.explorer.inventory.count("wax_feather"), 1)

    def test_return_preserves_shared_work_and_solo_dawn(self):
        for size in (1, 2, 3, 4):
            with self.subTest(size=size):
                handoff = ("pass",) if size > 1 else ()
                game, _ = self.terminal(
                    "skip", f"players {size}", "switch steward",
                    "dig a garden north of junkyard", "north", "plant vine",
                    *handoff, "switch explorer", "east", "south", "seek sun",
                    "seek home", "save")
                slot = save._slot_name_for(game.state["world_seed_name"])
                resumed, _ = self.terminal(*handoff, "switch steward", slot=slot)
                self.assertEqual(resumed.state["day"], 2)
                self.assertEqual(resumed.skerry.get_plot(1)["plant"]["growth"], 1)
                expected = "skerry_garden" if size > 1 else "skerry_shelter"
                self.assertEqual(resumed.current_room().id, expected)
