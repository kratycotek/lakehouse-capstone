"""Run by hand with: python -m lakehouse.silver. Pause the transform DAG first: both use silver.candidates."""

import logging
import uuid

from lakehouse.silver import build_silver

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
build_silver(f"manual-{uuid.uuid4().hex}")
