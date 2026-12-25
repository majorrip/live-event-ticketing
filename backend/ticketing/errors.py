"""Problems the customer can act on. The API turns them into JSON; nothing else raises 4xx."""

from collections.abc import Sequence

from .seat_rules import Violation


class Problem(Exception):
    status = 400
    code = "INVALID"

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        status: int | None = None,
        violations: Sequence[Violation] = (),
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code or self.code
        self.status = status or self.status
        self.violations = list(violations)


class Conflict(Problem):
    status = 409
    code = "CONFLICT"


class RuleBroken(Problem):
    status = 422
    code = "RULES"
