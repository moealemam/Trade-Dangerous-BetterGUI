"""Import only what each station prohibits, from Spansh's station dump.

For players whose prices come from elsewhere (eddblink carries no legality).
Nothing but the legality tables is written, so their market data stays as is.

The dump is several gigabytes, so it is never stored: one thread downloads and
unpacks it while this one parses and saves. A dropped connection resumes where
it stopped, and work already saved stays saved if the import is cancelled.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
import json
from pathlib import Path
import queue
import re
import threading
import time
import typing
import urllib.error
import urllib.request
import zlib

from tradedangerous import TradeException
from tradedangerous.db import legality
from tradedangerous.db.orm_models import Station
from tradedangerous.db.utils import parse_ts
from tradedangerous.misc.progress import ElapsedBar, Progress

from sqlalchemy import select

if typing.TYPE_CHECKING:
    from tradedangerous import TradeEnv
    from tradedangerous.tradeorm import TradeORM

FULL_URL = 'https://downloads.spansh.co.uk/galaxy_stations.json.gz'
# Only systems that changed in the last day. About a quarter of the size.
RECENT_URL = 'https://downloads.spansh.co.uk/galaxy_1day.json.gz'

_MIB = 1024 * 1024
_RETRIES = 8
_SAVE_EVERY = 2000
# Long flat lists we never read. Cutting them out before parsing is most of
# what makes this fast: they are the bulk of every line.
_UNREAD = re.compile(rb'"(commodities|modules|ships)":\[[^\[\]]*\]')


class Source:
    """The dump as unpacked lines, read ahead on a thread of its own."""

    def __init__(self, location: str) -> None:
        self.location = location
        self.total = 0  # bytes to read; 0 until known
        self.read = 0
        self._lines: queue.Queue[list[bytes] | BaseException | None] = (
            queue.Queue(maxsize=32)
        )
        self._stopped = threading.Event()
        self._thread = threading.Thread(
            target=self._run, name='spansh-legality', daemon=True,
        )

    def lines(self) -> Iterator[bytes]:
        self._thread.start()
        try:
            while True:
                batch = self._lines.get()
                if batch is None:
                    return
                if isinstance(batch, BaseException):
                    raise batch
                yield from batch
        finally:
            self._stopped.set()

    def _put(self, value: list[bytes] | BaseException | None) -> bool:
        """Hand over a batch; False once nobody is reading."""
        while not self._stopped.is_set():
            try:
                self._lines.put(value, timeout=0.5)
                return True
            except queue.Full:
                continue
        return False

    def _run(self) -> None:
        try:
            chunks = (
                self._download() if '://' in self.location else self._file()
            )
            tail = b''
            for chunk in _unpack(chunks):
                *whole, tail = (tail + chunk).split(b'\n')
                if whole and not self._put(whole):
                    return
            if tail:
                self._put([tail])
            self._put(None)
        except BaseException as exc:  # noqa: BLE001 - raised again by lines()
            self._put(exc)

    def _file(self) -> Iterator[bytes]:
        path = Path(self.location)
        self.total = path.stat().st_size
        with path.open('rb') as stream:
            while chunk := stream.read(_MIB):
                self.read += len(chunk)
                yield chunk

    def _download(self) -> Iterator[bytes]:
        version = None
        failures = 0
        while True:
            headers = {
                'User-Agent': 'TradeDangerous', 'Accept-Encoding': 'identity',
            }
            if self.read:
                headers['Range'] = f'bytes={self.read}-'
            before = self.read
            try:
                request = urllib.request.Request(self.location, headers=headers)
                with urllib.request.urlopen(request, timeout=60) as response:
                    modified = response.headers.get('Last-Modified')
                    if self.read and (
                        response.status != 206 or modified != version
                    ):
                        raise TradeException(
                            'Spansh published a new file during the download. '
                            'What was read so far is saved; run the import '
                            'again for the rest.'
                        )
                    version = modified
                    length = int(response.headers.get('Content-Length') or 0)
                    self.total = self.read + length if length else 0
                    while chunk := response.read(_MIB):
                        self.read += len(chunk)
                        yield chunk
                if not self.total or self.read >= self.total:
                    return
                raise ConnectionError('The connection closed early.')
            except urllib.error.HTTPError:
                raise
            except OSError as exc:
                failures = 1 if self.read > before else failures + 1
                if failures > _RETRIES or self._stopped.wait(2 ** failures):
                    raise TradeException(
                        f'The download from Spansh kept failing: {exc}'
                    ) from exc


def _unpack(chunks: Iterable[bytes]) -> Iterator[bytes]:
    unpacker = None
    for index, chunk in enumerate(chunks):
        if index == 0 and chunk[:2] == b'\x1f\x8b':
            unpacker = zlib.decompressobj(16 + zlib.MAX_WBITS)
        yield unpacker.decompress(chunk) if unpacker else chunk
    if unpacker is not None and not unpacker.eof:
        raise TradeException('The Spansh file is incomplete.')


def _systems(line: bytes) -> list[dict[str, typing.Any]]:
    """The systems on one line of the dump (it writes one per line)."""
    text = line.strip().rstrip(b',')
    if b'"prohibitedCommodities"' not in text:
        return []
    if not text.startswith(b'['):
        text = b'[' + text
    if not text.endswith(b']'):
        text += b']'
    try:
        return json.loads(_UNREAD.sub(rb'"\1":[]', text))
    except ValueError:
        # A bracket inside a name would confuse the shortcut above.
        return json.loads(text)


def _stations(system: dict[str, typing.Any]) -> Iterator[dict[str, typing.Any]]:
    yield from system.get('stations') or ()
    for body in system.get('bodies') or ():
        yield from body.get('stations') or ()


def read_rules(
    lines: Iterable[bytes],
    known_stations: typing.Container[int],
    names: legality.ItemNames,
) -> Iterator[legality.StationRules | None]:
    """Each known station's rules; None after a line, so callers can breathe."""
    for line in lines:
        try:
            systems = _systems(line)
        except ValueError as exc:
            raise TradeException(
                'The Spansh file is not in the expected format (one system '
                'per line).'
            ) from exc
        for system in systems:
            for station in _stations(system):
                market = station.get('market') or {}
                prohibited = market.get('prohibitedCommodities')
                modified = parse_ts(market.get('updateTime'))
                station_id = station.get('id')
                if (
                    not isinstance(prohibited, list) or modified is None
                    or station_id not in known_stations
                ):
                    continue
                yield legality.StationRules(
                    int(station_id), modified, names.match(prohibited),
                )
        yield None


def import_legality(tdb: TradeORM, tdenv: TradeEnv, location: str) -> int:
    """Stream the dump into the legality tables. Returns stations updated."""
    monitor = getattr(tdenv, 'import_monitor', None)
    legality.ensure_schema(tdb.engine)
    source = Source(location)
    started = time.monotonic()
    last_shown = 0.0
    seen = saved = shown = 0
    pending: list[legality.StationRules] = []
    with tdb.session_maker() as session, Progress(
        label='Legality', style=ElapsedBar,
    ) as bar:
        known = frozenset(session.scalars(select(Station.station_id)))
        if not known:
            raise TradeException(
                'There are no stations in the database yet. Import market '
                'data first, then add legality.'
            )
        names = legality.ItemNames(session)
        session.rollback()  # don't hold a read transaction for the whole run
        tdenv.NOTE('Reading prohibited goods from {}', location)

        def save() -> None:
            nonlocal saved
            saved += legality.store(session, pending)
            session.commit()
            pending.clear()

        def show() -> None:
            nonlocal shown
            done, total = source.read // _MIB, source.total // _MIB
            bar.increment(
                done - shown,
                description=f'Legality: {done:,} of {total:,} MB'
                if total else f'Legality: {done:,} MB',
            )
            shown = done
            if monitor is not None:
                monitor.set_parent_progress(
                    'Downloading and reading (MB)', done, total or None,
                )
                monitor.set_status(f'{saved:,} stations updated so far')

        if monitor is not None:
            monitor.set_status('Connecting to Spansh...')
        for rules in read_rules(source.lines(), known, names):
            if rules is not None:
                seen += 1
                pending.append(rules)
                continue
            if len(pending) >= _SAVE_EVERY:
                save()
            now = time.monotonic()
            if now - last_shown >= 0.5:
                last_shown = now
                if monitor is not None and monitor.stop_requested():
                    raise TradeException('Import stopped by user.')
                show()
        save()
        show()
    unmatched = names.unmatched_text()
    if unmatched:
        tdenv.NOTE('Prohibited goods not in the item list: {}', unmatched)
    tdenv.NOTE(
        'Legality read for {:,} stations, {:,} updated, in {:.0f}s.',
        seen, saved, time.monotonic() - started,
    )
    return saved
