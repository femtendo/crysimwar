"""Building Data Tables for Emergent M2+.
Contains all building types, factory recipes, and equipment recipes.
Single source of truth for the entire economic system."""
from typing import Dict, Optional

# All 12 building types with costs, HP, build times
# Gold costs per addendum §47.
# House/Farm/TreeFarm/Wall = gold-free. Everything else has gold cost.
BUILDING_TYPES: Dict[str, dict] = {
    "house": {
        "cost": {"wood": 15, "stone": 5},
        "build_time_days": 1,
        "hp": 20,
        "on_resource": None,  # built on empty tile
        "category": "civilian",
        "sprite": "🏠",
        "description": "+2 population capacity, enables reproduction"
    },
    "farm": {
        "cost": {"wood": 30, "stone": 10},
        "build_time_days": 3,
        "hp": 15,
        "on_resource": None,  # any empty tile
        "category": "civilian",
        "sprite": "🌾",
        "description": "+1 food/day passive yield"
    },
    "tree_farm": {
        "cost": {"wood": 20, "stone": 10},
        "build_time_days": 2,
        "hp": 20,
        "on_resource": "forest",  # MUST be on forest tile
        "category": "civilian",
        "sprite": "🌾",
        "description": "+1 wood + 0.4 food/day passive yield"
    },
    "gardening_plot": {
        "cost": {"wood": 8, "stone": 2},
        "build_time_days": 1,
        "hp": 10,
        "on_resource": None,
        "category": "civilian",
        "sprite": "🌱",
        "description": "+0.2 food/day passive yield. Cheap starter plot."
    },
    "breeding_pen": {
        "cost": {"wood": 12, "stone": 5},
        "build_time_days": 2,
        "hp": 20,
        "on_resource": "animal",
        "category": "civilian",
        "sprite": "🦌",
        "description": "Breeding pen. 1.0 food/day passive yield. Requires deer resource."
    },
    "stone_mine": {
        "cost": {"stone": 30, "wood": 10, "gold": 3},
        "build_time_days": 3,
        "hp": 40,
        "on_resource": "rock",  # MUST be on rock tile
        "category": "civilian",
        "sprite": "⛏",
        "description": "+2 stone/day passive yield"
    },
    "gold_mint": {
        "cost": {"stone": 40, "wood": 20, "gold": 5},
        "build_time_days": 4,
        "hp": 40,
        "on_resource": "gold",  # MUST be on gold tile
        "category": "civilian",
        "sprite": "🏛",
        "description": "+2 gold/day passive yield"
    },
    "bronze_foundry": {
        "cost": {"stone": 50, "gold": 10},
        "build_time_days": 6,
        "hp": 50,
        "on_resource": None,
        "category": "industrial",
        "sprite": "🔥",
        "description": "Passive: consumes 3 stone/day → produces 1 bronze/day. No worker needed."
    },
    "iron_forge": {
        "cost": {"stone": 60, "bronze": 40, "gold": 15},
        "build_time_days": 7,
        "hp": 60,
        "on_resource": None,
        "category": "industrial",
        "sprite": "🔨",
        "description": "Passive: consumes 2 bronze + 2 stone/day → produces 1 iron/day. No worker needed."
    },
    "steel_mill": {
        "cost": {"stone": 80, "iron": 50, "gold": 30},
        "build_time_days": 10,
        "hp": 80,
        "on_resource": None,
        "category": "industrial",
        "sprite": "⚙",
        "description": "Passive: consumes 2 iron + 1 gold/day → produces 1 steel/day. No worker needed."
    },
    "barracks": {
        "cost": {"wood": 40, "stone": 20, "gold": 10},
        "build_time_days": 4,
        "hp": 60,
        "on_resource": None,
        "category": "industrial",
        "sprite": "🛡",
        "description": "Enables PATROL orders. +1 general cap."
    },
    "armory": {
        "cost": {"wood": 30, "stone": 20, "gold": 15},
        "build_time_days": 4,
        "hp": 60,
        "on_resource": None,
        "category": "industrial",
        "sprite": "⚒",
        "description": "1+ workers craft equipment at the workbench. 1 item/day, 5-item FIFO queue. No formal assignment — worker just needs ARMORY_WORK task at this tile."
    },
    "wall": {
        "cost": {"stone": 10},
        "build_time_days": 0.5,
        "hp": 30,
        "on_resource": None,
        "category": "military",
        "sprite": "▪",
        "description": "-1 attacker damage on this tile"
    },
    "castle": {
        "cost": {"stone": 100, "iron": 40, "gold": 30},
        "build_time_days": 14,
        "hp": 200,
        "on_resource": None,
        "category": "military",
        "sprite": "🏰",
        "description": "+3 defender armor, 1 dmg/tick to enemies within 2 tiles, +4 command housing"
    },
}

# Factory inputs and outputs
# Factories consume inputs at day start if worker present, produce output at day end.
# ⚠ SUPERSEDED by FACTORY_UPKEEP (below). Kept for backward compatibility.
FACTORY_RECIPES: Dict[str, dict] = {
    "bronze_foundry": {"input": {"stone": 3}, "output": {"bronze": 1}},
    "iron_forge": {"input": {"bronze": 2, "stone": 2}, "output": {"iron": 1}},
    "steel_mill": {"input": {"iron": 2, "gold": 1}, "output": {"steel": 1}},
}

# Passive building daily yields
PASSIVE_YIELDS: Dict[str, dict] = {
    "farm": {"food": 1.0},
    "tree_farm": {"wood": 1.0, "food": 0.4},
    "stone_mine": {"stone": 2.0},
    "gardening_plot": {"food": 0.2},
    "gold_mint": {"gold": 2.0},
    "breeding_pen": {"food": 1.0},
}

# Ingot building upkeep and output (single source of truth)
# Buildings process in type-order: bronze_foundry → iron_forge → steel_mill.
# All-or-nothing: if vault lacks ANY input, building produces nothing that day.
# Earlier buildings can consume shared resources, starving later ones (intentional).
FACTORY_UPKEEP: Dict[str, dict] = {
    "bronze_foundry": {"input": {"stone": 3}, "output": {"bronze": 1}},
    "iron_forge":    {"input": {"bronze": 2, "stone": 2}, "output": {"iron": 1}},
    "steel_mill":    {"input": {"iron": 2, "gold": 1}, "output": {"steel": 1}},
}

# Equipment recipes: 5 tiers × 3 slots = 15 items
# Crafted at Armory, deposited to equipment_stockpile (SEPARATE from vault)
# Gold costs: bronze=1g, iron=2g, steel=3g. Wood/stone=0g.
EQUIPMENT_RECIPES: Dict[str, dict] = {
    # Weapons (swords) — attack_bonus used in combat
    "wood_sword":   {"materials": {"wood": 4},   "gold": 0, "slot": "weapon", "tier": "wood",   "attack_bonus": 1, "defense_bonus": 0},
    "stone_sword":  {"materials": {"stone": 4},  "gold": 0, "slot": "weapon", "tier": "stone",  "attack_bonus": 2, "defense_bonus": 0},
    "bronze_sword": {"materials": {"bronze": 3}, "gold": 1, "slot": "weapon", "tier": "bronze", "attack_bonus": 3, "defense_bonus": 0},
    "iron_sword":   {"materials": {"iron": 4},   "gold": 2, "slot": "weapon", "tier": "iron",   "attack_bonus": 4, "defense_bonus": 0},
    "steel_sword":  {"materials": {"steel": 3},  "gold": 3, "slot": "weapon", "tier": "steel",  "attack_bonus": 5, "defense_bonus": 0},
    # Body armor — defense reduces incoming damage
    "wood_armor":   {"materials": {"wood": 6},   "gold": 0, "slot": "armor", "tier": "wood",   "attack_bonus": 0, "defense_bonus": 1},
    "stone_armor":  {"materials": {"stone": 6},  "gold": 0, "slot": "armor", "tier": "stone",  "attack_bonus": 0, "defense_bonus": 2},
    "bronze_armor": {"materials": {"bronze": 4}, "gold": 1, "slot": "armor", "tier": "bronze", "attack_bonus": 0, "defense_bonus": 3},
    "iron_armor":   {"materials": {"iron": 5},   "gold": 2, "slot": "armor", "tier": "iron",   "attack_bonus": 0, "defense_bonus": 4},
    "steel_armor":  {"materials": {"steel": 4},  "gold": 3, "slot": "armor", "tier": "steel",  "attack_bonus": 0, "defense_bonus": 5},
    # Shields — defense stacks with armor, weaker than armor of same tier
    "wood_shield":  {"materials": {"wood": 3},   "gold": 0, "slot": "shield", "tier": "wood",   "attack_bonus": 0, "defense_bonus": 1},
    "stone_shield": {"materials": {"stone": 3},  "gold": 0, "slot": "shield", "tier": "stone",  "attack_bonus": 0, "defense_bonus": 1},
    "bronze_shield":{"materials": {"bronze": 2}, "gold": 1, "slot": "shield", "tier": "bronze", "attack_bonus": 0, "defense_bonus": 2},
    "iron_shield":  {"materials": {"iron": 3},   "gold": 2, "slot": "shield", "tier": "iron",   "attack_bonus": 0, "defense_bonus": 2},
    "steel_shield": {"materials": {"steel": 2},  "gold": 3, "slot": "shield", "tier": "steel",  "attack_bonus": 0, "defense_bonus": 3},
}

# Building categories (for §49 unhoused restriction)
SUBSISTENCE_BUILDINGS = {"house", "farm", "tree_farm", "gardening_plot", "breeding_pen"}  # Unhoused workers can BUILD these

# Building ID counters (used when creating new Building instances)
BUILDING_COUNTERS: Dict[str, int] = {}  # type → next number

def next_building_id(building_type: str) -> str:
    """Generate a unique building ID. e.g. 'House-1', 'House-2', 'IronForge-1'"""
    counter = BUILDING_COUNTERS.get(building_type, 0) + 1
    BUILDING_COUNTERS[building_type] = counter
    # Use title case for display IDs
    display_name = building_type.replace('_', ' ').title().replace(' ', '')
    return f"{display_name}-{counter}"

def can_afford(vault: dict, building_type: str) -> bool:
    """Check if vault has enough resources for a building."""
    cost = BUILDING_TYPES[building_type]['cost']
    for resource, amount in cost.items():
        if vault.get(resource, 0.0) < amount:
            return False
    return True

def deduct_cost(vault: dict, building_type: str):
    """Deduct building cost from vault."""
    cost = BUILDING_TYPES[building_type]['cost']
    for resource, amount in cost.items():
        vault[resource] = vault.get(resource, 0.0) - amount

def can_afford_equipment(vault: dict, item: str) -> bool:
    """Check if vault has enough materials + gold for an equipment recipe."""
    recipe = EQUIPMENT_RECIPES[item]
    for resource, amount in recipe['materials'].items():
        if vault.get(resource, 0.0) < amount:
            return False
    gold_cost = recipe['gold']
    if gold_cost > 0 and vault.get('gold', 0.0) < gold_cost:
        return False
    return True

def deduct_equipment_cost(vault: dict, item: str):
    """Deduct materials + gold from vault for an equipment recipe."""
    recipe = EQUIPMENT_RECIPES[item]
    for resource, amount in recipe['materials'].items():
        vault[resource] = vault.get(resource, 0.0) - amount
    gold_cost = recipe['gold']
    if gold_cost > 0:
        vault['gold'] = vault.get('gold', 0.0) - gold_cost
