"""
World Generator for Emergent.
Procedurally generates the initial world map, resource distribution,
terrain types, and starting faction positions. Supports seeded generation
for reproducibility.
"""

import random
from typing import Dict, List, Set, Tuple, Optional

from server.state_types import Tile, TileType, Zone, WorldState


# --- Constants ---

WORLD_SIZE = 80
TOTAL_TILES = WORLD_SIZE * WORLD_SIZE  # 6400

# Resource targets (percentage of total tiles)
FOREST_TARGET = int(TOTAL_TILES * 0.20)  # ~1280
ROCK_TARGET = int(TOTAL_TILES * 0.10)   # ~640
GOLD_TARGET = int(TOTAL_TILES * 0.05)   # ~320

# Cluster size ranges
FOREST_CLUSTER_RANGE = (5, 12)
ROCK_CLUSTER_RANGE = (3, 8)
GOLD_CLUSTER_RANGE = (3, 5)

# Resource targets (percentage of total tiles)
ANIMAL_TARGET = int(6400 * 0.025)  # ~160 tiles (2.5%)
ANIMAL_CLUSTER_RANGE = (2, 4)       # small clusters

# Spawn exclusion zones (5×5 clear area)
SPAWN_A = (15, 15)     # Northwest corner
SPAWN_B = (64, 64)     # Southeast corner
SPAWN_SIZE = 5

# Resource amounts per tile type
RESOURCE_AMOUNTS = {
    TileType.FOREST: 10.0,
    TileType.ROCK: 8.0,
    TileType.GOLD: 6.0,
    TileType.ANIMAL: 5.0,
    TileType.EMPTY: 0.0,
    TileType.BUILDING: 0.0,
}

# Landmark naming
FOREST_NOUNS = ['Pines', 'Forest', 'Grove', 'Woodland', 'Copse', 'Thicket']
ROCK_NOUNS = ['Ridge', 'Outcrop', 'Quarry', 'Crags', 'Stonefield']
GOLD_NOUNS = ['Vein', 'Deposit', 'Cache', 'Strike', 'Lode']

ANIMAL_NOUNS = ['Herd', 'Pack', 'Grazing Ground', 'Deer Run', 'Game Trail', 'Hunting Ground']

RESOURCE_NOUNS = {
    'forest': FOREST_NOUNS,
    'rock': ROCK_NOUNS,
    'gold': GOLD_NOUNS,
    'animal': ANIMAL_NOUNS,
}


def _in_spawn_zone(x: int, y: int) -> bool:
    '''Check if a tile is within either spawn exclusion zone (5x5 clear area).'''
    # Civ A spawn: x in [15,19], y in [15,19]
    if abs(x - SPAWN_A[0]) < SPAWN_SIZE and abs(y - SPAWN_A[1]) < SPAWN_SIZE:
        return True
    # Civ B spawn: x in [64,68], y in [64,68]
    if abs(x - SPAWN_B[0]) < SPAWN_SIZE and abs(y - SPAWN_B[1]) < SPAWN_SIZE:
        return True
    return False


def _get_neighbors(x: int, y: int) -> List[Tuple[int, int]]:
    """Get valid 4-connected neighbors of a tile."""
    neighbors = []
    for dx, dy in [(-1, 0), (1, 0), (0, -1), (0, 1)]:
        nx, ny = x + dx, y + dy
        if 0 <= nx < WORLD_SIZE and 0 <= ny < WORLD_SIZE:
            neighbors.append((nx, ny))
    return neighbors


def _place_central_clusters(tiles):
    """Place guaranteed high-value resource clusters in map center (zones B2-C3).
    These are contested objectives that draw civs toward each other."""
    import math
    center = 40  # WORLD_SIZE // 2
    # 3 guaranteed gold clusters in center
    gold_seeds = [(center, center-5), (center+5, center+5), (center-5, center+5)]
    for sx, sy in gold_seeds:
        for dx, dy in [(0,0), (1,0), (0,1), (1,1), (-1,0), (0,-1)]:
            tx, ty = sx+dx, sy+dy
            if 0 <= tx < 80 and 0 <= ty < 80:
                t = tiles[(tx, ty)]
                if t.type.value == 'empty' and t.resource_amount == 0:
                    t.type = TileType.GOLD
                    t.resource_amount = 6.0
    # 1 large forest cluster in center (contested wood + hunting ground)
    for sx, sy in [(center, center)]:
        for dx in range(-4, 5):
            for dy in range(-4, 5):
                if abs(dx) + abs(dy) <= 5:
                    tx, ty = sx+dx, sy+dy
                    if 0 <= tx < 80 and 0 <= ty < 80:
                        t = tiles[(tx, ty)]
                        if t.type.value == 'empty' and t.resource_amount == 0:
                            t.type = TileType.FOREST
                            t.resource_amount = 10.0


def _place_clusters(
    tiles: Dict[Tuple[int, int], Tile],
    tile_type: TileType,
    target_count: int,
    cluster_range: Tuple[int, int],
) -> int:
    """Place resource clusters on the grid. Returns number of tiles placed."""
    placed = 0
    attempts = 0
    max_attempts = target_count * 10  # generous limit

    while placed < target_count and attempts < max_attempts:
        attempts += 1
        cluster_size = random.randint(*cluster_range)

        # Pick a random seed point (not in spawn zones)
        seed_x = random.randint(0, WORLD_SIZE - 1)
        seed_y = random.randint(0, WORLD_SIZE - 1)

        if _in_spawn_zone(seed_x, seed_y):
            continue

        if tiles[(seed_x, seed_y)].type != TileType.EMPTY:
            continue

        # Grow cluster from seed using BFS-like expansion
        frontier = [(seed_x, seed_y)]
        cluster_tiles = []

        while frontier and len(cluster_tiles) < cluster_size:
            # Pick a random frontier tile to expand from
            idx = random.randint(0, len(frontier) - 1)
            cx, cy = frontier.pop(idx)

            if (cx, cy) in [(t[0], t[1]) for t in cluster_tiles]:
                continue
            if _in_spawn_zone(cx, cy):
                continue
            if tiles[(cx, cy)].type != TileType.EMPTY:
                continue

            cluster_tiles.append((cx, cy))

            # Add neighbors to frontier
            for nx, ny in _get_neighbors(cx, cy):
                if (nx, ny) not in [(t[0], t[1]) for t in cluster_tiles]:
                    if tiles[(nx, ny)].type == TileType.EMPTY and not _in_spawn_zone(nx, ny):
                        frontier.append((nx, ny))

        # Place the cluster
        for (tx, ty) in cluster_tiles:
            tiles[(tx, ty)] = Tile(
                type=tile_type,
                resource_amount=RESOURCE_AMOUNTS[tile_type],
                regrow_timer=None,
            )
        placed += len(cluster_tiles)

    return placed


def _find_connected_clusters(
    tiles: Dict[Tuple[int, int], Tile],
    tile_type: TileType,
) -> List[List[Tuple[int, int]]]:
    """Find all connected components of a given tile type using BFS."""
    visited: Set[Tuple[int, int]] = set()
    clusters = []

    for (x, y), tile in tiles.items():
        if tile.type != tile_type or (x, y) in visited:
            continue

        # BFS to find connected component
        cluster = []
        queue = [(x, y)]
        visited.add((x, y))

        while queue:
            cx, cy = queue.pop(0)
            cluster.append((cx, cy))

            for nx, ny in _get_neighbors(cx, cy):
                if (nx, ny) not in visited and tiles[(nx, ny)].type == tile_type:
                    visited.add((nx, ny))
                    queue.append((nx, ny))

        clusters.append(cluster)

    return clusters


def _get_direction_from_center(cx: float, cy: float) -> str:
    """Get a directional name based on position relative to map center (40, 40)."""
    center_x, center_y = 40, 40
    dx = cx - center_x
    dy = cy - center_y

    abs_dx = abs(dx)
    abs_dy = abs(dy)

    # If very close to center
    if abs_dx < 10 and abs_dy < 10:
        return 'Central'

    # Determine N/S component
    vert = ''
    if dy < -5:
        vert = 'North'
    elif dy > 5:
        vert = 'South'

    # Determine E/W component
    horiz = ''
    if dx < -5:
        horiz = 'west'
    elif dx > 5:
        horiz = 'east'

    # Combine properly
    if vert and horiz:
        return f"{vert}{horiz}ern"  # "Northeastern", "Southwestern", etc.
    elif vert:
        return f"{vert}ern"  # "Northern", "Southern"
    elif horiz:
        # Capitalize for standalone
        return f"{horiz[0].upper() + horiz[1:]}ern"  # "Eastern", "Western"
    else:
        return 'Central'


def _name_landmarks(
    tiles: Dict[Tuple[int, int], Tile],
    resource_type: str,
    clusters: List[List[Tuple[int, int]]],
) -> List[dict]:
    """Generate named landmarks from clusters. Returns list of landmark dicts."""
    landmarks = []

    # Filter out small clusters (< 3 tiles)
    significant_clusters = [c for c in clusters if len(c) >= 3]

    # Group by direction to handle suffix letters for duplicates
    direction_counts: Dict[str, int] = {}

    for cluster in significant_clusters:
        # Compute cluster center
        cx = sum(t[0] for t in cluster) / len(cluster)
        cy = sum(t[1] for t in cluster) / len(cluster)

        direction = _get_direction_from_center(cx, cy)
        nouns = RESOURCE_NOUNS[resource_type]

        # Track how many clusters we've seen in this direction for this type
        key = f"{direction}_{resource_type}"
        if key not in direction_counts:
            direction_counts[key] = 0
        suffix_idx = direction_counts[key]
        direction_counts[key] += 1

        # Pick a noun (cycle through nouns based on index)
        noun = nouns[suffix_idx % len(nouns)]

        # Add letter suffix for duplicates in same direction
        if suffix_idx > 0:
            letter = chr(ord('A') + suffix_idx)
            name = f"{direction} {noun} {letter}"
        else:
            name = f"{direction} {noun}"

        center_tile = (int(round(cx)), int(round(cy)))

        # Mark tiles with landmark name
        for (tx, ty) in cluster:
            tiles[(tx, ty)].landmark = name

        landmarks.append({
            'name': name,
            'tiles': list(cluster),
            'type': resource_type,
            'center': center_tile,
        })

    return landmarks


def _initialize_zones() -> Dict[str, Zone]:
    """Create the 4×4 zone grid (16 zones, each 20×20 tiles)."""
    zones = {}
    columns = ['A', 'B', 'C', 'D']
    rows = [1, 2, 3, 4]

    for col in columns:
        for row in rows:
            zone_name = f"{col}{row}"
            zones[zone_name] = Zone(col=col, row=row, control='unclaimed')

    return zones


def generate_world(seed: int = None) -> WorldState:
    """Generate a complete world state.

    Creates the 80×80 tile grid with resources, zones, and landmarks.
    Civ A and B CivState objects are NOT created here — that happens in sim_engine.new_game().
    Returns WorldState with tiles, zones, landmarks populated.
    """
    if seed is not None:
        random.seed(seed)

    # Step 1: Initialize all tiles as EMPTY
    tiles: Dict[Tuple[int, int], Tile] = {}
    for x in range(WORLD_SIZE):
        for y in range(WORLD_SIZE):
            tiles[(x, y)] = Tile(
                type=TileType.EMPTY,
                resource_amount=0.0,
                regrow_timer=None,
            )

    # Step 2: Place forest clusters (~20% of tiles)
    _place_clusters(tiles, TileType.FOREST, FOREST_TARGET, FOREST_CLUSTER_RANGE)

    # Step 3: Place rock clusters (~10% of tiles)
    _place_clusters(tiles, TileType.ROCK, ROCK_TARGET, ROCK_CLUSTER_RANGE)

    # Step 4: Place gold clusters (~5% of tiles)
    _place_clusters(tiles, TileType.GOLD, GOLD_TARGET, GOLD_CLUSTER_RANGE)

    # Step 4b: Place animal/deer clusters (~2.5% of tiles)
    _place_clusters(tiles, TileType.ANIMAL, ANIMAL_TARGET, ANIMAL_CLUSTER_RANGE)

    # Step 4c: Place central contested resources (guaranteed center gold + forest)
    _place_central_clusters(tiles)

    # Step 5: Find connected clusters and create named landmarks
    landmarks = []

    for tile_type, resource_type in [
        (TileType.FOREST, 'forest'),
        (TileType.ROCK, 'rock'),
        (TileType.GOLD, 'gold'),
        (TileType.ANIMAL, 'animal'),
    ]:
        clusters = _find_connected_clusters(tiles, tile_type)
        landmarks.extend(_name_landmarks(tiles, resource_type, clusters))

    # Step 6: Initialize zones
    zones = _initialize_zones()

    # Build and return WorldState
    world = WorldState(
        day=0.0,
        tick=0,
        tiles=tiles,
        civs={},
        zones=zones,
        landmarks=landmarks,
        event_log=[],
        speed=1.0,
        paused=False,
        game_over=None,
    )

    return world
