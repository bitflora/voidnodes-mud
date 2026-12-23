"""The steward's Overnight Report keeps every missed night, not just the last. #103

Never use a player's saves: each test runs from a fresh world in an isolated
temporary save folder at a fixed random seed. An agent played.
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


class OvernightReportTests(unittest.TestCase):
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
        # Out to the debris field; the explorer is away from home.
        self._run("skip", "east", "south", "seek dead ship")
        # A festering tension makes each missed night produce a report line.
        # A second one later makes the next night's line differ from the first.
        self.g.seed.feed(50)
        self.g.skerry.dynamic_aspects.append("Unresolved Dispute")

    def _run(self, *lines):
        for line in lines:
            self.g.handle_command(*parser.parse(line))

    def _night(self):
        """A day the steward misses: the explorer comes home (a night passes and
        its report buffers for the steward) and heads back out for the next one."""
        self._run("seek home", "seek dead ship")

    def _nights(self, reports):
        return [line for line in reports if line.startswith("Night ")]

    def test_steward_keeps_every_missed_night(self):
        self._night()
        self.assertTrue(self.g.state["pending_steward_reports"],
                        "the first missed night should buffer a report")
        # A second tension, so night two's report is not identical to night one's.
        self.g.skerry.dynamic_aspects.append("Neglected Garden")
        self._night()
        kept = self.g.state["pending_steward_reports"]
        self.assertEqual(len(self._nights(kept)), 2, kept)
        self.assertTrue(any("(-1 mote)" in line for line in kept), kept)
        self.assertTrue(any("(-2 motes)" in line for line in kept), kept)

    def test_missed_nights_survive_a_save_and_reload(self):
        self._night()
        self.g.skerry.dynamic_aspects.append("Neglected Garden")
        self._night()
        self._run("save")
        slot = save._slot_name_for(self.g.state["world_seed_name"])
        reloaded = Game()
        reloaded.load(slot)
        kept = reloaded.state["pending_steward_reports"]
        self.assertEqual(len(self._nights(kept)), 2, kept)
        self.assertTrue(any("(-1 mote)" in line for line in kept), kept)
        self.assertTrue(any("(-2 motes)" in line for line in kept), kept)

    def test_backlog_is_capped_to_recent_nights(self):
        # Far more nights than the cap keep only the most recent ones, dropped
        # whole-night at a time, newest first.
        pending = []
        for day in range(1, 21):
            pending += ["Night {d}:".format(d=day),
                        "  work {d}a".format(d=day),
                        "  work {d}b".format(d=day)]
        capped = self.g._cap_pending_reports(pending)
        self.assertTrue(capped[0].startswith("Night "))
        nights = self._nights(capped)
        self.assertLessEqual(len(nights), 10)
        self.assertTrue(capped[-1].endswith("work 20b"))