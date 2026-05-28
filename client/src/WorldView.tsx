/**
 * WorldView - 3D map visualization component.
 * Renders the simulation world using react-three-fiber Canvas.
 * Displays terrain resources (emoji sprites), faction members (colored spheres),
 * and the ground plane for the 80x80 grid.
 */
import { useState, useMemo, useRef, useEffect, useCallback } from 'react';
import { Canvas, ThreeEvent, useThree, useFrame } from '@react-three/fiber';
import { OrbitControls, Text, Billboard } from '@react-three/drei';
import * as THREE from 'three';
import { WorldState, TileEntry, Civ, Member, BuildingInfo } from './types';

// Tile type codes
const TILE_FOREST = 1;
const TILE_ROCK = 2;
const TILE_GOLD = 3;
const TILE_BUILDING = 4;
const TILE_DEER = 5;

// Emoji map for resource tiles
const TILE_EMOJI: Record<number, string> = {
  [TILE_FOREST]: '\u{1F332}', // 🌲
  [TILE_ROCK]: '\u{1FAA8}',   // 🪨
  [TILE_GOLD]: '\u{1FA99}',   // 🪙
  [TILE_BUILDING]: '\u{1F3E0}', // 🏠
  [TILE_DEER]: '\u{1F98C}',    // 🦌
};

// Resource tile colors (for Text component)
const TILE_COLORS: Record<number, string> = {
  [TILE_FOREST]: '#22C55E',   // forest → green
  [TILE_ROCK]: '#9CA3AF',     // rock → grey
  [TILE_GOLD]: '#FBBF24',     // gold → amber
  [TILE_BUILDING]: '#FFFFFF', // building → white (rarely used at resource level)
  [TILE_DEER]: '#8B4513',     // deer → saddle brown
  0: '#FFFFFF',
};

// Building type emoji sprites
const BUILDING_SPRITES: Record<string, string> = {
  house: '\u{1F3E0}',        // 🏠
  farm: '\u{1F33E}',         // 🌾
  tree_farm: '\u{1F33E}',    // 🌾
  gardening_plot: '\u{1F331}', // 🌱
  stone_mine: '\u{26CF}',    // ⛏
  gold_mint: '\u{1F3DB}',    // 🏛
  bronze_foundry: '\u{1F525}', // 🔥
  iron_forge: '\u{1F528}',   // 🔨
  steel_mill: '\u{2699}',    // ⚙
  barracks: '\u{1F6E1}',     // 🛡
  armory: '\u{2694}',        // ⚔
  wall: '\u{25AA}',          // ▪
  castle: '\u{1F3F0}',       // 🏰
  breeding_pen: '\u{1F98C}',   // 🦌
};

// Owner-based building colors
const OWNER_COLORS: Record<string, string> = {
  'A': '#60A5FA',  // blue-400
  'B': '#F87171',  // red-400
};

// Per-civ role colors: Civ A = blue scheme, Civ B = red scheme
const CIV_ROLE_COLORS: Record<string, Record<string, string>> = {
  A: { leader: '#0066FF', general: '#00CED1', worker: '#4682B4', warrior: '#FF4444' },
  B: { leader: '#FF0000', general: '#FF6347', worker: '#FA8072', warrior: '#FF4444' },
};

// Fallback colors if civ ID not in the map
const DEFAULT_ROLE_COLORS: Record<string, string> = {
  leader: '#888888',
  general: '#AAAAAA',
  worker: '#666666',
  warrior: '#FF4444',
};

function getRoleColor(civId: string, role: string): string {
  const civColors = CIV_ROLE_COLORS[civId] || DEFAULT_ROLE_COLORS;
  return civColors[role] || DEFAULT_ROLE_COLORS[role] || '#888888';
}

interface HoverInfo {
  type: 'resource' | 'building';
  pos: [number, number, number];
  percent: number;
  label: string;
  color: string;
}

interface ResourceTileProps {
  tile: TileEntry;
  onSelect?: (tile: TileEntry) => void;
  onHover?: (info: HoverInfo | null) => void;
}

function HealthBar({ position, percent, label, color }: { position: [number, number, number]; percent: number; label: string; color: string }) {
  return (
    <Billboard position={position}>
      <group>
        {/* Background bar */}
        <mesh position={[0, 0, 0]} renderOrder={10}>
          <planeGeometry args={[0.8, 0.1]} />
          <meshBasicMaterial color="#000000" transparent opacity={0.7} depthTest={false} />
        </mesh>
        {/* Fill bar */}
        {percent > 0 && (
          <mesh position={[-(0.8 * (1 - percent)) / 2, 0, 0.01]} scale={[percent, 1, 1]} renderOrder={11}>
            <planeGeometry args={[0.8, 0.1]} />
            <meshBasicMaterial color={color} transparent opacity={0.9} depthTest={false} />
          </mesh>
        )}
        {/* Label */}
        <Text position={[0, 0.1, 0.01]} fontSize={0.08} anchorX="center" anchorY="middle" color="#ffffff" renderOrder={12}>
          {label}
        </Text>
      </group>
    </Billboard>
  );
}

function ResourceTile({ tile, onSelect, onHover }: ResourceTileProps) {
  const [x, y, typeCode] = tile;
  const emoji = TILE_EMOJI[typeCode];
  if (!emoji) return null;

  const resourceAmount = tile[3] ?? 10;
  const maxAmount = typeCode === TILE_FOREST ? 10 : typeCode === TILE_ROCK ? 8 : typeCode === TILE_GOLD ? 6 : 10;
  const percent = maxAmount > 0 ? resourceAmount / maxAmount : 0;
  const label = `${(resourceAmount).toFixed(1)}/${maxAmount}`;
  const color = TILE_COLORS[typeCode] || '#FFFFFF';

  const handlePointerOver = (e: ThreeEvent<PointerEvent>) => {
    e.stopPropagation();
    onHover?.({ type: 'resource', pos: [x + 0.5, 0.9, y + 0.5], percent, label, color });
  };
  const handlePointerOut = (e: ThreeEvent<PointerEvent>) => {
    e.stopPropagation();
    onHover?.(null);
  };
  const handleClick = (e: ThreeEvent<MouseEvent>) => {
    e.stopPropagation();
    onSelect?.(tile);
  };

  return (
    <Billboard position={[x + 0.5, 0.5, y + 0.5]}>
      <mesh onClick={handleClick} onPointerOver={handlePointerOver} onPointerOut={handlePointerOut} position={[0, 0, -0.5]}>
        <planeGeometry args={[1.2, 1.2]} />
        <meshBasicMaterial transparent opacity={0} depthTest={false} />
      </mesh>
      <Text
        fontSize={0.8}
        anchorX="center"
        anchorY="middle"
        color={color}
        renderOrder={1}
      >
        {emoji}
      </Text>
    </Billboard>
  );
}

function AnimatedMemberDot({ member, color, civId, onSelect }: {
  member: Member;
  color: string;
  civId: string;
  onSelect?: (member: Member, civId: string) => void;
}) {
  const meshRef = useRef<THREE.Mesh>(null);
  const targetPos = useRef(new THREE.Vector3(member.x, 0.3, member.y));

  // Update target when member position changes
  useEffect(() => {
    targetPos.current.set(member.x, 0.3, member.y);
  }, [member.x, member.y]);

  // Smooth lerp each frame
  useFrame((_, delta) => {
    if (!meshRef.current) return;
    // Exponential decay: framerate-independent smooth settling over ~0.3s
    const speed = 1 - Math.exp(-8 * delta);
    meshRef.current.position.lerp(targetPos.current, speed);
  });

  const handleClick = (e: ThreeEvent<MouseEvent>) => {
    e.stopPropagation();
    if (onSelect) {
      onSelect(member, civId);
    }
    console.log(`Clicked member: ${member.id}`, {
      role: member.role,
      position: [member.x, member.y],
      hp: member.hp,
      task: member.task,
    });
  };

  return (
    <mesh
      ref={meshRef}
      position={[member.x, 0.3, member.y]}
      onClick={handleClick}
    >
      <sphereGeometry args={[0.25, 16, 16]} />
      <meshStandardMaterial color={color} emissive={color} emissiveIntensity={0.3} />
    </mesh>
  );
}

interface BuildingSpriteProps {
  building: BuildingInfo;
  onSelect?: (building: BuildingInfo) => void;
  onHover?: (info: HoverInfo | null) => void;
}

function BuildingSprite({ building, onSelect, onHover }: BuildingSpriteProps) {
  const [x, y] = building.tile;
  const emoji = BUILDING_SPRITES[building.type] || building.sprite || '🏗️';
  const isConstructing = building.build_progress < 1.0;
  const [flash, setFlash] = useState(false);

  useEffect(() => {
    if (!isConstructing) { setFlash(false); return; }
    const interval = setInterval(() => setFlash(f => !f), 600);
    return () => clearInterval(interval);
  }, [isConstructing]);

  const opacity = isConstructing
    ? (flash ? 1.0 : 0.3)  // pulse between 0.3 and 1.0
    : 1.0;                    // solid when complete

  const percent = building.hp / building.max_hp;
  const label = `${building.hp.toFixed(0)}/${building.max_hp.toFixed(0)}`;
  const color = OWNER_COLORS[building.owner] || '#FFFFFF';

  const handlePointerOver = (e: ThreeEvent<PointerEvent>) => {
    e.stopPropagation();
    const progressPct = building.build_progress < 1.0 ? building.build_progress : undefined;
    const percentLabel = progressPct !== undefined ? `${(progressPct * 100).toFixed(0)}%` : label;
    onHover?.({ type: 'building', pos: [x + 0.5, 1.2, y + 0.5], percent, label: percentLabel, color });
  };
  const handlePointerOut = (e: ThreeEvent<PointerEvent>) => {
    e.stopPropagation();
    onHover?.(null);
  };
  const handleClick = (e: ThreeEvent<MouseEvent>) => {
    e.stopPropagation();
    onSelect?.(building);
  };

  return (
    <Billboard position={[x + 0.5, 0.8, y + 0.5]}>
      <mesh onClick={handleClick} onPointerOver={handlePointerOver} onPointerOut={handlePointerOut} position={[0, 0, -0.5]}>
        <planeGeometry args={[1.2, 1.2]} />
        <meshBasicMaterial transparent opacity={0} depthTest={false} />
      </mesh>
      <Text
        fontSize={0.9}
        anchorX="center"
        anchorY="middle"
        fillOpacity={opacity}
        color={color}
        renderOrder={2}
      >
        {emoji}
      </Text>
    </Billboard>
  );
}

/**
 * CameraController - manages OrbitControls target based on external pan requests.
 * Reports camera target changes back via onCameraChange.
 */
interface CameraControllerProps {
  viewportCenter: { x: number; y: number };
  onCameraChange?: (center: { x: number; y: number }) => void;
}

function CameraController({ viewportCenter, onCameraChange }: CameraControllerProps) {
  const controlsRef = useRef<any>(null);
  const isInternalUpdate = useRef(false);
  const { camera } = useThree();
  const prevExternal = useRef({ x: 40, y: 40 });

  // Move camera when viewportCenter changes from outside (e.g. minimap click)
  // Use lerp for smooth transition; skip tiny changes (< 1 tile)
  useEffect(() => {
    if (!controlsRef.current) return;
    if (isInternalUpdate.current) {
      isInternalUpdate.current = false;
      return;
    }
    const dx = Math.abs(viewportCenter.x - prevExternal.current.x);
    const dy = Math.abs(viewportCenter.y - prevExternal.current.y);
    if (dx < 1 && dy < 1) return;
    prevExternal.current = { x: viewportCenter.x, y: viewportCenter.y };

    // External pan: preserve camera offset relative to old target
    const controls = controlsRef.current;
    const oldTarget = controls.target.clone();
    const offset = camera.position.clone().sub(oldTarget);
    const newTarget = new THREE.Vector3(viewportCenter.x, 0, viewportCenter.y);
    controls.target.copy(newTarget);
    camera.position.copy(newTarget).add(offset);
    controls.update();
  }, [viewportCenter, camera]);

  // Report camera target changes back to parent
  const handleChange = useCallback(() => {
    if (!controlsRef.current) return;
    isInternalUpdate.current = true;
    const target = controlsRef.current.target;
    onCameraChange?.({ x: Math.round(target.x), y: Math.round(target.z) });
  }, [onCameraChange]);

  return (
    <OrbitControls
      ref={controlsRef}
      makeDefault
      enableDamping={true}
      dampingFactor={0.08}
      zoomSpeed={2.0}
      rotateSpeed={0.5}
      target={[viewportCenter.x, 0, viewportCenter.y]}
      maxPolarAngle={Math.PI / 2.2}
      minDistance={5}
      maxDistance={80}
      onChange={handleChange}
    />
  );
}

/**
 * WorldContent - renders all world entities inside the Canvas.
 */
interface WorldContentProps {
  state: WorldState;
  viewportCenter: { x: number; y: number };
  onCameraChange?: (center: { x: number; y: number }) => void;
  onSelectMember?: (member: Member, civId: string) => void;
  onSelectBuilding?: (building: BuildingInfo) => void;
  onSelectResource?: (tile: TileEntry) => void;
  onHover?: (info: HoverInfo | null) => void;
}

function WorldContent({ state, viewportCenter, onCameraChange, onSelectMember, onSelectBuilding, onSelectResource, onHover }: WorldContentProps) {
  // Memoize resource tiles — filter out buildings (type_code=4) and empty tiles
  const resourceTiles = useMemo(() => {
    if (!state.tile_data) return [];
    return state.tile_data.filter((t: TileEntry) => t[2] > 0 && t[2] !== 4);
  }, [state.tile_data]);

  // Gather all civ members
  const civEntries = useMemo(() => {
    return Object.entries(state.civs || {});
  }, [state.civs]);

  // Gather all buildings — deduplicate by ID
  const allBuildings = useMemo(() => {
    const seen = new Set<string>();
    const buildings: BuildingInfo[] = [];
    for (const civ of Object.values(state.civs || {})) {
      if (civ.buildings) {
        for (const b of civ.buildings) {
          if (!seen.has(b.id)) {
            seen.add(b.id);
            buildings.push(b);
          }
        }
      }
    }
    return buildings;
  }, [state.civs]);

  return (
    <>
      {/* Ground plane - 80x80 centered at (40, 0, 40) */}
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[40, 0, 40]} receiveShadow>
        <planeGeometry args={[80, 80]} />
        <meshStandardMaterial color="#1a2e1a" />
      </mesh>

      {/* Grid lines for visual reference */}
      <gridHelper args={[80, 80, '#2a3a2a', '#1a2a1a']} position={[40, 0.01, 40]} />

      {/* Ambient + directional lighting */}
      <ambientLight intensity={0.6} />
      <directionalLight position={[60, 40, 20]} intensity={0.8} />

      {/* Resource tiles (emoji sprites) */}
      {resourceTiles.map((tile: TileEntry, i: number) => (
        <ResourceTile key={`tile-${tile[0]}-${tile[1]}-${i}`} tile={tile} onSelect={onSelectResource} onHover={onHover} />
      ))}

      {/* Civ members (colored spheres) */}
      {civEntries.map(([civId, civ]: [string, Civ]) => {
        const members = Object.values(civ.members || {});
        return members.map((member: Member) => {
          const baseColor = getRoleColor(civId, member.role);
          return (
            <AnimatedMemberDot
              key={`${civId}-${member.id}`}
              member={member}
              color={baseColor}
              civId={civId}
              onSelect={onSelectMember}
            />
          );
        });
      })}

      {/* Buildings (emoji sprites at tile positions) */}
      {allBuildings.map((building: BuildingInfo) => (
        <BuildingSprite
          key={`bld-${building.id}`}
          building={building}
          onSelect={onSelectBuilding}
          onHover={onHover}
        />
      ))}

      {/* Camera controls - managed by CameraController for minimap integration */}
      <CameraController
        viewportCenter={viewportCenter}
        onCameraChange={onCameraChange}
      />
    </>
  );
}

interface MemberTooltip {
  member: Member;
  civId: string;
}

interface WorldViewProps {
  state: WorldState | null;
  viewportCenter: { x: number; y: number };
  onCameraChange: (center: { x: number; y: number }) => void;
}

function WorldView({ state, viewportCenter, onCameraChange }: WorldViewProps) {
  const [selectedMember, setSelectedMember] = useState<MemberTooltip | null>(null);
  const [selectedBuilding, setSelectedBuilding] = useState<BuildingInfo | null>(null);
  const [selectedResource, setSelectedResource] = useState<TileEntry | null>(null);
  const [hoverInfo, setHoverInfo] = useState<HoverInfo | null>(null);

  const handleSelectMember = useCallback((member: Member, civId: string) => {
    setSelectedMember({ member, civId });
  }, []);

  const handleSelectBuilding = useCallback((building: BuildingInfo) => {
    setSelectedBuilding(building);
  }, []);

  const handleSelectResource = useCallback((tile: TileEntry) => {
    setSelectedResource(tile);
  }, []);

  const handleHover = useCallback((info: HoverInfo | null) => {
    setHoverInfo(info);
  }, []);

  // Dismiss all tooltips on canvas click
  const dismissAll = useCallback(() => {
    setSelectedMember(null);
    setSelectedBuilding(null);
    setSelectedResource(null);
  }, []);

  // Auto-dismiss member tooltip after 5 seconds
  useEffect(() => {
    if (!selectedMember) return;
    const timer = setTimeout(() => setSelectedMember(null), 5000);
    return () => clearTimeout(timer);
  }, [selectedMember]);

  return (
    <div className="w-full h-full relative">
      <Canvas
        camera={{ position: [60, 40, 60], fov: 50, near: 0.1, far: 200 }}
        style={{ background: '#0a0f0a' }}
        onClick={dismissAll}
      >
        {state ? (
          <WorldContent
            state={state}
            viewportCenter={viewportCenter}
            onCameraChange={onCameraChange}
            onSelectMember={handleSelectMember}
            onSelectBuilding={handleSelectBuilding}
            onSelectResource={handleSelectResource}
            onHover={handleHover}
          />
        ) : (
          <>
            <ambientLight intensity={0.4} />
            <gridHelper args={[80, 80, '#222222', '#111111']} position={[40, 0, 40]} />
            <mesh rotation={[-Math.PI / 2, 0, 0]} position={[40, 0, 40]}>
              <planeGeometry args={[80, 80]} />
              <meshStandardMaterial color="#111111" />
            </mesh>
            <CameraController
              viewportCenter={viewportCenter}
              onCameraChange={onCameraChange}
            />
          </>
        )}

        {/* Health bar on hover — rendered inside Canvas so it exists in 3D space */}
        {hoverInfo && (
          <HealthBar position={hoverInfo.pos} percent={hoverInfo.percent} label={hoverInfo.label} color={hoverInfo.color} />
        )}
      </Canvas>

      {/* Building tooltip overlay */}
      {selectedBuilding && (
        <div
          className="absolute top-4 left-4 bg-gray-800/90 border border-gray-600 rounded p-3 text-sm z-30 max-w-xs"
          onClick={(e) => e.stopPropagation()}
        >
          <div className="flex justify-between">
            <span className="font-bold text-white">{selectedBuilding.id}</span>
          </div>
          <div className="text-gray-300 mt-1 space-y-0.5">
            <div>HP: {selectedBuilding.hp.toFixed(0)}/{selectedBuilding.max_hp.toFixed(0)}</div>
            <div>Progress: {(selectedBuilding.build_progress * 100).toFixed(0)}%</div>
            <div>Civ: {selectedBuilding.owner}</div>
            {selectedBuilding.craft_item && <div>Crafting: {selectedBuilding.craft_item}</div>}
            {selectedBuilding.occupants && <div>Occupants: {selectedBuilding.occupants.length}/2</div>}
          </div>
          <button
            onClick={() => setSelectedBuilding(null)}
            className="text-xs text-gray-500 mt-1 hover:text-gray-300"
          >
            [dismiss]
          </button>
        </div>
      )}

      {/* Resource tooltip overlay */}
      {selectedResource && (
        <div
          className="absolute top-4 left-4 bg-gray-800/90 border border-gray-600 rounded p-3 text-sm z-30 max-w-xs"
          onClick={(e) => e.stopPropagation()}
        >
          <div className="font-bold text-white">
            {selectedResource[2] === 1 ? '🌲 Forest' : selectedResource[2] === 2 ? '🪨 Rock' : selectedResource[2] === 3 ? '🪙 Gold' : 'Tile'}
          </div>
          <div className="text-gray-300 mt-1 space-y-0.5">
            <div>Position: ({selectedResource[0]}, {selectedResource[1]})</div>
            <div>Resource: {selectedResource[3]?.toFixed(1) ?? '?'} remaining</div>
            {selectedResource[4] && <div>Landmark: {selectedResource[4]}</div>}
          </div>
          <button
            onClick={() => setSelectedResource(null)}
            className="text-xs text-gray-500 mt-1 hover:text-gray-300"
          >
            [dismiss]
          </button>
        </div>
      )}

      {/* Unit tooltip overlay */}
      {selectedMember && (
        <div
          className="absolute top-4 left-4 bg-gray-800/90 border border-gray-600 rounded p-3 text-sm z-30 max-w-xs"
          onClick={(e) => e.stopPropagation()}
        >
          <div className="flex justify-between items-center">
            <span className="font-bold text-white">{selectedMember.member.id}</span>
            <span className="text-xs text-gray-400 ml-2">{selectedMember.member.role}</span>
          </div>
          <div className="text-gray-300 mt-1 space-y-0.5">
            <div>HP: {selectedMember.member.hp}/10</div>
            <div>Task: {selectedMember.member.task || 'idle'}</div>
            <div>Position: ({selectedMember.member.x}, {selectedMember.member.y})</div>
            <div>Civ: {selectedMember.civId}</div>
            {(selectedMember.member as Member & { equipment?: string }).equipment && (
              <div>Weapon: {(selectedMember.member as Member & { equipment?: string }).equipment}</div>
            )}
            {(selectedMember.member as Member & { armor?: string }).armor && (
              <div>Armor: {(selectedMember.member as Member & { armor?: string }).armor}</div>
            )}
            {(selectedMember.member as Member & { shield?: string }).shield && (
              <div>Shield: {(selectedMember.member as Member & { shield?: string }).shield}</div>
            )}
          </div>
          <button
            onClick={() => setSelectedMember(null)}
            className="text-xs text-gray-500 mt-1 hover:text-gray-300"
          >
            [click to dismiss]
          </button>
        </div>
      )}
    </div>
  );
}

export default WorldView;
