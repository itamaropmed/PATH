from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

from .errors import BudgetExpired


@dataclass
class Budget:
    deadline: float
    workers: int = 1
    cancelled: threading.Event = field(default_factory=threading.Event)

    @classmethod
    def seconds(cls, seconds: float, workers: int = 1, cancelled=None):
        return cls(time.monotonic() + max(0, seconds), workers, cancelled or threading.Event())

    @property
    def remaining(self) -> float:
        return 0.0 if self.cancelled.is_set() else max(0.0, self.deadline - time.monotonic())

    @property
    def expired(self) -> bool:
        return self.remaining <= 0

    def check(self):
        if self.expired:
            raise BudgetExpired("cancelled" if self.cancelled.is_set() else "deadline")

    def child(self, seconds: float):
        return Budget(min(self.deadline, time.monotonic() + max(0, seconds)), self.workers, self.cancelled)
