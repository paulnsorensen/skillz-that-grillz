"""The harness slice: how a run reaches a model. Import only this barrel from outside the slice."""
from skillz_experiments.harness._claude import ClaudeOptions, stop_kind
from skillz_experiments.harness._doctor import doctor, host_report
from skillz_experiments.harness._harness import Configuration, Harness
from skillz_experiments.harness._stops import EnvironmentDiffers
from skillz_experiments.harness._capabilities import run_with
from skillz_experiments.harness._roles import (BUILTIN_ADAPTERS, CONFIGURED_SELECTIONS, NONO_REMOVED, Effort, check_selection,
                                               configured_selection, supporting)
from skillz_experiments.harness._seatbelt import command_profile, seatbelt_environment

__all__ = [
    "Configuration", "Harness", "EnvironmentDiffers", "BUILTIN_ADAPTERS", "CONFIGURED_SELECTIONS", "doctor",
    "host_report", "ClaudeOptions", "Effort", "NONO_REMOVED", "check_selection", "command_profile",
    "configured_selection", "run_with", "seatbelt_environment", "stop_kind", "supporting",
]
