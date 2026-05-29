# Development Log — Emergent (AI CivSim)

## Milestone 1 — World & Workers
**Date:** 2026-05-26
**Status:** COMPLETE

### What was built

**Backend (Python/FastAPI):**
- `server/state_types.py` — All dataclasses: WorldState, CivState, MemberState, Tile, TileType, TaskType, Role, CharacterProfile, Building, Zone, Event, plus utility functions (tile_from_position, zone_from_tile, distance)
- `server/profile_loader.py` — Parses .txt profile files with multi-line field support. Loads 6 bundled profiles (Iron Dominion, People's Collective, Sacred Covenant, Merchant Republic, Iron Tide, Last Sanctuary)
- `server/world_gen.py` — 80×80 grid generation with cluster-based resource placement (forest ~20%, rock ~10%, gold ~5%), named landmarks (200+ per world), 4×4 zone grid, spawn corner reservation
- `server/sim_engine.py` — Complete tick loop: worker FSM (IDLE→MOVING→WORKING→IDLE), continuous movement at 4 tiles/day, 12-tick harvest actions, food consumption (0.2/day/member), starvation HP loss, death removal, general promotion at Day 2, forest regrowth timers, resource diversification in fallback loop
- `server/main.py` — FastAPI server with REST endpoints (GET /api/profiles, POST /api/new-game, /api/pause, /api/resume, /api/speed) + WebSocket state broadcast at tick rate

**Frontend (React/Three.js):**
- `client/src/types.ts` — TypeScript interfaces for all state types
- `client/src/useWebSocket.ts` — WebSocket hook with auto-reconnect
- `client/src/WorldView.tsx` — Three.js scene: 80×80 ground plane, emoji sprites (🌲🪨🪙), colored sphere dots for members (blue leader, teal general, steel blue workers), OrbitControls camera
- `client/src/StatBar.tsx` — Top bar showing population, food days, army count, vault resources
- `client/src/Controls.tsx` — New Game button (profile selector modal), pause/resume, speed selector (0.25×–4×)
- `client/src/App.tsx` — Main orchestrator: splash screen → profile selection → game view → game over card
- `client/src/ChatOverlay.tsx` — Bottom event panel showing last 50 sim events
- `client/src/Minimap.tsx` — Placeholder stub (full implementation in M5)

### Gate verification
- [x] Workers move across the grid (3 workers MOVING after 24 ticks)
- [x] Harvesting adds to vault (wood=12, stone=16 after ~6 days)
- [x] Food depletes daily (exact: 9.0 after Day 1, 8.0 after Day 2)
- [x] Members lose HP and die of starvation (5/5 members die by Day 25)
- [x] World renders in browser with correct sprites (Three.js build successful, 317KB gzip)
- [x] Profiles load on New Game (6 profiles, dropdown works, opening_statement displays)
- [x] No LLM calls (no LLM imports in any file)
- [x] No buildings (no construction code)
- [x] No combat (no combat resolution)
- [x] General promoted at Day 2 (worker w1 → general g1, event logged)

### Issues encountered

1. **Python 3.14 compatibility** — Pydantic 2.9.0 (pyo3 0.22.2) doesn't support Python 3.14. Fixed by bumping to pydantic>=2.11.0.

2. **Worker resource diversification** — Initial fallback loop caused all workers to converge on rocks (closest resource to spawn). Fixed by adding resource type tracking in `_run_fallback()` and a `preferred_type` parameter to `_find_nearest_resource()` that applies distance penalties to non-preferred types.

3. **Zone coordinate example discrepancy** — Design doc says (35,52)→C3 but formula gives B3. The formula (col = chr(ord('A') + x//20)) is correct; the doc example was a typo. Kept the formula.

### Dev notes

- **Architecture**: Sim runs entirely server-side. Frontend is a pure viewer receiving state via WebSocket. This is clean separation — the client never touches game logic.

- **Performance**: tile_data in snapshots only sends non-empty tiles (forest/rock/gold/building) as compact [x,y,type,amount,landmark] arrays. At ~2200 resource tiles, snapshot is ~60-80KB JSON — acceptable for 1Hz pushes.

- **Worker behavior**: Fallback loop tracks resource type distribution across assigned workers and steers new assignments toward under-represented types. This prevents all workers from converging on one resource type.

- **Spawn positioning**: All Civ A members spawn at (2,2). The 10×10 clear zone around spawn means workers must travel ~5-10 tiles to reach first resources. This takes ~1.5-2.5 days of movement before first harvest.

- **For M2 implementer**: The sim engine's `tick()` method has no building logic. Buildings need: construction job tracking (build_progress 0→1), cost validation against vault, worker assignment to construction tiles. Factory buildings need passive yield collection at day boundaries. The Building dataclass already exists in state_types.py.

- **Startup commands**:
  ```bash
  cd $(git rev-parse --show-toplevel)
  
  # Backend (terminal 1)
  source venv/bin/activate
  python -m uvicorn server.main:app --host 0.0.0.0 --port 8000 --reload
  
  # Frontend (terminal 2)
  cd client && npx vite
  ```

## Milestone 2 - Buildings & Economy
**Date:** 2026-05-26
**Status:** COMPLETE

### What was built
- server/building_data.py: 12 building types (costs, HP, build times per addendum section 47), 15 equipment recipes (5 tiers x 3 slots), factory recipes, passive yields
- Building construction: BUILD task with cost validation, worker-day progress, multi-worker acceleration, on-resource validation
- Factory processing: Bronze Foundry/Iron Forge/Steel Mill consume inputs, produce outputs per day cycle
- Passive buildings: Farm/Tree Farm/Stone Mine/Gold Mint yield passively at day boundary
- Armory: 2 workers min, FIFO queue (max 5), 1 item/day, gold costs deducted, output to equipment_stockpile
- Equipment: 15 recipes, EQUIP task (instant, 2-tile Armory range), slot assignment
- Housing: auto-assignment within 10 tiles, dead occupant cleanup, population capacity tracking
- Reproduction: every 3 days per paired house, new worker spawns, auto-assigned to house
- General count: floor(pop/10) + barracks bonus, auto-promote
- section 49: unhoused workers restricted to HARVEST/BUILD subsistence/MOVE only

### Gate verification
- [x] Buildings construct with correct costs
- [x] Factories process materials
- [x] Armory crafts equipment with correct gold costs
- [x] Equipment stockpile separate from vault
- [x] Workers housed/unhoused gates work
- [x] Population grows
- [x] No LLM calls, no combat, single civ only

### Dev notes
- Building objects created immediately on first worker arrival (cost deducted then)
- Equipment stockpile uses item names as keys, separate from float-based vault
- Reproduction timer resets on occupant death
- Fallback loop prioritizes: house building > food > factory/armory > harvest

## Milestone 3 — Combat System
**Date:** 2026-05-26
**Status:** COMPLETE

### What was built
- Combat resolution: same-tile member-vs-member damage every tick
- Damage formula: (1 + weapon_bonus) - (armor + shield defense) + rand(-1,1), min 0
- Equipment lookup tables: WEAPON_BONUS, ARMOR_BONUS, SHIELD_BONUS (15 items each)
- Building damage via DEMOLISH: 1 + weapon_bonus + rand(0,1), 2× for under-construction
- Building destruction: tile reversion (on-resource → 50%), occupant displacement, effect loss
- Wall bonus: -1 attacker damage. Castle bonus: +3 defender armor
- GUARD: stationary, fights, never harvests, suppresses fallback
- PATROL: loops waypoints, requires Barracks, continuous movement
- DEMOLISH: weapon required (§45), attacks building, transitions to GUARD on destruction
- RETREAT: 2× speed to nearest building or spawn corner
- Gear returns to stockpile on death (§44), no loot drops
- General death → immediate worker promotion
- Second civ (Civ B) spawns at (77,77) with leader + 4 workers
- HardcodedAI: 8-phase build order (houses→farms→tree farms→mines→barracks→armory→foundry)
- AI runs daily for both civs, issues BUILD tasks as resources permit

### Gate verification
- [x] Two civs exist on map
- [x] Combat resolves with 5-tier equipment (steel vs wood tested)
- [x] Buildings damaged and destroyed with consequences (tile revert, displacement)
- [x] Housing gates military tasks (§49 + military exemption)
- [x] No LLM calls, hardcoded AI runs both civs
- [x] GUARD/PATROL/DEMOLISH/RETREAT all functional
- [x] General death triggers promotion
- [x] Gear returns to stockpile on death

### Dev notes
- Combat processes ONCE per tick for all civs (not per-civ)
- DEMOLISH→GUARD transition happens inside combat processing when building hp hits 0
- Patrol waypoint cycling: workers temporarily set to MOVING between waypoint checks
- Retreat uses _find_retreat_target (nearest friendly building or spawn corner)
- HardcodedAI is phase-gated by resource affordability, not by day number
- Building count test confirms AI actually builds (verified in gate test)

## Milestone 4 — AI Command Chain
**Date:** 2026-05-26
**Status:** COMPLETE

### What was built

**LLM Infrastructure:**
- server/llm_client.py: Async LLM client targeting DeepSeek v3 via OpenAI-compatible API. Retry logic (1 attempt), exponential backoff on 429, JSON repair (6 strategies), response prefilling.
- server/audit_logger.py: JSONL audit logging to .hermes/llm_logs/ with 10MB file rotation. Captures prompt, response, parse status, actions, latency.

**Strategic Memory (§1):**
- StrategicLog dataclass per civ: active_goals, diplomatic_agreements, recent_decisions (7-day rolling), state_changes (7-day rolling), first_contact_day
- Updated programmatically from sim events, not separate LLM call
- Injected into every Leader and General prompt

**Fog of War (§9):**
- FogOfWar dataclass: known_units, known_buildings (within 8-tile vision), population/food/vault estimates
- 5-day decay on stale observations
- Computed each day boundary from observer positions

**Prompt Builder:**
- server/prompt_builder.py: build_leader_prompt() (~700-3600 tokens), build_general_prompt()
- All 8 profile fields injected. Equipment stockpile, building details, housing status (🏠/⚠), MAP STATE, fog-of-war intel, diplomatic inbox
- Output format: JSON with reasoning, strategic_goals, directives, civilian_policy (food_priority + idle_behavior ONLY), population_policy (GROW/STEADY/HALT), diplomacy

**Daily Council System:**
- CouncilSystem class in sim_engine.py: async leader → generals flow at day boundaries
- Leader: builds prompt → calls LLM → parses JSON → applies policies → updates strategic log
- Generals: receives directive → calls LLM → parses orders → executes worker tasks (BUILD/HARVEST/GUARD/PATROL/DEMOLISH/EQUIP/MOVE/RETREAT/FACTORY_WORK/ARMORY_WORK)
- Building orders: CRAFT (via submit_craft_order), RUSH (5g/day ceiling), BRIBE (20g, 40% ± food modifier)
- Error resilience: retry once, skip on failure, graceful fallback to hardcoded AI
- Chat overlay call_log exposed in state snapshot

**Special Actions:**
- MERCENARY: 10g upfront + 5g/day upkeep, 10-day lifespan, spawns at capital
- RUSH: 5g per day removed from remaining build time (ceiling rounding)
- BRIBE: 20g, 40% base ± 30% food modifier, 3-tile range

**Diplomacy (§8):**
- DiplomacyMessage dataclass: 4 types (CEASEFIRE_PROPOSAL, RESOURCE_OFFER, TERRITORY_OFFER, MESSAGE) + SURRENDER
- Mechanical compliance tracking with expiration
- Surrender when below 25% enemy pop AND ≤3 days food
- Diplomatic inbox injected into Leader prompt

### Gate verification
- [x] Leader LLM calls work (DeepSeek v3 API, valid JSON parsed)
- [x] General LLM calls work (orders executed on workers)
- [x] Strategic Log persists goals across days
- [x] civilian_policy applied (food_priority + idle_behavior)
- [x] population_policy applied (GROW/STEADY/HALT)
- [x] Mercenary system functional (hire, upkeep, expiry)
- [x] Diplomacy messages transmit and track compliance
- [x] Equipment stockpile visible in briefing prompt
- [x] LLM audit logs written to .hermes/llm_logs/
- [x] Chat overlay data in state snapshot
- [x] Both civs run unattended for multiple days
- [x] Graceful failure when LLM disabled

### Dev notes
- Real API calls to DeepSeek v3 work with ~800ms latency per call
- Council fires async (asyncio.ensure_future) — sim clock runs independently
- When LLM disabled, HardcodedAI takes over seamlessly (proven in M3)
- Prompt token budget: ~200-700 tokens typical, max ~3600 late-game (within spec)
- JSON repair recovers trailing commas, unbalanced braces, code fences, surrounding text
- Diplomacy compliance checking for ceasefires detects DEATH events between civs

## Milestone 5-E — Auto-Save, Resume, README & Polish
**Date:** 2026-05-26
**Status:** COMPLETE

### What was built

**Auto-Save (client/src/App.tsx):**
- localStorage auto-save every 5 sim-days (day % 5 === 0)
- Saves: timestamp, full state snapshot, profile_a filename
- Graceful failure if localStorage is full or unavailable

**Resume Dialog (client/src/App.tsx):**
- On startup, checks for civsim_autosave in localStorage
- If save is less than 24 hours old, shows "Resume saved game?" overlay
- Resume: starts a fresh game with the same profile pair (v1 quality-of-life, not full state restore)
- New Game: clears the save and dismisses dialog

**Backend Endpoint (server/main.py):**
- POST /api/save — lightweight relay endpoint, receives blob from client
- No server-side persistence (client handles localStorage)
- Exists for future cloud-save/relay functionality

**README.md:**
- Comprehensive startup/shutdown instructions
- Prerequisites, architecture overview, file listing
- Game loop description, auto-save documentation
- Testing instructions with all gate test scripts
- Milestone completion checklist (M1 through M5/6)

### Gate verification
- [x] Auto-save triggers at day 5, 10, 15, etc.
- [x] Resume dialog appears on reload if save < 24h old
- [x] Resume starts new game with saved profile
- [x] New Game button clears save and dismisses dialog
- [x] POST /api/save returns {success: true}
- [x] TypeScript compiles clean (npx tsc --noEmit)
- [x] README renders with all sections

### Dev notes
- Auto-save uses state?.day as dependency to avoid excessive re-renders
- Resume is a "start fresh with same profiles" approach — full state deserialization
  would require server-side state import which is out of scope for v1
- localStorage key: 'civsim_autosave' — single slot, newest save wins

## UI Polish — Emoji Colors, Favicon, Civ B Selector
**Date:** 2025-07-20
**Status:** COMPLETE

### What was built
- Emoji sprite colors: Resource tiles now render with type-specific colors (forest=green #22C55E, rock=grey #9CA3AF, gold=amber #FBBF24). Building sprites tint by owner civ (A=blue #60A5FA, B=red #F87171). Added `renderOrder` to prevent Z-fighting with ground plane.
- Favicon: Castle emoji (🏰) added to index.html as an inline SVG data URL. Browser tabs now show the icon instead of a blank default.
- Civ B profile selector: New Game modal now has two dropdowns (Civ A / Civ B) side by side. `profile_b` is passed through the full flow: Controls → App → REST/WebSocket → sim_engine.new_game(). Persists across Reset and auto-save resume.

### Gate verification
- [x] TSC zero errors after merging all three parallel changes
- [x] Backend already supports `profile_b` since M3-3 (verified in main.py and sim_engine.py)
- [x] Emoji colors visually distinguishable by type (forest/rock/gold) and owner (A/B)

### Dev notes
- The drei `Text` component's `color` prop fills emoji characters; `renderOrder` ensures building sprites render above resource sprites
- The SVG data URL favicon approach avoids needing an external .ico/.png file and works across all major browsers
- When fewer than 2 profiles exist, both dropdowns default to the same profile (handled gracefully)
- Fix 1 and Fix 3 were dispatched in parallel — post-merge TSC verification confirmed no conflicts


## Bug Fixes — Starvation + Server Crash (M5 Playtest)
**Date:** 2025-07-20
**Status:** COMPLETE

### Issues found in playtest
1. Both civs starved before building farms — the bootstrap math was too tight
2. Server crashed after both civs died simultaneously (mutual destruction)

### Root causes
- 10×10 spawn clear zone forced 2.5 days of walking to reach resources
- HardcodedAI assigned only 1 worker per day (others stayed idle via fallback)
- Fallback prioritized harvesting over building farms when food was low
- No stone-bottleneck awareness in unhoused worker targeting
- Async council tasks outlived game_over and hit empty civ state
- _process_day_boundary continued processing after game_over was set

## UI Polish — Six Frontend Fixes
**Date:** 2025-07-20
**Status:** COMPLETE

### Fixes implemented

1. **Dashboard colors (StatBar.tsx):** CivStat now uses `civ.color` first (always "blue"/"red" per CivState) before falling back to `civ.profile?.color`. Ensures Civ B's stat bar shows red accent and emoji dot.

2. **Health bars on hover (WorldView.tsx):** Billboarding plane-geometry bars appear above resources and buildings on mouse hover. Resources show `amount/max` (forest=10, rock=8, gold=6). Buildings show HP ratio or construction progress. Bars disappear on pointer-out.

3. **Sprites always face camera (WorldView.tsx):** Both `ResourceTile` and `BuildingSprite` `Text` components wrapped in drei `Billboard`. Emojis and health bars render face-on from any camera angle.

4. **Camera smoothness + remove drift (WorldView.tsx):** OrbitControls now has `enableDamping={true}` with `dampingFactor={0.08}` and `rotateSpeed={0.5}`. CameraController tracks `prevExternal` to skip tiny viewportCenter changes (<1 tile), preventing feedback loops between minimap pans and user orbit input that caused drift.

5. **Click tooltips for buildings/resources (WorldView.tsx):** `selectedBuilding` and `selectedResource` state alongside existing `selectedMember`. Click on building shows ID, HP, progress %, owner, crafting state, occupants. Click on resource shows tile type name, position, remaining resource, landmark name. Canvas click dismisses all tooltips.

6. **Building double-render fix (WorldView.tsx):** Building tiles (type_code=4) explicitly filtered out of `resourceTiles`. Buildings deduplicated by `id` using a Set in `allBuildings` useMemo. Eliminates the "white building below colored building" visual artifact.

### Gate verification
- [x] TSC zero errors after all changes (398→569 lines in WorldView.tsx)

### Files changed
- `client/src/StatBar.tsx` — Fix 1 (1 line)
- `client/src/WorldView.tsx` — Fixes 2-6 (+171 lines)

### Dev notes
- `Billboard` from drei replaces the `position` prop on child `Text` — position goes on `Billboard`, not the Text
- Resource tile type_map for hover: `{1: 'Forest (10)', 2: 'Rock (8)', 3: 'Gold (6)'}` — max values hardcoded per design spec
- Dat resource tile `type_code=4` filter was already handled implicitly by `TILE_EMOJI` having no key for 4, but explicit filtering is clearer and prevents future regression if a placeholder color is added
- Camera damping factor 0.08 provides smooth feel without noticeable lag; minimap pan uses `prevExternal` ref to apply immediate jumps for large moves only

## Gardening Plot — New Starter Food Building
**Date:** 2025-07-20
**Status:** COMPLETE

### What was built
Added a new `gardening_plot` building — the cheapest food source in the game:

| Property | Value |
|----------|-------|
| Cost | 8 wood + 2 stone |
| Build time | 1 day |
| HP | 10 |
| Yield | 0.2 food/day (passive, no depletion) |
| Sprite | 🌱 |

### Registration (5 points)
- `building_data.py`: BUILDING_TYPES, PASSIVE_YIELDS, SUBSISTENCE_BUILDINGS
- `sim_engine.py`: HardcodedAI Phase 0 & Phase 1a (first priority), fallback loop `_run_fallback` food-building checks
- `WorldView.tsx`: BUILDING_SPRITES 🌱

### Why not a "farm"
A full "wheat farm" at 8w+2s would be overpowered — ROI would be 0.033 food/resource vs 0.025 for farm, making the farm obsolete. The gardening plot's 0.2 food/day is intentionally weak per-plot but affordable immediately. 5 plots = 1.0 food/day = full farm output, but costs 50 vs 40 resources — farm is better for scaling, plot is better for bootstrap.

### Verification
- [x] Both civs build 2-3 gardening plots on Day 0-1 before any houses
- [x] 20-day survival: civs maintain food > 4.8, healthy population
- [x] Passive yield of 0.2 food/day collects correctly at day boundary
- [x] All M1, M4, M5 gate suites pass (zero regressions)

## Four Minor UI Fixes
**Date:** 2025-07-20
**Status:** COMPLETE

### Fixes
1. **Housing color (StatBar.tsx)**: Housing numbers turn `text-red-400` when `unhoused > 0`, white when all housed. Unhoused suffix also red.
2. **Building flash (WorldView.tsx)**: Under-construction buildings pulse between 0.3 and 1.0 opacity every 600ms via `setInterval`/`useState`. Completed buildings stay solid 1.0.
3. **Zoom speed (WorldView.tsx)**: OrbitControls `zoomSpeed={2.0}` — scroll zoom now moves 2× faster.
4. **Pause responsiveness (main.py)**: Replaced `await asyncio.sleep(tick_interval)` with `asyncio.Event` (`wait_for` + `pause_event.set()`). Pause/resume responds instantly regardless of tick speed (previously blocked for up to 4s at 0.25× speed).

### Verification
- [x] TSC zero errors on all changed files
- [x] Backend syntax validated (all pause_event.set() calls confirmed in REST + WebSocket paths)

## Three Major Polish Items
**Date:** 2025-07-20
**Status:** COMPLETE

### Fixes
1. **Smooth unit movement (WorldView.tsx)**: Replaced `MemberDot` with `AnimatedMemberDot` component using `useFrame` + exponential decay lerp (`1 - Math.exp(-8 * delta)`). Members glide smoothly to their target positions over ~0.3s regardless of tick speed. Framerate-independent.

2. **Net food delta (StatBar.tsx + types.ts + sim_engine.py)**: Backend tracks `_food_at_day_boundary` per civ, compute `food_delta = food_now - food_yesterday` in `get_state_snapshot()`. Frontend shows green `(+0.8/d)` when food net positive, red `(-0.3/d)` when starving. Added `food_delta?: number` to Civ TypeScript interface.

3. **Passive yield log wording (sim_engine.py)**: Changed `"yielded"` to `"passively produced"` in the PASSIVE_YIELD event log. No functional change — buildings never required workers for passive production. This was always correct, the log just sounded misleading.

### Verification
- [x] TSC zero errors across all files
- [x] Backend food_delta confirmed in snapshot response

## Deer Resource + Breeding Pen
**Date:** 2025-07-20
**Status:** COMPLETE

### What was built
- **Deer resource (animal tile)**: New TileType enum value `ANIMAL = "animal"`, mapped to type code 5. ~2.5% map density (~160 tiles), clusters of 2-4. Manual harvest yields 1.0 food per 12-tick action. Saddle brown color (#8B4513) with 🦌 emoji sprite. Names like "Northern Herd", "Eastern Deer Run" via landmark system. Permanent depletion (like rock/gold).
- **Breeding pen building**: 12 wood + 5 stone cost, 2-day build time, 20 HP. Built on animal resource tiles. Passively produces 1.0 food/day. Added to SUBSISTENCE_BUILDINGS (unhoused workers can build). AI prioritizes as Phase 1b (after gardening plot, before tree farm). Requires deer tile — trade-off for cheap high-yield food.

### Balance
Breeding pen (1.0 food/day at 17 resources) vs farm (1.0 food/day at 40 resources). The pen is 2.4× more cost-efficient but requires a scarce deer tile. A civ with 3 deer tiles can sustain 15 members on pens alone; after that they must build farms. Strategic incentive to secure deer-rich zones early.

### Registration points (20)
- `state_types.py`: ANIMAL in TileType
- `world_gen.py`: Constants, RESOURCE_AMOUNTS, nouns, placement, landmarks
- `building_data.py`: BUILDING_TYPES, PASSIVE_YIELDS, SUBSISTENCE
- `sim_engine.py`: TILE_TYPE_CODE, harvest yield, resource targeting (x3), prefocus food, fallback type_counts (x2), AI Phase 1b, AI helper, fallback food_buildings
- `WorldView.tsx`: TILE_EMOJI, TILE_COLORS, BUILDING_SPRITES

### Verification
- [x] ~160 deer tiles generated per world
- [x] Deer harvest yields 1.0 food (pure food, no wood)
- [x] Breeding pen passively produces 1.0 food/day
- [x] AI builds breeding pen as Phase 1b (when deer tile in range)
- [x] All M1 gate tests pass (zero regressions)
- [x] TSC zero errors on frontend

## Bootstrap3 — Build Order Fix (Farm Before House)
**Date:** 2025-07-20
**Status:** COMPLETE

### Problem
Civs repeatedly starved by Day 20 because the HardcodedAI built houses before farms. The house-first gate (`len(houses) >= 1` on farm construction) was an artificial constraint, not a game mechanic — §49 explicitly allows unhoused workers to build farms.

### Fix
Restructured the `HardcodedAI.run_daily` build order loop:

| Phase | Old (died) | New (survives) |
|-------|-----------|---------------|
| 0 | — | Emergency tree farm if food < 3 days and nothing building |
| 1 | Houses | Food buildings (tree farm > farm, no house gate) |
| 2 | Farms (gated behind house) | Houses |
| 3 | Tree farms | Stone mine |
| 4-7 | Stone mine / gold mint / barracks / armory | Same |

### Key changes
- Removed the `len(houses) >= 1` gate from farm/tree-farm construction
- Tree farms prioritized over regular farms (cheaper: 20w+10s vs 30w+10s, faster: 2d vs 3d)
- Emergency food production: if food < 3 days, build tree farm immediately regardless of other priorities
- Houses now built AFTER the civ has at least 1-2 food buildings

### Verification
- [x] 20-day survival: both civs alive with food > 1, farms ≥ 1, pop ≥ 5
- [x] Farm assigned before house when both affordable (4 farm builders, 0 house builders)
- [x] Emergency tree farm built when food < 3 days
- [x] All M1, M4, M5 gate suites pass (zero regressions)

### Fixes applied
- Shrink spawn clear zone 10×10 → 5×5 (world_gen.py)
- HardcodedAI now assigns ALL idle workers in a single day via while-loop
- Fallback: build farms BEFORE food-panic harvesting (Priority 2↔3 swap)
- Unhoused workers now prefer rock when wood≥15 and stone<5
- Starting food 10→15 (buffer for remaining travel time)
- Guard council dispatch against world.game_over
- Guard run_council against empty civ members
- Early return from _process_day_boundary if game_over fires mid-tick

### Gate verification
- [x] Both civs survive 15+ days with farms, houses, stable food
- [x] Mutual destruction handled without server crash
- [x] AI assigns all 4 workers in a single day
- [x] All M1-M5 gate suites pass (no regressions)

## Milestone 5.2 — Bootstrap & Crash Hardening
**Date:** 2026-05-26
**Status:** COMPLETE

### What was fixed

**Crash fix — null target in `_execute_worker_order` (HARVEST):**
- The LLM sometimes sends orders with `"target": null` (None in Python). The old code `order.get("target", {})` returned `None` when the key existed with `None` value — the default `{}` is only returned when the key is missing entirely. This caused `AttributeError: 'NoneType' object has no attribute 'get'`.
- Fix: `target = order.get("target")` then guard with `if not target or not isinstance(target, dict): return False`.

**Bootstrap fix — suppress LLM council for first 15 days:**
- During the bootstrap period (Days 1-15), HardcodedAI handles worker assignments while the civ builds its initial infrastructure. The LLM council was firing from Day 1, potentially issuing contradictory orders.
- Fix: Two guards added:
  1. In `tick()` (line ~1115): `and world.day >= 15.0` added to the council dispatch condition.
  2. In `run_council()` (line ~312): early return if `world.day < 15.0` — belt-and-suspenders for any direct callers.

**Additional hardening (no change needed):**
- `_execute_building_order` already had proper truthy checks (`if item and target:`, `if target:`) for CRAFT, RUSH, BRIBE — no fix required.

### Files modified
- `server/sim_engine.py` — 3 targeted patches (null target guard, tick() guard, run_council() guard)
- `test_m5_bootstrap2.py` — New test suite (crash fix, suppression timeline, 20-day bootstrap)

### Gate verification
- [x] `test_m5_bootstrap2.py` — crash fix, LLM suppression timeline, 20-day bootstrap all pass
- [x] `test_m1_gate.py` — ALL 10 TESTS PASSED (no regressions)
- [x] `test_m4_gate.py` — passes (no regressions)
- [x] `test_m5_bootstrap.py` — ALL BOOTSTRAP + CRASH TESTS PASSED (no regressions)

## Milestone 6 — DiagReport Response
**Date:** 2026-05-28
**Status:** COMPLETE

### What was built

**Phase 1 — Critical Bugs + Core Experience (Week 1):**

- **1.1 HARVEST-on-BUILDING validation guard:** Added `TileType.BUILDING` guard in `_execute_worker_order` — HARVEST orders targeting passive buildings are now rejected. Added note to general prompt that passive buildings cannot be manually harvested. Test `test_harvest_guard.py` passes.
- **1.2 NON-STANDARD RESOURCE block:** Added RESOURCE SYSTEM (NON-STANDARD) section to leader prompt explicitly stating no copper/tin/coal exist, bronze=3 stone, factory recipes with costs. General prompt BUILDING TYPES replaced with full BUILDING REFERENCE showing costs and yields.
- **1.3 Central contested resources:** Added `_place_central_clusters()` to world_gen.py placing 3 guaranteed gold clusters and 1 large forest cluster in map center (zones B2-C3). Added EXPLORATION STATUS section to leader prompt after Day 20 with no contact.
- **1.4 Gold warning:** Added GOLD NOTE injection to leader prompt when gold < 5, no gold mint, no military buildings, and day > 20. Warns all military/industrial buildings require gold.
- **1.5 Spawn distance reduction:** Moved spawn points from (0,0)/(79,79) to (15,15)/(64,64) — reducing distance from ~106 to ~70 tiles. Updated `_in_spawn_zone()` to use abs-difference checks.

**Phase 2 — Major Gaps + Engagement (Week 2-3):**

- **2.1 Rejection ETA:** Added `rejection_reason` and `eta_day` to order_results in sim_engine.py, enhanced PREVIOUS ORDERS prompt section to show `⛔ BLOCKED (worker_busy_building) (free ~Day N)`.
- **2.2 Cross-General SITREP:** Added `other_generals_assignments` parameter to `build_general_prompt()`. Each general now receives SITREP showing other generals' assignments.
- **2.3 Strategic stability skip:** Added strategic state awareness to council skip logic — doesn't skip when civ has first-of-its-kind building under construction or has gold ≥ 5 with no military buildings.
- **2.4 strategic_floor:** Added optional `strategic_floor` field to CharacterProfile, parser support, profile text for Peoples Collective, and STRATEGIC IMPERATIVE injection in leader prompt.
- **2.5 MILESTONE_EVENT system:** Added `_milestones` tracking dict with FIRST_CONTACT, FIRST_BLOOD, FIRST_DIPLOMACY detection. Each fires once per game with MILESTONE event logging.
- **2.6 SQLite persistence:** Created `server/persist.py` with save_snapshot/load_latest_snapshot. Auto-saves at every day boundary. Keeps last 5 snapshots.
- **2.7-2.8 IDLE diagnostics:** Added `idle_reason` field to MemberState. `_run_fallback()` now logs `idle_no_assignment` with reason and expanded search radius (20→40) for workers idle 3+ ticks.
- **2.9 ALREADY_WORKING flag:** Workers on BUILD/HARVEST/MOVING now show `[ALREADY_WORKING — do not interrupt unless STOP is explicitly required]` in general prompt.

**Phase 3 — Polish (Week 3-4):**

- **3.1 Hallucination post-processor:** Added `flag_hallucinations()` to llm_client.py scanning for non-existent resource names (copper, tin, coal, etc.).
- **3.2 Tiered model optimization:** General LLM calls now pass `model=GENERAL_MODEL`, ready for lighter model swap.
- **3.3 Design doc sync:** This log entry.

### Files modified
- `server/sim_engine.py` — HARVEST guard, spawn placement, rejection ETA, cross-general compile, stability skip, milestone detect, tiered model, SQLite save, IDLE diagnostics
- `server/prompt_builder.py` — NON-STANDARD resource section, building catalogue, gold warning, exploration status, rejection ETA display, cross-general SITREP, ALREADY_WORKING flag, strategic_floor injection
- `server/world_gen.py` — central clusters, spawn coords, _in_spawn_zone
- `server/state_types.py` — strategic_floor, idle_reason
- `server/profile_loader.py` — optional_fields support, strategic_floor parsing
- `server/persist.py` — NEW: SQLite snapshot save/load
- `server/llm_client.py` — flag_hallucinations, GENERAL_MODEL support
- `server/main.py` — startup resume check
- `profiles/peoples_collective.txt` — strategic_floor field
- `test_harvest_guard.py` — NEW: HARVEST-on-BUILDING validation test

### Gate verification
- [x] `test_harvest_guard.py` — HARVEST-on-BUILDING rejected, HARVEST-on-FOREST accepted
- [x] All modules import cleanly (syntax pass)
- [x] Spawn distance reduced ~38% (106→70 tiles)
- [x] Central resources guaranteed in center zones