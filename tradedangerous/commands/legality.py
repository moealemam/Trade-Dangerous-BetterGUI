"""What --legal-only and --legal-strict mean, shared by run, direct and sell."""

from __future__ import annotations

import typing

from tradedangerous.db import legality

from .exceptions import CommandLineError

if typing.TYPE_CHECKING:
    from sqlalchemy.orm import Session

    from .commandenv import CommandEnv

GET_DATA = "Get it with: trade import -P spansh -O legality"


def requested_mode(cmdenv: CommandEnv, session: Session) -> legality.Mode | None:
    """The filter to apply, given what was asked and what the database knows."""
    strict = getattr(cmdenv, "legalStrict", False)
    if not strict and not getattr(cmdenv, "legalOnly", False):
        return None
    if legality.has_data(session):
        return "strict" if strict else "known"
    if strict:
        # Every station is unknown, so this would leave nothing at all.
        raise CommandLineError(
            "--legal-strict needs to know what stations prohibit, and there "
            f"is no legality data yet. {GET_DATA}"
        )
    cmdenv.NOTE(
        "There is no legality data yet, so --legal-only leaves nothing out. {}",
        GET_DATA,
    )
    return None


def excluded_text(count: int, cmdenv: CommandEnv) -> str:
    noun = "trade was" if count == 1 else "trades were"
    # Strict mode also drops stations nobody has reported on.
    why = "illegal or unknown" if getattr(cmdenv, "legalStrict", False) else "illegal"
    return f"{count:n} {why} {noun} left out."
