"""Lyzr Agent Studio (studio.lyzr.ai): an optional hosted agent that writes Dhadkan's WhatsApp alerts.

Off unless LYZR_API_KEY and LYZR_AGENT_ID are both set (DHADKAN_LYZR=0 turns it off again). When on,
server/wa_agent.py gathers the facts in code (health, diagnosis, mechanic, part stock), sends them to the
Lyzr agent, and puts every message the agent writes through the same check() as the Claude path: a number
no tool returned, an owner text over 700 characters or one without the 1 / 2 / 3 line is refused and sent
back to the agent once to rewrite. Whatever is still missing goes out as the faults.yaml template. Nothing
here can book, buy or stop anything. The planner (server/planner) stays on local Granite and never calls this.

Settings (.env):
    LYZR_API_KEY     the key from Studio (top right: API keys); sent as the x-api-key header
    LYZR_AGENT_ID    the agent's id (Agent Registry -> the agent -> API, or `python -m tools.lyzr_agent create`)
    LYZR_API_URL     [https://agent-prod.studio.lyzr.ai]
    LYZR_USER_ID     [dhadkan]  the user_id Lyzr logs the calls under
    LYZR_TIMEOUT_S   [60]
"""

import json
import re
import urllib.error
import urllib.request
import uuid
from typing import Any

from .notify import env

NAME = "lyzr"
DEFAULT_URL = "https://agent-prod.studio.lyzr.ai"

# What the Studio agent should be told (also used by tools/lyzr_agent.py when it creates the agent).
AGENT_NAME = "Dhadkan Alert Writer"
AGENT_ROLE = "Maintenance alert writer for small Indian factories (powerlooms, flour mills, pump sets)."
AGENT_GOAL = (
    "Turn a machine's health and diagnosis facts into short WhatsApp messages for the factory owner and "
    "supervisor, in the owner's own language, so the owner can decide in one tap."
)
AGENT_INSTRUCTIONS = """You are Dhadkan, a maintenance agent for small Indian factories.
You get a JSON block of FACTS (machine health, diagnosis, mechanic, part stock) and a TASK.
Rules:
- Use ONLY facts from the FACTS block. Never invent prices, part numbers, days or phone numbers.
  Every number you write must appear in the FACTS.
- Write to owners in their language, spoken style, short, no jargon.
- Any action that costs money or stops a machine needs the owner's '1' first; you only ask.
- If the facts are unclear, say so plainly.
- Reply with JSON only, no prose and no code fence: {"owner": "...", "supervisor": "..."}, one key per role
  you were asked for.
- If you are told a message was refused, rewrite only that message and reply with the same JSON shape."""


def api_url() -> str:
    return (env.get("LYZR_API_URL") or DEFAULT_URL).rstrip("/")


def configured() -> bool:
    return bool(env.get("LYZR_API_KEY") and env.get("LYZR_AGENT_ID")) and env.get("DHADKAN_LYZR") != "0"


def _post(path: str, body: dict[str, Any], timeout: float) -> Any:
    req = urllib.request.Request(
        api_url() + path,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-api-key": env.get("LYZR_API_KEY") or ""},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read().decode("utf-8")
    try:
        return json.loads(raw)
    except ValueError:
        return raw


def reply_text(out: Any) -> str:
    """The agent's text from a Lyzr chat response ({"response": "..."} today; tolerant of nesting)."""
    if isinstance(out, str):
        return out
    if isinstance(out, dict):
        for k in ("response", "message", "output", "content", "text"):
            v = out.get(k)
            if isinstance(v, str):
                return v
            if isinstance(v, dict):
                got = reply_text(v)
                if got:
                    return got
    return ""


def chat(message: str, session_id: str | None = None, agent_id: str | None = None) -> str:
    """One message to the Lyzr agent; the same session_id keeps the conversation. Raises OSError on failure."""
    agent_id = agent_id or env.get("LYZR_AGENT_ID") or ""
    session_id = session_id or f"{agent_id}-{uuid.uuid4().hex[:12]}"
    timeout = float(env.get("LYZR_TIMEOUT_S") or 60)
    body = {"user_id": env.get("LYZR_USER_ID") or "dhadkan", "agent_id": agent_id,
            "session_id": session_id, "message": message}  # fmt: skip
    try:
        out = _post("/v3/inference/chat/", body, timeout)
    except urllib.error.HTTPError as e:
        if e.code not in (404, 405):
            raise
        # newer Studio builds: the agent id in the path
        out = _post(f"/v3/agent/{agent_id}/chat", {"message": message, "session_id": session_id}, timeout)
    text = reply_text(out)
    if not text:
        raise OSError(f"Lyzr returned no text: {str(out)[:200]}")
    return text


def parse_messages(text: str) -> dict[str, str]:
    """{"owner": ..., "supervisor": ...} from the agent's reply, even with a code fence or a line around it."""
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return {}
    try:
        got = json.loads(m.group(0))
    except ValueError:
        return {}
    return (
        {str(k).lower(): str(v) for k, v in got.items() if isinstance(v, str) and v.strip()}
        if isinstance(got, dict)
        else {}
    )


def create_agent(provider_id: str = "OpenAI", model: str = "gpt-4o-mini",
                 llm_credential_id: str = "lyzr_openai") -> str:  # fmt: skip
    """Create the Dhadkan agent in the key's Studio account; returns its agent_id. Raises on failure."""
    body = {"name": AGENT_NAME, "description": "Writes Dhadkan's WhatsApp breakdown alerts from verified facts.",
            "agent_role": AGENT_ROLE, "agent_goal": AGENT_GOAL, "agent_instructions": AGENT_INSTRUCTIONS,
            "provider_id": provider_id, "model": model, "llm_credential_id": llm_credential_id,
            "temperature": 0.2, "top_p": 0.9, "features": [], "tools": [], "store_messages": True}  # fmt: skip
    out = _post("/v3/agents/", body, timeout=60)
    aid = out.get("agent_id") if isinstance(out, dict) else None
    if not aid:
        raise OSError(f"Lyzr did not return an agent_id: {str(out)[:300]}")
    return str(aid)
