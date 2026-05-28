/**
 * WorkerPanel - Vertical side panel showing a civ's strategic goals and worker status.
 * Fixed overlay panel with collapsible tab, progress bars, and auto-scroll.
 */
import { useState, useEffect, useRef } from 'react';
import { Civ } from './types';

interface WorkerPanelProps {
  civ: Civ;
  side: 'left' | 'right';
  color: 'blue' | 'red';
}

const accentBorderMap: Record<string, string> = {
  blue: 'border-l-blue-500',
  red: 'border-l-red-500',
};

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
  armory: '\u{2692}',        // ⚒
  wall: '\u{25AA}',          // ▪
  castle: '\u{1F3F0}',       // 🏰
  breeding_pen: '\u{1F986}', // 🦆 (placeholder)
};

const resourceEmoji: Record<string, string> = {
  forest: '\u{1F332}',
  rock: '\u{1FAA8}',
  gold: '\u{1FA99}',
  animal: '\u{1F986}',
};

function getTaskEmoji(task: string): string {
  if (task.startsWith('HARVEST')) return '\u{26CF}\u{FE0F}';
  if (task.startsWith('BUILD')) return '\u{1F3D7}\u{FE0F}';
  if (task.startsWith('MOVING')) return '\u{1F6D2}';
  if (task === 'IDLE') return '\u{1F634}';
  return '\u{2753}';
}

function getResourceEmoji(type?: string | null): string {
  if (!type) return '';
  return resourceEmoji[type.toLowerCase()] || '';
}

function getRoleIcon(role: string): string {
  if (role === 'leader') return '\u{1F451}';
  if (role === 'general') return '\u{1F396}\u{FE0F}';
  return '\u{1F477}';
}

function getBuildProgress(civ: Civ, buildingType?: string): number | null {
  if (!civ.buildings || !buildingType) return null;
  const building = civ.buildings.find(
    (b) => b.type === buildingType && b.build_progress < 1
  );
  return building ? building.build_progress : null;
}

function getBuildingSprite(buildingType?: string): string {
  if (!buildingType) return '';
  return BUILDING_SPRITES[buildingType] || '\u{1F3D7}\u{FE0F}'; // fallback 🏗
}

function WorkerPanel({ civ, side, color }: WorkerPanelProps) {
  const [collapsed, setCollapsed] = useState(false);
  const listRef = useRef<HTMLDivElement>(null);
  const members = Object.values(civ.members || {});

  // Auto-scroll to bottom when members change
  useEffect(() => {
    if (listRef.current) {
      listRef.current.scrollTop = listRef.current.scrollHeight;
    }
  }, [members.length]);

  const sideClass = side === 'left' ? 'left-0' : 'right-0';
  const borderAccent = accentBorderMap[color] || 'border-l-gray-500';
  const headerAccent = color === 'blue' ? 'text-blue-400' : 'text-red-400';

  if (collapsed) {
    return (
      <div
        className={`fixed z-30 top-14 ${sideClass} flex items-center cursor-pointer`}
        onClick={() => setCollapsed(false)}
        title={`Show ${civ.profile?.civ_name || civ.id} panel`}
      >
        <div
          className={`w-8 bg-gray-900/90 backdrop-blur border border-gray-700 ${borderAccent} rounded-r-lg py-4 flex flex-col items-center pointer-events-auto hover:bg-gray-800/90 transition-colors`}
        >
          <span
            className="text-gray-400 text-xs font-medium"
            style={{ writingMode: 'vertical-rl', textOrientation: 'mixed' }}
          >
            {civ.profile?.civ_name || civ.id}
          </span>
        </div>
      </div>
    );
  }

  return (
    <div
      className={`fixed z-30 top-14 ${sideClass} w-72 pointer-events-auto`}
      style={{ maxHeight: 'calc(100vh - 14rem)' }}
    >
      <div
        className={`h-full bg-gray-900/90 backdrop-blur border border-gray-700 ${borderAccent} rounded-lg flex flex-col overflow-hidden shadow-lg`}
      >
        {/* Header */}
        <div
          className={`flex items-center justify-between px-3 py-2 border-b border-gray-700/60 ${headerAccent}`}
        >
          <div className="flex-1 min-w-0">
            <div className="font-bold text-sm text-gray-200 truncate">
              {civ.profile?.civ_name || civ.id}
            </div>
            <div className="text-xs text-gray-400 truncate">
              {civ.profile?.name || ''}
            </div>
          </div>
          <button
            onClick={() => setCollapsed(true)}
            className="text-gray-500 hover:text-gray-300 text-xs px-1 py-0.5 rounded transition-colors flex-shrink-0"
            title="Collapse panel"
          >
            [-]
          </button>
        </div>

        {/* Strategic Goals */}
        {civ.strategic_goals && civ.strategic_goals.length > 0 && (
          <div className="px-3 py-1.5 border-b border-gray-700/40">
            <div className="text-xs font-semibold text-gray-400 mb-1">
              Strategic Goals
            </div>
            <ul className="space-y-0.5">
              {civ.strategic_goals.map((sg, i) => (
                <li key={i} className="text-xs italic text-gray-500 leading-tight">
                  Day {sg.day}: {sg.goal}
                  {sg.target_day != null && (
                    <span className="text-gray-600"> (target: day {sg.target_day})</span>
                  )}
                </li>
              ))}
            </ul>
          </div>
        )}

        {/* Worker List */}
        <div className="flex-1 overflow-y-auto px-3 py-2 space-y-1" ref={listRef}>
          {members.length === 0 && (
            <div className="text-xs text-gray-500 text-center py-4">No workers</div>
          )}
          {members.map((m) => (
            <WorkerRow key={m.id} member={m} civ={civ} />
          ))}
        </div>
      </div>
    </div>
  );
}

function WorkerRow({
  member,
  civ,
}: {
  member: { id: string; role: string; task: string; task_progress?: number; task_target?: { task?: string; building_type?: string; tile?: [number, number]; type?: string; building_id?: string } | null };
  civ: Civ;
}) {
  const task = member.task || 'IDLE';
  const isIdle = task === 'IDLE' || !task;
  const isMoving = task.startsWith('MOVING');
  const isHarvest = task.startsWith('HARVEST');
  const isBuild = task.startsWith('BUILD');

  // Progress bar logic
  let progressPercent: number | null = null;
  let progressLabel = '';

  if (isHarvest && member.task_progress != null) {
    progressPercent = Math.min((member.task_progress / 12) * 100, 100);
    progressLabel = `${member.task_progress}/12`;
  } else if (isBuild && member.task_target?.building_type) {
    const bp = getBuildProgress(civ, member.task_target.building_type);
    if (bp != null) {
      progressPercent = Math.min(bp * 100, 100);
      progressLabel = `${Math.round(bp * 100)}%`;
    }
  }

  // Resource emoji for harvest
  let resourceType = member.task_target?.type || null;
  if (!resourceType && member.task_target?.tile) {
    // Try to infer from the tile data — for now just show generic
  }
  const resourceEmojiStr = getResourceEmoji(resourceType);

  return (
    <div className="bg-gray-800/60 rounded px-2 py-1.5 border border-gray-700/30 text-xs">
      {/* Worker header */}
      <div className="flex items-center gap-1.5 mb-0.5">
        <span className="text-xs" title={member.role}>
          {getRoleIcon(member.role)}
        </span>
        <span className="text-gray-300 font-mono text-[10px] truncate flex-1" title={member.id}>
          {member.id.length > 12 ? member.id.slice(0, 12) + '\u2026' : member.id}
        </span>
        <span className="text-gray-400 ml-auto">
          {getTaskEmoji(task)}
        </span>
      </div>

      {/* Task description */}
      <div className="text-gray-400 text-[10px] leading-tight">
        {isIdle && <span className="text-gray-500">IDLE</span>}
        {isMoving && member.task_target?.tile && (
          <span>
            MOVING to ({member.task_target.tile[0]}, {member.task_target.tile[1]})
            {member.task_target.task === 'BUILD' && member.task_target.building_type && (
              <span className="text-gray-500">
                {' → '}BUILD {member.task_target.building_type.replace(/_/g, ' ')}
              </span>
            )}
            {member.task_target.type && member.task_target.task !== 'BUILD' && (
              <span className="text-gray-500">
                {' → '}HARVEST {member.task_target.type}
              </span>
            )}
            {!member.task_target.task && !member.task_target.type && member.task_target.building_id && (
              <span className="text-gray-500">
                {' → '}ARMORY_WORK
              </span>
            )}
          </span>
        )}
        {isMoving && !member.task_target?.tile && <span>MOVING</span>}
        {isHarvest && (
          <span>
            {resourceEmojiStr} HARVEST
            {resourceType ? ` ${resourceType}` : ''}
          </span>
        )}
        {isBuild && member.task_target?.building_type && (
          <span>
            {getBuildingSprite(member.task_target?.building_type)}{' '}
            BUILD {member.task_target.building_type.replace(/_/g, ' ')}
          </span>
        )}
        {isBuild && !member.task_target?.building_type && <span>BUILD</span>}
        {!isIdle && !isMoving && !isHarvest && !isBuild && (
          <span>{task}</span>
        )}
      </div>

      {/* Progress bar */}
      {progressPercent != null && (
        <div className="mt-1">
          <div className="flex items-center gap-1.5">
            <div className="flex-1 h-1.5 bg-gray-700 rounded overflow-hidden">
              <div
                className="h-full bg-blue-500 rounded transition-all duration-300"
                style={{ width: `${progressPercent}%` }}
              />
            </div>
            <span className="text-[10px] text-gray-500 w-8 text-right flex-shrink-0">
              {progressLabel}
            </span>
          </div>
        </div>
      )}
    </div>
  );
}

export default WorkerPanel;