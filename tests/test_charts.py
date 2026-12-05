import pytest
from pydantic import ValidationError

from agent.charts import ChartSpec, Series, to_plotly


def chart(kind="line", y_reversed=False, colours=("#FF8000", "#FF8000")):
    return ChartSpec(
        kind=kind, title="t", x_label="Lap", y_label="Lap time (s)", y_reversed=y_reversed,
        series=[Series(name=f"D{i}", x=[1, 2], y=[90.1, 89.7], color=c) for i, c in enumerate(colours)],
    )


@pytest.mark.parametrize(("given", "stored"), [
    ("ff8000", "#FF8000"),      # OpenF1's format
    ("#3671c6", "#3671C6"),
    ("orange", None),           # a bad colour is dropped, not an error
    (None, None),
])
def test_colour_is_normalised(given, stored):
    assert Series(name="x", x=[1], y=[1], color=given).color == stored


def test_x_and_y_must_have_the_same_length():
    with pytest.raises(ValidationError, match="x has 3 values but y has 2"):
        Series(name="NOR", x=[1, 2, 3], y=[90.0, 91.0])


def test_teammates_sharing_a_colour_are_told_apart():
    line = to_plotly(chart("line"))
    assert [t.line.dash for t in line.data] == ["solid", "dash"]
    bar = to_plotly(chart("bar"))
    assert [t.marker.pattern.shape for t in bar.data] == ["", "/"]


def test_positions_chart_has_p1_on_top_and_steps():
    fig = to_plotly(chart("step", y_reversed=True))
    assert fig.layout.yaxis.autorange == "reversed"
    assert {t.line.shape for t in fig.data} == {"hv"}
