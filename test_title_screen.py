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


if __name__ == "__main__":
    unittest.main()