from __future__ import annotations
from contextlib import contextmanager
from dataclasses import dataclass
import typing

from rich.progress import (
        Progress as RichProgress,
        TaskID,
        ProgressColumn,
        BarColumn, DownloadColumn, MofNCompleteColumn, SpinnerColumn,
        TaskProgressColumn, TextColumn, TimeElapsedColumn, TimeRemainingColumn,
        TransferSpeedColumn
)


if typing.TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from typing import Optional, Type  # noqa


@dataclass(frozen=True)
class ProgressEvent:
    """ One progress reading, for front-ends that draw their own bars.
        A total of None means the amount of work isn't known. """
    label: str
    value: float = 0
    total: float | None = None
    detail: str | None = None
    detail_value: float = 0
    detail_total: float | None = None


# When set, every Progress reports here instead of drawing a terminal bar.
_observer: Optional[Callable[[ProgressEvent], None]] = None


def set_observer(observer: Optional[Callable[[ProgressEvent], None]]) -> None:
    """ Route progress to a callback (None restores terminal bars).
        Process-wide: meant for a worker process that runs one command. """
    global _observer
    _observer = observer


class _ObservedTask:
    """ A sub-task row tracked for an observer. """
    def __init__(self, description: str, total: Optional[float]):
        self.description = description
        self.total = total
        self.value: float = 0


class BarStyle:
    """ Base class for Progress bar style types. """
    def __init__(self, width: int = 10, prefix: Optional[str] = None, *, add_columns: Optional[Iterable[ProgressColumn]]):
        self.columns = [SpinnerColumn(), TextColumn("[progress.description]{task.description}"), BarColumn(bar_width=width)]
        if add_columns:
            self.columns.extend(add_columns)


class CountingBar(BarStyle):
    """ Creates a progress bar that is counting M/N items to completion. """
    def __init__(self, width: int = 10, prefix: Optional[str] = None):
        my_columns = [MofNCompleteColumn(), TimeElapsedColumn()]
        super().__init__(width, prefix, add_columns=my_columns)


class DefaultBar(BarStyle):
    """ Creates a simple default progress bar with a percentage and time elapsed. """
    def __init__(self, width: int = 10, prefix: Optional[str] = None):
        my_columns = [TaskProgressColumn(), TimeElapsedColumn()]
        super().__init__(width, prefix, add_columns=my_columns)


class LongRunningCountBar(BarStyle):
    """ Creates a progress bar that is counting M/N items to completion with a time-remaining counter """
    def __init__(self, width: int = 10, prefix: Optional[str] = None):
        my_columns = [MofNCompleteColumn(), TimeElapsedColumn(), TimeRemainingColumn()]
        super().__init__(width, prefix, add_columns=my_columns)


class ElapsedBar(BarStyle):
    """ Creates a progress bar that is just showing something will take time. """
    def __init__(self, width: int = 10, prefix: Optional[str] = None):
        my_columns = [TimeElapsedColumn()]
        super().__init__(width, prefix, add_columns=my_columns)


class TransferBar(BarStyle):
    """ Creates a progress bar representing a data transfer, which shows the amount of
        data transferred, speed, and estimated time remaining. """
    def __init__(self, width: int = 16, prefix: Optional[str] = None):
        my_columns = [DownloadColumn(), TransferSpeedColumn(), TimeRemainingColumn()]
        super().__init__(width, prefix, add_columns=my_columns)


class Progress:
    """
    Facade around the rich Progress bar system to help transition away from
    TD's original basic progress bar implementation.
    """
    def __init__(self,
                 max_value: Optional[float] = None,
                 width: Optional[int] = None,
                 start: float = 0,
                 prefix: Optional[str] = None,
                 label: Optional[str] = None,
                 *,
                 style: Optional[Type[BarStyle]] = None,  # pylint:disable=deprecated-typing-alias
                 show: bool = True,
                 ) -> None:
        """
            :param max_value: Last value we can reach (100%).
            :param width:     How wide to make the bar itself.
            :param start:     Override initial value to non-zero.
            :param prefix:    Text to print between the spinner and the bar.
            :param style:     Bar-style factory to use for styling.
            :param show:      If False, disables the bar entirely.
        """
        self.show = bool(show)
        self._observer = _observer
        if self._observer is not None:
            # The observer draws its own bars, whatever `show` says.
            self.show = False
            self.max_value = max_value
            self.value = start
            self.label = label or prefix or "Working..."
            self._tasks: list[_ObservedTask] = []
            self._report()
            return
        if not show:
            return
        
        if style is None:
            style = DefaultBar
        
        self.max_value = 0 if max_value is None else max(max_value, start)
        self.value = start
        self.prefix = prefix or ""
        self.label = label or "Working..."
        self.width = width or 25
        # The 'Progress' itself is a view for displaying the progress of tasks. So we construct it
        # and then create a task for our job.
        style_instance = style(width=self.width, prefix=self.prefix)
        self.progress = RichProgress(
            # What fields to display.
            *style_instance.columns,
            # Hide it once it's finished, update it for us, 4x a second
            transient=True, auto_refresh=True, refresh_per_second=5
        )
        
        # Now we add an actual task to track progress on.
        self.task = self.progress.add_task(self.label, total=max_value, start=True)
        if self.value:
            self.progress.update(self.task, advance=self.value)
        
        # And show the task tracker.
        self.progress.start()
    
    def _report(self) -> None:
        """ Send the current reading to the observer. """
        total = self.max_value or None
        if total is not None:
            total = max(total, self.value)
        task = self._tasks[-1] if self._tasks else None
        self._observer(ProgressEvent(
            label=self.label,
            value=self.value,
            total=total,
            detail=task.description if task else None,
            detail_value=task.value if task else 0,
            detail_total=task.total if task else None,
        ))
    
    def __enter__(self):
        """ Context manager.
            
            Example use:
                
                import time
                import tradedangerous.progress
                
                # Progress(max_value=100, width=32, style=progress.CountingBar)
                with progress.Progress(100, 32, style=progress.CountingBar) as prog:
                    for i in range(100):
                        prog.increment(1)
                        time.sleep(3)
        """
        return self
    
    def __exit__(self, *args, **kwargs):
        self.clear()
    
    def increment(self, value: Optional[float] = None, description: Optional[str] = None, *, progress: Optional[float] = None) -> None:
        """
        Increase the progress of the bar by a given amount.
        
        :param value:  How much to increase the progress by.
        :param description: If set, replaces the task description.
        :param progress: Instead of increasing by value, set the absolute progress to this.
        """
        if self._observer is not None:
            if description:
                self.label = description
            if value:
                self.value += value
            elif progress is not None:
                self.value = progress
            self._report()
            return
        if not self.show:
            return
        if description:
            self.prefix = description
            self.progress.update(self.task, description=description, refresh=True)
        
        bump = False
        if not value and progress is not None and self.value != progress:
            self.value = progress
            bump = True
        elif value:
            self.value += value              # Update our internal count
            bump = True
        
        if self.value >= self.max_value:  # Did we go past the end? Increase the end.
            self.max_value += value * 2
            self.progress.update(self.task, description=self.prefix or self.label, total=self.max_value)
            bump = True
        
        if bump and self.max_value > 0:
            self.progress.update(self.task, description=self.prefix or self.label, completed=self.value)
    
    def clear(self) -> None:
        """ Remove the current progress bar, if any. """
        # These two shouldn't happen separately, but incase someone tinkers, test each
        # separately and shut them down.
        if not self.show:
            return
        
        if self.task:
            self.progress.remove_task(self.task)
            self.task = None
        
        if self.progress:
            self.progress.stop()
            self.progress = None
    
    @contextmanager
    def sub_task(self, description: str, max_value: Optional[int] = None, width: int = 25):
        if self._observer is not None:
            observed = self.open_subtask(description, max_value)
            try:
                yield observed
            finally:
                self.close_subtask(observed)
            return
        if not self.show:
            yield
            return
        task = self.progress.add_task(description, total=max_value, start=True, width=width)
        try:
            yield task
        finally:
            self.progress.remove_task(task)
    
    def update_task(self, task: TaskID, advance: float | int, description: Optional[str] = None):
        if self._observer is not None:
            if task is not None:
                task.value += advance
                if description:
                    task.description = description
                self._report()
            return
        if self.show:
            self.progress.update(task, advance=advance, description=description)

    def open_subtask(self, description: str, max_value: Optional[int] = None) -> Optional[TaskID]:
        """Add a sub-task row beneath the main bar and return its id.

        The non-context-manager companion to sub_task(), for a sub-task that
        brackets a loop the surrounding code cannot easily indent. Returns None
        when the bar is disabled, so the paired update_task / close_subtask
        calls stay safe no-ops.
        """
        if self._observer is not None:
            observed = _ObservedTask(description, max_value)
            self._tasks.append(observed)
            self._report()
            return observed
        if not self.show:
            return None
        return self.progress.add_task(description, total=max_value, start=True)

    def close_subtask(self, task: Optional[TaskID]) -> None:
        """Remove a sub-task row opened with open_subtask."""
        if self._observer is not None:
            if task in self._tasks:
                self._tasks.remove(task)
            return
        if self.show and task is not None:
            self.progress.remove_task(task)
