"""The reason chart: which inputs pushed one patient's score up or down, and by how much."""

from __future__ import annotations

from typing import Any

import altair as alt
import pandas as pd

from readmission_web.fields import feature_label, value_label

# Diverging pair from the house chart palette, checked for colour-blind separation and contrast
# on a white surface. Direction is also shown by the bar's side of zero and in the tooltip.
RAISES = "#ec4647"
LOWERS = "#257de0"
RAISES_TEXT = "Raises risk"
LOWERS_TEXT = "Lowers risk"


def reasons_frame(contributions: list[dict[str, Any]]) -> pd.DataFrame:
    """One row per input, largest effect first, with plain names and values."""
    rows = []
    for item in contributions:
        feature = str(item.get("feature", ""))
        effect = float(item.get("contribution", 0.0))
        rows.append(
            {
                "Input": feature_label(feature),
                "Value": value_label(feature, item.get("value")),
                "Effect": effect,
                "Direction": RAISES_TEXT if effect > 0 else LOWERS_TEXT,
            }
        )
    frame = pd.DataFrame(rows, columns=["Input", "Value", "Effect", "Direction"])
    frame["Label"] = frame["Input"] + " = " + frame["Value"]
    return frame


def reasons_chart(frame: pd.DataFrame) -> alt.Chart:
    order = frame["Label"].tolist()
    height = max(140, 30 * len(frame) + 40)
    return (
        alt.Chart(frame)
        .mark_bar(size=14, cornerRadiusEnd=4)
        .encode(
            x=alt.X(
                "Effect:Q",
                title="Push on the score (log-odds, before calibration)",
                axis=alt.Axis(grid=True, gridOpacity=0.3, tickCount=5),
            ),
            y=alt.Y("Label:N", sort=order, title=None, axis=alt.Axis(labelLimit=320)),
            color=alt.Color(
                "Direction:N",
                scale=alt.Scale(domain=[RAISES_TEXT, LOWERS_TEXT], range=[RAISES, LOWERS]),
                legend=alt.Legend(title=None, orient="top"),
            ),
            tooltip=[
                alt.Tooltip("Input:N"),
                alt.Tooltip("Value:N"),
                alt.Tooltip("Direction:N"),
                alt.Tooltip("Effect:Q", format="+.3f"),
            ],
        )
        .properties(height=height)
    )
