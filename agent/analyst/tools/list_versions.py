"""list_versions: which versions of the data can still be seen."""

from analyst.catalog import Catalog
from analyst.lake import Lake, Version
from analyst.rows import Row
from analyst.semantic.request import BadRequest
from analyst.tools.results import Result, result_id

DESCRIPTION = (
    "List the current and the older versions of the data that are still kept, newest first, with the days each one held. "
    "Use it when someone asks what older data exists or when the data changed."
)
NOTE = "The SQL finds when the tables changed. Our code then adds the days that each version held, and whether it was checked."


async def list_versions(catalog: Catalog, lake: Lake) -> Result:
    history = await lake.history(catalog.model, catalog.release.gold_version)
    rows = [await _described(version, catalog, lake) for version in history.versions]
    older = sum(version.released_as != catalog.release.gold_version for version in history.versions)
    return Result(
        id=result_id(history.sql, catalog.state),
        kind="versions",
        sql=history.sql,
        rows=rows[: lake.max_rows],
        cut_off=len(rows) > lake.max_rows,
        period="kept for 14 days",
        note=f"{NOTE} There are {older} older versions.",
        state=catalog.state,
        release=catalog.state,
    )


async def _described(version: Version, catalog: Catalog, lake: Lake) -> Row:
    row: Row = {
        "version": version.number,
        "released_as": version.released_as,
        "written": version.written(lake.zone),
    }
    try:
        held = await lake.held(version.number, catalog.model)
        period = held.period
        row |= {
            "days": len(held.days),
            "first_day": period.start.isoformat(),
            "last_day": period.end.isoformat(),
        }
    except BadRequest:  # the tables were there, but without a row
        row |= {"days": 0, "first_day": None, "last_day": None}
    current = version.released_as == catalog.release.gold_version
    return row | {"check": version.check, "status": "current" if current else "older"}
