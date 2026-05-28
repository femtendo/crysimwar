"""
Profile Loader for Emergent.
Loads faction personality profiles from .txt files in the profiles/ directory.
Parses structured profile data into CharacterProfile dataclass instances.
"""

import os
from typing import List, Optional

from server.state_types import CharacterProfile

DEFAULT_PROFILES_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'profiles'
)

REQUIRED_FIELDS = [
    'name', 'civ_name', 'color', 'ideology',
    'personality', 'ethics', 'strategic_bias', 'opening_statement'
]

OPTIONAL_FIELDS = [
    'strategic_floor',
]


def _parse_profile_text(text: str) -> dict:
    """Parse profile .txt content into a dict of field -> value strings.

    Rules:
    - Lines matching 'key = value' start a new field (key must be in REQUIRED_FIELDS).
    - Continuation lines (leading whitespace) are appended to the previous value
      with a single space separator.
    - Empty lines are ignored.
    """
    fields: dict = {}
    current_key: Optional[str] = None

    for line in text.splitlines():
        stripped = line.strip()

        # Skip empty lines
        if not stripped:
            continue

        # Check if this is a new key = value line
        if '=' in line:
            eq_index = line.index('=')
            potential_key = line[:eq_index].strip()

            if potential_key in REQUIRED_FIELDS or potential_key in OPTIONAL_FIELDS:
                value = line[eq_index + 1:].strip()
                fields[potential_key] = value
                current_key = potential_key
                continue

        # Continuation line: starts with whitespace and we have a current key
        if current_key and line[0:1] in (' ', '\t'):
            continuation = stripped
            if continuation:
                if fields[current_key]:
                    fields[current_key] += ' ' + continuation
                else:
                    fields[current_key] = continuation

    return fields


def load_profile(filepath: str) -> CharacterProfile:
    """Load a single profile from a .txt file.

    Args:
        filepath: Absolute or relative path to a profile .txt file.

    Returns:
        CharacterProfile dataclass instance.

    Raises:
        FileNotFoundError: If the file does not exist.
        ValueError: If required fields are missing.
    """
    with open(filepath, 'r', encoding='utf-8') as f:
        text = f.read()

    fields = _parse_profile_text(text)

    # Validate all required fields are present
    missing = [f for f in REQUIRED_FIELDS if f not in fields]
    if missing:
        raise ValueError(
            f"Profile '{filepath}' is missing required fields: {', '.join(missing)}"
        )

    return CharacterProfile(
        name=fields['name'],
        civ_name=fields['civ_name'],
        color=fields['color'],
        ideology=fields['ideology'],
        personality=fields['personality'],
        ethics=fields['ethics'],
        strategic_bias=fields['strategic_bias'],
        opening_statement=fields['opening_statement'],
        strategic_floor=fields.get('strategic_floor', ''),
    )


def list_profiles(profiles_dir: str = None) -> List[dict]:
    """List all available profiles in the profiles/ directory.

    Returns list of dicts with summary info:
        [{'filename': 'iron_dominion.txt', 'name': 'The Iron Chancellor',
          'civ_name': 'The Dominion', 'color': 'red'}, ...]

    Used by the frontend for the NEW GAME dropdown.
    """
    if profiles_dir is None:
        profiles_dir = DEFAULT_PROFILES_DIR

    results = []

    if not os.path.isdir(profiles_dir):
        return results

    for fname in sorted(os.listdir(profiles_dir)):
        if not fname.endswith('.txt'):
            continue
        filepath = os.path.join(profiles_dir, fname)
        try:
            profile = load_profile(filepath)
            results.append({
                'filename': fname,
                'name': profile.name,
                'civ_name': profile.civ_name,
                'color': profile.color,
            })
        except (ValueError, FileNotFoundError):
            # Skip malformed profiles silently in listing
            continue

    return results


def load_all_profiles(profiles_dir: str = None) -> List[CharacterProfile]:
    """Load all profiles from the profiles/ directory.

    Returns list of CharacterProfile objects.
    """
    if profiles_dir is None:
        profiles_dir = DEFAULT_PROFILES_DIR

    profiles = []

    if not os.path.isdir(profiles_dir):
        return profiles

    for fname in sorted(os.listdir(profiles_dir)):
        if not fname.endswith('.txt'):
            continue
        filepath = os.path.join(profiles_dir, fname)
        try:
            profiles.append(load_profile(filepath))
        except (ValueError, FileNotFoundError):
            continue

    return profiles


def get_profile_by_filename(filename: str, profiles_dir: str = None) -> Optional[CharacterProfile]:
    """Load a specific profile by filename (e.g. 'iron_dominion.txt').

    Returns None if the file doesn't exist or is malformed.
    """
    if profiles_dir is None:
        profiles_dir = DEFAULT_PROFILES_DIR

    filepath = os.path.join(profiles_dir, filename)

    if not os.path.isfile(filepath):
        return None

    try:
        return load_profile(filepath)
    except (ValueError, FileNotFoundError):
        return None
