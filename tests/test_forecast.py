import time

from didbaan import forecast


def test_forecast_builds_quickly(snap, today):
    t = time.process_time()
    fc = forecast.build(snap, today)
    assert time.process_time() - t < 1.0               # about 20 ms in practice; this is a guard against a 100x slowdown
    assert fc["enough"]
    assert fc["month_end"]["method"]


def test_forecast_is_json_serialisable(snap, today):
    import json
    json.dumps(forecast.build(snap, today), default=str)
