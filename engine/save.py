"""Save/Load system — JSON serialization for game state."""

import json
import os
import random
import tempfile
from pathlib import Path

SAVE_DIR = Path(__file__).parent.parent / "saves"
DATA_DIR = Path(__file__).parent.parent / "data"


def ensure_save_dir():
    """Create saves directory if it doesn't exist."""
    SAVE_DIR.mkdir(exist_ok=True)


def list_saves():
    """Keep slot identity independent of the world name, even for copies."""
    ensure_save_dir()
    saves = []
    for path in SAVE_DIR.glob("*.json"):
        modified = 0
        try:
            modified = path.stat().st_mtime_ns
            with path.open(encoding="utf-8") as fh:
                data = json.load(fh)
            if not isinstance(data, dict) or "current_phase" not in data:
                raise ValueError("Missing world")
            meta = {
                "day": data.get("day", 1),
                "phase": data["current_phase"],
                "seed_name": data.get("world_seed_name", "Tuft"),
            }
        except (OSError, ValueError, RecursionError):
            meta = {"day": "?", "phase": "can't read", "seed_name": path.stem}
        saves.append((modified, path.stem, meta))
    return [(slot, meta) for _, slot, meta in sorted(saves, reverse=True)]


def _slot_name_for(seed_name):
    """Derive a save file slug from the world seed name."""
    return seed_name.lower().replace(" ", "-")


def seed_name_taken(name):
    """Check if a save file already exists for this world seed name."""
    ensure_save_dir()
    filepath = SAVE_DIR / f"{_slot_name_for(name)}.json"
    if filepath.exists():
        return True
    # A renamed backup may still have this name inside the world.
    return any(str(meta["seed_name"]).casefold() == name.casefold()
               for _, meta in list_saves())


def save_game(state, *, slot_name=None):
    """New worlds use the seed name. Loaded worlds keep the selected slot."""
    ensure_save_dir()
    seed_name = state.get("world_seed_name", "Tuft")
    slot = slot_name or _slot_name_for(seed_name)
    filepath = SAVE_DIR / f"{slot}.json"
    # A failed write must leave the last playable save intact.
    temp = tempfile.NamedTemporaryFile(dir=SAVE_DIR, mode="w", delete=False)
    try:
        with temp:
            json.dump(state, temp, indent=2)
        os.replace(temp.name, filepath)
    finally:
        Path(temp.name).unlink(missing_ok=True)
    return filepath


def load_game(slot_name):
    """Load game state from a JSON file. Returns None if not found."""
    filepath = SAVE_DIR / f"{slot_name}.json"
    if not filepath.exists():
        return None
    with open(filepath, encoding="utf-8") as f:
        state = json.load(f)
    if not isinstance(state, dict):
        raise ValueError("Missing world")
    _migrate_state(state)
    return state


# Only replace the original prose. An old world may have its own text.
_OLD_ENGINE_ROOM = (
    'A cavernous space dominated by massive turbines split open like cracked '
    'eggs, their dark cores exposed. Oil has pooled and frozen in black sheets '
    'across the deck. Among the wreckage, a cylindrical device the size of a '
    'person pulses with faint blue-white light — the Stabilization Engine, '
    'still drawing power from something.'
)


def _migrate_state(state):
    """Migrate old save data to current format."""
    # Old worlds carry their own copies of room and item text.
    wreck = state.get("zones", {}).get("debris_field", {})
    for room in wreck.get("rooms", []):
        if room.get("id") == "df_engine_room" and room.get("description") == _OLD_ENGINE_ROOM:
            stock = load_data_file("zones/debris_field.json")
            for original in stock["rooms"]:
                if original["id"] == room["id"]:
                    room["description"] = original["description"]
                    break
    feather = state.get("artifacts", {}).get("wax_feather", {})
    if "discovery_text" in feather:
        feather["discovery_text"] = feather["discovery_text"].removesuffix(" Try TAKE FEATHER.")
    for room in state.get("zones", {}).get("white_steps", {}).get("rooms", []):
        if room.get("id") == "ws_shore" and "description" in room:
            room["description"] = room["description"].removesuffix(" From here, SEEK HOME will take you back.")
    # Rename homekeeper → steward
    if "homekeeper" in state and "steward" not in state:
        state["steward"] = state.pop("homekeeper")
    if "homekeeper_location" in state:
        state["steward_location"] = state.pop("homekeeper_location")
    if state.get("current_phase") == "homekeeper":
        state["current_phase"] = "steward"
    # Migrate event keys
    events = state.get("events", {})
    if "homekeeper_events" in events and "steward_events" not in events:
        events["steward_events"] = events.pop("homekeeper_events")
    # Rename tuft → seed
    if "tuft" in state and "seed" not in state:
        state["seed"] = state.pop("tuft")
    if "bonded_with_tuft" in state:
        state["bonded_with_seed"] = state.pop("bonded_with_tuft")
    # Fix world seed starting at stage 0 — should be stage 1 (Tendril)
    seed = state.get("seed", {})
    if seed.get("growth_stage", 0) == 0 and seed.get("total_motes_fed", 0) < 30:
        seed["growth_stage"] = 1
        seed["total_motes_fed"] = max(seed.get("total_motes_fed", 0), 30)
        seed["aspects"] = ["Putting Down Roots Whether You Like It or Not", "Always Hungry, Never Full"]
        seed["stress"] = [False, False, False]
    # Add new fields with defaults
    state.setdefault("explorer_name", "Sevarik")
    state.setdefault("steward_name", "Miria")
    state.setdefault("agents", {})
    # Add worn dict and slot capacity for old saves
    for char_key in ("explorer", "steward"):
        if char_key in state:
            state[char_key].setdefault("worn", {})
            state[char_key].setdefault("slot_capacity", {"large": 1, "medium": 2, "small": 20})
    # Legacy tutorial flags (no longer written; kept for old save compat)
    state.setdefault("quests", {})
    # Healing system fields
    state.setdefault("zones_cleared", 0)
    state.setdefault("consequence_meta", {})
    # Add recovery counter to existing consequence_meta entries
    for meta_key, entry in state.get("consequence_meta", {}).items():
        if isinstance(entry, dict):
            entry.setdefault("recovery", 0)
    # Migrate consequences from string format to list format
    for char_key in ("explorer", "steward"):
        char_data = state.get(char_key)
        if not char_data:
            continue
        cons = char_data.get("consequences", {})
        for sev in ("mild", "moderate", "severe"):
            val = cons.get(sev)
            if val is None:
                cons[sev] = []
            elif isinstance(val, str):
                cons[sev] = [{"text": val, "greyed": False}]
            # else already a list — leave it
    # Migrate consequence_meta keys: "explorer_mild" → "explorer_mild_0"
    meta = state.get("consequence_meta", {})
    old_keys = [k for k in meta if k.count("_") == 1]
    for old_key in old_keys:
        new_key = f"{old_key}_0"
        if new_key not in meta:
            meta[new_key] = meta.pop(old_key)
    # Zone artifact mapping (for old saves before artifact pools)
    if "zone_artifacts" not in state:
        # Rebuild from artifact data — the chosen artifact has a location,
        # unchosen ones have location=None
        _ZONE_POOLS = {
            "debris_field": ["stabilization_engine", "salvage_core", "navigators_lodestone"],
            "coral_thicket": ["growth_lattice", "resonance_chime", "bioluminous_censer"],
            "frozen_wreck": ["eliok_house", "cryogenic_seed_vault", "frost_condenser"],
            "verdant_wreck": ["bloom_catalyst", "mycorrhizal_nexus", "chloroplast_prism"],
        }
        artifacts = state.get("artifacts", {})
        art_statuses = state.get("artifacts_status", {})
        zone_artifacts = {}
        for zone_id, pool in _ZONE_POOLS.items():
            # Check which artifact from the pool is resolved or has a location
            chosen = None
            for art_id in pool:
                if art_id in art_statuses:
                    chosen = art_id
                    break
                art = artifacts.get(art_id, {})
                if art.get("location"):
                    chosen = art_id
                    break
            zone_artifacts[zone_id] = chosen or pool[0]
        state["zone_artifacts"] = zone_artifacts
    # Extend old worlds once. Never replace a visited room or a spent item.
    if "white_steps" not in state["zones"]:
        state["zones"]["white_steps"] = load_data_file("zones/white_steps.json")
        state["artifacts"].setdefault("wax_feather", load_data_file("artifacts.json")["wax_feather"])
        state["zone_artifacts"]["white_steps"] = "wax_feather"
        for room in state["skerry"]["rooms"]:
            if room["id"] == "skerry_landing":
                room["exits"].setdefault("down", "ws_shore")
                room["description"] = room["description"].replace("Four lights", "Five lights")
    # Zone unloading
    state.setdefault("unloaded_zones", [])
    # Older worlds carry their own recipe book.
    if "vine_rope" not in state.setdefault("recipes", {}):
        state["recipes"]["vine_rope"] = load_data_file("recipes.json")["vine_rope"]
    for recipe_id in ("basic_tools", "bandages", "vine_rope"):
        if recipe_id not in state.get("discovered_recipes", []):
            state.setdefault("discovered_recipes", []).append(recipe_id)
    # Farming system fields
    skerry_state = state.get("skerry", {})
    skerry_state.setdefault("food_stores", [])
    # Migrate single garden → gardens dict
    if "garden" in skerry_state and "gardens" not in skerry_state:
        old_garden = skerry_state.pop("garden")
        if old_garden.get("plots"):
            skerry_state["gardens"] = {"skerry_garden": old_garden}
        else:
            skerry_state["gardens"] = {}
    skerry_state.setdefault("gardens", {})
    skerry_state.setdefault("seed_vault", [])
    skerry_state.setdefault("dynamic_aspects", [])
    # Ensure garden rooms have garden_level field
    for room_data in skerry_state.get("rooms", []):
        if room_data.get("id", "").startswith("skerry_garden"):
            room_data.setdefault("garden_level", 0)
    # Rename old task names + ensure NPC fields exist
    for npc_id, npc in state.get("npcs", {}).items():
        if npc.get("assignment") == "scavenging":
            npc["assignment"] = "salvage"
        if npc.get("assignment") == "building":
            npc["assignment"] = "idle"
        if npc.get("assignment") == "resting":
            npc["assignment"] = "communal"
        npc.setdefault("recruit_attempts", 0)
        npc.setdefault("following", False)
        npc.setdefault("settled_room", None)
        npc.setdefault("assigned_subtask", None)
    # Ensure skerry rooms have role/barracks_spaces/tool_level fields
    _room_defaults = {
        "skerry_central": {"role": None},
        "skerry_shelter": {"role": "communal", "barracks_spaces": 2},
        "skerry_hollow": {"role": None},
        "skerry_junkyard": {"role": "salvage", "salvage_level": 0},
        "skerry_landing": {"role": None},
        "skerry_storehouse": {"role": "organize"},
        "skerry_workshop": {"role": "craft", "tool_level": 0},
        "skerry_garden": {"role": "garden", "garden_level": 0},
        "skerry_water": {"role": "gather"},
        "skerry_lookout": {"role": "guard"},
        "skerry_apothecary": {"role": "healing", "healing_level": 0},
    }
    skerry_data = state.get("skerry", {})
    for room_data in skerry_data.get("rooms", []):
        rid = room_data.get("id", "")
        defaults = _room_defaults.get(rid, {})
        for key, val in defaults.items():
            room_data.setdefault(key, val)
        room_data.setdefault("role", None)
        room_data.setdefault("barracks_spaces", 0)
        room_data.setdefault("tool_level", 0)
        room_data.setdefault("healing_level", 0)
        room_data.setdefault("salvage_level", 0)
        room_data.setdefault("shelter_level", 0)
        room_data.setdefault("garden_level", 0)
        # Migrate old "rest" role → "communal"
        if room_data.get("role") == "rest":
            room_data["role"] = "communal"
    for tmpl in skerry_data.get("expandable_rooms", []):
        rid = tmpl.get("id", "")
        defaults = _room_defaults.get(rid, {})
        for key, val in defaults.items():
            tmpl.setdefault(key, val)
    # Beacons
    state.setdefault("beacons", {})
    # Workshop queue
    state.setdefault("workshop_queue", [])
    # Pending steward reports from day transitions triggered outside steward phase
    state.setdefault("pending_steward_reports", [])
    # Ensure new workshop recipes are discoverable (added with workshop build)
    # Migrate event_log: convert old string entries to dicts
    event_log = state.get("event_log", [])
    for i, entry in enumerate(event_log):
        if isinstance(entry, str):
            event_log[i] = {
                "day": state.get("day", 1),
                "phase": "unknown",
                "type": "legacy",
                "actor": "unknown",
                "location": "unknown",
                "comic_weight": 1,
                "details": entry,
            }
    # Migrate artifact fields to location dict
    artifacts = state.get("artifacts", {})
    all_rooms = state.get("rooms", {})
    artifacts_status = state.get("artifacts_status", {})
    for art_id, art in artifacts.items():
        # Convert old room/spawn_spot field → location dict
        if "location" not in art:
            room_id = art.get("spawn_spot") or art.get("room")
            if room_id:
                art["location"] = {"type": "room", "id": room_id}
            else:
                art["location"] = None
        art.pop("room", None)
        art.pop("zone", None)
        art.pop("spawn_spot", None)
        if artifacts_status.get(art_id) == "fed":
            art["location"] = None
        elif artifacts_status.get(art_id) == "given":
            # Older role handoffs left the old owner here. Keep any zone
            # credit already awarded. A gift to an NPC has no player holder.
            holders = [role for role in ("explorer", "steward")
                       if art_id in state.get(role, {}).get("inventory", [])]
            if len(holders) == 1:
                art["location"] = {"type": "inventory", "id": holders[0]}
        # Remove artifact from room.items (artifacts are no longer displayed in rooms)
        for room in all_rooms.values():
            room_items = room.get("items", [])
            if art_id in room_items:
                room_items.remove(art_id)


def delete_save(slot_name):
    """Delete a save file."""
    filepath = SAVE_DIR / f"{slot_name}.json"
    if filepath.exists():
        os.remove(filepath)
        return True
    return False


def load_data_file(filename):
    """Load a data file from the data/ directory."""
    filepath = DATA_DIR / filename
    with open(filepath) as f:
        return json.load(f)


def _load_zones():
    """Load all zone files from data/zones/ directory. Returns dict keyed by zone id."""
    zones_dir = DATA_DIR / "zones"
    zones = {}
    for zone_file in sorted(zones_dir.glob("*.json")):
        with open(zone_file) as f:
            zone_data = json.load(f)
        zone_id = zone_data["id"]
        zones[zone_id] = zone_data
    return zones


def _spawn_zone_npcs(zones, npcs, all_rooms):
    """Randomly select which NPCs spawn per zone. Zones without npc_pool spawn all NPCs as before."""
    for zone_id, zone in zones.items():
        pool = zone.get("npc_pool")
        spawn_range = zone.get("npc_spawn_range")
        if not pool or not spawn_range:
            continue
        n = random.randint(spawn_range[0], spawn_range[1])
        chosen = random.sample(pool, n)
        for npc_id in chosen:
            npc = npcs.get(npc_id)
            if not npc:
                continue
            room_id = npc.get("location")
            if room_id and room_id in all_rooms:
                if all_rooms[room_id].get("enemies"):
                    # Keep introductions safe, even when the entire pool spawns.
                    safe = [r for r in zone["rooms"] if not r.get("enemies")]
                    room_id = min(safe, key=lambda r: len(r.get("npcs", [])))["id"]
                    npc["location"] = room_id
                all_rooms[room_id].setdefault("npcs", []).append(npc_id)
        for npc_id in pool:
            if npc_id not in chosen:
                npc = npcs.get(npc_id)
                if npc:
                    npc["location"] = None


def _spawn_zone_artifacts(zones, artifacts):
    """Randomly select which artifact spawns per zone. Non-chosen artifacts get location=None.

    Returns {zone_id: chosen_artifact_id} mapping.
    """
    zone_artifacts = {}
    for zone_id, zone in zones.items():
        pool = zone.get("artifact_pool")
        if not pool:
            continue
        chosen = pool[0] if len(pool) == 1 else random.choice(pool)
        zone_artifacts[zone_id] = chosen
        for art_id in pool:
            if art_id != chosen:
                art = artifacts.get(art_id)
                if art:
                    art["location"] = None
    return zone_artifacts


def new_game_state():
    """Create a fresh game state from data files."""
    # SKIP and quitting before the naming prompt must also get a fresh slot.
    seed_name = "Tuft"
    number = 2
    while seed_name_taken(seed_name):
        seed_name = f"Tuft {number}"
        number += 1
    characters = load_data_file("characters.json")
    zones = _load_zones()
    skerry = load_data_file("skerry.json")
    npcs = load_data_file("npcs.json")
    items = load_data_file("items.json")
    artifacts = load_data_file("artifacts.json")
    recipes = load_data_file("recipes.json")
    seed_data = load_data_file("world_seed.json")
    events = load_data_file("events.json")

    # Build room lookup from zones
    all_rooms = {}
    for zone_id, zone in zones.items():
        for room in zone["rooms"]:
            all_rooms[room["id"]] = room

    # Add skerry rooms
    for room in skerry["rooms"]:
        all_rooms[room["id"]] = room

    # Randomly select NPCs per zone
    _spawn_zone_npcs(zones, npcs, all_rooms)

    # Randomly select one artifact per zone
    zone_artifacts = _spawn_zone_artifacts(zones, artifacts)

    # Build enemy lookup from zones
    enemies_db = {}
    for zone_id, zone in zones.items():
        for enemy in zone.get("enemies_data", []):
            enemies_db[enemy["id"]] = enemy

    state = {
        "version": 1,
        "day": 1,
        "current_phase": "prologue",
        "explorer": characters["sevarik"],
        "steward": characters["miria"],
        "seed": seed_data,
        "skerry": skerry,
        "npcs": npcs,
        "zones": zones,
        "rooms": all_rooms,
        "items_db": items,
        "artifacts": artifacts,
        "recipes": recipes,
        "events": events,
        "enemies_db": enemies_db,
        "zone_artifacts": zone_artifacts,  # {zone_id: chosen_artifact_id}
        "artifacts_status": {},  # tracks discovered/kept/fed
        "event_log": [{"day": 1, "phase": "prologue", "type": "game_start", "actor": "miria",
                       "location": "skerry_central", "comic_weight": 5,
                       "details": "Arrived at the skerry, a tiny island of solid ground in the endless void."}],
        "extractions": 0,
        "explorer_location": "skerry_shelter",
        "steward_location": "skerry_junkyard",
        "prologue_location": "skerry_junkyard",
        "tutorial_step": "awakening",
        "tutorial_complete": False,
        "bonded_with_seed": False,
        "explorer_name": "Sevarik",
        "steward_name": "Miria",
        "world_seed_name": seed_name,
        "recruited_npcs": [],
        "discovered_recipes": ["rope", "torch", "basic_tools", "bandages", "vine_rope"],  # Start knowing basic recipes
        "zones_cleared": 0,
        "consequence_meta": {},  # {char_sev_idx: {taken_at: N, cure: item_id}}
        "beacons": {},  # {zone_id: entry_room_id}
    }
    return state
