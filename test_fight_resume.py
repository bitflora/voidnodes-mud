"""A bad guess must not spend a turn, even after a restart."""
import io
from contextlib import redirect_stdout
from unittest.mock import patch

from engine import save
from live import LiveGame, Session
from main import Game
from test_combat import CombatTestBase, handle, WIN


class FightResumeTests(CombatTestBase):
    def fight(self, players=1):
        game = self.cargo_bay()
        if players > 1:
            handle(game, f"players {players}", "pass")
        with patch.object(game, "_enemy_turn") as reply:
            handle(game, "scavenge")
        reply.assert_called_once_with()
        self.assertEqual(game.combat_target, "rat_swarm")
        game.explorer.stress[0] = True
        game.exploit_advantages = {"Fog": 1}
        game.combat_consequences_taken = 1
        game.combat_boost = 2
        game.pending_invoke_bonus = 2
        game.pending_invoke_aspect = "Fog"
        return game

    def check_turn(self, game):
        self.assertTrue(game.in_combat)
        self.assertEqual(game.combat_target, "rat_swarm")
        self.assertEqual(game.combat_boost, 2)
        self.assertEqual(game.pending_invoke_bonus, 2)
        self.assertEqual(game.exploit_advantages, {"Fog": 1})
        self.assertEqual(game.combat_consequences_taken, 1)

    def test_bad_moves_cost_nothing(self):
        for move in ("attack zzz", "scavenge"):
            with self.subTest(move=move):
                game = self.fight()
                with patch("engine.dice.opposed_roll", return_value=WIN) as roll, \
                        patch.object(game, "_enemy_turn") as reply:
                    result = handle(game, move)
                roll.assert_not_called()
                reply.assert_not_called()
                self.check_turn(game)
                self.assertIn("Rat Swarm", result)

    def test_solo_and_shared_return(self):
        for players in range(1, 5):
            with self.subTest(players=players):
                fresh = self.fight(players)
                fresh.save_game(silent=True)
                game = Game()
                with redirect_stdout(io.StringIO()) as out, patch("builtins.input", return_value="quit"):
                    game.load(save._slot_name_for(fresh.state["world_seed_name"]))
                    game.run()
                self.assertIn("You face Rat Swarm.", out.getvalue())
                self.assertIn("Your stress: [X]", out.getvalue())
                self.assertNotIn("Try ATTACK", out.getvalue())
                if players > 1:
                    self.assertEqual(game.state["shared_turns"], {"count": players, "active": 2})
                self.check_turn(game)
                with patch("engine.dice.opposed_roll", return_value=WIN):
                    self.assertIn("Rat Swarm is defeated", handle(game, "attack"))

    def test_live_owner_can_retry_after_reload(self):
        for owner in ("2", "3", "4"):
            with self.subTest(owner=owner):
                game = self.fight()
                game.state.update(live_owner=owner, live_roles={owner: "explorer"})
                game.save_game(silent=True)
                for move in ("attack zzz", "scavenge", "attack rat swarm"):
                    with redirect_stdout(io.StringIO()):
                        host = LiveGame()
                        host.load(save._slot_name_for(game.state["world_seed_name"]))
                    host.running = True
                    session = Session(host)
                    self.assertIn("You face Rat Swarm.", session._pending_text())
                    self.assertIn("Your stress: [X]", session._pending_text())
                    self.assertIn(f"Seat {owner} is free", session.turn("1", "attack", session.view("1")))
                    self.check_turn(host)
                    with patch("engine.dice.opposed_roll", return_value=WIN):
                        result = session.turn(owner, move, session.view(owner))
                self.assertIn("Rat Swarm is defeated", result)
                self.assertNotIn("live_owner", session.game.state)
                self.assertEqual(session.game.pending_invoke_bonus, 0)
