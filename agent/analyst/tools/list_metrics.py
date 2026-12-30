"""list_metrics: every metric with its meaning, formula and other names."""

import json

from analyst.semantic.catalog import Catalog

DESCRIPTION = "List every metric with its definition, formula and synonyms, from the Ossie file."


def list_metrics(catalog: Catalog) -> str:
    metrics = [
        {
            "name": metric.name,
            "definition": metric.description,
            "synonyms": metric.ai_context.synonyms,
            "group": metric.extended_metadata.group_labels,
            "formula": metric.expression.sql,
        }
        for metric in catalog.model.metrics.values()
    ]
    return f"{len(metrics)} metrics, model {catalog.model.version}\n{json.dumps(metrics)}"
