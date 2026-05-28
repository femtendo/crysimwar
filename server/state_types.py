from __future__ import annotations

"""
State Types for Emergent.
Dataclass definitions and type definitions for the simulation state.
Defines the structure of world state, civilizations, tiles, events,
buildings, zones, members, and all domain objects.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple, Literal
from enum import Enum


class TileType(str, Enum):
    EMPTY = "empty"
    FOREST = "forest"
    ROCK = "rock"
    GOLD = "gold"
    BUILDING = "building"
    ANIMAL = "animal"


class TaskType(str, Enum):
    IDLE = "IDLE"
    MOVING = "MOVING"
    HARVEST = "HARVEST"
    BUILD = "BUILD"
    FACTORY_WORK = "FACTORY_WORK"  # DEPRECATED — ingot buildings are passive. Kept for save compatibility.
    ARMORY_WORK = "ARMORY_WORK"
    EQUIP = "EQUIP"
    MOVE = "MOVE"
    PATROL = "PATROL"
    GUARD = "GUARD"
    DEMOLISH = "DEMOLISH"
    RETREAT = "RETREAT"


class Role(str, Enum):
    LEADER = "leader"
    GENERAL = "general"
    WORKER = "worker"


@dataclass
class Tile:
    type: TileType
    resource_amount: float = 0.0          # for manual-harvest depletion
    regrow_timer: Optional[float] = None  # days until resource returns (forest only: 10 days)
    building_id: Optional[str] = None     # if a building occupies this tile
    landmark: Optional[str] = None        # human-readable name for resource clusters


@dataclass
class CharacterProfile:
    name: str                    # "The Iron Chancellor"
    civ_name: str                # "The Dominion"
    color: str                   # "red" or "blue"
    ideology: str
    personality: str
    ethics: str
    strategic_bias: str
    opening_statement: str
    strategic_floor: str = ""  # optional — injected as strategic minimum guidance


@dataclass
class MemberState:
    id: str                                     # "w1", "leader-a", "g1"
    role: Role                                  # leader/general/worker
    position: Tuple[float, float]               # continuous (x, y)
    target: Optional[Tuple[float, float]] = None  # movement target
    hp: float = 10.0                            # max 10
    task: TaskType = TaskType.IDLE
    task_target: Optional[dict] = None          # e.g. {"type": "forest", "tile": (20,15)}
    task_progress: float = 0.0                  # ticks of progress on current task
    equipment: Optional[str] = None             # weapon: "wood_sword", "iron_sword", ...
    armor: Optional[str] = None                 # body armor: "stone_armor", ...
    shield: Optional[str] = None                # shield: "bronze_shield", ...
    house_id: Optional[str] = None              # assigned house for reproduction
    general_id: Optional[str] = None            # which general commands this worker (workers only)
    idle_reason: Optional[str] = None          # set by _run_fallback when worker stays IDLE
    # Task queue for persistent multi-day goals (Gate 2)
    task_queue: list = field(default_factory=list)


@dataclass
class Building:
    id: str                          # "House-3", "IronForge-1"
    type: str                        # "house", "farm", "iron_forge", ...
    tile: Tuple[int, int]            # (x, y) position
    hp: float                        # current HP
    max_hp: float                    # maximum HP (from building type table)
    build_progress: float = 1.0      # 0.0–1.0, 1.0 = complete
    owner: str = ""                  # "A" or "B"
    assigned_workers: List[str] = field(default_factory=list)  # DEPRECATED — no longer populated (factories passive, armories use proximity). Kept for save compat.
    original_tile_type: str = "empty"
    original_resource_amount: float = 0.0
    craft_queue: List[str] = field(default_factory=list)      # Armory: item names to craft (FIFO, max 5)
    craft_progress: float = 0.0                                # Armory: days of progress on current craft
    craft_item: Optional[str] = None                           # Armory: current item being crafted
    reproduction_timer: float = 0.0                            # House: days since last reproduction
    occupants: List[str] = field(default_factory=list)         # House: member_ids living here (max 2)


@dataclass
class Zone:
    """One of 16 zones in the 4x4 grid. Columns A-D, rows 1-4."""
    col: str      # A, B, C, D
    row: int      # 1, 2, 3, 4
    control: str = "unclaimed"  # "A", "B", "contested", "unclaimed"

    @property
    def name(self) -> str:
        return f"{self.col}{self.row}"


@dataclass
class Event:
    tick: int
    day: float
    type: str        # "HARVEST", "STARVATION", "DEATH", "PROMOTION", "BUILDING_COMPLETE", etc.
    civ: str         # "A" or "B"
    message: str
    data: dict = field(default_factory=dict)


@dataclass
class StrategicLog:
    """Per-civ strategic memory injected into every LLM prompt (§1)."""
    active_goals: List[dict] = field(default_factory=list)
    # Each: {"day": int, "goal": str, "target_day": Optional[int]}
    diplomatic_agreements: List[dict] = field(default_factory=list)
    # Each: {"id": str, "type": str, "start_day": float, "duration_days": int,
    #         "terms_text": str, "compliance_a": bool, "compliance_b": bool}
    recent_decisions: List[dict] = field(default_factory=list)
    # Each: {"day": int, "summary": str} (max 7 days, rolling window)
    state_changes: List[dict] = field(default_factory=list)
    # Each: {"day": int, "change": str} (max 7 days, rolling window)
    first_contact_day: Optional[float] = None  # day first enemy was spotted


@dataclass
class FogOfWar:
    """Tracks what a civ knows about the enemy (vision 8 tiles, 5-day decay)."""
    known_units: List[dict] = field(default_factory=list)
    # Each: {"id": str, "position": (x,y), "role": str, "last_seen_day": float,
    #         "equipment": str, "civ": str}
    known_buildings: List[dict] = field(default_factory=list)
    # Each: {"id": str, "type": str, "tile": (x,y), "last_seen_day": float, "hp": float}
    estimated_population: Optional[int] = None
    last_confirmed_pop_day: Optional[float] = None
    estimated_food: Optional[float] = None
    last_confirmed_food_day: Optional[float] = None
    estimated_vault: Optional[dict] = None
    last_confirmed_vault_day: Optional[float] = None


@dataclass
class CivState:
    id: str                                        # "A" or "B"
    color: str                                     # "blue" or "red"
    profile: CharacterProfile
    vault: Dict[str, float] = field(default_factory=lambda: {
        "wood": 0.0, "stone": 0.0, "gold": 0.0, "food": 15.0,  # was 10.0 (bumped for bootstrap buffer per M5 playtest)
        "bronze": 0.0, "iron": 0.0, "steel": 0.0
    })
    equipment_stockpile: Dict[str, int] = field(default_factory=dict)  # "iron_sword" → 4
    members: Dict[str, MemberState] = field(default_factory=dict)
    buildings: List[Building] = field(default_factory=list)
    general_slots: int = 1     # floor(pop/10) min 1, +1 with Barracks
    general_count: int = 0     # active generals
    spawn_corner: Tuple[int, int] = (0, 0)  # (0,0) for A, (79,79) for B
    strategic_log: StrategicLog = field(default_factory=StrategicLog)
    fog_of_war: FogOfWar = field(default_factory=FogOfWar)


@dataclass
class DiplomacyMessage:
    id: str
    type: str  # CEASEFIRE_PROPOSAL, RESOURCE_OFFER, TERRITORY_OFFER, MESSAGE, SURRENDER
    from_civ: str
    to_civ: str
    day: float
    terms_text: str = ''
    duration_days: int = 0
    offer: dict = field(default_factory=dict)  # for resource offers
    reasoning: str = ''
    accepted: bool = False  # response
    counter_terms: str = ''


@dataclass
class WorldState:
    day: float = 0.0                                # sim time in days
    tick: int = 0                                   # total ticks elapsed
    tiles: Dict[Tuple[int, int], Tile] = field(default_factory=dict)  # (x,y) → Tile
    civs: Dict[str, CivState] = field(default_factory=dict)           # "A"/"B" → CivState
    zones: Dict[str, Zone] = field(default_factory=dict)              # "A1" → Zone
    landmarks: List[dict] = field(default_factory=list)               # [{name, tiles, type}]
    event_log: List[Event] = field(default_factory=list)
    speed: float = 1.0                              # tick rate multiplier
    paused: bool = False
    game_over: Optional[dict] = None                # {"winner": "A", "reason": "last_standing", ...}
    diplomacy_messages: List[DiplomacyMessage] = field(default_factory=list)
    agreements: List[dict] = field(default_factory=list)  # active agreements


# ---------------------------------------------------------------------------
# Utility Functions
# ---------------------------------------------------------------------------

def tile_from_position(pos: Tuple[float, float]) -> Tuple[int, int]:
    """Convert continuous position to tile coordinate."""
    return (round(pos[0]), round(pos[1]))


def zone_from_tile(tile: Tuple[int, int]) -> str:
    """Get zone name from tile coordinate. e.g. (35, 52) → 'C3'"""
    col = chr(ord('A') + tile[0] // 20)
    row = tile[1] // 20 + 1
    return f"{col}{row}"


def distance(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    """Euclidean distance between two positions."""
    return ((a[0] - b[0])**2 + (a[1] - b[1])**2) ** 0.5


def tile_distance(a: Tuple[int, int], b: Tuple[int, int]) -> float:
    """Euclidean distance between two tile coordinates."""
    return ((a[0] - b[0])**2 + (a[1] - b[1])**2) ** 0.5
