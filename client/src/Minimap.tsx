/**
 * Minimap - 160×160px overhead 2D canvas of the entire world.
 * Shows zone grid, control fill, unit dots, building clusters, and viewport rect.
 * Click-to-pan: clicking emits onPanTo to move the camera.
 */
import { useRef, useEffect, useCallback } from 'react';
import { WorldState } from './types';

interface MinimapProps {
    state: WorldState | null;
    viewportCenter: { x: number; y: number };
    onPanTo: (x: number, y: number) => void;
}

const SIZE = 160;
const TILE_PX = SIZE / 80; // 2px per tile

// Zone control fill colors (semi-transparent)
const ZONE_COLORS: Record<string, string> = {
    'A': '#3B82F640',
    'B': '#EF444440',
    'contested': '#6B728040',
    'unclaimed': 'transparent',
};

// Unit dot colors by civ ID
const CIV_COLORS: Record<string, string> = {
    'A': '#3B82F6',
    'B': '#EF4444',
};

export default function Minimap({ state, viewportCenter, onPanTo }: MinimapProps) {
    const canvasRef = useRef<HTMLCanvasElement>(null);

    const handleClick = useCallback(
        (e: React.MouseEvent<HTMLCanvasElement>) => {
            const rect = e.currentTarget.getBoundingClientRect();
            const px = e.clientX - rect.left;
            const py = e.clientY - rect.top;
            const tileX = Math.floor(px / TILE_PX);
            const tileY = Math.floor(py / TILE_PX);
            onPanTo(tileX, tileY);
        },
        [onPanTo],
    );

    useEffect(() => {
        const canvas = canvasRef.current;
        if (!canvas || !state) return;

        const ctx = canvas.getContext('2d');
        if (!ctx) return;

        // Clear + background
        ctx.clearRect(0, 0, SIZE, SIZE);
        ctx.fillStyle = '#1a1a2e';
        ctx.fillRect(0, 0, SIZE, SIZE);

        // --- Zone control fills ---
        if (state.zones) {
            Object.entries(state.zones).forEach(([zoneName, zoneData]) => {
                const col = zoneName.charCodeAt(0) - 65; // A=0, B=1, C=2, D=3
                const row = parseInt(zoneName[1]) - 1; // 1=0, 2=1, etc.
                if (isNaN(col) || isNaN(row)) return;
                const x = col * 20 * TILE_PX;
                const y = row * 20 * TILE_PX;
                const w = 20 * TILE_PX;
                const h = 20 * TILE_PX;

                const color = ZONE_COLORS[zoneData.control];
                if (color && color !== 'transparent') {
                    ctx.fillStyle = color;
                    ctx.fillRect(x, y, w, h);
                }
            });
        }

        // --- Zone grid lines ---
        ctx.strokeStyle = '#ffffff20';
        ctx.lineWidth = 0.5;
        for (let i = 1; i < 4; i++) {
            // Vertical lines (column borders: A|B|C|D)
            const x = i * 20 * TILE_PX;
            ctx.beginPath();
            ctx.moveTo(x, 0);
            ctx.lineTo(x, SIZE);
            ctx.stroke();
            // Horizontal lines (row borders: 1|2|3|4)
            const y = i * 20 * TILE_PX;
            ctx.beginPath();
            ctx.moveTo(0, y);
            ctx.lineTo(SIZE, y);
            ctx.stroke();
        }

        // --- Tile data (resources + buildings) ---
        if (state.tile_data) {
            state.tile_data.forEach(([x, y, typeCode]) => {
                const px = x * TILE_PX;
                const py = y * TILE_PX;
                if (typeCode === 1) {
                    ctx.fillStyle = '#228B2280'; // forest
                } else if (typeCode === 2) {
                    ctx.fillStyle = '#80808080'; // rock
                } else if (typeCode === 3) {
                    ctx.fillStyle = '#FFD70080'; // gold
                } else if (typeCode === 4) {
                    ctx.fillStyle = '#FFFFFF60'; // building
                } else {
                    return;
                }
                ctx.fillRect(px, py, TILE_PX, TILE_PX);
            });
        }

        // --- Building clusters (small squares at building tile positions) ---
        if (state.civs) {
            Object.entries(state.civs).forEach(([, civ]) => {
                if (civ.buildings) {
                    civ.buildings.forEach((b) => {
                        const [bx, by] = b.tile;
                        const px = bx * TILE_PX;
                        const py = by * TILE_PX;
                        ctx.fillStyle = '#FFFFFF90';
                        ctx.fillRect(px, py, TILE_PX + 1, TILE_PX + 1);
                    });
                }
            });
        }

        // --- Member dots ---
        if (state.civs) {
            Object.entries(state.civs).forEach(([civId, civ]) => {
                const color = CIV_COLORS[civId] || '#FFFFFF';
                ctx.fillStyle = color;
                Object.values(civ.members).forEach((m) => {
                    const px = m.x * TILE_PX;
                    const py = m.y * TILE_PX;
                    ctx.beginPath();
                    ctx.arc(
                        px + TILE_PX / 2,
                        py + TILE_PX / 2,
                        1.5,
                        0,
                        Math.PI * 2,
                    );
                    ctx.fill();
                });
            });
        }

        // --- Viewport rectangle ---
        ctx.strokeStyle = '#FFFFFF';
        ctx.lineWidth = 1;
        const vpW = 20 * TILE_PX; // ~20 tiles wide
        const vpH = 15 * TILE_PX; // ~15 tiles tall
        const vpX = viewportCenter.x * TILE_PX - vpW / 2;
        const vpY = viewportCenter.y * TILE_PX - vpH / 2;

        // Clamp to canvas bounds
        const clampedX = Math.max(0, Math.min(vpX, SIZE - vpW));
        const clampedY = Math.max(0, Math.min(vpY, SIZE - vpH));
        ctx.strokeRect(clampedX, clampedY, vpW, vpH);
    }, [state, viewportCenter]);

    return (
        <div className="fixed bottom-12 right-4 z-20">
            <canvas
                ref={canvasRef}
                width={SIZE}
                height={SIZE}
                onClick={handleClick}
                className="border border-gray-600 rounded cursor-pointer bg-gray-900"
                title="Click to pan camera"
            />
        </div>
    );
}
