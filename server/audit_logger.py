"""
Audit Logger for CrySimWar strategy game.
Every LLM call is logged to JSONL format with file rotation at 10MB.
Implements the audit trail specified in design doc §48.
"""

import json
import os
import shutil
from datetime import datetime, timezone

LOG_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    '.hermes', 'llm_logs'
)
MAX_FILE_SIZE = 10 * 1024 * 1024  # 10MB


class AuditLogger:
    """
    JSONL audit logger with automatic file rotation.
    
    Each session gets its own JSONL file. When a file exceeds MAX_FILE_SIZE,
    it is rotated (renamed with .1 suffix) and a new file is started.
    """

    def __init__(self):
        os.makedirs(LOG_DIR, exist_ok=True)
        self.session_start = datetime.now().strftime('%Y-%m-%d_%H%M%S')
        self.current_file = os.path.join(LOG_DIR, f'session_{self.session_start}.jsonl')
        self._file_size = 0
        # Get initial size if file already exists (e.g., re-init in same session)
        if os.path.exists(self.current_file):
            self._file_size = os.path.getsize(self.current_file)

    def log_call(self, entry: dict):
        """
        Log one LLM call entry as a single JSON line.
        Automatically rotates file if size limit would be exceeded.
        """
        line = json.dumps(entry, ensure_ascii=False) + '\n'
        line_bytes = len(line.encode('utf-8'))

        # Rotation check
        if self._file_size + line_bytes > MAX_FILE_SIZE:
            self._rotate()

        with open(self.current_file, 'a', encoding='utf-8') as f:
            f.write(line)
        self._file_size += line_bytes

    def _rotate(self):
        """
        Rotate the current log file. The current file gets a .1 suffix,
        and a new session file is created.
        """
        rotated = self.current_file + '.1'
        counter = 1
        # Handle multiple rotations if needed
        while os.path.exists(rotated):
            counter += 1
            rotated = self.current_file + f'.{counter}'

        if os.path.exists(self.current_file):
            shutil.move(self.current_file, rotated)

        self.session_start = datetime.now().strftime('%Y-%m-%d_%H%M%S')
        self.current_file = os.path.join(LOG_DIR, f'session_{self.session_start}.jsonl')
        self._file_size = 0

    def create_entry(
        self,
        call_id: str,
        sim_day: int,
        civ: str,
        agent: str,
        agent_id: str,
        trigger: str,
        model: str,
        provider: str,
        prompt_text: str,
        response_raw: str = None,
        parse_status: str = "ok",
        parse_error: str = None,
        actions_taken: list = None,
        actions_rejected: list = None,
        latency_ms: int = 0,
        retry_count: int = 0,
    ) -> dict:
        """
        Create a structured audit log entry for one LLM call.
        
        Returns a dict ready to be serialized to JSONL.
        """
        return {
            "call_id": call_id,
            "timestamp": datetime.now(timezone.utc).isoformat() + 'Z',
            "sim_day": sim_day,
            "civ": civ,
            "agent": agent,
            "agent_id": agent_id,
            "trigger": trigger,
            "model": model,
            "provider": provider,
            "prompt_tokens": len(prompt_text.split()) * 4,  # rough estimate
            "prompt_text": prompt_text[:5000],  # cap at 5000 chars to keep logs reasonable
            "response_raw": (response_raw or '')[:2000],
            "response_parsed": None,  # filled by caller after parsing
            "parse_status": parse_status,
            "parse_error": parse_error,
            "actions_taken": actions_taken or [],
            "actions_rejected": actions_rejected or [],
            "latency_ms": latency_ms,
            "retry_count": retry_count,
        }

    def get_log_entries(self) -> list:
        """Read all entries from the current log file. Useful for debugging."""
        entries = []
        if os.path.exists(self.current_file):
            with open(self.current_file, 'r', encoding='utf-8') as f:
                for line in f:
                    line = line.strip()
                    if line:
                        try:
                            entries.append(json.loads(line))
                        except json.JSONDecodeError:
                            pass
        return entries
