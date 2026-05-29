[![-----------------------------------------------------](https://raw.githubusercontent.com/andreasbm/readme/master/assets/lines/colored.png)](#emergent---ai-zero-player-civilization-simulation)

# ➤ Emergent - AI Zero-Player Civilization Simulation

A zero-player civilization simulation where two AI-led factions are placed on a shared
80×80 world and left to run. You watch. You don't play.


[![-----------------------------------------------------](https://raw.githubusercontent.com/andreasbm/readme/master/assets/lines/colored.png)](#prerequisites)

## ➤ Prerequisites

- Python 3.11+ (3.14 on macOS is fine — a venv is used)
- Node.js 18+
- npm


[![-----------------------------------------------------](https://raw.githubusercontent.com/andreasbm/readme/master/assets/lines/colored.png)](#quick-start)

## ➤ Quick Start

    cd /crysimwar
    ./start.sh

    Press Ctrl+C to stop. Or run `./stop.sh` to force-stop stuck processes.

    Frontend: http://localhost:5173
    Backend:  http://localhost:8000


[![-----------------------------------------------------](https://raw.githubusercontent.com/andreasbm/readme/master/assets/lines/colored.png)](#stopping)

## ➤ Stopping

    ./stop.sh        # Force-stop all servers on ports 8000 and 5173
    # Or press Ctrl+C in the terminal where start.sh is running.


[![-----------------------------------------------------](https://raw.githubusercontent.com/andreasbm/readme/master/assets/lines/colored.png)](#configuration)

## ➤ Configuration

### LLM Provider
The sim uses DeepSeek v3 by default. API key is in `.env`:

    DEEPSEEK_API_KEY=sk-...

To run without LLM (uses hardcoded AI from M3):

    No changes needed — the CouncilSystem gracefully falls back when API calls fail
    or when `_council._llm_enabled = False` (set via code).

### Tick Speed
Default: 1 tick/second (1 sim-day = 24 seconds real-time).
Adjustable via the frontend speed slider: 0.25×, 0.5×, 1×, 2×, 4×.

### Character Profiles
Located in `/profiles/`. Each `.txt` has 8 fields.
To use a custom profile, drop a `.txt` file in the directory — it appears in the
NEW GAME dropdown immediately.


[![-----------------------------------------------------](https://raw.githubusercontent.com/andreasbm/readme/master/assets/lines/colored.png)](#architecture)

## ➤ Architecture

Backend (Python, FastAPI + asyncio):
- server/state_types.py      — Dataclass definitions
- server/world_gen.py        — 80×80 map generation, resources, landmarks
- server/profile_loader.py   — Character profile parser
- server/building_data.py    — Building/equipment/factory recipe tables
- server/sim_engine.py       — Tick loop, FSM, combat, economy, AI (~2800 lines)
- server/prompt_builder.py   — LLM prompt assembly
- server/llm_client.py       — Async LLM API client with retry/JSON repair
- server/audit_logger.py     — LLM call audit logging (JSONL)
- server/main.py             — FastAPI server + WebSocket state broadcast

Frontend (React 18, Three.js via @react-three/fiber, Tailwind):
- client/src/App.tsx         — Main app state machine (splash → game → game_over)
- client/src/WorldView.tsx   — 3D grid with emoji sprites, member dots, building sprites, camera controls
- client/src/StatBar.tsx     — Top bar: population, food, army, equipment, housing
- client/src/ChatOverlay.tsx — Two-column AI reasoning drawer (blue/red)
- client/src/Minimap.tsx     — 160×160 canvas minimap with zone control fill
- client/src/Controls.tsx    — New Game, Pause/Resume, Speed, Reset
- client/src/useWebSocket.ts — WebSocket hook to backend


[![-----------------------------------------------------](https://raw.githubusercontent.com/andreasbm/readme/master/assets/lines/colored.png)](#game-loop)

## ➤ Game Loop

1. Two civs spawn at opposite corners (A: top-left, B: bottom-right)
2. Workers harvest, build houses/farms, grow population via reproduction
3. Daily 'council': Leader LLM issues directives → Generals LLM issue worker orders
4. Combat resolves per-tick when opposing units share a tile
5. Buildings have HP and can be DEMOLISHED
6. Game ends when: one civ eliminated, or dominance threshold met (5× pop + 80% zones for 10 days, all zones 15 days, or enemy crushed)


[![-----------------------------------------------------](https://raw.githubusercontent.com/andreasbm/readme/master/assets/lines/colored.png)](#auto-save)

## ➤ Auto-Save

The client auto-saves game state to browser localStorage every 5 sim-days.
On reload, if a save less than 24 hours old exists, a "Resume?" dialog appears.
Resuming starts a fresh game with the same profile pair (full state restoration
is not supported in v1 — this is a quality-of-life feature).


[![-----------------------------------------------------](https://raw.githubusercontent.com/andreasbm/readme/master/assets/lines/colored.png)](#testing)

## ➤ Testing

    cd /crysimwar
    source venv/bin/activate

Run all tests:

    python -c "
    import subprocess, sys
    tests = ['test_m1_gate.py', 'test_m2_gate.py', 'test_m3_gate.py', 'test_m4_gate.py', 'test_m5_win.py', 'test_m5_emergency.py']
    for t in tests:
        print(f'=== {t} ===')
        try:
            result = subprocess.run([sys.executable, t], capture_output=True, text=True, timeout=120)
            print(result.stdout[-200:] if result.stdout else '')
        except Exception as e:
            print(f'Error: {e}')
    "


[![-----------------------------------------------------](https://raw.githubusercontent.com/andreasbm/readme/master/assets/lines/colored.png)](#milestones-completed)

## ➤ Milestones Completed

- M1: World & Workers (grid, movement, harvest, food, starvation)
- M2: Buildings & Economy (12 building types, factories, armory, equipment, housing, reproduction)
- M3: Combat System (damage formula, 5-tier equipment, GUARD/PATROL/DEMOLISH/RETREAT, building destruction, hardcoded AI)
- M4: AI Command Chain (LLM client, prompts, council, strategic log, fog of war, diplomacy, mercenaries)
- M5/6: Polish (win conditions, emergency LLM calls, leader succession, minimap, tooltips, auto-save, game over card)
