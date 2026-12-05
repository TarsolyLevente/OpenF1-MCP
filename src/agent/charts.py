"""What the agent returns: a text answer plus an optional chart, and how to draw that chart."""

from __future__ import annotations

import re
from typing import Literal

import plotly.graph_objects as go
from pydantic import BaseModel, Field, field_validator, model_validator

_HEX_COLOUR = re.compile(r"#?([0-9a-fA-F]{6})")


class Series(BaseModel):
    """One line / set of bars, usually one driver or team."""

    name: str = Field(description='Legend label, e.g. "NOR" or "Lando Norris"')
    x: list[float | str] = Field(description="Lap numbers, driver names, dates, ...")
    y: list[float] = Field(description="Values from tool results, same length as x")
    color: str | None = Field(
        default=None,
        description='Hex colour, e.g. the driver\'s team_colour "#FF8000"; null if unknown',
    )

    @field_validator("color", mode="before")
    @classmethod
    def _normalise_colour(cls, value: object) -> str | None:
        # OpenF1 gives "FF8000" (no '#'). A bad colour shouldn't fail the whole answer, so drop it.
        if isinstance(value, str) and (match := _HEX_COLOUR.fullmatch(value.strip())):
            return f"#{match.group(1).upper()}"
        return None

    @model_validator(mode="after")
    def _same_length(self) -> Series:
        if len(self.x) != len(self.y):
            raise ValueError(f"series {self.name!r}: x has {len(self.x)} values but y has {len(self.y)}")
        return self


class ChartSpec(BaseModel):
    kind: Literal["line", "bar", "scatter", "step"] = Field(
        description="line: values over laps/time. bar: compare drivers or teams. "
                    "scatter: unconnected points. step: values that jump, e.g. position per lap."
    )
    title: str
    x_label: str
    y_label: str = Field(description='Include the unit, e.g. "Lap time (s)"')
    series: list[Series] = Field(min_length=1)
    y_reversed: bool = Field(default=False, description="True for positions, so P1 is at the top")


class F1Answer(BaseModel):
    answer: str = Field(description="The answer in Markdown, short, naming the event and session the data is from")
    chart: ChartSpec | None = Field(
        default=None,
        description="Always give a chart of the tool data behind the answer; null only if no tool returned any numbers",
    )


def to_plotly(spec: ChartSpec) -> go.Figure:
    fig = go.Figure()
    used_colours: set[str] = set()
    for series in spec.series:
        # Teammates share a team colour: draw the second one dashed (or hatched) to tell them apart.
        repeat = series.color is not None and series.color in used_colours
        if series.color:
            used_colours.add(series.color)

        if spec.kind == "bar":
            fig.add_bar(
                name=series.name, x=series.x, y=series.y,
                marker=dict(color=series.color, pattern_shape="/" if repeat else ""),
            )
        else:
            fig.add_scatter(
                name=series.name, x=series.x, y=series.y,
                mode="markers" if spec.kind == "scatter" else "lines+markers",
                line=dict(color=series.color, dash="dash" if repeat else "solid",
                          shape="hv" if spec.kind == "step" else "linear"),
                marker=dict(color=series.color, size=5),
            )

    fig.update_layout(
        title=spec.title,
        xaxis_title=spec.x_label,
        yaxis_title=spec.y_label,
        barmode="group",
        hovermode="x unified",
        showlegend=len(spec.series) > 1,
    )
    if spec.y_reversed:
        fig.update_yaxes(autorange="reversed")
    return fig
