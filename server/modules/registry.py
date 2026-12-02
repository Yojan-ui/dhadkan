"""Loads the add-on modules and wires them into the planner, the maintenance agent, the events and the routes.

A module that is refused or fails to load is reported (GET /api/modules, audit module_failed) and skipped;
the alarms, the planner and every other module keep working. DHADKAN_MODULES_OFF=name,name switches some off.
"""

import re
from collections.abc import Callable, Iterable
from datetime import datetime
from typing import Any

from fastapi import APIRouter, FastAPI

from server.maint.tools import Unavailable
from server.notify import env
from server.planner.events import TYPES
from server.planner.tools import TOOL_NAMES

from . import say
from .base import CONTROL_WORDS, LABELS, Action, Intent, Module, ModuleError, Tool
from .gate import Gate
from .replies import Replies

CORE_KINDS = ("notify", "book_job", "order_part")
CORE_GATES = ("booking", "purchase", "production_stop")
NAME = re.compile(r"[a-z][a-z0-9_]{1,30}")
CREATE = re.compile(r"CREATE (?:UNIQUE )?(?:TABLE|INDEX|VIEW) IF NOT EXISTS (\w+)", re.I)


class Registry:
    def __init__(self, brain: Any) -> None:
        self.brain, self.store, self.lock = brain, brain.store, brain.lock
        self.modules: dict[str, Module] = {}
        self.status: dict[str, dict[str, Any]] = {}
        self._tools: dict[str, Tool] = {}
        self._actions: dict[str, Action] = {}
        self._intents: list[Intent] = []
        self.gate = Gate(self)
        self.replies = Replies(self)
        brain.planner.modules = self
        brain.bus.listen("daily_tick", lambda ev: self._daily())

    @property
    def alerts(self) -> Any:
        return self.brain.live.alerts

    @property
    def consent(self) -> Any:
        m = self.modules.get("consent")
        return m.core if m is not None else None  # type: ignore[attr-defined]

    # ------------------------------------------------------------------ loading
    def load(self, makers: Iterable[Callable[[], Module]]) -> None:
        off = {x.strip() for x in (env.get("DHADKAN_MODULES_OFF") or "").split(",") if x.strip()}
        for make in makers:
            m = None
            try:
                m = make()
                if m.name in off:
                    self.status[m.name] = {"status": "off", "why": "DHADKAN_MODULES_OFF"}
                    continue
                self.add(m)
            except Exception as e:  # reported; nothing else stops
                name = getattr(m, "name", None) or getattr(make, "__name__", "?")
                self.status[name] = {"status": "failed", "why": f"{type(e).__name__}: {e}"[:200]}
                self.store.log("system", "module_failed", None, module=name, error=type(e).__name__)

    def check(self, m: Module) -> None:
        """Everything a module may not do, before anything of it is installed."""
        if not NAME.fullmatch(m.name) or m.name in self.modules:
            raise ModuleError(f"name {m.name!r} is not valid or is taken")
        if m.label not in LABELS:
            raise ModuleError(f"label must be one of {LABELS}")
        for stmt in (s.strip() for s in m.schema().split(";")):
            if stmt and not ((c := CREATE.match(stmt)) and c.group(1).startswith(f"mod_{m.name}_")):
                raise ModuleError(f"schema: only CREATE ... IF NOT EXISTS mod_{m.name}_*: {stmt[:50]}")
        seen: set[str] = set()
        for t in m.tools():
            self._name("tool", t.spec["name"], {*TOOL_NAMES, *self._tools, *seen})
            seen.add(t.spec["name"])
        for i in m.intents():
            if i.name in {x.name for x in self._intents}:
                raise ModuleError(f"owner words {i.name!r} are taken")
        gates = {a.gate for a in self._actions.values()}
        for a in m.actions():
            self._name("action", a.kind, {*CORE_KINDS, *self._actions, *seen})
            if not a.gate or a.gate in CORE_GATES or a.gate in gates:
                raise ModuleError(f"action {a.kind!r} needs its own approval kind, not {a.gate!r}")
            seen.add(a.kind)
            gates.add(a.gate)
        for type_ in m.events():
            if not NAME.fullmatch(type_):
                raise ModuleError(f"event {type_!r} is not a valid name")
            if type_ not in TYPES and type_ in self.brain.bus.types:
                raise ModuleError(f"event {type_!r} is another module's")

    @staticmethod
    def _name(what: str, name: str, taken: set[str]) -> None:
        if not NAME.fullmatch(name) or name in taken:
            raise ModuleError(f"{what} {name!r} is not valid or is taken")
        if any(w in name for w in CONTROL_WORDS):
            raise ModuleError(f"{what} {name!r} is named like a machine control")

    def add(self, m: Module) -> None:
        self.check(m)
        with self.lock:
            if m.schema():
                self.store.db.executescript(m.schema())
            self._tools |= {t.spec["name"]: t for t in m.tools()}
            self._intents += m.intents()
            for a in m.actions():
                self._actions[a.kind] = a
                self.brain.agent.gated[a.kind] = a.gate
                self.brain.agent.bound.add(a.kind)
            for type_, fn in m.events().items():
                self.brain.bus.listen(type_, fn)
            self.modules[m.name] = m
            self.status[m.name] = {"status": "on"}

    def install_routes(self, app: FastAPI) -> None:
        """After every core route exists: a module's route may not shadow one."""
        app.include_router(self._router())
        have = {
            (p, x)
            for r in app.routes
            for p in [getattr(r, "path", "")]
            for x in getattr(r, "methods", None) or ()
        }
        for name, m in list(self.modules.items()):
            router = m.router()
            if router is None:
                continue
            new = {(r.path, x) for r in router.routes for x in r.methods}
            if new & have or not all(p.startswith("/api/") for p, _ in new):
                self.status[name] = {"status": "failed", "why": f"route taken: {sorted(new & have)[:2]}"}
                continue
            app.include_router(router)
            have |= new

    # ------------------------------------------------------------------ what the rest of the server asks
    def tool(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def tool_specs(self) -> list[dict[str, Any]]:
        return [t.spec for t in self._tools.values()]

    def action_kinds(self) -> list[str]:
        return list(self._actions)

    def gate_kind(self, kind: str) -> str:
        a = self._actions.get(kind)
        return a.gate if a else kind

    def action_of_gate(self, gate: str) -> str:
        return next((a.kind for a in self._actions.values() if a.gate == gate), gate)

    def intents(self) -> list[Intent]:
        return list(self._intents)

    def send(self, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
        """The transport for a module's action (after the approval gate). An unknown kind is never "done"."""
        a = self._actions.get(kind)
        if a is None:
            raise Unavailable(f"nothing here can send {kind!r}")
        return a.send(payload)

    def lang(self, factory: str) -> str:
        from server import diagnosis

        lang = env.get(f"DHADKAN_LANG_{factory}") or self.brain.c.factories[factory]["language"]
        return lang if lang in diagnosis.LANGS else "en"

    def say(self, module: str, key: str, lang: str, sources: list[Any], options: Iterable[int] = (),
            text: str | None = None, **values: Any) -> str:  # fmt: skip
        """One owner message: a template, filled in and grounded. A text with an amount, date, number or part that
        is not in `sources` is replaced by a plain line and logged (the text itself is not)."""
        out = say.render(module, key, lang, **values) if text is None else text
        v = say.validate(out, sources, options)
        if v["ok"]:
            return out
        self.store.log("system", "module_text_refused", None, module=module, key=key,
                       found=len(v["problems"]), kinds=sorted({p["kind"] for p in v["problems"]}))  # fmt: skip
        return say.render("replies", "plain", lang)

    # ------------------------------------------------------------------ every day, and the routes
    def _daily(self) -> None:
        now: datetime = self.brain.c.now()
        for name, m in self.modules.items():
            try:
                m.daily(now)
            except Exception as e:
                self.store.log(
                    "system", "module_failed", None, module=name, at="daily", error=type(e).__name__
                )

    def listing(self) -> list[dict[str, Any]]:
        names = [*self.modules, *(n for n in self.status if n not in self.modules)]
        out = []
        for n in names:
            m = self.modules.get(n)
            out.append({"name": n, "title": say.table(n).get("title") or {"en": n}, **self.status[n],
                        "label": m.label if m else None, "version": m.version if m else None,
                        "screens": m.screens() if m else []})  # fmt: skip
        return out

    def _router(self) -> APIRouter:
        r = APIRouter(prefix="/api/modules")

        @r.get("")
        def modules() -> dict[str, Any]:
            return {"modules": self.listing(), "text": {k: say.table("consent")[k] for k in say.SCREEN_KEYS}}

        return r
