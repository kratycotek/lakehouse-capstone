"""Run by hand with: python -m lakehouse.gold. Pause the transform DAG first: both use gold.candidates."""

import logging
import uuid

from lakehouse.gold import build_gold

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
build_gold(f"manual-{uuid.uuid4().hex}")
