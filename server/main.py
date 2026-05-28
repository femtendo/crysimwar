"""
Main FastAPI application for the Emergent civilization simulation server.
Provides WebSocket endpoints for real-time client communication and
REST endpoints for simulation control.
"""

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
import asyncio
import json
import sys
from typing import Optional

from server.sim_engine import SimEngine
from server.profile_loader import list_profiles, get_profile_by_filename
from server.building_data import BUILDING_TYPES, PASSIVE_YIELDS, EQUIPMENT_RECIPES

app = FastAPI(title="Emergent - Civilization Simulation")

# CORS - allow all origins for development
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# ---------- Global State ----------

engine = SimEngine()

# Check for SQLite snapshot to resume from
try:
    from server.persist import load_latest_snapshot
    day, snapshot = load_latest_snapshot()
    if day is not None and day < 999:
        print(f"  [persist] Snapshot found: Day {day:.1f}. Resume available.")
        print(f"  [persist] Send POST /api/new-game?resume=true to resume.")
except Exception:
    pass  # no snapshot or persistence unavailable — proceed normally
active_connections: list[WebSocket] = []
tick_task: Optional[asyncio.Task] = None
pause_event = asyncio.Event()


# ---------- Broadcast Helper ----------

async def broadcast(data: dict):
    """Send a JSON message to all connected WebSocket clients."""
    message = json.dumps(data)
    disconnected = []
    for ws in active_connections:
        try:
            await ws.send_text(message)
        except Exception:
            disconnected.append(ws)
    for ws in disconnected:
        if ws in active_connections:
            active_connections.remove(ws)


# ---------- Game Loop ----------

async def game_loop():
    """Async tick loop that advances the simulation and broadcasts state."""
    global engine
    consecutive_errors = 0
    while engine.world is not None:
        if engine.world.game_over:
            # Game ended - send final state and stop
            snapshot = engine.get_state_snapshot()
            await broadcast(snapshot)
            break

        if not engine.world.paused:
            try:
                engine.tick()
                snapshot = engine.get_state_snapshot()
                await broadcast(snapshot)
                consecutive_errors = 0
            except asyncio.CancelledError:
                raise
            except Exception:
                from server.crash_logger import crash_logger
                crash_logger.log_crash(
                    exc_info=sys.exc_info(),
                    tick=engine.world.tick if engine.world else None,
                    day=engine.world.day if engine.world else None,
                )
                consecutive_errors += 1
                if consecutive_errors >= 3:
                    break  # Too many consecutive failures, shut down
                continue  # Don't broadcast after a failed tick

        # Interruptible sleep — use asyncio.Event so pause/resume is instant
        speed = max(0.01, engine.world.speed) if engine.world else 1.0
        tick_interval = 1.0 / speed
        pause_event.clear()
        try:
            await asyncio.wait_for(pause_event.wait(), timeout=tick_interval)
        except asyncio.TimeoutError:
            pass  # normal tick interval elapsed


def start_game_loop():
    """Start or restart the game loop as a background task."""
    global tick_task
    if tick_task is not None:
        tick_task.cancel()
    tick_task = asyncio.create_task(game_loop())


# ---------- REST Endpoints ----------

@app.get("/")
async def health_check():
    """Health check endpoint."""
    return {
        "status": "ok",
        "game_active": engine.world is not None,
    }


@app.get("/api/profiles")
async def get_profiles():
    """List available profiles for the NEW GAME dropdown."""
    return list_profiles()


@app.post("/api/new-game")
async def new_game(request: dict):
    """Start a new game with the specified profile."""
    profile_a = request.get("profile_a")
    profile_b = request.get("profile_b", "peoples_collective.txt")
    seed = request.get("seed", None)

    if not profile_a:
        return {"success": False, "error": "profile_a is required"}

    try:
        world = engine.new_game(profile_a_filename=profile_a, profile_b_filename=profile_b, seed=seed)
    except ValueError as e:
        return {"success": False, "error": str(e)}

    # Get opening statement from the profile
    profile = get_profile_by_filename(profile_a)
    opening_statement = ""
    if profile:
        opening_statement = profile.opening_statement

    # Start the game loop
    start_game_loop()

    return {
        "success": True,
        "opening_statement": opening_statement,
    }


@app.post("/api/pause")
async def pause_game():
    """Pause the simulation."""
    if engine.world is not None:
        engine.world.paused = True
        pause_event.set()
    return {"success": True, "paused": True}


@app.post("/api/resume")
async def resume_game():
    """Resume the simulation."""
    if engine.world is not None:
        engine.world.paused = False
        pause_event.set()
    return {"success": True, "paused": False}


@app.post("/api/speed")
async def set_speed(request: dict):
    """Set the simulation speed multiplier."""
    speed = request.get("speed", 1.0)
    valid_speeds = [0.25, 0.5, 1.0, 2.0, 4.0]
    if speed not in valid_speeds:
        return {"success": False, "error": f"Speed must be one of {valid_speeds}"}

    if engine.world is not None:
        engine.world.speed = speed
    return {"success": True, "speed": speed}


@app.post("/api/save")
async def save_game(request: dict):
    """Receive a save blob from the client. No server-side persistence needed.
    The client handles localStorage; this endpoint exists for future relay/cloud save."""
    return {"success": True}


@app.get("/api/game-info")
async def get_game_info():
    """Return static game data for the frontend info panel."""
    buildings = []
    for btype, data in BUILDING_TYPES.items():
        passive = PASSIVE_YIELDS.get(btype, {})
        buildings.append({
            "id": btype,
            "sprite": data['sprite'],
            "category": data['category'],
            "cost": data['cost'],
            "build_time_days": data['build_time_days'],
            "hp": data['hp'],
            "description": data['description'],
            "on_resource": data.get('on_resource'),
            "passive_yield": passive,
        })

    tile_types = [
        {"id": "forest", "sprite": "🌲", "yield": "2 wood + 0.1 food", "regrows": "10 days", "density": "20%"},
        {"id": "rock", "sprite": "🪨", "yield": "2 stone", "regrows": "never", "density": "10%"},
        {"id": "gold", "sprite": "🪙", "yield": "1 gold", "regrows": "never", "density": "5%"},
        {"id": "animal", "sprite": "🦌", "yield": "1 food", "regrows": "never", "density": "~2.5%"},
    ]

    mechanics = [
        {"title": "Food System", "description": "Each member consumes 0.2 food/day. Starvation at 0 food causes 1 HP/day damage. Passive building yields provide steady food income."},
        {"title": "Construction", "description": "Workers build structures via BUILD task. Progress = number of workers × build_time_days. Multiple workers accelerate construction."},
        {"title": "Housing", "description": "Each house supports 2 workers. Unhoused workers can only HARVEST, BUILD subsistence buildings (house/farm/tree_farm/gardening_plot/breeding_pen), or MOVE. §49."},
        {"title": "Reproduction", "description": "Every 3 days, a paired house (2 occupants with both alive) spawns a new worker if below population capacity."},
        {"title": "Combat", "description": "Same-tile resolution each tick. Damage = (1 + weapon_bonus) - (armor + shield defense) + rand(-1,1), min 0. Gear returns to stockpile on death."},
        {"title": "Win Conditions", "description": "Last standing (eliminate all enemy members), dominance (5x pop + 80% zones for 10 days), all zones controlled for 15 days, or enemy < 2 pop with no food buildings."},
        {"title": "Economy", "description": "Resources: wood, stone, gold, food, bronze, iron, steel. Manual harvest yields 2 wood + 0.1 food (forest), 2 stone (rock), 1 gold (gold), 1 food (animal)."},
    ]

    return {
        "buildings": buildings,
        "tile_types": tile_types,
        "mechanics": mechanics,
    }


# ---------- WebSocket Endpoint ----------

@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """WebSocket endpoint for real-time state push and client commands."""
    await websocket.accept()
    active_connections.append(websocket)

    # Send initial state snapshot if a game is active
    if engine.world is not None:
        try:
            snapshot = engine.get_state_snapshot()
            await websocket.send_text(json.dumps(snapshot))
        except Exception:
            pass

    try:
        while True:
            # Wait for messages from the client
            data = await websocket.receive_text()
            try:
                msg = json.loads(data)
            except json.JSONDecodeError:
                continue

            msg_type = msg.get("type")

            if msg_type == "pause":
                if engine.world is not None:
                    engine.world.paused = True
                    pause_event.set()
            elif msg_type == "resume":
                if engine.world is not None:
                    engine.world.paused = False
                    pause_event.set()
            elif msg_type == "speed":
                speed = msg.get("speed", 1.0)
                if engine.world is not None:
                    engine.world.speed = speed
            elif msg_type == "new_game":
                profile_a = msg.get("profile_a")
                profile_b = msg.get("profile_b", "peoples_collective.txt")
                seed = msg.get("seed", None)
                if profile_a:
                    try:
                        engine.new_game(profile_a_filename=profile_a, profile_b_filename=profile_b, seed=seed)
                        start_game_loop()
                    except ValueError:
                        pass

    except WebSocketDisconnect:
        pass
    finally:
        if websocket in active_connections:
            active_connections.remove(websocket)
