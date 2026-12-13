"""Exact monotonic minimum-cost alignment over bounded transitions."""
from collections.abc import Callable
from dataclasses import dataclass
import math


@dataclass(frozen=True, slots=True)
class Step:
    i: int
    j: int
    a: int
    b: int
    cost: float


class DynamicProgrammingAligner:
    def __init__(self, max_group_size: int = 4):
        if max_group_size < 1:
            raise ValueError("max_group_size must be positive")
        self.k = max_group_size

    def align(self, n: int, m: int,
              cost: Callable[[int, int, int, int], float]) -> tuple[Step, ...]:
        if n < 0 or m < 0:
            raise ValueError("Negative sequence size")
        transitions = [(a, b) for a in range(1, self.k+1)
                       for b in range(1, self.k+1)] + [(1, 0), (0, 1)]
        transitions.sort(key=lambda ab: (sum(ab), abs(ab[0]-ab[1]), ab))
        dp = [[math.inf]*(m+1) for _ in range(n+1)]
        prev = {}
        dp[0][0] = 0.0
        for i in range(n+1):
            for j in range(m+1):
                for a, b in transitions:
                    if i+a > n or j+b > m:
                        continue
                    c = float(cost(i, j, a, b))
                    if not math.isfinite(c) or c < 0:
                        raise ValueError("Transition cost must be finite and nonnegative")
                    candidate = dp[i][j] + c
                    if candidate < dp[i+a][j+b]:
                        dp[i+a][j+b] = candidate
                        prev[i+a, j+b] = Step(i, j, a, b, c)
        path = []
        while n or m:
            step = prev[n, m]
            path.append(step)
            n, m = step.i, step.j
        return tuple(reversed(path))
