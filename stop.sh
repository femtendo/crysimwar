#!/bin/bash
# Emergent — Force-stop all servers
# Use if start.sh terminal was closed or servers are stuck.

BACKEND_PORT=8000
FRONTEND_PORT=5173

echo "Stopping Emergent servers..."

if lsof -ti :$BACKEND_PORT >/dev/null 2>&1; then
    lsof -ti :$BACKEND_PORT | xargs kill -9 2>/dev/null && echo "  Backend stopped (port $BACKEND_PORT)"
else
    echo "  Backend not running"
fi

if lsof -ti :$FRONTEND_PORT >/dev/null 2>&1; then
    lsof -ti :$FRONTEND_PORT | xargs kill -9 2>/dev/null && echo "  Frontend stopped (port $FRONTEND_PORT)"
else
    echo "  Frontend not running"
fi

echo "Done."