"""describe_dataset: one table's fields, with their meaning and the values they hold."""

import json

from pydantic import Field

from analyst.catalog import Catalog
from analyst.json_values import Json
from analyst.lake import Lake
from analyst.semantic.request import BadRequest, Form

DESCRIPTION = "Show one dataset's fields: what they mean, and example values for text fields."
EXAMPLES = 15


class Args(Form):
    dataset: str = Field(description="Its name, such as dim_channel")


async def describe_dataset(args: Args, catalog: Catalog, lake: Lake) -> str:
    dataset = catalog.model.datasets.get(args.dataset)
    if dataset is None:
        raise BadRequest(f"Unknown dataset '{args.dataset}'. Available: {list(catalog.model.datasets)}")
    table = dataset.at(catalog.release.gold_version)
    fields: list[Json] = []
    for field in dataset.visible_fields.values():
        shown: dict[str, Json] = {"name": field.name, "type": field.datatype, "meaning": field.description}
        if field.datatype == "String":
            rows = await lake.query(
                f'SELECT DISTINCT "{field.name}" AS value FROM {table} ORDER BY 1 LIMIT {EXAMPLES + 1}'
            )
            shown["values"] = [row["value"] for row in rows[:EXAMPLES]]
            shown["more_values"] = len(rows) > EXAMPLES
        fields.append(shown)
    also = f" Also called: {', '.join(dataset.ai_context.synonyms)}." if dataset.ai_context.synonyms else ""
    return f"{dataset.name}: {dataset.description}{also}\n{json.dumps(fields)}"
