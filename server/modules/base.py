"""What a module is. A module adds tools, events, owner words, outward actions, routes and screens; it moves
nothing that works.

    class Khata(Module):
        name, label = "khata", "LIVE"
        def schema(self): return "CREATE TABLE IF NOT EXISTS mod_khata_entries (...);"

Rules the registry enforces when a module is added:
  * its tables are called mod_<name>_*; its names (tools, events, owner words, actions) are new;
  * no tool or action is named like a machine control;
  * every outward action has its own approval kind: nothing leaves without the owner's numbered reply;
  * its data is labelled LIVE, DEMO, MOCK or SYNTHETIC.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

LABELS = ("LIVE", "DEMO", "MOCK", "SYNTHETIC")
CONTROL_WORDS = ("stop", "shut", "halt", "off", "control", "mode", "speed", "power", "trip")


class ModuleError(ValueError):
    """A module the registry will not load, and why."""


@dataclass(frozen=True)
class Tool:
    """A planner tool. run(toolbox, **args) -> dict; `outward` names the arguments that reach a person: they are
    grounded and reviewed by the Guardian like the planner's own messages."""

    spec: dict[str, Any]
    run: Callable[..., dict[str, Any]]
    outward: tuple[str, ...] = ()


@dataclass(frozen=True)
class Action:
    """Something that leaves the factory. `gate` is its own approval kind; send(payload) -> result raises
    ToolError (try again later) or Unavailable (a definite no), like server/maint/tools.Transport."""

    kind: str
    gate: str
    send: Callable[[dict[str, Any]], dict[str, Any]]


@dataclass(frozen=True)
class Intent:
    """Words from an owner that are not an answer. match(text) -> details or None; run(Said) -> the reply."""

    name: str
    match: Callable[[str], dict[str, Any] | None]
    run: Callable[["Said"], str | None]


@dataclass(frozen=True)
class Said:
    factories: tuple[str, ...]  # every factory this phone is the owner of
    lang: str
    text: str
    details: dict[str, Any]


class Module:
    name = ""
    version = "1"
    label = "LIVE"

    def schema(self) -> str:
        return ""

    def tools(self) -> list[Tool]:
        return []

    def events(self) -> dict[str, Callable[[Any], Any]]:
        """Event type -> listener. Types the planner does not know become this module's own."""
        return {}

    def intents(self) -> list[Intent]:
        return []

    def actions(self) -> list[Action]:
        return []

    def router(self) -> Any:
        return None

    def screens(self) -> list[dict[str, str]]:
        return []

    def daily(self, now: datetime) -> None:
        """Once per factory day."""

    def answered(self, question: dict[str, Any], option: dict[str, Any]) -> str | None:
        """The owner answered one of this module's questions. Returns a reply, or None for the usual one."""
        return None
