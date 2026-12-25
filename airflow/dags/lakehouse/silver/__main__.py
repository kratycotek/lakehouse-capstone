"""Run by hand with: python -m lakehouse.silver"""

import logging

from lakehouse.silver import build_silver

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
build_silver()
