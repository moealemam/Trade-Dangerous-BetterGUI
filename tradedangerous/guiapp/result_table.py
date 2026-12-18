"""The one table every tool's results are shown in.

A tool only declares its columns. Each column's ``priority`` says when it may
drop out as space shrinks, and its ``role`` says where it goes on a card, so
the same markup is a full table, a trimmed table or a list of cards. The
switch is pure CSS (``.td-rt`` in themes.css), measured on the table itself.

All rows stay on the server, which filters, sorts and pages them: a Local
search around Sol finds tens of thousands of stations, far more than a browser
wants to hold.
"""

from __future__ import annotations

import csv
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
import io
from typing import Any, Literal, NamedTuple, Protocol

from nicegui import ui

from .entities import Entity
from .formats import age_level, age_text, table_credits

PAGE_SIZE = 50

Kind = Literal[
    'text', 'number', 'credits', 'age', 'ly', 'flag', 'entity', 'legality',
]
Role = Literal['title', 'subtitle', 'key', 'detail']
ColumnChoice = Literal['auto', 'show', 'hide']

_FLAGS = {'Y': 'Yes', 'N': 'No', '?': '?'}
# Legal goods need no badge; they are the normal case.
_LEGALITY = {
    'illegal': 'Illegal', 'unknown': 'Legality unknown',
    'black market': 'Illegal, black market',
}


class Shown(NamedTuple):
    """A value whose text says more than the number it sorts by."""

    value: float | None
    text: str


@dataclass(frozen=True, slots=True)
class Column:
    """One column, and how it behaves when there is less room.

    Priority 1 is always visible, 2 needs a medium width and 3 a wide one.
    """

    key: str
    label: str
    kind: Kind = 'text'
    role: Role = 'detail'
    priority: Literal[1, 2, 3] = 2
    hint: str = ''

    @property
    def align(self) -> str:
        return (
            'left' if self.kind in ('text', 'entity', 'flag', 'legality')
            else 'right'
        )


@dataclass(slots=True)
class TableState:
    """What the player did to a table. Kept with its result."""

    query: str = ''
    sort: str | None = None
    descending: bool = False
    page: int = 0


class ResultHost(Protocol):
    """What results need from the page they are on."""

    def view_state(self, key: str, default: Any) -> Any:
        """State kept with the result on screen, created from ``default``."""

    def column_choices(self, table_key: str) -> dict[str, ColumnChoice]:
        """The player's saved choices for a table's columns."""

    def save_column_choices(
        self, table_key: str, choices: dict[str, ColumnChoice],
    ) -> None:
        """Remember them."""

    def open_entity_menu(
        self,
        entities: Sequence[Entity],
        position: Mapping[str, Any],
        row_text: str | None = None,
    ) -> None:
        """Offer what can be done with these, at a point on screen."""

    def start_route(self, route: dict[str, Any]) -> None:
        """Follow a route stop by stop."""

    def show_illegal(self) -> Any:
        """Run the search on screen again with illegal goods let in."""


# -- cells -------------------------------------------------------------------

def cell_text(kind: Kind, value: Any) -> str:
    if value is None or value == '':
        return ''
    if isinstance(value, Shown):
        return value.text
    if isinstance(value, Entity):
        return value.name
    if kind == 'credits':
        return table_credits(value)
    if kind == 'number':
        return f'{value:,.0f}'
    if kind == 'ly':
        return f'{value:,.2f}'
    if kind == 'age':
        return age_text(value)
    if kind == 'legality':
        return _LEGALITY.get(str(value), '')
    if kind == 'flag':
        return _FLAGS.get(str(value), str(value))
    return str(value)


def _full_text(kind: Kind, value: Any) -> str:
    """The exact value behind a shortened one, or ''."""
    if kind == 'credits' and isinstance(value, (int, float)):
        exact = f'{value:,.0f}'
        return f'{exact} cr' if exact != cell_text(kind, value) else ''
    if kind == 'age' and isinstance(value, (int, float)):
        return f'{value:.2f} days old'
    return ''


def _sort_value(value: Any) -> Any:
    """Something comparable within one column; None when there is no value."""
    if isinstance(value, Shown):
        return value.value
    if value is None or value == '':
        return None
    if isinstance(value, (int, float)):
        return value
    return cell_text('text', value).casefold()


def _csv_value(value: Any) -> Any:
    """The raw value, with text that a spreadsheet would run made inert.

    Station names come from other players, and Excel treats a leading '=' as
    a formula even in a CSV file.
    """
    if isinstance(value, Shown):
        value = value.text if value.value is None else value.value
    if isinstance(value, float):
        return round(value, 4)
    if value is None or isinstance(value, int):
        return value
    text = value.name if isinstance(value, Entity) else str(value)
    return f"'{text}" if text[:1] in ('=', '+', '-', '@') else text


# -- the table ---------------------------------------------------------------

_HEADER = """
<q-tr :props="props">
  <q-th auto-width class="td-rt-more"></q-th>
  <q-th v-for="col in props.cols" :key="col.name" :class="col.css"
        :style="{textAlign: col.align}" :aria-sort="col.sorted">
    <button type="button" class="td-rt-head" :title="col.hint"
            @click="$parent.$emit('sortby', col.name)"
    >{{ col.label }}<span v-if="col.arrow" aria-hidden="true"> {{ col.arrow }}</span></button>
  </q-th>
  <q-th auto-width></q-th>
</q-tr>
"""

_BODY = """
<q-tr :props="props" class="td-rt-row"
      @contextmenu.prevent="$parent.$emit('rowmenu', {id: props.row.id, x: $event.clientX, y: $event.clientY})">
  <q-td auto-width class="td-rt-more">
    <q-btn flat round dense size="sm" :icon="props.expand ? 'expand_less' : 'expand_more'"
           :aria-expanded="props.expand ? 'true' : 'false'" aria-label="All details"
           @click="props.expand = !props.expand"></q-btn>
  </q-td>
  <q-td v-for="col in props.cols" :key="col.name" :class="[col.css, props.row.cells[col.name].t ? '' : 'td-rt-blank']"
        :style="{textAlign: col.align}" :data-label="col.label">
    <button v-if="props.row.cells[col.name].e" type="button" class="td-link"
            @click="(e) => { const r = e.currentTarget.getBoundingClientRect(); $parent.$emit('entity', {id: props.row.id, col: col.name, x: r.left, y: r.bottom}); }"
    >{{ props.row.cells[col.name].t }}</button>
    <span v-else :class="props.row.cells[col.name].c" :title="props.row.cells[col.name].f">{{ props.row.cells[col.name].t }}</span>
  </q-td>
  <q-td auto-width class="td-rt-actions">
    <q-btn flat round dense size="sm" icon="more_vert" aria-label="Actions"
           @click="(e) => { const r = e.currentTarget.getBoundingClientRect(); $parent.$emit('rowmenu', {id: props.row.id, x: r.left, y: r.bottom}); }"></q-btn>
  </q-td>
</q-tr>
<q-tr v-if="props.expand" :props="props" class="td-rt-detail" no-hover>
  <q-td colspan="100%">
    <dl>
      <div v-for="(detail, index) in props.row.all" :key="index"><dt>{{ detail.l }}</dt><dd>{{ detail.t || '–' }}</dd></div>
    </dl>
  </q-td>
</q-tr>
"""


class ResultTable:
    """A filterable, sortable table of results."""

    def __init__(
        self,
        key: str,
        columns: Sequence[Column],
        rows: Sequence[Mapping[str, Any]],
        host: ResultHost,
    ) -> None:
        self.key = key
        # A column nobody has a value for is only noise.
        self.columns = [
            column for column in columns
            if any(cell_text(column.kind, row.get(column.key)) for row in rows)
        ]
        self._by_key = {column.key: column for column in self.columns}
        self.rows = rows
        self.host = host
        self.state: TableState = host.view_state(f'table:{key}', TableState())
        self.choices = dict(host.column_choices(key))
        self._haystacks: list[str] | None = None
        # Indexes into rows, after filtering and sorting.
        self.order: list[int] = []
        self._table: Any = None
        self._count: Any = None
        self._pager: Any = None
        self._page_label: Any = None
        self._prev: Any = None
        self._next: Any = None
        self._direction: Any = None
        self._sort_select: Any = None
        self._refreshing = False
        self._arrange()

    # -- data --------------------------------------------------------------

    def _arrange(self) -> None:
        order = list(range(len(self.rows)))
        words = self.state.query.casefold().split()
        if words:
            if self._haystacks is None:
                self._haystacks = [
                    ' '.join(
                        cell_text(column.kind, row.get(column.key))
                        for column in self.columns
                        # "no" would otherwise match nearly every row.
                        if column.kind != 'flag'
                    ).casefold()
                    for row in self.rows
                ]
            order = [
                index for index in order
                if all(word in self._haystacks[index] for word in words)
            ]
        if self.state.sort in self._by_key:
            values = {
                index: _sort_value(self.rows[index].get(self.state.sort))
                for index in order
            }
            known = [index for index in order if values[index] is not None]
            known.sort(key=values.__getitem__, reverse=self.state.descending)
            # Rows with no value go last whichever way it is sorted.
            order = known + [i for i in order if values[i] is None]
        self.order = order
        self.state.page = max(0, min(self.state.page, self.page_count - 1))

    @property
    def page_count(self) -> int:
        return max(1, -(-len(self.order) // PAGE_SIZE))

    def page_rows(self) -> list[dict[str, Any]]:
        start = self.state.page * PAGE_SIZE
        return [
            self._browser_row(index)
            for index in self.order[start:start + PAGE_SIZE]
        ]

    def _browser_row(self, index: int) -> dict[str, Any]:
        row = self.rows[index]
        cells: dict[str, dict[str, Any]] = {}
        details = []
        for column in self.columns:
            value = row.get(column.key)
            text = cell_text(column.kind, value)
            full = _full_text(column.kind, value)
            cell: dict[str, Any] = {'t': text}
            if isinstance(value, Entity):
                cell['e'] = True
            if full:
                cell['f'] = full
            if column.kind == 'age' and isinstance(value, (int, float)):
                cell['c'] = f'td-age td-age-{age_level(value)}'
            if column.kind == 'legality' and text:
                cell['c'] = 'td-badge' + (
                    '' if value == 'unknown' else ' td-badge-illegal'
                )
            cells[column.key] = cell
            details.append({'l': column.label, 't': full or text})
        return {'id': index, 'cells': cells, 'all': details}

    def _wanted_columns(self) -> list[Column]:
        return [
            column for column in self.columns
            if self.choices.get(column.key) != 'hide'
        ]

    def csv_text(self) -> str:
        """The rows as filtered and sorted, on every page, with raw values."""
        columns = self._wanted_columns()
        stream = io.StringIO()
        writer = csv.writer(stream, lineterminator='\r\n')
        writer.writerow([column.label for column in columns])
        for index in self.order:
            writer.writerow([
                _csv_value(self.rows[index].get(column.key))
                for column in columns
            ])
        return stream.getvalue()

    def row_text(self, index: int) -> str:
        row = self.rows[index]
        return '\t'.join(
            cell_text(column.kind, row.get(column.key))
            for column in self._wanted_columns()
        )

    def row_entities(self, index: int) -> list[Entity]:
        row = self.rows[index]
        found = (row.get(column.key) for column in self.columns)
        return list(dict.fromkeys(
            value for value in found if isinstance(value, Entity)
        ))

    # -- widgets -----------------------------------------------------------

    def build(self) -> None:
        with ui.element('div').classes('td-rt').mark(f'table-{self.key}'):
            self._build_toolbar()
            self._table = ui.table(columns=[], rows=[], row_key='id').props(
                'flat wrap-cells'
            )
            self._table.add_slot('header', _HEADER)
            self._table.add_slot('body', _BODY)
            self._table.add_slot(
                'no-data', '<span>Nothing matches this filter.</span>',
            )
            self._table.on('sortby', lambda event: self.sort_by(event.args))
            self._table.on('entity', self._on_entity)
            self._table.on('rowmenu', self._on_row_menu)
            with ui.row().classes(
                'w-full items-center justify-center gap-2 no-wrap'
            ) as self._pager:
                self._prev = ui.button(
                    icon='chevron_left', on_click=lambda: self.turn_page(-1),
                ).props('flat round dense aria-label="Previous page"')
                self._page_label = ui.label('').classes('text-sm')
                self._next = ui.button(
                    icon='chevron_right', on_click=lambda: self.turn_page(1),
                ).props('flat round dense aria-label="Next page"')
        self._refresh()

    def _build_toolbar(self) -> None:
        with ui.element('div').classes('td-rt-toolbar'):
            ui.input(
                placeholder='Filter these results',
                value=self.state.query,
                on_change=lambda event: self.filter_by(event.value),
            ).props(
                'dense outlined clearable debounce=250 '
                'aria-label="Filter these results"'
            ).classes('td-rt-filter').mark(f'filter-{self.key}')
            with ui.element('div').classes('td-rt-sort'):
                self._sort_select = ui.select(
                    {
                        '': 'Original order',
                        **{c.key: c.label for c in self.columns},
                    },
                    value=self.state.sort or '',
                    label='Sort by',
                    on_change=self._on_sort_selected,
                ).props('dense outlined options-dense')
                self._direction = ui.button(
                    icon='arrow_upward', on_click=self._reverse,
                ).props('flat round dense aria-label="Reverse order"')
            self._count = ui.label('').classes('td-rt-count text-sm')
            with ui.button('Columns', icon='view_column').props(
                'flat dense no-caps'
            ).mark(f'columns-{self.key}'), ui.menu():
                self._build_column_chooser()
            ui.button('CSV', icon='download', on_click=self._download).props(
                'flat dense no-caps'
            ).mark(f'csv-{self.key}').tooltip(
                'Save these rows as a spreadsheet file'
            )

    def _build_column_chooser(self) -> None:
        with ui.column().classes('gap-1 p-3'):
            ui.label(
                'Auto shows a column when there is room for it.'
            ).classes('text-sm')
            for column in self.columns:
                with ui.row().classes(
                    'w-full items-center justify-between no-wrap gap-4'
                ):
                    ui.label(column.label)
                    ui.toggle(
                        {'auto': 'Auto', 'show': 'Show', 'hide': 'Hide'},
                        value=self.choices.get(column.key, 'auto'),
                        on_change=lambda event, key=column.key: (
                            self.choose_column(key, event.value)
                        ),
                    ).props('dense no-caps size=sm')

    def _refresh(self) -> None:
        if self._table is None:
            return
        self._refreshing = True
        try:
            self._table.columns = [self._browser_column(c) for c in self.columns]
            self._table.rows = self.page_rows()
            total, shown = len(self.rows), len(self.order)
            noun = 'row' if total == 1 else 'rows'
            self._count.text = (
                f'{total:,} {noun}' if shown == total
                else f'{shown:,} of {total:,} {noun}'
            )
            self._pager.set_visibility(self.page_count > 1)
            self._page_label.text = (
                f'Page {self.state.page + 1:,} of {self.page_count:,}'
            )
            self._prev.set_enabled(self.state.page > 0)
            self._next.set_enabled(self.state.page < self.page_count - 1)
            self._sort_select.value = self.state.sort or ''
            self._direction.set_enabled(self.state.sort is not None)
            self._direction.props(
                'icon=arrow_downward' if self.state.descending
                else 'icon=arrow_upward'
            )
        finally:
            self._refreshing = False

    def _browser_column(self, column: Column) -> dict[str, Any]:
        css = f'td-c-p{column.priority} td-c-{column.role}'
        choice = self.choices.get(column.key)
        if choice:
            css += f' td-c-{choice}'
        result = {
            'name': column.key, 'label': column.label, 'field': column.key,
            'align': column.align, 'css': css, 'hint': column.hint,
        }
        if self.state.sort == column.key:
            descending = self.state.descending
            result['arrow'] = '▼' if descending else '▲'
            result['sorted'] = 'descending' if descending else 'ascending'
        return result

    # -- what the player does ----------------------------------------------

    def filter_by(self, query: str | None) -> None:
        self.state.query = query or ''
        self._rearranged()

    def sort_by(self, key: str) -> None:
        """A click on a heading: up, then down, then the original order."""
        if self.state.sort != key:
            self.state.sort, self.state.descending = key, False
        elif not self.state.descending:
            self.state.descending = True
        else:
            self.state.sort, self.state.descending = None, False
        self._rearranged()

    def _on_sort_selected(self, event: Any) -> None:
        if not self._refreshing:
            self.state.sort = event.value or None
            self.state.descending = False
            self._rearranged()

    def _reverse(self) -> None:
        self.state.descending = not self.state.descending
        self._rearranged()

    def _rearranged(self) -> None:
        self.state.page = 0
        self._arrange()
        self._refresh()

    def turn_page(self, step: int) -> None:
        self.state.page = max(
            0, min(self.state.page + step, self.page_count - 1),
        )
        self._refresh()

    def choose_column(self, key: str, choice: ColumnChoice) -> None:
        if choice == 'auto':
            self.choices.pop(key, None)
        else:
            self.choices[key] = choice
        self.host.save_column_choices(self.key, dict(self.choices))
        self._refresh()

    def _download(self) -> None:
        # The byte-order mark is what makes Excel read the file as UTF-8.
        ui.download.content(
            self.csv_text().encode('utf-8-sig'),
            f'trade-dangerous-{self.key}.csv',
            'text/csv',
        )

    def _on_entity(self, event: Any) -> None:
        value = self.rows[event.args['id']].get(event.args['col'])
        if isinstance(value, Entity):
            self.host.open_entity_menu([value], event.args)

    def _on_row_menu(self, event: Any) -> None:
        index = event.args['id']
        self.host.open_entity_menu(
            self.row_entities(index), event.args, self.row_text(index),
        )
