"""Examine domain — look, ih, status, check, probe, scavenge, map, quests."""

import random

from engine import display, dice, aspects, map_renderer, farming, masterwork
from engine.aspects import normalize_aspect


# The first word group in each row names what IH lists. Keep the same
# details available in worlds saved before the scenery was added.
_WHITE_STEPS = {
    "ws_shore": (
        (("wave", "waves", "sea", "sand"), "The wave stops short. A line of wet sand hangs over the dark."),
        (("goat bell", "bell", "hill"), "The bell rings twice. High on the hill, a bush shakes."),
        (("white steps", "steps", "stairs"), "Small hoof marks lead up the steps. None lead down."),
    ),
    "ws_loft": (
        (("straps", "strap", "wall"), "One set fits your arms. The small set would fit a child."),
        (("bench", "work bench"), "Two hand prints mark the dust. One is half the size of yours."),
        (("wax", "trail", "trail of wax", "stone", "sunlit stone"), "A drop of wax turns soft in the sun."),
        (("roof", "open roof", "sky"), "There is no roof. A lone gull turns in the blue."),
        (("steps", "white steps", "stairs"), "The steps wind down to the sea."),
    ),
}


class ExamineMixin:
    """Mixin providing examination and information commands for the Game class."""

    def _inspect_scenery(self, room, target):
        if self._salt_pool(target):
            return True
        if room:
            word = target.removeprefix("at ").removeprefix("the ")
            for names, detail in _WHITE_STEPS.get(room.id, ()):
                if word in names:
                    display.narrate(detail)
                    return True
        return False

    def cmd_look(self, args):
        room = self.current_room()
        if not room:
            display.error("You're nowhere. That's concerning.")
            return

        if not args:
            display.display_room(room, self.game_context())
            return

        self._examine_target(" ".join(args))

    def _examine_target(self, target):
        """Shared logic for examining a specific thing — used by LOOK <thing> and IH <thing>."""
        room = self.current_room()
        if not room:
            display.error("You're nowhere. That's concerning.")
            return

        if self._inspect_scenery(room, target):
            return

        # Examine self
        if target in ("self", "me", "myself"):
            char = self.current_character()
            display.display_self(char, self.items_db, self.artifacts_db)
            return

        # Look at NPC
        npc_id, npc = self._find_entity(room.npcs, target, self.npcs_db)
        if npc:
            display.header(npc["name"])
            raw_hc = npc.get("aspects", {}).get("high_concept", "")
            hc_text, _ = normalize_aspect(raw_hc) if raw_hc else ("", [])
            display.narrate(f"  {hc_text}")
            if npc.get("recruited"):
                display.info(f"  Loyalty: {npc.get('loyalty', 0)}/10  Mood: {npc.get('mood', 'unknown')}")
                assignment = npc.get("assignment", "idle")
                display.info(f"  Assignment: {assignment}")
            return

        # Look at inactive agent
        agent_id, agent = self._find_agent_in_room(target, room.id)
        if agent:
            display.header(agent["name"])
            display.narrate(f"  {agent['name']} — the {agent['role']}. {self.seed_name}'s tendril")
            display.narrate(f"  around them is dim but present, waiting.")
            return

        # Look at enemy
        enemy_id, enemy = self._find_entity(room.enemies, target, self.enemies_db)
        if enemy:
            display.header(enemy["name"])
            display.narrate(f"  {enemy.get('description', '')}")
            aspects_list = ", ".join(display.aspect_text(a) for a in enemy.get("aspects", []))
            if aspects_list:
                print(f"  Aspects: {aspects_list}")
            return

        # Look at artifact at this location
        for art_id, art in self._artifacts_in_room(room.id):
            if target in art.get("name", "").lower() or target == art_id or target in art.get("hint_sensory", "").lower():
                display.header(art["name"])
                display.narrate(f"  {art.get('description', '')}")
                if art.get("aspects"):
                    aspects_list = ", ".join(display.aspect_text(a) for a in art["aspects"])
                    print(f"  Aspects: {aspects_list}")
                return

        # Look at specimen in room
        for item_id in room.items:
            spec = self.specimens_db.get(item_id)
            if spec and (target in spec["name"].lower() or target == item_id):
                display.header(spec["name"])
                display.narrate(f"  {spec.get('description', '')}")
                display.info(f"  Type: {spec['specimen_type']} | Family: {spec['family']}")
                return

        # Look at item in room
        item_id, item = self._find_entity(room.items, target, self.items_db)
        if item:
            name = masterwork.get_display_name(item_id, self.items_db)
            display.header(name)
            if masterwork.is_masterwork(item_id) and item.get("masterwork_desc"):
                display.narrate(f"  {item['masterwork_desc']}")
            else:
                display.narrate(f"  {item.get('description', '')}")
            return

        # Look at room feature (interactable objects — roots, consoles, etc.)
        for feature in room.features:
            if target in feature.get("keywords", []) or target in feature.get("name", "").lower():
                display.header(feature["name"])
                display.narrate(f"  {feature['description']}")
                return

        # Look at specimen in inventory
        char = self.current_character()
        for item_id in char.inventory:
            spec = self.specimens_db.get(item_id)
            if spec and (target in spec["name"].lower() or target == item_id):
                display.header(spec["name"])
                display.narrate(f"  {spec.get('description', '')}")
                display.info(f"  Type: {spec['specimen_type']} | Family: {spec['family']}")
                return

        # Look at artifact in inventory
        art_id, art = self._find_entity(char.inventory, target, self.artifacts_db)
        if art:
            display.header(art["name"])
            display.narrate(f"  {art.get('description', '')}")
            if art.get("aspects"):
                aspects_list = ", ".join(display.aspect_text(a) for a in art["aspects"])
                print(f"  Aspects: {aspects_list}")
            if self.state["artifacts_status"].get(art_id) == "kept" and art.get("stat_bonuses"):
                bonuses = ", ".join(f"+{v} {k}" for k, v in art["stat_bonuses"].items())
                display.info(f"  Bonuses: {bonuses}")
            return

        # Look at item in inventory
        item_id, item = self._find_entity(char.inventory, target, self.items_db)
        if item:
            name = masterwork.get_display_name(item_id, self.items_db)
            display.header(name)
            if masterwork.is_masterwork(item_id) and item.get("masterwork_desc"):
                display.narrate(f"  {item['masterwork_desc']}")
            else:
                display.narrate(f"  {item.get('description', '')}")
            if item.get("stat_bonuses"):
                bonuses = ", ".join(f"+{v} {k}" for k, v in item["stat_bonuses"].items())
                display.info(f"  Bonuses (if kept): {bonuses}")
            display.info(f"  Mote value (if fed): {item.get('mote_value', 1)}")
            return

        # Look at worn items
        worn_ids = [wid for wid in char.worn.values() if wid is not None]
        art_id, art = self._find_entity(worn_ids, target, self.artifacts_db)
        if art:
            display.header(art["name"])
            display.narrate(f"  {art.get('description', '')}")
            if art.get("aspects"):
                aspects_list = ", ".join(display.aspect_text(a) for a in art["aspects"])
                print(f"  Aspects: {aspects_list}")
            if self.state["artifacts_status"].get(art_id) == "kept" and art.get("stat_bonuses"):
                bonuses = ", ".join(f"+{v} {k}" for k, v in art["stat_bonuses"].items())
                display.info(f"  Bonuses: {bonuses}")
            return
        item_id, item = self._find_entity(worn_ids, target, self.items_db)
        if item:
            display.header(item["name"])
            display.narrate(f"  {item.get('description', '')}")
            return

        # Look at aspect (zone + room)
        zone_aspect = self._get_zone_aspect(room)
        if zone_aspect:
            za_text, _ = normalize_aspect(zone_aspect)
            if target in za_text.lower():
                print(f"  {display.aspect_text(za_text)} — a zone aspect that can be invoked in rolls.")
                return
        for aspect in room.aspects:
            a_text, _ = normalize_aspect(aspect)
            if target in a_text.lower():
                print(f"  {display.aspect_text(a_text)} — a room aspect that can be invoked in rolls.")
                return

        display.narrate(f"You don't see '{target}' here.")

    def cmd_ih(self, args):
        """IH — focused list of interactable room contents, or examine a target."""
        room = self.current_room()
        if not room:
            display.error("You're nowhere. That's concerning.")
            return

        if args:
            self._examine_target(" ".join(args))
            return

        # No args — show focused list of interactable things (no room desc, no exits)
        has_contents = False

        if room.id in _WHITE_STEPS:
            sights = [names[0] for names, _ in _WHITE_STEPS[room.id]]
            if room.id == "ws_shore":
                sights.extend(["pool", "net"])
                if not self.state.get("basket_raised"):
                    sights.extend(["basket", "loop"])
            display.narrate("  " + ", ".join(sights))
            has_contents = True

        # Items (including specimens and masterwork)
        if room.items:
            for item_id in room.items:
                if masterwork.is_masterwork(item_id):
                    mw_name = masterwork.get_display_name(item_id, self.items_db)
                    print(f"  {display.BRIGHT_WHITE}{display.BOLD}{mw_name}{display.RESET}")
                elif item_id in self.items_db:
                    print(f"  {display.item_name(self.items_db[item_id]['name'])}")
                elif item_id in self.specimens_db:
                    spec = self.specimens_db[item_id]
                    print(f"  {display.BRIGHT_GREEN}{spec['name']}{display.RESET} {display.DIM}(specimen){display.RESET}")
                else:
                    print(f"  {display.item_name(item_id.replace('_', ' ').title())}")
                has_contents = True

        # NPCs
        for npc_id in room.npcs:
            npc = self.npcs_db.get(npc_id, {})
            name = npc.get("name", npc_id.replace("_", " ").title())
            print(f"  {display.npc_name(name)} is here.")
            has_contents = True

        # Inactive agents
        for agent_id, agent_data in self.agents_db.items():
            if agent_data.get("location") == room.id:
                print(f"  {display.npc_name(agent_data['name'])} is here.")
                has_contents = True

        # Artifacts in this room
        for art_id, art in self._artifacts_in_room(room.id):
            status = self.state.get("artifacts_status", {}).get(art_id)
            if status == "discovered":
                print(f"  {display.BRIGHT_WHITE}{display.BOLD}{art['name']}{display.RESET} {display.DIM}(artifact){display.RESET}")
            else:
                hint = art.get("hint_sensory", "something unusual")
                print(f"  {display.DIM}You notice {hint}.{display.RESET}")
            has_contents = True

        # Room features (interactable objects — not pickupable)
        for feature in room.features:
            print(f"  {display.aspect_text(feature['name'])} {display.DIM}(built-in){display.RESET}")
            has_contents = True

        if not has_contents:
            display.narrate("Nothing of interest here.")

    def cmd_status(self, args):
        char = self.current_character()
        phase = self.state.get("current_phase", "explorer")
        char_key = "explorer" if phase == "explorer" else "steward"
        display.display_character_sheet(char, char_key=char_key,
                                        consequence_meta=self.state.get("consequence_meta", {}))
        print()
        display.display_seed(self.seed.to_dict(), name=self.seed_name)

    def cmd_check(self, args):
        if not args:
            display.error(f"Check what? Try CHECK SEED, CHECK <npc name>, CHECK SKERRY, CHECK BEACONS, or CHECK STORES.")
            return

        target = " ".join(args).lower()

        if target == "stores":
            if not self.skerry.has_structure("storehouse"):
                if not self.skerry.food_stores:
                    display.error("You have no food stored yet.")
                    return
                display.header("Food at home")
                for batch in self.skerry.food_stores:
                    name = batch.get("name") or batch["item_id"].replace("_", " ")
                    print(f"  {name} x{batch['quantity']}")
                return
            population = 2 + len(self.state.get("recruited_npcs", []))
            display.display_food_stores(self.skerry.food_stores, population, self.state["day"])
            return

        if target == "vault":
            if not self.skerry.has_structure("storehouse"):
                display.error("No storehouse built yet. Build one to access the seed vault.")
                return
            display.display_seed_vault(self.skerry.seed_vault)
            return

        if target in ("seed", "tuft", self.seed_name.lower()):
            display.header(f"{self.seed_name} — The World Seed")
            display.display_seed(self.seed.to_dict(), name=self.seed_name)
            print(f"  Aspects: {', '.join(display.aspect_text(a) for a in self.seed.aspects)}")
            stress_str = "".join("[X]" if s else "[ ]" for s in self.seed.stress)
            print(f"  Stress: {stress_str}")
            print(f"  Alive: {'Yes' if self.seed.alive else 'NO — GAME OVER'}")
            print()
            display.seed_speak(self.seed.communicate(self.seed_name))
            return

        if target == "workshop":
            workshop = self.skerry.get_room("skerry_workshop")
            if not workshop:
                display.error("No workshop built yet.")
                return
            display.header("Workshop")
            tool_bonus = 1 + workshop.tool_level
            print(f"  Tool Level: {workshop.tool_level}/3")
            print(f"  Crafts bonus: +{tool_bonus} (base +1, tools +{workshop.tool_level})")
            # Show workshop-only recipes
            workshop_recipes = [r for r in self.recipes_db.values()
                                if r.get("requires_room") == "skerry_workshop"]
            if workshop_recipes:
                names = [r["name"] for r in workshop_recipes]
                print(f"  Workshop-only recipes: {', '.join(names)}")
            # Show queue
            queue = self.state.get("workshop_queue", [])
            if queue:
                queue_names = [self.recipes_db.get(rid, {}).get("name", rid) for rid in queue]
                print(f"  Craft queue: {', '.join(queue_names)}")
            else:
                print(f"  Craft queue: {display.DIM}empty (use QUEUE <recipe> to add){display.RESET}")
            # Show items in workshop
            if workshop.items:
                from collections import Counter
                counts = Counter(workshop.items)
                mat_parts = []
                for item_id, count in counts.items():
                    name = self.items_db.get(item_id, {}).get("name", item_id.replace("_", " ").title())
                    mat_parts.append(f"{count}x {name}")
                print(f"  Materials on hand: {', '.join(mat_parts)}")
            return

        if target in ("shelter", "barracks", "commons"):
            shelter = self.skerry.get_room("skerry_shelter")
            if not shelter:
                display.error("No shelter exists.")
                return
            display.header(shelter.name)
            tier_names = {0: "Basic Shelter", 1: "Barracks", 2: "Commons"}
            tier_label = tier_names.get(shelter.shelter_level, "Basic Shelter")
            print(f"  Tier: {tier_label} (Level {shelter.shelter_level}/2)")
            print(f"  Beds: {shelter.barracks_spaces}  |  Max workers: {shelter.max_workers}")
            from commands.building import BuildingMixin
            shelter_tiers = BuildingMixin.UPGRADE_TIERS.get("shelter", {})
            next_tier = shelter_tiers.get("tiers", {}).get(shelter.shelter_level)
            if next_tier:
                cost_str = ", ".join(f"{v}x {self.items_db.get(k, {}).get('name', k)}"
                                    for k, v in next_tier["cost"].items())
                apply_info = next_tier.get("apply", {})
                beds = apply_info.get("barracks_spaces", shelter.barracks_spaces)
                print(f"  Next upgrade: {next_tier['name']} ({beds} beds) — needs: {cost_str} ({next_tier['skill']} DC {next_tier['dc']})")
            else:
                print(f"  {display.DIM}Fully upgraded.{display.RESET}")
            return

        if target in ("junkyard", "salvage yard", "reclamation hub", "salvage"):
            junkyard = self.skerry.get_room("skerry_junkyard")
            if not junkyard:
                display.error("No junkyard exists.")
                return
            display.header(junkyard.name)
            tier_names = {0: "Junkyard", 1: "Salvage Yard", 2: "Reclamation Hub"}
            tier_label = tier_names.get(junkyard.salvage_level, "Junkyard")
            print(f"  Tier: {tier_label} (Level {junkyard.salvage_level}/2)")
            salvage_bonus = junkyard.salvage_level
            if salvage_bonus > 0:
                print(f"  Salvage bonus: +{salvage_bonus}")
            print(f"  Max workers: {junkyard.max_workers}")
            from commands.building import BuildingMixin
            junk_tiers = BuildingMixin.UPGRADE_TIERS.get("junkyard", {})
            next_tier = junk_tiers.get("tiers", {}).get(junkyard.salvage_level)
            if next_tier:
                cost_str = ", ".join(f"{v}x {self.items_db.get(k, {}).get('name', k)}"
                                    for k, v in next_tier["cost"].items())
                print(f"  Next upgrade: {next_tier['name']} — needs: {cost_str} ({next_tier['skill']} DC {next_tier['dc']})")
            else:
                print(f"  {display.DIM}Fully upgraded.{display.RESET}")
            # Show items in junkyard
            if junkyard.items:
                from collections import Counter
                counts = Counter(junkyard.items)
                mat_parts = []
                for item_id, count in counts.items():
                    name = self.items_db.get(item_id, {}).get("name", item_id.replace("_", " ").title())
                    mat_parts.append(f"{count}x {name}")
                print(f"  Materials on hand: {', '.join(mat_parts)}")
            return

        if target in ("apothecary", "infirmary", "hospital"):
            healing_room = self.skerry.get_room("skerry_apothecary")
            if not healing_room:
                display.error("No apothecary built yet.")
                return
            display.header(healing_room.name)
            tier_names = {0: "Apothecary", 1: "Infirmary", 2: "Hospital"}
            tier_label = tier_names.get(healing_room.healing_level, "Apothecary")
            heal_bonus = healing_room.healing_level
            print(f"  Tier: {tier_label} (Level {healing_room.healing_level}/2)")
            print(f"  Lore bonus: +{heal_bonus}")
            # Show what this tier enables
            tier_perks = {
                0: "Bandage-brewing, basic wound tending.",
                1: "Poultice preparation, mild injuries heal faster, +1 Lore bonus.",
                2: "Surgical care for severe injuries, -1 treatment DC, +2 Lore bonus.",
            }
            print(f"  Capabilities: {tier_perks.get(healing_room.healing_level, '')}")
            # Show upgrade info
            from commands.building import BuildingMixin
            apoth_tiers = BuildingMixin.UPGRADE_TIERS.get("apothecary", {})
            next_tier = apoth_tiers.get("tiers", {}).get(healing_room.healing_level)
            if next_tier:
                cost_str = ", ".join(f"{v}x {self.items_db.get(k, {}).get('name', k)}"
                                    for k, v in next_tier["cost"].items())
                print(f"  Next upgrade: {next_tier['name']} — needs: {cost_str} ({next_tier['skill']} DC {next_tier['dc']})")
            else:
                print(f"  {display.DIM}Fully upgraded.{display.RESET}")
            # Show apothecary-only recipes
            apoth_recipes = [r for r in self.recipes_db.values()
                             if r.get("requires_room") == "skerry_apothecary"]
            if apoth_recipes:
                names = [r["name"] for r in apoth_recipes]
                print(f"  Apothecary recipes: {', '.join(names)}")
            # Show items in room
            if healing_room.items:
                from collections import Counter
                counts = Counter(healing_room.items)
                mat_parts = []
                for item_id, count in counts.items():
                    name = self.items_db.get(item_id, {}).get("name", item_id.replace("_", " ").title())
                    mat_parts.append(f"{count}x {name}")
                print(f"  Supplies on hand: {', '.join(mat_parts)}")
            return

        if target == "skerry":
            display.header("Skerry Status")
            cap = self.skerry.population_cap()
            current = 2 + len(self.state.get("recruited_npcs", []))
            print(f"  Population: {current}/{cap}")
            print()
            for room in self.skerry.get_all_rooms():
                print(f"  {display.npc_name(room.name)}")
                if room.role:
                    # Who lives here
                    settled_npcs = [n for n in self.npcs_db.values()
                                    if n.get("recruited") and n.get("settled_room") == room.id]
                    settled_labels = [f"{n['name']} ({n.get('mood', 'content')})" for n in settled_npcs]
                    # Explorer and steward live in the basic shelter
                    if room.id == "skerry_shelter":
                        settled_labels = [self.explorer.name, self.steward.name] + settled_labels
                    beds = f"{len(settled_labels)}/{room.max_workers}"
                    if settled_labels:
                        print(f"    {display.DIM}Residents:{display.RESET} {', '.join(settled_labels)} {display.DIM}({beds}){display.RESET}")
                    else:
                        print(f"    {display.DIM}Residents: — ({beds} beds){display.RESET}")
                    # Who's working on this room's task
                    task_for_role = self._role_to_task(room.role)
                    worker_npcs = [n for n in self.npcs_db.values()
                                   if n.get("recruited") and n.get("assignment") == task_for_role]
                    worker_labels = [f"{n['name']} ({n.get('mood', 'content')})" for n in worker_npcs]
                    if worker_labels:
                        print(f"    {display.DIM}Working:{display.RESET}   {', '.join(worker_labels)}")
                    else:
                        print(f"    {display.DIM}Working:   —{display.RESET}")
                elif room.id == "skerry_landing":
                    node_count = sum(1 for dest in room.exits.values()
                                     if not dest.startswith("skerry_"))
                    print(f"    {display.DIM}{node_count} node{'s' if node_count != 1 else ''} within sensing distance{display.RESET}")
                else:
                    print(f"    {display.DIM}—{display.RESET}")

            # Show unsettled NPCs
            unsettled = [n for n in self.npcs_db.values()
                         if n.get("recruited") and not n.get("settled_room")]
            if unsettled:
                labels = [f"{n['name']} ({n.get('mood', 'content')})" for n in unsettled]
                print(f"\n  {display.BRIGHT_YELLOW}Unsettled:{display.RESET} {', '.join(labels)}")
                print(f"  {display.DIM}Use SETTLE <name> IN <room> to assign them a bed.{display.RESET}")

            # Show idle NPCs
            idle = [n for n in self.npcs_db.values()
                    if n.get("recruited") and n.get("assignment", "idle") == "idle"]
            if idle:
                labels = [f"{n['name']} ({n.get('mood', 'content')})" for n in idle]
                print(f"\n  {display.BRIGHT_YELLOW}Idle:{display.RESET} {', '.join(labels)}")
                print(f"  {display.DIM}Use ASSIGN <name> <task> to put them to work.{display.RESET}")

            # Buildable and upgradable structures (shared helper in BuildingMixin)
            self._display_buildable_structures()
            return

        if target in ("beacons", "beacon"):
            beacons = self.state.get("beacons", {})
            capacity = self.seed.max_beacons
            print(f"\n{display.BOLD}Beacons{display.RESET}  ({len(beacons)}/{capacity})")
            print()
            if beacons:
                for zone_id, room_id in beacons.items():
                    zone_name = self._get_zone_display_name(zone_id)
                    print(f"  {display.BRIGHT_CYAN}\u25c6{display.RESET} {zone_name}")
            else:
                print(f"  {display.DIM}No beacons placed.{display.RESET}")
            print()
            if capacity == 0:
                display.info(f"  {self.seed_name} can't sustain beacons yet.")
            elif len(beacons) < capacity:
                display.info(f"  {capacity - len(beacons)} beacon slot(s) available. Craft Signal Beacons and PLACE them in cleared zones.")
            return

        # Check NPC
        npc_id, npc = self._find_in_db(target, self.npcs_db)
        if npc:
            display.header(npc["name"])
            npc_hc, _ = normalize_aspect(npc['aspects']['high_concept'])
            display.narrate(f"  {npc_hc}")
            if npc.get("recruited"):
                display.info(f"  Loyalty: {npc.get('loyalty', 0)}/10")
                display.info(f"  Mood: {npc.get('mood', 'unknown')}")
                display.info(f"  Assignment: {npc.get('assignment', 'idle')}")
                settled_room_id = npc.get("settled_room")
                if settled_room_id:
                    sr = self.skerry.get_room(settled_room_id)
                    display.info(f"  Settled in: {sr.name if sr else settled_room_id}")
                else:
                    display.info(f"  Settled in: nowhere (unsettled)")
                house_level = npc.get("house_level", 0)
                house_names = {0: "none", 1: "tent", 2: "proper house"}
                display.info(f"  Housing: {house_names.get(house_level, 'unknown')}")
            else:
                display.info(f"  Location: {npc.get('location', 'unknown')}")
                display.info(f"  Not yet recruited")
            return

        # Check inactive agent
        room = self.current_room()
        agent_id, agent = self._find_agent_in_room(target, room.id if room else "")
        if agent:
            role = agent.get("role", "")
            char = self.explorer if role == "explorer" else self.steward
            ck = "explorer" if role == "explorer" else "steward"
            display.display_character_sheet(char, char_key=ck,
                                            consequence_meta=self.state.get("consequence_meta", {}))
            return

        display.narrate(f"You don't know anything about '{target}'.")

    def cmd_probe(self, args):
        if not args:
            display.error("Probe what? Specify an item or object to examine.")
            return

        target = " ".join(args).lower()
        room = self.current_room()

        if self._inspect_scenery(room, target):
            return

        # Check artifacts at this location
        for art_id, art in self._artifacts_in_room(room.id):
            if target in art.get("name", "").lower() or target == art_id or target in art.get("hint_sensory", "").lower():
                if art_id not in self.state.get("artifacts_status", {}):
                    # Undiscovered — can't PROBE what you haven't noticed
                    display.narrate("You sense something here, but you'd need to SCAVENGE the room to find it.")
                else:
                    display.header(art["name"])
                    display.narrate(self.sub(art["description"]))
                return

        # Check garden plots (PROBE PLOT 1, PROBE PLOT 2, etc.)
        if target.startswith("plot"):
            plot_num = target.replace("plot", "").strip()
            try:
                plot_id = int(plot_num)
                plot = self.skerry.get_plot(plot_id)
                if plot and plot.get("plant"):
                    display.display_probe_plant(plot["plant"], plot_id)
                    return
                elif plot:
                    display.info(f"  Plot {plot_id} is empty.")
                    return
            except (ValueError, TypeError):
                pass

        # Check specimens in room
        phase = self.state["current_phase"]
        for item_id in room.items:
            spec = self.specimens_db.get(item_id)
            if spec and (target in spec["name"].lower() or target == item_id):
                if phase == "steward":
                    display.display_probe_specimen(spec)
                else:
                    display.header(spec["name"])
                    display.narrate(f"  {spec.get('description', '')}")
                    display.info(f"  Type: {spec['specimen_type']} | Family: {spec['family']}")
                return

        # Check specimens in inventory
        char = self.current_character()
        for item_id in char.inventory:
            spec = self.specimens_db.get(item_id)
            if spec and (target in spec["name"].lower() or target == item_id):
                if phase == "steward":
                    display.display_probe_specimen(spec)
                else:
                    display.header(spec["name"])
                    display.narrate(f"  {spec.get('description', '')}")
                    display.info(f"  Type: {spec['specimen_type']} | Family: {spec['family']}")
                return

        # Check items in room
        item_id, item = self._find_entity(room.items, target, self.items_db)
        if item:
            name = masterwork.get_display_name(item_id, self.items_db)
            display.header(name)
            if masterwork.is_masterwork(item_id) and item.get("masterwork_desc"):
                display.narrate(self.sub(item["masterwork_desc"]))
            else:
                display.narrate(self.sub(item["description"]))
            display.info(f"  Mote value: {item.get('mote_value', 1)}")
            return

        # Check inventory items
        inv_item_id, inv_item = self._find_entity(list(char.inventory), target, self.items_db)
        if inv_item:
            name = masterwork.get_display_name(inv_item_id, self.items_db)
            display.header(name)
            if masterwork.is_masterwork(inv_item_id) and inv_item.get("masterwork_desc"):
                display.narrate(self.sub(inv_item["masterwork_desc"]))
            else:
                display.narrate(self.sub(inv_item["description"]))
            if inv_item.get("aspects"):
                for a in inv_item["aspects"]:
                    print(f"    {display.aspect_text(a)}")
            if inv_item.get("type"):
                display.info(f"  Type: {inv_item['type']}")
            if inv_item.get("mote_value"):
                display.info(f"  Mote value: {inv_item['mote_value']}")
            if inv_item.get("stat_bonuses"):
                bonuses = ", ".join(f"+{v} {k}" for k, v in inv_item["stat_bonuses"].items())
                display.info(f"  Bonuses: {bonuses}")
            return

        # Check inventory artifacts
        for art_id in char.inventory:
            art = self.artifacts_db.get(art_id)
            if art and (target in art.get("name", "").lower() or target == art_id):
                display.header(art["name"])
                display.narrate(self.sub(art["description"]))
                if art.get("aspects"):
                    for a in art["aspects"]:
                        print(f"    {display.aspect_text(a)}")
                if self.state["artifacts_status"].get(art_id) == "kept" and art.get("stat_bonuses"):
                    bonuses = ", ".join(f"+{v} {k}" for k, v in art["stat_bonuses"].items())
                    display.info(f"  Keep bonuses: {bonuses}")
                return

        # Check enemies in room
        enemy_id, enemy = self._find_entity(room.enemies, target, self.enemies_db)
        if enemy:
            display.header(enemy["name"])
            display.narrate(self.sub(enemy.get("description", "A hostile creature.")))
            if enemy.get("aspects"):
                for a in enemy["aspects"]:
                    print(f"    {display.aspect_text(a)}")
            if enemy.get("skills"):
                skills_str = ", ".join(f"{k} {v}" for k, v in enemy["skills"].items())
                display.info(f"  Skills: {skills_str}")
            return

        # Check NPCs in room + followers
        npc_pool = list(room.npcs)
        for npc_id in self.state.get("recruited_npcs", []):
            npc = self.npcs_db.get(npc_id, {})
            if npc.get("following") and npc_id not in npc_pool:
                npc_pool.append(npc_id)
        npc_id, npc = self._find_entity(npc_pool, target, self.npcs_db)
        if npc:
            display.header(npc["name"])
            display.narrate(self.sub(npc.get("description", "You see nothing unusual.")))
            npc_aspects = aspects._flatten_npc_aspects(npc)
            if npc_aspects:
                for a in npc_aspects:
                    print(f"    {display.aspect_text(a)}")
            if npc.get("skills"):
                skills_str = ", ".join(f"{k} {v}" for k, v in npc["skills"].items())
                display.info(f"  Skills: {skills_str}")
            return

        # Check inactive player character (e.g., Miria when playing Sevarik)
        agent_id, agent = self._find_agent_in_room(target, room.id if room else "")
        if agent:
            role = agent.get("role", "")
            char = self.explorer if role == "explorer" else self.steward
            ck = "explorer" if role == "explorer" else "steward"
            display.display_character_sheet(char, char_key=ck,
                                            consequence_meta=self.state.get("consequence_meta", {}))
            return

        display.narrate(f"Nothing called '{target}' to probe here.")

    def cmd_scavenge(self, args):
        if self.state["current_phase"] == "steward":
            room = self.current_room()
            beacons = self.state.get("beacons", {})
            in_junkyard = room and room.id == "skerry_junkyard"
            in_beaconed = room and room.zone in beacons
            if not in_junkyard and not in_beaconed:
                self._wrong_phase_narrate("explorer", "scavenge")
                return
            # Steward can scavenge in junkyard or beaconed zones
        room = self.current_room()
        if room.has_enemies():
            enemy_id = room.enemies[0]
            enemy_name = self.enemies_db.get(enemy_id, {}).get("name", "something")
            display.narrate(f"You start rummaging through the debris — and the {enemy_name}")
            display.narrate("takes the opening.")
            print()
            self._start_combat(enemy_id)
            self._enemy_turn()
            return

        # Scaling difficulty: each scavenge in a room raises the DC by 1
        scavenge_counts = self.state.setdefault("scavenge_counts", {})
        times_searched = scavenge_counts.get(room.id, 0)
        difficulty = 1 + times_searched

        char = self.current_character()
        invoke_bonus = self._consume_invoke_bonus(skill="Investigate")
        skill_val = char.get_skill("Investigate") + invoke_bonus
        total, shifts, dice_result = dice.skill_check(skill_val, difficulty)

        label = f"Investigate+{invoke_bonus}" if invoke_bonus else "Investigate"
        if times_searched > 0:
            display.info(f"  You've searched here {times_searched} time{'s' if times_searched != 1 else ''} before. (DC {difficulty})")
        print(f"  Investigate: {dice.roll_description(dice_result, skill_val, label)} vs DC {difficulty}")

        scavenge_counts[room.id] = times_searched + 1

        if shifts >= 0:
            # Find something from the zone's scavenge pool
            zone_id = room.zone
            zone = self.state["zones"].get(zone_id, {})
            possible_loot = zone.get("scavenge_pool", ["metal_scraps", "torn_fabric", "wire"])

            found = random.choice(possible_loot)
            # Look up name from items_db OR specimens_db
            item_info = self.items_db.get(found, {})
            specimen_info = self.specimens_db.get(found)
            found_name = specimen_info["name"] if specimen_info else item_info.get("name", found)
            found_suffix = " (specimen)" if specimen_info else ""

            if self._can_take_item(char, found, allow_overflow=False):
                char.add_to_inventory(found)
                display.success(f"  Found: {found_name}!{found_suffix}")
            else:
                room.add_item(found)
                display.success(f"  Found: {found_name}!{found_suffix}")
                display.narrate("  But your pack is full. You set it on the ground.")

            if shifts >= 3:  # Succeed with style
                bonus = random.choice(possible_loot)
                bonus_info = self.items_db.get(bonus, {})
                bonus_spec = self.specimens_db.get(bonus)
                bonus_name = bonus_spec["name"] if bonus_spec else bonus_info.get("name", bonus)
                bonus_suffix = " (specimen)" if bonus_spec else ""

                if self._can_take_item(char, bonus, allow_overflow=False):
                    char.add_to_inventory(bonus)
                    display.success(f"  Excellent work! Also found: {bonus_name}!{bonus_suffix}")
                else:
                    room.add_item(bonus)
                    display.success(f"  Excellent work! Also found: {bonus_name}!{bonus_suffix}")
                    display.narrate("  But you can't carry any more. You set it on the ground.")

            self._log_event("scavenge_success", comic_weight=2,
                            item_found=found,
                            item_name=specimen_info["name"] if specimen_info else item_info.get("name", found),
                            zone=zone_id)
        else:
            display.narrate("  You search carefully but find nothing useful this time.")

        # Also check for undiscovered artifacts while searching
        self._scavenge_artifact_check(room, char)

    def cmd_investigate(self, args):
        """INVESTIGATE — alias for SCAVENGE."""
        self.cmd_scavenge(args)

    def _scavenge_artifact_check(self, room, char):
        """Notice check for undiscovered artifacts, run as part of SCAVENGE."""
        undiscovered = []
        for art_id, art in self._artifacts_in_room(room.id):
            if art_id not in self.state.get("artifacts_status", {}):
                undiscovered.append((art_id, art))

        if not undiscovered:
            return

        notice_val = char.get_skill("Notice")

        for art_id, art in undiscovered:
            dc = art.get("notice_dc", 2)
            total, shifts, dice_result = dice.skill_check(notice_val, dc)

            if shifts >= 0:
                print()
                display.narrate("While searching, something catches your eye...")
                print()
                display.header(art["name"])
                display.narrate(self.sub(art.get("discovery_text", art["description"])))
                self.state.setdefault("artifacts_status", {})[art_id] = "discovered"
                self._log_event("artifact_discovered", comic_weight=3,
                                artifact_id=art_id, artifact_name=art["name"])

    def cmd_map(self, args):
        current = self.current_room()
        current_id = current.id if current else None

        if args and args[0].lower() == "all":
            lines = map_renderer.render_all_zones_overview(
                self.state.get("zones", {}), self.rooms, current_id)
            for line in lines:
                print(line)
            return

        if args:
            zone_id = map_renderer.resolve_zone_name(args[0])
            if not zone_id:
                display.error(f"Unknown zone: '{args[0]}'. Try: skerry, debris, coral, wreck, verdant, steps")
                return
            # Check if at least one room discovered there
            if zone_id == "skerry":
                discovered = any(
                    r.discovered for r in self.rooms.values()
                    if r.id.startswith("skerry_")
                )
            else:
                layout = map_renderer.ZONE_LAYOUTS.get(zone_id, {})
                discovered = any(
                    self.rooms.get(rid) and self.rooms[rid].discovered
                    for _, _, rid in layout.get("grid", [])
                )
            if not discovered:
                display.error(f"You haven't discovered anything in that zone yet.")
                return
            lines = map_renderer.render_zone_map(zone_id, self.rooms, current_id)
            for line in lines:
                print(line)
            return

        # Default: show current zone
        if current_id:
            zone_id = map_renderer.get_zone_for_room(current_id)
            if zone_id:
                lines = map_renderer.render_zone_map(zone_id, self.rooms, current_id)
                for line in lines:
                    print(line)
                return

        display.error("Can't determine your current zone. Try MAP ALL.")

    def cmd_quests(self, args):
        from engine.quest import get_quest_display
        quests = self.state.get("quests", {})
        if not quests:
            display.info("  You haven't learned of any quests yet.")
            return

        shown = False
        for quest_id, quest_state in quests.items():
            info = get_quest_display(quest_id, quest_state)
            if not info:
                continue
            shown = True
            status = info["status"]
            if status == "complete":
                marker = f"{display.GREEN}complete{display.RESET}"
            else:
                marker = f"{display.BRIGHT_YELLOW}active{display.RESET}"
            print()
            print(f"  {display.BOLD}{info['name']}{display.RESET}  [{marker}]")
            print(f"  {display.DIM}From {info['giver']} — {info['zone']}{display.RESET}")
            print(f"  {info['summary']}")
            if info.get("hint") and status == "active":
                print()
                print(f"  {display.CYAN}{info['hint']}{display.RESET}")

        if not shown:
            display.info("  You haven't learned of any quests yet.")
        print()

    def cmd_aspects(self, args):
        """ASPECTS — Show all invokable aspects, with used ones dimmed."""
        char = self.current_character()
        context = "combat" if self.in_combat else "recruit" if self.in_recruit else "combat"
        all_aspects = aspects.collect_invokable_aspects(self, context=context)

        available = [(a, s, aff) for a, s, aff in all_aspects if a not in self.scene_invoked_aspects]
        used = [(a, s, aff) for a, s, aff in all_aspects if a in self.scene_invoked_aspects]

        print(f"\n{display.BOLD}{display.BRIGHT_CYAN}═══ Aspects ═══{display.RESET}  (FP: {char.fate_points})")
        print()

        if available:
            for a, source, aff in available:
                print(f"  {display.aspect_text(a)} {display.DIM}({source}){display.RESET}")
        else:
            print(f"  {display.DIM}No aspects remaining to invoke.{display.RESET}")

        if used:
            print()
            for a, source, aff in used:
                print(f"  {display.DIM}\u2717 {a} ({source}) (used){display.RESET}")

        print()
        display.info("  INVOKE <aspect> to spend 1 FP for +2 on your next action.")

    def cmd_help(self, args):
        display.display_help(self.state["current_phase"], seed_name=self.seed_name)
