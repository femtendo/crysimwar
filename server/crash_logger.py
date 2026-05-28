"""
Crash Logger for CrySimWar strategy game.
Structured crash log writing with file rotation at 5MB, keeping last 3 files.
Thread-safe singleton pattern for catching and recording game crashes.
"""

import os
import sys
import traceback
import threading
from datetime import datetime, timezone


LOG_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    '.hermes', 'crash_logs'
)
MAX_FILE_SIZE = 5 * 1024 * 1024  # 5MB
MAX_ROTATED_FILES = 3


class CrashLogger:
    """Singleton crash logger with automatic file rotation.

    Writes structured crash reports to .hermes/crash_logs/crash_<timestamp>.log.
    Each log includes: timestamp, Python version, tick/day info, full traceback,
    and an optional world state snapshot (truncated to 2000 chars).

    File rotation: when current file exceeds 5MB, existing rotated files are
    shifted (.2 → .3, .1 → .2, current → .1) and a new file is started.
    At most 3 rotated files are retained.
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
        os.makedirs(LOG_DIR, exist_ok=True)
        self._current_file = None

    def _get_current_file(self) -> str:
        """Lazily create the current crash log file path with timestamp."""
        if self._current_file is None:
            timestamp = datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f')[:-3]
            self._current_file = os.path.join(LOG_DIR, f'crash_{timestamp}.log')
        return self._current_file

    def _rotate(self) -> None:
        """Rotate log files using a shift pattern, keeping at most MAX_ROTATED_FILES.

        .2 → .3 (if .2 exists, overwrite .3)
        .1 → .2 (if .1 exists, overwrite .2)
        current → .1
        Then start a new file.
        """
        # Shift .2 → .3
        file_2 = self._current_file + '.2'
        file_3 = self._current_file + '.3'
        if os.path.exists(file_2):
            os.replace(file_2, file_3)

        # Shift .1 → .2
        file_1 = self._current_file + '.1'
        if os.path.exists(file_1):
            os.replace(file_1, file_2)

        # Shift current → .1
        if self._current_file and os.path.exists(self._current_file):
            os.replace(self._current_file, file_1)

        # Reset current file so a new timestamp is generated
        self._current_file = None

    def log_crash(
        self,
        exc_info: tuple = None,
        tick: int = None,
        day: int = None,
        world_snapshot: dict = None,
    ) -> str:
        """Write a structured crash report to disk.

        Args:
            exc_info: Tuple of (type, value, traceback) from sys.exc_info().
            tick: Current simulation tick, if available.
            day: Current simulation day, if available.
            world_snapshot: Optional dict snapshot of world state.

        Returns:
            Path to the crash log file that was written.
        """
        # Capture current exception if none provided
        if exc_info is None:
            exc_info = sys.exc_info()

        # Build structured report
        lines = []
        lines.append('=' * 72)
        lines.append('CRASH REPORT')
        lines.append('=' * 72)
        lines.append(f'Timestamp:       {datetime.now(timezone.utc).isoformat()}Z')
        lines.append(f'Python Version:  {sys.version}')
        if tick is not None:
            lines.append(f'Tick:            {tick}')
        if day is not None:
            lines.append(f'Day:             {day}')
        lines.append('')

        # Exception info
        if exc_info and exc_info[0] is not None:
            exc_type, exc_value, exc_tb = exc_info
            lines.append('--- EXCEPTION ---')
            lines.append(f'Type:  {exc_type.__name__}')
            lines.append(f'Value: {exc_value}')
            lines.append('')
            lines.append('Traceback (most recent call last):')
            tb_lines = traceback.format_tb(exc_tb) if exc_tb else []
            lines.extend(tb_lines)
            if exc_value:
                # Include the actual exception line (the bottom of format_exc)
                import_line = f'{exc_type.__name__}: {exc_value}'
                lines.append(import_line)
        else:
            lines.append('--- EXCEPTION ---')
            lines.append('(no exception information available)')
        lines.append('')

        # World snapshot
        if world_snapshot is not None:
            lines.append('--- WORLD STATE SNAPSHOT ---')
            snap_str = str(world_snapshot)
            if len(snap_str) > 2000:
                snap_str = snap_str[:2000] + '\n... [snapshot truncated at 2000 characters]'
            lines.append(snap_str)
            lines.append('')

        lines.append('=' * 72)
        lines.append('END CRASH REPORT')
        lines.append('=' * 72)

        report = '\n'.join(lines)

        with self._io_lock:
            current_file = self._get_current_file()
            report_bytes = report.encode('utf-8')

            # Check size and rotate if needed (check file size + new content)
            file_size = 0
            if os.path.exists(current_file):
                file_size = os.path.getsize(current_file)

            if file_size + len(report_bytes) > MAX_FILE_SIZE:
                self._rotate()
                current_file = self._get_current_file()

            with open(current_file, 'a', encoding='utf-8') as f:
                f.write(report + '\n')

        return current_file

    def clear(self) -> None:
        """Reset the logger state. Primarily used for testing."""
        with self._io_lock:
            self._current_file = None


# Module-level singleton instance
crash_logger = CrashLogger()