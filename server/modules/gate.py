"""Asking the owner before a module does anything outward: the maintenance agent's own approval gate, with the
approval bound to the exact payload (recipient, part, fields...).

    aid = gate.request("parts", "A", "ask_quote", {"dealer": "D1", "part": "B-42"}, "Ask D1 for a price?")
    ...the owner's numbered reply decides it...
    gate.run(aid, payload)     # ApprovalRequired unless THIS payload was approved; checked again when sent

A question about a case uses that case; one about the factory (a permission, a scheme draft) gets its own scope,
mod:<module>:<factory>:<n>, which is never looked up as a case.
"""

from typing import Any

from server.maint.agent import payload_sha

SCOPE = "mod:"


def is_scope(case_id: str | None) -> bool:
    return bool(case_id) and str(case_id).startswith(SCOPE)


class Gate:
    def __init__(self, registry: Any) -> None:
        self.r = registry

    def request(self, module: str, factory: str, kind: str, payload: dict[str, Any], summary: str,
                case_id: str | None = None, amount: tuple[int, int] | None = None) -> str:  # fmt: skip
        """kind: the action's kind (or, for a permission that sends nothing, its approval kind)."""
        s = self.r.store
        with self.r.lock:
            scope = case_id
            if scope is None:
                base = f"{SCOPE}{module}:{factory}:"
                n = s.db.execute(
                    "SELECT COUNT(*) FROM approvals WHERE case_id LIKE ?", (base + "%",)
                ).fetchone()[0]
                scope = f"{base}{n + 1}"
            aid = f"{scope}:{kind}" if case_id is None else f"{scope}:{kind}:{payload_sha(kind, payload)[:8]}"
            s.request_approval(aid, scope, self.r.gate_kind(kind), summary, amount,
                               payload_sha=payload_sha(kind, payload))  # fmt: skip
            s.log(
                f"module:{module}",
                "approval_requested",
                None if case_id is None else case_id,
                approval=aid,
                kind=kind,
            )
        return aid

    def run(self, approval_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        with self.r.lock:
            a = self.r.store.approval(approval_id)
            if a is None:
                raise KeyError(approval_id)
            kind = approval_id[len(a["case_id"]) + 1 :].split(":")[0]
            return self.r.brain.agent.act(a["case_id"], kind, payload_sha(kind, payload)[:12], payload)
