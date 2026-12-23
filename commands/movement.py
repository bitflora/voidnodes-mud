"""Movement domain — go, seek, enter, void crossings, room entry."""

import random

from engine import display, dice
from engine.aspects import normalize_aspect


# Words visible from the landing pad, before the player knows a zone's name.
LANDING_CLUES = {
    "white_steps": {"sun", "sun far below", "sun below"},
    "debris_field": {"ship", "bits of a ship", "bits of ship"},
    "coral_thicket": {"blue", "blue light", "blue light in the east"},
    "frozen_wreck": {"ice", "ice in the west"},
    "verdant_wreck": {"green", "green light", "green light above you"},
}


# Module-level constant used by _aspect_hint_words
SKIP_WORDS = {"a", "an", "the", "of", "in", "is", "it", "that", "and", "but", "with", "for", "from", "to", "by"}


def _aspect_hint_words(aspect, count=2):
    """Pick the first few meaningful words from an aspect for a SEEK hint."""
    if isinstance(aspect, dict):
        aspect, _ = normalize_aspect(aspect)
    words = [w for w in aspect.split() if w.lower() not in SKIP_WORDS]
    return " ".join(words[:count]).upper() if words else aspect.split()[0].upper()


class MovementMixin:
    """Mixin providing movement commands and helpers for the Game class."""

    def _narrate_void_crossing(self, from_room, to_room):
        """Narrate the tendril FWOOM between skerry and a node."""
        seed = self.seed_name
        print()
        if to_room.zone != "skerry":
            # Leaving the skerry → outbound
            display.narrate(f"{seed}'s tendril coils around you — warm, insistent — and launches you out.")
            print()
            display.success("  FWOOM.")
            print()
            display.narrate("All goes dark. Your feet kick at thin air.")
            display.narrate("Your feet hit the ground. The green thread lets go.")
        else:
            # Returning to the skerry → homebound
            display.narrate(f"{seed}'s tendril tugs — homeward. You let go.")
            print()
            display.success("  FWOOM.")
            print()
            display.narrate("The thread lets go. You are home.")
            if self.state["current_phase"] == "explorer":
                display.seed_speak("The ride home was free.")
        print()

    def _get_zone_artifact(self, zone_id):
        """Look up the chosen artifact for a zone from game state."""
        return self.state.get("zone_artifacts", {}).get(zone_id)

    def _get_void_crossings(self, room):
        """Find exits from this room that cross into a different zone."""
        crossings = {}
        for direction, target_id in room.exits.items():
            target = self.rooms.get(target_id)
            if target and target.zone != room.zone:
                crossings[direction] = target
        return crossings

    def _get_zone_aspect_for_zone(self, zone_id):
        """Get the aspect string for a zone by its ID."""
        if zone_id == "skerry":
            raw = self.state.get("skerry", {}).get("aspect", "")
        else:
            raw = self.state.get("zones", {}).get(zone_id, {}).get("aspect", "")
        if isinstance(raw, dict):
            raw, _ = normalize_aspect(raw)
        return raw

    def _get_zone_display_name(self, zone_id):
        """Look up the display name for a zone by its ID."""
        if zone_id == "skerry":
            return self.state.get("skerry", {}).get("name", "The Skerry")
        return self.state.get("zones", {}).get(zone_id, {}).get("name", zone_id)

    def _is_zone_depleted(self, zone_id):
        """Check if a zone's artifact has been resolved (kept/fed/given/stored/spent)."""
        if zone_id in self.state.get("cleared_zones", []):
            return True
        art_id = self._get_zone_artifact(zone_id)
        if not art_id:
            return False
        status = self.state.get("artifacts_status", {}).get(art_id)
        return status in ("kept", "fed", "given", "stored", "spent")

    def _beacon_limit(self):
        if self.seed.max_beacons == 0:
            return "I must grow before I can light a beacon."
        if len(self.state.get("beacons", {})) >= self.seed.max_beacons:
            return "All my beacons are in use."
        return None

    def _entry_block(self, zone_id):
        """An existing light stays in reach even when all slots are full."""
        if zone_id in self.state.get("beacons", {}):
            return None
        limit = self._beacon_limit()
        if limit:
            return limit
        if "signal_beacon" not in self.explorer.inventory:
            return "You need a beacon in your pack."
        return None

    def _entry_note(self, zone_id):
        if zone_id in self.state.get("beacons", {}):
            return "A beacon shines here."
        return self._entry_block(zone_id) or "You can set a beacon here."

    def _show_landing_pad_destinations(self, room):
        """Show available void destinations from the landing pad."""
        if self.state["current_phase"] != "explorer":
            return
        # Guard against showing twice in the same turn
        if getattr(self, "_destinations_shown_this_turn", False):
            return
        self._destinations_shown_this_turn = True
        crossings = self._get_void_crossings(room)
        if not crossings:
            return
        # Deduplicate by zone
        seen_zones = set()
        destinations = []  # (zone_id, aspect, depleted)
        for direction, target in crossings.items():
            if target.zone in seen_zones or target.zone == "skerry":
                continue
            seen_zones.add(target.zone)
            aspect = self._get_zone_aspect_for_zone(target.zone)
            depleted = self._is_zone_depleted(target.zone)
            destinations.append((target.zone, aspect, depleted))
        if not destinations:
            return
        print()
        display.seed_speak("I sense nodes in the void...")
        for zone_id, aspect, depleted in destinations:
            if depleted:
                print(f"    {display.DIM}{aspect} (cleared • {self._entry_note(zone_id)}){display.RESET}")
            else:
                print(f"    {display.aspect_text(aspect)}")
        print()
        example = next((aspect for _, aspect, spent in destinations if not spent), None)
        if example:
            display.seed_speak("Seek a light by its words.")
        print(f"  {display.DIM}(It costs 1 mote to go. Home is free. {self.seed_name} has {self.seed.motes}.){display.RESET}")


    def _match_zone_by_aspect(self, keywords, room):
        """Match player keywords against zone aspects of reachable crossings.

        Returns (direction, target_room) or (None, None).
        """
        crossings = self._get_void_crossings(room)
        query = " ".join(keywords).lower()

        # Strip trailing "in void" or "in the void" from query
        for suffix in (" in the void", " in void"):
            if query.endswith(suffix):
                query = query[:-len(suffix)].strip()

        if not query:
            return None, None

        # "home" and "skerry" are shortcuts for the skerry zone
        if query in ("home", "skerry", "back"):
            for direction, target in crossings.items():
                if target.zone == "skerry":
                    return direction, target
            display.error("There's no path home from here.")
            return None, None

        if room.id == "skerry_landing":
            clue = query.removeprefix("the ")
            for direction, target in crossings.items():
                if clue in LANDING_CLUES.get(target.zone, ()):
                    return direction, target

        # Try each crossing — check if all query words appear in the zone aspect
        query_words = query.split()
        matches = []
        for direction, target in crossings.items():
            aspect = self._get_zone_aspect_for_zone(target.zone).lower()
            if not aspect:
                continue
            if all(w in aspect for w in query_words):
                matches.append((direction, target))

        if len(matches) == 1:
            return matches[0]
        elif len(matches) > 1:
            # Ambiguous — show what matched
            display.error("That matches more than one node. Be more specific:")
            for d, t in matches:
                aspect = self._get_zone_aspect_for_zone(t.zone)
                print(f"    {display.aspect_text(aspect)}")
            return None, None

        return None, None

    def _pay_trip_fare(self):
        """Call after the role and reserve checks, before the new day."""
        self.seed.spend_motes(1)
        display.seed_speak(f"That trip cost 1 mote. I have {self.seed.motes} left.")

    def _pay_for_launch(self, zone_id):
        if zone_id == "skerry":
            return True  # Home is free.
        if self._is_zone_depleted(zone_id):
            block = self._entry_block(zone_id)
            if block:
                display.seed_speak(block)
                return False

        # A steward out on a beacon trip still needs a mote to get back.
        steward = self.rooms.get(self.state.get("steward_location"))
        away = steward and steward.zone != "skerry"
        if self.seed.motes < (3 if away else 2):
            if away:
                display.seed_speak(f"Save a mote for {self.steward_name} to get home.")
            display.seed_speak("I need one mote to live. FEED me a spare item first.")
            return False
        self._pay_trip_fare()
        return True

    def cmd_seek(self, args):
        if self.state["current_phase"] == "prologue":
            display.seed_speak("The thread holds you here.")
            return
        """Handle SEEK <aspect keywords> [IN VOID] — cross to a void node by its aspect."""
        if self.state["current_phase"] == "steward":
            self._steward_seek(args)
            return
        if not args:
            # No args — show destinations if at landing pad, else generic error
            room = self.current_room()
            if room and self._get_void_crossings(room):
                self._show_landing_pad_destinations(room)
            else:
                display.error("Go to the landing pad. Type SEEK to see the lights.")
            return

        if self.in_combat:
            display.error("You're in combat! RETREAT, CONCEDE, or finish the fight.")
            return

        room = self.current_room()
        if not room:
            return

        crossings = self._get_void_crossings(room)
        if not crossings:
            display.error("There are no void crossings from here.")
            return

        direction, target_room = self._match_zone_by_aspect(args, room)
        if not direction:
            # No match found
            display.error("I can't find that spot. Try words from the list.")
            self._show_landing_pad_destinations(room)
            return

        if not self._pay_for_launch(target_room.zone):
            return
        target_id = room.exits[direction]
        phase = self.state["current_phase"]
        self.state[f"{phase}_location"] = target_id
        first_visit = not target_room.discovered
        target_room.discover()

        if phase == "explorer":
            self._move_followers(target_id)

        # Log zone entry
        zone_name = self.state.get("zones", {}).get(target_room.zone, {}).get("name", target_room.zone)
        self._log_event("zone_entered", comic_weight=4 if first_visit else 2,
                        zone=target_room.zone, zone_name=zone_name,
                        from_zone=room.zone, first_visit=first_visit,
                        motes_spent=1 if target_room.zone != "skerry" else 0)

        # Returning to the skerry from the void — a day passes
        if room.zone != "skerry" and target_room.zone == "skerry":
            self.state["day"] += 1
            self._narrate_void_crossing(room, target_room)
            print()
            display.narrate(f"You reach home at dawn. It is day {self.state['day']}.")
            self._day_transition()
        else:
            self._narrate_void_crossing(room, target_room)

        display.display_room(target_room, self.game_context())

        # Check for aggressive enemies (explorer only) + passive artifact discovery
        if self.state["current_phase"] == "explorer":
            self._on_room_enter(target_room)
        else:
            self._check_passive_artifact_discovery(target_room)

    def _steward_seek(self, args):
        """SEEK for steward — travel to beaconed zones or return home."""
        beacons = self.state.get("beacons", {})
        room = self.current_room()

        if not args:
            # Show available beacon destinations
            if room and room.zone == "skerry":
                # At home — show beaconed zones
                if not beacons:
                    display.info(f"No beacons have been placed yet. {self.explorer_name} can PLACE BEACON in cleared zones.")
                    return
                print(f"\n{display.BOLD}{display.BRIGHT_CYAN}═══ Beacon Destinations ═══{display.RESET}")
                print()
                for zone_id, room_id in beacons.items():
                    zone_name = self._get_zone_display_name(zone_id)
                    zone_aspect = self._get_zone_aspect_for_zone(zone_id)
                    aspect_hint = f" — {display.aspect_text(zone_aspect)}" if zone_aspect else ""
                    print(f"  {display.BRIGHT_CYAN}{zone_name}{display.RESET}{aspect_hint}")
                print()
                display.info("  Type SEEK and a name. You need 1 mote each way. Keep 1 for the seed.")
                return
            elif room and room.zone != "skerry":
                # In a beaconed zone — hint about going home
                display.info("SEEK HOME to return to the skerry.")
                return
            else:
                display.error("Seek what?")
                return

        target_text = " ".join(args).lower()

        # SEEK HOME — return to skerry
        if target_text in ("home", "skerry", "back"):
            if room and room.zone == "skerry":
                display.info("You're already home.")
                return
            # Travel home — advance day
            skerry_room = self.rooms.get("skerry_landing")
            if not skerry_room:
                skerry_room = self.rooms.get("skerry_hollow")
            if not skerry_room:
                display.error("Can't find the way home.")
                return

            if self.seed.motes <= 1:
                display.seed_speak("I need one mote to live. FEED me a spare item first.")
                return
            self._pay_trip_fare()

            from_room = room
            self.state["steward_location"] = skerry_room.id
            self.state["day"] += 1
            self._narrate_void_crossing(from_room, skerry_room)
            print()
            display.narrate(f"You reach home at dawn. It is day {self.state['day']}.")
            display.display_room(skerry_room, self.game_context())
            self._day_transition()
            return

        # Match target to a beaconed zone by aspect
        if not beacons:
            display.info(f"No beacons to seek. {self.explorer_name} needs to PLACE BEACON in cleared zones first.")
            return

        # Must be on skerry to travel out
        if room and room.zone != "skerry":
            display.error("You need to return home first. SEEK HOME.")
            return

        # Try to match by zone aspect keywords or zone name
        best_match = None
        for zone_id, entry_room_id in beacons.items():
            zone_aspect = self._get_zone_aspect_for_zone(zone_id)
            if zone_aspect and target_text in zone_aspect.lower():
                best_match = (zone_id, entry_room_id)
                break
            # Also try zone name
            zone_name = self._get_zone_display_name(zone_id)
            if zone_name and target_text in zone_name.lower():
                best_match = (zone_id, entry_room_id)
                break

        if not best_match:
            display.error(f"No beaconed zone matches '{target_text}'.")
            display.info("Your beacons:")
            for zone_id in beacons:
                zone_name = self._get_zone_display_name(zone_id)
                print(f"  {zone_name}")
            return

        zone_id, entry_room_id = best_match
        target_room = self.rooms.get(entry_room_id)
        if not target_room:
            display.error("That beacon seems to have gone dark.")
            return

        # One mote each way, and the seed dies at zero.
        if self.seed.motes < 3:
            display.seed_speak("I need 3 motes. One to go, one to come back, and one to stay alive.")
            return
        self._pay_trip_fare()

        from_room = room
        self.state["steward_location"] = entry_room_id
        target_room.discover()
        self._narrate_void_crossing(from_room, target_room)
        display.display_room(target_room, self.game_context())

    def cmd_enter(self, args):
        """Handle ENTER VOID — legacy command, redirects to SEEK."""
        if self.state["current_phase"] == "prologue":
            display.seed_speak("The thread holds you here.")
            return
        if self.state["current_phase"] == "steward":
            self._wrong_phase_narrate("explorer", "void")
            return
        if not args or args[0].lower() != "void":
            display.error("Enter what?")
            return

        room = self.current_room()
        if not room:
            return

        crossings = self._get_void_crossings(room)
        if not crossings:
            display.error("There's no void to cross here.")
            return

        # If only one crossing, allow it (convenience for returning home)
        if len(crossings) == 1:
            if self.in_combat:
                display.error("You're in combat! RETREAT, CONCEDE, or finish the fight.")
                return
            direction = list(crossings.keys())[0]
            target_room = crossings[direction]
            if not self._pay_for_launch(target_room.zone):
                return
            target_id = room.exits[direction]
            phase = self.state["current_phase"]
            self.state[f"{phase}_location"] = target_id
            target_room.discover()
            if phase == "explorer":
                self._move_followers(target_id)
            # Returning to the skerry from the void — a day passes
            if room.zone != "skerry" and target_room.zone == "skerry":
                self.state["day"] += 1
                self._narrate_void_crossing(room, target_room)
                print()
                display.narrate(f"You reach home at dawn. It is day {self.state['day']}.")
                self._day_transition()
            else:
                self._narrate_void_crossing(room, target_room)
            display.display_room(target_room, self.game_context())
            if self.state["current_phase"] == "explorer":
                self._on_room_enter(target_room)
            else:
                self._check_passive_artifact_discovery(target_room)
            return

        # Multiple crossings — show what the seed senses and prompt SEEK
        self._show_landing_pad_destinations(room)


    def cmd_go(self, args):
        if not args:
            display.error("Go where? Specify a direction (NORTH, SOUTH, EAST, WEST, UP, DOWN).")
            return

        if self.in_combat:
            display.error("You're in combat! RETREAT, CONCEDE, or finish the fight.")
            return

        direction = args[0].lower()
        room = self.current_room()
        if not room:
            return

        if direction not in room.exits:
            # Check locked exits — visible but blocked
            from engine.quest import check_lock_condition
            lock = room.locked_exits.get(direction) if hasattr(room, 'locked_exits') else None
            if lock:
                if not check_lock_condition(lock["condition"], self.state):
                    display.narrate(lock["locked_desc"])
                    return
                else:
                    # Condition met — treat locked exit as a real exit
                    target_id = lock.get("target")
                    if target_id:
                        room.exits[direction] = target_id
                    else:
                        display.error("That path leads nowhere.")
                        return
            else:
                available = ", ".join(d.upper() for d in room.get_exit_directions())
                display.error(f"You can't go {direction}. Exits: {available}")
                return

        target_id = room.exits[direction]
        target_room = self.rooms.get(target_id)
        if not target_room:
            display.error("That path leads nowhere. (This shouldn't happen.)")
            return

        # Cross-zone movement — requires SEEK
        if room.zone != target_room.zone:
            if self.state["current_phase"] != "explorer":
                display.seed_speak(f"The void crossing is too dangerous. {self.explorer_name} can handle it.")
                return
            display.narrate("The void stretches before you.")
            if target_room.zone == "skerry":
                display.seed_speak("Are you ready to come home?")
                display.narrate("The thread tugs at your wrist.")
            elif self._is_zone_depleted(target_room.zone):
                display.seed_speak(self._entry_note(target_room.zone))
            else:
                aspect = self._get_zone_aspect_for_zone(target_room.zone)
                if aspect:
                    display.seed_speak(f"I sense it — {display.aspect_text(aspect)}")
            return

        if self.state["current_phase"] == "explorer" and self._is_zone_depleted(room.zone) and room.id == self.state["zones"][room.zone]["entry_room"]:
            display.info("Only the steward can go on.")
            return

        # Move
        phase = self.state["current_phase"]
        if phase == "prologue":
            self.state["prologue_location"] = target_id
        else:
            self.state[f"{phase}_location"] = target_id
        first_visit = not target_room.discovered
        target_room.discover()

        if first_visit:
            self._log_event("room_discovered", comic_weight=2,
                            room_id=target_id, room_name=target_room.name,
                            zone=target_room.zone)
        else:
            self._log_event("room_entered", comic_weight=1,
                            room_id=target_id, room_name=target_room.name)

        # Clear pending NPC question when leaving the room
        self.state.pop("pending_npc_question", None)

        # Followers move with the explorer
        if phase == "explorer":
            self._move_followers(target_id)

        display.display_room(target_room, self.game_context())


        # Check for aggressive enemies (explorer only) + passive artifact discovery
        if self.state["current_phase"] == "explorer":
            self._on_room_enter(target_room)
        else:
            # Steward still gets passive artifact discovery
            self._check_passive_artifact_discovery(target_room)

            # Social compels on skerry room entry (steward phase)
            if target_room.zone == "skerry" and not self.in_compel:
                from engine.social import check_social_compel, mark_social_compel_used
                social_compel = check_social_compel(self)
                if social_compel:
                    mark_social_compel_used(self, social_compel["aspect"])
                    self._present_compel(social_compel)
                    return

        # World seed flavor message occasionally (skerry only — not useful mid-exploration)
        room = self.current_room()
        if room and room.zone == "skerry" and not self.in_combat and not self.in_compel and random.random() < 0.3:
            print()
            display.seed_speak(self.seed.communicate(self.seed_name))

    def _check_passive_artifact_discovery(self, room):
        """Passive Notice check for undiscovered artifacts on room entry.

        Works for both explorer and steward — uses current character's Notice skill.
        """
        char = self.current_character()
        for art_id, art in self._artifacts_in_room(room.id):
            if art_id in self.state.get("artifacts_status", {}):
                continue
            dc = art.get("notice_dc", 2)
            notice_val = char.get_skill("Notice")
            total, shifts, dice_result = dice.skill_check(notice_val, dc)
            if shifts >= 0:
                print()
                display.header(art["name"])
                display.narrate(self.sub(art.get("discovery_text", art["description"])))
                self.state.setdefault("artifacts_status", {})[art_id] = "discovered"
                self._log_event("artifact_noticed", comic_weight=3,
                                artifact_id=art_id, artifact_name=art["name"])
            else:
                hint = art.get("hint_sensory")
                if hint:
                    print()
                    display.narrate(f"  You notice {hint}.")
                    display.info("  SCAVENGE to search the room.")

    def _on_room_enter(self, room):
        """Check for hazards and aggressive enemies when entering a room."""
        # Environmental compels (burning biodome, etc.)
        from engine.quest import check_fire_compel
        fire_compel = check_fire_compel(self)
        if fire_compel:
            self._present_compel(fire_compel, environmental=True)
            return  # don't also trigger enemy ambush in a burning room

        # Passive artifact discovery — Notice check
        self._check_passive_artifact_discovery(room)

        if not room.enemies:
            return

        for enemy_id in room.enemies:
            enemy_data = self.enemies_db.get(enemy_id)
            if not enemy_data or not enemy_data.get("aggressive"):
                continue

            # Aggressive enemy — initiative roll: enemy Notice vs player Notice
            enemy_notice = enemy_data["skills"].get("Notice", 0)
            invoke_bonus = self._consume_invoke_bonus(skill="Notice")
            player_notice = self.explorer.get_skill("Notice") + invoke_bonus
            atk_total, def_total, shifts, _, _ = dice.opposed_roll(enemy_notice, player_notice)

            if shifts >= 0:
                # Enemy wins initiative — gets a free strike
                print()
                display.warning(f"  {enemy_data['name']} lunges at you!")
                self._log_event("ambush", comic_weight=3,
                                enemy=enemy_data.get("name", enemy_id),
                                enemy_id=enemy_id, initiative="enemy")
                self._start_combat(enemy_id)

                enemy_fight = enemy_data["skills"].get("Fight", 1)
                player_fight = self.explorer.get_skill("Fight")
                atk_total, def_total, hit_shifts, atk_dice, def_dice = dice.opposed_roll(enemy_fight, player_fight)

                print(f"  {enemy_data['name']}: {dice.roll_description(atk_dice, enemy_fight, 'Fight')}")
                print(f"  {self.explorer.name}: {dice.roll_description(def_dice, player_fight, 'Fight')}")

                if hit_shifts > 0:
                    display.warning(f"  Ambush! {enemy_data['name']} hits for {hit_shifts} shifts!")
                    taken_out, _ = self.explorer.apply_damage(hit_shifts)
                    if taken_out:
                        display.error(f"\n  ═══ {self.explorer.name.upper()} IS TAKEN OUT! ═══")
                        display.narrate(f"  {self.seed_name} reaches across the void...")
                        self._seed_extraction()
                        return
                    severe_taken = False
                    for sev in ["mild", "moderate", "severe"]:
                        for i, entry in enumerate(self.explorer.consequences.get(sev, [])):
                            if entry.get("text") == "Pending":
                                self.combat_consequences_taken += 1
                                con_text = f"Ambushed by {enemy_data['name']}"
                                entry["text"] = con_text
                                self._record_consequence("explorer", sev, i, con_text)
                                self._log_event("consequence_taken", comic_weight=4,
                                                severity=sev, description=con_text,
                                                source=enemy_data.get("name", "unknown"))
                                if sev == "severe":
                                    severe_taken = True
                    if severe_taken:
                        display.error(f"  The wound is too deep. {self.seed_name} won't let you stay.")
                        display.narrate(f"  {self.seed_name} reaches across the void...")
                        for entry in self.explorer.consequences.get("severe", []):
                            if entry.get("text") and not entry.get("greyed"):
                                entry["greyed"] = True
                        self._seed_extraction()
                        return
                    stress_str = "".join("[X]" if s else "[ ]" for s in self.explorer.stress)
                    display.info(f"  Stress: {stress_str}")
                else:
                    display.narrate(f"  You dodge the ambush! {enemy_data['name']} snarls.")

                display.info(f"  You're locked in combat with {enemy_data['name']}!")
                return
            else:
                # Player wins initiative — they noticed it first
                self._start_combat(enemy_id)
                display.warning(f"  {enemy_data['name']} tenses, ready to spring!")
                display.info("  You have the initiative. ATTACK or EXPLOIT to act first.")
                return
