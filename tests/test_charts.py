from didbaan import charts, forecast


def is_png(b):
    return b.startswith(b"\x89PNG")


def test_forecast_composite_is_capped_to_telegram_width(snap, today):
    from io import BytesIO

    from PIL import Image
    png = charts.forecast("all", forecast.build(snap, today))
    assert is_png(png) and Image.open(BytesIO(png)).width <= 1280


def test_dashboard_and_single_chart_render(snap):
    assert is_png(charts.dashboard(snap, "1405-09"))
    assert is_png(charts.single("spending", snap, "1405-09"))


def test_repeat_render_is_served_from_the_cache(snap):
    a = charts.single("spending", snap, "1405-09")
    assert charts.single("spending", snap, "1405-09") is a
