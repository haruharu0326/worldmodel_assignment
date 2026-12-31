"""Host-only registration API. The CPU worker does not import this package."""
from .repository import register

__all__ = ["register"]
