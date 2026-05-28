"""
diagnostic_read_session.py — Read a session log and produce a human-readable timeline.

Usage:
  python diagnostic_read_session.py                          # read latest session
  python diagnostic_read_session.py sessions/session_*.jsonl # read specific file
"""
import json
import os
import sys

SESSION_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'sessions')


def format_vault(vault: dict) -> str:
    """Compact vault display."""
    items = []
    for k in ('food', 'wood', 'stone', 'gold', 'bronze', 'iron', 'steel'):
        v = vault.get(k, 0)
        if v > 0:
            items.append(f'{k}={v:.1f}')
    return ', '.join(items) if items else 'empty'


def read_timeline(log_path: str):
    """Read a session log and print a human-readable timeline."""
    entries = []
    with open(log_path, 'r') as f:
        for line in f:
            line = line.strip()
            if line:
                entries.append(json.loads(line))

    session_id = entries[0].get('session_id', '?') if entries else '?'
    print(f'=== Session {session_id} ===')
    print(f'Total entries: {len(entries)}')
    print()

    for entry in entries:
        t = entry.get('type', '?')
        day = entry.get('day', '?')
        tick = entry.get('tick', '?')
        ts = entry.get('timestamp', '?')

        if t == 'session_start':
            profiles = entry.get('profiles', {})
            seed = entry.get('seed', '?')
            print(f'[SESSION START] Seed={seed} Profiles: A={profiles.get("A","?")} B={profiles.get("B","?")}')
            print()

        elif t == 'state_snapshot':
            civs = entry.get('civs', {})
            trigger = entry.get('trigger', '?')
            print(f'[Day {day:.0f} / Tick {tick}] State snapshot ({trigger})')
            for cid, c in civs.items():
                tasks = ', '.join(f'{k}={v}' for k, v in c.get('tasks', {}).items())
                print(f'  Civ {cid}: pop={c["pop"]} food={c.get("food", 0):.1f} ({c.get("food_days", 0):.1f}d) '
                      f'fb={c.get("food_buildings", 0)} houses={c.get("houses", 0)} '
                      f'vault=({format_vault(c.get("vault", {}))}) '
                      f'tasks=[{tasks}]')

        elif t == 'council_dispatched':
            print(f'[Day {day:.0f}] COUNCIL dispatched for {entry.get("civ_id")}')

        elif t == 'council_skipped':
            reason = entry.get('reason', '?')
            cid = entry.get('civ_id', '?')
            print(f'[Day {day:.0f}] COUNCIL SKIPPED for {cid} ({reason})')

        elif t == 'llm_call':
            agent = entry.get('agent', '?')
            agent_id = entry.get('agent_id', '?')
            cid = entry.get('civ', '?')
            status = entry.get('parse_status', '?')
            latency = entry.get('latency_ms', 0)
            prompt = entry.get('prompt_summary', '')
            response = entry.get('response_summary', '')
            status_sym = '✓' if status == 'ok' else '✗'
            # Show response summary if available
            rsp_short = response[:100] if response else '(no response)'
            print(f'[Day {day:.0f}] {status_sym} {agent} ({agent_id}) [{cid}] {latency}ms')
            if rsp_short:
                print(f'         → {rsp_short}')

        elif t == 'order_result':
            cid = entry.get('civ', '?')
            wid = entry.get('worker_id', '?')
            task = entry.get('task', '?')
            btype = entry.get('building_type', '')
            accepted = entry.get('accepted', False)
            w_task = entry.get('worker_task', '?')
            w_bldg = entry.get('worker_building', '')
            status = '✓' if accepted else '✗'
            detail = f' {btype}' if btype else ''
            worker_context = f' (worker was {w_task}'
            if w_bldg:
                worker_context += f' building {w_bldg}'
            worker_context += ')'
            print(f'[Day {day:.0f}] {status} {cid}:{wid} → {task}{detail}{worker_context}')

        elif t == 'council_completed':
            cid = entry.get('civ_id', '?')
            issued = entry.get('orders_issued', 0)
            accepted = entry.get('orders_accepted', 0)
            print(f'[Day {day:.0f}] COUNCIL done for {cid}: {issued} orders, {accepted} accepted')

        elif t == 'game_over':
            winner = entry.get('winner', '?')
            reason = entry.get('reason', '?')
            print(f'\n[Day {day:.0f}] GAME OVER — {"Mutual Destruction" if not winner else f"{winner} wins!"} ({reason})')

    print()
    print('=== END ===')


if __name__ == '__main__':
    if len(sys.argv) > 1:
        path = sys.argv[1]
        if not os.path.exists(path):
            print(f'File not found: {path}')
            sys.exit(1)
        read_timeline(path)
    else:
        # Find the latest session log
        if not os.path.isdir(SESSION_DIR):
            print(f'Session directory not found: {SESSION_DIR}')
            print('Run the simulation first to generate session logs.')
            sys.exit(1)
        files = sorted([f for f in os.listdir(SESSION_DIR) if f.endswith('.jsonl')])
        if not files:
            print('No session logs found.')
            sys.exit(1)
        latest = os.path.join(SESSION_DIR, files[-1])
        print(f'Reading latest session: {latest}')
        read_timeline(latest)