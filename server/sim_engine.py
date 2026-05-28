"""
Simulation Engine for Emergent.
Core game loop that advances civilization state each tick.
Handles worker FSM, movement, harvesting, food system, starvation,
resource depletion/regrowth, and zone control.
"""

import math
import random
from typing import Dict, List, Optional, Tuple

from server.state_types import (
    WorldState, CivState, MemberState, Tile, TileType, TaskType, Role,
    CharacterProfile, Building, Zone, Event, StrategicLog, FogOfWar,
    DiplomacyMessage,
    tile_from_position, zone_from_tile, distance, tile_distance
)
from server.world_gen import generate_world
from server.profile_loader import get_profile_by_filename
from server.building_data import (
    BUILDING_TYPES, next_building_id, can_afford, deduct_cost,
    FACTORY_UPKEEP, PASSIVE_YIELDS, EQUIPMENT_RECIPES,
    SUBSISTENCE_BUILDINGS, can_afford_equipment, deduct_equipment_cost
)
from server.session_logger import session_logger


# Tile type codes for compact serialization
TILE_TYPE_CODE = {
    TileType.EMPTY: 0,
    TileType.FOREST: 1,
    TileType.ROCK: 2,
    TileType.GOLD: 3,
    TileType.BUILDING: 4,
    TileType.ANIMAL: 5,
}

CODE_TO_TILE_TYPE = {v: k for k, v in TILE_TYPE_CODE.items()}

# Movement speed: 6 tiles per day (increased from 4 for faster response)
MOVE_SPEED = 6.0  # tiles/day (increased from 4 for faster response)
RETREAT_SPEED = 12.0  # tiles/day (2x normal)
TICKS_PER_DAY = 24

# Harvest duration in ticks
HARVEST_DURATION = 12

# Food consumption per member per day
FOOD_PER_MEMBER_PER_DAY = 0.2

# Forest regrow time in days
FOREST_REGROW_DAYS = 10.0

# Maximum event log size
MAX_EVENTS = 100

# Emergency LLM call cooldown: 60 real seconds = 60 ticks at 1x speed
EMERGENCY_COOLDOWN_TICKS = 60

# Day after which fallback auto-assignment is disabled (LLM takes over)
FALLBACK_DISABLE_DAY = 15.0

# Vision radius for fog of war (§9)
VISION_RANGE = 8

# Decay: after 5 days without contact, resource values show 'unknown'
FOG_DECAY_DAYS = 5.0

# Arrival threshold for movement
ARRIVAL_THRESHOLD = 0.1

# Combat stat lookup tables
WEAPON_BONUS = {
    None: 0, "": 0,
    "wood_sword": 1, "stone_sword": 2, "bronze_sword": 3,
    "iron_sword": 4, "steel_sword": 5,
}
ARMOR_BONUS = {
    None: 0, "": 0,
    "wood_armor": 1, "stone_armor": 2, "bronze_armor": 3,
    "iron_armor": 4, "steel_armor": 5,
}
SHIELD_BONUS = {
    None: 0, "": 0,
    "wood_shield": 1, "stone_shield": 1, "bronze_shield": 2,
    "iron_shield": 2, "steel_shield": 3,
}


class HardcodedAI:
    """Basic hardcoded AI that follows a preset build order and responds to threats."""

    def __init__(self, engine):
        self.engine = engine

    def run_daily(self, civ: CivState):
        """Called once per day per civ. Issues orders based on state."""
        world = self.engine.world
        vault = civ.vault

        workers = [m for m in civ.members.values() if m.role == Role.WORKER]
        idle_workers = [m for m in workers if m.task == TaskType.IDLE]
        houses = [b for b in civ.buildings if b.type == 'house' and b.build_progress >= 1.0]
        farms = [b for b in civ.buildings if b.type == 'farm' and b.build_progress >= 1.0]
        tree_farms = [b for b in civ.buildings if b.type == 'tree_farm' and b.build_progress >= 1.0]
        gardening_plots = [b for b in civ.buildings if b.type == 'gardening_plot' and b.build_progress >= 1.0]
        building_under_construction = [b for b in civ.buildings if b.build_progress < 1.0]

        while idle_workers:
            w = idle_workers[0]
            assigned = False
            food_buildings_count = len(farms) + len(tree_farms) + len(gardening_plots)

            # Phase 0: EMERGENCY — if food critical, build cheapest food source
            food_per_day = len(civ.members) * FOOD_PER_MEMBER_PER_DAY
            food_days = vault.get('food', 0) / food_per_day if food_per_day > 0 else 99
            food_under_construction = [b for b in building_under_construction
                                       if b.type in ('farm', 'tree_farm', 'gardening_plot')]
            if food_days < 3.0 and len(food_under_construction) == 0:
                # Prefer gardening plot (cheapest)
                if can_afford(vault, 'gardening_plot'):
                    tile = self._find_empty_tile_near_spawn(civ)
                    if tile:
                        self.engine._assign_build_task(w, tile, 'gardening_plot', civ)
                        idle_workers.pop(0)
                        assigned = True
                elif can_afford(vault, 'tree_farm'):
                    tile = self._find_forest_tile_near_spawn(civ)
                    if tile:
                        self.engine._assign_build_task(w, tile, 'tree_farm', civ)
                        idle_workers.pop(0)
                        assigned = True
            if assigned:
                continue

            # Phase 1: Food buildings FIRST — build if production doesn't cover consumption
            actual_food_prod = sum(PASSIVE_YIELDS.get(b.type, {}).get('food', 0)
                                    for b in civ.buildings if b.build_progress >= 1.0)
            needed_food_prod = len(civ.members) * FOOD_PER_MEMBER_PER_DAY
            if actual_food_prod < needed_food_prod * 1.2:
                # Phase 1a: Gardening plot (cheapest, fastest bootstrap)
                if can_afford(vault, 'gardening_plot'):
                    tile = self._find_empty_tile_near_spawn(civ)
                    if tile:
                        self.engine._assign_build_task(w, tile, 'gardening_plot', civ)
                        idle_workers.pop(0)
                        assigned = True
                # Phase 1b: Breeding pen (rare but extremely efficient — requires animal tile)
                if not assigned and can_afford(vault, 'breeding_pen'):
                    tile = self._find_animal_tile_near_spawn(civ)
                    if tile:
                        self.engine._assign_build_task(w, tile, 'breeding_pen', civ)
                        idle_workers.pop(0)
                        assigned = True
                # Phase 1c: Tree farms
                if not assigned and can_afford(vault, 'tree_farm'):
                    tile = self._find_forest_tile_near_spawn(civ)
                    if tile:
                        self.engine._assign_build_task(w, tile, 'tree_farm', civ)
                        idle_workers.pop(0)
                        assigned = True
                # Phase 1c: Regular farms
                if not assigned and can_afford(vault, 'farm'):
                    tile = self._find_empty_tile_near_spawn(civ)
                    if tile:
                        self.engine._assign_build_task(w, tile, 'farm', civ)
                        idle_workers.pop(0)
                        assigned = True
            if assigned:
                continue

            # Phase 2: Houses (need housing for population/reproduction)
            non_food_construction = [b for b in building_under_construction
                                     if b.type not in ('farm', 'tree_farm', 'gardening_plot', 'breeding_pen')]
            if len(houses) < 2 and len(non_food_construction) == 0:
                if can_afford(vault, 'house'):
                    tile = self._find_empty_tile_near_spawn(civ)
                    if tile:
                        self.engine._assign_build_task(w, tile, 'house', civ)
                        idle_workers.pop(0)
                        assigned = True
            if assigned:
                continue

            # Phase 3: Stone mine
            stone_mines = [b for b in civ.buildings if b.type == 'stone_mine' and b.build_progress >= 1.0]
            if len(stone_mines) < 1:
                if can_afford(vault, 'stone_mine'):
                    tile = self._find_rock_tile_near_spawn(civ)
                    if tile:
                        self.engine._assign_build_task(w, tile, 'stone_mine', civ)
                        idle_workers.pop(0)
                        assigned = True
                elif vault.get('stone', 0) < 10 and len(idle_workers) > 0:
                    # Stone too low for stone_mine — harvest rock to bootstrap
                    w = idle_workers[0]
                    rock_tile = self._find_resource_tile(civ, 'rock', 30)
                    if rock_tile and self.engine:
                        self.engine._assign_harvest_task(w, rock_tile, civ)
                        idle_workers.pop(0)
                        assigned = True
            if assigned:
                continue

            # Phase 4: Gold mint
            gold_mints = [b for b in civ.buildings if b.type == 'gold_mint' and b.build_progress >= 1.0]
            if len(gold_mints) < 1:
                if can_afford(vault, 'gold_mint'):
                    tile = self._find_gold_tile_near_spawn(civ)
                    if tile:
                        self.engine._assign_build_task(w, tile, 'gold_mint', civ)
                        idle_workers.pop(0)
                        assigned = True
            if assigned:
                continue

            # Phase 5: Barracks
            if len(houses) >= 2 and not any(b.type == 'barracks' for b in civ.buildings):
                if can_afford(vault, 'barracks'):
                    tile = self._find_empty_tile_near_spawn(civ)
                    if tile:
                        self.engine._assign_build_task(w, tile, 'barracks', civ)
                        idle_workers.pop(0)
                        assigned = True
            if assigned:
                continue

            # Phase 6: Armory
            if len(houses) >= 2 and not any(b.type == 'armory' for b in civ.buildings):
                if can_afford(vault, 'armory'):
                    tile = self._find_empty_tile_near_spawn(civ)
                    if tile:
                        self.engine._assign_build_task(w, tile, 'armory', civ)
                        idle_workers.pop(0)
                        assigned = True
            if assigned:
                continue

            # Phase 7: Bronze Foundry
            if not any(b.type == 'bronze_foundry' for b in civ.buildings):
                if can_afford(vault, 'bronze_foundry'):
                    tile = self._find_empty_tile_near_spawn(civ)
                    if tile:
                        self.engine._assign_build_task(w, tile, 'bronze_foundry', civ)
                        idle_workers.pop(0)
                        assigned = True
            if assigned:
                continue

            # No more build orders possible — leave worker idle (fallback handles harvesting)
            break

    def _find_empty_tile_near_spawn(self, civ, radius=15):
        """Find an empty tile near the civ's spawn corner."""
        sx, sy = civ.spawn_corner
        best = None
        best_dist = float('inf')
        for (tx, ty), tile in self.engine.world.tiles.items():
            if tile.type != TileType.EMPTY:
                continue
            if tile.building_id is not None:
                continue
            dist = ((tx - sx)**2 + (ty - sy)**2) ** 0.5
            if dist > radius:
                continue
            # Check not targeted by another build
            taken = False
            for m in civ.members.values():
                if m.task_target and m.task_target.get('task') == 'BUILD':
                    if tuple(m.task_target.get('tile', ())) == (tx, ty):
                        taken = True
                        break
            if taken:
                continue
            if dist < best_dist:
                best_dist = dist
                best = (tx, ty)
        return best

    def _find_forest_tile_near_spawn(self, civ, radius=20):
        return self._find_resource_tile(civ, 'forest', radius)

    def _find_rock_tile_near_spawn(self, civ, radius=25):
        return self._find_resource_tile(civ, 'rock', radius)

    def _find_gold_tile_near_spawn(self, civ, radius=30):
        return self._find_resource_tile(civ, 'gold', radius)

    def _find_animal_tile_near_spawn(self, civ, radius=35):
        return self._find_resource_tile(civ, 'animal', radius)

    def _find_resource_tile(self, civ, resource_type, radius):
        sx, sy = civ.spawn_corner
        best = None
        best_dist = float('inf')
        for (tx, ty), tile in self.engine.world.tiles.items():
            if tile.type.value != resource_type:
                continue
            if tile.building_id is not None:
                continue
            if tile.resource_amount <= 0:
                continue
            dist = ((tx - sx)**2 + (ty - sy)**2) ** 0.5
            if dist > radius:
                continue
            taken = False
            for m in civ.members.values():
                if m.task_target and m.task_target.get('task') == 'BUILD':
                    if tuple(m.task_target.get('tile', ())) == (tx, ty):
                        taken = True
                        break
            if taken:
                continue
            if dist < best_dist:
                best_dist = dist
                best = (tx, ty)
        return best


class CouncilSystem:
    """Manages the daily LLM-driven council for each civ."""

    def __init__(self, engine):
        self.engine = engine
        self.audit_logger = None  # initialized lazily
        self._llm_enabled = True  # can be disabled for testing
        self._last_responses = {}  # civ_id -> {leader_response, generals: {gen_id: response}}
        self._call_log = []  # for chat overlay: list of {day, civ_id, agent, reasoning, actions}
        self._last_orders = {}  # civ_id -> list of order results from last council
        self._pending_tasks = []  # track in-flight council asyncio tasks for cancellation on new_game
        self._council_tasks_in_flight = 0  # Fix 1: counter-based completion tracking
        self._council_in_progress = False  # Fix 1: aggregate progress flag

    def _get_audit_logger(self):
        if self.audit_logger is None:
            try:
                from server.audit_logger import AuditLogger
                self.audit_logger = AuditLogger()
            except ImportError:
                pass
        return self.audit_logger

    def _cleanup_pending_tasks(self):
        """Remove completed/cancelled tasks from pending list."""
        self._pending_tasks = [t for t in self._pending_tasks if not t.done()]

    def _decrement_in_flight(self, _task=None):
        """Fix 1: Decrement the in-flight task counter and reset progress flag when all done."""
        self._council_tasks_in_flight -= 1
        if self._council_tasks_in_flight <= 0:
            self._council_in_progress = False

    def cancel_pending_tasks(self):
        """Cancel all in-flight council tasks. Called before new_game replaces world."""
        for task in self._pending_tasks:
            if not task.done():
                task.cancel()
        self._pending_tasks.clear()

    async def run_council(self, civ_id: str):
        """Run the daily council for one civ. Async because LLM calls are async."""
        world = self.engine.world
        civ = world.civs.get(civ_id)
        if not civ or len(civ.members) == 0:
            return  # Civ eliminated — nothing to do

        # Capture generation at entry — discard results if world is replaced mid-flight
        _gen_at_entry = self.engine._generation

        # Bootstrap guard — don't let LLM override HardcodedAI before Day 15
        if world.day < 15.0:
            return

        day = int(world.day)
        enemy_id = 'B' if civ_id == 'A' else 'A'
        enemy_civ = world.civs.get(enemy_id)

        # Step 1: Leader LLM call
        from server.prompt_builder import build_leader_prompt
        from server.llm_client import call_llm, parse_leader_response
        import time

        leader_prompt = build_leader_prompt(civ, world, enemy_civ)
        start = time.time()

        try:
            raw = await call_llm(leader_prompt, max_tokens=2048, response_prefill='{"reasoning": ')
        except Exception:
            raw = None
        latency = int((time.time() - start) * 1000)

        leader_response = parse_leader_response(raw) if raw else None

        # Audit log
        audit = self._get_audit_logger()
        if audit:
            entry = audit.create_entry(
                call_id=f"{civ_id}-leader-day-{day}",
                sim_day=day, civ=civ_id, agent="leader",
                agent_id=f"leader-{civ_id.lower()}",
                trigger="daily_council",
                model="deepseek-chat", provider="deepseek",
                prompt_text=leader_prompt,
                response_raw=raw,
                parse_status="ok" if leader_response else "failed",
                latency_ms=latency
            )
            if leader_response:
                entry["response_parsed"] = leader_response
            audit.log_call(entry)

        # Also log to session logger
        session_logger.log('llm_call',
            civ=civ_id,
            agent='leader',
            agent_id=f'leader-{civ_id.lower()}',
            parse_status='ok' if leader_response else 'failed',
            latency_ms=latency,
            prompt_summary=leader_prompt[:200] if leader_prompt else '',
            response_summary=leader_response.get('reasoning', '')[:200] if leader_response else '',
            tick=self.engine.world.tick if self.engine.world else 0,
            day=day,
        )

        if not leader_response:
            self.engine._log_event("COUNCIL_FAILED", civ_id, f"Leader LLM call failed on Day {day}")
            # Fall back to hardcoded AI for this day
            return

        # Stale guard — if new_game() replaced the world while we were running, discard results
        if self.engine._generation != _gen_at_entry:
            return

        # Step 2: Apply Leader decisions
        reasoning = leader_response.get("reasoning", "")

        # Update strategic log
        sl = civ.strategic_log
        new_goals = leader_response.get("strategic_goals", [])
        if new_goals:
            sl.active_goals = [{"day": day, "goal": g.get("goal", ""), "target_day": g.get("target_day")} for g in new_goals]

        sl.recent_decisions.append({"day": day, "summary": reasoning[:200]})
        # Prune to 7 days
        cutoff = day - 7
        sl.recent_decisions = [d for d in sl.recent_decisions if d["day"] >= cutoff]

        # Apply civilian_policy
        cp = leader_response.get("civilian_policy", {})
        if cp:
            civ._civilian_policy = cp  # store for fallback loop to use

        # Apply population_policy
        pop_policy = leader_response.get("population_policy", "GROW")
        civ._population_policy = pop_policy

        # Store for chat overlay
        self._call_log.append({
            "day": day, "civ_id": civ_id, "agent": "leader",
            "agent_id": f"leader-{civ_id.lower()}",
            "reasoning": reasoning,
            "directives": leader_response.get("directives", []),
            "policies": {"civilian": cp, "population": pop_policy}
        })

        self.engine._log_event("LEADER_COUNCIL", civ_id, f"Leader reasoning: {reasoning[:100]}")

        # Step 3: For each general, call LLM with directive
        directives = leader_response.get("directives", [])
        generals = [m for m in civ.members.values() if m.role.value == 'general']

        for gen in generals:
            # Find directive for this general
            gen_directive = None
            for d in directives:
                if d.get("general_id") == gen.id:
                    gen_directive = d
                    break
            if gen_directive is None and directives:
                gen_directive = directives[0]  # fallback to first directive

            # Skip MERCENARY priority — handled separately in M4-5
            if gen_directive and gen_directive.get("priority") == "MERCENARY":
                continue

            await self._run_general_council(civ_id, gen, gen_directive, enemy_civ)

        # Step 4: Handle MERCENARY directives
        for d in directives:
            if d.get('priority') == 'MERCENARY' or d.get('type') == 'MERCENARY':
                self._spawn_mercenary(civ_id)

        # Step 5: Handle diplomacy
        outgoing = leader_response.get('diplomacy_outgoing')
        if outgoing and enemy_civ:
            msg_type = outgoing.get('type', 'MESSAGE')
            if msg_type == 'SURRENDER':
                # Check surrender conditions: below 25% enemy pop AND <=3 days food
                food_days = civ.vault.get('food', 0) / (len(civ.members) * 0.2) if civ.members else 0
                pop_ratio = len(civ.members) / len(enemy_civ.members) if enemy_civ.members else 1
                if pop_ratio < 0.25 and food_days <= 3:
                    world.game_over = {'winner': enemy_id, 'loser': civ_id, 'reason': 'surrender', 'day': day}
                    world.paused = True
                    self.engine._log_event('SURRENDER', civ_id, f'{civ.profile.civ_name} surrenders!')
            else:
                # Create diplomatic message
                msg = DiplomacyMessage(
                    id=f'diplo-{day}-{civ_id}',
                    type=msg_type,
                    from_civ=civ_id,
                    to_civ=enemy_id,
                    day=day,
                    terms_text=outgoing.get('terms', ''),
                    duration_days=outgoing.get('duration_days', 0),
                    reasoning=outgoing.get('reasoning', '')
                )
                world.diplomacy_messages.append(msg)
                self.engine._log_event('DIPLOMACY_SENT', civ_id, f'Sent {msg_type} to Civ {enemy_id}')

                # Milestone: FIRST_DIPLOMACY — first diplomatic message sent
                if not self.engine._milestones.get('FIRST_DIPLOMACY'):
                    self.engine._milestones['FIRST_DIPLOMACY'] = True
                    self.engine._log_event('MILESTONE', civ_id,
                                           f'FIRST_DIPLOMACY: {civ_id} sent a diplomatic message!')
                    session_logger.log('milestone_event', type='FIRST_DIPLOMACY',
                                       civ=civ_id, day=day)

        # Step 6: Handle diplomacy responses
        response = leader_response.get('diplomacy_response')
        if response:
            # Find pending message from enemy
            pending = [m for m in world.diplomacy_messages
                       if m.to_civ == civ_id and not m.accepted and m.day >= day - 1]
            if pending:
                msg = pending[0]
                if response.get('accept'):
                    msg.accepted = True
                    # Register agreement
                    world.agreements.append({
                        'id': msg.id,
                        'type': msg.type,
                        'start_day': day,
                        'duration_days': msg.duration_days,
                        'terms_text': msg.terms_text,
                        'proposer': msg.from_civ,
                        'compliance_a': True,
                        'compliance_b': True
                    })
                    # Update strategic log
                    civ.strategic_log.diplomatic_agreements.append(world.agreements[-1])
                    self.engine._log_event('DIPLOMACY_ACCEPTED', civ_id,
                                          f'Accepted {msg.type} from Civ {msg.from_civ}')

    async def _run_general_council(self, civ_id, general, directive, enemy_civ):
        """Run LLM call for one general and execute their orders."""
        world = self.engine.world
        civ = world.civs[civ_id]
        day = int(world.day)

        # Capture generation at entry — discard results if world is replaced mid-flight
        _gen_at_entry = self.engine._generation

        from server.prompt_builder import build_general_prompt
        from server.llm_client import call_llm, parse_general_response, GENERAL_MODEL
        import time

        # Build list of other generals' assignments for SITREP
        other_assignments = []
        for og in [m for m in civ.members.values() if m.role.value == 'general' and m.id != general.id]:
            og_workers = [m for m in civ.members.values()
                          if m.role == Role.WORKER and m.general_id == og.id]
            summary = ", ".join(
                f"{w.id}→{w.task.value}" + (f"({w.task_target.get('building_type','')})" if w.task_target else "")
                for w in og_workers[:5]
            ) if og_workers else "(no workers)"
            other_assignments.append({'general_id': og.id, 'summary': summary})

        gen_prompt = build_general_prompt(civ, world, general, directive, enemy_civ,
                                          other_generals_assignments=other_assignments)
        start = time.time()

        try:
            raw = await call_llm(gen_prompt, model=GENERAL_MODEL, max_tokens=1500, response_prefill='{"reasoning": ')
        except Exception:
            raw = None
        latency = int((time.time() - start) * 1000)

        gen_response = parse_general_response(raw) if raw else None

        # Audit log
        audit = self._get_audit_logger()
        if audit:
            entry = audit.create_entry(
                call_id=f"{civ_id}-{general.id}-day-{day}",
                sim_day=day, civ=civ_id, agent="general",
                agent_id=general.id,
                trigger="daily_council",
                model="deepseek-chat", provider="deepseek",
                prompt_text=gen_prompt,
                response_raw=raw,
                parse_status="ok" if gen_response else "failed",
                latency_ms=latency
            )
            if gen_response:
                entry["response_parsed"] = gen_response
            audit.log_call(entry)

        # Also log to session logger
        session_logger.log('llm_call',
            civ=civ_id,
            agent='general',
            agent_id=general.id,
            parse_status='ok' if gen_response else 'failed',
            latency_ms=latency,
            prompt_summary=gen_prompt[:200] if gen_prompt else '',
            response_summary=gen_response.get('reasoning', '')[:200] if gen_response else '',
            tick=self.engine.world.tick if self.engine.world else 0,
            day=day,
        )

        if not gen_response:
            return  # General falls back to fallback loop

        # Stale guard — if new_game() replaced the world while we were running, discard results
        if self.engine._generation != _gen_at_entry:
            return

        reasoning = gen_response.get("reasoning", "")
        orders = gen_response.get("orders", [])
        building_orders = gen_response.get("building_orders", [])

        # Execute worker orders
        actions_taken = []
        actions_rejected = []
        order_results = []

        for order in orders:
            result = self._execute_worker_order(civ, order, general)
            # Determine rejection reason
            rejection_reason = ''
            if not result:
                w = civ.members.get(order.get('worker_id'))
                if w and w.task in (TaskType.BUILD, TaskType.MOVING) and w.task_target and w.task_target.get('task') == 'BUILD':
                    rejection_reason = 'worker_busy_building'
                elif w and w.hp <= 0:
                    rejection_reason = 'worker_dead'
                elif w and w.role.value != 'worker':
                    rejection_reason = 'not_a_worker'
                else:
                    rejection_reason = 'invalid_target'
            # Compute ETA for worker_busy_building
            eta_day = None
            if not result and rejection_reason == 'worker_busy_building':
                w = civ.members.get(order.get('worker_id'))
                if w and w.task_target:
                    ttile = tuple(w.task_target.get('tile', (0, 0)))
                    for b in civ.buildings:
                        if b.tile == ttile:
                            remaining_days = b.build_time_days * (1.0 - b.build_progress)
                            eta_day = day + remaining_days
                            break
            # Track for order feedback loop (Fix 6)
            order_results.append({
                'worker_id': order.get('worker_id', '?'),
                'task': order.get('task', ''),
                'building_type': order.get('building_type') or (order.get('target') or {}).get('type', ''),
                'accepted': result,
                'rejection_reason': rejection_reason,
                'eta_day': eta_day,
                'day': day,
            })
            # Log order result to session logger
            session_logger.log('order_result',
                civ=civ_id,
                worker_id=order.get('worker_id','?'),
                task=order.get('task',''),
                building_type=order.get('building_type') or (order.get('target') or {}).get('type',''),
                accepted=result,
                rejection_reason=rejection_reason,
                tick=self.engine.world.tick if self.engine.world else 0,
                day=day,
            )
            if result:
                actions_taken.append(order)
            else:
                actions_rejected.append(order)
        self._last_orders[civ_id] = order_results
        # Also store on civ so prompt builder can read it (Fix 1)
        civ._last_orders = order_results

        # Execute building orders (CRAFT, RUSH, BRIBE)
        for border in building_orders:
            result = self._execute_building_order(civ, border)
            if result:
                actions_taken.append(border)
            else:
                actions_rejected.append(border)

        # Store for chat overlay
        self._call_log.append({
            "day": day, "civ_id": civ_id, "agent": "general",
            "agent_id": general.id,
            "reasoning": reasoning,
            "orders_count": len(actions_taken),
            "rejected_count": len(actions_rejected)
        })

        self.engine._log_event("GENERAL_COUNCIL", civ_id,
                               f"{general.id} issued {len(actions_taken)} orders")

    def _execute_worker_order(self, civ, order, general):
        """Execute a single worker order from general output. Returns True if successful."""
        worker_id = order.get("worker_id")
        task_name = order.get("task", "")

        worker = civ.members.get(worker_id)
        if not worker or worker.hp <= 0:
            return False  # dead or nonexistent
        if worker.role.value != 'worker':
            return False  # can't order leaders/generals

        tile = order.get("tile")

        # STOP handler: can override ANY task including BUILD (bypasses the BUILD guard below)
        if task_name == "STOP":
            worker.task = TaskType.IDLE
            worker.target = None
            worker.task_target = None
            worker.task_progress = 0.0
            if hasattr(worker, '_auto_assigned'):
                del worker._auto_assigned
            if hasattr(worker, '_assigning_tick'):
                del worker._assigning_tick
            return True

        # CONTINUE handler: no-op — worker stays on current task
        if task_name == "CONTINUE":
            return True  # worker keeps current task, no change needed

        # CLEAR_QUEUE handler: empties worker's pending queue
        if task_name == "CLEAR_QUEUE":
            worker.task_queue.clear()
            if hasattr(worker, '_current_goal'):
                worker._current_goal = None
            worker.task = TaskType.IDLE
            worker.target = None
            worker.task_target = None
            worker.task_progress = 0.0
            if hasattr(worker, '_auto_assigned'):
                del worker._auto_assigned
            if hasattr(worker, '_assigning_tick'):
                del worker._assigning_tick
            return True

        # QUEUE handler: appends a persistent goal to the worker's queue
        if task_name == "QUEUE":
            target = order.get("target", {})
            # Goal type: if target.type is a resource, goal is HARVEST. If building_type, goal is BUILD.
            raw_goal = order.get("goal_type", "") or target.get("type", "") or ""
            # Order.get can also have "building_type" at top level
            btype = order.get("building_type", "") or target.get("type", "")
            # Determine if target type is a resource or a building
            from server.building_data import BUILDING_TYPES
            if raw_goal in ("HARVEST",):
                goal_type = "HARVEST"
            elif raw_goal in ("BUILD",):
                goal_type = "BUILD"
            elif raw_goal in ("MOVE_TO",):
                goal_type = "MOVE_TO"
            elif raw_goal in ("forest", "rock", "gold", "animal"):
                goal_type = "HARVEST"
            elif raw_goal in BUILDING_TYPES:
                goal_type = "BUILD"
            else:
                goal_type = "HARVEST"  # sensible default
            tile = tuple(target.get("tile", order.get("tile", [0, 0])))

            queue_entry = {"goal": goal_type, "collected": 0}
            if goal_type == "HARVEST":
                queue_entry["resource"] = target.get("type", "")
                queue_entry["amount"] = order.get("amount", 5)
                queue_entry["tile"] = tile
            elif goal_type == "BUILD":
                queue_entry["building_type"] = btype
                queue_entry["tile"] = tile
            elif goal_type == "MOVE_TO":
                queue_entry["tile"] = tile

            worker.task_queue.append(queue_entry)
            # If worker is IDLE, start the queue head immediately
            if worker.task == TaskType.IDLE:
                self._start_queue_head(worker, civ)
            return True

        # AUTO-ASSIGNED OVERRIDE: workers auto-assigned by fallback CAN be reassigned
        # Check if worker is mid-task but it was auto-assigned (not an LLM directive)
        if getattr(worker, '_auto_assigned', False):
            # Worker is busy from fallback auto-assignment — clear the flag and allow override
            # The worker stays on its current task (will finish harvest / arrive at building)
            # but the LLM's order can override it
            if hasattr(worker, '_auto_assigned'):
                del worker._auto_assigned
            if hasattr(worker, '_assigning_tick'):
                del worker._assigning_tick
            # Clear current task so the LLM order can set a new one below
            worker.task = TaskType.IDLE
            worker.task_target = None

        # Don't override workers mid-task — they must finish their current job first
        if worker.task in (TaskType.BUILD, TaskType.MOVING) and worker.task_target:
            tt = worker.task_target
            if tt.get('task') == 'BUILD':
                current_btype = tt.get('building_type', '')
                current_tile = tuple(tt.get('tile', ()))
                # Get the new order's target
                new_btype = order.get('building_type') or (order.get('target') or {}).get('type', '')
                new_tile_raw = order.get('tile') or (order.get('target') or {}).get('tile')
                new_tile = tuple(new_tile_raw) if new_tile_raw else None
                # Allow only if the new order is the SAME building at the SAME tile
                is_same_job = (current_btype == new_btype and (not new_tile or current_tile == new_tile))
                if not is_same_job:
                    # Exception: if food is critical, allow reassigning to food buildings
                    food_per_day = len(civ.members) * FOOD_PER_MEMBER_PER_DAY
                    food_days = civ.vault.get('food', 0) / food_per_day if food_per_day > 0 else 999
                    if food_days < 2.0 and new_btype in SUBSISTENCE_BUILDINGS:
                        pass  # allow — food is critical, override anything
                    else:
                        return False  # protected: don't reassign mid-task

        if task_name == "HARVEST":
            # Guard: don't override ANY building worker — they must finish first
            if worker.task in (TaskType.BUILD, TaskType.MOVING) and worker.task_target:
                if worker.task_target.get('task') == 'BUILD':
                    return False  # let them finish building
            target = order.get("target")
            if not target or not isinstance(target, dict):
                return False  # LLM sent null/invalid target — skip
            t_tile = tuple(target.get("tile", [0, 0]))
            if t_tile[0] == 0 and t_tile[1] == 0:
                return False
            # Validate the expected resource type matches the world tile
            expected_type = target.get("type", "")
            if expected_type:
                world_tile = self.engine.world.tiles.get(t_tile)
                # NEW GUARD: reject HARVEST on BUILDING tiles (passive buildings can't be harvested)
                if world_tile and world_tile.type == TileType.BUILDING:
                    return False  # buildings cannot be manually harvested
                if world_tile:
                    type_mismatch = False
                    type_name = world_tile.type.value  # "forest", "rock", "gold", "animal"
                    if expected_type == "rock" and type_name != "rock":
                        type_mismatch = True
                    elif expected_type == "forest" and type_name != "forest":
                        type_mismatch = True
                    elif expected_type == "gold" and type_name != "gold":
                        type_mismatch = True
                    elif expected_type == "animal" and type_name != "animal":
                        type_mismatch = True
                    if type_mismatch:
                        return False  # LLM expected a different resource type at this tile
            self.engine._assign_harvest_task(worker, t_tile, civ)
            return True

        elif task_name == "BUILD":
            target = order.get("target")
            if isinstance(target, dict):
                building_type = target.get("type", order.get("building_type", ""))
                b_tile_raw = target.get("tile", tile)
                b_tile = tuple(b_tile_raw) if b_tile_raw else None
            else:
                building_type = order.get("building_type", "")
                b_tile = tuple(tile) if tile else None
            if not b_tile or not building_type:
                return False
            if building_type not in BUILDING_TYPES:
                return False  # unknown building type
            self.engine._assign_build_task(worker, b_tile, building_type, civ)
            return True

        elif task_name == "MOVE":
            target = order.get("target")
            if isinstance(target, dict) and target.get("tile"):
                tile = target.get("tile")
            if tile:
                worker.task = TaskType.MOVING
                worker.target = (float(tile[0]), float(tile[1]))
                worker.task_target = None
                return True

        elif task_name == "GUARD":
            target = order.get("target")
            if isinstance(target, dict) and target.get("tile"):
                tile = target.get("tile")
            if tile:
                worker.task = TaskType.GUARD
                worker.target = (float(tile[0]), float(tile[1]))
                worker.task_target = {"task": "GUARD", "tile": tuple(tile)}
                return True

        elif task_name == "PATROL":
            waypoints = order.get("waypoints", [])
            if waypoints and self.engine._has_barracks(civ):
                first_wp = waypoints[0]
                worker.task = TaskType.PATROL
                worker.target = (float(first_wp[0]), float(first_wp[1]))
                worker.task_target = {"waypoints": [tuple(wp) for wp in waypoints], "current_wp": 0}
                return True

        elif task_name == "EQUIP":
            item = order.get("item")
            if item:
                worker.task = TaskType.EQUIP
                worker.task_target = {"item": item}
                return True

        elif task_name == "DEMOLISH":
            target = order.get("building_id") or order.get("target")
            if target and worker.equipment:  # requires weapon
                return self.engine._assign_demolish(worker, target, civ)

        elif task_name == "RETREAT":
            worker.task = TaskType.RETREAT
            worker.task_target = {"task": "RETREAT"}
            worker.target = None
            return True

        elif task_name == "ARMORY_WORK":
            target_bldg = order.get("target_building")
            if target_bldg:
                for b in civ.buildings:
                    if b.id == target_bldg and b.type == 'armory' and b.build_progress >= 1.0:
                        worker.task = TaskType.MOVING
                        worker.target = (float(b.tile[0]), float(b.tile[1]))
                        worker.task_target = {"task": "ARMORY_WORK", "building_id": b.id}
                        # No assigned_workers.append — armory detects workers by proximity
                        return True

        return False  # unknown task

    def _validate_queue_tile(self, entry):
        """Validate that a queue entry's target tile is still valid.
        Returns True if the tile can be used, False if the entry is stale."""
        from server.building_data import BUILDING_TYPES as BT
        tile = entry.get("tile")
        if not tile:
            return False
        world_tile = self.engine.world.tiles.get(tile)
        if not world_tile:
            return False
        if entry.get("goal") == "HARVEST":
            required = entry.get("resource", "")
            if required and world_tile.type.value != required:
                return False
            if world_tile.resource_amount <= 0:
                return False
        elif entry.get("goal") == "BUILD":
            btype = entry.get("building_type", "")
            bt = BT.get(btype, {})
            on_resource = bt.get("on_resource")
            if on_resource and world_tile.type.value != on_resource:
                return False
            if not on_resource and world_tile.type != TileType.EMPTY:
                return False
            if world_tile.building_id is not None:
                return False
        return True

    def _start_queue_head(self, worker, civ):
        """Pop the first entry from the worker's task queue and start executing it.
        Returns True if started, False if queue is empty or all entries invalid."""
        while worker.task_queue:
            entry = worker.task_queue[0]  # peek
            if not self._validate_queue_tile(entry):
                worker.task_queue.pop(0)  # discard stale entry
                continue

            if entry["goal"] == "HARVEST":
                self.engine._assign_harvest_task(worker, entry["tile"], civ)
                worker._current_goal = entry
            elif entry["goal"] == "BUILD":
                self.engine._assign_build_task(worker, entry["tile"], entry["building_type"], civ)
                worker._current_goal = entry
            elif entry["goal"] == "MOVE_TO":
                worker.task = TaskType.MOVING
                worker.target = (float(entry["tile"][0]), float(entry["tile"][1]))
                worker._current_goal = entry
            return True

        worker._current_goal = None
        return False

    def _execute_building_order(self, civ, border):
        """Execute a building order (CRAFT, RUSH, BRIBE)."""
        task = border.get("task", border.get("type", ""))

        if task == "CRAFT":
            item = border.get("item", border.get("target"))
            target = border.get("target_building", border.get("target"))
            if item and target:
                return self.engine.submit_craft_order(civ.id, target, item)

        elif task == "RUSH":
            target = border.get("target_building", border.get("target"))
            if target:
                return self._execute_rush(civ, target)

        elif task == "BRIBE":
            target_worker = border.get("target_worker", border.get("target"))
            if target_worker:
                return self._execute_bribe(civ, target_worker)

        return False

    def _execute_rush(self, civ, building_id):
        """RUSH: Pay 5g per day removed from build time (ceiling)."""
        for b in civ.buildings:
            if b.id == building_id and b.build_progress < 1.0:
                bt = BUILDING_TYPES.get(b.type, {})
                total_days = bt.get('build_time_days', 1)
                remaining_days = total_days * (1.0 - b.build_progress)
                days_to_remove = math.ceil(remaining_days / 2)  # halve
                cost = 5 * max(1, days_to_remove)
                if civ.vault.get('gold', 0) >= cost:
                    civ.vault['gold'] -= cost
                    b.build_progress = min(1.0, b.build_progress + 0.5 * (1.0 - b.build_progress))
                    if b.build_progress >= 1.0:
                        # Complete construction
                        tile_obj = self.engine.world.tiles.get(b.tile)
                        if tile_obj:
                            tile_obj.type = TileType.BUILDING
                            tile_obj.building_id = b.id
                        self.engine._log_event("BUILDING_COMPLETE", civ.id, f"{b.id} RUSH-completed")
                    return True
        return False

    def _execute_bribe(self, civ, target_worker_id):
        """BRIBE: 20g, 40% base chance to defect enemy worker."""
        if civ.vault.get('gold', 0) < 20:
            return False

        # Find target worker in enemy civs
        target = None
        enemy_civ_id = None
        enemy_civ = None
        for cid, c in self.engine.world.civs.items():
            if cid == civ.id:
                continue
            if target_worker_id in c.members:
                target = c.members[target_worker_id]
                enemy_civ_id = cid
                enemy_civ = c
                break

        if not target or not enemy_civ:
            return False

        # Check distance (within 3 tiles)
        min_dist = float('inf')
        for m in civ.members.values():
            d = tile_distance(tile_from_position(m.position), tile_from_position(target.position))
            if d < min_dist:
                min_dist = d
        if min_dist > 3:
            return False

        civ.vault['gold'] -= 20

        # 40% base, modified by food
        enemy_food_days = 5  # default estimate
        if enemy_civ.members:
            efd = enemy_civ.vault.get('food', 0) / (len(enemy_civ.members) * 0.2)
            enemy_food_days = efd

        if enemy_food_days < 3:
            success_rate = 0.7  # starving enemy: +30%
        elif enemy_food_days > 10:
            success_rate = 0.2  # well-fed: -20%
        else:
            success_rate = 0.4

        if random.random() < success_rate:
            # Defect! Move worker to briber's civ
            del enemy_civ.members[target_worker_id]
            target.role = Role.WORKER
            target.task = TaskType.IDLE
            target.house_id = None
            target.general_id = None
            civ.members[target_worker_id] = target
            self.engine._log_event("BRIBE_SUCCESS", civ.id, f"Bribed {target_worker_id} from Civ {enemy_civ_id}")
            return True
        else:
            self.engine._log_event("BRIBE_FAILED", civ.id, f"Bribe of {target_worker_id} failed")
            return False

    def _spawn_mercenary(self, civ_id):
        """Spawn a mercenary unit for a civ. Costs 10g upfront."""
        civ = self.engine.world.civs[civ_id]
        if civ.vault.get('gold', 0) < 10:
            self.engine._log_event('MERCENARY_FAILED', civ_id, 'Insufficient gold (need 10g)')
            return False

        # Deduct upfront cost
        civ.vault['gold'] -= 10

        # Find unique merc ID
        merc_count = sum(1 for m in civ.members.values() if 'merc' in m.id)
        merc_id = f'merc-{civ_id.lower()}-{merc_count + 1}'

        # Spawn at capital
        spawn = (float(civ.spawn_corner[0]), float(civ.spawn_corner[1]))
        merc = MemberState(
            id=merc_id,
            role=Role.WORKER,  # mercenaries act as workers
            position=spawn,
            hp=10.0,
            task=TaskType.IDLE,
        )
        merc._mercenary = True  # flag
        merc._merc_spawn_day = self.engine.world.day
        merc._merc_upkeep_due_day = self.engine.world.day + 1  # first upkeep tomorrow
        civ.members[merc_id] = merc

        self.engine._log_event('MERCENARY_HIRED', civ_id, f'Hired {merc_id} (10 days, 5g/day)')
        return True

    def _process_mercenaries(self, civ):
        """Process mercenary upkeep and expiration at day boundary."""
        day = self.engine.world.day
        to_remove = []

        for mid, m in civ.members.items():
            if not getattr(m, '_mercenary', False):
                continue

            # Check expiration (10 days)
            if day - m._merc_spawn_day >= 10:
                to_remove.append(mid)
                self.engine._log_event('MERCENARY_EXPIRED', civ.id, f'{mid} contract expired')
                continue

            # Check upkeep due
            if day >= m._merc_upkeep_due_day:
                if civ.vault.get('gold', 0) >= 5:
                    civ.vault['gold'] -= 5
                    m._merc_upkeep_due_day = day + 1
                else:
                    to_remove.append(mid)
                    self.engine._log_event('MERCENARY_UNPAID', civ.id,
                                          f'{mid} discharged (unpaid upkeep)')

        # Remove expired/unpaid mercenaries
        for mid in to_remove:
            m = civ.members.pop(mid, None)
            if m:
                # Return gear if any
                if m.equipment:
                    civ.equipment_stockpile[m.equipment] = \
                        civ.equipment_stockpile.get(m.equipment, 0) + 1
                if m.armor:
                    civ.equipment_stockpile[m.armor] = \
                        civ.equipment_stockpile.get(m.armor, 0) + 1

    def _check_compliance(self):
        """Check if active agreements are being honored."""
        world = self.engine.world
        day = world.day
        expired = []

        for i, ag in enumerate(world.agreements):
            if day >= ag['start_day'] + ag['duration_days']:
                expired.append(i)  # Agreement expired
                continue

            if ag['type'] == 'CEASEFIRE_PROPOSAL':
                # Check if any combat happened between the two civs
                a_civ = ag.get('proposer', 'A')
                b_civ = 'B' if a_civ == 'A' else 'A'
                # Simple check: if any DEATH events between the two civs since agreement start
                for evt in world.event_log:
                    if evt.type == 'DEATH' and evt.day >= ag['start_day']:
                        if a_civ in evt.message or b_civ in evt.message:
                            # Mark non-compliant
                            if a_civ == ag['proposer']:
                                ag['compliance_a'] = False
                            else:
                                ag['compliance_b'] = False

        # Remove expired
        for i in sorted(expired, reverse=True):
            world.agreements.pop(i)

    def get_call_log(self):
        """Return the LLM call log for chat overlay display."""
        return self._call_log[-50:]  # last 50 entries

    async def _run_emergency(self, civ_id: str, general_id: str, trigger_type: str, data: dict):
        """Run an emergency LLM call for a general (§28). Fire-and-forget."""
        import json
        import time

        world = self.engine.world
        civ = world.civs.get(civ_id)
        if not civ:
            return

        general = civ.members.get(general_id)
        if not general or general.role.value != 'general':
            return  # General dead or demoted since trigger

        enemy_id = 'B' if civ_id == 'A' else 'A'
        enemy_civ = world.civs.get(enemy_id)

        from server.prompt_builder import build_general_prompt
        from server.llm_client import call_llm, parse_general_response, GENERAL_MODEL

        prompt = build_general_prompt(civ, world, general, None, enemy_civ)

        # Inject emergency context
        emergency_msg = f"\n\nEMERGENCY ({trigger_type.upper()}): {json.dumps(data)}\nReact quickly! Adjust your orders accordingly."
        prompt = prompt + emergency_msg

        start = time.time()
        try:
            raw = await call_llm(prompt, model=GENERAL_MODEL, max_tokens=800, response_prefill='{"reasoning": ', timeout=10)
        except Exception:
            raw = None
        latency = int((time.time() - start) * 1000)

        gen_response = parse_general_response(raw) if raw else None

        # Audit log
        audit = self._get_audit_logger()
        if audit:
            entry = audit.create_entry(
                call_id=f'{civ_id}-{general_id}-emergency-{trigger_type}',
                sim_day=int(world.day), civ=civ_id, agent='general',
                agent_id=general_id, trigger=f'emergency_{trigger_type}',
                model='deepseek-chat', provider='deepseek',
                prompt_text=prompt, response_raw=raw,
                parse_status='ok' if gen_response else 'failed',
                latency_ms=latency
            )
            if gen_response:
                entry['response_parsed'] = gen_response
            audit.log_call(entry)

        # Store in call log for chat overlay
        self._call_log.append({
            'day': int(world.day), 'civ_id': civ_id, 'agent': 'general',
            'agent_id': general_id,
            'trigger': f'emergency_{trigger_type}',
            'reasoning': gen_response.get('reasoning', '') if gen_response else '(failed)',
            'orders_count': len(gen_response.get('orders', [])) if gen_response else 0,
        })

        if gen_response:
            # Execute orders
            for order in gen_response.get('orders', []):
                self._execute_worker_order(civ, order, general)
            for border in gen_response.get('building_orders', []):
                self._execute_building_order(civ, border)

            self.engine._log_event('EMERGENCY_RESPONSE', civ_id,
                                    f'{general_id} responded to {trigger_type}: {gen_response.get("reasoning", "")[:100]}')
        else:
            self.engine._log_event('EMERGENCY_FAILED', civ_id,
                                    f'{general_id} emergency call for {trigger_type} failed')


class SimEngine:
    """Core simulation engine managing the tick loop and all game state mutations."""

    def __init__(self):
        self.world: Optional[WorldState] = None
        self._tick_interval: float = 1.0  # seconds between ticks (real time)
        self._general_counter: int = 0  # for generating unique general IDs
        self._dominance_streaks: dict = {}  # civ_id -> consecutive days of dominance
        self._ai = HardcodedAI(self)
        self._council = CouncilSystem(self)
        # --- Emergency LLM calls (§5, §28) ---
        self._emergency_cooldowns: dict = {}  # (civ_id, general_id) -> tick of last emergency call
        self._emergency_queue: list = []      # batched: list of (civ_id, general_id, trigger_type, data)
        self._food_at_day_boundary: Dict[str, float] = {}  # civ_id -> food vault at last day boundary
        self._generation: int = 0  # incremented on new_game, used to discard stale council results

        # Milestone tracking (fire once per game)
        self._milestones: dict = {
            'FIRST_CONTACT': False,
            'FIRST_BLOOD': False,
            'FIRST_DIPLOMACY': False,
            'FIRST_MILITARY_BUILDING': False,
            'FIRST_WEAPON': False,
        }

        self._last_council_tick = 0  # Gate 3: tick when last council fired
        self._council_cooldown_ticks = 12  # half-day minimum between councils

    def new_game(self, profile_a_filename: str, profile_b_filename: str = None, seed: int = None) -> WorldState:
        """Start a new game. Loads profiles, generates world, spawns both civs."""
        # Load profile
        profile = get_profile_by_filename(profile_a_filename)
        if profile is None:
            raise ValueError(f"Could not load profile: {profile_a_filename}")

        # Generate world
        world = generate_world(seed=seed)
        self.world = world

        # Create Civ A
        civ_a = CivState(
            id="A",
            color="blue",
            profile=profile,
            vault={
                "wood": 0.0, "stone": 0.0, "gold": 0.0, "food": 15.0,
                "bronze": 0.0, "iron": 0.0, "steel": 0.0
            },
            equipment_stockpile={},
            members={},
            buildings=[],
            general_slots=1,
            general_count=0,
            spawn_corner=(17, 17),
        )

        # Spawn position: Civ A corner ~(2,2)
        spawn_pos = (17.0, 17.0)

        # Create leader
        leader = MemberState(
            id="leader-a",
            role=Role.LEADER,
            position=spawn_pos,
            target=None,
            hp=10.0,
            task=TaskType.IDLE,
        )
        civ_a.members["leader-a"] = leader

        # Create 4 workers (all unhoused, unarmed)
        for i in range(1, 5):
            wid = f"w{i}"
            worker = MemberState(
                id=wid,
                role=Role.WORKER,
                position=spawn_pos,
                target=None,
                hp=10.0,
                task=TaskType.IDLE,
            )
            civ_a.members[wid] = worker

        world.civs["A"] = civ_a

        # Log game start event
        self._log_event("DAY_START", "A", f"Day 0 begins. Civ '{profile.civ_name}' founded.")

        # Create Civ B
        if profile_b_filename is None:
            profile_b_filename = 'peoples_collective.txt'

        profile_b = get_profile_by_filename(profile_b_filename)
        if profile_b is None:
            from server.profile_loader import load_all_profiles
            profiles = load_all_profiles()
            profile_b = next((p for p in profiles if p.name != profile.name), profiles[0] if profiles else profile)

        civ_b = CivState(
            id="B",
            color="red",
            profile=profile_b,
            vault={
                "wood": 0.0, "stone": 0.0, "gold": 0.0, "food": 15.0,
                "bronze": 0.0, "iron": 0.0, "steel": 0.0
            },
            equipment_stockpile={},
            members={},
            buildings=[],
            general_slots=1,
            general_count=0,
            spawn_corner=(66, 66),
        )

        # Spawn Civ B members: 1 leader + 4 workers at (77, 77)
        spawn_b = (66.0, 66.0)
        leader_b = MemberState(
            id="leader-b",
            role=Role.LEADER,
            position=spawn_b,
            target=None,
            hp=10.0,
            task=TaskType.IDLE,
        )
        civ_b.members["leader-b"] = leader_b
        for i in range(1, 5):
            wid = f"bw{i}"
            worker = MemberState(
                id=wid,
                role=Role.WORKER,
                position=spawn_b,
                target=None,
                hp=10.0,
                task=TaskType.IDLE,
            )
            civ_b.members[wid] = worker

        world.civs["B"] = civ_b
        self._log_event("DAY_START", "B", f"Day 0 begins. Civ '{profile_b.civ_name}' founded.")

        # Increment generation counter to invalidate in-flight council tasks
        self._generation += 1
        self._last_council_tick = 0  # reset council tracker for new game

        # Log session start
        session_logger.set_session(
            profiles={'A': profile_a_filename, 'B': profile_b_filename},
            seed=seed
        )
        session_logger.log('session_start', tick=0, day=0,
                          profiles={'A': profile_a_filename, 'B': profile_b_filename}, seed=seed)

        return world

    def tick(self) -> dict:
        """Advance simulation by one tick. Returns state diff for WebSocket push."""
        if self.world is None:
            raise RuntimeError("No game in progress. Call new_game() first.")

        world = self.world

        if world.paused or world.game_over:
            return self.get_state_snapshot()

        # Increment tick
        world.tick += 1
        world.day = world.tick / TICKS_PER_DAY

        prev_events = len(world.event_log)

        # 1. Move all MOVING members toward their targets
        for civ in world.civs.values():
            self._move_members(civ)

        # 1b. Handle MOVING workers who arrived at BUILD targets
        for civ in world.civs.values():
            self._handle_build_arrivals(civ)

        # 1b2. Process patrol waypoint advancement and retreat target assignment
        for civ in world.civs.values():
            self._process_patrol(civ)
            self._process_retreat(civ)

        # 1c. Process combat (opposing civs on same tiles) and building damage
        self._process_combat()

        # Milestone: FIRST_BLOOD — any member has died in combat
        if not self._milestones.get('FIRST_BLOOD'):
            for c in world.civs.values():
                for m in c.members.values():
                    if m.hp <= 0:
                        self._milestones['FIRST_BLOOD'] = True
                        self._log_event('MILESTONE', c.id,
                                        f'FIRST_BLOOD: {m.id} has fallen in combat!')
                        session_logger.log('milestone_event', type='FIRST_BLOOD',
                                           civ=c.id, day=world.day)
                        break
                if self._milestones['FIRST_BLOOD']:
                    break

        # 2. Process WORKING members (harvest progress)
        for civ in world.civs.values():
            self._process_harvesting(civ)

        # 2b. Process BUILDING construction progress
        for civ in world.civs.values():
            self._process_construction(civ)

        # 3. Run fallback loop for IDLE workers
        for civ in world.civs.values():
            self._run_fallback(civ)

        # 3b. Enforce §49 unhoused worker task restrictions
        for civ in world.civs.values():
            self._enforce_housing_restrictions(civ)

        # 4. Check for day boundary (tick % 24 == 0)
        if world.tick % TICKS_PER_DAY == 0:
            self._process_day_boundary()
            # Save server-side SQLite snapshot
            try:
                from server.persist import save_snapshot
                snapshot = self.get_state_snapshot()
                save_snapshot(snapshot, world.day, world.tick)
            except Exception:
                pass  # non-critical; don't crash the sim
            # If game just ended during day boundary, skip post-day processing
            if world.game_over:
                return self.get_state_snapshot()
            # Armories process at day boundary
            for civ in world.civs.values():
                self._process_armories(civ)
            # Run hardcoded AI for each civ at day boundary
            for civ in world.civs.values():
                self._ai.run_daily(civ)
            # Update fog of war and strategic log
            for civ_id, civ in world.civs.items():
                enemy_id = 'B' if civ_id == 'A' else 'A'
                enemy = world.civs.get(enemy_id)
                if enemy:
                    self._update_fog_of_war(civ, enemy)
                self._update_strategic_log(civ)

            # Milestone: FIRST_CONTACT — any civ has spotted enemy units
            if not self._milestones.get('FIRST_CONTACT'):
                for civ_id, civ in world.civs.items():
                    if civ.fog_of_war and len(civ.fog_of_war.known_units) > 0:
                        self._milestones['FIRST_CONTACT'] = True
                        self._log_event('MILESTONE', civ_id,
                                        f'FIRST_CONTACT: Civ {civ_id} has made contact with the enemy!')
                        session_logger.log('milestone_event', type='FIRST_CONTACT',
                                           civ=civ_id, day=world.day)
                        break

            # LLM council — Gate 3: event-driven dispatch
            # Fire when: (A) hard cadence, (B) idle workers waiting, (C) building completed, (D) goal deadline
            if world.day >= 15.0 and not world.game_over and self._council._llm_enabled:
                should_fire = False
                fire_reason = ""
                
                # Condition A: Hard minimum cadence — fire at least every 3 days
                ticks_since_last = world.tick - self._last_council_tick
                if ticks_since_last >= 3 * TICKS_PER_DAY:
                    should_fire = True
                    fire_reason = "cadence_3day"
                
                # Condition B: Idle workers in grace window waiting for orders
                if not should_fire and ticks_since_last >= self._council_cooldown_ticks:
                    for civ in world.civs.values():
                        idle_count = sum(1 for m in civ.members.values()
                                        if m.role == Role.WORKER and m.task == TaskType.IDLE)
                        grace_idle = sum(1 for m in civ.members.values()
                                        if m.role == Role.WORKER and m.task == TaskType.IDLE
                                        and getattr(m, '_idle_ticks', 0) >= 1
                                        and getattr(m, '_idle_ticks', 0) < 12)
                        if grace_idle > 0 or idle_count > 2:
                            should_fire = True
                            fire_reason = f"idle_workers_{civ.id}"
                            break
                
                # Condition C: Building completed this tick
                if not should_fire and ticks_since_last >= self._council_cooldown_ticks:
                    for civ in world.civs.values():
                        if any(b.build_progress >= 1.0 for b in civ.buildings
                               if getattr(b, '_just_completed', False)):
                            should_fire = True
                            fire_reason = f"building_completed_{civ.id}"
                            break
                
                # Condition D: Strategic goal deadline approaching
                if not should_fire and ticks_since_last >= self._council_cooldown_ticks:
                    for civ in world.civs.values():
                        if hasattr(civ, 'strategic_log') and civ.strategic_log.active_goals:
                            for g in civ.strategic_log.active_goals:
                                deadline = g.get('target_day')
                                if deadline and deadline - world.day <= 2 and deadline - world.day > 0:
                                    should_fire = True
                                    fire_reason = "goal_deadline"
                                    break
                            if should_fire:
                                break
                
                # Day < 15: always skip (bootstrap)
                if should_fire and world.day < 15.0:
                    should_fire = False
                    fire_reason = "day_lt_15"
                
                if should_fire:
                    if not self._council._council_in_progress:
                        self._dispatch_council(fire_reason)
                    else:
                        # Previous council still in-flight — skip this dispatch
                        session_logger.log('council_skipped', civ_id='all',
                                          reason='in_progress', tick=world.tick, day=world.day)
                        # Timeout fallback: if stuck for more than 2 sim days, force-reset
                        if hasattr(self._council, '_council_in_progress_since_tick'):
                            stuck_ticks = world.tick - self._council._council_in_progress_since_tick
                            if stuck_ticks > 2 * TICKS_PER_DAY:
                                self._council._council_in_progress = False
                                self._council._council_tasks_in_flight = 0
                else:
                    for cid in world.civs:
                        session_logger.log('council_skipped', civ_id=cid,
                                          reason='no_trigger', tick=world.tick, day=world.day)
            elif world.day < 15.0:
                for cid in world.civs:
                    session_logger.log('council_skipped', civ_id=cid,
                                      reason='day_lt_15', tick=world.tick, day=world.day)

        # 4b. Process equipping (every tick — it's instant)
        for civ in world.civs.values():
            self._process_equipping(civ)

        # 5. Update zone control
        self._update_zones()

        # 5b. Emergency trigger: enemy in leader's zone (§28)
        self._check_enemy_in_leader_zone()

        # Build state diff / snapshot
        new_events = world.event_log[prev_events:]
        snapshot = self.get_state_snapshot()
        return snapshot

    async def run_council_sync(self, civ_id=None):
        """Run council for one or all civs synchronously (for testing)."""
        if civ_id:
            await self._council.run_council(civ_id)
        else:
            for cid in list(self.world.civs.keys()):
                await self._council.run_council(cid)

    def _move_members(self, civ: CivState):
        """Update positions of all MOVING members."""
        base_step_size = MOVE_SPEED / TICKS_PER_DAY  # ~0.1667 tiles/tick

        for member in civ.members.values():
            if member.task != TaskType.MOVING or member.target is None:
                continue

            # RETREAT workers move at 2x speed
            step_size = base_step_size
            if member.task_target and member.task_target.get('task') == 'RETREAT':
                step_size = RETREAT_SPEED / TICKS_PER_DAY

            pos = member.position
            target = member.target

            dx = target[0] - pos[0]
            dy = target[1] - pos[1]
            dist = math.sqrt(dx * dx + dy * dy)

            if dist < ARRIVAL_THRESHOLD:
                # Arrived at target - snap to exact position
                member.position = target
                member.target = None
                # Determine what task to transition to based on task_target
                tt = member.task_target
                if tt:
                    task_name = tt.get('task', '')
                    if task_name == 'BUILD':
                        member.task = TaskType.BUILD
                    elif task_name == 'FACTORY_WORK':
                        # DEPRECATED — ingot buildings are passive. Reset to IDLE.
                        member.task = TaskType.IDLE
                        member.task_target = None
                        member.target = None
                    elif task_name == 'ARMORY_WORK':
                        member.task = TaskType.ARMORY_WORK
                    elif task_name == 'DEMOLISH':
                        member.task = TaskType.DEMOLISH
                    elif task_name == 'GUARD':
                        member.task = TaskType.GUARD
                    elif task_name == 'RETREAT':
                        member.task = TaskType.IDLE  # arrived at retreat destination
                        member.task_target = None
                    elif 'waypoints' in tt:
                        # PATROL worker arrived at waypoint - go back to PATROL
                        # so _process_patrol can advance to next waypoint
                        member.task = TaskType.PATROL
                    elif 'item' in tt:
                        member.task = TaskType.EQUIP
                    else:
                        member.task = TaskType.HARVEST
                else:
                    member.task = TaskType.HARVEST
                member.task_progress = 0.0
            else:
                step = min(step_size, dist)
                new_x = pos[0] + (dx / dist) * step
                new_y = pos[1] + (dy / dist) * step
                member.position = (new_x, new_y)

    def _dispatch_council(self, reason="daily_council"):
        """Fire council for all civs. Handles async dispatch, tracking, and logging."""
        world = self.world
        import asyncio
        try:
            loop = asyncio.get_running_loop()
            civ_ids = list(world.civs.keys())
            self._council._council_in_progress = True
            self._council._council_in_progress_since_tick = world.tick
            self._council._council_tasks_in_flight = len(civ_ids)
            self._last_council_tick = world.tick

            for cid in civ_ids:
                session_logger.log('council_dispatched', civ_id=cid,
                                  reason=reason, tick=world.tick, day=world.day)
            for cid in civ_ids:
                task = asyncio.ensure_future(self._council.run_council(cid))
                task.add_done_callback(self._council._decrement_in_flight)
                self._council._pending_tasks.append(task)
        except RuntimeError:
            self._council._council_in_progress = False

    def _process_harvesting(self, civ: CivState):
        """Advance harvest progress for WORKING members."""
        for member in list(civ.members.values()):
            if member.task != TaskType.HARVEST:
                continue
            if not member.task_target:
                member.task = TaskType.IDLE
                member.task_progress = 0.0
                continue

            # Get tile info
            tile_coord = tuple(member.task_target.get('tile', (0, 0)))
            world_tile = self.world.tiles.get(tile_coord)

            if not world_tile or world_tile.resource_amount <= 0:
                # Resource gone while we were working
                member.task = TaskType.IDLE
                member.task_target = None
                member.task_progress = 0.0
                continue

            # Verify worker is on the tile
            current_tile = tile_from_position(member.position)
            if current_tile != tile_coord:
                # Not on tile yet - shouldn't happen normally but handle gracefully
                member.task = TaskType.IDLE
                member.task_progress = 0.0
                # Re-assign movement
                self._assign_harvest_task(member, tile_coord, civ)
                continue

            # Accumulate progress
            member.task_progress += 1.0

            if member.task_progress >= HARVEST_DURATION:
                # Harvest complete!
                yields = self._harvest_yield(world_tile.type)
                for resource, amount in yields.items():
                    civ.vault[resource] = civ.vault.get(resource, 0.0) + amount

                # Deplete tile
                world_tile.resource_amount -= 1.0

                if world_tile.resource_amount <= 0:
                    world_tile.resource_amount = 0.0
                    if world_tile.type == TileType.FOREST:
                        # Forest regrows after 10 days
                        world_tile.type = TileType.EMPTY
                        world_tile.regrow_timer = FOREST_REGROW_DAYS
                        self._log_event(
                            "RESOURCE_DEPLETED", civ.id,
                            f"Forest at {tile_coord} depleted, will regrow in {FOREST_REGROW_DAYS} days"
                        )
                    else:
                        # Rock/Gold: permanent depletion
                        old_type = world_tile.type
                        world_tile.type = TileType.EMPTY
                        world_tile.regrow_timer = None
                        self._log_event(
                            "RESOURCE_DEPLETED", civ.id,
                            f"{old_type.value} at {tile_coord} permanently depleted"
                        )

                self._log_event(
                    "HARVEST_COMPLETE", civ.id,
                    f"Harvested at {tile_coord}: {yields}"
                )

                # Check if this harvest was part of a queue goal
                total_yield = sum(v for v in yields.values())
                goal = getattr(member, '_current_goal', None)
                if goal and goal.get("goal") == "HARVEST":
                    goal["collected"] = goal.get("collected", 0.0) + total_yield
                    if goal["collected"] >= goal["amount"]:
                        # Goal met — pop from queue
                        member.task_queue.pop(0)
                        member._current_goal = None
                        member.task = TaskType.IDLE
                        member.task_target = None
                        member.task_progress = 0.0
                        # Advance to next queue item
                        self._council._start_queue_head(member, civ)
                    else:
                        # Goal partially met — keep harvesting, reset progress
                        member.task_progress = 0.0
                        # member stays on same tile, continues harvesting
                else:
                    # No queue goal — original behavior: go IDLE
                    member.task = TaskType.IDLE
                    member.task_target = None
                    member.task_progress = 0.0

    def _run_fallback(self, civ: CivState):
        """Assign tasks to IDLE workers (fallback loop for M2)."""
        # Count resource type targets among active workers for diversification
        type_counts = {"forest": 0, "rock": 0, "gold": 0, "animal": 0}
        for m in civ.members.values():
            if m.task_target and 'type' in m.task_target:
                t = m.task_target['type']
                if t in type_counts:
                    type_counts[t] += 1

        # Read civilian_policy from leader LLM (Fix 2 — wire policies into fallback)
        cp = getattr(civ, '_civilian_policy', {})
        food_priority = cp.get('food_priority', 'MEDIUM')
        idle_behavior = cp.get('idle_behavior', 'HARVEST')

        # Determine resource search radius based on worker idle time
        # Workers idle 3+ ticks get expanded range
        search_radius = 20
        for w in [m for m in civ.members.values() if m.role == Role.WORKER]:
            idle_ticks = getattr(w, '_idle_ticks', 0)
            if idle_ticks >= 3:
                search_radius = 40
                break

        # 【GRACE WINDOW】 Track idle ticks and give council time to redirect
        # Workers stay IDLE for GRACE_WINDOW_TICKS before fallback auto-assigns
        GRACE_WINDOW_TICKS = 12  # half sim-day
        for w in list(civ.members.values()):
            if w.role != Role.WORKER:
                continue
            if w.task == TaskType.IDLE:
                if not hasattr(w, '_idle_ticks'):
                    w._idle_ticks = 0
                w._idle_ticks += 1
            else:
                if hasattr(w, '_idle_ticks'):
                    w._idle_ticks = 0

        # Build list of workers whose grace window has expired
        expired_workers = [m for m in civ.members.values()
                          if m.role == Role.WORKER
                          and m.task == TaskType.IDLE
                          and getattr(m, '_idle_ticks', 0) >= GRACE_WINDOW_TICKS]

        # DAY GATE: After Day 15, fallback auto-assignment is DISABLED — LLM council owns all tasks
        # Workers stay IDLE until council assigns them (council fires on idle-worker trigger)
        # Idle-tick tracking above still runs for diagnostics regardless of day.
        if self.world.day >= FALLBACK_DISABLE_DAY:
            return  # skip the entire assignment loop below

        for member in list(civ.members.values()):
            # Only workers use the fallback loop
            if member.role != Role.WORKER:
                continue
            if member.task != TaskType.IDLE:
                continue
            # ⏱ Grace window: skip if worker hasn't been idle long enough
            if member not in expired_workers:
                continue

            # ⏱ Skip workers with pending queue goals (will auto-advance)
            if hasattr(member, 'task_queue') and member.task_queue:
                continue

            # Check if worker is housed
            is_housed = member.house_id is not None
            total_members = len(civ.members)

            # Priority 1: If unhoused and can afford house, build house
            if not is_housed:
                if can_afford(civ.vault, 'house'):
                    house_tile = self._find_build_tile(civ, 'house')
                    if house_tile:
                        self._assign_build_task(member, house_tile, 'house', civ)
                        member._auto_assigned = True
                        member._assigning_tick = self.world.tick
                        continue
                # If we have enough wood but need stone for a house, target rock
                if (civ.vault.get('wood', 0) >= 15 and civ.vault.get('stone', 0) < 5
                        and not can_afford(civ.vault, 'gardening_plot')):
                    target_tile = self._find_nearest_resource(civ, member, preferred_type='rock', max_distance=search_radius)
                    if target_tile:
                        self._assign_harvest_task(member, target_tile, civ)
                        member._auto_assigned = True
                        member._assigning_tick = self.world.tick
                        continue
                # §49: Unhoused can only HARVEST, BUILD house/farm/treefarm/gardening/breeding, MOVE
                # Build food buildings before defaulting to harvest — check production vs consumption
                actual_food = sum(PASSIVE_YIELDS.get(b.type, {}).get('food', 0)
                                   for b in civ.buildings if b.build_progress >= 1.0)
                needed_food = total_members * FOOD_PER_MEMBER_PER_DAY
                if actual_food < needed_food * 1.2:  # need 20% buffer over consumption
                    if can_afford(civ.vault, 'gardening_plot'):
                        g_tile = self._find_build_tile(civ, 'gardening_plot')
                        if g_tile:
                            self._assign_build_task(member, g_tile, 'gardening_plot', civ)
                            member._auto_assigned = True
                            member._assigning_tick = self.world.tick
                            continue
                    if can_afford(civ.vault, 'farm'):
                        farm_tile = self._find_build_tile(civ, 'farm')
                        if farm_tile:
                            self._assign_build_task(member, farm_tile, 'farm', civ)
                            member._auto_assigned = True
                            member._assigning_tick = self.world.tick
                            continue
                    if can_afford(civ.vault, 'tree_farm'):
                        tf_tile = self._find_build_tile(civ, 'tree_farm')
                        if tf_tile:
                            self._assign_build_task(member, tf_tile, 'tree_farm', civ)
                            member._auto_assigned = True
                            member._assigning_tick = self.world.tick
                            continue
                # Fall through to harvest
                target_tile = self._find_nearest_resource(civ, member, prefer_food=True, max_distance=search_radius)
                if target_tile:
                    self._assign_harvest_task(member, target_tile, civ)
                    member._auto_assigned = True
                    member._assigning_tick = self.world.tick
                continue

            # Housed worker priorities:

            # Priority 2: Build food buildings if few exist — solve food problem at root
            # Check gardening_plot (cheapest) first, then farm
            actual_food = sum(PASSIVE_YIELDS.get(b.type, {}).get('food', 0)
                               for b in civ.buildings if b.build_progress >= 1.0)
            needed_food = total_members * FOOD_PER_MEMBER_PER_DAY
            reserve_days = 5.0 if food_priority != 'HIGH' else 8.0
            if actual_food < needed_food * reserve_days / 5.0:  # scale by reserve days
                if can_afford(civ.vault, 'gardening_plot'):
                    g_tile = self._find_build_tile(civ, 'gardening_plot')
                    if g_tile:
                        self._assign_build_task(member, g_tile, 'gardening_plot', civ)
                        member._auto_assigned = True
                        member._assigning_tick = self.world.tick
                        continue
                if can_afford(civ.vault, 'farm'):
                    farm_tile = self._find_build_tile(civ, 'farm')
                    if farm_tile:
                        self._assign_build_task(member, farm_tile, 'farm', civ)
                        member._auto_assigned = True
                        member._assigning_tick = self.world.tick
                        continue

            # Priority 3 (was 2): Food pressure → harvest as fallback
            reserve_days = 5.0 if food_priority != 'HIGH' else 8.0
            food_reserve_threshold = FOOD_PER_MEMBER_PER_DAY * total_members * reserve_days
            if civ.vault.get('food', 0.0) < food_reserve_threshold:
                target_tile = self._find_nearest_resource(civ, member, prefer_food=True, max_distance=search_radius)
                if target_tile:
                    self._assign_harvest_task(member, target_tile, civ)
                    member._auto_assigned = True
                    member._assigning_tick = self.world.tick
                continue

            # Priority 4: Build more houses if population growing
            houses = [b for b in civ.buildings if b.type == 'house' and b.build_progress >= 1.0]
            unhoused = [m for m in civ.members.values()
                        if m.role == Role.WORKER and m.house_id is None and m.id != member.id]
            if len(unhoused) >= 2 and can_afford(civ.vault, 'house'):
                house_tile = self._find_build_tile(civ, 'house')
                if house_tile:
                    self._assign_build_task(member, house_tile, 'house', civ)
                    member._auto_assigned = True
                    member._assigning_tick = self.world.tick
                    continue

            # Priority 4b: Stone shortage — harvest rock if stone is bottleneck
            stone_mines = [b for b in civ.buildings if b.type == 'stone_mine' and b.build_progress >= 1.0]
            if len(stone_mines) == 0 and civ.vault.get('stone', 0) < 10:
                # Check if a reasonable build target exists that uses stone
                wood = civ.vault.get('wood', 0)
                # Only switch to rock if we have plenty of wood for basic needs
                if wood >= 15:  # enough wood for houses/gardening_plots
                    target_tile = self._find_nearest_resource(civ, member, preferred_type='rock', max_distance=search_radius)
                    if target_tile:
                        self._assign_harvest_task(member, target_tile, civ)
                        member._auto_assigned = True
                        member._assigning_tick = self.world.tick
                        continue

            # Determine armories list for auto-craft below
            armories = [b for b in civ.buildings if b.type == 'armory' and b.build_progress >= 1.0]

            # Auto-submit craft orders if Armory has workers and empty queue
            for armory in armories:
                current_workers = sum(
                    1 for m in civ.members.values()
                    if m.role == Role.WORKER
                    and m.task == TaskType.ARMORY_WORK
                    and tile_from_position(m.position) == armory.tile
                )
                if current_workers >= 1 and len(armory.craft_queue) == 0 and armory.craft_item is None:
                    # Craft best affordable item by tier
                    tiers = ['steel', 'iron', 'bronze', 'stone', 'wood']
                    slots = ['sword', 'armor', 'shield']
                    for tier in tiers:
                        for slot in slots:
                            item = f"{tier}_{slot}"
                            if item in EQUIPMENT_RECIPES and can_afford_equipment(civ.vault, item):
                                if len(armory.craft_queue) < 5:
                                    armory.craft_queue.append(item)
                        if armory.craft_queue:
                            break

            # Policy: idle_behavior == BUILD — try building food/houses before harvesting
            if idle_behavior == 'BUILD':
                actual_food = sum(PASSIVE_YIELDS.get(b.type, {}).get('food', 0)
                                   for b in civ.buildings if b.build_progress >= 1.0)
                needed_food = total_members * FOOD_PER_MEMBER_PER_DAY
                if actual_food < needed_food * 1.2:
                    if can_afford(civ.vault, 'gardening_plot'):
                        g_tile = self._find_build_tile(civ, 'gardening_plot')
                        if g_tile:
                            self._assign_build_task(member, g_tile, 'gardening_plot', civ)
                            member._auto_assigned = True
                            member._assigning_tick = self.world.tick
                            continue
                    if can_afford(civ.vault, 'farm'):
                        farm_tile = self._find_build_tile(civ, 'farm')
                        if farm_tile:
                            self._assign_build_task(member, farm_tile, 'farm', civ)
                            member._auto_assigned = True
                            member._assigning_tick = self.world.tick
                            continue
                # Also try building houses if food is OK
                houses = [b for b in civ.buildings if b.type == 'house' and b.build_progress >= 1.0]
                unhoused = sum(1 for m in civ.members.values() 
                               if m.role == Role.WORKER and m.house_id is None)
                if unhoused > 0 and can_afford(civ.vault, 'house'):
                    house_tile = self._find_build_tile(civ, 'house')
                    if house_tile:
                        self._assign_build_task(member, house_tile, 'house', civ)
                        member._auto_assigned = True
                        member._assigning_tick = self.world.tick
                        continue

            # Priority 5: Harvest diversified
            preferred_type = None
            min_count = float('inf')
            for rtype in ("forest", "rock", "gold", "animal"):
                if type_counts[rtype] < min_count:
                    min_count = type_counts[rtype]
                    preferred_type = rtype

            target_tile = self._find_nearest_resource(
                civ, member, prefer_food=False, preferred_type=preferred_type,
                max_distance=search_radius
            )
            if target_tile:
                self._assign_harvest_task(member, target_tile, civ)
                member._auto_assigned = True
                member._assigning_tick = self.world.tick

        # IDLE diagnostics: log and track why workers remained IDLE (after grace window)
        GRACE_WINDOW_TICKS = 12  # half sim-day (same constant as above)
        for w in list(civ.members.values()):
            if w.role != Role.WORKER:
                continue
            if w.task == TaskType.IDLE and w._idle_ticks >= GRACE_WINDOW_TICKS:
                # Determine idle reason
                if hasattr(civ, '_unhoused') and w.id in civ._unhoused:
                    w.idle_reason = 'unhoused_restricted'
                elif hasattr(w, 'task_queue') and w.task_queue:
                    w.idle_reason = 'queue_blocked'
                else:
                    w.idle_reason = 'no_resource_in_range'

                # Log diagnostic
                session_logger.log('idle_no_assignment',
                    civ=civ.id, worker_id=w.id, reason=w.idle_reason,
                    idle_ticks=w._idle_ticks,
                    tick=self.world.tick if self.world else 0,
                    day=self.world.day if self.world else 0
                )

    def _process_day_boundary(self):
        """Handle daily events: passive yields, factories, food, starvation, deaths, regrowth, promotions."""
        world = self.world

        for civ in world.civs.values():
            # Log day start
            self._log_event("DAY_START", civ.id, f"Day {int(world.day)} begins.")

            total_members = len(civ.members)
            if total_members == 0:
                continue

            # --- Passive building yields + ingot building passives ---
            self._process_passive_production(civ)

            # --- Food Safety Floor: non-LLM emergency override (Fix 4) ---
            # Runs BEFORE food consumption so we've got the vault food to work with
            consumption = FOOD_PER_MEMBER_PER_DAY * total_members
            food_days_now = civ.vault.get('food', 0) / consumption if consumption > 0 else 999
            if food_days_now < 5.0:
                # Force idle workers to build food buildings
                candidates = [m for m in civ.members.values()
                              if m.role == Role.WORKER and m.task == TaskType.IDLE]
                # If no idle workers and food is critical (< 2 days), steal a harvester
                if not candidates and food_days_now < 2.0:
                    harvesters = [m for m in civ.members.values()
                                  if m.role == Role.WORKER and m.task == TaskType.HARVEST]
                    if harvesters:
                        candidates.append(harvesters[0])  # reassign one
                # If we can't afford any food building, first harvest stone for the cost
                rock_need = 0
                if not can_afford(civ.vault, 'gardening_plot'):
                    cost = {'gardening_plot': {'wood': 8, 'stone': 2}, 'farm': {'wood': 30, 'stone': 10}}
                    cheapest = 'gardening_plot'
                    cost_data = BUILDING_TYPES['gardening_plot']['cost']
                    for r, a in cost_data.items():
                        if civ.vault.get(r, 0) < a:
                            if r == 'stone':
                                rock_need = max(rock_need, a - civ.vault.get(r, 0))
                budget = 2 if food_days_now >= 2.0 else 1  # more workers when less dire
                for w in candidates[:budget]:
                    if rock_need > 0:
                        # Can't afford food building — direct worker to harvest stone
                        if civ.vault.get('stone', 0) < 2:
                            stone_tile = self._find_nearest_resource(civ, w, preferred_type='rock')
                            if stone_tile:
                                self._assign_harvest_task(w, stone_tile, civ)
                                self._log_event("EMERGENCY_BUILD", civ.id,
                                                f"Food safety floor: {w.id} harvesting stone for food buildings")
                                continue
                    if can_afford(civ.vault, 'gardening_plot'):
                        tile = self._find_build_tile(civ, 'gardening_plot')
                        if tile:
                            self._assign_build_task(w, tile, 'gardening_plot', civ)
                            self._log_event("EMERGENCY_BUILD", civ.id,
                                            f"Food safety floor: {w.id} building gardening_plot")
                            continue
                    elif can_afford(civ.vault, 'farm'):
                        tile = self._find_build_tile(civ, 'farm')
                        if tile:
                            self._assign_build_task(w, tile, 'farm', civ)
                            self._log_event("EMERGENCY_BUILD", civ.id,
                                            f"Food safety floor: {w.id} building farm")
                            continue
                    elif can_afford(civ.vault, 'tree_farm'):
                        tile = self._find_build_tile(civ, 'tree_farm')
                        if tile:
                            self._assign_build_task(w, tile, 'tree_farm', civ)
                            self._log_event("EMERGENCY_BUILD", civ.id,
                                            f"Food safety floor: {w.id} building tree_farm")

            # --- Food consumption ---
            civ.vault['food'] -= consumption
            if civ.vault['food'] < 0:
                civ.vault['food'] = 0.0

            # --- Starvation ---
            if civ.vault['food'] <= 0.0:
                for member in civ.members.values():
                    member.hp -= 1.0
                self._log_event(
                    "STARVATION", civ.id,
                    f"Civ {civ.id} starving! All {total_members} members lose 1 HP."
                )

            # Track food at day boundary for delta computation
            self._food_at_day_boundary[civ.id] = civ.vault.get('food', 0.0)

            # --- Food crisis emergency trigger (§28) ---
            food_days = civ.vault.get('food', 0) / consumption if consumption > 0 else 999
            if food_days < 3.0:
                for gm in civ.members.values():
                    if gm.role == Role.GENERAL:
                        self._fire_emergency(civ.id, gm.id, 'food_crisis',
                                             {'food_days': round(food_days, 1)})
                        break

            # --- Remove dead members ---
            dead_ids = [mid for mid, m in civ.members.items() if m.hp <= 0]
            for mid in dead_ids:
                if mid not in civ.members:
                    continue  # Already removed by cascading promotion/kill
                m = civ.members[mid]
                if m.role == Role.LEADER or m.role == Role.GENERAL:
                    # Use _kill_member for proper succession/emergency handling
                    self._kill_member(m, civ.id)
                else:
                    self._log_event(
                        "DEATH", civ.id,
                        f"{mid} ({m.role.value}) has died."
                    )
                    # Remove from any house occupants
                    for b in civ.buildings:
                        if b.type == 'house' and mid in b.occupants:
                            b.occupants.remove(mid)
                    if mid in civ.members:
                        del civ.members[mid]

            # --- General promotion at Day 2 (tick 24) ---
            if world.tick == TICKS_PER_DAY and civ.general_count == 0:
                # Promote first worker (most senior = lowest ID number)
                workers = sorted(
                    [m for m in civ.members.values() if m.role == Role.WORKER],
                    key=lambda m: m.id
                )
                if workers:
                    worker = workers[0]
                    old_id = worker.id
                    self._general_counter += 1
                    new_id = f"g{self._general_counter}"

                    # Update member state
                    worker.role = Role.GENERAL
                    worker.id = new_id
                    worker.task = TaskType.IDLE
                    worker.target = None
                    worker.task_target = None
                    worker.task_progress = 0.0

                    # Update members dict
                    del civ.members[old_id]
                    civ.members[new_id] = worker
                    civ.general_count += 1

                    self._log_event(
                        "GENERAL_PROMOTED", civ.id,
                        f"Worker {old_id} promoted to General {new_id}"
                    )

            # --- Housing assignment and reproduction (§13) ---
            self._process_housing(civ)

            # --- Update general slots based on population ---
            self._update_general_slots(civ)

            # --- Mercenary upkeep and expiration ---
            self._council._process_mercenaries(civ)

        # --- Diplomacy compliance check ---
        self._council._check_compliance()

        # --- Forest regrowth ---
        for tile_pos, tile in world.tiles.items():
            if tile.type == TileType.EMPTY and tile.regrow_timer is not None:
                tile.regrow_timer -= 1.0  # Decrement by 1 day (we're at day boundary)
                if tile.regrow_timer <= 0:
                    tile.type = TileType.FOREST
                    tile.resource_amount = 10.0
                    tile.regrow_timer = None
                    self._log_event(
                        "FOREST_REGROW", "A",
                        f"Forest regrew at {tile_pos}"
                    )

        # --- Check win conditions (§12) ---
        self._check_win_conditions()
        if world.game_over:
            # Log state snapshot even on game over
            snap_civs = {}
            for cid, c in world.civs.items():
                fb = [b for b in c.buildings if b.type in ('farm','tree_farm','gardening_plot','breeding_pen') and b.build_progress>=1.0]
                houses = [b for b in c.buildings if b.type=='house' and b.build_progress>=1.0]
                tasks = {}
                for m in c.members.values():
                    t = m.task.value
                    tasks[t] = tasks.get(t, 0) + 1
                snap_civs[cid] = {
                    'pop': len(c.members),
                    'food': round(c.vault.get('food', 0), 1),
                    'food_days': round(c.vault.get('food', 0) / (len(c.members)*0.2), 1) if c.members else 0,
                    'vault': {k: round(v, 1) for k, v in c.vault.items()},
                    'tasks': tasks,
                    'food_buildings': len(fb),
                    'houses': len(houses),
                }
            session_logger.log('state_snapshot', civs=snap_civs, trigger='day_boundary',
                              tick=self.world.tick, day=self.world.day)
            return  # Don't process fog/council/etc. for dead civs

        # Log state snapshot at day boundary
        snap_civs = {}
        for cid, c in world.civs.items():
            fb = [b for b in c.buildings if b.type in ('farm','tree_farm','gardening_plot','breeding_pen') and b.build_progress>=1.0]
            houses = [b for b in c.buildings if b.type=='house' and b.build_progress>=1.0]
            tasks = {}
            for m in c.members.values():
                t = m.task.value
                tasks[t] = tasks.get(t, 0) + 1
            snap_civs[cid] = {
                'pop': len(c.members),
                'food': round(c.vault.get('food', 0), 1),
                'food_days': round(c.vault.get('food', 0) / (len(c.members)*0.2), 1) if c.members else 0,
                'vault': {k: round(v, 1) for k, v in c.vault.items()},
                'tasks': tasks,
                'food_buildings': len(fb),
                'houses': len(houses),
            }
        session_logger.log('state_snapshot', civs=snap_civs, trigger='day_boundary',
                          tick=self.world.tick, day=self.world.day)

    def _check_win_conditions(self):
        """Check all win conditions after day boundary processing (§12)."""
        world = self.world
        if world.game_over:
            return

        civ_ids = list(world.civs.keys())
        if len(civ_ids) < 2:
            return

        day = int(world.day)

        # --- Mutual destruction: both civs eliminated on same tick ---
        all_dead = all(len(world.civs[c].members) == 0 for c in civ_ids)
        if all_dead:
            world.game_over = {
                'winner': None,
                'reason': 'mutual_destruction',
                'day': day,
                'message': 'Both civilizations destroyed simultaneously.'
            }
            world.paused = True
            self._log_event('GAME_OVER', 'A',
                f"MUTUAL DESTRUCTION on Day {day}. No winner.")
            return

        # --- Condition 1: Last civ standing ---
        for cid in civ_ids:
            civ = world.civs[cid]
            if len(civ.members) == 0:
                # This civ is eliminated
                other_civs = [c for c in civ_ids if c != cid and len(world.civs[c].members) > 0]
                if other_civs:
                    winner = other_civs[0]
                    world.game_over = {
                        'winner': winner,
                        'loser': cid,
                        'reason': 'last_standing',
                        'day': day,
                        'winner_pop': len(world.civs[winner].members),
                        'loser_pop': 0,
                    }
                    world.paused = True
                    self._log_event('GAME_OVER', winner,
                        f"Civ {winner} WINS! Civ {cid} eliminated on Day {day}")
                    return

        # --- Condition 2: Dominance threshold (mercy rule) ---
        for cid in civ_ids:
            civ = world.civs[cid]
            other_ids = [c for c in civ_ids if c != cid]
            if not other_ids:
                continue
            other_id = other_ids[0]
            other = world.civs[other_id]

            my_pop = len(civ.members)
            enemy_pop = len(other.members)

            if my_pop == 0 or enemy_pop == 0:
                continue

            # Count zones controlled
            my_zones = sum(1 for z in world.zones.values() if z.control == cid)
            total_zones = len(world.zones)
            zone_pct = my_zones / total_zones if total_zones > 0 else 0

            # Sub-condition 1: 5× pop AND 80%+ zones
            dominates = (my_pop >= 5 * enemy_pop) and (zone_pct >= 0.8)

            # Sub-condition 3: Controls ALL zones
            all_zones = (my_zones == total_zones)

            # Sub-condition 2: Enemy ≤2 members, no food-producing buildings
            enemy_farmers = [b for b in other.buildings
                            if b.type in ('farm', 'tree_farm') and b.build_progress >= 1.0]
            crushes = (enemy_pop <= 2 and len(enemy_farmers) == 0)

            if dominates or all_zones or crushes:
                streak_key = f'{cid}_dom'
                current = self._dominance_streaks.get(streak_key, 0)
                self._dominance_streaks[streak_key] = current + 1

                # Determine required streak length (use shortest applicable)
                if dominates or crushes:
                    needed = 10  # 5x pop + 80% zones, or enemy crushed
                else:
                    needed = 15  # all_zones alone requires 15 days
                if current + 1 >= needed:
                    sub_reason = 'all_zones' if all_zones else ('5x_pop_80_zones' if dominates else 'enemy_crushed')
                    world.game_over = {
                        'winner': cid,
                        'loser': other_id,
                        'reason': 'dominance',
                        'sub_reason': sub_reason,
                        'day': day,
                        'streak_days': current + 1,
                        'winner_pop': my_pop,
                        'zone_control': f'{my_zones}/{total_zones}',
                    }
                    world.paused = True
                    self._log_event('GAME_OVER', cid,
                        f"Civ {cid} achieves DOMINANCE VICTORY on Day {day} ({sub_reason})")
                    return
            else:
                # Reset streak if conditions not met
                streak_key = f'{cid}_dom'
                self._dominance_streaks[streak_key] = 0

    def _process_passive_production(self, civ: CivState):
        """Collect passive yields and process ingot buildings (FACTORY_UPKEEP)."""
        # --- First: existing passive yields (farms, mines, etc.) ---
        for building in civ.buildings:
            if building.build_progress < 1.0:
                continue
            if building.type not in PASSIVE_YIELDS:
                continue
            yields = PASSIVE_YIELDS[building.type]
            for resource, amount in yields.items():
                civ.vault[resource] = civ.vault.get(resource, 0.0) + amount
            self._log_event(
                "PASSIVE_YIELD", civ.id,
                f"{building.id} ({building.type}) passively produced {yields}"
            )

        # --- Second: ingot buildings (factories with upkeep) ---
        for building in civ.buildings:
            if building.build_progress < 1.0:
                continue
            if building.type not in FACTORY_UPKEEP:
                continue

            recipe = FACTORY_UPKEEP[building.type]
            # All-or-nothing: check ALL inputs available
            can_produce = True
            for resource, amount in recipe['input'].items():
                if civ.vault.get(resource, 0.0) < amount:
                    can_produce = False
                    break

            if not can_produce:
                # Log which resource is short
                short_resources = []
                for resource, amount in recipe['input'].items():
                    if civ.vault.get(resource, 0.0) < amount:
                        short_resources.append(f"{resource} ({civ.vault.get(resource, 0.0):.1f}/{amount:.0f})")
                self._log_event(
                    "FACTORY_IDLE", civ.id,
                    f"{building.id} cannot produce — insufficient inputs: {', '.join(short_resources)}"
                )
                continue

            # CONSUME inputs
            for resource, amount in recipe['input'].items():
                civ.vault[resource] -= amount

            # PRODUCE output
            output_desc_parts = []
            for resource, amount in recipe['output'].items():
                civ.vault[resource] = civ.vault.get(resource, 0.0) + amount
                output_desc_parts.append(f"{amount} {resource}")

            self._log_event(
                "FACTORY_PRODUCE", civ.id,
                f"{building.id} consumed inputs and produced {', '.join(output_desc_parts)}"
            )

    def _process_factories(self, civ: CivState):
        """DELEGATED to _process_passive_production. Kept for call-site compatibility."""
        pass

    def _process_armories(self, civ: CivState):
        """Process Armory buildings: check workers at tile (proximity), advance craft queue."""
        for building in civ.buildings:
            if building.build_progress < 1.0:
                continue
            if building.type != "armory":
                continue

            # Count workers present at Armory tile with ARMORY_WORK task (proximity, not assigned_workers)
            armory_workers = 0
            for m in civ.members.values():
                if m.role == Role.WORKER and m.task == TaskType.ARMORY_WORK:
                    worker_tile = tile_from_position(m.position)
                    if worker_tile == building.tile:
                        armory_workers += 1

            if armory_workers < 1:
                # Not enough workers — Armory idle
                # Per spec: if workers lost mid-craft, day's progress resets (no material refund)
                building.craft_progress = 0.0
                continue

            # Check if there's a current craft item
            if building.craft_item is None:
                if not building.craft_queue:
                    continue  # nothing to craft
                building.craft_item = building.craft_queue.pop(0)
                building.craft_progress = 0.0

            item = building.craft_item
            if item not in EQUIPMENT_RECIPES:
                building.craft_item = None
                continue

            if building.craft_progress == 0.0:
                if not can_afford_equipment(civ.vault, item):
                    self._log_event(
                        "CRAFT_FAILED", civ.id,
                        f"{building.id} cannot craft {item} — insufficient materials/gold"
                    )
                    building.craft_item = None
                    continue
                deduct_equipment_cost(civ.vault, item)

            building.craft_progress += 1.0

            if building.craft_progress >= 1.0:
                civ.equipment_stockpile[item] = civ.equipment_stockpile.get(item, 0) + 1
                self._log_event(
                    "CRAFT_COMPLETE", civ.id,
                    f"{building.id} crafted {item} (stockpile: {civ.equipment_stockpile[item]})"
                )
                building.craft_item = None
                building.craft_progress = 0.0
                if building.craft_queue:
                    building.craft_item = building.craft_queue.pop(0)

    def _process_equipping(self, civ: CivState):
        """Process EQUIP tasks — instant if worker within 2 tiles of Armory."""
        for member in civ.members.values():
            if member.task != TaskType.EQUIP:
                continue
            if not member.task_target:
                member.task = TaskType.IDLE
                continue

            item = member.task_target.get('item')
            if not item or item not in EQUIPMENT_RECIPES:
                member.task = TaskType.IDLE
                member.task_target = None
                continue

            # Check if worker is within 2 tiles of any completed Armory
            near_armory = False
            for b in civ.buildings:
                if b.type == "armory" and b.build_progress >= 1.0:
                    worker_tile = tile_from_position(member.position)
                    dist = tile_distance(worker_tile, b.tile)
                    if dist <= 2.0:
                        near_armory = True
                        break

            if not near_armory:
                # Move to nearest Armory
                armories = [b for b in civ.buildings if b.type == "armory" and b.build_progress >= 1.0]
                if armories:
                    nearest = min(
                        armories,
                        key=lambda b: tile_distance(tile_from_position(member.position), b.tile)
                    )
                    member.task = TaskType.MOVING
                    member.target = (float(nearest.tile[0]), float(nearest.tile[1]))
                    # Keep equip task_target so we resume after arrival
                else:
                    # No Armory exists
                    member.task = TaskType.IDLE
                    member.task_target = None
                continue

            # Check stockpile
            if civ.equipment_stockpile.get(item, 0) <= 0:
                # Item not available — go idle
                member.task = TaskType.IDLE
                member.task_target = None
                continue

            # EQUIP!
            civ.equipment_stockpile[item] -= 1
            recipe = EQUIPMENT_RECIPES[item]
            slot = recipe['slot']

            if slot == 'weapon':
                member.equipment = item
            elif slot == 'armor':
                member.armor = item
            elif slot == 'shield':
                member.shield = item

            self._log_event(
                "EQUIP", civ.id,
                f"{member.id} equipped {item} ({slot})"
            )

            member.task = TaskType.IDLE
            member.task_target = None

    def _process_housing(self, civ: CivState):
        """Assign workers to houses, process reproduction (§13)."""
        houses = [b for b in civ.buildings if b.type == 'house' and b.build_progress >= 1.0]

        # 1. Auto-assign unhoused workers to empty houses
        for house in houses:
            # Fill up to 2 occupants
            while len(house.occupants) < 2:
                # Find nearest unhoused idle worker within 10 tiles
                best_worker = None
                best_dist = float('inf')
                for m in civ.members.values():
                    if m.role != Role.WORKER:
                        continue
                    if m.house_id is not None:
                        continue  # already housed
                    # Skip workers already assigned to this house in this pass
                    if m.id in house.occupants:
                        continue
                    dist = tile_distance(
                        tile_from_position(m.position),
                        house.tile
                    )
                    if dist <= 10.0 and dist < best_dist:
                        best_dist = dist
                        best_worker = m

                if best_worker:
                    house.occupants.append(best_worker.id)
                    best_worker.house_id = house.id
                else:
                    break  # No more workers available within range

        # 2. Reproduction (every 3 days per paired house)
        pop_cap = self._calc_pop_capacity(civ)
        current_pop = len(civ.members)

        for house in houses:
            if len(house.occupants) < 2:
                house.reproduction_timer = 0.0
                continue

            # Check both occupants alive
            both_alive = all(oid in civ.members for oid in house.occupants)
            if not both_alive:
                house.reproduction_timer = 0.0
                # Remove dead occupants
                house.occupants = [oid for oid in house.occupants if oid in civ.members]
                continue

            # Population cap check
            if current_pop >= pop_cap:
                continue

            # Advance reproduction timer
            house.reproduction_timer += 1.0  # +1 day

            if house.reproduction_timer >= 3.0:
                # REPRODUCTION EVENT
                house.reproduction_timer = 0.0

                # Create new worker
                worker_num = len([m for m in civ.members.values() if m.role == Role.WORKER]) + 1
                new_id = f"w{worker_num}"
                # Ensure unique ID
                while new_id in civ.members:
                    worker_num += 1
                    new_id = f"w{worker_num}"

                new_worker = MemberState(
                    id=new_id,
                    role=Role.WORKER,
                    position=(float(house.tile[0]), float(house.tile[1])),
                    hp=10.0,
                    task=TaskType.IDLE,
                )
                civ.members[new_id] = new_worker
                current_pop += 1

                self._log_event(
                    "REPRODUCTION", civ.id,
                    f"New worker {new_id} born at {house.id} (population: {current_pop})"
                )

                # Assign new worker to next available house with < 2 occupants
                for other_house in houses:
                    if len(other_house.occupants) < 2:
                        other_house.occupants.append(new_id)
                        new_worker.house_id = other_house.id
                        break

    def _update_general_slots(self, civ: CivState):
        """Update general slot count based on population. Promote workers if slots open."""
        pop = len(civ.members)
        base_slots = max(1, math.floor(pop / 10))

        # Barracks bonus (non-stacking)
        has_barracks = any(
            b.type == 'barracks' and b.build_progress >= 1.0
            for b in civ.buildings
        )
        barracks_bonus = 1 if has_barracks else 0

        new_slots = base_slots + barracks_bonus

        if new_slots > civ.general_slots:
            # New slots opened — promote workers
            slots_to_fill = new_slots - civ.general_slots
            civ.general_slots = new_slots

            workers = sorted(
                [m for m in civ.members.values() if m.role == Role.WORKER],
                key=lambda m: m.id
            )

            for _ in range(slots_to_fill):
                # Skip day-2 promotion (tick 24) — that's handled separately
                if self.world.tick == TICKS_PER_DAY and civ.general_count > 0:
                    continue

                if civ.general_count >= civ.general_slots:
                    break

                if not workers:
                    break

                worker = workers.pop(0)
                old_id = worker.id
                self._general_counter += 1
                new_id = f"g{self._general_counter}"

                worker.role = Role.GENERAL
                worker.id = new_id
                worker.task = TaskType.IDLE
                worker.target = None
                worker.task_target = None
                worker.task_progress = 0.0

                del civ.members[old_id]
                civ.members[new_id] = worker
                # Remove from any house occupants
                for b in civ.buildings:
                    if b.type == 'house':
                        b.occupants = [oid for oid in b.occupants if oid != old_id]

                civ.general_count += 1

                self._log_event(
                    "GENERAL_PROMOTED", civ.id,
                    f"Worker {old_id} promoted to General {new_id} (pop={pop}, slots={new_slots})"
                )
        else:
            civ.general_slots = new_slots

    def _enforce_housing_restrictions(self, civ: CivState):
        """Enforce §49: unhoused workers can only HARVEST, BUILD subsistence, MOVE."""
        for member in civ.members.values():
            if member.role != Role.WORKER:
                continue
            if member.house_id is not None:
                continue  # housed — no restriction

            # Unhoused worker — check BUILD task restriction
            if member.task == TaskType.BUILD or member.task == TaskType.MOVING:
                tt = member.task_target
                if tt and tt.get('task') == 'BUILD':
                    building_type = tt.get('building_type', '')
                    if building_type in SUBSISTENCE_BUILDINGS:
                        continue  # allowed
                    else:
                        # Cancel — unhoused can't build this
                        member.task = TaskType.IDLE
                        member.target = None
                        member.task_target = None
                        continue

            # HARVEST and IDLE are always allowed for unhoused
            if member.task in (TaskType.IDLE, TaskType.HARVEST):
                continue

            # MOVING without a BUILD target is allowed (repositioning)
            if member.task == TaskType.MOVING:
                # Check if the target is harvest (allowed)
                tt = member.task_target
                if tt and 'type' in tt and 'tile' in tt:
                    continue  # moving to harvest — allowed
                # Moving without specific task target — allowed (repositioning)
                continue

            # Military tasks (GUARD, PATROL, DEMOLISH, RETREAT) are exempt from
            # housing restrictions — they are explicit military orders
            if member.task in (TaskType.GUARD, TaskType.PATROL, TaskType.DEMOLISH, TaskType.RETREAT):
                continue

            # Disallowed tasks for unhoused: ARMORY_WORK, EQUIP
            if member.task in (TaskType.ARMORY_WORK, TaskType.EQUIP):
                member.task = TaskType.IDLE
                member.target = None
                member.task_target = None

            # Catch-all: stale FACTORY_WORK from old saves — reset to IDLE
            if member.task == TaskType.FACTORY_WORK:
                member.task = TaskType.IDLE
                member.target = None
                member.task_target = None

    def _calc_pop_capacity(self, civ: CivState) -> int:
        """Calculate maximum population capacity from houses and castle."""
        houses = sum(1 for b in civ.buildings
                     if b.type == 'house' and b.build_progress >= 1.0)
        castle = 1 if any(b.type == 'castle' and b.build_progress >= 1.0
                         for b in civ.buildings) else 0
        return houses * 2 + castle * 4

    def submit_craft_order(self, civ_id: str, armory_id: str, item: str) -> bool:
        """Add an item to an Armory's craft queue. Returns True if successful."""
        if self.world is None:
            return False

        civ = self.world.civs.get(civ_id)
        if not civ:
            return False

        if item not in EQUIPMENT_RECIPES:
            return False

        for b in civ.buildings:
            if b.id == armory_id and b.type == 'armory' and b.build_progress >= 1.0:
                if len(b.craft_queue) >= 5:
                    return False  # queue full
                b.craft_queue.append(item)
                return True
        return False

    # =========================================================================
    # COMBAT SYSTEM (§36, §31)
    # =========================================================================

    # -----------------------------------------------------------------------
    # Military Task Handlers: GUARD, PATROL, DEMOLISH, RETREAT
    # -----------------------------------------------------------------------

    def _has_barracks(self, civ: CivState) -> bool:
        """Check if civ has a completed Barracks building."""
        return any(b.type == 'barracks' and b.build_progress >= 1.0 for b in civ.buildings)

    def _process_guard(self, civ: CivState):
        """Guards hold position and fight. No movement, no harvesting."""
        # Guards are stationary - the combat system (_process_combat) handles fighting
        # Guards should NOT be touched by _run_fallback (they're never IDLE)
        # No additional processing needed - they just sit there
        pass

    def _process_patrol(self, civ: CivState):
        """Advance patrolling workers to their next waypoint."""
        for member in civ.members.values():
            if member.task != TaskType.PATROL:
                continue
            if not member.task_target:
                continue

            waypoints = member.task_target.get('waypoints', [])
            current_wp = member.task_target.get('current_wp', 0)

            if not waypoints:
                member.task = TaskType.IDLE
                member.task_target = None
                continue

            # Get current waypoint target
            wp = waypoints[current_wp % len(waypoints)]

            # Check if arrived at current waypoint (member must not be MOVING)
            member_tile = tile_from_position(member.position)
            if member_tile == tuple(wp) and member.target is None:
                # Advance to next waypoint
                member.task_target['current_wp'] = (current_wp + 1) % len(waypoints)
                next_wp = waypoints[member.task_target['current_wp']]
                member.target = (float(next_wp[0]), float(next_wp[1]))
                member.task = TaskType.MOVING
                # Keep task_target for identification
            elif member.target is None and member.task == TaskType.PATROL:
                # Haven't started moving yet — start moving to current waypoint
                member.target = (float(wp[0]), float(wp[1]))
                member.task = TaskType.MOVING

    def _process_retreat(self, civ: CivState):
        """Process RETREAT tasks: assign retreat destination if missing."""
        for member in civ.members.values():
            if member.task != TaskType.RETREAT:
                continue

            # If already moving somewhere (MOVING state), let _move_members handle it
            if member.task == TaskType.MOVING:
                continue

            # RETREAT workers who are stationary need a target
            if member.target is None:
                target_pos = self._find_retreat_target(civ, member)
                if target_pos:
                    member.task = TaskType.MOVING
                    member.target = (float(target_pos[0]), float(target_pos[1]))
                    member.task_target = {"task": "RETREAT"}

    def _find_retreat_target(self, civ: CivState, member: MemberState) -> Optional[Tuple[float, float]]:
        """Find nearest friendly building or spawn corner for retreat."""
        pos = member.position
        best_pos = None
        best_dist = float('inf')

        # Check all friendly completed buildings
        for b in civ.buildings:
            if b.build_progress >= 1.0:
                bpos = (float(b.tile[0]), float(b.tile[1]))
                d = math.sqrt((pos[0] - bpos[0])**2 + (pos[1] - bpos[1])**2)
                if d < best_dist:
                    best_dist = d
                    best_pos = bpos

        # If no buildings found, retreat to spawn corner
        if best_pos is None:
            sc = civ.spawn_corner
            best_pos = (float(sc[0]), float(sc[1]))

        return best_pos

    def _assign_demolish(self, member: MemberState, building_id_or_tile, civ: CivState) -> bool:
        """Assign a worker to DEMOLISH a building. Returns True on success."""
        # Check weapon requirement (§45)
        if not member.equipment:
            self._log_event("ORDER_REJECTED", civ.id,
                            f"Cannot assign DEMOLISH to {member.id} — no weapon equipped")
            return False

        # Resolve building tile
        target_tile = None
        building_id = None
        if isinstance(building_id_or_tile, (list, tuple)):
            target_tile = tuple(building_id_or_tile)
        else:
            building_id = building_id_or_tile
            for enemy_civ in self.world.civs.values():
                if enemy_civ.id == civ.id:
                    continue
                for b in enemy_civ.buildings:
                    if b.id == building_id_or_tile:
                        target_tile = b.tile
                        break
                if target_tile:
                    break

        if target_tile is None:
            return False

        member.task = TaskType.MOVING
        member.target = (float(target_tile[0]), float(target_tile[1]))
        member.task_target = {
            "task": "DEMOLISH",
            "tile": target_tile,
            "building_id": building_id
        }
        member.task_progress = 0.0
        return True

    def _weapon_bonus(self, member: MemberState) -> int:
        """Get weapon attack bonus for a member."""
        return WEAPON_BONUS.get(member.equipment, 0)

    def _armor_bonus(self, member: MemberState) -> int:
        """Get armor defense bonus for a member."""
        return ARMOR_BONUS.get(member.armor, 0)

    def _shield_bonus(self, member: MemberState) -> int:
        """Get shield defense bonus for a member."""
        return SHIELD_BONUS.get(member.shield, 0)

    def _process_combat(self):
        """Resolve combat between opposing civs on same tiles. Also process building damage."""
        world = self.world

        # Build tile occupancy map: tile -> list of (civ_id, member)
        tile_occupants: dict = {}
        for civ_id, civ in world.civs.items():
            for member in list(civ.members.values()):
                tile = tile_from_position(member.position)
                if tile not in tile_occupants:
                    tile_occupants[tile] = []
                tile_occupants[tile].append((civ_id, member))

        # Process combat on each tile
        for tile, occupants in tile_occupants.items():
            # Group by civ
            by_civ: dict = {}
            for civ_id, m in occupants:
                if m.hp <= 0:
                    continue  # skip already dead
                by_civ.setdefault(civ_id, []).append(m)

            if len(by_civ) < 2:
                # Single civ on tile — check for DEMOLISH building damage
                civ_ids = list(by_civ.keys())
                if len(civ_ids) == 1:
                    civ_id = civ_ids[0]
                    for m in by_civ[civ_id]:
                        if m.task == TaskType.DEMOLISH and m.task_target and m.target is None:
                            bldg_tile = tuple(m.task_target.get('tile', (0, 0)))
                            if bldg_tile == tile:
                                self._apply_building_damage(civ_id, tile, m)
                continue

            # MULTIPLE CIVS on same tile: COMBAT
            civ_ids = list(by_civ.keys())

            # Each civ attacks every OTHER civ's members
            for attacker_civ_id in civ_ids:
                for defender_civ_id in civ_ids:
                    if attacker_civ_id == defender_civ_id:
                        continue

                    # Get building bonuses for defender on this tile
                    wall_bonus = 0
                    castle_bonus = 0
                    defender_civ = world.civs.get(defender_civ_id)
                    if defender_civ:
                        for b in defender_civ.buildings:
                            if b.tile == tile and b.build_progress >= 1.0:
                                if b.type == 'wall':
                                    wall_bonus += 1
                                elif b.type == 'castle':
                                    castle_bonus += 3

                    for attacker in by_civ[attacker_civ_id]:
                        if attacker.hp <= 0:
                            continue  # attacker dead this tick
                        for defender in by_civ[defender_civ_id]:
                            if defender.hp <= 0:
                                continue  # already dead this tick

                            # Calculate damage (member vs member formula)
                            attack_bonus = self._weapon_bonus(attacker)
                            defense = (self._armor_bonus(defender)
                                       + self._shield_bonus(defender)
                                       + castle_bonus)
                            roll = random.choice([-1, 0, 1])
                            raw_dmg = (1 + attack_bonus) - defense + roll
                            dmg = max(0, raw_dmg - wall_bonus)
                            dmg = max(0, dmg)

                            defender.hp -= dmg

                            if defender.hp <= 0:
                                self._kill_member(defender, defender_civ_id)

                    # Also apply DEMOLISH building damage from attackers
                    for attacker in by_civ[attacker_civ_id]:
                        if attacker.hp <= 0:
                            continue
                        if attacker.task == TaskType.DEMOLISH and attacker.task_target and attacker.target is None:
                            bldg_tile = tuple(attacker.task_target.get('tile', (0, 0)))
                            if bldg_tile == tile:
                                self._apply_building_damage(attacker_civ_id, tile, attacker)

    def _apply_building_damage(self, attacker_civ_id: str, tile: tuple, attacker: MemberState):
        """Apply damage from a DEMOLISH worker to an enemy building on this tile."""
        world = self.world
        attacker_bonus = self._weapon_bonus(attacker)
        roll = random.choice([0, 1])
        building_dmg = 1 + attacker_bonus + roll

        # Find enemy buildings on this tile
        for civ_id, civ in world.civs.items():
            if civ_id == attacker_civ_id:
                continue  # no friendly fire
            for building in list(civ.buildings):
                if building.tile == tile and building.hp > 0:
                    # Construction takes 2x damage
                    actual_dmg = building_dmg * (2 if building.build_progress < 1.0 else 1)
                    building.hp -= actual_dmg
                    if building.hp <= 0:
                        self._destroy_building(civ, building)
                        # Transition DEMOLISH workers on this tile to GUARD (§33)
                        self._transition_demolish_to_guard(tile)
                    return

    def _transition_demolish_to_guard(self, tile: tuple):
        """Convert all DEMOLISH workers on a destroyed building's tile to GUARD."""
        for civ in self.world.civs.values():
            for m in civ.members.values():
                if m.task == TaskType.DEMOLISH and m.target is None:
                    m_tile = tile_from_position(m.position)
                    if m_tile == tile:
                        m.task = TaskType.GUARD
                        m.task_target = {"task": "GUARD", "tile": tile}
                        self._log_event("DEMOLISH_COMPLETE", civ.id,
                                        f"{m.id} finished demolishing at {tile}, now guarding")

    def _destroy_building(self, civ: CivState, building: Building):
        """Destroy a building with all consequences: tile reversion, occupant displacement."""
        world = self.world
        tile_obj = world.tiles.get(building.tile)

        # 1. Tile reversion
        if tile_obj:
            orig_type = building.original_tile_type
            if orig_type in ('forest', 'rock', 'gold'):
                # On-resource: revert to original type with 50% resource
                tile_obj.type = TileType(orig_type)
                tile_obj.resource_amount = building.original_resource_amount * 0.5
                tile_obj.building_id = None
            else:
                # Generic building: tile becomes EMPTY
                tile_obj.type = TileType.EMPTY
                tile_obj.resource_amount = 0.0
                tile_obj.building_id = None

        # 2. Free assigned workers (DEPRECATED — kept for backward compat with old saves)
        if hasattr(building, 'assigned_workers'):
            for wid in list(building.assigned_workers):
                w = civ.members.get(wid)
                if w:
                    w.task = TaskType.IDLE
                    w.target = None
                    w.task_target = None
            building.assigned_workers.clear()

        # 3. Free house occupants (become unhoused)
        if building.type == 'house':
            for oid in list(building.occupants):
                w = civ.members.get(oid)
                if w:
                    w.house_id = None
            building.occupants.clear()

        # 4. Remove building from civ
        if building in civ.buildings:
            civ.buildings.remove(building)

        self._log_event("BUILDING_DESTROYED", civ.id,
                        f"{building.id} ({building.type}) destroyed at {building.tile}")

    def _fire_emergency(self, civ_id: str, general_id: str, trigger_type: str, data: dict):
        """Fire an emergency LLM call (fire-and-forget via CouncilSystem). Rate-limited."""
        key = (civ_id, general_id)
        last_call = self._emergency_cooldowns.get(key, -EMERGENCY_COOLDOWN_TICKS)
        if self.world.tick - last_call < EMERGENCY_COOLDOWN_TICKS:
            # Batch it instead — will be flushed on next qualifying call
            self._emergency_queue.append((civ_id, general_id, trigger_type, data))
            return

        self._emergency_cooldowns[key] = self.world.tick

        if not self._council._llm_enabled:
            return  # LLM disabled, skip

        # Flush any batched events for this key into the data
        batched = []
        remaining = []
        for item in self._emergency_queue:
            if item[0] == civ_id and item[1] == general_id:
                batched.append({'trigger': item[2], 'data': item[3]})
            else:
                remaining.append(item)
        self._emergency_queue = remaining

        if batched:
            data = dict(data)  # copy
            data['batched_events'] = batched

        import asyncio
        try:
            loop = asyncio.get_event_loop()
            if loop.is_running():
                loop.create_task(
                    self._council._run_emergency(civ_id, general_id, trigger_type, data)
                )
        except RuntimeError:
            pass  # No event loop (e.g. test environment)

    def _kill_member(self, member: MemberState, civ_id: str):
        """Kill a member: return gear to stockpile, remove from civ, promote if general/leader."""
        civ = self.world.civs.get(civ_id)
        if not civ:
            return

        # Return gear to stockpile (§44)
        if member.equipment:
            civ.equipment_stockpile[member.equipment] = civ.equipment_stockpile.get(member.equipment, 0) + 1
        if member.armor:
            civ.equipment_stockpile[member.armor] = civ.equipment_stockpile.get(member.armor, 0) + 1
        if member.shield:
            civ.equipment_stockpile[member.shield] = civ.equipment_stockpile.get(member.shield, 0) + 1

        # Remove from house occupants
        for b in civ.buildings:
            if b.type == 'house' and member.id in b.occupants:
                b.occupants.remove(member.id)

        # Log death
        self._log_event("DEATH", civ_id,
                        f"{member.id} ({member.role.value}) killed in combat")

        # Handle general death: promote replacement + fire emergency
        if member.role == Role.GENERAL:
            civ.general_count = max(0, civ.general_count - 1)
            # Promote most senior idle worker
            workers = sorted(
                [m for m in civ.members.values()
                 if m.role == Role.WORKER and m.id != member.id],
                key=lambda m: m.id
            )
            if workers and civ.general_count < civ.general_slots:
                w = workers[0]
                old_id = w.id
                self._general_counter += 1
                new_id = f"g{self._general_counter}"
                w.role = Role.GENERAL
                w.id = new_id
                w.task = TaskType.IDLE
                w.target = None
                w.task_target = None
                w.task_progress = 0.0
                del civ.members[old_id]
                civ.members[new_id] = w
                civ.general_count += 1
                # Remove from house if assigned
                for b in civ.buildings:
                    if b.type == 'house' and old_id in b.occupants:
                        b.occupants.remove(old_id)
                self._log_event("GENERAL_PROMOTED", civ_id,
                                f"General died, Worker {old_id} promoted to {new_id}")

            # Fire emergency call for remaining generals (§28)
            for other_m in list(civ.members.values()):
                if other_m.role == Role.GENERAL and other_m.id != member.id:
                    self._fire_emergency(civ_id, other_m.id, 'general_death',
                                         {'dead_general': member.id})
                    break  # Only fire to one general

        # Handle LEADER death: promote most senior general to Leader (§29)
        if member.role == Role.LEADER:
            self._log_event('LEADER_KIA', civ_id,
                            f"Leader {civ.profile.civ_name} has been killed!")

            # Find most senior general to promote
            generals = sorted(
                [mem for mem in civ.members.values() if mem.role == Role.GENERAL
                 and mem.id != member.id],
                key=lambda mem: mem.id
            )

            if generals:
                new_leader = generals[0]
                old_id = new_leader.id
                new_leader.role = Role.LEADER
                new_leader.id = 'leader-' + civ_id.lower()

                # Update member dict
                del civ.members[old_id]
                civ.members[new_leader.id] = new_leader
                civ.general_count = max(0, civ.general_count - 1)

                # Profile stays the same (ideology inherited)
                self._log_event('LEADER_PROMOTED', civ_id,
                                f"General {old_id} promoted to Leader (ideology inherited)")

                # Promote a new worker to fill the general slot
                workers = sorted(
                    [mem for mem in civ.members.values() if mem.role == Role.WORKER],
                    key=lambda mem: mem.id
                )
                if workers and civ.general_count < civ.general_slots:
                    w = workers[0]
                    w_old = w.id
                    self._general_counter += 1
                    w_id = f'g{self._general_counter}'
                    w.role = Role.GENERAL
                    w.id = w_id
                    w.task = TaskType.IDLE
                    w.target = None
                    w.task_target = None
                    w.task_progress = 0.0
                    del civ.members[w_old]
                    civ.members[w_id] = w
                    civ.general_count += 1
                    self._log_event('GENERAL_PROMOTED', civ_id,
                                    f'{w_old} promoted to General {w_id}')
            else:
                # No generals left — leader position unfilled, civ persists if workers remain
                self._log_event('LEADER_VACANT', civ_id,
                                'No generals available for Leader succession')

        # Remove from civ members (identity check: don't delete a reassignment)
        if member.id in civ.members and civ.members[member.id] is member:
            del civ.members[member.id]

    def _harvest_yield(self, tile_type: TileType) -> dict:
        """Returns yield dict for a tile type."""
        if tile_type == TileType.FOREST:
            return {"wood": 2.0, "food": 0.1}
        elif tile_type == TileType.ROCK:
            return {"stone": 2.0}
        elif tile_type == TileType.GOLD:
            return {"gold": 1.0}
        elif tile_type == TileType.ANIMAL:
            return {"food": 1.0}
        return {}

    def _find_nearest_resource(
        self, civ: CivState, member: MemberState,
        prefer_food: bool = False,
        preferred_type: Optional[str] = None,
        max_distance: Optional[float] = None
    ) -> Optional[Tuple[int, int]]:
        """Find nearest unoccupied resource tile for a worker."""
        pos = member.position

        # Get tiles already targeted by other workers
        occupied_tiles = set()
        for m in civ.members.values():
            if m.id != member.id and m.task_target and 'tile' in m.task_target:
                occupied_tiles.add(tuple(m.task_target['tile']))

        best_tile = None
        best_score = float('inf')

        for (tx, ty), tile in self.world.tiles.items():
            if tile.type not in (TileType.FOREST, TileType.ROCK, TileType.GOLD, TileType.ANIMAL):
                continue
            if tile.resource_amount <= 0:
                continue
            if (tx, ty) in occupied_tiles:
                continue

            dist = math.sqrt((pos[0] - tx) ** 2 + (pos[1] - ty) ** 2)

            # Apply search radius limit
            if max_distance is not None and dist > max_distance:
                continue

            if prefer_food:
                # Food tiles (forests, animals) get a large priority bonus
                is_food_source = (tile.type in (TileType.FOREST, TileType.ANIMAL))
                score = dist if is_food_source else dist + 50.0
            elif preferred_type:
                # Diversity: prefer the underrepresented resource type
                tile_type_str = tile.type.value  # "forest", "rock", "gold"
                if tile_type_str == preferred_type:
                    score = dist
                else:
                    score = dist + 30.0
            else:
                score = dist

            if score < best_score:
                best_score = score
                best_tile = (tx, ty)

        return best_tile

    def _assign_harvest_task(
        self, member: MemberState, target_tile: Tuple[int, int],
        civ: CivState
    ):
        """Set a worker's task to HARVEST and target to given tile."""
        world_tile = self.world.tiles.get(target_tile)
        if not world_tile:
            return

        tile_type_str = world_tile.type.value  # "forest", "rock", "gold"

        member.task = TaskType.MOVING
        member.target = (float(target_tile[0]), float(target_tile[1]))
        member.task_target = {"type": tile_type_str, "tile": target_tile}
        member.task_progress = 0.0

    def _handle_build_arrivals(self, civ: CivState):
        """Handle workers arriving at construction sites (safety net for edge cases)."""
        for member in civ.members.values():
            if member.task != TaskType.MOVING:
                continue
            if not member.task_target or member.task_target.get('task') != 'BUILD':
                continue
            # Check if already arrived (target cleared by _move_members)
            if member.target is not None:
                pos = member.position
                target = member.target
                dist = math.sqrt((target[0] - pos[0])**2 + (target[1] - pos[1])**2)
                if dist < ARRIVAL_THRESHOLD:
                    member.position = target
                    member.target = None
                    member.task = TaskType.BUILD
                    member.task_progress = 0.0

    def _process_construction(self, civ: CivState):
        """Advance construction progress for all buildings under construction."""
        # Reset _just_completed flags (consumed by council dispatch)
        for b in civ.buildings:
            if hasattr(b, '_just_completed'):
                b._just_completed = False
        # Group constructing workers by tile
        constructing_workers = {}  # tile -> list of workers
        for member in civ.members.values():
            if member.task != TaskType.BUILD:
                continue
            if member.target is not None:
                continue  # still moving
            tile = tile_from_position(member.position)
            if tile not in constructing_workers:
                constructing_workers[tile] = []
            constructing_workers[tile].append(member)

        # For each construction site, advance progress
        for tile, workers in constructing_workers.items():
            # Find building under construction at this tile
            building = None
            for b in civ.buildings:
                if b.tile == tile and b.build_progress < 1.0:
                    building = b
                    break

            if building is None:
                # First worker at site - create building
                building_type = None
                for w in workers:
                    if w.task_target and w.task_target.get('task') == 'BUILD':
                        building_type = w.task_target.get('building_type')
                        break
                if building_type is None or building_type not in BUILDING_TYPES:
                    # Invalid building type - free workers
                    for w in workers:
                        w.task = TaskType.IDLE
                        w.task_target = None
                        w.task_progress = 0.0
                    continue

                bt = BUILDING_TYPES[building_type]

                # Validate tile requirements
                world_tile = self.world.tiles.get(tile)
                if world_tile is None:
                    # Invalid tile - free workers
                    for w in workers:
                        w.task = TaskType.IDLE
                        w.task_target = None
                        w.task_progress = 0.0
                    continue

                if bt['on_resource'] is not None:
                    # Must be on correct resource tile
                    required = bt['on_resource']
                    if world_tile.type.value != required:
                        # Wrong tile type - free workers
                        for w in workers:
                            w.task = TaskType.IDLE
                            w.task_target = None
                            w.task_progress = 0.0
                        continue
                else:
                    # Must be on empty tile
                    if world_tile.type != TileType.EMPTY:
                        # Not empty - free workers
                        for w in workers:
                            w.task = TaskType.IDLE
                            w.task_target = None
                            w.task_progress = 0.0
                        continue

                # Must not already have a building on this tile
                if world_tile.building_id is not None:
                    # Tile occupied - free workers
                    for w in workers:
                        w.task = TaskType.IDLE
                        w.task_target = None
                        w.task_progress = 0.0
                    continue

                # Check if civ can afford
                if not can_afford(civ.vault, building_type):
                    # Can't afford - free workers
                    for w in workers:
                        w.task = TaskType.IDLE
                        w.task_target = None
                        w.task_progress = 0.0
                    continue

                # DEDUCT COSTS
                deduct_cost(civ.vault, building_type)

                # Create Building object
                bid = next_building_id(building_type)
                building = Building(
                    id=bid,
                    type=building_type,
                    tile=tile,
                    hp=bt['hp'],
                    max_hp=bt['hp'],
                    build_progress=0.0,
                    owner=civ.id,
                    original_tile_type=world_tile.type.value,
                    original_resource_amount=world_tile.resource_amount,
                )
                civ.buildings.append(building)

            if building is None:
                continue

            # Advance construction progress
            bt = BUILDING_TYPES[building.type]
            build_time_days = bt['build_time_days']
            if build_time_days <= 0:
                build_time_days = 0.5  # minimum (wall)

            progress_per_worker_tick = 1.0 / (24.0 * build_time_days)
            total_progress = len(workers) * progress_per_worker_tick
            building.build_progress += total_progress

            if building.build_progress >= 1.0:
                building.build_progress = 1.0
                # CONSTRUCTION COMPLETE
                world_tile = self.world.tiles.get(building.tile)
                if world_tile:
                    world_tile.type = TileType.BUILDING
                    world_tile.building_id = building.id

                # Free constructing workers and advance queues
                for w in workers:
                    goal = getattr(w, '_current_goal', None)
                    if goal and goal.get("goal") == "BUILD" and goal.get("tile") == building.tile:
                        w.task_queue.pop(0)
                        w._current_goal = None
                        self._council._start_queue_head(w, civ)
                    else:
                        w.task = TaskType.IDLE
                        w.task_target = None
                        w.task_progress = 0.0

                building._just_completed = True  # signal council dispatch
                self._log_event(
                    "BUILDING_COMPLETE", civ.id,
                    f"{building.id} ({building.type}) completed at {building.tile}"
                )

    def _find_build_tile(self, civ: CivState, building_type: str) -> Optional[Tuple[int, int]]:
        """Find an empty tile near spawn for building. Returns tile coord or None."""
        bt = BUILDING_TYPES[building_type]
        on_resource = bt.get('on_resource')
        spawn = civ.spawn_corner

        # Collect tiles already targeted by BUILD workers
        build_targeted = set()
        for m in civ.members.values():
            if m.task_target and m.task_target.get('task') == 'BUILD':
                t = m.task_target.get('tile')
                if t:
                    build_targeted.add(tuple(t))

        best_tile = None
        best_dist = float('inf')

        for (tx, ty), tile in self.world.tiles.items():
            # Check tile is suitable
            if on_resource:
                # Must be correct resource type
                if tile.type.value != on_resource:
                    continue
                # Must have resource remaining
                if tile.resource_amount <= 0:
                    continue
            else:
                # Must be empty
                if tile.type != TileType.EMPTY:
                    continue

            # Must not already have a building
            if tile.building_id is not None:
                continue

            # Must not be targeted by another BUILD worker
            if (tx, ty) in build_targeted:
                continue

            # Must not be under construction already
            already_building = False
            for b in civ.buildings:
                if b.tile == (tx, ty) and b.build_progress < 1.0:
                    already_building = True
                    break
            if already_building:
                continue

            dist = math.sqrt((tx - spawn[0])**2 + (ty - spawn[1])**2)
            if dist < best_dist:
                best_dist = dist
                best_tile = (tx, ty)

        return best_tile

    def _assign_build_task(self, member: MemberState, target_tile: Tuple[int, int],
                           building_type: str, civ: CivState):
        """Set a worker's task to BUILD and target to given tile."""
        member.task = TaskType.MOVING
        member.target = (float(target_tile[0]), float(target_tile[1]))
        member.task_target = {
            "task": "BUILD",
            "building_type": building_type,
            "tile": target_tile
        }
        member.task_progress = 0.0

    def _update_zones(self):
        """Update zone control based on member positions."""
        world = self.world
        member_zones: Dict[str, set] = {}

        for civ in world.civs.values():
            for member in civ.members.values():
                tile = tile_from_position(member.position)
                zone = zone_from_tile(tile)
                if zone not in member_zones:
                    member_zones[zone] = set()
                member_zones[zone].add(civ.id)

        for zone_name, zone in world.zones.items():
            if zone_name in member_zones:
                civs_in_zone = member_zones[zone_name]
                if len(civs_in_zone) == 1:
                    zone.control = list(civs_in_zone)[0]
                elif len(civs_in_zone) > 1:
                    zone.control = "contested"
            else:
                zone.control = "unclaimed"

    def _check_enemy_in_leader_zone(self):
        """Check if any enemy unit is in the same zone as our leader. Fire emergency if so (§28)."""
        world = self.world
        civ_ids = list(world.civs.keys())
        if len(civ_ids) < 2:
            return

        for civ_id in civ_ids:
            civ = world.civs[civ_id]
            leader = next((m for m in civ.members.values() if m.role == Role.LEADER), None)
            if not leader:
                continue

            leader_tile = tile_from_position(leader.position)
            leader_zone = zone_from_tile(leader_tile)

            # Find enemy civs
            enemy_count = 0
            for other_id in civ_ids:
                if other_id == civ_id:
                    continue
                other_civ = world.civs.get(other_id)
                if not other_civ:
                    continue
                for em in other_civ.members.values():
                    em_tile = tile_from_position(em.position)
                    em_zone = zone_from_tile(em_tile)
                    if em_zone == leader_zone:
                        enemy_count += 1

            if enemy_count > 0:
                # Fire emergency to a general
                for gm in civ.members.values():
                    if gm.role == Role.GENERAL:
                        self._fire_emergency(civ_id, gm.id, 'enemy_in_zone',
                                             {'zone': leader_zone, 'enemy_count': enemy_count})
                        break

    def _log_event(self, event_type: str, civ_id: str, message: str, data: dict = None):
        """Push an event to the world event log, pruning oldest if needed."""
        if self.world is None:
            return

        event = Event(
            tick=self.world.tick,
            day=self.world.day,
            type=event_type,
            civ=civ_id,
            message=message,
            data=data or {},
        )
        self.world.event_log.append(event)

        # Prune old events
        if len(self.world.event_log) > MAX_EVENTS:
            self.world.event_log = self.world.event_log[-MAX_EVENTS:]

    def _update_fog_of_war(self, civ: CivState, enemy_civ: CivState):
        """Update fog of war for civ observing enemy_civ."""
        fow = civ.fog_of_war
        day = self.world.day

        # Get all civ's own member positions for vision
        observer_positions = [tile_from_position(m.position) for m in civ.members.values()]

        # Check each enemy member
        for eid, em in enemy_civ.members.items():
            enemy_tile = tile_from_position(em.position)
            visible = any(tile_distance(op, enemy_tile) <= VISION_RANGE for op in observer_positions)
            if visible:
                # Update known unit
                existing = next((u for u in fow.known_units if u['id'] == eid), None)
                if existing:
                    existing['position'] = enemy_tile
                    existing['last_seen_day'] = day
                    existing['equipment'] = em.equipment
                    existing['role'] = em.role.value
                else:
                    fow.known_units.append({
                        'id': eid, 'position': enemy_tile, 'role': em.role.value,
                        'last_seen_day': day, 'equipment': em.equipment, 'civ': enemy_civ.id
                    })
                    if civ.strategic_log.first_contact_day is None:
                        civ.strategic_log.first_contact_day = day

        # Similarly for enemy buildings
        for b in enemy_civ.buildings:
            visible = any(tile_distance(op, b.tile) <= VISION_RANGE for op in observer_positions)
            if visible:
                existing = next((kb for kb in fow.known_buildings if kb['id'] == b.id), None)
                if existing:
                    existing['last_seen_day'] = day
                    existing['hp'] = b.hp
                else:
                    fow.known_buildings.append({
                        'id': b.id, 'type': b.type, 'tile': b.tile,
                        'last_seen_day': day, 'hp': b.hp
                    })

        # Decay old observations
        fow.known_units = [
            u for u in fow.known_units
            if day - u['last_seen_day'] <= FOG_DECAY_DAYS
        ]
        fow.known_buildings = [
            kb for kb in fow.known_buildings
            if day - kb['last_seen_day'] <= FOG_DECAY_DAYS
        ]

    def _update_strategic_log(self, civ: CivState):
        """Update strategic log state_changes from recent events."""
        day = int(self.world.day)
        log = civ.strategic_log

        # Collect recent events for this civ
        recent = [e for e in self.world.event_log[-20:] if e.civ == civ.id and e.type in (
            'BUILDING_COMPLETE', 'DEATH', 'GENERAL_PROMOTED', 'REPRODUCTION',
            'CRAFT_COMPLETE', 'FACTORY_PRODUCE'
        )]

        for event in recent:
            # Avoid duplicates
            if any(sc['day'] == int(event.day) and sc['change'] == event.message for sc in log.state_changes):
                continue
            log.state_changes.append({
                'day': int(event.day),
                'change': event.message
            })

        # Prune: keep last 7 days
        cutoff = day - 7
        log.state_changes = [sc for sc in log.state_changes if sc['day'] >= cutoff]
        log.recent_decisions = [d for d in log.recent_decisions if d['day'] >= cutoff]

    def get_state_snapshot(self) -> dict:
        """Return full world state as JSON-serializable dict for WebSocket."""
        if self.world is None:
            return {}

        world = self.world

        # Build compact tile data (only non-empty tiles)
        tile_data = []
        for (x, y), tile in world.tiles.items():
            if tile.type != TileType.EMPTY:
                code = TILE_TYPE_CODE.get(tile.type, 0)
                tile_data.append([
                    x, y, code,
                    round(tile.resource_amount, 1),
                    tile.landmark
                ])

        # Build civ data
        civs_data = {}
        for civ_id, civ in world.civs.items():
            total_members = len(civ.members)
            daily_consumption = FOOD_PER_MEMBER_PER_DAY * total_members if total_members > 0 else 0.001
            food_days = civ.vault.get('food', 0.0) / daily_consumption if daily_consumption > 0 else 999.0

            members_data = {}
            for mid, m in civ.members.items():
                members_data[mid] = self._member_to_dict(m)

            profile_dict = {
                "name": civ.profile.name,
                "civ_name": civ.profile.civ_name,
                "color": civ.profile.color,
                "opening_statement": civ.profile.opening_statement,
            }

            # Compute food production vs consumption (net food change)
            food_production = sum(PASSIVE_YIELDS.get(b.type, {}).get('food', 0)
                                   for b in civ.buildings if b.build_progress >= 1.0)
            food_consumption = total_members * FOOD_PER_MEMBER_PER_DAY
            food_net = food_production - food_consumption

            # Compute resource production from passive building yields
            wood_production = sum(PASSIVE_YIELDS.get(b.type, {}).get('wood', 0)
                                   for b in civ.buildings if b.build_progress >= 1.0)
            stone_production = sum(PASSIVE_YIELDS.get(b.type, {}).get('stone', 0)
                                    for b in civ.buildings if b.build_progress >= 1.0)
            gold_production = sum(PASSIVE_YIELDS.get(b.type, {}).get('gold', 0)
                                   for b in civ.buildings if b.build_progress >= 1.0)

            civs_data[civ_id] = {
                "id": civ.id,
                "color": civ.color,
                "profile": profile_dict,
                "vault": {k: round(v, 2) for k, v in civ.vault.items()},
                "food_days": round(food_days, 1),
                "food_delta": round(food_net, 1),
                "food_production": round(food_production, 2),
                "food_consumption": round(food_consumption, 2),
                "food_net": round(food_net, 2),
                "wood_production": round(wood_production, 2),
                "stone_production": round(stone_production, 2),
                "gold_production": round(gold_production, 2),
                "wood_net": round(wood_production, 2),
                "stone_net": round(stone_production, 2),
                "gold_net": round(gold_production, 2),
                "members": members_data,
                "population": total_members,
                "army_count": 0,  # No combat in M1
                "buildings": [
                    {"id": b.id, "type": b.type, "tile": list(b.tile),
                     "hp": b.hp, "max_hp": b.max_hp,
                     "build_progress": b.build_progress, "owner": b.owner,
                     "craft_item": getattr(b, "craft_item", None),
                     "craft_queue": getattr(b, "craft_queue", None),
                     "occupants": getattr(b, "occupants", None)}
                    for b in civ.buildings
                ],
                "equipment_stockpile": civ.equipment_stockpile,
                "housed_workers": sum(1 for m in civ.members.values() if m.role == Role.WORKER and m.house_id is not None),
                "unhoused_workers": sum(1 for m in civ.members.values() if m.role == Role.WORKER and m.house_id is None),
                "population_capacity": self._calc_pop_capacity(civ),
                "general_slots": civ.general_slots,
                "general_count": civ.general_count,
                "strategic_goals": [
                    {"day": g["day"], "goal": g["goal"], "target_day": g.get("target_day")}
                    for g in civ.strategic_log.active_goals
                ],
            }

        # Build zone data
        zones_data = {}
        for zname, zone in world.zones.items():
            zones_data[zname] = {"control": zone.control}

        # Build landmark data (compact)
        landmarks_data = []
        for lm in world.landmarks:
            landmarks_data.append({
                "name": lm['name'],
                "type": lm['type'],
                "center": list(lm['center']),
            })

        # Build recent events
        events_data = []
        for evt in world.event_log[-50:]:  # last 50 for snapshot
            events_data.append({
                "tick": evt.tick,
                "day": round(evt.day, 2),
                "type": evt.type,
                "civ": evt.civ,
                "message": evt.message,
            })

        return {
            "tick": world.tick,
            "day": round(world.day, 2),
            "paused": world.paused,
            "game_over": world.game_over,
            "tile_data": tile_data,
            "civs": civs_data,
            "zones": zones_data,
            "landmarks": landmarks_data,
            "events": events_data,
            "llm_calls": self._council.get_call_log() if hasattr(self, '_council') else [],
        }

    def _member_to_dict(self, m: MemberState) -> dict:
        """Serialize a MemberState to dict."""
        tile = tile_from_position(m.position)
        return {
            "id": m.id,
            "role": m.role.value,
            "x": round(m.position[0], 2),
            "y": round(m.position[1], 2),
            "hp": round(m.hp, 1),
            "task": m.task.value,
            "tile_x": tile[0],
            "tile_y": tile[1],
            "equipment": m.equipment,
            "armor": m.armor,
            "shield": m.shield,
            "house_id": m.house_id,
            "task_progress": round(m.task_progress, 1),
            "task_target": m.task_target,
            "general_id": m.general_id,
        }
