"""Failure diagnosis and targeted, allow-listed patching."""

from .classifier import classify_failure, classify_failures
from .patcher import apply_patch, propose_patches

__all__ = ["apply_patch", "classify_failure", "classify_failures", "propose_patches"]
