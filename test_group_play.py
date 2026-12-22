"""Group play for one to four people: role composition, contention, and swap safety.

Issue #16 asks the alpha to let one to four people share a world and switch roles,
and to test all-steward / all-explorer / mixed groups, acting on the same item,
switching during a risky action, and preserving progress across swaps and a fresh
session.

test_shared_turns.py already covers handoffs, a paid invoke boost surviving a swap,
seat-keeping on bad input, old solo saves gaining or losing seats, and a return that
keeps shared and solo dawn work. These tests add the pieces still uncovered:

* an all-steward group and an all-explorer group each doing their own role's work as
  the seats rotate (role composition),
* two seats unable to recruit the same person or build on the same plot - acting on
  the same entity never grants it twice (contention),
* a switch and a pass both refused during a fight while the active seat and phase are
  kept (switching during a risky action),
* a two-seat rescue loop - recruit, job, rest, save, reload - leaving exactly one
  recruit and one job (progress preserved across a swap and a fresh session).

Every test drives the real commands through the parser from a fresh, isolated save
(never a player's), with a fixed seed so the recruit talk and the world come out the
same. No production code changes.
"""
import io
import random
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from main import Game
from engine import parser, save, recruit


def handle(g, *lines):
    """Run commands through the parser and return everything they printed."""
    buf = io.StringIO()
    with redirect_stdout(buf):
        for line in lines:
            g.handle_command(*parser.parse(line))
    return buf.getvalue()


def recruit_here(g):
    """Play the recruit talk with the first person in the room until it ends."""
    npc = g.current_room().npcs[0]
    with redirect_stdout(io.StringIO()):
        g.handle_command(*parser.parse("recruit " + g.npcs_db[npc]["name"]))
        guard = 0
        while g.in_recruit and guard < 1000:
            guard += 1
            dirs = recruit.get_available_directions(g.recruit_state)
            g._handle_recruit_input(dirs[0] if dirs else "quit")
    return npc


class GroupPlayBase(unittest.TestCase):
    def setUp(self):
        # Keep the global RNG from leaking between tests and other test files.
        self.addCleanup(random.setstate, random.getstate())
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # Isolated saves: point the save system at a throwaway folder.
        slots = patch.object(save, "SAVE_DIR", Path(tmp.name))
        slots.start()
        self.addCleanup(slots.stop)

    def fresh(self, seed=0):
        random.seed(seed)
        g = Game()
        with redirect_stdout(io.StringIO()):
            g.new_game()
            g.handle_command("skip", [])
        g.state["explorer_location"] = "skerry_landing"
        return g

    def give(self, char, *items):
        for item in items:
            char.add_to_inventory(item)

    def rescue(self, g):
        """Explorer recruits someone at the dead-ship entrance and brings them home."""
        handle(g, "south", "south", "seek dead ship")
        npc = recruit_here(g)
        handle(g, "seek home")
        return npc


class RoleCompositionTests(GroupPlayBase):
    """Every seat can play either side; a whole group can stay on one role."""

    def test_all_steward_group_each_seat_does_steward_work(self):
        g = self.fresh(0)
        npc = self.rescue(g)
        handle(g, "switch steward")
        handle(g, "players 3")
        self.assertEqual(g.state["current_phase"], "steward")
        self.assertEqual(g.state["shared_turns"], {"count": 3, "active": 1})

        # Seat 1 puts the rescuee to work; seats 2 and 3 also act as the steward.
        handle(g, "assign " + npc + " salvage")
        self.assertEqual(g.npcs_db[npc]["assignment"], "salvage")
        handle(g, "pass")
        self.assertEqual(g.state["shared_turns"]["active"], 2)
        self.assertIn("Rope", handle(g, "recipes"))
        handle(g, "pass")
        self.assertEqual(g.state["shared_turns"]["active"], 3)
        self.assertIn("Rope", handle(g, "recipes"))

        # A full round returns to seat 1 with the phase and the job intact.
        handle(g, "pass")
        self.assertEqual(g.state["shared_turns"]["active"], 1)
        self.assertEqual(g.state["current_phase"], "steward")
        self.assertEqual(g.npcs_db[npc]["assignment"], "salvage")

    def test_all_explorer_group_seats_rotate_and_keep_phase(self):
        g = self.fresh(0)
        handle(g, "players 3")
        self.assertEqual(g.state["current_phase"], "explorer")
        self.assertEqual(g.state["shared_turns"], {"count": 3, "active": 1})

        # Seat 1 crosses to the debris field, then the seats take a full round.
        handle(g, "seek dead ship")
        self.assertEqual(g.state["explorer_location"], "df_entrance")
        for expected in (2, 3, 1):
            handle(g, "pass")
            self.assertEqual(g.state["shared_turns"]["active"], expected)

        # The group is still on the explorer side after a whole rotation.
        self.assertEqual(g.state["current_phase"], "explorer")
        self.assertEqual(g.state["explorer_location"], "df_entrance")


class ContentionTests(GroupPlayBase):
    """Two seats acting on the same entity never get it twice."""

    def test_two_seats_cannot_recruit_the_same_person(self):
        g = self.fresh(0)
        handle(g, "south", "south", "seek dead ship")
        npc = g.current_room().npcs[0]
        name = g.npcs_db[npc]["name"]
        handle(g, "players 2")

        recruit_here(g)  # seat 1 wins the recruit
        self.assertEqual(len(g.state["recruited_npcs"]), 1)

        handle(g, "pass")  # seat 2
        self.assertEqual(g.state["shared_turns"]["active"], 2)
        handle(g, "recruit " + name)
        # The rescuee is already part of the crew, not still standing here to grab.
        self.assertEqual(len(g.state["recruited_npcs"]), 1)
        self.assertIn(npc, g.state["recruited_npcs"])

    def test_two_seats_cannot_build_on_the_same_plot(self):
        g = self.fresh(0)
        npc = self.rescue(g)
        handle(g, "switch steward")
        handle(g, "players 2")
        self.give(g.steward, "metal_scraps", "metal_scraps", "metal_scraps", "basic_tools")

        out1 = handle(g, "build workshop north of shelter")
        self.assertIn("Workshop", out1)

        handle(g, "pass")  # seat 2
        self.assertEqual(g.state["shared_turns"]["active"], 2)
        self.give(g.steward, "torn_fabric", "torn_fabric", "rope")
        out2 = handle(g, "build apothecary north of shelter")
        # The shelter's north exit is taken; the second seat is refused, not doubled up.
        self.assertIn("already has an exit", out2)
        self.assertEqual(g.state["shared_turns"]["active"], 2)


class SwapSafetyTests(GroupPlayBase):
    """A risky action (a fight) holds the seat and refuses a role switch."""

    def test_switch_and_pass_refused_during_combat_keep_the_seat(self):
        g = self.fresh(0)
        handle(g, "south", "south", "seek dead ship", "north")
        self.assertEqual(g.current_room().id, "df_cargo_bay")
        handle(g, "players 2")
        with redirect_stdout(io.StringIO()):
            g._start_combat("rat_swarm")
        self.assertTrue(g.in_combat)

        seat_before = g.state["shared_turns"]["active"]
        # Both a role switch and a handoff are refused while the fight is live.
        self.assertIn("fight", handle(g, "switch steward"))
        self.assertIn("fight", handle(g, "pass"))
        # The active seat, the phase and the fight itself are all preserved.
        self.assertEqual(g.state["shared_turns"]["active"], seat_before)
        self.assertEqual(g.state["current_phase"], "explorer")
        self.assertTrue(g.in_combat)

        # The active seat can still finish the fight normally afterwards.
        with patch("engine.dice.opposed_roll", return_value=(10, 0, 5, [1, 1, 1, 1], [0, 0, 0, 0])):
            out = handle(g, "attack rat_swarm")
        self.assertIn("defeated", out)
        self.assertFalse(g.in_combat)


class GroupLoopTests(GroupPlayBase):
    """A two-seat rescue - recruit, job, rest, save, reload - stays consistent."""

    def test_two_seat_rescue_loop_persists_one_recruit_and_one_job(self):
        g = self.fresh(0)
        handle(g, "players 2")

        npc = self.rescue(g)  # seat 1 explores, recruits, and brings the rescuee home
        self.assertIn(npc, g.state["recruited_npcs"])

        handle(g, "pass")             # seat 2
        handle(g, "switch steward")   # takes the home side
        handle(g, "assign " + npc + " salvage")
        self.assertEqual(g.npcs_db[npc]["assignment"], "salvage")

        day_before = g.state["day"]
        handle(g, "rest")
        self.assertGreater(g.state["day"], day_before)

        handle(g, "save", "quit")
        slot = save._slot_name_for(g.state["world_seed_name"])

        g2 = Game()
        with redirect_stdout(io.StringIO()):
            g2.load(slot)
        # Exactly one rescuee, one job, a living seed, and the seat count survives.
        self.assertEqual(g2.state.get("recruited_npcs"), [npc])
        self.assertEqual(g2.npcs_db[npc]["assignment"], "salvage")
        self.assertGreaterEqual(g2.state["day"], g.state["day"])
        self.assertTrue(g2.seed.alive)
        self.assertEqual(g2.state["shared_turns"], {"count": 2, "active": 2})


if __name__ == "__main__":
    unittest.main()