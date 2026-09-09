import polars as pl
from pydantic import BaseModel


class PerformanceSummary(BaseModel):
    count: int
    minimum_ms: float | None
    mean_ms: float | None
    p95_ms: float | None
    maximum_ms: float | None


def summarize_durations(
    frame: pl.DataFrame, column: str = "duration_ms"
) -> PerformanceSummary:
    durations = frame.get_column(column).drop_nulls().cast(pl.Float64)
    if durations.is_empty():
        return PerformanceSummary(
            count=0,
            minimum_ms=None,
            mean_ms=None,
            p95_ms=None,
            maximum_ms=None,
        )

    return PerformanceSummary(
        count=len(durations),
        minimum_ms=float(durations.min()),
        mean_ms=float(durations.mean()),
        p95_ms=float(durations.quantile(0.95, interpolation="nearest")),
        maximum_ms=float(durations.max()),
    )
