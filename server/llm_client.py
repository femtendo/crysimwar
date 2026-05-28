"""
LLM Client for CrySimWar strategy game.
Handles ALL LLM communication: async calls with aiohttp, response prefilling
for JSON enforcement, retry logic with exponential backoff, and structural
JSON repair for malformed responses.

SUPPORTED PROVIDER: OpenAI-compatible API (DeepSeek v3 via direct API).
"""

import aiohttp
import asyncio
import json
import time
import os
import re
from typing import Optional, Dict, Any
from dotenv import load_dotenv

# Load environment variables from .env
load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), '.env'))

DEFAULT_API_BASE = "https://api.deepseek.com"   # DeepSeek direct API
DEFAULT_API_KEY = os.getenv("DEEPSEEK_API_KEY", "")
LEADER_MODEL = "deepseek-chat"  # v3
GENERAL_MODEL = "deepseek-chat"  # same for now, could use lighter model later


async def call_llm(
    prompt: str,
    model: str = LEADER_MODEL,
    api_base: str = DEFAULT_API_BASE,
    api_key: str = DEFAULT_API_KEY,
    max_tokens: int = 2048,
    response_prefill: str = '{"reasoning": ',
    timeout: float = 15.0,
    retries: int = 1,
) -> Optional[str]:
    """
    Make an async LLM call with response prefilling.

    Args:
        prompt: The full system+user prompt
        model: Model name
        api_base: API base URL
        api_key: API key
        max_tokens: Max response tokens
        response_prefill: Text prepended to assistant response (JSON enforcement)
        timeout: Request timeout in seconds
        retries: Number of retry attempts (0 = no retry)

    Returns:
        Raw text response string, or None if all attempts failed.
    """
    async def _call_llm_impl() -> Optional[str]:
        url = f"{api_base}/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json"
        }

        messages = [
            {"role": "system", "content": "You are the leader of a civilization in a strategy game. Respond ONLY with valid JSON."},
            {"role": "user", "content": prompt}
        ]

        body = {
            "model": model,
            "messages": messages,
            "max_tokens": max_tokens,
            "temperature": 0.7,
        }

        # Response prefill for JSON enforcement
        if response_prefill:
            body["response_format"] = {"type": "text"}  # not json_object to allow prefill
            # Include JSON instruction in system prompt with prefill hint
            if not any("Respond in JSON" in m["content"] for m in messages):
                messages[0]["content"] += "\n\nRespond ONLY with valid JSON. Begin with: " + response_prefill

        for attempt in range(retries + 1):
            start_time = time.time()
            try:
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as session:
                    async with session.post(url, headers=headers, json=body) as resp:
                        if resp.status == 200:
                            data = await resp.json()
                            content = data["choices"][0]["message"]["content"]
                            # If prefill was used, prepend it if response doesn't start with JSON
                            if response_prefill and not content.strip().startswith("{"):
                                content = response_prefill + content
                            return content
                        elif resp.status == 429:
                            # Rate limit — exponential backoff
                            await asyncio.sleep(2 ** attempt)
                            continue
                        elif resp.status >= 500:
                            # Server error — retry with delay
                            if attempt < retries:
                                await asyncio.sleep(1)
                                continue
                            return None
                        else:
                            # Non-retryable error (4xx other than 429)
                            return None
            except (aiohttp.ClientError, asyncio.TimeoutError):
                if attempt < retries:
                    await asyncio.sleep(1)
                    continue
                return None  # connection failed

        return None

    # Outer timeout guard — prevents DNS/TCP hangs from blocking indefinitely
    try:
        return await asyncio.wait_for(_call_llm_impl(), timeout=timeout + 5.0)
    except asyncio.TimeoutError:
        return None


async def call_llm_with_audit(
    prompt: str,
    call_id: str,
    sim_day: int,
    civ: str,
    agent: str,
    agent_id: str,
    trigger: str,
    model: str = LEADER_MODEL,
    provider: str = "deepseek",
    **kwargs,
) -> Dict[str, Any]:
    """
    Make an LLM call and return both the result and an audit-ready log entry.
    Convenience wrapper combining call_llm with AuditLogger.create_entry.
    """
    from server.audit_logger import AuditLogger

    start_time = time.time()
    result = await call_llm(prompt, model=model, **kwargs)
    latency_ms = int((time.time() - start_time) * 1000)

    logger = AuditLogger()
    entry = logger.create_entry(
        call_id=call_id,
        sim_day=sim_day,
        civ=civ,
        agent=agent,
        agent_id=agent_id,
        trigger=trigger,
        model=model,
        provider=provider,
        prompt_text=prompt,
        response_raw=result,
        latency_ms=latency_ms,
    )

    # Try to parse and validate
    if result:
        parsed = repair_json(result)
        if parsed:
            entry["response_parsed"] = parsed
            entry["parse_status"] = "ok"
        else:
            entry["parse_status"] = "repair_failed"
            entry["parse_error"] = "Could not parse response as JSON"
    else:
        entry["parse_status"] = "no_response"
        entry["parse_error"] = "LLM call returned None"

    logger.log_call(entry)
    return {"raw": result, "parsed": entry.get("response_parsed"), "entry": entry}


def repair_json(raw: str) -> Optional[dict]:
    """
    Attempt structural repair on malformed JSON.
    Strategies:
        1. Extract first complete JSON object (find { ... } boundaries)
        2. Remove markdown code fences if present
        3. Balance braces
        4. Strip trailing commas before } or ]
        5. Extract just the reasoning field as minimal recovery

    Returns parsed dict or None if unrepairable.
    """
    if not raw:
        return None

    text = raw.strip()

    # Strategy 1: Remove markdown code fences if present
    if text.startswith("```"):
        lines = text.split('\n')
        text = '\n'.join(lines[1:])
        if text.endswith("```"):
            text = text[:-3]
        text = text.strip()

    # Strategy 2: Find first { and last }
    start = text.find('{')
    end = text.rfind('}')
    if start >= 0 and end > start:
        candidate = text[start:end + 1]
    else:
        candidate = text

    # Strategy 3: Balance braces
    while candidate.count('{') > candidate.count('}'):
        candidate += '}'

    # Strategy 4: Try parsing as-is
    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        pass

    # Strategy 5: Strip trailing commas before } or ]
    cleaned = re.sub(r',\s*([}\]])', r'\1', candidate)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        pass

    # Strategy 6: Try extracting just the reasoning (minimal recovery)
    m = re.search(r'"reasoning"\s*:\s*"([^"]*?)"', text)
    if m:
        return {"reasoning": m.group(1)}

    return None  # unrepairable


def parse_leader_response(raw: str) -> Optional[dict]:
    """
    Parse and validate a Leader LLM response.
    Leader responses must contain at minimum a "reasoning" field.
    """
    result = repair_json(raw)
    if result is None:
        return None

    # Validate required fields
    if "reasoning" not in result:
        return None

    return result


def parse_general_response(raw: str) -> Optional[dict]:
    """
    Parse and validate a General LLM response.
    General responses must contain at minimum a "reasoning" field.
    """
    result = repair_json(raw)
    if result is None:
        return None

    if "reasoning" not in result:
        return None

    return result


# Non-existent resource names that LLMs sometimes hallucinate
NONEXISTENT_RESOURCES = {'copper', 'tin', 'ore', 'coal', 'lumber', 'wheat', 'iron ore', 'gold ore'}


def flag_hallucinations(text: str) -> list:
    """Scan text for references to non-existent game resources.
    Returns list of hallucinated resource names found.
    Uses word-boundary matching to avoid false positives
    (e.g. 'ore' in 'more' or 'core')."""
    import re
    found = []
    text_lower = text.lower()
    for nr in NONEXISTENT_RESOURCES:
        pattern = r'\b' + re.escape(nr) + r'\b'
        if re.search(pattern, text_lower):
            found.append(nr)
    return found
