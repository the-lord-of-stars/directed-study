from pathlib import Path

import pandas as pd
import streamlit as st

from src.charts import category_counts, length_distribution, role_composition, sample_comparison
from src.data_access import (DataPaths, DataSourceError, build_collab_summary, build_swe_summary,
                             build_decision_timeline, load_collab_events, load_swe_events, validate_sources)
from src.sampling import SampleConfig, filter_interaction_rich, resolve_uploaded_sample, select_diverse_sample
from src.ui import apply_style, common_filters, decision_timeline, event_timeline

st.set_page_config(page_title="Human–Agent Interaction Explorer", page_icon="◈", layout="wide")
apply_style()
ROOT = Path(__file__).resolve().parent
PATHS = DataPaths.from_root(ROOT)


@st.cache_data(show_spinner="Building source-backed session summaries…")
def load_summaries():
    validate_sources(PATHS)
    swe = build_swe_summary(PATHS)
    collab = build_collab_summary(PATHS)
    return swe, collab, pd.concat([swe, collab], ignore_index=True)


try:
    swe, collab, sessions = load_summaries()
except DataSourceError as exc:
    st.error(str(exc)); st.stop()

st.title("Human–Agent Interaction Explorer")
st.caption("Explore observable interaction signals, construct a diversity-oriented sample, and inspect sessions before LLM segmentation.")
page = st.sidebar.radio("Workspace", ["POC findings", "CollabSkill pilot", "User consistency", "Dataset overview", "Interaction signals", "Representative sampling", "Session inspector"])
st.sidebar.caption("SWE-chat + CollabSkill · local source files")

if page == "POC findings":
    st.header("Paper-aligned analysis of 24 SWE-chat sessions")
    analysis = pd.read_csv(ROOT / "outputs" / "swe_chat_poc_session_analysis.csv")
    examples = pd.read_csv(ROOT / "outputs" / "swe_chat_poc_transition_examples.csv")
    phases = pd.read_csv(ROOT / "outputs" / "swe_chat_phase_annotations.csv")
    phase_summary = pd.read_csv(ROOT / "outputs" / "swe_chat_phase_summary.csv")
    transition_events = pd.read_csv(ROOT / "outputs" / "swe_chat_transition_event_counts.csv")
    level_counts = analysis["dominant_paper_level"].value_counts()
    l4_sessions = int(analysis["observed_mode_sequence"].str.contains("L4", na=False).sum())
    l2_sessions = int(analysis["observed_mode_sequence"].str.contains("L2", na=False).sum())
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Sessions analyzed", len(analysis))
    c2.metric("Dominant L3 Consultant", f"{int(level_counts.get('L3', 0))} / {len(analysis)}")
    c3.metric("Sessions containing L2", l2_sessions)
    c4.metric("Sessions with L4 checkpoint", l4_sessions)
    st.success("Feasibility verdict: proceed, using paper-defined autonomy mode and intervention event as separate labels.")
    st.warning("These levels describe agent interaction design. Phase-level use is an analytical extension. This interaction-rich sample does not estimate population prevalence.")
    st.subheader("Corrected interpretation")
    st.markdown("""
- **L3 Consultant dominates (21/24):** the agent usually plans and executes, while the user supplies feedback, preferences, expertise, or requested changes.
- **L2 appears in four sessions and dominates two:** these cases contain genuine shared planning or execution, including human-run deployment or review work.
- **L4 appears as a checkpoint in 10 sessions:** commit, push, PR, or permission-to-proceed events are approval, not takeover.
- **L1 dominates one session:** the user supplies detailed workflow planning and invokes a specified subtask.
- **L5 does not appear:** temporary silence is not Observer; strict L5 permits monitoring and emergency stop but no ordinary user intervention.
""")
    st.subheader("Phase-level proof of concept")
    p1, p2, p3, p4 = st.columns(4)
    p1.metric("Annotated phases", len(phases))
    p2.metric("Median phases / session", f"{phase_summary.phase_count.median():.0f}")
    p3.metric("Multi-phase sessions", f"{int(phase_summary.multiple_meaningful_phases.sum())} / {len(phase_summary)}")
    p4.metric("Sessions with mode transition", f"{int(phase_summary.mode_transition.sum())} / {len(phase_summary)}")
    st.caption("Provisional LLM-assisted coding: 94 high-confidence and 15 medium-confidence phases. Counts establish feasibility in this selected sample, not population prevalence or annotation reliability.")
    left, right = st.columns([1, 1])
    with left:
        st.markdown("**Phases by observed autonomy mode**")
        mode_counts = phases.observed_autonomy_mode.value_counts().rename_axis("mode").reset_index(name="phase_count")
        st.dataframe(mode_counts, hide_index=True, width="stretch")
    with right:
        st.markdown("**Events at mode-transition boundaries**")
        st.dataframe(transition_events.head(8), hide_index=True, width="stretch")
    st.subheader("Review phase annotations")
    phase_session = st.selectbox("Phase-annotated session", phases.session_id.drop_duplicates().tolist())
    phase_view = phases[phases.session_id == phase_session]
    st.dataframe(phase_view, hide_index=True, width="stretch", height=390)
    st.download_button("Download phase annotations", phases.to_csv(index=False), "swe_chat_phase_annotations.csv", "text/csv")
    st.subheader("Paper-aligned examples")
    st.dataframe(examples, hide_index=True, width="stretch", height=390)
    st.subheader("All 24 session assessments")
    selected_levels = st.multiselect("Dominant paper level", sorted(analysis.dominant_paper_level.unique()), default=sorted(analysis.dominant_paper_level.unique()))
    shown = analysis[analysis.dominant_paper_level.isin(selected_levels)]
    st.dataframe(shown, hide_index=True, width="stretch", height=520)
    st.download_button("Download paper-aligned assessment", analysis.to_csv(index=False), "swe_chat_poc_paper_aligned.csv", "text/csv")
    with st.expander("Definitions and interpretation boundary"):
        st.markdown("""
**L1 Operator:** user manages long-term planning and invokes or approves agent actions.  
**L2 Collaborator:** user and agent jointly plan, delegate, execute, and transfer control.  
**L3 Consultant:** agent leads; user contributes expertise, preferences, and feedback.  
**L4 Approver:** agent seeks the user only for blockers, consequential actions, or approval.  
**L5 Observer:** agent plans and executes everything; the user can only monitor, audit, or emergency-stop it.

The logs show observed modes and subsequent events. They do not establish which alternative agent response would have been best.
""")

elif page == "CollabSkill pilot":
    st.header("CollabSkill also contains phase-level autonomy transitions")
    phases = pd.read_csv(ROOT / "outputs" / "collabskill_phase_annotations.csv")
    phase_summary = pd.read_csv(ROOT / "outputs" / "collabskill_phase_summary.csv")
    transition_events = pd.read_csv(ROOT / "outputs" / "collabskill_level_transition_events.csv")
    mode_counts = phases.observed_autonomy_mode.value_counts().reindex(["L1", "L2", "L3", "L4", "L5"], fill_value=0)
    session_coverage = phases.groupby("observed_autonomy_mode").session_id.nunique().reindex(["L1", "L2", "L3", "L4", "L5"], fill_value=0)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Sessions analyzed", len(phase_summary))
    c2.metric("Annotated phases", len(phases))
    c3.metric("Multi-phase sessions", f"{int(phase_summary.multiple_phases.sum())} / {len(phase_summary)}")
    c4.metric("Sessions with level transition", f"{int(phase_summary.mode_transition.sum())} / {len(phase_summary)}")
    st.success("Feasibility result: meaningful phases and L1–L4 transitions can be identified in CollabSkill using the same framework as SWE-chat.")
    st.warning("This is a diversity-oriented 16-session pilot with one LLM-assisted coding pass. The framework defines system-level autonomy; phase-level labels are an analytical extension and do not estimate population prevalence.")

    left, right = st.columns([1, 1])
    with left:
        st.subheader("Phase distribution")
        distribution = pd.DataFrame({"level": mode_counts.index, "phase_count": mode_counts.values, "sessions_containing_level": session_coverage.values})
        st.bar_chart(distribution.set_index("level")[["phase_count"]], x_label="Observed autonomy mode", y_label="Annotated phases")
        st.dataframe(distribution, hide_index=True, width="stretch")
    with right:
        st.subheader("Transition evidence")
        st.metric("Level-transition boundaries", int(phases.is_mode_transition.sum()))
        st.dataframe(transition_events, hide_index=True, width="stretch", height=315)

    st.subheader("Session trajectories")
    trajectories = (phases.sort_values(["session_id", "phase_id"])
                    .groupby("session_id")
                    .agg(agent=("agent", "first"), task_source=("task_source", "first"),
                         phases=("phase_id", "count"),
                         trajectory=("observed_autonomy_mode", lambda s: " → ".join(s)),
                         transitions=("is_mode_transition", "sum"))
                    .reset_index())
    st.dataframe(trajectories, hide_index=True, width="stretch", height=360)

    st.subheader("Inspect phase evidence")
    phase_session = st.selectbox("CollabSkill session", phases.session_id.drop_duplicates().tolist())
    phase_view = phases[phases.session_id == phase_session]
    st.dataframe(phase_view, hide_index=True, width="stretch", height=430)
    st.download_button("Download CollabSkill phase annotations", phases.to_csv(index=False), "collabskill_phase_annotations.csv", "text/csv")

    with st.expander("L1–L5 definitions and interpretation"):
        st.markdown("""
**L1 Operator:** user controls planning and invokes or approves agent actions.  
**L2 Collaborator:** user and agent jointly plan, delegate, execute, and transfer control.  
**L3 Consultant:** agent leads; user contributes expertise, preferences, and feedback.  
**L4 Approver:** agent works independently and involves the user for blockers, consequential actions, or approval.  
**L5 Observer:** agent plans and executes completely; the user can only monitor, audit, or emergency-stop.

Repeated phases with the same level can still be meaningful task phases. A **level transition** is counted only when adjacent phases have different observed autonomy modes.
""")

elif page == "User consistency":
    st.header("Cross-session user consistency")
    profiles = pd.read_csv(ROOT / "outputs" / "user_behavior_profiles.csv")
    comparison = pd.read_csv(ROOT / "outputs" / "user_behavior_profile_comparison.csv")
    baseline = pd.read_csv(ROOT / "outputs" / "population_baseline.csv").iloc[0]
    features = pd.read_csv(ROOT / "outputs" / "session_behavior_features.csv")
    u1, u2, u3, u4 = st.columns(4)
    u1.metric("Users in POC", profiles.user_id.nunique())
    u2.metric("Eligible user sessions", len(features))
    u3.metric("Cleaned human prompts", int(profiles.real_prompts.sum()))
    u4.metric("Population baseline sessions", int(baseline.eligible_sessions))
    st.success("Recurring interaction signatures are visible, but current evidence supports user–project profiles rather than context-independent personas.")
    st.warning("System instructions, skill templates, task notifications, continuation artifacts, and hook text were excluded. Repository and task effects remain important confounders.")
    user = st.selectbox("User profile", profiles.user_id.tolist())
    row = profiles[profiles.user_id == user].iloc[0]
    st.caption(f"{int(row.eligible_sessions)} eligible sessions · {int(row.repos)} repository/repositories · {int(row.real_prompts):,} cleaned prompts")
    view = comparison[comparison.user_id == user].copy()
    view["user_share_pct"] = 100 * view.user_session_share
    view["population_share_pct"] = 100 * view.population_session_share
    chart = view.set_index("signal")[["user_share_pct", "population_share_pct"]]
    st.bar_chart(chart, horizontal=True, x_label="Share of eligible sessions (%)", y_label="Interaction signal")
    st.dataframe(view[["signal", "user_session_share", "population_session_share", "difference_percentage_points"]], hide_index=True, width="stretch")
    st.subheader("All five user profiles")
    st.dataframe(profiles, hide_index=True, width="stretch", height=390)
    st.download_button("Download user profiles", profiles.to_csv(index=False), "swe_chat_user_behavior_profiles.csv", "text/csv")
    with st.expander("Interpretation boundary"):
        st.markdown("A recurring observable pattern is called an **interaction signature** here. It should not be interpreted as a psychological persona. A stronger persona claim requires matching task and repository context and showing that within-user profiles are more similar than between-user profiles.")

elif page == "Dataset overview":
    st.header("Dataset overview")
    cols = st.columns(5)
    cols[0].metric("SWE-chat sessions", f"{len(swe):,}")
    cols[1].metric("SWE-chat events", f"{int(swe.event_count.sum()):,}")
    cols[2].metric("CollabSkill sessions", f"{len(collab):,}")
    cols[3].metric("Usable CollabSkill logs", f"{int(collab.log_available.sum()):,}")
    cols[4].metric("CollabSkill participants", f"{collab.user_id.nunique():,}")
    st.info("61 CollabSkill records contain official missing-log sentinels. They are excluded from interaction metrics and are not counted as zero-interaction sessions.")
    left, right = st.columns(2)
    with left: st.plotly_chart(category_counts(swe, "agent", "SWE-chat coverage by agent"), width="stretch")
    with right: st.plotly_chart(category_counts(collab, "agent", "CollabSkill coverage by agent"), width="stretch")
    st.subheader("Signals available for this study")
    st.dataframe(pd.DataFrame([
        ["SWE-chat", "Prompts, assistant text, thinking/tool events, push-back annotation, persona field, success, repository context", "Commit-level code survival unavailable without commits.parquet"],
        ["CollabSkill", "Normalized interaction logs, participant/task links, occupational metadata, scores, skill ratings", "61 sessions have no extractable log"],
    ], columns=["Dataset", "Available signals", "Current limitation"]), hide_index=True, width="stretch")

elif page == "Interaction signals":
    st.header("Interaction signals")
    filtered = common_filters(sessions, "signals")
    st.caption(f"{len(filtered):,} sessions in the current view. These are observable interaction measures, not autonomy labels.")
    a, b = st.columns(2)
    with a: st.plotly_chart(length_distribution(filtered), width="stretch")
    with b: st.plotly_chart(role_composition(filtered), width="stretch")
    swe_view = filtered[filtered.dataset == "SWE-chat"]
    if len(swe_view):
        st.subheader("SWE-chat push-back")
        c1, c2, c3 = st.columns(3)
        c1.metric("Sessions with detected push-back", f"{int(swe_view.pushback_present.sum()):,}")
        c2.metric("Share of current SWE-chat view", f"{swe_view.pushback_present.mean():.1%}")
        c3.metric("Unique users", f"{swe_view.user_id.nunique():,}")
    collab_view = filtered[(filtered.dataset == "CollabSkill") & filtered.log_available.fillna(False)]
    if len(collab_view):
        st.subheader("CollabSkill participation")
        st.plotly_chart(category_counts(collab_view, "context", "CollabSkill task-source coverage"), width="stretch")

elif page == "Representative sampling":
    st.header("Representative sampling")
    st.warning("Each dataset has its own sampling frame. These are diversity-oriented exploratory samples, not statistically representative estimates.")
    show = ["session_id", "agent", "context", "interaction_band", "pushback_stratum", "outcome_band", "selection_reason", "covered_strata"]

    st.subheader("SWE-chat sampling frame")
    rich_only = st.checkbox("Interaction-rich pilot only", value=True, help="Require at least 3 real user prompts and 2 assistant responses. System injections, continuation summaries, and interruptions do not count as human decisions.")
    swe_population = filter_interaction_rich(swe) if rich_only else swe[swe.log_available.fillna(False)]
    st.caption(f"Eligible SWE-chat sessions: {len(swe_population):,} of {len(swe):,}. " + ("Designed for phase and autonomy-transition analysis." if rich_only else "Includes low-interaction control cases."))
    a, b = st.columns(2)
    swe_n = a.number_input("SWE-chat sample size", 1, min(200, len(swe_population)), min(24, len(swe_population)))
    swe_seed = b.number_input("SWE-chat seed", 0, 999999, 42)
    swe_sample = select_diverse_sample(swe_population, SampleConfig(int(swe_n), 0, int(swe_seed)))
    st.plotly_chart(sample_comparison(swe_population, swe_sample), width="stretch")
    st.dataframe(swe_sample[show], hide_index=True, width="stretch", height=360)
    st.download_button("Download SWE-chat sample", swe_sample.to_csv(index=False), "swe_chat_sample.csv", "text/csv")

    st.divider()
    st.subheader("CollabSkill sampling frame")
    a, b = st.columns(2)
    collab_n = a.number_input("CollabSkill sample size", 1, min(200, int(collab.log_available.sum())), 16)
    collab_seed = b.number_input("CollabSkill seed", 0, 999999, 42)
    collab_sample = select_diverse_sample(collab, SampleConfig(0, int(collab_n), int(collab_seed)))
    st.plotly_chart(sample_comparison(collab[collab.log_available.fillna(False)], collab_sample), width="stretch")
    st.dataframe(collab_sample[show], hide_index=True, width="stretch", height=360)
    st.download_button("Download CollabSkill sample", collab_sample.to_csv(index=False), "collabskill_sample.csv", "text/csv")

    st.divider()
    st.subheader("Combined annotation queue")
    st.caption("This convenience queue combines the two independently selected samples for manual review. It is not a unified representative sample.")
    annotation_queue = pd.concat([swe_sample, collab_sample], ignore_index=True)
    st.session_state["swe_sample"] = swe_sample
    st.session_state["collab_sample"] = collab_sample
    st.session_state["research_sample"] = annotation_queue
    st.dataframe(annotation_queue[["dataset"] + show], hide_index=True, width="stretch", height=320)
    st.download_button("Download annotation queue", annotation_queue.to_csv(index=False), "human_agent_annotation_queue.csv", "text/csv")

else:
    st.header("Session inspector")
    sample_only = st.toggle("Inspect samples generated in this dashboard", value="research_sample" in st.session_state)
    st.caption("Uses samples stored in this browser session. Downloaded CSV files are not loaded automatically.")
    uploaded_file = st.file_uploader("Upload a previous sample CSV", type=["csv"], help="Upload a SWE-chat sample, CollabSkill sample, or combined annotation queue exported by this dashboard.")
    source = st.session_state.get("research_sample", sessions) if sample_only else sessions
    if uploaded_file is not None:
        try:
            uploaded = pd.read_csv(uploaded_file)
            source = resolve_uploaded_sample(sessions, uploaded)
            requested = len(uploaded[["dataset", "session_id"]].drop_duplicates()) if {"dataset", "session_id"}.issubset(uploaded.columns) else 0
            st.success(f"Loaded {len(source):,} of {requested:,} unique session references from the CSV.")
            if source.empty:
                st.warning("None of the uploaded session references match the currently loaded datasets.")
        except (ValueError, pd.errors.ParserError) as exc:
            st.error(str(exc))
            source = sessions.iloc[0:0]
    if source.empty:
        st.stop()
    dataset = st.selectbox("Dataset", sorted(source.dataset.unique()))
    eligible = source[(source.dataset == dataset) & source.log_available.fillna(False)]
    session_id = st.selectbox("Session", eligible.session_id.astype(str).tolist())
    metadata = eligible[eligible.session_id.astype(str) == session_id].iloc[0]
    st.caption(f"Agent: {metadata.agent} · Context: {metadata.context} · Events: {int(metadata.event_count):,}")
    events = load_swe_events(PATHS, session_id) if dataset == "SWE-chat" else load_collab_events(PATHS, session_id)
    timeline = build_decision_timeline(events)
    st.subheader("Human decision timeline")
    st.caption("Each block starts with a real human prompt and compresses the agent activity until the next human decision. Expand the endpoint only when you need evidence.")
    decision_timeline(timeline)
    with st.expander("Raw event log"):
        roles = st.multiselect("Visible roles", sorted(events.role.dropna().astype(str).unique()), default=sorted(events.role.dropna().astype(str).unique()))
        visible = events[events.role.astype(str).isin(roles)]
        st.caption(f"Showing {len(visible):,} of {len(events):,} events")
        event_timeline(visible)
    with st.expander("Planned annotation schema"):
        st.dataframe(pd.DataFrame(columns=["phase_id", "start_turn", "end_turn", "phase_summary", "autonomy_role", "evidence", "review_status"]), width="stretch")
        st.caption("Reserved for the next phase. No autonomy labels are generated in this prototype.")

