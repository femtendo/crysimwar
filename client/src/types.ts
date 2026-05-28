export interface Vault {
  wood: number;
  stone: number;
  gold: number;
  food: number;
  bronze: number;
  iron: number;
  steel: number;
}

export interface Member {
  id: string;
  role: string;
  x: number;
  y: number;
  hp: number;
  task: string;
  task_progress?: number;
  task_target?: {
    task?: string;
    building_type?: string;
    tile?: [number, number];
    type?: string;
    building_id?: string;
  } | null;
  general_id?: string;
}

export interface CivProfile {
  name: string;
  civ_name: string;
  color: string;
  opening_statement: string;
}

export interface BuildingInfo {
  id: string;
  type: string;
  tile: [number, number];
  hp: number;
  max_hp: number;
  build_progress: number;
  owner: string;
  sprite: string; // emoji
  // Armory specific
  craft_item?: string | null;
  craft_queue?: string[];
  // House specific
  occupants?: string[];
}

export interface Civ {
  id: string;
  color: string;
  profile: CivProfile;
  vault: Vault;
  food_days: number;
  food_delta?: number;
  food_production?: number;
  food_consumption?: number;
  food_net?: number;
  members: Record<string, Member>;
  population: number;
  army_count: number;
  buildings?: BuildingInfo[];
  equipment_stockpile?: Record<string, number>;
  wood_production?: number;
  stone_production?: number;
  gold_production?: number;
  wood_net?: number;
  stone_net?: number;
  gold_net?: number;
  housed_workers?: number;
  unhoused_workers?: number;
  population_capacity?: number;
  strategic_goals?: Array<{day: number; goal: string; target_day?: number | null}>;
}

export interface GameEvent {
  tick: number;
  day: number;
  type: string;
  civ: string;
  message: string;
}

export interface LLMCall {
  day: number;
  civ_id: string;
  agent: 'leader' | 'general';
  agent_id: string;
  reasoning: string;
  directives?: Array<{general_id: string; priority: string; instruction: string}>;
  orders_count?: number;
  rejected_count?: number;
  policies?: {civilian?: Record<string, string>; population?: string};
}

export interface Landmark {
  name: string;
  type: string;
  center: [number, number];
}

// tile_data entries: [x, y, type_code, resource_amt, landmark_or_null]
export type TileEntry = [number, number, number, number, string | null];

export interface WorldState {
  tick: number;
  day: number;
  paused: boolean;
  game_over: string | null;
  tile_data: TileEntry[];
  civs: Record<string, Civ>;
  zones: Record<string, { control: string }>;
  landmarks: Landmark[];
  events: GameEvent[];
  llm_calls?: LLMCall[];
}

export interface ProfileInfo {
  filename: string;
  name: string;
  civ_name: string;
  color: string;
}
