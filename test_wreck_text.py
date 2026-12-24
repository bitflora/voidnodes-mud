"""Check the first wreck in new worlds and in older saves."""
import io
import random
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from engine import parser, save
from main import Game


class WreckTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(random.setstate, random.getstate())
        random.seed(4)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        slots = patch.object(save, "SAVE_DIR", Path(folder.name))
        slots.start()
        self.addCleanup(slots.stop)

    def start(self, chosen):
        # Control only the draw for this zone.
        draw = random.choice
        with patch.object(random, "choice", lambda pool: chosen if chosen in pool else draw(pool)):
            with redirect_stdout(io.StringIO()):
                self.game = Game()
                self.game.new_game()
                self.game.cmd_skip([])
        self.assertEqual(self.game.state["zone_artifacts"]["debris_field"], chosen)

    def play(self, line):
        with redirect_stdout(io.StringIO()) as out:
            self.game.handle_command(*parser.parse(line))
        return out.getvalue()

    def reload(self):
        self.game.save_game(silent=True)
        slot = save._slot_name_for(self.game.state["world_seed_name"])
        self.game = Game()
        with redirect_stdout(io.StringIO()):
            self.game.load(slot)

    def test_wreck_does_not_name_a_find_before_search_or_after_pickup(self):
        zone = save.load_data_file("zones/debris_field.json")
        for chosen in zone["artifact_pool"]:
            with self.subTest(chosen=chosen):
                self.start(chosen)
                game = self.game
                art = game.artifacts_db[chosen]
                for room in zone["rooms"]:
                    game.state["explorer_location"] = room["id"]
                    view = self.play("look")
                    self.assertIn(room["name"], view)
                    for key in zone["artifact_pool"]:
                        self.assertNotIn(game.artifacts_db[key]["name"], view)
                game.state["explorer_location"] = art["location"]["id"]
                game.current_room().enemies.clear()
                with patch("engine.dice.roll_4df", return_value=[1] * 4):
                    self.assertIn(art["name"], self.play("scavenge"))
                self.assertEqual(game.state["artifacts_status"][chosen], "discovered")
                self.play("take " + art["name"])
                self.reload()
                self.assertIn(chosen, self.game.explorer.inventory)
                self.assertNotIn(art["name"], self.play("look"))

    def test_only_original_engine_room_text_changes_on_load(self):
        self.start("salvage_core")
        self.game.state["explorer_location"] = "df_engine_room"
        room = self.game.current_room()
        current = room.description
        room.description = (
            'A cavernous space dominated by massive turbines split open like cracked '
            'eggs, their dark cores exposed. Oil has pooled and frozen in black sheets '
            'across the deck. Among the wreckage, a cylindrical device the size of a '
            'person pulses with faint blue-white light — the Stabilization Engine, '
            'still drawing power from something.'
        )
        room.items.clear()
        room.exits["west"] = "df_control_room"
        self.reload()
        room = self.game.current_room()
        self.assertEqual(room.description, current)
        self.assertNotIn("Stabilization Engine", self.play("look"))
        self.assertEqual(room.items, [])
        self.assertEqual(room.exits["west"], "df_control_room")
        room.description = "We drew the Stabilization Engine on the wall."
        self.reload()
        self.assertEqual(self.game.current_room().description, room.description)

    def test_missed_find_keeps_search_help_local_and_optional(self):
        self.start("salvage_core")
        self.game.state["explorer_location"] = "df_cargo_bay"
        room = self.game.current_room()
        with redirect_stdout(io.StringIO()) as arrival, patch(
                "engine.dice.roll_4df", return_value=[-1] * 4):
            self.game._check_passive_artifact_discovery(room)
        self.assertIn("warmth", arrival.getvalue())
        for text in (arrival.getvalue(), self.play("probe warmth"), self.play("hint")):
            self.assertNotIn("SCAVENGE", text)
            self.assertNotIn("Salvage Core", text)
        room.enemies.clear()
        self.reload()
        self.assertIn("SCAVENGE", self.play("hint"))
        self.assertNotIn("salvage_core", self.game.state["artifacts_status"])
        self.play("south")
        self.assertNotIn("SCAVENGE", self.play("hint"))
        with patch("engine.dice.roll_4df", return_value=[1] * 4):
            self.assertIn("Salvage Core", self.play("north"))
        self.assertNotIn("SCAVENGE", self.play("hint"))
        self.assertIn("Salvage Core", self.play("probe warmth"))
