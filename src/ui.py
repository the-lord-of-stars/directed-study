from __future__ import annotations

import pandas as pd
import streamlit as st


def apply_style():
    st.markdown("""<style>
    .block-container {max-width: 1320px; padding-top: 2rem;}
    [data-testid="stMetric"] {background:#f7f8fa;border:1px solid #e8eaed;padding:14px;border-radius:10px;}
    .event {border-left:4px solid #d1d5db;padding:10px 14px;margin:8px 0;background:#fafafa;border-radius:0 8px 8px 0;}
    .event-user {border-left-color:#2563eb}.event-assistant {border-left-color:#7c3aed}.event-tool {border-left-color:#f59e0b}
    .signal {background:#fff1f2;border:1px solid #fecdd3;padding:4px 8px;border-radius:5px;color:#9f1239;}
    </style>""", unsafe_allow_html=True)


def common_filters(df: pd.DataFrame, key: str) -> pd.DataFrame:
    datasets = st.multiselect("Dataset", sorted(df.dataset.unique()), default=sorted(df.dataset.unique()), key=f"{key}_dataset")
    current = df[df.dataset.isin(datasets)]
    agents = st.multiselect("Agent", sorted(current.agent.dropna().astype(str).unique()), key=f"{key}_agent")
    if agents:
        current = current[current.agent.astype(str).isin(agents)]
    bands = st.multiselect("Session length band", ["Short", "Medium", "Long"], key=f"{key}_band")
    if bands:
        current = current[current.interaction_band.astype(str).isin(bands)]
    return current


def event_timeline(events: pd.DataFrame):
    for _, row in events.iterrows():
        role = str(row.get("role", "unknown") or "unknown")
        event_type = str(row.get("event_type", ""))
        tool = str(row.get("tool_name", "") or "")
        signal = str(row.get("signal", "") or "")
        header = f"**{role.title()}** · {event_type}" + (f" · `{tool}`" if tool else "")
        st.markdown(f"<div class='event event-{role}'>{header}</div>", unsafe_allow_html=True)
        if signal:
            st.markdown(f"<span class='signal'>Push-back: {signal}</span>", unsafe_allow_html=True)
        content = str(row.get("content", "") or "")
        st.markdown(content[:6000] if content else "_No textual content_", unsafe_allow_html=False)



def decision_timeline(timeline: pd.DataFrame):
    if timeline.empty:
        st.info("No multi-turn human decision points were found in this session.")
        return
    for _, row in timeline.iterrows():
        with st.container(border=True):
            signal = str(row.get("signal", "") or "")
            title = f"Human turn {int(row['turn'])}"
            if signal:
                title += f" · {signal.replace('_', ' ').title()}"
            st.markdown(f"**{title}**")
            st.markdown(str(row["human_turn"]))
            st.caption(f"Agent work before the next human turn: {int(row['tool_events'])} recorded tool event(s)")
            response = str(row.get("agent_response", "") or "")
            if response:
                with st.expander("Agent response / phase endpoint"):
                    st.markdown(response[:8000])
