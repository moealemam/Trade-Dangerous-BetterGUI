"""The running job: what it is doing, how far along it is, for how long."""

from __future__ import annotations

from dataclasses import dataclass, field
import time

from tradedangerous.misc.progress import ProgressEvent


def duration_text(seconds: float) -> str:
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f'{seconds}s'
    minutes, seconds = divmod(seconds, 60)
    if minutes < 60:
        return f'{minutes}m {seconds:02d}s'
    hours, minutes = divmod(minutes, 60)
    return f'{hours}h {minutes:02d}m'


@dataclass(slots=True)
class Job:
    """One running command and its latest progress reading."""

    command: str
    event: ProgressEvent | None = None
    started: float = field(default_factory=time.monotonic)
    # Where the current step began, for its rate and time remaining.
    _step: str = ''
    _step_started: float = 0.0
    _step_value: float = 0.0

    def update(self, event: ProgressEvent | None) -> None:
        if event is None:
            return
        # A counted step is known by its total: the planner rewords its label
        # at every hop of the same search. One that went backwards is new.
        step = f'of {event.total}' if event.total else event.label
        if step != self._step or event.value < self._step_value:
            self._step = step
            self._step_started = time.monotonic()
            self._step_value = event.value
        self.event = event

    @property
    def elapsed(self) -> float:
        return time.monotonic() - self.started

    @property
    def fraction(self) -> float | None:
        """0 to 1, or None when the amount of work isn't known."""
        event = self.event
        if event is None or not event.total:
            return None
        done = event.value
        if event.detail_total:
            # Part of the way through the current step.
            done += min(1.0, event.detail_value / event.detail_total)
        return min(1.0, done / event.total)

    @property
    def phase(self) -> str:
        event = self.event
        if event is None:
            return 'Starting'
        if event.total:
            return f'{event.label} · {event.value:,.0f} of {event.total:,.0f}'
        if event.value:
            return f'{event.label} · {event.value:,.0f}'
        return event.label

    @property
    def detail(self) -> str:
        event = self.event
        if event is None or not event.detail:
            return ''
        if event.detail_total:
            return (
                f'{event.detail} · {event.detail_value:,.0f} of '
                f'{event.detail_total:,.0f}'
            )
        if event.detail_value:
            return f'{event.detail} · {event.detail_value:,.0f}'
        return event.detail

    def rate(self) -> float | None:
        """Units per second in this step, once there is enough to go on."""
        if self.event is None:
            return None
        spent = time.monotonic() - self._step_started
        done = self.event.value - self._step_value
        if spent < 2 or done <= 0:
            return None
        return done / spent

    def remaining(self) -> float | None:
        """Estimated seconds left in this step."""
        rate = self.rate()
        if rate is None or not self.event.total:
            return None
        return max(0.0, self.event.total - self.event.value) / rate

    def timing_text(self) -> str:
        text = f'{duration_text(self.elapsed)} elapsed'
        remaining = self.remaining()
        if remaining is not None:
            text += f' · about {duration_text(remaining)} left'
        return text
