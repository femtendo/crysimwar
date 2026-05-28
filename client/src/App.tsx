/**
 * App - Main application component.
 * Manages game state transitions: NO GAME -> GAME ACTIVE -> GAME OVER.
 * Connects to backend via WebSocket and handles new game creation.
 */
import { useState, useCallback, useEffect } from 'react';
import { ProfileInfo } from './types';
import { useWebSocket } from './useWebSocket';
import WorldView from './WorldView';
import StatBar from './StatBar';
import Controls from './Controls';
import ChatOverlay from './ChatOverlay';
import Minimap from './Minimap';
import WorkerPanel from './WorkerPanel';

type GamePhase = 'no_game' | 'starting' | 'playing' | 'game_over';

function NewGameSplash({ onNewGame }: { onNewGame: () => void }) {
  const [profiles, setProfiles] = useState<ProfileInfo[]>([]);
  const [gameInfo, setGameInfo] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [openSections, setOpenSections] = useState<Set<string>>(new Set(['overview']));

  useEffect(() => {
    Promise.all([
      fetch('/api/profiles').then(r => r.json()),
      fetch('/api/game-info').then(r => r.json())
    ]).then(([profilesData, gameInfoData]) => {
      setProfiles(profilesData);
      setGameInfo(gameInfoData);
      setLoading(false);
    }).catch(() => setLoading(false));
  }, []);

  const toggleSection = (id: string) => {
    setOpenSections(prev => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  };

  const Section = ({ id, title, children }: { id: string; title: string; children: React.ReactNode }) => (
    <div className="border border-gray-700 rounded-lg mb-2 overflow-hidden">
      <button
        onClick={() => toggleSection(id)}
        className="w-full flex items-center gap-2 px-4 py-3 bg-gray-800 hover:bg-gray-750 text-left transition-colors"
      >
        <span className={`text-gray-400 transition-transform ${openSections.has(id) ? 'rotate-90' : ''}`}>▶</span>
        <span className="font-semibold text-gray-200">{title}</span>
      </button>
      {openSections.has(id) && (
        <div className="px-4 py-3 bg-gray-900/50 border-t border-gray-700">
          {children}
        </div>
      )}
    </div>
  );

  return (
    <div className="flex flex-col items-center justify-start h-full bg-gray-900 overflow-y-auto">
      <div className="max-w-3xl w-full px-6 py-8">
        {/* Overview (always open by default) */}
        <div className="text-center mb-8">
          <h1 className="text-5xl font-bold text-white mb-2">Emergent</h1>
          <p className="text-lg text-gray-400 mb-4">Civilization Simulation</p>
          <p className="text-gray-500 text-sm mb-6 max-w-xl mx-auto">
            Watch AI-driven civilizations emerge, build, and wage war on an 80×80 tile world.
            Two AI civilizations compete for resources, territory, and dominance.
          </p>
          <button
            onClick={onNewGame}
            className="px-8 py-3 bg-emerald-600 hover:bg-emerald-500 text-white text-lg font-medium rounded-lg transition-colors shadow-lg"
          >
            Start New Game
          </button>
        </div>

        {loading ? (
          <div className="text-center text-gray-500 py-8">Loading game data...</div>
        ) : (
          <>
            {/* Civilizations */}
            <Section id="profiles" title="Civilizations">
              <div className="grid gap-3">
                {profiles.map((p, i) => (
                  <div key={i} className="bg-gray-800 rounded p-3 border border-gray-700">
                    <div className="font-bold text-gray-200">{p.civ_name}</div>
                    <div className="text-sm text-gray-400">{p.name}</div>
                  </div>
                ))}
              </div>
            </Section>

            {/* Resources & Materials */}
            <Section id="resources" title="Resources &amp; Materials">
              <div className="space-y-2 text-sm text-gray-300">
                <p><span className="font-medium text-amber-400">🌲 Wood</span> — Basic construction material. Harvested from forest tiles (2 wood + 0.1 food per action).</p>
                <p><span className="font-medium text-gray-400">🪨 Stone</span> — Advanced construction material. Harvested from rock tiles (2 stone per action).</p>
                <p><span className="font-medium text-yellow-400">🪙 Gold</span> — Premium resource for advanced buildings and equipment. Harvested from gold tiles.</p>
                <p><span className="font-medium text-green-400">🍖 Food</span> — Sustains population. Each member consumes 0.2/day. Passive yields from buildings.</p>
                <p><span className="font-medium text-orange-400">🥉 Bronze</span> — Refined material. Produced by Bronze Foundry (3 stone → 1 bronze/day).</p>
                <p><span className="font-medium text-slate-300">🔩 Iron</span> — Refined material. Produced by Iron Forge (2 bronze + 2 stone → 1 iron/day).</p>
                <p><span className="font-medium text-blue-300">⚙️ Steel</span> — Highest-tier material. Produced by Steel Mill (2 iron + 1 gold → 1 steel/day).</p>
              </div>
            </Section>

            {/* Buildings */}
            <Section id="buildings" title="Buildings">
              {gameInfo?.buildings && (
                <div className="space-y-2">
                  {gameInfo.buildings.map((b: any, i: number) => (
                    <div key={i} className="bg-gray-800 rounded p-3 border border-gray-700 text-sm">
                      <div className="flex items-center gap-2">
                        <span className="text-lg">{b.sprite}</span>
                        <span className="font-semibold text-gray-200 capitalize">{b.id.replace(/_/g, ' ')}</span>
                        <span className="text-xs text-gray-500 ml-auto">{b.category}</span>
                      </div>
                      <div className="mt-1 text-gray-400 text-xs">
                        Cost: {Object.entries(b.cost || {}).map(([r, a]) => `${r}×${a}`).join(', ')} | 
                        Build: {b.build_time_days}d | HP: {b.hp}
                        {b.passive_yield && Object.keys(b.passive_yield).length > 0 && (
                          <> | Yield: {Object.entries(b.passive_yield).map(([r, a]) => `+${a} ${r}/d`).join(', ')}</>
                        )}
                      </div>
                      {b.on_resource && <div className="text-xs text-amber-400/60 mt-0.5">Requires: {b.on_resource} tile</div>}
                      <div className="text-xs text-gray-500 mt-0.5">{b.description}</div>
                    </div>
                  ))}
                </div>
              )}
            </Section>

            {/* Gameplay Mechanics */}
            <Section id="mechanics" title="Gameplay Mechanics">
              {gameInfo?.mechanics && (
                <div className="space-y-2">
                  {gameInfo.mechanics.map((m: any, i: number) => (
                    <div key={i} className="bg-gray-800 rounded p-3 border border-gray-700">
                      <div className="font-semibold text-sm text-gray-200">{m.title}</div>
                      <div className="text-xs text-gray-400 mt-1">{m.description}</div>
                    </div>
                  ))}
                </div>
              )}
            </Section>
          </>
        )}

        <div className="text-center mt-6">
          <p className="text-xs text-gray-600">Emergent — Civilization Simulation. v0.4</p>
        </div>
      </div>
    </div>
  );
}

function OpeningStatement({ text, onDismiss }: { text: string; onDismiss: () => void }) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/90">
      <div className="max-w-lg bg-gray-800 rounded-xl p-8 border border-gray-600 shadow-2xl text-center">
        <h3 className="text-xl font-bold text-white mb-4">The Age Begins</h3>
        <p className="text-gray-300 text-sm leading-relaxed mb-6">{text}</p>
        <button
          onClick={onDismiss}
          className="px-4 py-2 bg-blue-600 hover:bg-blue-500 text-white rounded text-sm font-medium transition-colors"
        >
          Begin Observation
        </button>
      </div>
    </div>
  );
}

function GameOverCard({ gameOverInfo, onNewGame }: { gameOverInfo: string; onNewGame: () => void }) {
  return (
    <div className="fixed inset-0 bg-black/80 flex items-center justify-center z-50">
      <div className="bg-gray-800 border border-gray-600 rounded-lg p-8 max-w-md text-center shadow-2xl">
        <h1 className="text-3xl font-bold text-amber-400 mb-4">
          {gameOverInfo.includes('surrender') ? '🏳️ SURRENDER' :
           gameOverInfo.includes('dominance') ? '👑 DOMINANCE' :
           gameOverInfo.includes('last') ? '🏆 LAST STANDING' : '💥 GAME OVER'}
        </h1>
        <p className="text-xl text-white mb-2">
          {gameOverInfo}
        </p>
        <button
          onClick={onNewGame}
          className="bg-amber-600 hover:bg-amber-500 text-white px-6 py-2 rounded mt-4 font-medium transition-colors"
        >
          New Game
        </button>
      </div>
    </div>
  );
}

function App() {
  const { state, connected, send } = useWebSocket();
  const [phase, setPhase] = useState<GamePhase>('no_game');
  const [openingText, setOpeningText] = useState<string | null>(null);
  const [showOpening, setShowOpening] = useState(false);
  const [lastProfileA, setLastProfileA] = useState<string>('');
  const [lastProfileB, setLastProfileB] = useState<string>('peoples_collective.txt');
  const [viewportCenter, setViewportCenter] = useState({ x: 40, y: 40 });
  const [lastSaveDay, setLastSaveDay] = useState<number>(0);
  const [savedGame, setSavedGame] = useState<any>(null);
  const [showResumeDialog, setShowResumeDialog] = useState(false);

  const handlePanTo = useCallback((x: number, y: number) => {
    setViewportCenter({ x, y });
  }, []);

  const handleCameraChange = useCallback((center: { x: number; y: number }) => {
    setViewportCenter(center);
  }, []);

  // Detect game state transitions from WebSocket state
  useEffect(() => {
    if (state) {
      if (state.game_over) {
        setPhase('game_over');
      } else if (phase === 'starting' || phase === 'no_game') {
        setPhase('playing');
      }
    }
  }, [state, phase]);

  const handleStartGame = useCallback(async (profileA: string, profileB: string) => {
    setPhase('starting');
    setLastProfileA(profileA);
    setLastProfileB(profileB);
    try {
      const res = await fetch('/api/new-game', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ profile_a: profileA, profile_b: profileB }),
      });
      if (res.ok) {
        const data = await res.json();
        if (data.opening_statement) {
          setOpeningText(data.opening_statement);
          setShowOpening(true);
        } else {
          setPhase('playing');
        }
      } else {
        console.error('Failed to start game:', await res.text());
        setPhase('no_game');
      }
    } catch (e) {
      console.error('Failed to start game:', e);
      setPhase('no_game');
    }
  }, []);

  const handleReset = useCallback(async () => {
    if (!lastProfileA) {
      // No profile stored, open the modal instead
      window.dispatchEvent(new CustomEvent('open-new-game-modal'));
      return;
    }
    setPhase('starting');
    try {
      const res = await fetch('/api/new-game', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ profile_a: lastProfileA, profile_b: lastProfileB }),
      });
      if (res.ok) {
        const data = await res.json();
        if (data.opening_statement) {
          setOpeningText(data.opening_statement);
          setShowOpening(true);
        } else {
          setPhase('playing');
        }
      } else {
        console.error('Failed to reset game:', await res.text());
        setPhase('no_game');
      }
    } catch (e) {
      console.error('Failed to reset game:', e);
      setPhase('no_game');
    }
  }, [lastProfileA, lastProfileB]);

  const handleNewGameFromSplash = useCallback(() => {
    // This triggers the Controls modal to open
    // We'll use a different approach - show the modal from Controls
    // Actually let's just set a ref that triggers the modal
    // For simplicity, we'll dispatch a custom event
    window.dispatchEvent(new CustomEvent('open-new-game-modal'));
  }, []);

  const handleDismissOpening = useCallback(() => {
    setShowOpening(false);
    setOpeningText(null);
    setPhase('playing');
  }, []);

  // Auto-save every 5 sim-days to localStorage
  useEffect(() => {
    if (!state || !state.day) return;
    const dayInt = Math.floor(state.day);
    if (dayInt > 0 && dayInt % 5 === 0 && dayInt !== lastSaveDay) {
      setLastSaveDay(dayInt);
      try {
        const saveData = {
          timestamp: Date.now(),
          state: state,
          profile_a: lastProfileA,
          profile_b: lastProfileB,
        };
        localStorage.setItem('civsim_autosave', JSON.stringify(saveData));
      } catch (_e) {
        // localStorage full or unavailable
      }
    }
  }, [state?.day, lastSaveDay, lastProfileA, lastProfileB, state]);

  // On startup: check for saved game to offer resume
  useEffect(() => {
    try {
      const raw = localStorage.getItem('civsim_autosave');
      if (raw) {
        const parsed = JSON.parse(raw);
        const age = Date.now() - parsed.timestamp;
        if (age < 24 * 60 * 60 * 1000) { // less than 24 hours old
          setSavedGame(parsed);
          setShowResumeDialog(true);
        }
      }
    } catch (_e) {
      // ignore parse errors
    }
  }, []);

  const handleResume = useCallback(() => {
    setShowResumeDialog(false);
    if (savedGame?.profile_a) {
      handleStartGame(savedGame.profile_a, savedGame.profile_b || 'peoples_collective.txt');
    }
  }, [savedGame, handleStartGame]);

  // Render based on phase
  if (phase === 'game_over' && state?.game_over) {
    return (
      <div className="w-full h-full bg-gray-900 text-white relative">
        <StatBar state={state} />
        <div className="absolute inset-0 top-12 bottom-40">
          <WorldView state={state} viewportCenter={viewportCenter} onCameraChange={handleCameraChange} />
        </div>
        {state?.civs?.A && <WorkerPanel civ={state.civs.A} side="left" color="blue" />}
        {state?.civs?.B && <WorkerPanel civ={state.civs.B} side="right" color="red" />}
        <GameOverCard gameOverInfo={state.game_over} onNewGame={handleNewGameFromSplash} />
        <Controls
          state={state}
          connected={connected}
          onStartGame={handleStartGame}
          onSend={send}
          onReset={handleReset}
        />
        <Minimap state={state} viewportCenter={viewportCenter} onPanTo={handlePanTo} />
      </div>
    );
  }

  if (phase === 'no_game' || phase === 'starting') {
    return (
      <div className="w-full h-full bg-gray-900 text-white relative">
        {showResumeDialog && phase === 'no_game' && (
          <div className="fixed inset-0 bg-black/80 flex items-center justify-center z-50">
            <div className="bg-gray-800 rounded-lg p-6 text-center">
              <h2 className="text-xl text-white mb-4">Resume saved game?</h2>
              <p className="text-gray-400 text-sm mb-4">
                Save from Day {Math.floor(savedGame?.state?.day || 0)}
              </p>
              <div className="flex gap-4 justify-center">
                <button onClick={handleResume} className="bg-blue-600 hover:bg-blue-500 px-4 py-2 rounded transition-colors">
                  Resume
                </button>
                <button onClick={() => {
                  localStorage.removeItem('civsim_autosave');
                  setShowResumeDialog(false);
                }} className="bg-gray-700 hover:bg-gray-600 px-4 py-2 rounded transition-colors">
                  New Game
                </button>
              </div>
            </div>
          </div>
        )}
        <NewGameSplash onNewGame={handleNewGameFromSplash} />
        <Controls
          state={null}
          connected={connected}
          onStartGame={handleStartGame}
          onSend={send}
          onReset={handleReset}
        />
      </div>
    );
  }

  // Game is active (playing)
  return (
    <div className="w-full h-full bg-gray-900 text-white relative">
      {showOpening && openingText && (
        <OpeningStatement text={openingText} onDismiss={handleDismissOpening} />
      )}
      <StatBar state={state} />
      <Controls
        state={state}
        connected={connected}
        onStartGame={handleStartGame}
        onSend={send}
        onReset={handleReset}
      />
      <div className="absolute inset-0 top-12 bottom-40">
        <WorldView state={state} viewportCenter={viewportCenter} onCameraChange={handleCameraChange} />
      </div>
      {state?.civs?.A && <WorkerPanel civ={state.civs.A} side="left" color="blue" />}
      {state?.civs?.B && <WorkerPanel civ={state.civs.B} side="right" color="red" />}
      <ChatOverlay events={state?.events || []} llmCalls={state?.llm_calls || []} />
      <Minimap state={state} viewportCenter={viewportCenter} onPanTo={handlePanTo} />
    </div>
  );
}

export default App;
