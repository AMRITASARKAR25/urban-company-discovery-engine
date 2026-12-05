import re
from pathlib import Path

import pandas as pd
import streamlit as st

from engine import CONTEXT, OUTCOMES, THEMES, validate

st.set_page_config(page_title="Urban Company Discovery Engine", layout="wide")
st.title("Urban Company Discovery Engine")
st.write("What shapes whether customers complete another home-service booking within 90 days?")
snapshot = Path(__file__).with_name("published_results.csv")
try:
    published = pd.read_csv(snapshot, dtype=str, keep_default_na=False)
    records = []
    for row in published.to_dict("records"):
        if row["status"] == "Passed":
            labels = {field: row[field] for field in
                      (*CONTEXT, "theme", "outcome", "quote", "outcome_quote")}
            validate(row, labels)
            records.append(row)
    if len({row["feedback_id"] for row in records}) != len(records):
        raise ValueError("Published feedback IDs must be unique.")
    st.caption("Published research snapshot. Use the sidebar filters to explore the evidence.")
except (OSError, ValueError, KeyError) as error:
    st.error(f"Check published_results.csv. {error}")
    records = []
approved = records
filtered = pd.DataFrame(approved)
st.sidebar.header("Research lens")
view = st.sidebar.radio(
    "Customers included",
    ["All relevant feedback", "First-time customers only", "Urban Company feedback only"],
    help="First-time uses explicit booking language in the saved feedback. Urban Company only excludes viewer comments that provide general context without describing Urban Company use.",
)
if not filtered.empty:
    if view == "First-time customers only":
        first_booking = r"\b(?:first[- ]time (?:booking|user|customer)|my first (?:booking|urban company experience)|first (?:urban company|uc) booking)\b"
        filtered = filtered[filtered["text"].str.contains(first_booking, case=False, regex=True)]
        st.sidebar.caption("Explicit first-booking evidence can include a cancelled attempt.")
    elif view == "Urban Company feedback only":
        context_comment = filtered["source"].eq("YouTube") & filtered["text"].str.contains(
            r"^a viewer (?:asked|from)\b", case=False, regex=True
        )
        filtered = filtered[~context_comment]
for field in ("source", "category", "city", "household", "acquisition"):
    if approved:
        values = sorted({record[field] for record in approved})
        selected = st.sidebar.multiselect(field.capitalize(), values, default=values)
        filtered = filtered[filtered[field].isin(selected)]

if approved:
    counts = st.columns(5)
    counts[0].metric("App Store entries screened", 500,
                     help="Original India App Store feed collection. See the note below for additional sources.")
    funnel_path = Path(__file__).with_name("source_funnel.csv")
    candidates_total = int(pd.read_csv(funnel_path)["Analysis candidates"].sum()) if funnel_path.is_file() else len(published)
    counts[1].metric("Feedback candidates", candidates_total,
                     help="Screened feedback prepared for analysis, including records awaiting coding.")
    counts[2].metric("AI-coded · passed gate", len(approved))
    counts[3].metric("Reported repeats within 90 days",
                     sum(row["outcome"] == OUTCOMES[0] for row in approved),
                     help="Engine labels in the published snapshot. This is not a customer repeat rate.")
    counts[4].metric("In current filters", len(filtered))
    st.caption("Collection for this pilot: 500 App Store feed entries screened. "
               "The analysis includes 72 retained feed excerpts plus 28 curated observations "
               "from the App Store featured reviews and other public sources. "
               "Filters change the last count. Public posts rarely establish a 90-day booking sequence.")

opportunity, questions, compare, segments, ask, explore, quality, workflow = st.tabs(
    ["Opportunities", "Research questions", "Repeaters vs non-repeaters", "Segments",
     "Ask the engine", "Evidence explorer", "Quality & evals", "How it works"]
)
lenses = {
    "What do customers expect after completion?": "expectation",
    "When and why do they need a service?": "trigger",
    "Who do they turn to next?": "next_provider",
    "Why did they book again or choose another route?": "reason",
    "Which workarounds do they use outside the app?": "workaround",
    "Which needs appear across conversations?": "unmet_need",
    "What outcomes did customers report?": "outcome",
}
with opportunity:
    st.subheader("Which customer needs deserve further research?")
    if not filtered.empty:
        candidates = filtered[~filtered["theme"].isin(["Unknown", "Other"])]
        grouped = candidates.groupby("theme")
        summary = grouped.agg(mentions=("feedback_id", "size"), sources=("source", "nunique"))
        summary["Explicit no-repeat mentions"] = grouped["outcome"].apply(
            lambda values: (values == "Reported no repeat after 90 days").sum()
        )
        summary = summary.sort_values(["mentions", "sources"], ascending=False)
        if not summary.empty:
            st.bar_chart(summary["mentions"])
            st.dataframe(summary)
            st.caption("Counts cover filtered feedback records. Use source breadth and explicit no-repeat accounts to decide what to investigate in interviews.")

with questions:
    lens = st.selectbox("Research question", list(lenses))
    field = lenses[lens]
    if not filtered.empty:
        matches = filtered[filtered[field] != "Unknown"]
        st.write(f"{len(matches)} of {len(filtered)} filtered records have an extracted observation.")
        st.dataframe(matches[["feedback_id", field, "quote", "source_url"]], hide_index=True)

with compare:
    st.subheader("What does the feedback say about booking again?")
    dimension = st.selectbox("Compare by", ["theme", "category", "city", "household", "acquisition"])
    if filtered.empty:
        st.info("No feedback matches the current filters.")
    else:
        counts = filtered["outcome"].value_counts().reindex(OUTCOMES, fill_value=0)
        columns = st.columns(4)
        for column, (label, count) in zip(columns, counts.items()):
            column.metric(label, int(count))
        st.caption("Counts reflect the saved AI labels in the current filters. Missing timing or repeat information prevents a 90-day classification.")
        comparison = pd.crosstab(filtered[dimension], filtered["outcome"]).reindex(columns=OUTCOMES, fill_value=0)
        st.dataframe(comparison)
        if not counts[OUTCOMES[0]] or not counts[OUTCOMES[1]]:
            st.info("The current filters contain too little evidence to compare the two 90-day groups.")
        known = filtered[filtered["outcome"].ne("Unknown")]
        if not known.empty:
            st.dataframe(
                known[["feedback_id", "outcome", "text", "outcome_quote", "source_url"]],
                column_config={"source_url": st.column_config.LinkColumn("Source URL")},
                hide_index=True,
            )
        st.caption("Public feedback has no complete customer cohort or observation window, so these counts cannot estimate the 90-day booking rate.")

with segments:
    st.subheader("How does the evidence vary by customer context?")
    segment_field = st.selectbox("Segment by", ["category", "city", "household", "acquisition"],
                                 format_func=lambda item: item.replace("_", " ").title())
    if not filtered.empty:
        known = filtered[filtered[segment_field] != "Unknown"]
        st.metric("Records with explicit segment information", f"{len(known)} / {len(filtered)}")
        st.dataframe(pd.crosstab(filtered[segment_field], filtered["outcome"]), width="stretch")
        if not known.empty:
            st.bar_chart(known[segment_field].value_counts())
            st.dataframe(pd.crosstab(known[segment_field], known["theme"]), width="stretch")
        else:
            st.info("The selected feedback has no explicit values for this segment dimension.")
        st.caption("Counts reflect feedback records with the current filters. Unknown context stays visible in the outcome table. A category or household label can only support a comparison when the source text establishes it.")
    else:
        st.info("Run a batch or open the demo to compare segments.")

with ask:
    st.subheader("Ask the engine")
    question = st.selectbox("Choose a research question", list(lenses), key="ask_example")
    field = lenses[question]
    if filtered.empty:
        st.info("No feedback matches the current filters. Choose All relevant feedback in the sidebar to widen the search.")
    else:
        evidence = filtered[filtered[field].ne("Unknown") & filtered[field].str.strip().ne("")]
        if field == "outcome":
            count = int(filtered["outcome"].eq(OUTCOMES[0]).sum())
            st.write(f"**{count} of {len(filtered)} records** were labelled as reporting a repeat within 90 days.")
            st.caption("These are counts of public feedback records. The customer repeat rate requires a complete cohort.")
        if evidence.empty:
            st.info("There is no supporting evidence for this question in the current view. Try All relevant feedback in the sidebar.")
        else:
            st.write(f"**{len(evidence)} of {len(filtered)} records** contain relevant evidence.")
            st.markdown("**Examples from the saved analysis**")
            for finding in evidence[field].drop_duplicates().head(3):
                st.write(f"• {finding}")
            quote = "outcome_quote" if field == "outcome" else "quote"
            st.dataframe(
                evidence[["feedback_id", field, quote, "source_url"]],
                column_config={"source_url": st.column_config.LinkColumn("Source URL")},
                hide_index=True,
            )

with explore:
    query = st.text_input("Search quotes, original text or themes")
    if not filtered.empty:
        found = filtered[
            filtered[["text", "quote", "theme"]].agg(" ".join, axis=1).str.contains(query, case=False, regex=False)
        ]
        st.write(f"{len(found)} matching records")
        st.dataframe(
            found[["feedback_id", "source", "text", "theme", "quote", "outcome", "outcome_quote", "source_url"]],
            column_config={"source_url": st.column_config.LinkColumn("Source URL")}, hide_index=True,
        )

with quality:
    st.write("The gate checks required fields, permitted labels and exact quote matches. Human review checks whether the interpretation follows from the quote.")
    reference = Path(__file__).with_name("golden_reference.csv")
    if reference.is_file() and approved:
        try:
            labels = pd.read_csv(reference, dtype=str).fillna("")
            labels = labels[["feedback_id", "human_theme", "human_outcome"]]
            if (labels["feedback_id"].duplicated().any()
                or not labels["human_theme"].isin(THEMES).all()
                or not labels["human_outcome"].isin(OUTCOMES).all()):
                raise ValueError("Use unique IDs and the exact labels defined in engine.py.")
            joined = labels.merge(pd.DataFrame(approved), on="feedback_id")
            st.write(f"{len(joined)} of {len(labels)} reference records have a current passing AI result.")
            if not joined.empty:
                for field in ("theme", "outcome"):
                    match = joined[field] == joined[f"human_{field}"]
                    st.write(f"{field.capitalize()} agreement: {match.sum()}/{len(joined)} ({match.mean():.0%})")
                st.dataframe(joined[["feedback_id", "human_theme", "theme", "human_outcome", "outcome", "quote"]])
        except (ValueError, KeyError) as error:
            st.error(f"Check the human labels CSV. {error}")

with workflow:
    funnel = Path(__file__).with_name("source_funnel.csv")
    if funnel.is_file():
        st.subheader("Collection funnel by source")
        st.dataframe(pd.read_csv(funnel).fillna("—"), hide_index=True)
        st.caption("Archive rows were screened separately. Only AI-coded passing records populate research charts. Collected archive entries may contain off-topic or unavailable text.")
    st.markdown("""
1. Collect permitted, public feedback. Save a unique ID, source, URL and original text for each record.
2. Before publication, exact duplicates are removed and selected batches are coded with Gemini.
3. The app checks labels and quoted evidence before including records in charts. The published dashboard displays passing records and compares them with the reviewed reference set.
4. Filter by source and explicit context. Compare patterns and open the supporting evidence.
5. Label about 20 records independently, compare them with the engine and document real corrections.

Public reviews may over-represent negative experiences. Compare patterns across source types and include ordinary and positive accounts in the collection plan. Silence about rebooking stays Unknown. Validate missing perspectives through interviews with repeat and non-repeat customers.

The business denominator requires eligible customers with a completed core anchor booking and a full 90-day observation window. The numerator requires a later completed booking within that window, applying the brief's exclusions. Public posts provide examples of behavior and generally lack the data for that denominator.
""")
