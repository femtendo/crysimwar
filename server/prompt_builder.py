"""
Prompt Builder for Emergent.
Constructs structured prompts from world state and faction profiles
to feed into the LLM for decision-making. Includes faction personality,
current situation, available actions, and output format specifications.
"""

from typing import List, Optional

from server.state_types import (
    CivState, WorldState, MemberState, Role, TaskType, StrategicLog,
    tile_from_position, zone_from_tile, tile_distance
)
from server.building_data import BUILDING_TYPES, PASSIVE_YIELDS, FACTORY_UPKEEP, can_afford


def format_strategic_log(log: StrategicLog) -> str:
    """Format StrategicLog for text display."""
    lines = []

    # Active goals
    if log.active_goals:
        lines.append("Active Goals:")
        for g in log.active_goals:
            target = f" (target day {g['target_day']})" if g.get('target_day') else ""
            lines.append(f"  - [{g['day']}] {g['goal']}{target}")
    else:
        lines.append("Active Goals: (none)")

    # Diplomatic agreements
    if log.diplomatic_agreements:
        lines.append("Diplomatic Agreements:")
        for a in log.diplomatic_agreements:
            lines.append(
                f"  - {a['type']} (started day {a['start_day']:.1f}, "
                f"{a['duration_days']}d) — {a['terms_text']}"
            )
    else:
        lines.append("Diplomatic Agreements: (none)")

    # Recent decisions (last 7 days)
    if log.recent_decisions:
        lines.append("Recent Decisions (7d):")
        for d in log.recent_decisions:
            lines.append(f"  - [{d['day']}] {d['summary']}")
    else:
        lines.append("Recent Decisions (7d): (none)")

    # State changes (last 7 days)
    if log.state_changes:
        lines.append("State Changes (7d):")
        for s in log.state_changes:
            lines.append(f"  - [{s['day']}] {s['change']}")
    else:
        lines.append("State Changes (7d): (none)")

    # First contact
    if log.first_contact_day is not None:
        lines.append(f"First Contact Day: {log.first_contact_day:.1f}")
    else:
        lines.append("First Contact Day: (not yet)")

    return "\n".join(lines)


def build_leader_prompt(civ: CivState, world: WorldState, enemy_civ: Optional[CivState] = None) -> str:
    """Build a full decision prompt for the faction leader LLM."""
    parts: List[str] = []
    profile = civ.profile
    day = int(world.day)

    # -- System prompt with all 8 profile fields --
    profile_lines = [
        f"You are {profile.name}, leader of {profile.civ_name}.",
        f"Ideology: {profile.ideology}",
        f"Personality: {profile.personality}",
        f"Ethics: {profile.ethics}",
        f"Strategic Bias: {profile.strategic_bias}",
        f"Opening Statement: {profile.opening_statement}",
        f"Color: {profile.color}",
    ]
    if profile.strategic_floor:
        profile_lines.append(f"Strategic Imperative: {profile.strategic_floor}")
    parts.append("\n".join(profile_lines))

    # -- CIVILIZATION STATUS --
    members = list(civ.members.values())
    workers = [m for m in members if m.role == Role.WORKER]
    generals = [m for m in members if m.role == Role.GENERAL]
    leaders = [m for m in members if m.role == Role.LEADER]

    total_pop = len(members)
    food = civ.vault.get('food', 0.0)
    daily_consumption = total_pop * 0.2
    days_remaining = food / daily_consumption if daily_consumption > 0 else float('inf')

    status_lines = [
        f"CIVILIZATION STATUS — Day {day}",
        f"Population: {total_pop} total ({len(leaders)} leader, {len(generals)} generals, {len(workers)} workers)",
        f"Food: {food:.1f} ({days_remaining:.1f} days remaining at current consumption)",
        f"Vault: {', '.join(f'{k}={v:.1f}' for k, v in civ.vault.items())}",
    ]
    parts.append("\n".join(status_lines))

    # -- RESOURCE THROUGHPUT --
    harvesters = {r: 0 for r in ['forest', 'rock', 'gold', 'animal']}
    for m in members:
        tt = m.task_target or {}
        if m.task == TaskType.HARVEST and tt.get('type') in harvesters:
            harvesters[tt['type']] += 1
    throughput_lines = ["RESOURCE THROUGHPUT (current rates):"]
    passive_food = sum(PASSIVE_YIELDS.get(b.type, {}).get('food', 0)
                       for b in civ.buildings if b.build_progress >= 1.0)
    throughput_lines.append(f"  Food: +{passive_food:.1f}/day passive ({len([b for b in civ.buildings if b.build_progress >= 1.0 and b.type in PASSIVE_YIELDS])} buildings) — supports {int(passive_food/0.2)}/{total_pop} population")
    throughput_lines.append(f"  Wood: +{harvesters['forest'] * 2:.1f}/day ({harvesters['forest']} workers harvesting)")
    throughput_lines.append(f"  Stone: +{harvesters['rock'] * 2:.1f}/day ({harvesters['rock']} workers harvesting)")
    throughput_lines.append(f"  Gold: +{harvesters['gold'] * 2:.1f}/day ({harvesters['gold']} workers harvesting)")
    throughput_lines.append(f"  (Each harvest yields ~1 resource per 12 ticks = 2/day)")
    parts.append("\n".join(throughput_lines))

    # -- NET MATERIAL FLOW --
    consumption = total_pop * 0.2
    
    # Passive yields per resource
    net_flow_lines = ["NET MATERIAL FLOW (per day):"]
    
    # Food: passive - population consumption
    passive_food = sum(PASSIVE_YIELDS.get(b.type, {}).get('food', 0)
                       for b in civ.buildings if b.build_progress >= 1.0)
    food_net = passive_food - consumption
    net_flow_lines.append(f"  food: {food_net:+.1f}/day (passive buildings: +{passive_food:.1f}, pop consumption: -{consumption:.1f})")
    
    # Wood: passive tree_farm
    passive_wood = sum(PASSIVE_YIELDS.get(b.type, {}).get('wood', 0)
                       for b in civ.buildings if b.build_progress >= 1.0)
    net_flow_lines.append(f"  wood: +{passive_wood:.1f}/day (passive buildings)")
    
    # Stone: mines - ingot upkeep
    # Note: stone_mine IS in PASSIVE_YIELDS, so PASSIVE_YIELDS captures it
    passive_stone = sum(PASSIVE_YIELDS.get(b.type, {}).get('stone', 0)
                        for b in civ.buildings if b.build_progress >= 1.0)
    stone_upkeep = sum(FACTORY_UPKEEP[b.type]['input'].get('stone', 0)
                        for b in civ.buildings if b.type in FACTORY_UPKEEP and b.build_progress >= 1.0)
    stone_net = passive_stone - stone_upkeep
    net_flow_lines.append(f"  stone: {stone_net:+.1f}/day (mines: +{passive_stone:.1f}, ingot upkeep: -{stone_upkeep:.1f})")
    
    # Gold: mints - ingot upkeep (steel mill consumes gold)
    passive_gold = sum(PASSIVE_YIELDS.get(b.type, {}).get('gold', 0)
                       for b in civ.buildings if b.build_progress >= 1.0)
    gold_upkeep = sum(FACTORY_UPKEEP[b.type]['input'].get('gold', 0)
                       for b in civ.buildings if b.type in FACTORY_UPKEEP and b.build_progress >= 1.0)
    gold_net = passive_gold - gold_upkeep
    net_flow_lines.append(f"  gold: {gold_net:+.1f}/day (mints: +{passive_gold:.1f}, ingot upkeep: -{gold_upkeep:.1f})")
    
    # Bronze: foundry output - forge upkeep
    bronze_produced = sum(FACTORY_UPKEEP[b.type]['output'].get('bronze', 0)
                          for b in civ.buildings if b.type == 'bronze_foundry' and b.build_progress >= 1.0)
    bronze_consumed = sum(FACTORY_UPKEEP[b.type]['input'].get('bronze', 0)
                          for b in civ.buildings if b.type in FACTORY_UPKEEP and b.build_progress >= 1.0)
    bronze_net = bronze_produced - bronze_consumed
    net_flow_lines.append(f"  bronze: {bronze_net:+.1f}/day (foundry output: +{bronze_produced:.1f}, forge upkeep: -{bronze_consumed:.1f})")
    
    # Iron: forge output - mill upkeep
    iron_produced = sum(FACTORY_UPKEEP[b.type]['output'].get('iron', 0)
                        for b in civ.buildings if b.type == 'iron_forge' and b.build_progress >= 1.0)
    iron_consumed = sum(FACTORY_UPKEEP[b.type]['input'].get('iron', 0)
                        for b in civ.buildings if b.type in FACTORY_UPKEEP and b.build_progress >= 1.0)
    iron_net = iron_produced - iron_consumed
    net_flow_lines.append(f"  iron: {iron_net:+.1f}/day (forge output: +{iron_produced:.1f}, mill upkeep: -{iron_consumed:.1f})")
    
    # Steel: mill output only (no building consumes steel as upkeep)
    steel_produced = sum(FACTORY_UPKEEP[b.type]['output'].get('steel', 0)
                         for b in civ.buildings if b.type == 'steel_mill' and b.build_progress >= 1.0)
    net_flow_lines.append(f"  steel: +{steel_produced:.1f}/day (mill output: +{steel_produced:.1f})")
    
    parts.append("\n".join(net_flow_lines))

    # Compute food production rate (Fix 5 — food status in prompt)
    total_food_produced = 0
    food_buildings = [b for b in civ.buildings 
                      if b.type in ('farm', 'tree_farm', 'gardening_plot', 'breeding_pen') 
                      and b.build_progress >= 1.0]
    for fb in food_buildings:
        if fb.type in PASSIVE_YIELDS:
            yields = PASSIVE_YIELDS[fb.type]
            total_food_produced += yields.get('food', 0)

    supported_pop = int(total_food_produced / 0.2) if total_food_produced > 0 else 0
    bldg_names = ', '.join(sorted(set(b.type for b in food_buildings))) if food_buildings else 'none'

    parts.append(
        f"FOOD PRODUCTION: {total_food_produced:.1f} food/day from {len(food_buildings)} buildings "
        f"({bldg_names})\n"
        f"At current production, you can support {supported_pop} members. "
        f"Population is {total_pop}."
    )
    if days_remaining < 7:
        parts.append(
            f"\n⚠ CRITICAL: Only {days_remaining:.1f} days of food remaining. "
            f"Set food_priority to HIGH and build farms or gardening plots immediately."
        )

    # -- EXPLORATION STATUS --
    if hasattr(civ, 'strategic_log') and civ.strategic_log.first_contact_day is None and day > 20:
        parts.append(
            f"EXPLORATION STATUS: No enemy contact recorded after {day} days. "
            f"Consider directing scouts toward the central zones to locate "
            f"enemy forces and contested resources. High-value resource clusters "
            f"are rumored to exist at the map center."
        )
    # -- GOLD WARNING --
    gold = civ.vault.get('gold', 0.0)
    has_gold_mint = any(b.type == 'gold_mint' and b.build_progress >= 1.0 for b in civ.buildings)
    has_military = any(b.type in ('barracks', 'armory', 'castle') for b in civ.buildings)
    if gold < 5 and not has_gold_mint and not has_military and day > 20:
        parts.append(
            f"\n⚠ GOLD NOTE: Your gold reserve is critically low ({gold:.1f}). "
            f"All military and industrial buildings require gold. Without gold you cannot "
            f"arm or defend your civilization. Consider prioritizing manual gold harvest "
            f"or Gold Mint construction (costs 5 gold — save from harvesting)."
        )

    # -- EQUIPMENT STOCKPILE --
    if civ.equipment_stockpile:
        equip_items = ", ".join(f"{item}×{count}" for item, count in civ.equipment_stockpile.items() if count > 0)
        parts.append(f"EQUIPMENT STOCKPILE: {equip_items if equip_items else '(empty)'}")
    else:
        parts.append("EQUIPMENT STOCKPILE: (empty)")

    # -- BUILDINGS (separated by completion status) --
    completed_bldgs = [b for b in civ.buildings if b.build_progress >= 1.0]
    uc_bldgs = [b for b in civ.buildings if b.build_progress < 1.0]
    
    bldg_parts = []
    if completed_bldgs:
        bldg_parts.append("BUILDINGS (COMPLETED):")
        for b in completed_bldgs:
            extras = ""
            if b.type == "armory" and b.craft_item:
                extras = f", crafting={b.craft_item}, queue={b.craft_queue}"
            elif b.type == "house":
                extras = f", occupants={len(b.occupants)}/2"
            bldg_parts.append(
                f"  - {b.id} ({b.type}) at tile {b.tile} | HP {b.hp:.0f}/{b.max_hp}{extras}"
            )
    if uc_bldgs:
        bldg_parts.append("BUILDINGS UNDER CONSTRUCTION (NOT YET COMPLETE):")
        for b in uc_bldgs:
            pct = int(b.build_progress * 100)
            bldg_parts.append(
                f"  - {b.id} ({b.type}) at tile {b.tile} — {pct}% complete"
            )
    if bldg_parts:
        parts.append("\n".join(bldg_parts))
    else:
        parts.append("BUILDINGS: (none)")

    # -- RESOURCE SYSTEM (NON-STANDARD) --
    resource_system = """RESOURCE SYSTEM (NON-STANDARD):

NOTE: In this world, all metals are refined from STONE, not from ores. There is NO copper, tin, coal, ore, lumber, or wheat. Do not reference these materials — they do not exist in this world.

INGOT BUILDINGS (PASSIVE — produce automatically, no worker required):
  - Bronze Foundry (50s + 10g, 6 days): consumes 3 stone/day → produces 1 bronze/day
  - Iron Forge (60s + 40b + 15g, 7 days): consumes 2 bronze + 2 stone/day → produces 1 iron/day
  - Steel Mill (80s + 50i + 30g, 10 days): consumes 2 iron + 1 gold/day → produces 1 steel/day

PASSIVE BUILDINGS (produce automatically — do NOT send HARVEST orders to these):
  - Gardening Plot (8 wood + 2 stone): +0.2 food/day
  - Farm (30 wood + 10 stone): +1.0 food/day
  - Tree Farm (20 wood + 10 stone, on forest): +1.0 wood + 0.4 food/day
  - Breeding Pen (12 wood + 5 stone, on animal/deer): +1.0 food/day
  - Stone Mine (30 stone + 10 wood + 3 gold, on rock): +2.0 stone/day
  - Gold Mint (40 stone + 20 wood + 5 gold, on gold): +2.0 gold/day

MILITARY/INDUSTRIAL (all require gold):
  - Barracks (40 wood + 20 stone + 10 gold)
  - Armory (30 wood + 20 stone + 15 gold)
  - Bronze Foundry (50 stone + 10 gold)
  - Wall (10 stone)
  - Castle (100 stone + 40 iron + 30 gold)"""
    parts.append(resource_system)

    # -- ARMY --
    armed = [m for m in members if m.role == Role.WORKER and (m.equipment or m.armor or m.shield)]
    military_count = len([m for m in members if m.role in (Role.GENERAL,)]) + len(armed)
    if armed:
        army_lines = [f"ARMY: {len(armed)} armed workers"]
        for m in armed:
            gear = [x for x in [m.equipment, m.armor, m.shield] if x]
            army_lines.append(f"  - {m.id}: {', '.join(gear)} (HP {m.hp:.0f})")
        parts.append("\n".join(army_lines))
    else:
        parts.append("ARMY: (none armed)")

    # -- STRATEGIC LOG --
    parts.append(f"STRATEGIC LOG:\n{format_strategic_log(civ.strategic_log)}")

    # -- MAP STATE --
    task_counts = {}
    for m in members:
        t = m.task.value if hasattr(m.task, 'value') else str(m.task)
        task_counts[t] = task_counts.get(t, 0) + 1

    own_zones = [z.name for z in world.zones.values() if z.control == civ.id]
    spawn_zone = zone_from_tile(civ.spawn_corner)

    map_lines = [
        "MAP STATE:",
        f"  Spawn Zone: {spawn_zone}",
        f"  Active Zones: {', '.join(own_zones) if own_zones else '(none)'}",
        f"  Forces by Task: {', '.join(f'{k}={v}' for k, v in sorted(task_counts.items()))}",
    ]
    parts.append("\n".join(map_lines))

    # -- ENEMY INTELLIGENCE --
    if enemy_civ is not None:
        fog = civ.fog_of_war
        intel_lines = ["ENEMY INTELLIGENCE:"]

        # Visible units
        if fog.known_units:
            intel_lines.append(f"  Visible Units: {len(fog.known_units)}")
            for u in fog.known_units[:5]:  # cap to avoid bloat
                intel_lines.append(
                    f"    - {u['id']} ({u['role']}) at {u['position']} "
                    f"equip={u.get('equipment','none')} seen day {u['last_seen_day']:.1f}"
                )
        else:
            intel_lines.append("  Visible Units: (none)")

        # Estimates
        if fog.estimated_population is not None:
            intel_lines.append(f"  Estimated Population: {fog.estimated_population}")
        if fog.known_buildings:
            intel_lines.append(f"  Known Buildings: {len(fog.known_buildings)}")
            types_count = {}
            for kb in fog.known_buildings:
                t = kb['type']
                types_count[t] = types_count.get(t, 0) + 1
            intel_lines.append(f"    Types: {', '.join(f'{k}×{v}' for k, v in types_count.items())}")

        parts.append("\n".join(intel_lines))

    # -- DIPLOMATIC INBOX --
    pending_diplo = [m for m in world.diplomacy_messages
                     if m.to_civ == civ.id and not m.accepted and world.day - m.day <= 1]
    if pending_diplo:
        diplo_lines = ['DIPLOMATIC INBOX:']
        for m in pending_diplo:
            sender_civ = enemy_civ if enemy_civ else None
            sender_name = sender_civ.profile.name if sender_civ else f'Civ {m.from_civ}'
            diplo_lines.append(f'  From {sender_name} — {m.type} (Day {m.day:.0f}):')
            if m.terms_text:
                diplo_lines.append(f'    Terms: {m.terms_text[:100]}')
            if m.duration_days:
                diplo_lines.append(f'    Duration: {m.duration_days} days')
        parts.append('\n'.join(diplo_lines))

    # -- ACTIVE AGREEMENTS --
    if world.agreements:
        ag_lines = ['ACTIVE AGREEMENTS:']
        for ag in world.agreements:
            ag_lines.append(
                f"  - {ag['type']} (day {ag['start_day']:.0f}, {ag['duration_days']}d) "
                f"— {ag['terms_text'][:60]}"
            )
        parts.append('\n'.join(ag_lines))

    # -- OUTPUT FORMAT --
    output_spec = """IMPORTANT: Each directive in the "directives" array can optionally include a "general_id" (e.g., "g1", "g2") to assign it to a specific general. If omitted, all generals receive the first directive.

OUTPUT FORMAT — respond with valid JSON only:
{
  "reasoning": "brief strategic analysis",
  "strategic_goals": [{"goal": "text", "target_day": N or null}],
  "directives": [
    {"general_id": "g1", "type": "ECONOMY|MILITARY|MERCENARY", "priority": 1-3, "instruction": "text"}
  ],
  "civilian_policy": {
    "food_priority": "HIGH|MEDIUM|LOW",
    "idle_behavior": "HARVEST|BUILD|REST"
  },
  "population_policy": "GROW|STEADY|HALT",
  "diplomacy_outgoing": {"type": "CEASEFIRE_PROPOSAL|RESOURCE_OFFER|TERRITORY_OFFER|MESSAGE|SURRENDER", "terms": "...", "duration_days": 10, "reasoning": "..."} or null,
  "diplomacy_response": {"accept": true/false, "counter_terms": "...", "reasoning": "..."} or null
}"""
    parts.append(output_spec)

    return "\n\n".join(parts)


def build_general_prompt(
    civ: CivState,
    world: WorldState,
    general: MemberState,
    directive: Optional[dict] = None,
    enemy_civ: Optional[CivState] = None,
    other_generals_assignments: Optional[list] = None
) -> str:
    """Build a tactical prompt for a general LLM to issue orders to workers."""
    parts: List[str] = []
    profile = civ.profile
    day = int(world.day)

    # -- General identity --
    leader = next((m for m in civ.members.values() if m.role == Role.LEADER), None)
    parts.append(
        f"You are General {general.id} serving {profile.name} of {profile.civ_name}.\n"
        f"Leader's Ideology: {profile.ideology}\n"
        f"Leader's Strategic Bias: {profile.strategic_bias}\n"
        f"Day: {day}"
    )

    # -- Directive from leader --
    if directive:
        dir_lines = ["DIRECTIVE FROM LEADER:"]
        for k, v in directive.items():
            dir_lines.append(f"  {k}: {v}")
        parts.append("\n".join(dir_lines))

    # -- Strategic goals from leader --
    sl = getattr(civ, 'strategic_log', None)
    if sl and sl.active_goals:
        goal_lines = ["LEADER'S STRATEGIC GOALS:"]
        for g in sl.active_goals:
            target = f" (target day {g['target_day']})" if g.get('target_day') else ""
            goal_lines.append(f"  - {g['goal']}{target}")
        parts.append("\n".join(goal_lines))

    # -- SITREP from other generals --
    if other_generals_assignments:
        sitrep_lines = ["SITREP FROM OTHER GENERALS (today's assignments):"]
        for ga in other_generals_assignments:
            sitrep_lines.append(f"  General {ga['general_id']}: {ga['summary']}")
        sitrep_lines.append("  (Do not duplicate these orders. Coordinate accordingly.)")
        parts.append("\n".join(sitrep_lines))

    # -- Workers list (up to 15) --
    workers = [m for m in civ.members.values() if m.role == Role.WORKER and m.general_id == general.id]
    if not workers:
        workers = [m for m in civ.members.values() if m.role == Role.WORKER]
    workers = workers[:15]

    if workers:
        worker_lines = ["WORKERS:"]
        for w in workers:
            tile = tile_from_position(w.position)
            zone = zone_from_tile(tile)
            task = w.task.value if hasattr(w.task, 'value') else str(w.task)
            # Show what the worker is building/heading to build
            task_detail = ""
            if w.task_target:
                tt = w.task_target
                if tt.get('task') == 'BUILD':
                    btype = tt.get('building_type', '')
                    btile = tt.get('tile')
                    if btype:
                        task_detail = f" {btype}"
                        if btile:
                            task_detail += f" at {tuple(btile)}"
                        # Show build progress percentage (Fix 6)
                        if btile:
                            for b in civ.buildings:
                                if b.tile == tuple(btile) and b.type == btype:
                                    if b.build_progress < 1.0:
                                        pct = int(b.build_progress * 100)
                                        task_detail += f" [{pct}%]"
                                    else:
                                        task_detail += " [COMPLETE]"
                                    break
                elif w.task == TaskType.HARVEST and tt.get('type'):
                    # Show what resource the worker is harvesting
                    rtype = tt.get('type', '')
                    rtile = tt.get('tile')
                    if rtype:
                        task_detail = f" {rtype}"
                        if rtile:
                            task_detail += f" at {tuple(rtile)}"
                        # Show harvest progress %
                        pct = int((w.task_progress / 12) * 100)
                        task_detail += f" [{pct}%]"
                
                elif tt.get('task') == 'ARMORY_WORK':
                    task_detail = " (armory)"
            # If MOVING with a target but no BUILD detail, show target tile (Fix 5)
            if not task_detail and w.task == TaskType.MOVING and w.target:
                task_detail = f" → ({int(w.target[0])},{int(w.target[1])})"
            gear = []
            # ALREADY_WORKING flag for busy workers
            if w.task in (TaskType.BUILD, TaskType.HARVEST, TaskType.MOVING) and task_detail:
                task_detail += " [ALREADY_WORKING — do not interrupt unless STOP is explicitly required]"
            # AUTO flag for workers assigned by fallback loop (LLM can override these)
            if getattr(w, '_auto_assigned', False):
                task_detail += " [AUTO — fallback assigned, can override]"
            # Queue display for workers with persistent task goals
            queue_str = ""
            if hasattr(w, 'task_queue') and w.task_queue:
                items = []
                for qi in w.task_queue[:2]:
                    if qi.get("goal") == "HARVEST":
                        items.append(f"HARVEST {qi.get('resource','?')} ({qi.get('collected',0)}/{qi.get('amount',0)})")
                    elif qi.get("goal") == "BUILD":
                        items.append(f"BUILD {qi.get('building_type','?')}")
                    else:
                        items.append(qi.get("goal", "?"))
                queue_str = f" | 🗂️ Queue: [{', '.join(items)}]"
            if w.equipment:
                gear.append(w.equipment)
            if w.armor:
                gear.append(w.armor)
            if w.shield:
                gear.append(w.shield)
            gear_str = f"[{', '.join(gear)}]" if gear else "[]"
            housing = "🏠" if w.house_id else "⚠ UNHOUSED"
            worker_lines.append(
                f"  - {w.id} | tile={tile} zone={zone} | {task}{task_detail}{queue_str} | "
                f"equip={gear_str} | {housing}"
            )
        parts.append("\n".join(worker_lines))

        # Worker ID list — so LLM knows which IDs to use (Fix 3)
        worker_ids = [w.id for w in workers]
        parts.append(f"WORKER IDs (only issue orders to these): {', '.join(worker_ids)}")
    else:
        parts.append("WORKERS: (none assigned)")
        # Worker ID list — even if none, show empty
        parts.append("WORKER IDs (only issue orders to these): (none)")

    # Add previous orders feedback (Fix 6)
    last_orders = getattr(civ, '_last_orders', None)
    if hasattr(civ, '_last_orders') and civ._last_orders:
        lo_lines = ["PREVIOUS ORDERS:"]
        for o in civ._last_orders:
            if o.get('accepted'):
                task = o.get('task', '')
                if task == 'BUILD':
                    btype = o.get('building_type', '')
                    btype_str = f" {btype}" if btype else ""
                    status = f"🏗️ BUILDING{btype_str} (in progress)"
                elif task == 'HARVEST':
                    status = "🪓 HARVESTING (in progress)"
                elif task == 'MOVE':
                    status = "🚶 MOVING (in progress)"
                else:
                    status = f"📋 {task} (in progress)"
            else:
                reason = o.get('rejection_reason', 'unknown')
                eta = o.get('eta_day')
                eta_str = f" (free ~Day {eta:.0f})" if eta else ""
                status = f"⛔ REJECTED ({reason}){eta_str}"
            detail = o.get('building_type', '')
            detail_str = f" {detail}" if detail else ""
            lo_lines.append(f"  {status}: {o['worker_id']} → {o['task']}{detail_str}")
        parts.append("\n".join(lo_lines))

    # -- Available tasks --
    tasks_list = "HARVEST, BUILD, ARMORY_WORK, EQUIP, MOVE, GUARD, PATROL, DEMOLISH, RETREAT, STOP"
    parts.append(f"AVAILABLE TASKS: {tasks_list}")
    # Note about passive buildings not being harvestable
    parts.append("NOTE: Passive buildings (gardening_plot, farm, tree_farm, breeding_pen) produce resources automatically and CANNOT be manually harvested. Do not send HARVEST orders to these buildings. HARVEST is only valid on resource tiles: forest, rock, gold, animal.")

    # -- Vault summary --
    vault_str = ", ".join(f"{k}={v:.1f}" for k, v in civ.vault.items())
    parts.append(f"VAULT: {vault_str}")

    # -- NET MATERIAL FLOW (compact) --
    pop = len(civ.members)
    consumption = pop * 0.2
    passive_food = sum(PASSIVE_YIELDS.get(b.type, {}).get('food', 0)
                       for b in civ.buildings if b.build_progress >= 1.0)
    passive_wood = sum(PASSIVE_YIELDS.get(b.type, {}).get('wood', 0)
                       for b in civ.buildings if b.build_progress >= 1.0)
    passive_stone = sum(PASSIVE_YIELDS.get(b.type, {}).get('stone', 0)
                        for b in civ.buildings if b.build_progress >= 1.0)
    passive_gold = sum(PASSIVE_YIELDS.get(b.type, {}).get('gold', 0)
                        for b in civ.buildings if b.build_progress >= 1.0)
    stone_upkeep = sum(FACTORY_UPKEEP[b.type]['input'].get('stone', 0)
                        for b in civ.buildings if b.type in FACTORY_UPKEEP and b.build_progress >= 1.0)
    gold_upkeep = sum(FACTORY_UPKEEP[b.type]['input'].get('gold', 0)
                       for b in civ.buildings if b.type in FACTORY_UPKEEP and b.build_progress >= 1.0)
    bronze_produced = sum(FACTORY_UPKEEP[b.type]['output'].get('bronze', 0)
                          for b in civ.buildings if b.type == 'bronze_foundry' and b.build_progress >= 1.0)
    bronze_consumed = sum(FACTORY_UPKEEP[b.type]['input'].get('bronze', 0)
                          for b in civ.buildings if b.type in FACTORY_UPKEEP and b.build_progress >= 1.0)
    iron_produced = sum(FACTORY_UPKEEP[b.type]['output'].get('iron', 0)
                        for b in civ.buildings if b.type == 'iron_forge' and b.build_progress >= 1.0)
    iron_consumed = sum(FACTORY_UPKEEP[b.type]['input'].get('iron', 0)
                        for b in civ.buildings if b.type in FACTORY_UPKEEP and b.build_progress >= 1.0)
    steel_produced = sum(FACTORY_UPKEEP[b.type]['output'].get('steel', 0)
                         for b in civ.buildings if b.type == 'steel_mill' and b.build_progress >= 1.0)
    net_flow_items = []
    net_flow_items.append(f"food: {passive_food - consumption:+.1f}/d")
    net_flow_items.append(f"wood: +{passive_wood:.1f}/d")
    net_flow_items.append(f"stone: {passive_stone - stone_upkeep:+.1f}/d")
    net_flow_items.append(f"gold: {passive_gold - gold_upkeep:+.1f}/d")
    net_flow_items.append(f"bronze: {bronze_produced - bronze_consumed:+.1f}/d")
    net_flow_items.append(f"iron: {iron_produced - iron_consumed:+.1f}/d")
    net_flow_items.append(f"steel: +{steel_produced:.1f}/d")
    parts.append(f"NET MATERIAL FLOW: {' | '.join(net_flow_items)}")

    # Building inventory — separate completed from under construction
    completed_bldgs = [b for b in civ.buildings if b.build_progress >= 1.0]
    if completed_bldgs:
        bldg_types = {}
        for b in completed_bldgs:
            bldg_types[b.type] = bldg_types.get(b.type, 0) + 1
        summary = ", ".join(f"{count}×{btype}" for btype, count in sorted(bldg_types.items()))
        parts.append(f"COMPLETED BUILDINGS: {summary}")
    # Show buildings UNDER CONSTRUCTION (NOT YET PRODUCING)
    uc_bldgs = [b for b in civ.buildings if b.build_progress < 1.0]
    if uc_bldgs:
        uc_lines = ["BUILDINGS UNDER CONSTRUCTION (NOT YET COMPLETE):"]
        for b in uc_bldgs[:5]:
            pct = int(b.build_progress * 100)
            uc_lines.append(f"  - {b.id} ({b.type}) at {b.tile} — {pct}% complete")
        parts.append("\n".join(uc_lines))

    # -- Nearby resource tiles --
    spawn = civ.spawn_corner
    resource_tiles: dict = {"forest": [], "rock": [], "gold": [], "animal": []}
    for (tx, ty), tile in world.tiles.items():
        if tile.type.value not in ("forest", "rock", "gold", "animal"):
            continue
        if tile.building_id is not None:
            continue
        if tile.resource_amount <= 0:
            continue
        dist = ((tx - spawn[0])**2 + (ty - spawn[1])**2) ** 0.5
        if dist > 20:
            continue
        rtype = tile.type.value
        if len(resource_tiles[rtype]) < 8:
            resource_tiles[rtype].append((tx, ty))
    nearby_lines = []
    for rtype in ("forest", "rock", "gold", "animal"):
        if resource_tiles[rtype]:
            coords_str = ", ".join(f"({x},{y})" for x, y in resource_tiles[rtype])
            nearby_lines.append(f"  {rtype}: {coords_str}")
    if nearby_lines:
        parts.append(
            f"NEARBY RESOURCE TILES (within 20 tiles of spawn {tuple(spawn)}):\n"
            + "\n".join(nearby_lines)
        )

    # Resource affordability check — tell the LLM what it can/cannot build (Fix 2)
    affordable = []
    unaffordable = []
    for btype in ('gardening_plot', 'house', 'farm', 'stone_mine', 'barracks', 'armory'):
        if btype in BUILDING_TYPES:
            if can_afford(civ.vault, btype):
                affordable.append(btype)
            else:
                unaffordable.append(btype)
    resource_lines = []
    if unaffordable:
        resource_lines.append(f"RESOURCE CHECK: Cannot afford: {', '.join(btype for btype in unaffordable)}")
    if affordable:
        resource_lines.append(f"RESOURCE CHECK: Can afford: {', '.join(affordable)}")
    if resource_lines:
        parts.append("\n".join(resource_lines))

    # Food priority note (Fix 5)
    food_buildings = [b for b in civ.buildings 
                      if b.type in ('farm', 'tree_farm', 'gardening_plot', 'breeding_pen') 
                      and b.build_progress >= 1.0]
    food = civ.vault.get('food', 0.0)
    total_members = len(civ.members)
    daily_consumption = total_members * 0.2
    food_days = food / daily_consumption if daily_consumption > 0 else 999
    target_food = max(3, (total_members + 1) // 2)
    if len(food_buildings) < target_food or food_days < 10:
        parts.append(
            f"⚠ PRIORITY: Only {len(food_buildings)} food-producing buildings "
            f"for {total_members} members (need {target_food}). "
            f"BUILD food-producing buildings (gardening_plot, farm, tree_farm) "
            f"before issuing HARVEST orders. "
            f"Harvesting buys short-term time; building farms solves the problem long-term."
        )

    # -- Equipment stockpile --
    if civ.equipment_stockpile:
        equip_items = ", ".join(f"{item}×{count}" for item, count in civ.equipment_stockpile.items() if count > 0)
        parts.append(f"EQUIPMENT STOCKPILE: {equip_items if equip_items else '(empty)'}")
    else:
        parts.append("EQUIPMENT STOCKPILE: (empty)")

    # -- Building types reference (with costs and yields) --
    building_ref = """BUILDING REFERENCE (costs -> yields):
  gardening_plot(8w+2s) -> 0.2f/d | farm(30w+10s) -> 1.0f/d | tree_farm(20w+10s, forest) -> 1w+0.4f/d
  breeding_pen(12w+5s, animal) -> 1.0f/d | house(15w+5s) -> +2 pop | stone_mine(30s+10w+3g, rock) -> 2s/d
  gold_mint(40s+20w+5g, gold) -> 2g/d | barracks(40w+20s+10g) | armory(30w+20s+15g)
  bronze_foundry(50s+10g) -> 1 bronze/d (3s upkeep) | iron_forge(60s+40b+15g) -> 1 iron/d (2b+2s upkeep)
  steel_mill(80s+50i+30g) -> 1 steel/d (2i+1g upkeep) | wall(10s) | castle(100s+40i+30g)

INGOT BUILDINGS are PASSIVE — they produce automatically, no worker assignment needed.
Upkeep consumed daily. If vault lacks inputs, they skip production that day.
No copper, tin, coal, ore, lumber, or wheat exist in this world. Do not reference them."""
    parts.append(building_ref)

    # -- STRATEGIC NOTE: don't re-issue orders --
    strategic_note = """STRATEGIC NOTE: Review PREVIOUS ORDERS (above) carefully before issuing new ones.
- If all workers are already assigned with tasks in progress, do NOT re-issue identical orders.
- Only issue new orders when: (a) a worker completed their task and went IDLE,
  (b) the leader's directive changed, or (c) you need to redirect a worker mid-task
  for urgent strategic reasons (e.g., food critical, enemy spotted).
- If nothing has changed since your last orders, respond with an empty orders list: {"orders": []}
- Do not STOP workers who are making progress unless the task is no longer needed."""
    parts.append(strategic_note)

    # -- OUTPUT FORMAT --
    output_spec = """OUTPUT FORMAT — respond with valid JSON only:
{
  "reasoning": "brief tactical analysis",
  "orders": [
    {"worker_id": "w1", "task": "HARVEST|BUILD|ARMORY_WORK|EQUIP|MOVE|GUARD|PATROL|DEMOLISH|RETREAT|STOP", "target": {"tile": [x,y], "type": "..."} or null}
  ],
  NOTE on "type" field in target:
  - For HARVEST orders: type must be one of: forest, rock, gold, animal
  - For BUILD orders: type must be a building type (gardening_plot, house, farm, tree_farm, breeding_pen, stone_mine, gold_mint, bronze_foundry, iron_forge, steel_mill, barracks, armory, wall, castle)
  "building_orders": [
    {"type": "CRAFT|RUSH|BRIBE", "target": "item_or_building_id", "detail": "text"}
  ]
}"""
    parts.append(output_spec)

    # -- Continuation orders --
    continuation_note = """ORDER STRATEGIES:
- CONTINUE: Leave an already-working worker doing their current task. Do not re-issue.
- AFTER CURRENT: Tell a worker "after finishing current, do X". Sets up the NEXT task.
  EXAMPLE: {"worker_id": "w2", "task": "HARVEST", "after_current": true, "target": {"tile": [5,10], "type": "rock"}}
- NEW: Replace a worker's current orders with a fresh directive (use sparingly — interrupts progress).
- STOP: Only use to cancel a task that is no longer needed (wastes progress)."""
    parts.append(continuation_note)

    # -- QUEUE/CLEAR_QUEUE documentation --
    queue_note = """NEW: QUEUE orders (persistent goals — auto-advance on completion):
  HARVEST queue: {"worker_id": "w1", "task": "QUEUE", "target": {"tile": [x,y], "type": "rock"}, "amount": 5}
  BUILD queue:   {"worker_id": "w2", "task": "QUEUE", "target": {"tile": [x,y]}, "building_type": "house"}
  CLEAR_QUEUE:   {"worker_id": "w3", "task": "CLEAR_QUEUE"}
  CONTINUE:      {"worker_id": "w4", "task": "CONTINUE"}
  
  QUEUE appends a goal to the worker's task list. The worker will auto-advance
  through the queue, harvesting until the amount is reached before moving on.
  CLEAR_QUEUE discards all pending goals for that worker.
  CONTINUE leaves the worker on their current task (no-op)."""
    parts.append(queue_note)

    return "\n\n".join(parts)
