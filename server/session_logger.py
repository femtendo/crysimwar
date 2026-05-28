"""
Unified Session Logger for CrySimWar strategy game.
Writes one JSONL file per server session to sessions/ directory.
Thread-safe singleton with automatic file rotation at 50MB (keeps last 5 rotated files).
"""

import json
import os
import threading
from datetime import datetime, timezone

# Log directory: project root /sessions/
LOG_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    'sessions'
)
MAX_FILE_SIZE = 50 * 1024 * 1024  # 50MB
MAX_ROTATED_FILES = 5

# Base field keys that the logger auto-populates on every entry
BASE_FIELDS = {'type', 'session_id', 'timestamp', 'tick', 'day'}


class SessionLogger:
    """Singleton session logger writing JSONL to sessions/.

    Each server session gets one JSONL file named session_<session_id>.jsonl.
    Session ID is generated once from the server start time.
    File is opened lazily on the first log() call.

    Entry types:
      session_start, state_snapshot, council_dispatched, council_skipped,
      llm_call, order_result, council_completed, game_over, and any custom type.

    File rotation: when current file exceeds 50MB, existing rotated files are
    shifted (.4 -> .5, .3 -> .4, .2 -> .3, .1 -> .2, current -> .1) and a
    new file is started. At most 5 rotated files are retained.
    """

    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    instance = super().__new__(cls)
                    instance._initialized = False
                    cls._instance = instance
        return cls._instance

    def __init__(self):
        if getattr(self, '_initialized', False):
            return
        self._initialized = True
        self._io_lock = threading.Lock()

        # Generate session ID once from server start time
        self._session_id = datetime.now().strftime('%Y%m%d_%H%M%S')

        # Ensure sessions directory exists
        os.makedirs(LOG_DIR, exist_ok=True)

        # Current log file path — lazily created on first log() call
        self._current_file = None
        self._file_handle = None

        # Session metadata for session_start
        self._profiles = None
        self._seed = None

        # Last tick and day seen (auto-populated from log kwargs)
        self._last_tick = 0
        self._last_day = 0.0

    def set_session(self, profiles: dict, seed: int) -> None:
        """Set session metadata for session_start entry.

        Args:
            profiles: Dict of civilization profiles.
            seed: Random seed for the simulation.
        """
        self._profiles = profiles
        self._seed = seed

    def _get_current_file(self) -> str:
        """Lazily create the current session log file path."""
        if self._current_file is None:
            filename = f'session_{self._session_id}.jsonl'
            self._current_file = os.path.join(LOG_DIR, filename)
        return self._current_file

    def _rotate(self) -> None:
        """Rotate log files using a shift pattern, keeping at most MAX_ROTATED_FILES.

        .4 -> .5 (if .4 exists, overwrite .5)
        .3 -> .4 (if .3 exists, overwrite .4)
        .2 -> .3 (if .2 exists, overwrite .3)
        .1 -> .2 (if .1 exists, overwrite .2)
        current -> .1
        Then start a new file.
        """
        # Close current file handle if open
        if self._file_handle is not None:
            try:
                self._file_handle.close()
            except Exception:
                pass
            self._file_handle = None

        # Shift .4 -> .5
        file_4 = self._current_file + '.4'
        file_5 = self._current_file + '.5'
        if os.path.exists(file_4):
            os.replace(file_4, file_5)

        # Shift .3 -> .4
        file_3 = self._current_file + '.3'
        if os.path.exists(file_3):
            os.replace(file_3, file_4)

        # Shift .2 -> .3
        file_2 = self._current_file + '.2'
        if os.path.exists(file_2):
            os.replace(file_2, file_3)

        # Shift .1 -> .2
        file_1 = self._current_file + '.1'
        if os.path.exists(file_1):
            os.replace(file_1, file_2)

        # Shift current -> .1
        if self._current_file and os.path.exists(self._current_file):
            os.replace(self._current_file, file_1)

        # Reset current file so a new one is created
        self._current_file = None

    def log(self, entry_type: str, **kwargs) -> None:
        """Write a JSONL entry to the session log.

        Automatically adds type, session_id, timestamp, tick, and day fields.
        For 'session_start' entries, also includes profiles and seed if set.

        Args:
            entry_type: Type of log entry (e.g. 'state_snapshot', 'llm_call').
            **kwargs: Additional fields for the entry.
        """
        # Build the entry dict
        entry = {
            'type': entry_type,
            'session_id': self._session_id,
            'timestamp': datetime.now(timezone.utc).isoformat(),
            'tick': kwargs.pop('tick', 0),
            'day': kwargs.pop('day', 0.0),
        }

        # Update cached tick/day for entries that don't specify them
        if 'tick' in entry and entry['tick'] != 0:
            self._last_tick = entry['tick']
        if 'day' in entry and entry['day'] != 0.0:
            self._last_day = entry['day']

        # For session_start, inject profiles and seed
        if entry_type == 'session_start':
            entry['profiles'] = self._profiles if self._profiles is not None else {}
            entry['seed'] = self._seed if self._seed is not None else 0

        # Merge remaining kwargs (user-supplied fields override auto-fields except type/session_id)
        # type and session_id are protected from override
        for key, value in kwargs.items():
            if key not in ('type', 'session_id'):
                entry[key] = value

        # Serialize to JSON line
        line = json.dumps(entry, default=str, ensure_ascii=False) + '\n'
        line_bytes = line.encode('utf-8')

        with self._io_lock:
            current_file = self._get_current_file()

            # Check file size and rotate if needed
            file_size = 0
            if os.path.exists(current_file):
                file_size = os.path.getsize(current_file)

            if file_size + len(line_bytes) > MAX_FILE_SIZE:
                self._rotate()
                current_file = self._get_current_file()

            # Write to file (open/close each time for thread safety)
            with open(current_file, 'a', encoding='utf-8') as f:
                f.write(line)

    def set_tick_day(self, tick: int, day: float) -> None:
        """Update cached tick and day values for subsequent log calls.

        Args:
            tick: Current simulation tick.
            day: Current simulation day.
        """
        self._last_tick = tick
        self._last_day = day

    def clear(self) -> None:
        """Reset the logger state. Primarily used for testing."""
        with self._io_lock:
            if self._file_handle is not None:
                try:
                    self._file_handle.close()
                except Exception:
                    pass
                self._file_handle = None
            self._current_file = None
            self._last_tick = 0
            self._last_day = 0.0
            self._profiles = None
            self._seed = None
            # Keep session_id alive for consistency within same session

    @property
    def session_id(self) -> str:
        """Return the current session ID."""
        return self._session_id


# Module-level singleton instance
session_logger = SessionLogger()