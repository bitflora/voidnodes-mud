"""Regression tests for the first-trip rescue loop across different starts.

These exercise the loop issue #3 asks for, with real commands, isolated
temporary saves (never a player's save), and fixed random seeds so the recruit
talk and the world come out the same every run:

* the entrance you reach from SEEK DEAD SHIP is empty of enemies,
* a recruit talk that falls short does not bring the NPC home and leaves the
  explorer free to leave,
* a full rescue: recruit, bring them home, assign a job, rest, save, quit,
  resume in a fresh session, make a second trip out to the White Steps and
  back, and verify the job, the travel cost, the day, the seed's health and
  the feather choice.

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
from engine import parser, save, recruit


class RescueLoopTests(unittest.TestCase):
    def setUp(self):
        # Deterministic across runs and machines; restore the caller's state.
        self.addCleanup(random.setstate, random.getstate())
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # Isolated saves: point the save system at a throwaway folder.
        slots = patch.object(save, "SAVE_DIR", Path(tmp.name))
        slots.start()
        self.addCleanup(slots.stop)

    # ── helpers ────────────────────────────────────────────────

    def start(self, seed):
        """A fresh game with the tutorial skipped, explorer at the landing pad."""
        random.seed(seed)
        g = Game()
        with redirect_stdout(io.StringIO()):
            g.new_game()
            g.handle_command("skip", [])
        g.state["explorer_location"] = "skerry_landing"
        return g

    def play(self, g, *lines):
        for line in lines:
            cmd, args = parser.parse(line)
            self.assertTrue(parser.is_valid_for_phase(cmd, g.state["current_phase"]), line)
            with redirect_stdout(io.StringIO()):
                g.handle_command(cmd, args)

    def dead_ship(self, g):
        """Walk to the debris-field entrance and meet whoever is there."""
        self.play(g, "south", "south", "seek dead ship")
        return g.current_room()

    def recruit(self, g):
        """Play the recruit talk with the first person here until it ends.

        Returns (npc_id, joined, transcript). Plays each available tactic once;
        a talk ends when the score reaches the goal or the tactics run out.
        """
        npc = g.current_room().npcs[0]
        buf = io.StringIO()
        with redirect_stdout(buf):
            g.handle_command(*parser.parse("recruit " + g.npcs_db[npc]["name"]))
            guard = 0
            while g.in_recruit and guard < 1000:
                guard += 1
                dirs = recruit.get_available_directions(g.recruit_state)
                # No tactic left, or one more step: either way push to a clean end.
                g._handle_recruit_input(dirs[0] if dirs else "quit")
        return npc, bool(g.state.get("recruited_npcs")), buf.getvalue()

    # ── tests ────────────────────────────────────────────────

    def test_entrance_to_debris_field_has_no_enemies(self):
        """SEEK DEAD SHIP lands you at an empty entrance, not an ambush."""
        for seed in (0, 1, 3, 5, 8, 11, 16, 21):
            with self.subTest(seed=seed):
                g = self.start(seed)
                room = self.dead_ship(g)
                self.assertEqual(room.id, "df_entrance")
                # Empty entrance: nothing aggressive waits where you arrive.
                self.assertEqual(room.enemies, [])
                # A visible way forward exists.
                self.assertTrue(room.exits, "the entrance should have exits")
                # LOOK shows the room and its exits without opening a fight.
                with redirect_stdout(io.StringIO()) as look:
                    g.handle_command(*parser.parse("look"))
                self.assertIn(room.name, look.getvalue())
                self.assertFalse(g.in_combat)
                self.assertNotIn("combat", look.getvalue().lower())

    def test_failed_recruit_talk_does_not_join_and_explorer_can_leave(self):
        """A talk that falls short leaves the NPC behind; the explorer is free."""
        g = self.start(21)
        self.dead_ship(g)
        npc, joined, transcript = self.recruit(g)

        self.assertFalse(joined, f"{npc} should not join on a failed talk")
        self.assertNotIn(npc, g.state.get("recruited_npcs", []))
        # A retry is on offer rather than a silent dead end.
        self.assertGreaterEqual(g.npcs_db[npc].get("recruit_attempts", 0), 1)
        self.assertIn("RECRUIT", transcript.upper())

        # The explorer is not trapped at the wreck — SEEK HOME gets them out.
        self.play(g, "seek home")
        self.assertEqual(g.state["explorer_location"], "skerry_landing")

    def test_successful_rescue_then_second_trip_to_white_steps_and_back(self):
        """Recruit, job, rest, save, resume, second trip out and back — verified."""
        g = self.start(0)
        self.dead_ship(g)
        npc, joined, _ = self.recruit(g)
        self.assertTrue(joined, "this start should yield a successful rescue")
        self.assertIn(npc, g.state["recruited_npcs"])

        # Bring the recruit home to the skerry.
        self.play(g, "seek home")
        self.assertEqual(g.state["explorer_location"], "skerry_landing")

        # The steward assigns the job, then a day passes with REST.
        self.play(g, "switch steward")
        self.play(g, "assign " + npc + " salvage")
        self.assertEqual(g.npcs_db[npc]["assignment"], "salvage")
        day_before_rest = g.state["day"]
        self.play(g, "rest")
        self.assertGreater(g.state["day"], day_before_rest)

        # Save and quit; the world must come back in a fresh session.
        self.play(g, "save", "quit")
        slot = save._slot_name_for(g.state["world_seed_name"])

        g2 = Game()
        with redirect_stdout(io.StringIO()):
            g2.load(slot)
        self.assertEqual(g2.npcs_db[npc]["assignment"], "salvage")
        self.assertIn(npc, g2.state["recruited_npcs"])

        # Only the explorer crosses the void, so hand focus back first.
        self.play(g2, "switch explorer")
        self.assertEqual(g2.state["current_phase"], "explorer")

        # Second trip out to the White Steps costs exactly one mote.
        motes_before = g2.seed.motes
        self.assertGreater(motes_before, 0)
        self.play(g2, "seek white steps")
        self.assertEqual(g2.state["explorer_location"], "ws_shore")
        self.assertEqual(g2.seed.motes, motes_before - 1)

        # Take the feather, then carry it home before deciding what it means.
        self.play(g2, "north", "take feather")
        self.assertIn("wax_feather", g2.explorer.inventory)
        self.play(g2, "south", "seek home")
        self.assertEqual(g2.state["explorer_location"], "skerry_landing")
        # Returning home is free.
        self.assertEqual(g2.seed.motes, motes_before - 1)

        # The choice: keep the feather, which clears the White Steps.
        self.play(g2, "keep feather")
        self.assertEqual(g2.state["artifacts_status"]["wax_feather"], "kept")
        self.assertEqual(g2.state["zones_cleared"], 1)

        # Seed health: still alive and fed after two trips.
        self.assertTrue(g2.seed.alive)
        self.assertGreater(g2.seed.motes, 0)

        # A day has passed for each leg of the journey home.
        self.assertEqual(g2.state["day"], 4)


if __name__ == "__main__":
    unittest.main()