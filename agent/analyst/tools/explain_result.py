"""explain_result: where a number comes from."""

import json

from pydantic import Field

from analyst.catalog import Catalog
from analyst.semantic.request import BadRequest, Form
from analyst.tools.results import Results

DESCRIPTION = "Explain an earlier result: its SQL, formulas, tables, dates and model version."


class Args(Form):
    query: str = Field(description="The result's id, from its first line")


def explain_result(args: Args, catalog: Catalog, results: Results) -> str:
    result = results.get(args.query)
    if result is None:
        raise BadRequest(f"There is no result '{args.query}' any more. Run the query again")
    if result.release != catalog.state:
        raise BadRequest(
            f"Result '{args.query}' is from {result.release}, before the last release. Run the query again"
        )
    metrics = catalog.model.metrics
    explained = result.model_dump(exclude={"rows"}) | {
        "published_at": catalog.release.published_at.isoformat(),
        "definitions": {n: metrics[n].description for n in result.metrics if n in metrics},
        "formulas": {n: metrics[n].expression.sql for n in result.metrics if n in metrics},
    }
    return f"Query {result.id} explained\n{json.dumps(explained)}"
