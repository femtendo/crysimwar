#!/bin/bash
# Emergent — All-in-one start script
# Starts backend (port 8000) and frontend (port 5173).
# Press Ctrl+C to stop both.

set -e

PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
BACKEND_PORT=8000
FRONTEND_PORT=5173

cleanup() {
    echo ""
    echo "Stopping servers..."
    # Kill backend
    if [ -n "$BACKEND_PID" ] && kill -0 "$BACKEND_PID" 2>/dev/null; then
        kill "$BACKEND_PID" 2>/dev/null
        echo "  Backend stopped (PID $BACKEND_PID)"
    fi
    # Kill restart watcher
    if [ -n "$WATCHER_PID" ] && kill -0 "$WATCHER_PID" 2>/dev/null; then
        kill "$WATCHER_PID" 2>/dev/null
        echo "  Restart watcher stopped (PID $WATCHER_PID)"
    fi
    if lsof -ti :$BACKEND_PORT >/dev/null 2>&1; then
        lsof -ti :$BACKEND_PORT | xargs kill -9 2>/dev/null
        echo "  Backend force-killed on port $BACKEND_PORT"
    fi
    # Kill frontend
    if [ -n "$FRONTEND_PID" ] && kill -0 "$FRONTEND_PID" 2>/dev/null; then
        kill "$FRONTEND_PID" 2>/dev/null
        echo "  Frontend stopped (PID $FRONTEND_PID)"
    fi
    if lsof -ti :$FRONTEND_PORT >/dev/null 2>&1; then
        lsof -ti :$FRONTEND_PORT | xargs kill -9 2>/dev/null
        echo "  Frontend force-killed on port $FRONTEND_PORT"
    fi
    echo "Done."
    exit 0
}

trap cleanup EXIT INT TERM

echo "══════════════════════════════════════"
echo "  Emergent — Starting Servers"
echo "══════════════════════════════════════"

# Start backend with restart loop
echo ""
echo "[1/2] Starting backend (FastAPI on :$BACKEND_PORT)..."
cd "$PROJECT_DIR"
source venv/bin/activate

start_backend() {
    python -m uvicorn server.main:app --host 0.0.0.0 --port "$BACKEND_PORT" &
    BACKEND_PID=$!
}

RESTART_COUNT=0
start_backend
sleep 2

if ! kill -0 "$BACKEND_PID" 2>/dev/null; then
    echo "  ERROR: Backend failed to start. Check port $BACKEND_PORT."
    exit 1
fi
echo "  Backend running (PID $BACKEND_PID)"

# Background watcher — auto-restart backend if it dies (max 10 restarts)
(
    while true; do
        wait "$BACKEND_PID" 2>/dev/null
        EXIT_CODE=$?
        if [ "$EXIT_CODE" -gt 128 ]; then
            # Killed by signal (SIGTERM from cleanup) — stop watching
            break
        fi
        RESTART_COUNT=$((RESTART_COUNT + 1))
        if [ "$RESTART_COUNT" -gt 10 ]; then
            echo "  Backend died $RESTART_COUNT times. Giving up."
            break
        fi
        echo "  Backend died (exit $EXIT_CODE). Restarting in 2s (attempt $RESTART_COUNT/10)..."
        sleep 2
        start_backend
        echo "  Backend restarted (PID $BACKEND_PID)"
    done
) &
WATCHER_PID=$!

# Start frontend
echo ""
echo "[2/2] Starting frontend (Vite on :$FRONTEND_PORT)..."
cd "$PROJECT_DIR/client"
npx vite --host 0.0.0.0 --port "$FRONTEND_PORT" &
FRONTEND_PID=$!
sleep 3

if ! kill -0 "$FRONTEND_PID" 2>/dev/null; then
    echo "  ERROR: Frontend failed to start. Check port $FRONTEND_PORT."
    cleanup
    exit 1
fi
echo "  Frontend running (PID $FRONTEND_PID)"

echo ""
echo "══════════════════════════════════════"
echo "  Servers Ready"
echo "  Backend:  http://localhost:$BACKEND_PORT"
echo "  Frontend: http://localhost:$FRONTEND_PORT"
echo ""
echo "  Press Ctrl+C to stop both servers."
echo "══════════════════════════════════════"

# Wait forever — Ctrl+C triggers cleanup
while true; do
    sleep 1
done