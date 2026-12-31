"""Registry of systems the runner can score."""

import importlib
from collections.abc import Callable

from core.schemas import Action, CaseInput, Recommendation, System


class SystemUnavailable(Exception):
    pass


class FixedAction:
    """Gives every case the same action and reports no findings."""

    def __init__(self, name: str, action: Action):
        self.name = name
        self.action = action

    def review(self, case: CaseInput) -> Recommendation:
        return Recommendation(case_id=case.id, action=self.action)


def _lazy(module: str, cls: str) -> Callable[[], System]:
    """Import only when the system is requested, so one broken system cannot block the others."""

    def build() -> System:
        try:
            factory = getattr(importlib.import_module(module), cls)
        except (ImportError, AttributeError) as exc:
            raise SystemUnavailable(f"cannot import {module}:{cls} ({exc})") from exc
        return factory()

    return build


SYSTEMS: dict[str, Callable[[], System]] = {
    "approve_everything": lambda: FixedAction("approve_everything", Action.APPROVE),
    "refuse_everything": lambda: FixedAction("refuse_everything", Action.REFUSE),
    "rules_only": _lazy("rules.system", "RulesOnlySystem"),
}


def get_system(name: str) -> System:
    if name not in SYSTEMS:
        raise SystemUnavailable(f"unknown system '{name}'; choose from {', '.join(SYSTEMS)}")
    return SYSTEMS[name]()
