"""What to do when a task fails for good. Shared by every DAG."""

import logging

log = logging.getLogger(__name__)


def log_failure(context: dict) -> None:
    """Write one clear error line. Airflow calls this once, after the last retry has failed."""
    ti = context["ti"]
    log.error(
        "FAILED FOR GOOD: %s.%s, day %s, after %s attempt(s). Reason: %s",
        ti.dag_id,
        ti.task_id,
        context.get("ds", "none"),  # runs started by an asset have no day
        ti.try_number,
        context.get("exception"),
    )
