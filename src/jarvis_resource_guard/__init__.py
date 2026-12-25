"""Offline, observation-based resource admission."""
from .types import Snapshot, Gpu, Disk, ValidationError
from .policy import Decision, Policy, Phase, parse_policy, evaluate
__version__ = "0.1.0"
__all__ = ["Snapshot", "Gpu", "Disk", "ValidationError", "Decision", "Policy",
           "Phase", "parse_policy", "evaluate"]
