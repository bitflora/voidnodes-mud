"""Tests for HELP output and parser/error handling in both roles (issue #7).

Focus is engine/display.py (display_help) and engine/parser.py (how a typo, an
unknown item, a blocked switch and a missing target are reported). Examples are
kept short and role-based, using RECRUIT (explorer) and ASSIGN (steward). The
tutorial flow and the recruit conversation puzzle are left to their own tasks.

No production code changes.
"""
import io
import random
import re
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from main import Game
from engine import parser, save, display

_ANSI = re.compile(r"\x1b\[[0-9;]*m")


class HelpTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(random.setstate, random.getstate())
        random.seed(5)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # Never touch a player's save.
        slots = patch.object(save, "SAVE_DIR", Path(tmp.name))
        slots.start()
        self.addCleanup(slots.stop)
        quiet = io.StringIO()
        with redirect_stdout(quiet):
            self.g = Game()
            self.g.new_game()
            self.g.handle_command("skip", [])
        # A finished tutorial keeps SWITCH out of its prologue gate.
        self.g.state["tutorial_complete"] = True

    # ── helpers ────────────────────────────────────────────────

    def _plain(self, text):
        return _ANSI.sub("", text)

    def play(self, line):
        cmd, args = parser.parse(line)
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.g.handle_command(cmd, args)
        return self._plain(buf.getvalue())

    def as_explorer(self):
        self.g.state["current_phase"] = "explorer"

    def as_steward(self):
        self.g.state["current_phase"] = "steward"

    def help(self, phase):
        buf = io.StringIO()
        with redirect_stdout(buf):
            display.display_help(phase, self.g.seed_name)
        return self._plain(buf.getvalue())

    # ── tests ────────────────────────────────────────────────

    def test_help_lists_home_and_away_commands_in_both_roles(self):
        # HELP should document the away tools (exploration) and the home tools
        # (settlement/farming) for whoever is reading it.
        for phase in ("explorer", "steward"):
            with self.subTest(phase=phase):
                text = self.help(phase)
                self.assertIn("Available Commands", text)
                self.assertIn("RECRUIT", text)  # away: ask someone to join
                self.assertIn("SEEK", text)     # away: cross the void
                self.assertIn("ASSIGN", text)   # home: set a recruit's job
                self.assertIn("BUILD", text)    # home: raise a skerry structure
                self.assertIn("PLANT", text)    # home: tend the garden

    def test_switch_works_alone_and_pass_keeps_the_role(self):
        for role in ("steward", "explorer"):
            with self.subTest(role=role):
                text = self.play("help")
                self.assertIn("SWITCH STEWARD", text)
                self.assertIn("SWITCH EXPLORER", text)
                self.assertIn("one screen", text)
                self.assertIn("PLAYERS 1", text)
                self.assertIn("alone", self.play("pass"))
                self.play("switch " + role)
                self.assertEqual(self.g.state["current_phase"], role)
                self.assertNotIn("shared_turns", self.g.state)
                self.play("players 2")
                self.assertIn("PASS", self.play("help"))
                self.assertIn(f"Player 2 of 2 · {role}", self.play("pass"))
                self.assertEqual(self.g.state["current_phase"], role)
                self.play("players 1")
                self.assertNotIn("shared_turns", self.g.state)

    def test_help_commands_are_recognized_by_the_parser(self):
        # A command HELP advertises must be one the parser can act on, or a
        # player who types it only gets "Unknown command".
        for verb in ("RECRUIT", "ASSIGN", "SEEK", "BUILD", "PLANT", "SWITCH", "SAVE", "QUIT"):
            with self.subTest(verb=verb):
                self.assertIn(verb.lower(), parser.COMMANDS,
                              f"HELP advertises {verb} but the parser does not know it")

    def test_typo_points_back_to_help(self):
        self.as_explorer()
        out = self.play("frobnicate")
        self.assertIn("Unknown command: frobnicate", out)
        self.assertIn("HELP", out)

    def test_unknown_item_is_named_in_the_error(self):
        self.as_explorer()
        self.assertIn("widget", self.play("take widget"))
        self.assertIn("widget", self.play("use widget"))

    def test_blocked_switch_says_why(self):
        self.as_explorer()
        # A name that is not a role is refused, by that name.
        self.assertIn("nobody", self.play("switch focus to nobody"))
        # Switching to the role you already hold is refused, not ignored.
        self.assertIn("already focused",
                      self.play("switch focus to " + self.g.explorer_name.lower()))

    def test_missing_target_prompts_for_one(self):
        self.as_explorer()
        self.assertIn("Recruit whom", self.play("recruit"))
        self.assertIn("Switch focus to whom", self.play("switch"))
        self.as_steward()
        self.assertIn("Usage: ASSIGN", self.play("assign"))


if __name__ == "__main__":
    unittest.main()