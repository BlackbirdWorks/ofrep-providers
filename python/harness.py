"""What the suite needs from its environment (see the contract in the README of the repository): the relay, and the
scenarios of SCENARIOS_DIR."""

import json
import os
from pathlib import Path
from types import SimpleNamespace

SCENARIOS_DIR = Path(os.environ.get("SCENARIOS_DIR") or "/scenarios")
API_KEY = os.environ.get("RELAY_API_KEY", "")

SCENARIO_FIELDS = {
    "name", "flag", "context", "status", "body", "bulk", "absent", "metadata", "absentMetadata", "source", "basis",
}


def checked_scenarios():
    """The scenarios of scenarios.json; a field this runner does not know is an error."""
    scenarios = json.loads((SCENARIOS_DIR / "scenarios.json").read_text())["scenarios"]
    for scenario in scenarios:
        unknown = set(scenario) - SCENARIO_FIELDS
        if unknown:
            raise ValueError(f"scenario {scenario['name']}: unknown field {sorted(unknown)}")
    return scenarios


def start_fixture_relay():
    """The relay under test, which the caller runs."""
    return SimpleNamespace(url=os.environ["RELAY_URL"].rstrip("/"), stop=lambda: None)
