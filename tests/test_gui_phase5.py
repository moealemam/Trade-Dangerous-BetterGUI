"""Phase 5: the Station, System and Commodity pages."""

# ruff: noqa: SLF001

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from sqlalchemy import select

from tradedangerous import TradeORM

from tradedangerous.db import legality

from tradedangerous.db.legality import StationRules

from tradedangerous.db.orm_models import Item, Station, System

from tradedangerous.guiapp import browse_data as data

from .helpers import isolated_trade_env  # noqa: F401


@pytest.fixture
def session(isolated_trade_env):  # noqa: F811, ARG001

    handle = TradeORM()

    yield handle.session

    handle.close(final=True)

    handle.engine.dispose()


def _ids(session, system, station, item):

    station_id = session.scalars(select(Station.station_id).join(System).where(Station.name == station, System.name == system)).one()

    item_id = session.scalars(select(Item.item_id).where(Item.name == item)).one()

    return station_id, item_id


# -- finding by name ---------------------------------------------------------


def test_names_starting_with_the_text_come_first(session):

    found = data.find_names(session, "system", "sol")

    assert found and found[0].name == "Sol"

    assert [m.name for m in data.find_names(session, "system", "ol")][0:1] != []

    assert data.find_names(session, "system", "") == []

    assert data.find_names(session, "planet", "sol") == []


def test_a_station_match_says_which_system_it_is_in(session):

    found = data.find_names(session, "station", "daedalus")

    assert (found[0].name, found[0].system) == ("Daedalus", "Sol")


def test_wildcards_in_the_text_are_just_text(session):

    assert data.find_names(session, "system", "%") == []

    assert data.find_names(session, "item", "_") == []


# -- station -----------------------------------------------------------------


def test_a_station_page_has_its_market_and_services(session):

    page = data.load_page(session, "station", "Daedalus", system="Sol")

    assert (page.name, page.system, page.pad) == ("Daedalus", "Sol", "L")

    assert page.ls_from_star == 211

    assert page.type_name == "Orbis Starport"

    assert page.services["shipyard"] == "Y"

    assert page.market

    gold = next(row for row in page.market if row["item"] == "Gold")

    assert (gold["pays"], gold["charges"]) == (44301, 45258)

    assert gold["supply_units"] == 34322

    assert page.age is not None and page.age > 0

    assert page.distance is None


def test_a_side_the_station_does_not_trade_is_blank_not_free(session):

    page = data.load_page(session, "station", "Daedalus", system="Sol")

    only_buys = [row for row in page.market if row["charges"] is None]

    assert only_buys and all(row["pays"] for row in only_buys)


def test_distance_is_measured_from_the_origin(session):

    page = data.load_page(session, "station", "Daedalus", system="Sol", origin="Sirius")

    assert page.distance == pytest.approx((6.25**2 + 1.28125**2 + 5.75**2) ** 0.5)


def test_an_unknown_station_is_none(session):

    assert data.load_page(session, "station", "Nowhere") is None

    assert data.load_page(session, "station", "Daedalus", system="Lave") is None

    assert data.load_page(session, "galaxy", "Sol") is None


def test_legality_unknown_is_not_the_same_as_nothing_prohibited(session):

    station_id, item_id = _ids(session, "Sol", "Daedalus", "Gold")

    legality.ensure_schema(session.get_bind())

    before = data.load_page(session, "station", "Daedalus", system="Sol")

    assert before.legality_known is False

    assert {row["legality"] for row in before.market} == {"unknown"}

    legality.store(session, [StationRules(station_id, datetime.now(timezone.utc), (item_id,))])

    session.commit()

    after = data.load_page(session, "station", "Daedalus", system="Sol")

    assert after.legality_known is True

    by_item = {row["item"]: row["legality"] for row in after.market}

    assert by_item["Gold"] == "illegal"

    assert {v for k, v in by_item.items() if k != "Gold"} == {"legal"}


# -- system ------------------------------------------------------------------


def test_a_system_page_lists_stations_and_neighbours(session):

    page = data.load_page(session, "system", "Sol", radius=20)

    assert (page.x, page.y, page.z) == (0.0, 0.0, 0.0)

    names = [row["station"] for row in page.stations]

    assert "Daedalus" in names

    # Closest to the star first.

    known = [row["ls"] for row in page.stations if row["ls"]]

    assert known == sorted(known)

    distances = [row["distance"] for row in page.nearby]

    assert distances == sorted(distances)

    assert all(d <= 20 for d in distances)

    assert "Sol" not in [row["system"] for row in page.nearby]

    assert "Sirius" in [row["system"] for row in page.nearby]


def test_nearby_respects_the_radius(session):

    close = data.load_page(session, "system", "Sol", radius=9).nearby

    wide = data.load_page(session, "system", "Sol", radius=40).nearby

    assert len(close) < len(wide)

    assert {row["system"] for row in close} <= {row["system"] for row in wide}


@pytest.mark.parametrize("radius", [None, 0, -5, float("nan"), "far", 1e9])
def test_a_silly_radius_falls_back_to_something_sane(session, radius):

    page = data.load_page(session, "system", "Sol", radius=radius)

    assert 0 < page.radius <= data.MAX_RADIUS


# -- commodity ---------------------------------------------------------------


def test_a_commodity_page_finds_the_best_buy_and_sell(session):

    page = data.load_page(session, "item", "Gold")

    assert page.category

    assert page.buy and page.sell

    prices = [row["price"] for row in page.buy]

    assert prices == sorted(prices)

    sells = [row["price"] for row in page.sell]

    assert sells == sorted(sells, reverse=True)

    assert page.best_buy == prices[0] and page.best_sell == sells[0]

    assert page.spread == page.best_sell - page.best_buy

    # Unfiltered by place, so nothing is measured.

    assert page.origin is None and page.radius is None

    assert all(row["distance"] is None for row in page.buy)


def test_stations_that_do_not_trade_a_side_are_left_out_of_it(session):

    page = data.load_page(session, "item", "Gold")

    assert all(row["price"] > 0 and row["units"] != 0 for row in page.buy + page.sell)


def test_near_a_system_only_closer_markets_count(session):

    everywhere = data.load_page(session, "item", "Gold")

    near = data.load_page(session, "item", "Gold", origin="Sol", radius=1)

    assert near.origin == "Sol" and near.radius == 1

    assert {row["system"] for row in near.buy + near.sell} == {"Sol"}

    assert len(near.buy) <= len(everywhere.buy)

    assert all(row["distance"] == 0 for row in near.buy)


def test_a_far_cheaper_market_does_not_hide_a_near_one(session):

    page = data.load_page(session, "item", "Gold", origin="Sol", radius=1)

    assert page.buy, "the nearby market is still found"


def test_selling_prices_carry_legality_and_buying_does_not(session):

    station_id, item_id = _ids(session, "Sol", "Daedalus", "Gold")

    legality.ensure_schema(session.get_bind())

    legality.store(session, [StationRules(station_id, datetime.now(timezone.utc), (item_id,))])

    session.commit()

    page = data.load_page(session, "item", "Gold", origin="Sol", radius=1)

    sell_here = next(r for r in page.sell if r["station"] == "Daedalus")

    assert sell_here["legality"] == "illegal"

    assert all(row["legality"] is None for row in page.buy)


def test_an_unknown_commodity_is_none(session):

    assert data.load_page(session, "item", "Unobtainium") is None


def test_spread_needs_both_sides():

    page = data.ItemPage("X", "Y", None, None, None, None)

    assert page.spread is None

    page.buy = [{"price": 100}]

    assert page.spread is None

    page.sell = [{"price": 90}]

    # It can be negative; that's information, not an error.

    assert page.spread == -10


def test_ages_are_in_days():

    now = datetime(2026, 12, 19, tzinfo=timezone.utc)

    assert data.age_in_days(now - timedelta(hours=12), now) == pytest.approx(0.5)

    assert data.age_in_days(now - timedelta(days=3), now) == pytest.approx(3)

    assert data.age_in_days(None) is None

    assert data.age_in_days("garbage") is None

    # Never negative, even if a clock is ahead.

    assert data.age_in_days(now + timedelta(days=1), now) == 0


# -- the page ----------------------------------------------------------------

import asyncio  # noqa: E402

from nicegui import ui  # noqa: E402

from nicegui.testing.user_simulation import user_simulation  # noqa: E402

import tradedangerous.guiapp.shell as shell_module  # noqa: E402

from tradedangerous.guiapp.entities import Entity  # noqa: E402

from tradedangerous.guiapp.gui_search import GuiSearchService  # noqa: E402

from tradedangerous.guiapp.layout.entity_menu import entity_actions  # noqa: E402

from tradedangerous.guiapp.profiles import GuiStore  # noqa: E402

from tradedangerous.guiapp.shell import AppShell  # noqa: E402


@pytest.fixture
def real_service(isolated_trade_env, monkeypatch):  # noqa: F811, ARG001
    """The page's own database access, over the fixture database."""

    monkeypatch.setattr(shell_module, "save_gui_store", lambda *_a, **_k: None)

    service = GuiSearchService()

    monkeypatch.setattr(shell_module, "get_gui_search_service", lambda: service)

    yield service

    service.engine.dispose()


def _browse(scenario, location=None, **values):

    shells = []

    def root() -> None:

        store = GuiStore.default()

        store.data_mode = "crowdsourced"

        store.selected_command = "browse"

        store.location_system = location

        store.get_or_create_draft("browse").main_values.update(values)

        shells.append(AppShell(store))

        shells[-1].build()

    async def run() -> None:

        async with user_simulation(root) as user:
            await user.open("/")

            await scenario(user, shells[-1])

    asyncio.run(run())


def test_the_page_starts_empty_with_a_hint(real_service):  # noqa: ARG001

    async def scenario(user, _shell):

        await user.should_see("Search for a station")

    _browse(scenario)


def test_a_station_page_shows_what_it_knows(real_service):  # noqa: ARG001

    async def scenario(user, _shell):

        await user.should_see("Orbis Starport")

        await user.should_see("Market")

        await user.should_see("table-browse-market" if False else "Market")

        assert user.find(marker="table-browse-market").elements

        await user.should_see("isn't known what this station prohibits")

    _browse(scenario, kind="station", name="Daedalus", system="Sol")


def test_a_system_page_shows_stations_and_neighbours(real_service):  # noqa: ARG001

    async def scenario(user, _shell):

        await user.should_see("Stations")

        await user.should_see("Nearby systems")

        await user.should_see("Sirius")

    _browse(scenario, location="Sirius", kind="system", name="Sol")


def test_a_commodity_page_says_how_far_it_looked(real_service):  # noqa: ARG001

    async def scenario(user, _shell):

        await user.should_see("Where to buy")

        await user.should_see("Where to sell")

        await user.should_see("anywhere in the galaxy")

    _browse(scenario, kind="item", name="Gold")


def test_a_commodity_page_near_you_says_so(real_service):  # noqa: ARG001

    async def scenario(user, _shell):

        await user.should_see("within 50 ly of Sol")

    _browse(scenario, location="Sol", kind="item", name="Gold")


def test_a_name_that_is_not_there_says_so(real_service):  # noqa: ARG001

    async def scenario(user, _shell):

        await user.should_see("Nowhere was not found.")

    _browse(scenario, kind="station", name="Nowhere")


def test_places_and_goods_offer_their_page_first(real_service):  # noqa: ARG001

    async def scenario(_user, shell):

        def labels(entity):

            return [action.label for action in entity_actions(shell, entity)]

        assert labels(Entity("station", "Daedalus", "Sol"))[0] == "Open station page"

        assert labels(Entity("system", "Sol", "Sol"))[0] == "Open system page"

        assert labels(Entity("item", "Gold", "Sol"))[0] == "Open commodity page"

        # Ships have no page.

        assert "page" not in " ".join(labels(Entity("ship", "Cobra", None)))

    _browse(scenario)


def test_following_a_link_goes_there_and_back_returns(real_service):  # noqa: ARG001

    async def scenario(user, shell):

        await user.should_see("Orbis Starport")

        await shell.browse_entity(Entity("system", "Sol", "Sol"))

        values = shell._browse_values()

        assert (values["kind"], values["name"], values.get("system")) == ("system", "Sol", None)

        await user.should_see("Nearby systems")

        assert shell.session.selected_command == "browse"

        await shell.browse_entity(Entity("item", "Gold", "Sol"))

        await user.should_see("Where to buy")

        assert len(shell.browse_trail) == 2

        await shell.browse_back()

        await user.should_see("Nearby systems")

        await shell.browse_back()

        await user.should_see("Orbis Starport")

        assert shell.browse_trail == []

        # Nothing left: Back does nothing.

        await shell.browse_back()

        assert shell._browse_values()["name"] == "Daedalus"

    _browse(scenario, kind="station", name="Daedalus", system="Sol")


def test_looking_at_the_same_page_again_does_not_grow_the_trail(real_service):  # noqa: ARG001

    async def scenario(_user, shell):

        await shell.browse_entity(Entity("station", "Daedalus", "Sol"))

        await shell.browse_entity(Entity("station", "Daedalus", "Sol"))

        assert shell.browse_trail == []

    _browse(scenario, kind="station", name="Daedalus", system="Sol")


def test_typing_a_name_offers_matches_and_picking_opens_it(real_service):  # noqa: ARG001

    async def scenario(user, shell):

        box = user.find(kind=ui.input, marker="browse-name").elements.pop()

        box.value = "daed"

        await user.should_see(marker="browse-match", retries=30)

        user.find(marker="browse-match").click()

        await user.should_see("Orbis Starport")

        assert shell._browse_values()["name"] == "Daedalus"

    _browse(scenario, kind="station")


def test_switching_kind_clears_the_page(real_service):  # noqa: ARG001

    async def scenario(user, shell):

        await user.should_see("Orbis Starport")

        await shell.show_in_browser("system", "")

        await user.should_see("Search for a station")

        assert shell._browse_values().get("name") is None

    _browse(scenario, kind="station", name="Daedalus", system="Sol")
