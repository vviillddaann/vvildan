"""The data scripts, run against the current models with stand-ins for every download."""

import ast
import zipfile
from pathlib import Path

import pytest
from sqlalchemy import select, union_all

from scripts import (
    import_cities,
    import_location_names,
    populate_city_populations,
    populate_location_names,
    populate_wikidata_city_names,
    populate_wikidata_city_populations,
    populate_wikidata_country_names,
    wikidata_api,
)
from src import database as models

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = sorted(PROJECT_ROOT.glob("scripts/*.py"))
ISTANBUL_ID = "745044"
TURKEY_ID = "298795"
EXPECTED_NAMES = (("ru", "Турция"), ("ru", "Стамбул"))


class OpenEngine:
    """Stands in for the engine: disposing it would drop the in-memory test database."""

    async def dispose(self):
        """Keep the database."""


@pytest.fixture(autouse=True)
def keep_database(monkeypatch):
    monkeypatch.setattr(models, "engine", OpenEngine())


def geonames_row(width: int, columns: dict[int, str]) -> list[str]:
    """Build a row of a GeoNames file from the columns that the scripts read."""
    return [columns.get(index, "") for index in range(width)]


@pytest.fixture
def geonames(monkeypatch, tmp_path):
    """Cached GeoNames files for Turkey, so that nothing is downloaded."""
    monkeypatch.setattr(populate_location_names, "CACHE_DIR", tmp_path)
    country = geonames_row(19, {0: "TR", 16: TURKEY_ID})
    (tmp_path / "countryInfo.txt").write_text("\t".join(country), encoding="utf-8")
    city_columns = {0: ISTANBUL_ID, 1: "Istanbul", 6: "P", 14: "15000000"}
    write_zip(tmp_path / "TR.zip", [geonames_row(15, city_columns)])
    aliases = [
        geonames_row(8, {1: TURKEY_ID, 2: "ru", 3: "Турция"}),
        geonames_row(8, {1: ISTANBUL_ID, 2: "ru", 3: "Стамбул"}),
    ]
    write_zip(tmp_path / "alternatenames" / "TR.zip", aliases)


def write_zip(path: Path, rows: list[list[str]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["\t".join(row) for row in rows]
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("data.txt", "\n".join(lines))


async def make_istanbul(factory):
    turkey = await factory.Country(name="Turkey", iso_code="TR")
    return await factory.City(name="Istanbul", country=turkey, population=0)


async def saved_names() -> set[tuple[str, str]]:
    countries = select(models.CountryName.language_code, models.CountryName.name)
    cities = select(models.CityName.language_code, models.CityName.name)
    async with models.async_session_maker() as session:
        rows = await session.execute(union_all(countries, cities))
        return {tuple(row) for row in rows}


async def saved_population() -> int:
    async with models.async_session_maker() as session:
        return await session.scalar(select(models.City.population))


def sparql_answer(query: str) -> dict:
    if "P1082" in query:
        binding = {"item": "Q406", "population": "16000000", "rank": "x#NormalRank"}
    elif "P1566" in query:
        binding = {"item": "Q406", "code": ISTANBUL_ID}
    else:
        binding = {"item": "Q43", "code": "TR"}
    row = {key: {"value": text} for key, text in binding.items()}
    return {"results": {"bindings": [row]}}


def fake_wikidata(url: str, query_params: dict[str, str]) -> dict:
    """Answer the queries of the Wikidata scripts about Turkey and Istanbul."""
    if url != wikidata_api.API_URL:
        return sparql_answer(query_params["query"])
    labels = {"Q43": "Турция", "Q406": "Стамбул"}
    entities = {}
    for qid in query_params["ids"].split("|"):
        entities[qid] = {"labels": {"ru": {"value": labels[qid]}}}
    return {"entities": entities}


@pytest.mark.parametrize("script", SCRIPTS, ids=lambda path: path.name)
def test_imports_only_existing_models(script):
    tree = ast.parse(script.read_text(encoding="utf-8"))
    missing = [
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == "src.database"
        for alias in node.names
        if not hasattr(models, alias.name)
    ]

    assert not missing


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("dry_run", "expected"),
    [
        (False, ("Turkey", {"Arnavutköy", "Istanbul"})),
        (True, ("Türkiye", set())),
    ],
)
async def test_import_cities(factory, dry_run, expected):
    await factory.Country(name="Türkiye", iso_code="TR")
    rows = [
        {"ident": "LTFM", "municipality": "Arnavutköy", "iso_country": "TR"},
        {"ident": "LTFJ", "municipality": "Pendik", "iso_country": "TR"},
    ]
    for row in rows:
        row["country_name"] = "Turkey"

    totals = await import_cities.import_rows(rows, dry_run=dry_run)

    async with models.async_session_maker() as session:
        cities = set(await session.scalars(select(models.City.name)))
        country = await session.scalar(select(models.Country.name))
    assert totals == (1, 2)
    assert (country, cities) == expected


def test_select_cities_of_large_and_international_airports():
    airport = {"municipality": "Istanbul", "iso_country": "TR", "iata_code": "IST"}
    airports = [
        {**airport, "ident": "large", "type": "large_airport", "scheduled_service": "no"},
        {**airport, "ident": "medium", "type": "medium_airport", "scheduled_service": "yes"},
        {**airport, "ident": "closed", "type": "medium_airport", "scheduled_service": "no"},
        {**airport, "ident": "small", "type": "small_airport", "scheduled_service": "yes"},
    ]
    for row in airports:
        row["name"] = row["ident"]

    selected = import_cities.select_airports(airports, {"TR": "Turkey"})

    assert [row["ident"] for row in selected] == ["large", "medium"]


@pytest.mark.asyncio
async def test_import_location_names(factory):
    await make_istanbul(factory)
    rows = [
        {"entity_type": "country", "entity_key": "tr", "language_code": "ru", "name": "Турция"},
        {
            "entity_type": "city",
            "entity_key": "TR|Istanbul",
            "language_code": "ru",
            "name": "Стамбул",
        },
    ]

    assert await import_location_names.import_rows(rows) == (2, 0)
    assert await import_location_names.import_rows(rows) == (0, 2)
    assert await saved_names() == set(EXPECTED_NAMES)


@pytest.mark.asyncio
async def test_populate_location_names(factory, geonames):
    await make_istanbul(factory)

    await populate_location_names.populate(dry_run=False, language_code="ru")

    assert await saved_names() == set(EXPECTED_NAMES)


@pytest.mark.asyncio
async def test_populate_city_populations(factory, geonames):
    await make_istanbul(factory)

    await populate_city_populations.populate(None, dry_run=False)

    assert await saved_population() == 15_000_000


@pytest.mark.asyncio
async def test_wikidata_scripts(factory, geonames, monkeypatch, tmp_path):
    await make_istanbul(factory)
    monkeypatch.setattr(wikidata_api, "fetch_json", fake_wikidata)
    monkeypatch.setattr(wikidata_api, "REQUEST_DELAY_SECONDS", 0)
    monkeypatch.setattr(populate_wikidata_city_populations, "REQUEST_DELAY_SECONDS", 0)
    for script in (
        populate_wikidata_country_names,
        populate_wikidata_city_names,
        populate_wikidata_city_populations,
    ):
        monkeypatch.setattr(script, "CACHE_FILE", tmp_path / f"{script.__name__}.json")
    monkeypatch.setattr(populate_wikidata_city_populations, "load_existing_city_qids", dict)

    await populate_wikidata_country_names.populate(dry_run=False, refresh=False)
    await populate_wikidata_city_names.populate(dry_run=False, refresh=False)
    await populate_wikidata_city_populations.populate(dry_run=False, refresh=False)

    assert await saved_names() == set(EXPECTED_NAMES)
    assert await saved_population() == 16_000_000
