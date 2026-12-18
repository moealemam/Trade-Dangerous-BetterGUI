"""Phase 6: presets, the equivalent command, option help, the guide, accessibility."""

# ruff: noqa: SLF001

from __future__ import annotations

import asyncio
from pathlib import Path
import re

import pytest
from nicegui import ui
from nicegui.testing.user_simulation import user_simulation

import tradedangerous.guiapp.shell as shell_module
from tradedangerous.guiapp import accessibility, presets, wizard
from tradedangerous.guiapp.cli_help import (
    command_text, emitted_flags, option_help, quote,
)
from tradedangerous.guiapp.profiles import CommandDraft, GuiStore
from tradedangerous.guiapp.shell import AppShell
from tradedangerous.guiapp.td_exec import GuiCommandRequest, TdExecutor
from tradedangerous.guiapp.tools import TOOLS

from .test_gui_smoke import isolated_shell  # noqa: F401


# -- presets -----------------------------------------------------------------

def _draft(**main):
    return CommandDraft(main_values=dict(main), advanced_values={'supply': 5})


def test_a_preset_keeps_the_form_under_a_name():
    store = GuiStore.default()
    stored = presets.save(store, 'run', '  Big   hauler loop ', _draft(loop=True))
    assert stored == 'Big hauler loop'
    assert presets.names(store, 'run') == ['Big hauler loop']
    loaded = presets.load(store, 'run', stored)
    assert loaded.main_values == {'loop': True}
    assert loaded.advanced_values == {'supply': 5}


def test_saving_under_the_same_name_in_another_case_replaces_it():
    store = GuiStore.default()
    presets.save(store, 'run', 'Rares', _draft(a=1))
    again = presets.save(store, 'run', 'RARES', _draft(a=2))
    assert again == 'Rares'
    assert presets.names(store, 'run') == ['Rares']
    assert presets.load(store, 'run', 'Rares').main_values == {'a': 2}


def test_blank_values_and_one_shot_flags_are_not_kept():
    store = GuiStore.default()
    presets.save(store, 'import', 'x', _draft(clean=True, force=True, keep='y', empty=''))
    assert presets.load(store, 'import', 'x').main_values == {'keep': 'y'}


@pytest.mark.parametrize('name', ['', '   ', None])
def test_a_preset_needs_a_name(name):
    with pytest.raises(ValueError):
        presets.save(GuiStore.default(), 'run', name, _draft())


def test_names_are_limited_in_length():
    assert len(presets.clean_name('x' * 500)) == presets.MAX_NAME


def test_presets_belong_to_their_tool():
    store = GuiStore.default()
    presets.save(store, 'run', 'A', _draft())
    assert presets.names(store, 'buy') == []
    assert presets.apply(store, 'buy', 'A') is False


def test_applying_replaces_the_form_and_leaves_the_preset_alone():
    store = GuiStore.default()
    presets.save(store, 'run', 'A', _draft(loop=True))
    draft = store.get_or_create_draft('run')
    draft.main_values = {'hops': 9}
    assert presets.apply(store, 'run', 'A')
    assert draft.main_values == {'loop': True}
    # Editing the form afterwards must not edit the saved preset.
    draft.main_values['loop'] = False
    assert presets.load(store, 'run', 'A').main_values == {'loop': True}


def test_deleting_removes_the_tools_entry_when_empty():
    store = GuiStore.default()
    presets.save(store, 'run', 'A', _draft())
    assert presets.delete(store, 'run', 'A')
    assert presets.delete(store, 'run', 'A') is False
    assert 'run' not in store.presets
    assert 'presets' in store.to_dict()
    assert store.to_dict()['presets'] == {}


def test_presets_survive_saving_and_loading():
    store = GuiStore.default()
    presets.save(store, 'run', 'A', _draft(loop=True))
    again = GuiStore.from_dict(store.to_dict())
    assert presets.load(again, 'run', 'A').main_values == {'loop': True}


@pytest.mark.parametrize('junk', [None, [], 'x', {'run': 'x'}, {'run': {'': {}}}, {'run': {'a': 5}}])
def test_a_damaged_presets_entry_is_ignored(junk):
    data = GuiStore.default().to_dict()
    data['presets'] = junk
    assert GuiStore.from_dict(data).presets == {}


# -- the equivalent command --------------------------------------------------

def test_arguments_are_quoted_for_any_shell():
    assert quote('Sol') == 'Sol'
    assert quote('Sol/Daedalus') == 'Sol/Daedalus'
    assert quote('Lave Station') == '"Lave Station"'
    assert quote('say "hi"') == '"say \\"hi\\""'
    assert quote('') == '""'


def test_the_script_name_becomes_the_trade_command():
    assert command_text(['tradegui.py', 'run', '--via', 'Lave Station']) == (
        'trade run --via "Lave Station"'
    )


def _request(command, **main):
    return GuiCommandRequest(command=command, main_values=main)


def test_run_command_line_matches_what_would_run():
    argv = TdExecutor().command_line(GuiCommandRequest(
        command='run', main_values={'starting': 'Sol/Daedalus', 'loop': True},
        ship_profile_values={'capacity': 100, 'jump_range_full_ly': 12.5},
    ))
    assert argv[:2] == ['tradegui.py', 'run']
    assert argv[argv.index('--from') + 1] == 'Sol/Daedalus'
    assert argv[argv.index('--capacity') + 1] == '100'
    assert '--loop' in argv


@pytest.mark.parametrize(
    'command', [t.tool_id for t in TOOLS.values() if t.executable and t.cli],
)
def test_every_command_tool_has_a_command_line(command):
    argv = TdExecutor().command_line(_request(command, action='rebuild'))
    assert argv and argv[0] == 'tradegui.py'


def test_tools_with_no_cli_form_have_none():
    executor = TdExecutor()
    assert executor.command_line(_request('settings')) is None
    assert executor.command_line(_request('home')) is None
    assert executor.command_line(_request('browse')) is None
    # Optimising is done in-process, not by a command.
    assert executor.command_line(_request('maintenance', action='optimize')) is None


# -- option help -------------------------------------------------------------

def test_option_help_is_the_clis_own_text():
    options = {option.flag: option for option in option_help('run')}
    assert '--from' in options and options['--from'].help
    assert options['--from'].usage.startswith('--from')


@pytest.mark.parametrize('tool_id', [t.tool_id for t in TOOLS.values() if t.cli])
def test_help_only_describes_options_the_form_can_set(tool_id):
    reachable = emitted_flags(TOOLS[tool_id].cli)
    for option in option_help(tool_id):
        assert {option.flag, *option.aliases} & reachable
        assert option.help.strip() == option.help
        assert '\n' not in option.help


def test_a_tool_without_a_command_has_no_help():
    assert option_help('settings') == ()
    assert option_help('nonsense') == ()


# -- in the page -------------------------------------------------------------

def _drive(scenario, tool='run', **main):
    shells = []

    def root() -> None:
        store = GuiStore.default()
        store.data_mode = 'crowdsourced'
        store.selected_command = tool
        store.get_or_create_draft(tool).main_values.update(main)
        shells.append(AppShell(store))
        shells[-1].build()

    async def run() -> None:
        async with user_simulation(root) as user:
            await user.open('/')
            await scenario(user, shells[-1])

    asyncio.run(run())


def test_the_command_dialog_shows_the_form_as_a_command(isolated_shell):  # noqa: ARG001, F811
    async def scenario(user, shell):
        with shell.root_container:
            await shell.show_cli_command()
        await user.should_see('Equivalent command')
        text = user.find(marker='cli-text').elements.pop().text
        assert text.startswith('trade run')
        assert '--from Sol' in text

    _drive(scenario, starting='Sol')


def test_a_tool_without_a_command_says_so_instead(isolated_shell):  # noqa: ARG001, F811
    async def scenario(user, shell):
        assert shell.command_line() is None

    _drive(scenario, tool='settings')


def test_option_help_lists_the_options(isolated_shell):  # noqa: ARG001, F811
    async def scenario(user, shell):
        with shell.root_container:
            await shell.show_option_help()
        await user.should_see('Run: what the options mean')
        assert user.find(marker='option-list').elements

    _drive(scenario)


def test_the_buttons_follow_the_open_tool(isolated_shell):  # noqa: ARG001, F811
    async def scenario(user, shell):
        assert shell.tool_extras._cli_button.visible
        with shell.root_container:
            await shell.select_tool('olddata')
        assert shell.tool_extras._cli_button.visible
        with shell.root_container:
            await shell.select_tool('browse')  # input only: no action bar at all

    _drive(scenario)


def test_save_apply_and_delete_a_preset_in_the_page(isolated_shell):  # noqa: ARG001, F811
    async def scenario(user, shell):
        presets.save(shell.store, 'run', 'Mine', shell.session.draft)
        shell.session.draft.main_values.clear()
        shell.session.draft.main_values['hops'] = 9
        with shell.root_container:
            shell.apply_preset('Mine')
        assert shell.session.draft.main_values == {'loop': True}
        shell.delete_preset('Mine')
        assert presets.names(shell.store, 'run') == []
        with shell.root_container:
            shell.apply_preset('Mine')  # already gone: a warning, not a crash
        assert shell.session.draft.main_values == {'loop': True}

    _drive(scenario, loop=True)


def test_the_presets_menu_lists_what_is_saved(isolated_shell):  # noqa: ARG001, F811
    async def scenario(user, shell):
        shell.tool_extras.fill()
        await user.should_see('Nothing saved yet.')
        presets.save(shell.store, 'run', 'Mine', shell.session.draft)
        shell.tool_extras.fill()
        assert user.find(marker='preset').elements
        assert user.find(marker='save-preset').elements

    _drive(scenario)


# -- the guide ---------------------------------------------------------------

def test_the_guide_is_for_a_first_run_only():
    store = GuiStore.default()
    assert wizard.needs_guide(store)
    wizard.finish(store, route_next=True)
    assert not wizard.needs_guide(store)
    assert not wizard.needs_route_step(store)  # still no data
    store.data_mode = 'crowdsourced'
    assert wizard.needs_route_step(store)
    wizard.finish(store, route_next=False)
    assert not wizard.needs_route_step(store)
    wizard.restart(store)
    store.data_mode = None
    assert wizard.needs_guide(store)


def test_an_existing_install_never_sees_the_guide():
    store = GuiStore.default()
    store.data_mode = 'solo'
    assert not wizard.needs_guide(store)


def test_the_guide_appears_on_a_first_run_and_can_be_skipped(isolated_shell):  # noqa: ARG001, F811
    shells = []

    def root() -> None:
        store = GuiStore.default()
        shells.append(AppShell(store))
        shells[-1].build()

    async def run() -> None:
        async with user_simulation(root) as user:
            await user.open('/')
            await user.should_see('Welcome to Trade Dangerous', retries=30)
            user.find(marker='guide-skip').click()
            await asyncio.sleep(0.3)
            assert shells[-1].store.layout['wizard_done'] is True
            assert not shells[-1].store.layout['wizard_route_pending']

    asyncio.run(run())


def test_the_guides_answers_land_where_they_belong(isolated_shell):  # noqa: ARG001, F811
    async def scenario(_user, shell):
        with shell.root_container:
            await shell.apply_guide(wizard.GuideAnswers(
                source='spansh', journal_dir='D:/Journals', follow_game=True,
                ship_name='Hauler', capacity=256, jump_range=18.5,
            ))
        assert shell.store.journal_dir == 'D:/Journals'
        assert shell.pref('live_journal', False)
        ship = shell.session.ship_state
        assert (ship.ship_name, ship.capacity, ship.jump_range_full_ly) == (
            'Hauler', 256, 18.5,
        )
        saved = shell.store.get_profile(shell.store.selected_profile_id)
        assert (saved.ship_name, saved.capacity) == ('Hauler', 256)
        assert shell.store.get_or_create_draft('import').main_values['source'] == 'spansh'
        assert shell.session.selected_command == 'import'
        assert wizard.needs_guide(shell.store) is False
        assert shell.store.layout['wizard_route_pending'] is True

    _drive(scenario, tool='home')


def test_blank_answers_change_nothing(isolated_shell):  # noqa: ARG001, F811
    async def scenario(_user, shell):
        before = shell.session.ship_state.capacity
        with shell.root_container:
            await shell.apply_guide(wizard.GuideAnswers())
        assert shell.session.ship_state.capacity == before
        assert shell.store.journal_dir is None
        assert not shell.pref('live_journal', False)

    _drive(scenario, tool='home')


def test_the_first_route_fills_in_run_and_goes(isolated_shell, monkeypatch):  # noqa: ARG001, F811
    async def scenario(_user, shell):
        ran = []

        async def fake_execute():
            ran.append(dict(shell.session.draft.main_values))

        shell._on_execute_command = fake_execute

        async def asked(self):
            return ('Sol', 'Lave')

        monkeypatch.setattr(wizard.FirstRouteDialog, 'ask', asked)
        shell.store.layout['wizard_route_pending'] = True
        with shell.root_container:
            await shell.offer_first_route()
        assert shell.store.location_system == 'Sol'
        assert shell.session.selected_command == 'run'
        assert ran and ran[0]['starting'] == 'Sol' and ran[0]['ending'] == 'Lave'
        assert not wizard.needs_route_step(shell.store)

    _drive(scenario, tool='home')


def test_declining_the_first_route_does_nothing(isolated_shell, monkeypatch):  # noqa: ARG001, F811
    async def scenario(_user, shell):
        async def asked(self):
            return None

        monkeypatch.setattr(wizard.FirstRouteDialog, 'ask', asked)
        shell.store.layout['wizard_route_pending'] = True
        with shell.root_container:
            await shell.offer_first_route()
        assert shell.session.selected_command == 'home'
        assert not wizard.needs_route_step(shell.store)

    _drive(scenario, tool='home')


def test_the_guide_can_be_shown_again_from_settings(isolated_shell):  # noqa: ARG001, F811
    async def scenario(user, shell):
        await user.should_see('Show the setup guide again')
        shell.store.layout['wizard_done'] = True
        with shell.root_container:
            shell.restart_guide()
        # With data already in, the guide stays away and says why.
        assert not wizard.needs_guide(shell.store)

    _drive(scenario, tool='settings')


# -- accessibility -----------------------------------------------------------

CSS = (Path(shell_module.__file__).with_name('themes.css')).read_text(encoding='utf-8')


def _luminance(rgb):
    def channel(value):
        value /= 255
        return value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4
    r, g, b = rgb
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def _ratio(first, second):
    a, b = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (a + 0.05) / (b + 0.05)


def _hex(value):
    value = value.lstrip('#')
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def _blend(foreground, alpha, background):
    return tuple(round(foreground[i] * alpha + background[i] * (1 - alpha)) for i in range(3))


def _token(block, name):
    match = re.search(rf'{re.escape(name)}:\s*([^;]+);', block)
    assert match, f'{name} is not defined'
    return match.group(1).strip()


def _color(text, background):
    if text.startswith('#'):
        return _hex(text)
    match = re.fullmatch(r'rgba\((\d+),\s*(\d+),\s*(\d+),\s*([\d.]+)\)', text)
    assert match, text
    red, green, blue, alpha = match.groups()
    return _blend((int(red), int(green), int(blue)), float(alpha), background)


def _block(selector):
    """The declarations of the last rule for a selector."""
    matches = re.findall(re.escape(selector) + r'\s*\{([^}]*)\}', CSS)
    assert matches, selector
    return matches[-1]


TEXT_TOKENS = ('--td-muted', '--td-link', '--td-gold', '--td-profit',
               '--td-cap', '--td-old', '--td-stale')


@pytest.mark.parametrize('selector, background', [
    ('.td-app', (255, 255, 255)),
    ('.td-app.td-theme-elite', (0, 0, 0)),
])
def test_text_colours_meet_wcag_aa_in_both_themes(selector, background):
    blocks = re.findall(re.escape(selector) + r'\s*\{([^}]*)\}', CSS)
    declared = '\n'.join(blocks)
    for token in TEXT_TOKENS:
        if token not in declared:
            continue  # inherited from the light theme
        colour = _color(_token(declared, token), background)
        assert _ratio(colour, background) >= 4.5, (selector, token)


def test_the_light_theme_defines_every_text_colour():
    declared = '\n'.join(re.findall(r'\.td-app\s*\{([^}]*)\}', CSS))
    for token in TEXT_TOKENS:
        assert token in declared, token


def test_status_colours_are_visible_on_the_toast_background():
    for kind in ('success', 'info', 'warning', 'error'):
        match = re.search(rf'\.td-toast-{kind}[^{{]*\{{\s*--td-kind:\s*(#\w+)', CSS)
        assert match, kind
        assert _ratio(_hex(match.group(1)), _hex('#1d1d1d')) >= 3, kind


def test_focus_is_always_visible_and_motion_can_be_reduced():
    assert ':focus-visible' in CSS
    assert 'prefers-reduced-motion' in CSS


def test_skip_links_lead_to_real_targets(isolated_shell):  # noqa: ARG001, F811
    async def scenario(user, _shell):
        for label, target in accessibility.SKIP_TARGETS:
            await user.should_see(label)
            assert target.lstrip('#') in ('td-form', 'td-results')
        assert 'focusin' in accessibility.A11Y_SCRIPT
        assert 'Escape' in accessibility.A11Y_SCRIPT

    _drive(scenario)


def test_the_form_and_results_have_ids_to_jump_to(isolated_shell):  # noqa: ARG001, F811
    async def scenario(user, shell):
        elements = [e for e in shell.page.descendants() if e.props.get('id')]
        ids = {e.props['id'] for e in elements}
        assert {'td-form', 'td-results'} <= ids

    _drive(scenario)


def test_controls_without_text_have_a_label():
    """Icon-only buttons added in this phase must be named for screen readers."""
    source = Path(shell_module.__file__).with_name('layout').joinpath(
        'tool_extras.py',
    ).read_text(encoding='utf-8')
    assert source.count('aria-label') >= 4


def test_new_modules_are_reachable_by_plain_imports():
    """PyInstaller only bundles what it can see imported, so nothing may be
    loaded by name at run time."""
    import sys
    import tradedangerous.guiapp.shell  # noqa: F401

    for module in (
        'accessibility', 'browse_data', 'browse_view', 'cli_help', 'presets',
        'wizard', 'layout.tool_extras',
    ):
        assert f'tradedangerous.guiapp.{module}' in sys.modules, module
