from __future__ import annotations

import pandas as pd
import plotly.express as px

COLORS = {"SWE-chat": "#2563EB", "CollabSkill": "#E76F51"}


def category_counts(df: pd.DataFrame, column: str, title: str, limit: int = 15):
    counts = (df[column].astype("string").fillna("Unavailable").value_counts().head(limit)
              .rename_axis(column).reset_index(name="Sessions"))
    fig = px.bar(counts, x="Sessions", y=column, orientation="h", title=title)
    fig.update_layout(yaxis={"categoryorder": "total ascending"}, height=390, margin=dict(l=20, r=20, t=55, b=20))
    return fig


def length_distribution(df: pd.DataFrame):
    fig = px.histogram(df, x="event_count", color="dataset", color_discrete_map=COLORS,
                       barmode="overlay", nbins=40, log_y=True,
                       labels={"event_count": "Events per session"}, title="Session length distribution")
    fig.update_layout(height=390, margin=dict(l=20, r=20, t=55, b=20))
    return fig


def role_composition(df: pd.DataFrame):
    totals = df.groupby("dataset")[["user_events", "assistant_events", "tool_events"]].sum().reset_index()
    long = totals.melt("dataset", var_name="Role", value_name="Events")
    fig = px.bar(long, x="dataset", y="Events", color="Role", title="Recorded event composition")
    fig.update_layout(height=390, margin=dict(l=20, r=20, t=55, b=20))
    return fig


def sample_comparison(population: pd.DataFrame, sample: pd.DataFrame):
    pop = population.groupby(["dataset", "interaction_band"], observed=True).size().rename("count").reset_index()
    pop["Group"] = "Eligible population"
    sam = sample.groupby(["dataset", "interaction_band"], observed=True).size().rename("count").reset_index()
    sam["Group"] = "Selected sample"
    both = pd.concat([pop, sam], ignore_index=True)
    both["Share"] = both["count"] / both.groupby(["dataset", "Group"])["count"].transform("sum")
    fig = px.bar(both, x="interaction_band", y="Share", color="Group", facet_col="dataset",
                 barmode="group", title="Length-band coverage: sample vs population")
    fig.update_yaxes(tickformat=".0%")
    fig.update_layout(height=390, margin=dict(l=20, r=20, t=65, b=20))
    return fig

