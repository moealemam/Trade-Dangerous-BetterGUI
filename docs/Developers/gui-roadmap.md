# GUI Roadmap: make the CLI unnecessary

Goal: every Trade Dangerous trading tool is usable from the GUI in a modern,
task-oriented way, and nothing a player needs day to day requires `trade.py`.

## 1. Where we are today

The GUI (`tradedangerous/guiapp`, NiceGUI + pywebview, ~12k lines) is already
far past "import commander details":

| Area | State |
|---|---|
| Commands wired | run, buy, sell, trade (labelled "Direct"), local, market, nav, olddata, import, settings |
| Not wired | `export`, `buildcache`; `direct` only reachable via its `trade` alias |
| Layout | One page. Command dropdown in top bar; left 27% permanently holds commander + ship profile; right pane toggles **Input / Results / Diagnostics**, so form and results are never visible together |
| Execution | `TdExecutor` builds argv (`td_exec_commands.py`) and runs the command in a spawned process; `run` results are snapshotted to structured routes, others to tables, fallback raw text |
| Extras | autocomplete, via/avoid pickers, run checklist page, journal import of commander/ship, first-run DB init, themes |
| Progress | **Import only**, and only as text labels ("label: 3/12") plus a log, with no bar. Every other command shows only "Status: Running" in the top bar: no bar, spinner or elapsed time. The `run` planner already drives a rich progress bar in the CLI (`misc/progress.py`, via `--progress`), but nothing passes it through to the GUI |
| Notifications | `ui.notify` toasts are scattered through the code for local actions (profile saved, invalid integer, copied, already running), and their styling is inconsistent. **A command finishing or failing raises no notification.** The result silently replaces pane state, and an error appears only as a label in the pane or under Diagnostics |
| Debt | `shell.py` (1.6k lines) and `run_view.py` (1.7k) mix layout, state and command logic; each command hand-codes its form, validation and argv builder |

The main problems are structure and flow (navigation, results next to
inputs, linking results to further actions), plus a few coverage gaps. Basic
functionality is already there.

### Phase 0 baseline findings (2026-12-18)

Screenshots of every tool at 1080×1920 and 1920×1080 are kept locally in
`gui-baseline/`. That folder is git-ignored because it shows the commander's
details. The problems found, all fixed in Phase 1:

- [x] At 1080 px wide, the commander/ship pane is about 290 px wide. "Import from
  Journal" is truncated, the Reserved Capacity field is cut off, and the
  **Delete profile button is off-screen**.
- [x] On every tool, about 55–60% of the window height is empty below the form.
  Nothing uses the vertical space.
- [x] Import: the options grid overflows the right edge. Its third column is
  clipped.
- [x] Import and Settings hide the Input/Results/Diagnostics toggle, so the top
  bar jumps between tools.
- [x] Tooltips stay on screen after the dropdown closes, and they overlap the
  fields.
- [x] Each tool's run button ("Execute Run", "Execute Buy") sits mid-page under
  the form. Its position changes from tool to tool, and nothing marks it as the
  primary action.
- [x] In landscape, the left pane takes up about 30% of the width all the time,
  even on tools that ignore ship data (Market, Settings).
- [x] Choosing a tool takes two clicks (open the dropdown, then pick). There is no
  keyboard path, because arrow keys and Enter don't select an option.

## 2. Design principles

1. **Task first, command second.** Name pages after what the player wants
   ("Plan a trade route", "Where can I sell X?"), with the CLI name as a subtitle.
2. **Inputs and results side by side.** Results update below or beside a form that
   stays put. Re-running doesn't lose context.
3. **Every result is a starting point.** A system, station or commodity in any table
   can be clicked: view market, find nearby, sell here, set as origin, avoid, copy name.
4. **Sensible defaults, progressive disclosure.** The common options are visible.
   Everything else sits in an "Advanced" section, with help text taken from argparse.
5. **The player's context is ambient.** The current ship, location and credits sit
   in the header and pre-fill forms. They don't take up a third of the screen.
6. **Data freshness is always visible.** Show the age of market data and a
   one-click update.
7. **Never leave the player guessing.** Every action gives visible feedback: it
   has started, how far along it is, it has finished (and what was found), or it
   has failed (and what to do about it).
8. **Portrait is a primary layout.** A portrait monitor (for example 1080×1920
   or 1440×2560, often a second screen beside the game) is a target to design for,
   not a fallback. The layout adapts to the window's **width**. Orientation is never
   detected, so a narrow landscape window gets the same good layout. Vertical space
   is the resource to use. Horizontal space is the limit to respect.

## 3. Target information architecture

```
┌───────────────────────────────────────────────────────────────────────────┐
│ TD  │ [🚀 Cobra Mk III · 120t · 22.4ly ▾]  [📍 Sol / Abraham Lincoln ▾]   │
│     │                       Data: 3h old [Update]  ● Idle    [Cancel]     │
├─────┼─────────────────────────────────────────────────────────────────────┤
│Home │  Tool page                                                          │
│     │  ┌──── form (sticky) ────┐  ┌──────── results ────────────────────┐ │
│PLAN │  │ essentials            │  │ cards / sortable table              │ │
│ Route│ │ ▸ Advanced            │  │ entity links + context menu         │ │
│ Direct│ │ [Run ⏎]  [Presets ▾] │  │ Copy · CSV · history ◂ ▸            │ │
│ Nav │  └───────────────────────┘  └─────────────────────────────────────┘ │
│FIND │                                                                     │
│ Buy │  (narrow window: results stack under the form)                      │
│ Sell│                                                                     │
│ Local│                                                                    │
│ Market│                                                                   │
│DATA │                                                                     │
│ Update│                                                                   │
│ Stale│                                                                    │
│ Export│                                                                   │
│ Maint.│                                                                   │
│ ⚙   │                                                                     │
└─────┴─────────────────────────────────────────────────────────────────────┘
```

### 3a. Portrait layout (window narrower than about 1280 px, typical 1080 px)

```
┌──────────────────────────────────────────────┐
│ ☰ TD   [🚀 Cobra · 120t ▾] [📍 Sol ▾]  ⟳3h  │  header (one row)
├──────────────────────────────────────────────┤
│ Route  Direct  Nav │ Buy  Sell  Local  Mkt ▸ │  tool tabs (scrollable, icon+label)
├──────────────────────────────────────────────┤
│ FORM (collapsible)                           │
│  From [Sol / Abraham Lincoln     ]           │
│  To   [anywhere                  ]           │
│  Hops [4]  Jumps/hop [3]                     │
│  Min supply [500]  Min demand [500]          │
│  [x] Exclude illegal goods                   │
│  ▸ Advanced (12)                             │
├──────────────────────────────────────────────┤
│ ▲ Route · from Sol · 4 hops · Edit  [Run ⏎]  │  after Run the form collapses to this
├──────────────────────────────────────────────┤  summary bar, which stays pinned
│ RESULTS (gets the rest of the height)        │
│ ┌──────────────────────────────────────────┐ │
│ │ #1  +1.24M cr · 4 hops · 11 jumps        │ │  card lists rather than wide tables
│ │  Sol/Abraham Lincoln → Lave/Lave Stn     │ │
│ │  Gold ×120  +4,210/t           ⋮ actions │ │
│ └──────────────────────────────────────────┘ │
│ ┌──────────────────────────────────────────┐ │
│ │ #2 ...                                   │ │
├──────────────────────────────────────────────┤
│ ● Running run…  ▓▓▓░░  [Cancel]   ⚠ 1        │  status bar (single line)
└──────────────────────────────────────────────┘
```

- **Width breakpoints, measured with CSS container queries on the content area.**
  The layout follows the space the tool page actually has, not the screen.
  - **Compact** (< 900 px): stacked layout, card results, drawer navigation.
  - **Medium** (900 to 1280 px, the usual portrait case): stacked layout, tool tabs,
    tables with columns hidden by priority.
  - **Wide** (> 1280 px): landscape layout with a side-by-side splitter.
- **Navigation:** the rail becomes a horizontal tab strip under the header that you
  can scroll, with a ☰ drawer for the Data group and Settings. No vertical rail
  takes up width.
- **Collapsing form:** the form is fully open before the first run. After Run it
  collapses to a one-line summary ("Route · from Sol · 4 hops") with Edit and
  Run, so the results get most of the height. Advanced options open within the
  page, never in a side panel.
- **Results in portrait:**
  - Tables give each column a priority. Low-priority columns drop out as width
    shrinks, and the hidden values show in an expandable row detail.
  - Below the compact breakpoint, tables switch to **card lists**.
  - Route hops always read top to bottom as a vertical timeline, which suits
    portrait.
  - Wide numbers use tabular figures and short forms (1.24M cr), with the
    full value in a tooltip.
- **No horizontal scrolling** on the page at 1080 px. A table may scroll inside its
  own box only as a last resort, with the first column pinned.
- **Dialogs and drawers:** the via/avoid pickers, the profile editor and the context
  menus open as full-width bottom sheets or as overlay drawers. They are never
  side-docked panels that squeeze the content.
- **Long names:** station and system names wrap, or they truncate in the middle
  with a tooltip ("Abraham Lin…coln").
- **Native window:** remember size and position per monitor. Choose the first-run
  default size from the shape of the screen. On a portrait screen, open
  full-height at about 1080 wide.

### 3b. Landscape layout (window wider than about 1280 px)

- **Navigation rail** with groups Plan / Find / Data. It replaces the command dropdown,
  and each page gets a URL (NiceGUI sub-pages), so back/forward and deep links work.
- **Ship chip** opens a drawer with the profile editor (moved from the left pane) and
  quick-switches profiles. **Location chip** shows the current system/station
  (from the journal or set by hand) and is the default origin everywhere.
- **Status bar** shows data age, the active job with progress and Cancel, and the
  last error, with a link to Diagnostics.

### 3c. Feedback: progress bars and notifications

**Progress (all long-running work)**
- **Thin global progress bar** directly under the header. It is visible from any
  page, so the player can switch tools while a job runs.
- **Progress card in the results area of the running tool.** It shows:
  - the current phase ("Loading market data", "Hop 2 of 4", "Ranking routes")
  - a determinate bar with count and percentage when a total is known, and an
    indeterminate bar otherwise
  - elapsed time and an ETA
  - a Cancel button
- Skeleton placeholders show the shape of the results while they load.
- **Run button states:** Run → spinner and "Cancel" while running → back to
  Run. The tool's tab or rail entry gets a small busy dot.
- **Status bar** shows the job, its phase and percentage, and Cancel, in a single
  line that fits a portrait width.
- **Progress plumbing.** Add a GUI progress sink that implements the
  `misc/progress.py` bar interface. It sends `progress` events over the worker's
  existing pipe, in the same way the import adapter already sends
  `parent_progress`/`child_progress` messages. The GUI turns these into one
  shared `ProgressState`. This puts the planner's existing progress points on screen
  with no planner rewrite. The other commands report phase steps (load DB, query,
  format), so even quick commands show what they are doing.
- **Import** switches from text-only counters to real nested bars: overall
  progress, plus a sub-bar for the current file or table, with rows/s and an ETA.
  The log stays in a collapsible panel.
- Updates are throttled to about 10 per second, so large imports don't flood the
  websocket.
- Optional: progress on the Windows taskbar button in the native window, if
  pywebview allows it.

**Notifications (toasts)**
- **One notification service** (`guiapp/feedback.py`) with `success / info /
  warning / error`. It replaces the scattered `ui.notify` calls and gives them
  consistent icons, colours, timing and position.
  - **Position:** bottom-centre and full-width above the status bar in portrait,
    bottom-right in landscape.
  - **Behaviour:** repeated messages are merged into one, and the notifications are
    announced to screen readers (`aria-live`).
- **Command finished:**
  - **Success** toast with a one-line summary, for example "5 routes found ·
    best +1.24M cr" or "38 stations sell Gold". It has a **View** action that
    scrolls to or opens the results and auto-dismisses after about 5 s.
  - **Empty result** gets an info toast ("No trades matched") with a hint and a
    **Loosen filters** action. It is not shown as an error.
- **Command failed:**
  - An **error** toast that stays until dismissed. It gives a plain-language
    message and actions: **Details** (opens Diagnostics), **Copy error**, and a
    direct fix where one applies. Examples: "Unknown system 'Lavee' — did you mean
    Lave?", "Market data is 12 days old → Update data", "Database not
    initialised → Open Import".
  - A mapping table turns `TradeException` subclasses and common failures
    into friendly text and a fix action. This replaces raw exception strings.
- **Cancelled jobs:** a neutral toast ("Route search cancelled").
- **Form validation** errors are shown **inline on the field** (red outline and
  message) with a scroll to the first error. They do not use toasts. A toast
  appears only when the problem is not on screen.
- **Notification centre:** a bell icon in the header with a badge. It keeps
  a history of the session's notifications. Errors stay there until dismissed, so
  a toast that auto-dismissed is never lost.
- **Background completion:** if the window is not focused, or the job ran for more
  than about 15 s, a desktop notification is raised when it ends ("Route search
  finished"). This is useful when the GUI sits on a second monitor behind the
  game. It can be turned off in Settings. Implement it with the browser
  Notification API in the webview, or with a native Windows toast if that is not
  available. An optional completion sound is also in Settings.

### 3d. Trade filters on the main form

**Min supply and Min demand**
- Run currently hides both in Extended Options. Move them to the main form, next
  to Hops and Jumps/hop, labelled **Min supply** and **Min demand**.
- Direct already shows both on its main form. Buy already shows Supply, and Sell
  shows Demand, which are the only sides those commands accept. Rename them to
  match, and place them consistently across the four tools.
- Blank keeps the command's own default. `--supply` and `--demand` already exist,
  so no CLI or planner change is needed.
- **Migrate saved drafts.** Run stores these in `advanced_values`, which override
  `main_values` when a command is built. Move existing values across and clear
  the old keys. Otherwise an old hidden value would silently beat the visible one.
- Fix the Buy tooltip for Supply, which currently describes demand.

**Exclude illegal goods**
- **What "illegal" means.** Legality belongs to a station and a commodity
  together, because the controlling faction decides it. A commodity can be legal
  at one stop and prohibited at the next. A global list of illegal commodities, or
  the existing `--avoid`, would therefore be wrong.
- **Rule:** drop a trade when the commodity is prohibited at the station where it
  would be **sold**.
- **Where it applies:**
  - **Run** (first priority) and **Direct:** filter on each destination. In Run,
    this happens inside the planner's demand-side queries, before routes are
    ranked. Removing rows from finished routes would leave holes and miss the best
    legal route.
  - **Sell:** leave out stations that prohibit the commodity.
  - **Market:** mark prohibited commodities with an "Illegal here" badge.
  - **Buy:** no filter, because it has no selling station to check.
- **Unknown legality is shown, never assumed.** Results carry a "Legality unknown"
  badge when a station has no legality data. By default, only goods *known* to be
  illegal are excluded. A stricter setting also excludes unknowns.
- **Results:** show how many trades were excluded, with a one-click "Show illegal".
  When illegal goods are allowed, badge them and say whether the station has a
  black market.
- **CLI:** add the filter as a real option (working name `--legal-only`) on `run`,
  `direct` and `sell`. The GUI passes it like any other option, and the parity test
  then requires every one of those tools to expose it.

**Legality data has to come first.** Trade Dangerous stores none today:
- **Spansh** has it. Each station's `market` includes `prohibitedCommodities`, a
  list of commodity names (checked 2026-12-18: present for all 63 Sol stations
  that have a market). `spansh_plug.py` reads that `market` block and ignores the
  list.
- **EDDN** has it, as the `prohibited` array in the commodity schema. It is
  optional.
- **The game journal does not.** `Market.json` leaves it out.
- **eddblink**, the only source the GUI imports from, has no field for it. Its files
  follow the Trade Dangerous tables, which have no legality column.

Storage: a new table of (station, commodity) pairs, plus a per-station "legality
last updated" time. The time is what separates "nothing is prohibited here" from
"we don't know". Names are matched to item ids on import, and unmatched names are
logged.

## 4. Phased plan

Each phase ships on its own and keeps all tests passing.

### Phase 0: Baseline and groundwork
- Capture screenshots of every current page, in both portrait (1080×1920) and
  landscape (1920×1080), as a visual baseline. Record each portrait problem
  found (overflow, truncation, wasted width) as a checklist item for Phase 1.
- Add a **tool registry** (`guiapp/tools/`). Each tool declares its id, label, group,
  icon, form spec, validator, argv builder (reusing `td_exec_commands.py`) and
  result renderer. Shell code iterates the registry instead of `if command == ...`.
- **CLI parity test:** for every command, introspect its `arguments`/`switches`
  and assert that each option is either mapped by the GUI tool or on an explicit
  "intentionally hidden" list (for example `--debug`). This makes "no CLI needed" a
  checked property.
- Split `shell.py` into `layout/` (frame, header, rail, status bar), `state/`
  (session/store) and `tools/*`. No behaviour change.
- Adopt `nicegui.testing.User` fixture tests for page smoke tests.

**Status: done (2026-12-18).** What landed:
- `guiapp/tools/registry.py`: a `ToolSpec` for each tool, with id, label,
  group, icon, summary, workspace factory, input-only/executable flags, and a
  `CliMapping`. The mapping lists the argv builder, positionals, hidden options
  with reasons, and tracked gaps with a roadmap phase. `UNMAPPED_CLI_COMMANDS`,
  `UNMAPPED_IMPORT_PLUGINS` and `EDDBLINK_OPTION_GAPS` record what the GUI
  doesn't cover yet. The shell, `main.py` and the results views now read
  labels, input-only state and workspaces from the registry.
- `guiapp/tools/workspaces.py` (one factory per tool) and
  `guiapp/tools/search_adapters.py` (DB-safe autocomplete) were moved out of
  `shell.py`. The old private names are still importable from `shell`.
- `guiapp/layout/`: the top bar, the commander/ship pane, the
  results/diagnostics views, and the shared scroll-area styling. `shell.py`
  went from 1,634 to about 1,180 lines.
  - The rest of `shell.py` (command switching, profile and journal handlers,
    execution) stays for now. The existing tests patch `save_gui_store`,
    `read_journal_facts` and `run_import_execution` on the `shell` module.
  - State already lives apart from the shell (`session.py`, `profiles.py`),
    so there was no `state/` package to create.
- `tests/test_gui_cli_parity.py`: every CLI command, option and positional, and
  every import plugin and eddblink option, must be either emitted by the GUI,
  hidden with a reason, or listed as a gap. The test also fails when a listed
  gap gets closed but isn't removed from the list.
- `tests/test_gui_smoke.py`: each tool page renders and switching between
  tools works, through NiceGUI's user simulation. The tests need no database
  and leave the saved state untouched.

**CLI gaps the parity test found** (now tracked for Phase 3):
- Buy/Sell `--avoid`
- Local `--stations`
- Import: a local file, `--url`, `--download`, `--ignore-unknown`,
  `--reset-all`, `--merge-import`
- The spansh, journal and EDMC-batch import plugins
- The eddblink per-table options (`item`, `ship`, `system`, `station`,
  `shipvend`, `listings`, `skipvend`)
- The `export` and `buildcache` commands

**Fixed along the way:** the GUI's eddblink option list included `upgrade` and
`upvend`. eddblink rejects those, so the whole import would fail if a draft
ever set them. Both were removed, and `skipvend` was added.

**Existing bugs found and fixed after Phase 0:**
- Changing the theme in Settings called
  `AppShell._register_native_window_size_handler`, which never existed, so it
  raised `AttributeError`. The call is removed. Covered by
  `test_changing_theme_applies_and_persists`.
- `local <system> --detail --detail` (which the GUI always uses) failed with
  `sqlite3.OperationalError: too many SQL variables` at the default 64 ly
  radius around busy systems. Around Sol that radius holds about 48k stations,
  and the CLI failed the same way. `local_cmd` now runs its station and
  data-age IN-lists in chunks of 900 (`IN_CLAUSE_CHUNK`), as
  buy/sell/nav/olddata already did. Covered by
  `tests/test_local_cmd_db.py`, which lowers SQLite's bind limit.

### Phase 1: Navigation and layout
- **Responsive frame first.** Build the frame with container-query breakpoints
  (compact / medium / wide) before moving any tool into it. Treat portrait at
  1080×1920 as the reference viewport during development.
- A page per tool, with the existing workspaces moved in as-is. Navigation is a
  tab strip with a drawer in portrait, and a rail in wide layouts.
- Header chips for ship and location. Move the profile editor into a drawer, or into
  a bottom sheet in portrait.
- Form and results side by side in the wide layout. In portrait, the results are
  stacked under the form, and the form collapses to a summary bar after Run.
  Remove the Input/Results toggle. Diagnostics becomes a collapsible panel.
- Rework the existing forms (especially the run form's Extended Options and its
  via/avoid editors) into single-column field groups. Each group reflows
  to two columns only when the width allows.
- **Min supply and Min demand on Run's main form**, with the saved-draft migration
  and consistent labels on Direct, Buy and Sell (section 3d). This doesn't depend on
  the new layout, so it can ship first.
- Remember the native window size and position. On first run, choose a
  default size that suits the screen's shape.
- Status bar with data age, the active job, and Cancel (reusing `TdCommandProcess.terminate`).
- **Feedback layer (section 3c):**
  - the notification service, with every existing `ui.notify` call moved to it
  - completion, empty, cancelled and failure toasts for every command
  - the error-to-fix mapping table
  - inline field validation
  - the notification centre
- **Progress layer (section 3c):**
  - `progress` events from the worker
  - the global bar, progress card, Run button states and skeleton results
  - real nested bars for Import
  - the planner's progress sink wired to the GUI, so `run` shows phase and hop
    progress
- Keyboard: Enter runs the form, Esc cancels, and Ctrl+1..9 switch tools.

**Status: done (2026-12-18).** Everything above is in. Where it differs from the
plan:
- **Navigation in portrait** is a tab strip holding all ten tools, which fit at
  760 px and up. There is no ☰ drawer, because it would only add a click.
- **Form and results in landscape** are a resizable pane (drag the form's corner)
  rather than a splitter.
- **Switching tools no longer stops a search.** It keeps running, and each tool
  keeps its own last result. Import still asks first, because it rewrites the
  database the other tools read.
- **Ctrl+1 to Ctrl+9** switch tools in the desktop window. Browsers reserve those
  keys, so Alt+1 to Alt+9 work too.
- **Time remaining** is an estimate from the current step's speed, so it is rough
  for route planning, where hops differ in cost.
- **Import** has real bars, speed and time remaining, but that was checked only
  with simulated progress, not a full download.

What landed:
- `guiapp/feedback.py`: the notification service, the history, and the mapping
  from failures to plain messages and fixes
- `guiapp/job.py` and `guiapp/layout/job_view.py`: the running job and everything
  that displays it
- `misc/progress.py`: an observer hook, which feeds the planner's existing
  progress to the GUI without touching the planner or the CLI's own bars
- `guiapp/layout/`: the header, navigation and results pane. The frame itself is
  CSS in `themes.css`, using container queries.
- `guiapp/form_errors.py` and `guiapp/window_state.py`
- `tests/test_gui_phase1.py`

Two things to know when changing this code:
- **Never read the native window's position from a closing handler.** It runs on
  the window's own thread and hangs the window. `window_state.py` saves after
  each move or resize instead, and a test guards this.
- Window-snapping tools can override the remembered position. PowerToys
  FancyZones does when "Move newly created windows to their last known zone" is
  on.

### Phase 2: Results that you can act on
- One shared **ResultTable** component. It supports sorting, filtering, column
  chooser, copy-row, CSV export, number/credit/age formatting and colour-coded data age.
  - Each column declares a **priority** and a **card role** (title, subtitle,
    key figure, detail).
  - From those two declarations the same component renders as a full table, as
    a priority-trimmed table, or as a card list, depending on the breakpoint.
    No tool has to write two renderers.
- In portrait, sort and filter controls move into a compact toolbar above the
  results. Row actions open from a ⋮ button, because right-click is less
  discoverable there.
- **Entity links and context menu** for System, Station and Commodity cells. Actions:
  Show market, Find nearby (local), Buy/Sell here, Route from/to here, Add to
  via/avoid, Set as my location, Copy name (for pasting into the galaxy map).
- Route results (`run`): a hop timeline with per-hop profit, jumps and cargo,
  plus a "Start this route" link into the existing checklist. Compare
  alternative routes in tabs.
- **History:** keep the last N queries per tool (params and result snapshot). Back
  and forward through results, and re-run with edits.

**Status: done (2026-12-18).** Everything above is in. Where it differs from the
plan:
- **Card and column breakpoints follow the table's own width**, not the app's.
  Beside the form in landscape, a table is much narrower than the window. Cards
  start under 640 px, and the priority 3 columns need 1,250 px.
- **The entity menu opens beside the click at every width.** A bottom sheet would
  be a long way from the pointer on a tall portrait monitor.
- **"Buy/Sell here"** means the station's market, limited to one side. On a
  system it opens the Buy or Sell form with Near filled in.
- **Quick lookups run straight away. A route search only fills in the form**,
  because it can take minutes.
- **Local and Nav** list one row per station in a single table, instead of a
  closed panel per system, so results can be sorted and filtered across systems.
- **History lasts until the window closes.** It keeps ten searches per tool, or
  fewer when their results are very large. Failed searches are not kept.

What landed:
- `guiapp/result_table.py`: the shared table. Rows stay on the server, which
  sends one page of 50 at a time. A Local search around Sol finds 48,000
  stations.
- `guiapp/results_view.py`: only maps each command's rows onto columns. The
  table, trimmed table and card shapes are CSS, under "Results" in `themes.css`.
- `guiapp/route_view.py`: the route timeline and its tabs
- `guiapp/entities.py` and `guiapp/layout/entity_menu.py`: places and goods, and
  what can be done with them
- `guiapp/result_history.py` and `guiapp/formats.py`
- `tests/test_gui_phase2.py`

Also fixed: the Carrier and Settlement columns were always blank, because
the worker looked for them as station columns. They come from the station type.

**Not checked yet:** saving a CSV from the desktop window. pywebview blocks
downloads by default, so `main.py` now allows them. Only the browser was tested.

### Phase 3: Coverage gaps
- **Exclude illegal goods** (section 3d). This is the first item in the phase, and
  it can start earlier because it doesn't depend on Phases 1 or 2. In order:
  1. Add the legality table and the per-station timestamp, with a migration for
     existing databases (SQLite and MariaDB).
  2. Import `prohibitedCommodities` in the Spansh plugin.
  3. Add a **legality-only import** from Spansh's station dump, so eddblink users
     get the data without changing their market source. Measure its download
     size and time first. An eddblink update or clean rebuild must not silently
     wipe the result.
  4. Add the CLI option and the planner, `direct` and `sell` filters.
  5. Add the GUI switch to Run, Direct and Sell, with badges and the excluded count.
     It is **on by default**. Until legality data has been imported, the switch
     is disabled and links to the import instead of appearing to work.
- **Export** page: choose tables, choose the path, run `export`, and open the folder.
- **Maintenance** page: `buildcache`/rebuild, DB engine info (SQLite/MariaDB),
  vacuum, and the location of the data/log folders.
- Fix naming: one "Direct Trade" tool backed by `direct` (`trade` stays a CLI alias).
- Close any option gaps the Phase 0 parity test reports. Examples: `direct --best`,
  `--fill/--load/--full-load`, and the newer `run` flags.
- Rework the **Import / Update data** page around sources (EDDB-link / Spansh /
  journal / EDMC batch). Each source shows a short description, its last run
  time, its options, and progress with a log.

**Status: built (2026-12-18), live checks incomplete.** Everything above is in, and the
parity test finds no gaps left.
- **Measured:** Spansh's station dump is 4.6 GB. The legality-only import streams
  it without storing it. It took 6m16s for 704,781 stations on a 13 MB/s line, so
  the on-demand fallback isn't needed. `-O recent` reads a 1.1 GB file of the last
  day's changes instead.
- `db/legality.py` holds the tables, the filters, and the backup that carries the
  data across a rebuild. `plugins/spansh_legality.py` is the import.
- CLI: `--legal-only` and `--legal-strict` on `run`, `direct` and `sell`.
- Run's excluded count covers the hops of the routes shown, not every trade the
  search passed over.
- GUI: `legality_view.py`, `import_sources.py`, `data_tools.py` (Export and
  Maintenance) and `name_list.py`.
- Tests: `tests/test_legality.py` and `tests/test_gui_phase3.py`. For 11 route shapes,
  the filtered plan must equal an unfiltered one where those buyers don't exist.

**Not checked yet:**
- in a running GUI with real data, the Home, Export, Maintenance, Import and
  Run pages now load; the legality filter itself was not tried there, because
  the real database has no legality data yet
- a full Spansh import, the journal, EDMC and file sources, and an eddblink clean
  rebuild, with real data
- MariaDB

### Phase 4: Home dashboard and live journal
- Desktop notifications when a job finishes in the background, plus the optional
  completion sound and the related Settings toggles (section 3c).
- **Home** page: data freshness, current ship and location, quick actions ("Best
  route from here", "Sell my cargo", "What's near me"), and recent queries.
- **Live journal mode** (opt-in): watch the Elite Dangerous journal folder and
  update the location, docked station, credits, cargo capacity and current cargo as
  they change. The "Sell my cargo" action uses the current cargo.

**Status: built (2026-12-18).**
- **Home** is the first tool in the navigation, so Ctrl+1 is now Home and Run is
  Ctrl+2. It shows data age with an Update button, where you are, your credits
  and cargo, quick actions and your recent searches. The app still opens on the
  tool you last used.
- **Follow the game** is opt-in, on Home and in Settings. Every two seconds it reads
  what the game added to the newest journal, plus `Status.json` (the balance)
  and `Cargo.json` (the hold). It updates location, credits, cargo capacity and
  insurance. Starting points are filled the way the location chip already does.
  A green dot on the location chip shows it is on.
- **Quick actions:** "Best route from here", "What's near me", and one
  "Sell" button for each of the up to four biggest cargo items. Each fills the
  form and runs it. Route search needs your ship details, and says so if they
  are missing.
- **Job-finished notices** use the window's own Notification API. They fire when the window
  is in the background or the job ran for 15 s or more. There is an optional beep. Settings has
  a button to allow notifications. Without permission, the window title shows
  a tick until you come back. Both settings can be turned off.
- **Decided:** notices are on by default, the sound is off, and following the game is opt-in.
- Fixed: the existing journal reader missed the `FSDJump` event, so it
  never noticed jumps.
- New code: `live_journal.py`, `home_view.py`, `desktop_notify.py`;
  tests in `tests/test_gui_phase4.py`.

**Not checked yet:** a desktop notice in the native window (only the browser
was tried, and the permission prompt was not exercised); the sound; following
a game session while it is actually running and changing.

### Phase 5: Browsers that don't use commands
These pages query the ORM directly, with no CLI command behind them:
- **Station** page: market table, services, pad size, distance from star, data age.
- **System** page: stations, coordinates, and nearby systems.
- **Commodity** page: best buy and best sell prices near you, and price spread.
All entity links from Phase 2 lead here.

**Status: built (2026-12-19).**
- **One Browse page** (Find group) holds all three: a Station / System / Commodity
  switch, a name box with matches as you type, and a Back button. It reads the
  database directly. It has no results pane, because nothing runs.
- **Station:** type, system, distance from the star, pad, planetary / carrier /
  settlement, services, the age of its prices, distance from your location, and
  the full market with legality. "It isn't known what this station prohibits" is
  shown when no legality data exists, which is different from prohibiting nothing.
- **System:** coordinates, every station in it (closest to the star first, unknown
  distances last), and nearby systems within a radius you set (30 ly by default).
- **Commodity:** category, galaxy average, best price to buy and sell, the spread,
  rare-goods origin, and a table each for where to buy and where to sell. Near
  your location it only counts markets within a radius (50 ly by default);
  without one it covers the galaxy. Sale prices carry the legality badge.
- Every System, Station and Commodity menu now starts with **Open ... page**, and
  names in the tables lead on to the next page. Back walks the last 20 pages.
- **Decided:** the spread is the best sale less the best purchase and ignores how
  far apart they are, and the page says so. A table is capped at 300 rows.
- Code: `browse_data.py` (queries, no UI), `browse_view.py`, and
  `GuiSearchService.browse()`. Tests: `tests/test_gui_phase5.py`.

**Not checked yet:** MariaDB; the native window; a database large enough to show
how slow a Commodity lookup is without a location set (it reads the cheapest and
dearest 300 rows per side, using the price indexes).

### Phase 6: Polish
- **Saved presets** per tool (for example "Big hauler loop" or "Rares run"). They are
  stored with the profiles.
- First-run wizard covering data source, journal folder, first ship, and the first
  route.
- Accessibility: focus order, contrast in both themes, and tooltips that are
  reachable by keyboard.
- Inline help for each field, taken from the argparse help text. Add a "Show
  equivalent CLI command" link (good for bug reports and power users).
- Update the packaging (PyInstaller `.spec`, Inno Setup `.iss`) and the user docs.

**Status: built (2026-12-19).** Where it differs from the plan:
- **Presets** are saved per tool in `tradegui_state.json` with the profiles, from
  the bookmark button beside Run. They hold the form only, never the ship or
  commander, so one works with any ship. Saving over an existing name (in any
  case) asks first; deleting offers Undo. Code: `presets.py`,
  `layout/tool_extras.py`.
- **The first-run guide** asks for the data source (EDDBlink or Spansh), the
  journal folder and *Follow the game*, and the ship (name, capacity, laden jump
  range). It then starts the import, and when the first import finishes it offers
  a **first route** (start, optional destination), which fills in Run and runs it.
  The route step waits because there is nothing to plan with before prices exist.
  Skipping the guide is remembered; Settings can show it again on a fresh install.
  Code: `wizard.py`.
- **Equivalent command:** the terminal button shows the CLI line for the form as it
  stands, built by the same argv builder that runs it (`TdExecutor.command_line`),
  so the two can't disagree. Tools with no CLI form (Browse, Home, Settings,
  optimise) have no button.
- **Inline help is a list, not a tooltip on every field.** The help button lists each
  CLI option the form can set, with argparse's own help text. Which options a
  form reaches is found by running its argv builder, so the list can't drift.
  Most fields already had tooltips; mapping every widget to its option would have
  meant touching each form. Code: `cli_help.py`.
- **Accessibility:** tooltips now open on keyboard focus and close on Esc, two
  skip links lead to the form and the results, icon-only buttons have names, focus
  outlines are always visible, and motion is reduced when the system asks. A test
  checks that every text colour meets WCAG AA (4.5:1) in both themes; none needed
  changing. Code: `accessibility.py`.
- **Packaging:** the PyInstaller spec and the Inno Setup script needed no change.
  The new modules are ordinary imports, and `themes.css` is already collected. The
  user guide is `docs/GUI.md`.

**Not checked yet:** the packaged build itself (not rebuilt); a screen reader (only
the markup was checked); the guide's steps in a real first run (tested
by driving the dialog, not by importing real data); the native window.

## 5. Testing strategy
- Unit tests: argv builders and validators (extending `test_gui_exec_commands.py`).
- Parity test (Phase 0), which fails when a new CLI option has no GUI mapping.
- **Trade filter tests:**
  - Min supply and Min demand appear on Run's main form without opening Extended
    Options, and an old draft's values move across with nothing left behind.
  - A commodity prohibited at one station is dropped there and still offered at
    another where it is legal.
  - Run picks the best legal route, not the best route with its illegal cargo
    removed.
  - "No prohibited goods" and "no data" give different results.
- **Feedback tests:**
  - Each command raises the right toast for success, empty, cancelled and failed
    results, checked against the fixture DB.
  - Each mapped `TradeException` gives its friendly message and fix action.
  - A fake worker sends a known sequence of progress events. The test asserts
    the bar values, the throttling, and that the UI is cleaned up after cancel
    or a crash.
- `nicegui.testing` page tests for each tool: fill the form, run against the fixture
  DB, and assert that the results render.
- **Viewport matrix:** page tests and screenshot checks at 1080×1920 (portrait
  reference), 1440×2560, 900×1600 (compact), 1920×1080 and 2560×1440.
  - The pass criteria are no page-level horizontal scroll, the primary action
    visible without scrolling, and results starting in the top half of the window
    once the form is collapsed.
  - Keep the baseline screenshots from Phase 0 for both orientations, and use them
    to catch visual regressions.
- Manual check in the pywebview native window for each phase, on a real portrait
  monitor: native close and cancel behaviour, window size restore, and packaged
  build start-up.

## 6. Open decisions
- Should NiceGUI stay the framework? (Recommended: yes. It is already invested in
  and handles the native window and packaging.)
- Is live journal mode opt-in or on by default?
- Should background-completion desktop notifications be on by default, or opt-in?

**Decided (2026-12-18):**
- eddblink users get legality data from a legality-only import of Spansh's
  station dump. If it turns out too large or slow when measured, the fallback is
  looking up stations on demand and caching them.
- "Exclude illegal goods" is on by default once that data is in place.
- The location chip only pre-fills empty starting points. It never overrides one.
- The portrait target is 1440×2560 at 125% scaling, which gives the app
  1152×2048. The 1280 px breakpoint keeps that in the portrait layout.
