/**
 * StatBar - Displays civilization statistics at the top of the screen.
 * Shows civ name, population, food days, army count, and current day.
 */
import { useState, useRef, useEffect } from 'react';
import { WorldState, Civ } from './types';

interface StatBarProps {
  state: WorldState | null;
}

function CivStat({ civ }: { civ: Civ }) {
  const [showMaterials, setShowMaterials] = useState(false);
  const materialsRef = useRef<HTMLSpanElement>(null);
  const civColor = civ.color || civ.profile?.color || 'blue';
  const colorMap: Record<string, string> = {
    blue: '\u{1F535}',
    red: '\u{1F534}',
    green: '\u{1F7E2}',
    yellow: '\u{1F7E1}',
  };
  // CSS border colors for the left accent bar
  const borderColorMap: Record<string, string> = {
    blue: 'border-l-blue-500',
    red: 'border-l-red-500',
    green: 'border-l-green-500',
    yellow: 'border-l-yellow-500',
  };
  const dot = colorMap[civColor] || '\u{1F535}';
  const borderAccent = borderColorMap[civColor] || 'border-l-gray-500';

  // Equipment summary
  const equipEntries = Object.entries(civ.equipment_stockpile || {});
  const equipSummary = equipEntries.length > 0
    ? equipEntries.map(([item, count]) => `${count} ${item.replace(/_/g, ' ')}`).join(', ')
    : 'none';

  // Housing info
  const housed = civ.housed_workers ?? 0;
  const popCap = civ.population_capacity ?? 0;
  const unhoused = civ.unhoused_workers ?? 0;

  // Count generals
  const members = Object.values(civ.members || {});
  const generalCount = members.filter(m => m.role === 'general').length;

  // Close materials dropdown on outside click
  useEffect(() => {
    const handleClick = (e: MouseEvent) => {
      if (materialsRef.current && !materialsRef.current.contains(e.target as Node)) {
        setShowMaterials(false);
      }
    };
    document.addEventListener('click', handleClick);
    return () => document.removeEventListener('click', handleClick);
  }, []);

  return (
    <div className={`flex items-center gap-3 px-4 py-2 bg-black/60 rounded-lg border border-gray-700/50 border-l-4 ${borderAccent}`}>
      <span className="text-lg">{dot}</span>
      <div className="flex flex-col">
        <span className="font-bold text-sm leading-tight">
          {civ.profile?.civ_name || `Civ ${civ.id}`}
        </span>
        <span className="text-xs text-gray-400 leading-tight">
          {civ.profile?.name || 'Unknown'}
        </span>
      </div>
      <div className="flex items-center gap-3 ml-4 text-sm">
        <span className="text-gray-300">
          Pop: <span className="text-white font-medium">{civ.population}</span>
        </span>
        <span className="text-gray-300">
          Food: <span className="text-white font-medium">{civ.food_days?.toFixed(1) ?? '?'}d</span>
          {civ.food_net !== undefined && (
            <span className="ml-1 text-xs">
              <span className={civ.food_net >= 0 ? 'text-green-400' : 'text-red-400'}>
                (net {civ.food_net >= 0 ? '+' : ''}{civ.food_net.toFixed(1)}/d
              </span>
              {civ.food_production !== undefined && civ.food_consumption !== undefined && (
                <span className="text-gray-500">
                  {' '}+{civ.food_production.toFixed(1)} built, -{civ.food_consumption.toFixed(1)} pop)
                </span>
              )}
            </span>
          )}
        </span>
        <span className="text-gray-300">
          Army: <span className="text-white font-medium">{civ.army_count}</span>
        </span>
        <span className="text-gray-300">
          Gen: <span className="text-white font-medium">{generalCount}</span>
        </span>
        <span className="text-gray-300">
          🏠: <span className={`font-medium ${unhoused > 0 ? 'text-red-400' : 'text-white'}`}>{housed}/{popCap}</span>
          {unhoused > 0 && <span className="text-red-400 ml-1">(+{unhoused})</span>}
        </span>
        <span className="text-gray-300">
          🪵: <span className="text-white font-medium">{civ.vault?.wood?.toFixed(1) ?? '0'}</span>
          {civ.wood_net !== undefined && civ.wood_net !== 0 && (
            <span className={`ml-1 text-xs ${civ.wood_net > 0 ? 'text-green-400' : 'text-red-400'}`}>
              ({civ.wood_net > 0 ? '+' : ''}{civ.wood_net.toFixed(1)}/d)
            </span>
          )}
        </span>
        <span className="text-gray-300">
          🪨: <span className="text-white font-medium">{civ.vault?.stone?.toFixed(1) ?? '0'}</span>
          {civ.stone_net !== undefined && civ.stone_net !== 0 && (
            <span className={`ml-1 text-xs ${civ.stone_net > 0 ? 'text-green-400' : 'text-red-400'}`}>
              ({civ.stone_net > 0 ? '+' : ''}{civ.stone_net.toFixed(1)}/d)
            </span>
          )}
        </span>
        <span className="text-gray-300">
          🪙: <span className="text-white font-medium">{civ.vault?.gold?.toFixed(1) ?? '0'}</span>
          {civ.gold_net !== undefined && civ.gold_net !== 0 && (
            <span className={`ml-1 text-xs ${civ.gold_net > 0 ? 'text-green-400' : 'text-red-400'}`}>
              ({civ.gold_net > 0 ? '+' : ''}{civ.gold_net.toFixed(1)}/d)
            </span>
          )}
        </span>
        {/* Secondary materials toggle */}
        {civ.vault && (civ.vault.bronze > 0 || civ.vault.iron > 0 || civ.vault.steel > 0) && (
          <span ref={materialsRef} className="text-gray-300 relative">
            <button
              onClick={(e) => {
                e.stopPropagation();
                setShowMaterials(!showMaterials);
              }}
              className="text-gray-500 hover:text-gray-300 text-xs cursor-pointer ml-1"
              title="Show processed materials"
            >
              +{[civ.vault.bronze > 0 ? 1 : 0, civ.vault.iron > 0 ? 1 : 0, civ.vault.steel > 0 ? 1 : 0].reduce((a, b) => a + b, 0)} mats
            </button>
            {showMaterials && (
              <div className="absolute top-full left-0 mt-1 bg-gray-800 border border-gray-600 rounded px-2 py-1 text-xs z-50 whitespace-nowrap shadow-lg">
                {civ.vault.bronze > 0 && <div>🥉 Bronze: {civ.vault.bronze.toFixed(1)}</div>}
                {civ.vault.iron > 0 && <div>🔩 Iron: {civ.vault.iron.toFixed(1)}</div>}
                {civ.vault.steel > 0 && <div>⚙️ Steel: {civ.vault.steel.toFixed(1)}</div>}
              </div>
            )}
          </span>
        )}
      </div>
      {equipEntries.length > 0 && (
        <div className="flex items-center gap-1 ml-3 text-xs text-gray-400 border-l border-gray-700 pl-3">
          <span>⚔️</span>
          <span title={equipSummary}>
            {equipEntries.map(([item, count]) => (
              <span key={item} className="text-gray-300 ml-1">{count}x {item.replace(/_/g, ' ')}</span>
            ))}
          </span>
        </div>
      )}
    </div>
  );
}

function StatBar({ state }: StatBarProps) {
  if (!state) {
    return (
      <div className="absolute top-0 left-0 right-0 z-20 flex items-center justify-center px-4 py-2 bg-black/60 border-b border-gray-800">
        <span className="text-gray-500 text-sm">No active game</span>
      </div>
    );
  }

  const civA = state.civs?.['A'];
  const civB = state.civs?.['B'];
  const otherCivs = Object.entries(state.civs || {})
    .filter(([id]) => id !== 'A' && id !== 'B')
    .map(([, civ]) => civ);

  return (
    <div className="absolute top-0 left-0 right-0 z-20 flex items-center px-4 py-2 bg-black/60 border-b border-gray-800">
      {/* Civ A (blue) on the left */}
      <div className="flex items-center gap-2">
        {civA && <CivStat civ={civA} />}
      </div>

      {/* Day counter in the middle */}
      <div className="flex-1 flex items-center justify-center">
        <div className="text-sm font-mono px-4 py-1 bg-black/40 rounded border border-gray-700/50">
          <span className="text-amber-400">Day {state.day.toFixed(1)}</span>
          <span className="text-gray-500 ml-2">Tick {state.tick}</span>
        </div>
      </div>

      {/* Civ B (red) on the right */}
      <div className="flex items-center gap-2">
        {otherCivs.map(civ => <CivStat key={civ.id} civ={civ} />)}
        {civB && <CivStat civ={civB} />}
      </div>
    </div>
  );
}

export default StatBar;
