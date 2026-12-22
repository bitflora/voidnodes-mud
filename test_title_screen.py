"""The title screen must print on a default Windows console.

A default Windows console uses a regional codepage (for example cp1252) that
cannot encode the box-drawing border of the title. Without making stdout UTF-8
at startup, ``display.title_screen()`` raises ``UnicodeEncodeError`` before the
game reads any input, so the game cannot launch at all. ``ensure_utf8_console``
fixes this. See issue #41.
"""
import io
import sys
import unittest
from unittest.mock import patch

import live

from engine import display


class TitleScreenEncodingTests(unittest.TestCase):
    def _cp1252_stream(self):
        """A text stream over a byte buffer, encoded like a US Windows console."""
        return io.BytesIO(), io.TextIOWrapper(io.BytesIO(), encoding="cp1252")

    def _patch_stdout(self, stream):
        real = sys.stdout
        sys.stdout = stream
        self.addCleanup(setattr, sys, "stdout", real)

    def test_bug_premise_cp1252_cannot_encode_border(self):
        # Documents the root cause: a cp1252 stream rejects the title border.
        _, stream = self._cp1252_stream()
        with self.assertRaises(UnicodeEncodeError):
            stream.write("╔═══╗\n")
            stream.flush()

    def test_ensure_utf8_console_switches_streams_to_utf8(self):
        _, out_stream = self._cp1252_stream()
        _, err_stream = self._cp1252_stream()
        self._patch_stdout(out_stream)
        real_err = sys.stderr
        sys.stderr = err_stream
        self.addCleanup(setattr, sys, "stderr", real_err)

        display.ensure_utf8_console()

        self.assertEqual(sys.stdout.encoding.lower(), "utf-8")
        self.assertEqual(sys.stderr.encoding.lower(), "utf-8")

    def test_live_console_before_host_and_join(self):
        for mode in ("host", "join"):
            buf = io.BytesIO()
            stream = io.TextIOWrapper(buf, encoding="cp1252")
            with self.subTest(mode=mode), patch.object(sys, "stdout", stream), \
                    patch.object(sys, "stderr", io.StringIO()), \
                    patch.object(sys, "argv", ["live.py", mode]), \
                    patch.object(live.socket, "create_server"), patch.object(live, "save"), \
                    patch.object(live.LiveGame, "start", side_effect=display.title_screen), \
                    patch.object(live, "join", side_effect=lambda: print("✧ The ground hums.")):
                live.main()
                stream.flush()
                self.assertIn("╔" if mode == "host" else "✧", buf.getvalue().decode("utf-8"))

    def test_title_prints_after_fix_under_cp1252(self):
        buf = io.BytesIO()
        stream = io.TextIOWrapper(buf, encoding="cp1252")
        self._patch_stdout(stream)

        # Startup applies the fix, then the title draws without raising.
        display.ensure_utf8_console()
        display.title_screen()
        stream.flush()

        text = buf.getvalue().decode("utf-8")
        self.assertIn("V O I D N O D E S", text)
        self.assertIn("╔", text)


class PhaseBannerEncodingTests(unittest.TestCase):
    """The role-switch banner draws the same box border, so it must survive cp1252.

    A role switch prints phase_banner on every turn change. Without ensuring a
    UTF-8 console it raises UnicodeEncodeError on a default Windows console — the
    same defect the title-screen fix (#41) removed from startup, but reachable
    when the game is started or driven without the title path (including the test
    suite). phase_banner now calls ensure_utf8_console() itself.
    """

    def test_phase_banner_border_cannot_encode_on_cp1252(self):
        # Documents the root cause: a cp1252 console rejects the banner border.
        stream = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
        with self.assertRaises(UnicodeEncodeError):
            stream.write("╔═══╗\n")
            stream.flush()

    def test_phase_banner_prints_on_cp1252(self):
        for phase, label in (("explorer", "EXPLORER PHASE"), ("steward", "STEWARD PHASE")):
            buf = io.BytesIO()
            stream = io.TextIOWrapper(buf, encoding="cp1252")
            real_out, real_err = sys.stdout, sys.stderr
            sys.stdout, sys.stderr = stream, io.StringIO()
            self.addCleanup(setattr, sys, "stdout", real_out)
            self.addCleanup(setattr, sys, "stderr", real_err)
            with self.subTest(phase=phase):
                display.phase_banner(phase, 1, "Sevarik", "Miria")  # must not raise
                stream.flush()
            # Printed as UTF-8 through the reconfigured stream, so it decodes clean.
            self.assertIn(label, buf.getvalue().decode("utf-8"))


if __name__ == "__main__":
    unittest.main()