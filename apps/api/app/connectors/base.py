from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Generic, TypeVar


T = TypeVar("T")


class Connector(ABC, Generic[T]):
    @abstractmethod
    def fetch(self) -> T:
        """Return normalized data from an external source."""
