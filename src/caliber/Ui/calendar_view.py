"""Read-only week view of calendar events. All times are shown in UTC."""

from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta

import plotly.graph_objects as go
import streamlit as st

# Change these if your event JSON uses different keys.
TITLE_KEY = "title"
START_KEY = "start_at"
END_KEY = "end_at"

FetchEvents = Callable[[datetime, datetime], list[dict]]


def week_bounds(day: date) -> tuple[datetime, datetime]:
    """Monday 00:00 UTC of the week containing day, and the Monday after."""
    monday = day - timedelta(days=day.weekday())
    start = datetime.combine(monday, time.min, tzinfo=UTC)
    return start, start + timedelta(days=7)


def to_blocks(events: list[dict], week_start: datetime) -> list[dict]:
    """One block per event per day, so events crossing midnight are split."""
    blocks = []
    for event in events:
        start = datetime.fromisoformat(str(event[START_KEY])).astimezone(UTC)
        end = datetime.fromisoformat(str(event[END_KEY])).astimezone(UTC)
        for offset in range(7):
            day_start = week_start + timedelta(days=offset)
            begin = max(start, day_start)
            finish = min(end, day_start + timedelta(days=1))
            if begin >= finish:
                continue
            blocks.append({
                "day": offset,
                "from_hour": (begin - day_start).total_seconds() / 3600,
                "hours": (finish - begin).total_seconds() / 3600,
                "title": str(event[TITLE_KEY]),
                "label": f"{start:%H:%M}-{end:%H:%M}",
            })
    return blocks


def build_figure(blocks: list[dict], week_start: datetime) -> go.Figure:
    days = [f"{week_start + timedelta(days=i):%a %d %b}" for i in range(7)]
    first = min([8.0] + [b["from_hour"] for b in blocks])
    last = max([18.0] + [b["from_hour"] + b["hours"] for b in blocks])

    fig = go.Figure(go.Bar(
        x=[days[b["day"]] for b in blocks],
        y=[b["hours"] for b in blocks],
        base=[b["from_hour"] for b in blocks],
        text=[b["title"] for b in blocks],
        customdata=[[b["title"], b["label"]] for b in blocks],
        hovertemplate="%{customdata[0]}<br>%{customdata[1]} UTC<extra></extra>",
        textposition="inside",
        insidetextanchor="start",
        textangle=0,
        marker={"color": "#2F6F8F", "line": {"color": "#FFFFFF", "width": 1}},
        textfont={"color": "#FFFFFF"},
    ))
    fig.update_xaxes(categoryorder="array", categoryarray=days,
                     range=[-0.5, 6.5], side="top")
    ticks = list(range(int(first), int(last) + 2))
    fig.update_yaxes(range=[last + 0.25, first - 0.25], tickvals=ticks,
                     ticktext=[f"{h:02d}:00" for h in ticks])
    fig.update_layout(height=650, bargap=0.08, showlegend=False,
                      margin={"l": 0, "r": 0, "t": 40, "b": 0})
    return fig


def render_calendar(fetch_events: FetchEvents) -> None:
    st.subheader("Calendar")
    picked = st.date_input("Week of", value=datetime.now(UTC).date())
    start, end = week_bounds(picked)
    try:
        events = fetch_events(start, end)
    except Exception as error:  # show API problems on the page
        st.error(f"Could not load events: {error}")
        return
    if not events:
        st.info("No events this week. Pick another date or ask the agent to add one.")
    blocks = to_blocks(events, start)
    st.plotly_chart(build_figure(blocks, start))
