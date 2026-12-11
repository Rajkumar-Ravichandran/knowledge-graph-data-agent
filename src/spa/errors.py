"""Exception types. Each one tells the agent (or the person) what to do next."""

from __future__ import annotations


class SpaError(Exception):
    pass


class UnsafeSQLError(SpaError):
    """The SQL is not a single read-only query."""


class ContractViolation(SpaError):
    """The SQL breaks a rule stated in the knowledge graph (for example a missing filter)."""

    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("; ".join(errors))


class QueryTimeout(SpaError):
    pass


class QueryResultTooLarge(SpaError):
    """A query exceeded the maximum number of rows the local backend can return safely."""


class BackendNotConfigured(SpaError):
    """The selected warehouse backend has no implementation or no credentials."""


class ResolutionError(SpaError):
    """A question could not be mapped to knowledge graph nodes."""
