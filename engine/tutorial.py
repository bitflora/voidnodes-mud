"""The opening is free play. Only HINT asks for help."""
from engine import display


def show_prologue_intro():
    """Show the atmospheric opening — void, then the tendril arrives."""
    print()
    print(f"  {display.DIM}{'─' * 48}{display.RESET}")
    print()
    display.info("  You come to awareness in a sea of emptiness,")
    display.info("  sensing nothing but still sensing.")
    print()
    display.info("  Between the worlds that were and the worlds that might be,")
    display.info("  there is a space — vast, dark, full of drifting wreckage.")
    display.info("  Shattered ships and uprooted earth, all dissolving slowly")
    display.info("  into nothing.")
    print()
    print(f"  {display.DIM}{'─' * 48}{display.RESET}")
    print()

    display.narrate("Something reaches toward you through the dark — a thread")
    display.narrate("of green light, thin and fragile. It pulses like a heartbeat.")
    print()
    display.narrate("It hesitates at the edge of your awareness, then presses")
    display.narrate("gently against your thoughts. A warmth. An invitation.")
    print()

    display.seed_speak("... you. I can feel you.")
    print()
    display.seed_speak("I've been alone so long. Please — let me in.")
    print()

    _tutorial_prompt(f"Try {display.BOLD}BOND{display.BRIGHT_YELLOW} to accept the connection.")


def show_skip_message():
    """Message when the player skips the tutorial."""
    display.seed_speak("Fine, fine. You know what you're doing. I hope.")
    print()
    display.info("  Tutorial skipped. Jumping to Day 1.")
    display.info("  HELP is always available if you need it.")
    print()


def after_command(cmd, args, game):
    state = game.state
    if state.get("tutorial_complete") or game.in_compel:
        return
    step = state.get("tutorial_step", "awakening")
    if step == "awakening" and cmd == "bond":
        game.state["tutorial_step"] = "naming"
        print()
        room = game.current_room()
        if room:
            room.discover()
            display.room_name(room.name)
            display.room_desc(room.description)
            exits = room.get_exit_directions()
            if exits:
                exit_parts = [f"{display.BOLD}{e.upper()}{display.RESET}" for e in exits]
                print(f"  Exits: {', '.join(exit_parts)}")
        print()
        display.seed_speak("I hold this ground together — without me, it's all")
        display.seed_speak("just dust in the void. But I can't do it alone anymore.")
        print()
        display.seed_speak("I don't have a name. Not one anyone's given me.")
        display.seed_speak("What would you call me?")
        game.state["awaiting_world_seed_name"] = True
    elif step not in ("awakening", "naming", "handoff") and cmd == "go":
        room = game.current_room()
        if room and "sevarik" in room.npcs:
            _show_sevarik_encounter(game)
        elif room and room.id == "skerry_central" and not state.get("heard_cough"):
            display.narrate("You hear a cough. A door creaks in the wind.")
            state["heard_cough"] = True


def _show_sevarik_encounter(game):
    """Player meets the explorer at the shelter. Triggers the split explanation."""
    seed_name = game.state.get("world_seed_name", "the seed")
    explorer_name = game.state.get("explorer_name", "Sevarik")
    print()
    display.narrate("A scarred man sits in the shelter's entrance, sharpening")
    display.narrate("a makeshift blade on a chunk of salvaged stone. He rises")
    display.narrate("as you approach — watchful, tense, but not hostile.")
    print()
    print(f"  {display.npc_name(explorer_name)}: \"You bonded with the world seed?\"")
    print(f"  {display.npc_name(explorer_name)}: \"And named it... {seed_name}?\"")
    print(f"  {display.npc_name(explorer_name)}: \"Good. I've been waiting.\"")
    print()
    _show_the_split(game)


def _show_the_split(game):
    """World seed explains the dual-role system. No starter artifact — CHECK SEED instead."""
    seed_name = game.state.get("world_seed_name", "Tuft")
    explorer_name = game.state.get("explorer_name", "Sevarik")
    steward_name = game.state.get("steward_name", "Miria")
    display.divider()
    print()
    display.seed_speak("Listen. There's something you need to understand.")
    print()

    display.seed_speak("We can't survive here alone. Not for long. It takes")
    display.seed_speak("a team.")
    print()

    display.narrate(f"You are {display.GREEN}{steward_name}{display.RESET} — a healer, an organizer, the one who")
    display.narrate("keeps broken things alive. You tend the skerry: crafting,")
    display.narrate("building, managing whoever else washes up here.")
    print()

    display.narrate(f"{display.CYAN}{explorer_name}{display.RESET} — the man before you — is a fighter, a scout.")
    display.narrate("He steps off the edge into the void to scavenge resources,")
    display.narrate("fight threats, and find survivors.")
    print()

    display.seed_speak("I can only focus on one of you at a time, though.")
    display.seed_speak("Perhaps that will change later, as we expand the skerry.")
    display.seed_speak("I'm limited in what I can protect, for now.")
    print()

    game.state["tutorial_step"] = "handoff"


def hint(game):
    """One local clue. Never list undiscovered places or outcomes."""
    step = game.state.get("tutorial_step")
    room = game.current_room()
    if game.state["current_phase"] == "prologue":
        if step == "awakening":
            display.info("BOND lets the thread take hold.")
        elif step == "handoff":
            display.info("Use SWITCH and the scout's name to see through his eyes.")
        elif room and room.id == "skerry_junkyard":
            display.info("LOOK shows the exits. Type a direction to walk.")
        else:
            display.info("Someone on this island needs a hand. Look for a roof.")
    elif game.in_combat:
        display.info("You can ATTACK, DEFEND or RETREAT.")
    elif room and room.zone == "skerry" and "wax_feather" in game.current_character().inventory:
        display.info("The seed can eat this find. KEEP and FEED take its name.")
    elif room and room.id == "skerry_landing":
        display.info("SEEK lets you sense the lights.")
    elif (room and room.id == "ws_shore" and game.state.get("basket_missed")
          and not game.state.get("basket_raised")):
        display.info("What could you toss through the loop and pull back?")
    elif (room and room.zone != "skerry" and not room.has_enemies()
          and (game.state["current_phase"] == "explorer" or room.zone in game.state.get("beacons", {}))
          and any(key not in game.state.get("artifacts_status", {}) and art.get("hint_sensory")
                  for key, art in game._artifacts_in_room(room.id))):
        display.info("SCAVENGE lets you search this spot.")
    elif room and room.zone != "skerry" and game._get_void_crossings(room):
        display.info("SEEK HOME calls the thread back.")
    elif room and room.id == "vw_root_wall":
        display.info("What keeps the roots growing?")
    elif room and room.role == "garden":
        display.info("SURVEY shows what grows here.")
    elif room and room.zone == "skerry" and game.state["current_phase"] == "steward":
        display.info("CHECK SKERRY shows what needs work.")
    else:
        display.info("LOOK at one thing that caught your eye.")


def _tutorial_prompt(text):
    """Display a styled game instruction hint (yellow with arrow)."""
    lines = text.split("\n")
    print(f"  {display.BRIGHT_YELLOW}\u25b6 {lines[0]}{display.RESET}")
    for line in lines[1:]:
        print(f"  {display.BRIGHT_YELLOW}  {line}{display.RESET}")
