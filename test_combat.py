"""The explorer's combat: attack, defend, exploit, invoke, concede, and retreat.

Combat is the other half of the loop — the "go out, fight the wreckage, come back
alive" half — and until now its six commands had almost no coverage at the command
level (only a couple of internal-state checks and a reload round-trip). A bug here
breaks every fight.

Every test drives the real commands through the parser from a fresh, isolated save
(never a player's), with the explorer standing in the dead-ship cargo bay facing the
rat swarm. The dice are patched so each outcome is decided independently of the
implementation's arithmetic, per the test-coverage playbook:

* opposed_roll returns (attacker_total, defender_total, shifts, ...); positive shifts
  mean the attacker won. A big positive shift one-shots the swarm, a small one is
  absorbed, a negative one is a miss.
* the enemy's random compels and invokes are pinned (random pinned to 0.99) so the
  enemy's reply turn is deterministic.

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
from models.character import Character
from engine import parser, save


# opposed_roll(...) -> (atk_total, def_total, shifts, atk_dice, def_dice).
# Positive shifts = the attacker won the exchange.
WIN = (10, 0, 5, [1, 1, 1, 1], [0, 0, 0, 0])     # attacker wins by 5 — a clean hit
HIT = (3, 2, 1, [1, 0, 0, 0], [0, 0, 0, 0])      # attacker wins by 1 — absorbed / glancing
MISS = (0, 5, -3, [-1, -1, 0, 0], [1, 1, 1, 1])  # attacker loses by 3 — a miss

# skill_check(...) -> (total, shifts, dice); used by EXPLOIT's Notice roll.
NOTICE = (3, 2, [1, 1, 0, 0])                    # shifts 2: a plain success

# Pin the enemy's luck so its reply turn (compels at 25%, invokes at 50%) is
# deterministic: 0.99 dodges both branches, so no compel prompt and no enemy invoke.
NO_LUCK = patch("commands.combat.random.random", return_value=0.99)


def handle(g, *lines):
    """Run commands through the parser and return everything they printed."""
    buf = io.StringIO()
    with redirect_stdout(buf):
        for line in lines:
            g.handle_command(*parser.parse(line))
    return buf.getvalue()


class CombatTestBase(unittest.TestCase):
    def setUp(self):
        # Keep the global RNG from leaking between tests / other test files.
        self.addCleanup(random.setstate, random.getstate())
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        slots = patch.object(save, "SAVE_DIR", Path(tmp.name))
        slots.start()
        self.addCleanup(slots.stop)

    def cargo_bay(self, seed=0):
        """Fresh game, explorer at the dead-ship cargo bay with the rat swarm present.

        No recruit needed — the swarm guards the bay regardless.
        """
        random.seed(seed)
        g = Game()
        with redirect_stdout(io.StringIO()):
            g.new_game()
            g.handle_command(*parser.parse("skip"))
            g.state["explorer_location"] = "skerry_landing"
            g.handle_command(*parser.parse("south"))
            g.handle_command(*parser.parse("south"))
            g.handle_command(*parser.parse("seek dead ship"))
            g.handle_command(*parser.parse("north"))
        self.assertEqual(g.current_room().id, "df_cargo_bay")
        self.assertIn("rat_swarm", g.current_room().enemies)
        return g

    def start_combat(self, g, enemy="rat_swarm"):
        with redirect_stdout(io.StringIO()):
            g._start_combat(enemy)


class AttackTests(CombatTestBase):
    """cmd_attack — starting a fight, the opposed roll, and victory."""

    def test_attack_with_no_target_asks_what(self):
        g = self.cargo_bay()
        self.assertIn("Attack what?", handle(g, "attack"))

    def test_attack_names_an_absent_enemy(self):
        g = self.cargo_bay()
        self.assertIn("nothing called 'florble'", handle(g, "attack florble"))

    def test_combat_is_the_explorers_domain(self):
        g = self.cargo_bay()
        g.handle_command(*parser.parse("switch steward"))
        # In steward phase there is nothing to fight on the safe skerry.
        self.assertIn("nothing to fight here", handle(g, "attack rat_swarm"))

    def test_a_clean_hit_takes_the_enemy_down(self):
        g = self.cargo_bay()
        fp = g.explorer.fate_points
        with patch("engine.dice.opposed_roll", return_value=WIN):
            out = handle(g, "attack rat_swarm")
        self.assertIn("Rat Swarm is defeated", out)
        self.assertFalse(g.in_combat)
        self.assertEqual(g.explorer.fate_points, fp + 1)          # +1 for victory
        self.assertNotIn("rat_swarm", g.current_room().enemies)   # looted and gone

    def test_a_small_hit_is_absorbed_and_combat_continues(self):
        g = self.cargo_bay()
        with patch("engine.dice.opposed_roll", return_value=HIT), NO_LUCK:
            out = handle(g, "attack rat_swarm")
        self.assertIn("absorbs the hit", out)
        self.assertTrue(g.in_combat)
        self.assertTrue(any(g.enemies_db["rat_swarm"]["stress"]))  # a stress box filled

    def test_a_miss_leaves_the_enemy_standing(self):
        g = self.cargo_bay()
        with patch("engine.dice.opposed_roll", return_value=MISS), NO_LUCK:
            out = handle(g, "attack rat_swarm")
        self.assertIn("You miss", out)
        self.assertTrue(g.in_combat)


class DefendTests(CombatTestBase):
    """cmd_defend — bracing for the enemy's reply."""

    def test_defend_requires_combat(self):
        g = self.cargo_bay()
        self.assertIn("not in combat", handle(g, "defend"))

    def test_defend_braces_then_the_enemy_strikes(self):
        g = self.cargo_bay()
        self.start_combat(g)
        with patch("engine.dice.opposed_roll", return_value=HIT), NO_LUCK:
            out = handle(g, "defend")
        self.assertIn("brace yourself", out)
        self.assertIn("+2 defense", out)
        self.assertTrue(g.in_combat)
        self.assertTrue(any(g.explorer.stress))  # the reply landed and stress was taken


class ExploitTests(CombatTestBase):
    """cmd_exploit — creating an advantage on an aspect."""

    def test_exploit_with_no_target_lists_what_to_exploit(self):
        g = self.cargo_bay()
        self.start_combat(g)
        self.assertIn("Exploit what", handle(g, "exploit"))

    def test_exploit_outside_combat_is_refused(self):
        g = self.cargo_bay()
        self.assertIn("only exploit aspects during combat", handle(g, "exploit anything"))

    def test_a_successful_exploit_grants_an_advantage(self):
        g = self.cargo_bay()
        self.start_combat(g)
        with (
            patch("engine.dice.skill_check", return_value=NOTICE),
            patch("engine.dice.opposed_roll", return_value=HIT),
            NO_LUCK,
        ):
            out = handle(g, "exploit Each One Fragile Alone")
        self.assertIn("advantage", out)
        self.assertEqual(g.exploit_advantages.get("Each One Fragile Alone"), 1)


class ConcedeTests(CombatTestBase):
    """cmd_concede — surrendering on your own terms."""

    def test_concede_requires_combat(self):
        g = self.cargo_bay()
        self.assertIn("not in combat", handle(g, "concede"))

    def test_conceding_awards_a_fate_point_and_ends_the_fight(self):
        g = self.cargo_bay()
        self.start_combat(g)
        fp = g.explorer.fate_points
        out = handle(g, "concede")
        self.assertIn("Fate Point", out)
        self.assertFalse(g.in_combat)
        self.assertEqual(g.explorer.fate_points, fp + 1)


class RetreatTests(CombatTestBase):
    """cmd_retreat — pulling out of the void."""

    def test_retreat_brings_the_explorer_home(self):
        g = self.cargo_bay()
        handle(g, "retreat")
        self.assertEqual(g.state["explorer_location"], "skerry_landing")


class InvokeTests(CombatTestBase):
    """cmd_invoke — the aspect menu, and spending a fate point on an effect."""

    def test_invoke_menu_in_combat_lists_effects(self):
        g = self.cargo_bay()
        self.start_combat(g)
        out = handle(g, "invoke")
        self.assertIn("Invoke an Aspect", out)
        self.assertIn("ATTACK", out)
        self.assertIn("DEFEND", out)
        self.assertIn("SETUP", out)

    def test_invoke_menu_outside_combat_lists_aspects(self):
        g = self.cargo_bay()
        self.assertIn("Invoke an Aspect", handle(g, "invoke"))

    def test_invoke_attack_costs_a_fate_point_and_empowers_the_strike(self):
        g = self.cargo_bay()
        self.start_combat(g)
        fp = g.explorer.fate_points
        with patch("engine.dice.opposed_roll", return_value=HIT), NO_LUCK:
            out = handle(g, "invoke Each One Fragile Alone ATTACK")
        self.assertIn("invoke", out)
        self.assertIn("Empowered strike", out)
        self.assertEqual(g.explorer.fate_points, fp - 1)      # 1 FP spent, no victory
        self.assertTrue(g.in_combat)
        self.assertTrue(any(g.enemies_db["rat_swarm"]["stress"]))

    def test_invoke_setup_grants_an_exploit_advantage(self):
        g = self.cargo_bay()
        self.start_combat(g)
        fp = g.explorer.fate_points
        with patch("engine.dice.opposed_roll", return_value=HIT), NO_LUCK:
            out = handle(g, "invoke Each One Fragile Alone SETUP")
        self.assertIn("invoke", out)
        self.assertEqual(len(g.exploit_advantages), 1)        # a free +2 gained
        self.assertEqual(g.explorer.fate_points, fp - 1)

    def test_invoke_defend_braces_for_the_reply(self):
        g = self.cargo_bay()
        self.start_combat(g)
        fp = g.explorer.fate_points
        with patch("engine.dice.opposed_roll", return_value=HIT), NO_LUCK:
            out = handle(g, "invoke Each One Fragile Alone DEFEND")
        self.assertIn("invoke", out)
        self.assertIn("brace yourself", out)
        self.assertEqual(g.explorer.fate_points, fp - 1)
        self.assertTrue(g.in_combat)

    def test_invoke_names_an_unknown_aspect(self):
        g = self.cargo_bay()
        self.start_combat(g)
        self.assertIn("No matching aspect found for 'florble'", handle(g, "invoke florble"))

    def test_invoke_without_fate_points_is_refused(self):
        g = self.cargo_bay()
        self.start_combat(g)
        g.explorer.fate_points = 0
        self.assertIn("No fate points to spend", handle(g, "invoke Each One Fragile Alone"))

    def test_invoke_rejects_an_aspect_used_this_scene(self):
        g = self.cargo_bay()
        self.start_combat(g)
        with patch("engine.dice.opposed_roll", return_value=HIT), NO_LUCK:
            handle(g, "invoke Each One Fragile Alone")          # spends the aspect
            out = handle(g, "invoke Each One Fragile Alone")    # refused the second time
        self.assertIn("already invoked", out)


class DamageOverflowTests(unittest.TestCase):
    """A single hit bigger than every stress box spends the largest free box.

    Regression for issue #79. On the default 3-box track (box 0 = 1, box 1 = 2,
    box 2 = 3), a 4-shift hit fits no box, so FATE Core spends the largest box (3)
    and passes the 1-shift remainder to a consequence — a mild wound. An earlier
    version of ``take_stress`` spent the *smallest* box, wasting two boxes of
    capacity and forcing a harsher (moderate) consequence. The character is built
    directly, as the issue reproduces, so the expected values come from the FATE
    rules rather than the old arithmetic.
    """

    def character(self):
        return Character({
            "name": "Tuft",
            "aspects": {"high_concept": "Freediver", "trouble": "Too Curious", "other": []},
            "skills": {},
            "stress": [False, False, False],
            "consequences": {"mild": [], "moderate": [], "severe": []},
            "fate_points": 0,
            "refresh": 0,
            "inventory": [],
            "worn": {},
        })

    def test_a_hit_over_every_box_spends_the_largest_box(self):
        c = self.character()
        remaining = c.take_stress(4)
        self.assertEqual(remaining, 1)                   # 4 - 3, the biggest box
        self.assertEqual(c.stress, [False, False, True])  # only box 2 checked

    def test_a_hit_over_every_box_takes_the_mildest_consequence(self):
        c = self.character()
        taken_out, severity = c.apply_damage(4)
        self.assertFalse(taken_out)
        self.assertEqual(severity, "mild")               # 1 shift past box 3 → mild
        self.assertEqual(c.stress, [False, False, True])
        self.assertEqual(len(c.consequences["mild"]), 1)
        self.assertEqual(len(c.consequences["moderate"]), 0)

    def test_overflow_still_takes_the_largest_free_box_when_some_are_spent(self):
        c = self.character()
        c.stress[0] = True                               # box 0 already used
        remaining = c.take_stress(4)
        self.assertEqual(remaining, 1)
        self.assertEqual(c.stress, [True, False, True])  # spends box 2, not box 1

    def test_a_hit_past_every_box_and_a_severe_consequence_takes_out(self):
        c = self.character()
        # 3 (largest box) + 6 (severe) = 9 absorbed, still 1 short → taken out
        taken_out, severity = c.apply_damage(10)
        self.assertTrue(taken_out)
        self.assertEqual(severity, "severe")
        self.assertEqual(c.stress, [False, False, True])


if __name__ == "__main__":
    unittest.main()