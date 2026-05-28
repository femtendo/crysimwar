/**
 * Controls - Simulation control panel.
 * Provides New Game, Pause/Resume, and Speed options.
 */
import { useState, useCallback, useEffect } from 'react';
import { WorldState, ProfileInfo } from './types';

interface ControlsProps {
  state: WorldState | null;
  connected: boolean;
  onStartGame: (profileA: string, profileB: string) => void;
  onSend: (msg: object) => void;
  onReset?: () => void;
}

const SPEED_OPTIONS = [0.25, 0.5, 1.0, 2.0, 4.0];

function Controls({ state, connected, onStartGame, onSend, onReset }: ControlsProps) {
  const [showModal, setShowModal] = useState(false);
  const [profiles, setProfiles] = useState<ProfileInfo[]>([]);
  const [selectedProfile, setSelectedProfile] = useState('');
  const [selectedProfileB, setSelectedProfileB] = useState('');
  const [speed, setSpeed] = useState(1.0);
  const [loadingProfiles, setLoadingProfiles] = useState(false);

  const fetchProfiles = useCallback(async () => {
    setLoadingProfiles(true);
    try {
      const res = await fetch('/api/profiles');
      const data: ProfileInfo[] = await res.json();
      setProfiles(data);
      if (data.length >= 2) {
        setSelectedProfile(data[0].filename);
        setSelectedProfileB(data[1].filename);
      } else if (data.length === 1) {
        setSelectedProfile(data[0].filename);
        setSelectedProfileB(data[0].filename);
      }
    } catch (e) {
      console.error('Failed to fetch profiles:', e);
    } finally {
      setLoadingProfiles(false);
    }
  }, []);

  const openModal = useCallback(() => {
    setShowModal(true);
    fetchProfiles();
  }, [fetchProfiles]);

  // Listen for external "open modal" event from the splash screen
  useEffect(() => {
    const handler = () => {
      openModal();
    };
    window.addEventListener('open-new-game-modal', handler);
    return () => window.removeEventListener('open-new-game-modal', handler);
  }, [openModal]);

  const handleStartGame = () => {
    setShowModal(false);
    onStartGame(selectedProfile, selectedProfileB);
  };

  const handleTogglePause = () => {
    if (!state) return;
    if (state.paused) {
      onSend({ type: 'resume' });
    } else {
      onSend({ type: 'pause' });
    }
  };

  const handleSpeedChange = (newSpeed: number) => {
    setSpeed(newSpeed);
    onSend({ type: 'speed', speed: newSpeed });
  };

  return (
    <>
      {/* Control buttons - top right */}
      <div className="absolute top-14 right-4 z-20 flex items-center gap-2">
        {/* New Game button */}
        <button
          onClick={openModal}
          className="px-3 py-1.5 bg-emerald-700 hover:bg-emerald-600 text-white text-sm rounded font-medium transition-colors"
        >
          New Game
        </button>

        {/* Pause/Resume button */}
        {state && (
          <button
            onClick={handleTogglePause}
            className={`px-3 py-1.5 text-white text-sm rounded font-medium transition-colors ${
              state.paused
                ? 'bg-yellow-700 hover:bg-yellow-600'
                : 'bg-gray-700 hover:bg-gray-600'
            }`}
          >
            {state.paused ? '▶ Resume' : '⏸ Pause'}
          </button>
        )}

        {/* Speed selector */}
        {state && (
          <div className="flex items-center gap-1">
            {SPEED_OPTIONS.map((s) => (
              <button
                key={s}
                onClick={() => handleSpeedChange(s)}
                className={`px-2 py-1.5 text-xs rounded font-medium transition-colors ${
                  speed === s
                    ? 'bg-blue-600 text-white'
                    : 'bg-gray-700 text-gray-300 hover:bg-gray-600'
                }`}
              >
                {s}x
              </button>
            ))}
          </div>
        )}

        {/* Reset button */}
        {state && onReset && (
          <button
            onClick={onReset}
            className="text-sm bg-gray-700 hover:bg-gray-600 text-gray-300 px-3 py-1.5 rounded font-medium transition-colors"
          >
            ↻ Reset
          </button>
        )}

        {/* Connection indicator */}
        <div className={`w-2 h-2 rounded-full ${connected ? 'bg-green-500' : 'bg-red-500'}`}
          title={connected ? 'Connected' : 'Disconnected'}
        />
      </div>

      {/* New Game Modal */}
      {showModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/80">
          <div className="bg-gray-800 rounded-xl p-6 w-96 border border-gray-600 shadow-2xl">
            <h2 className="text-xl font-bold mb-4 text-white">New Game</h2>

            <div className="mb-4">
              <label className="block text-sm text-gray-400 mb-1">Civ A</label>
              {loadingProfiles ? (
                <p className="text-gray-500 text-sm">Loading profiles...</p>
              ) : (
                <select
                  value={selectedProfile}
                  onChange={(e) => setSelectedProfile(e.target.value)}
                  className="w-full bg-gray-700 text-white px-3 py-2 rounded"
                >
                  {profiles.map((p) => (
                    <option key={p.filename} value={p.filename}>
                      {p.name} ({p.civ_name})
                    </option>
                  ))}
                </select>
              )}
            </div>

            <div className="mb-4">
              <label className="block text-sm text-gray-400 mb-1">Civ B</label>
              {loadingProfiles ? (
                <p className="text-gray-500 text-sm">Loading profiles...</p>
              ) : (
                <select
                  value={selectedProfileB}
                  onChange={(e) => setSelectedProfileB(e.target.value)}
                  className="w-full bg-gray-700 text-white px-3 py-2 rounded"
                >
                  {profiles.map((p) => (
                    <option key={p.filename} value={p.filename}>
                      {p.name} ({p.civ_name})
                    </option>
                  ))}
                </select>
              )}
            </div>

            <div className="flex gap-3 justify-end">
              <button
                onClick={() => setShowModal(false)}
                className="px-4 py-2 bg-gray-700 hover:bg-gray-600 text-white rounded text-sm transition-colors"
              >
                Cancel
              </button>
              <button
                onClick={handleStartGame}
                disabled={!selectedProfile || !selectedProfileB || loadingProfiles}
                className="px-4 py-2 bg-emerald-600 hover:bg-emerald-500 disabled:bg-gray-600 disabled:cursor-not-allowed text-white rounded text-sm font-medium transition-colors"
              >
                Start Game
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}

export default Controls;
