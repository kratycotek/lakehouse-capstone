"""Turn the SQL of a layer into one short version number that changes only when the logic changes."""

import hashlib

from sqlglot import parse_one


def rules_version(models: dict[str, str]) -> str:
    """Return one fingerprint for all models together. models maps each model name to its compiled SQL."""
    logic = []
    for name, sql in sorted(models.items()):
        # Reading the SQL and writing it out again removes comments, spacing and keyword case.
        clean = parse_one(sql, read="duckdb").sql(dialect="duckdb", comments=False, normalize=True)
        logic.append(f"{name}: {clean}")
    return hashlib.sha256("\n".join(logic).encode()).hexdigest()[:16]
