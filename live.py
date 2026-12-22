"""Run 'python3 live.py host', then 'python3 live.py join' in each local terminal."""
import argparse
import asyncio
import copy
import io
import json
import secrets
import socket
from contextlib import redirect_stdout
from getpass import getpass

from engine import display, parser, save
from main import Game, _parse_repeat_prefix

ADDRESS = ("127.0.0.1", 49634)
SEATS = ("1", "2", "3", "4")


class LiveGame(Game):
    """Use the normal opening. Once day one starts, the host owns writes."""

    def _steward_sleeps_on_return(self):
        # Keep the steward's place even while their terminal is disconnected.
        return False

    def _transition_to_day1(self):
        super()._transition_to_day1()
        self.running = False

    def run(self):
        if self.state["current_phase"] == "prologue":
            super().run()
        if self.state["current_phase"] != "prologue":
            self.running = True
            asyncio.run(self.host.serve(self))

    def _dehydrate(self):
        super()._dehydrate()
        if "live_choice" not in self.state and getattr(self, "_overflow_confirmed", None):
            self.state["live_choice"] = {"pack": self._overflow_confirmed}

    def _hydrate(self):
        pack = self.state.get("live_choice", {}).get("pack")
        super()._hydrate()
        if pack:
            self._overflow_confirmed = pack

        if self.state["current_phase"] != "prologue":
            self._check_live_turn()

    def _check_live_turn(self):
        # Both roles can get a prompt, even if one was away at the last save.
        roles = self.state.get("live_roles", {})
        if not isinstance(roles, dict) or any(
                seat not in SEATS or role not in ("explorer", "steward")
                for seat, role in roles.items()):
            raise ValueError("Invalid live seat")
        for role in ("explorer", "steward"):
            if self.state[role + "_location"] not in self.rooms:
                raise ValueError("Missing live room")

        owner = self.state.get("live_owner")
        if owner is not None:
            if not self.holds_turn() or roles.get(owner) != self.state["current_phase"]:
                raise ValueError("Invalid turn owner")
        elif self.holds_turn():
            # Older openings could pass a paid steward roll into day one
            # before there were any seats. Reserve it for the first seat.
            if ("live_roles" not in self.state and self.state["day"] == 1
                    and self.pending_invoke_bonus and not self.unresolved()
                    and not self.in_combat and not self.in_compel):
                self.focus("steward")
                self.state["live_roles"] = {"1": "steward"}
                self.state["live_owner"] = "1"
            else:
                raise ValueError("Missing turn owner")

    def holds_turn(self):
        return bool(self.unresolved() or self.in_combat or self.in_compel or self.pending_invoke_bonus)

    def focus(self, role):
        old = self.state["current_phase"]
        if old != role:
            # Routing another seat's command must not heal, rest or spend time.
            self._deactivate_agent(old)
            self.state["current_phase"] = role
            self._activate_agent(role)
            if self.rooms[self.state["explorer_location"]].zone == "skerry":
                if role == "steward":
                    self._followers_to_skerry()
                else:
                    self._followers_rejoin_explorer()

    def _switch_focus(self, target_role):
        self.focus(target_role)
        print(f"You are the {target_role}.")
        if target_role == "steward":
            self._show_pending_steward_reports()
        self.cmd_look([])

    def unresolved(self):
        return self.in_recruit or self.in_social_encounter or getattr(self, "_overflow_confirmed", None)

    def act(self, raw):
        cmd, args = parser.parse(raw)
        if cmd == "switch" and (self.unresolved() or self.in_compel):
            print("Finish your move first.")
        elif cmd == "switch" and self.pending_invoke_bonus:
            print("Use your boost on a roll before you switch.")
        elif cmd in ("pass", "players"):
            print("Each player has a turn here. Use SWITCH to pick a role.")
        elif self.in_compel:
            self._handle_compel_input(raw)
        elif self.in_recruit:
            self._handle_recruit_input(raw)
        elif self.in_social_encounter:
            self._handle_social_encounter_input(raw)
        elif cmd == "save":
            print("The host saves each full turn.")
        elif cmd == "skip":
            print("You are past the start.")
        elif cmd:
            self._destinations_shown_this_turn = False
            self.handle_command(cmd, args)


class Session:
    """One event loop. No await between validating a move and committing it."""

    def __init__(self, game):
        self.game = game
        self.connected = set()
        self.code = secrets.token_hex(6)

    def _pending_text(self):
        """Show the current choice, never the last turn's transcript."""
        game = self.game
        with redirect_stdout(io.StringIO()) as out:
            if game.in_compel:
                # Presenting a compel sets flags. Keep the live turn untouched.
                view = copy.deepcopy(game)
                view._present_compel(view.compel_data, view.compel_data.get("_environmental", False))
            elif game.in_recruit or game.in_social_encounter:
                game._show_talk()
            elif game.in_combat:
                print("You are in a fight.")
            item = getattr(game, "_overflow_confirmed", None)
            if item:
                name = game.items_db.get(item, {}).get("name", "This item")
                print(f"Your pack is full. {name} won't fit.")
                print("A try costs 1 fate point. You may still fail.")
            if game.pending_invoke_bonus:
                game._show_roll_boost()
        return out.getvalue()

    def role(self, seat):
        return self.game.state.get("live_roles", {}).get(seat, "explorer")

    def view(self, seat):
        state = self.game.state
        return state["day"], state[self.role(seat) + "_location"]

    def prompt(self, seat):
        day, room = self.view(seat)
        return f"Player {seat} · {self.role(seat)} · Day {day} · {self.game.rooms[room].name} > "

    def _wait_message(self, owner):
        if owner in self.connected:
            return f"Player {owner} must finish this move first.\n"
        return f"Player {owner} is away. Seat {owner} is free. A friend can join in that seat.\n"

    def turn(self, seat, raw, seen):
        raw = raw.strip()
        owner = self.game.state.get("live_owner")
        waiting = owner and owner != seat
        if waiting or seen != self.view(seat):
            note = self._wait_message(owner) if waiting else ""
            # A room read on a copy cannot answer a choice or change focus.
            if owner != seat and self.game.running and parser.parse(raw) == ("look", []):
                view = copy.deepcopy(self.game)
                with redirect_stdout(io.StringIO()) as out:
                    view.focus(self.role(seat))
                    view.cmd_look([])
                return note + out.getvalue()
            return note or "The day or place has changed. Your move did not run.\n"
        if not self.game.running:
            return "The game has ended.\n"
        if not raw:
            return ""
        if _parse_repeat_prefix(raw)[1] != raw:
            return "Use one move at a time here.\n"

        # Discard the candidate on failure. Never acknowledge a partial write.
        game = copy.deepcopy(self.game)
        game.focus(self.role(seat))
        with redirect_stdout(io.StringIO()) as out:
            game.act(raw)
            if game.state["current_phase"] == "steward":
                game._show_pending_steward_reports()
        state = game.state
        state.setdefault("live_roles", {})[seat] = state["current_phase"]
        if game.holds_turn():
            state["live_owner"] = seat
        else:
            state.pop("live_owner", None)
        game.save_game(silent=True)
        self.game = game
        return out.getvalue()

    async def handle(self, reader, writer):
        seat = None
        try:
            hello = await asyncio.wait_for(reader.readline(), 30)
            code, _, number = hello.strip().partition(b" ")
            if not secrets.compare_digest(code, self.code.encode()) or number.decode() not in SEATS:
                writer.write(b'["Check the code and player number.", ""]\n')
                await writer.drain()
                return
            if number.decode() in self.connected:
                writer.write(b'["That seat is in use.", ""]\n')
                await writer.drain()
                return
            seat = number.decode()
            self.connected.add(seat)
            reply = "You have joined. Type LEAVE to go.\n"
            owner = self.game.state.get("live_owner")
            if owner:
                if seat == owner:
                    reply += f"Player {owner} has a move to finish.\n"
                    reply += self._pending_text()
                else:
                    reply += self._wait_message(owner)
            while True:
                seen = self.view(seat)
                writer.write((json.dumps([reply, self.prompt(seat)]) + "\n").encode())
                await writer.drain()
                line = await reader.readline()
                if not line:
                    break
                raw = line.decode().strip()
                talking = self.game.in_recruit or self.game.in_social_encounter or self.game.in_compel
                if raw.lower() == "leave" or (not talking and parser.parse(raw)[0] == "quit"):
                    break
                try:
                    reply = self.turn(seat, raw, seen)
                except OSError:
                    reply = "Save failed. Your move did not count.\n"
                except (ValueError, KeyError, IndexError, TypeError):
                    reply = "That move failed. Your turn is safe.\n"
        except (ConnectionError, asyncio.TimeoutError, ValueError):
            pass
        finally:
            if seat:
                self.connected.discard(seat)
            writer.close()


class Host:
    def __init__(self, sock):
        self.sock = sock

    async def serve(self, game):
        del game.host  # the socket stays outside game snapshots
        session = Session(game)
        async with await asyncio.start_server(session.handle, sock=self.sock, limit=2048) as server:
            print(f"Join on this computer. Code {session.code}", flush=True)
            print("Each move is saved. Press Ctrl-C to stop.")
            await server.serve_forever()


def join():
    number = input("Player number (1 to 4) > ").strip()
    code = getpass("Code > ").strip()
    with socket.create_connection(ADDRESS) as sock, sock.makefile("rb") as lines:
        sock.sendall(f"{code} {number}\n".encode())
        for line in lines:
            text, prompt = json.loads(line)
            print(text, end="" if prompt else "\n")
            if not prompt:
                return
            sock.sendall((input(prompt) + "\n").encode())


def main():
    display.ensure_utf8_console()
    args = argparse.ArgumentParser()
    args.add_argument("mode", choices=("host", "join"))
    if args.parse_args().mode == "join":
        return join()
    # Reserve the only local host slot before opening a world.
    with socket.create_server(ADDRESS) as sock:
        sock.setblocking(False)
        save.ensure_save_dir()
        save.SAVE_DIR = save.SAVE_DIR / "live"
        game = LiveGame()
        game.host = Host(sock)
        game.start()


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("Link closed.")
    except OSError as exc:
        print(f"Could not start or join the game. {exc}")
