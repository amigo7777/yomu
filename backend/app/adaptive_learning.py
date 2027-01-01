"""Conservative daily workload policy; FSRS remains the only scheduler."""
from dataclasses import dataclass
from typing import Literal

MIN_RECALL_ATTEMPTS = 10

Pace = Literal["cautious", "consolidate", "steady", "expand"]
Action = Literal["review", "new", "goal_met", "new_limit", "nothing_due", "empty"]


@dataclass(frozen=True)
class Workload:
    pace: Pace
    action: Action
    new_daily_limit: int
    planned_reviews: int
    planned_new: int
    remaining_answers: int


def choose_workload(*, goal: int, answers_today: int, new_today: int,
                    repeat_attempts: int, recalled: int, due_reviews: int,
                    due_new: int, total: int) -> Workload:
    """Plan a snapshot in answer events (not unique cards or minutes).

    Initial attempts are excluded from recall evidence. A missed answer is
    Rating.Again (Hard is a recalled but difficult answer). Thresholds are
    product heuristics, not a calibrated measure of language proficiency.
    """
    if repeat_attempts < MIN_RECALL_ATTEMPTS:
        pace, ceiling = "cautious", 2
    elif recalled * 10 < repeat_attempts * 7:
        pace, ceiling = "consolidate", 0
    elif recalled * 100 >= repeat_attempts * 85:
        pace, ceiling = "expand", 8
    else:
        pace, ceiling = "steady", 4
    new_daily_limit = min(ceiling, goal // 4)
    remaining = max(0, goal - answers_today)
    planned_reviews = min(due_reviews, remaining)
    planned_new = min(due_new, max(0, new_daily_limit - new_today),
                      remaining - planned_reviews)
    if not remaining:
        action = "goal_met"
    elif planned_reviews:
        action = "review"
    elif planned_new:
        action = "new"
    elif due_new:
        action = "new_limit"
    elif not total:
        action = "empty"
    else:
        action = "nothing_due"
    return Workload(pace, action, new_daily_limit, planned_reviews, planned_new, remaining)
