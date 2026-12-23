"""Save a choice without answering or paying for it."""
import io
from contextlib import redirect_stdout
from unittest.mock import patch

from engine import save
from live import LiveGame, Session
from main import Game
from test_combat import CombatTestBase, handle


class ChoiceSaveTests(CombatTestBase):
    def choice(self, size=1, hazard=False):
        game = self.cargo_bay()
        if size > 1:
            handle(game, f"players {size}", f"pass {size}")
        if not hazard:
            self.start_combat(game)
        with redirect_stdout(io.StringIO()):
            game._present_compel(dict(aspect="Loose Rock", text="The path shifts.",
                                      accept_text="You slip.", accept_effect="take_stress"),
                                 environmental=hazard)
        return game

    def play(self, game, *lines):
        with redirect_stdout(io.StringIO()) as log, patch("builtins.input", side_effect=lines):
            game.run()
        return log.getvalue()

    def reload(self, game, cls=Game):
        resumed = cls()
        with redirect_stdout(io.StringIO()):
            resumed.load(save._slot_name_for(game.state["world_seed_name"]))
        return resumed

    def test_save_and_leave_before_answer(self):
        for size in range(1, 5):
            for hazard in (False, True):
                with self.subTest(size=size, hazard=hazard):
                    game = self.choice(size, hazard)
                    points = game.explorer.fate_points
                    log = self.play(game, "save", "pass", "quit" if hazard else "SAVE  AND QUIT",
                                    "accept", "quit")
                    self.assertEqual(log.count("Game saved."), 2)
                    resumed = self.reload(game)
                    self.assertTrue(resumed.in_compel)
                    self.assertEqual(resumed.compel_data["_environmental"], hazard)
                    self.assertEqual(resumed.explorer.fate_points, points)
                    self.assertFalse(any(resumed.explorer.stress))
                    if size > 1:
                        self.assertEqual(resumed.state["shared_turns"]["active"], size)
                    if not hazard:
                        self.assertEqual(resumed.combat_target, "rat_swarm")
                    self.assertIn("The path shifts.", self.play(resumed, "accept", "quit"))
                    after = self.reload(resumed)
                    self.assertFalse(after.in_compel)
                    self.assertEqual(sum(after.explorer.stress), 1)
                    self.assertEqual(after.explorer.fate_points, points + int(not hazard))

    def test_only_the_live_owner_can_refuse_after_restart(self):
        for seat in ("2", "3", "4"):
            with self.subTest(seat=seat):
                game = self.choice()
                points = game.explorer.fate_points
                game.state.update(live_roles={seat: "explorer"}, live_owner=seat)
                game.save_game(silent=True)
                host = self.reload(game, LiveGame)
                host.running = True
                session = Session(host)
                self.assertIn("The path shifts.", session._pending_text())
                self.assertIn(f"Seat {seat} is free", session.turn("1", "accept", session.view("1")))
                session.turn(seat, "refuse", session.view(seat))
                after = self.reload(game, LiveGame)
                self.assertEqual(after.explorer.fate_points, points - 1)
                self.assertFalse(after.in_compel)
                self.assertFalse(any(after.explorer.stress))
                self.assertEqual(after.state["live_owner"], seat)
                self.assertEqual(after.combat_target, "rat_swarm")
