"""STATUS during a talk at home. It must not end the talk or the game."""
import asyncio
import io
import json
import random
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from engine import save
from live import LiveGame, Session
from main import Game

TALKS = ("tool_dispute", "skeptic_debate")  # one of each kind
WORDS = ("status", "stat", "stats")


class TalkStatusTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.addCleanup(random.setstate, random.getstate())
        random.seed(0)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        slots = patch.object(save, "SAVE_DIR", Path(tmp.name))
        slots.start()
        self.addCleanup(slots.stop)

    def in_talk(self, cls, key):
        game = cls()
        encounter = save.load_data_file("encounters.json")[key]
        with redirect_stdout(io.StringIO()):
            game.new_game()
            game.cmd_skip([])
            game._start_encounter(key, encounter, "dax", game.npcs_db["dax"])
        self.talk = json.dumps(game.social_encounter_state)
        return game

    def assert_still_talking(self, game):
        self.assertTrue(game.in_social_encounter)
        self.assertEqual(json.dumps(game.social_encounter_state), self.talk)

    def test_one_keyboard(self):
        for key in TALKS:
            with self.subTest(key=key):
                game = self.in_talk(Game, key)
                with patch("builtins.input", side_effect=[*WORDS, "save and quit"]), \
                        redirect_stdout(io.StringIO()) as out:
                    game.run()
                self.assertEqual(out.getvalue().count("Fate Points:"), len(WORDS))
                self.assert_still_talking(game)

    async def test_live_seat(self):
        for key in TALKS:
            with self.subTest(key=key):
                game = self.in_talk(LiveGame, key)
                game.running = True
                session = Session(game)
                async with await asyncio.start_server(session.handle, "127.0.0.1", 0) as server:
                    port = server.sockets[0].getsockname()[1]
                    reader, writer = await asyncio.open_connection("127.0.0.1", port)
                    try:
                        for line in (f"{session.code} 1", *WORDS):
                            writer.write((line + "\n").encode())
                            reply = await asyncio.wait_for(reader.readline(), 5)
                            self.assertTrue(reply, f"{line} closed the seat")
                            if line in WORDS:
                                self.assertIn("Fate Points:", json.loads(reply)[0])
                    finally:
                        writer.close()
                self.assert_still_talking(session.game)


if __name__ == "__main__":
    unittest.main()
