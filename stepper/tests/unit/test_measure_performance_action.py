import json
from unittest.mock import AsyncMock, Mock

import pytest

from stepper.engine.actions.measurement import MeasurePerformanceAction
from stepper.engine.interfaces import StepConfig


@pytest.mark.parametrize(
    ("load_time_ms", "expected_status"),
    [(2999, "passed"), (3000, "passed"), (3001, "failed")],
    ids=["below-threshold", "at-threshold", "above-threshold"],
)
async def test_performance_threshold_preserves_measurements(
    tmp_path, load_time_ms, expected_status,
):
    url = "https://example.test/"
    threshold_ms = 3000
    output_path = tmp_path / "artifacts" / "performance.json"
    metrics = {
        "load_time_ms": load_time_ms,
        "dom_content_loaded_ms": 120,
        "first_paint_ms": 90,
    }
    page = Mock(goto=AsyncMock(), evaluate=AsyncMock(return_value=metrics))
    step = StepConfig(
        action="measure_performance",
        description="Measure page load time",
        url=url,
        extra={"threshold_ms": threshold_ms, "output_path": str(output_path)},
    )

    result = await MeasurePerformanceAction().execute(page, step, None)

    assert json.loads(output_path.read_text(encoding="utf-8")) == {
        **metrics, "url": url, "threshold_ms": threshold_ms,
    }
    assert result.status == expected_status
    if expected_status == "failed":
        assert f"{load_time_ms}ms" in result.error
        assert f"{threshold_ms}ms" in result.error
