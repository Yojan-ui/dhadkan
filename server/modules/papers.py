"""Warranty and insurance papers (server/coverage.py, server/docs_api.py), as a module. Wrapped, not moved."""

from typing import Any

from server import docs_api

from .base import Module


class PapersModule(Module):
    name = "papers"

    def __init__(self, registry: Any) -> None:
        self.r = registry

    def router(self) -> Any:
        return docs_api.router(self.r.brain.live)
