"""Set up and test the Lyzr Agent Studio agent that writes Dhadkan's WhatsApp alerts (server/lyzr.py).

    python -m tools.lyzr_agent show      # name, role, goal and instructions to paste into Studio by hand
    python -m tools.lyzr_agent create    # create the agent with LYZR_API_KEY and save LYZR_AGENT_ID to .env
    python -m tools.lyzr_agent ping      # one test alert through the agent and Dhadkan's number check

`make lyzr-setup` / `.\\dev.ps1 lyzr-setup` runs create then ping.
"""

import argparse
import re
import sys

from edge.config import ROOT
from server import lyzr, wa_agent
from server.notify import env


def show() -> None:
    print(
        f"Name:         {lyzr.AGENT_NAME}\nRole:         {lyzr.AGENT_ROLE}\nGoal:         {lyzr.AGENT_GOAL}\n"
    )
    print("Instructions:\n" + lyzr.AGENT_INSTRUCTIONS)
    print(
        "\nModel: any (gpt-4o-mini is cheap and good at Indian languages). Temperature 0.2. No tools needed."
    )


def save_env(key: str, value: str) -> None:
    path = ROOT / ".env"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    line = f"{key}={value}"
    if re.search(rf"^{key}=.*$", text, re.M):
        text = re.sub(rf"^{key}=.*$", line, text, flags=re.M)
    else:
        text = text.rstrip("\n") + ("\n" if text else "") + line + "\n"
    path.write_text(text, encoding="utf-8")
    env._dotenv.cache_clear()


def create(a: argparse.Namespace) -> int:
    if not env.get("LYZR_API_KEY"):
        print("LYZR_API_KEY is not set: add it to .env (Studio, top right: API keys) and run again.")
        return 2
    if env.get("LYZR_AGENT_ID") and not a.force:
        print(f"LYZR_AGENT_ID is already {env.get('LYZR_AGENT_ID')}; --force makes a new agent.")
        return 0
    try:
        aid = lyzr.create_agent(a.provider, a.model, a.credential)
    except Exception as e:
        body = getattr(e, "read", lambda: b"")().decode("utf-8", "replace")[:300]
        print(f"Could not create the agent ({type(e).__name__}: {e} {body}).")
        print("Create it in Studio instead (Create Agent -> Agent) with the text below, then put its id in .env "
              "as LYZR_AGENT_ID.\n")  # fmt: skip
        show()
        return 1
    save_env("LYZR_AGENT_ID", aid)
    print(f"Created '{lyzr.AGENT_NAME}' in Lyzr Studio: LYZR_AGENT_ID={aid} (saved to .env)")
    return 0


def ping() -> int:
    if not lyzr.configured():
        print("Lyzr is off: set LYZR_API_KEY and LYZR_AGENT_ID in .env (and DHADKAN_LYZR not 0).")
        return 2
    facts = {"health": {"time_left": "2-5 days to the maintenance threshold (estimate)", "summary": "alarm at 140% of alarm"},
             "diagnosis": {"fault": "bearing_wear", "part": "bearing 6204", "fix_now_inr_incl_labour": [315, 680],
                           "breakdown_total_inr": 18500, "warranty": "none"}}  # fmt: skip
    task = ("TEST (demo data). Machine Loom 4 (Shed A) reached stage 'repair_soon'. Write the owner's message in "
            f"Hindi (Roman script), under {wa_agent.OWNER_LIMIT} characters, ending with exactly: {wa_agent.OPTIONS}")  # fmt: skip
    msg = f"TASK: {task}\nOnly write for these roles: ['owner'].\nFACTS: {facts}"
    try:
        text = lyzr.chat(msg)
    except Exception as e:
        body = getattr(e, "read", lambda: b"")().decode("utf-8", "replace")[:300]
        print(f"Lyzr call failed: {type(e).__name__}: {e} {body}")
        return 1
    owner = lyzr.parse_messages(text).get("owner")
    print("Agent replied:\n" + text + "\n")
    if not owner:
        print(
            'No {"owner": ...} JSON in the reply: check the agent\'s instructions (python -m tools.lyzr_agent show).'
        )
        return 1
    problem = wa_agent.check("owner", owner, f"Loom 4 4 {facts} 1 2 3 700", {"owner"})
    print("Dhadkan's check: " + (f"REFUSED ({problem}); the live flow would ask the agent to rewrite once" if problem
                                 else "passed; this is what the owner would get"))  # fmt: skip
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("show")
    c = sub.add_parser("create")
    c.add_argument("--provider", default="OpenAI")
    c.add_argument("--model", default="gpt-4o-mini")
    c.add_argument("--credential", default="lyzr_openai", help="Studio's built-in key for the provider")
    c.add_argument("--force", action="store_true")
    sub.add_parser("ping")
    sub.add_parser("setup", help="create, then ping")
    a = p.parse_args(argv)
    if a.cmd == "show":
        show()
        return 0
    if a.cmd == "ping":
        return ping()
    if a.cmd == "setup":
        a.provider, a.model, a.credential, a.force = "OpenAI", "gpt-4o-mini", "lyzr_openai", False
        rc = create(a)
        return rc if rc else ping()
    return create(a)


if __name__ == "__main__":
    sys.exit(main())
