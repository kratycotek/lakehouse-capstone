"""Connection to the Iceberg catalog, shared by everything that reads or writes bronze."""

from pyiceberg.catalog import Catalog, load_catalog


def get_catalog() -> Catalog:
    """Connect to Lakekeeper."""
    return load_catalog(
        "lakekeeper",
        type="rest",
        uri="http://lakekeeper:8181/catalog",
        warehouse="bronze",
        **{"header.X-Iceberg-Access-Delegation": "vended-credentials"},  # ask for temporary STS keys
    )
