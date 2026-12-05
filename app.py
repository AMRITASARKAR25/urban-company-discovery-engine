import io
import re
from pathlib import Path

import pandas as pd
import streamlit as st

from engine import CONTEXT, OUTCOMES, PROMPT_VERSION, THEMES, classify, demo_results, read_rows, record_key, validate

st.set_page_config(page_title="Urban Company Discovery Engine", layout="wide")
st.title("Urban Company Discovery Engine")
st.write("What shapes whether customers complete another home-service booking within 90 days?")
snapshot = Path(__file__).with_name("published_results.csv")
modes = ["Synthetic demo", "Analyze public feedback"]
if snapshot.is_file():
    modes.insert(0, "Published research")
mode = st.sidebar.radio("Research data", modes)
st.session_state.setdefault("results", {})
rows, duplicates = [], 0

if mode == "Analyze public feedback":
    st.sidebar.download_button("CSV template", "feedback_id,source,source_url,text\n", "feedback_template.csv")
    upload = st.sidebar.file_uploader("Upload feedback CSV", type="csv")
    model = st.sidebar.text_input("Gemini model", "gemini-3.1-flash-lite")
    key = st.sidebar.text_input("Gemini API key", type="password")
    st.sidebar.caption("When you run analysis, feedback text is sent to Gemini. Use permitted, public, de-identified material.")
    if upload:
        try:
            rows, duplicates = read_rows(upload.getvalue())
        except ValueError as error:
            st.error(str(error))
    cache = st.session_state.results
    pending = [row for row in rows if cache.get(record_key(row, model), {}).get("status") != "Passed"]
    size = st.sidebar.number_input("Rows per batch", 1, 25, 5)
    if st.sidebar.button("Analyze next batch", disabled=not (key and pending and model)):
        from google import genai
        from google.genai import errors

        client = genai.Client(api_key=key)
        with st.spinner("Analyzing feedback"):
            for row in pending[:size]:
                index = record_key(row, model)
                base = row | {"model": model, "prompt_version": PROMPT_VERSION}
                try:
                    result = classify(client, model, row)
                except ValueError as error:
                    cache[index] = base | {"status": "Rejected", "error": str(error)}
                except errors.APIError as error:
                    st.warning(f"Gemini returned HTTP {error.code}. Completed results are retained. "
                               "Check the model and key or retry after the quota resets.")
                    break
                except (OSError, RuntimeError):
                    st.warning("The model request stopped. Completed results are retained.")
                    break
                else:
                    cache[index] = base | result | {"status": "Passed", "error": ""}
        client.close()
    records = [cache[record_key(row, model)] for row in rows if record_key(row, model) in cache]
elif mode == "Published research":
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
        st.caption("Published research snapshot. Use Analyze public feedback to run new Gemini analysis.")
    except (ValueError, KeyError) as error:
        st.error(f"Check published_results.csv. {error}")
        records = []
else:
    st.info("Synthetic demo. These four examples illustrate the interface and carry no research weight.")
    records = demo_results()

if not records:
    st.info("Upload your public feedback CSV and run a batch to populate the research tabs.")

result_table = pd.DataFrame(records)
approved = [record for record in records if record["status"] in ("Passed", "Demo")]
filtered = pd.DataFrame(approved)
for field in ("source", "category", "city", "household", "acquisition"):
    if approved:
        values = sorted({record[field] for record in approved})
        selected = st.sidebar.multiselect(field.capitalize(), values, default=values)
        filtered = filtered[filtered[field].isin(selected)]

if mode == "Published research" and approved:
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
    ["Opportunities", "Research questions", "Repeat behavior", "Segments", "Ask the engine",
     "Evidence explorer", "Quality & evals", "How it works"]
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
    dimension = st.selectbox("Compare by", ["theme", "category", "city", "household", "acquisition"])
    if not filtered.empty:
        st.bar_chart(filtered["outcome"].value_counts())
        st.dataframe(pd.crosstab(filtered[dimension], filtered["outcome"]))
        st.caption("These are self-reported outcomes in a public-feedback sample. They cannot estimate the 90-day booking rate.")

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
    st.subheader("Ask a research question")
    st.caption("Search the current research filters. Counts are computed from saved labels, and records link to their sources.")
    with st.form("evidence_question"):
        question = st.text_input("Your question", value="What do customers expect after completion?")
        keyword = st.text_input("Optional keyword", placeholder="For example, AC or local technician")
        st.form_submit_button("Ask")
    question_text = question.casefold()
    rules = [
        (r"90 days|how many.*repeat|outcome", "outcome"),
        (r"workarounds?|outside the app|directly|off.platform", "workaround"),
        (r"who.*next|who.*turn|provider|local technician", "next_provider"),
        (r"why.*(?:again|return|switch|rebook)|rebook.*why", "reason"),
        (r"expect|after completion", "expectation"),
        (r"trigger|when|why.*(?:book|need)", "trigger"),
        (r"unmet|needs?|opportunit", "unmet_need"),
    ]
    result_field = next((field for pattern, field in rules if re.search(pattern, question_text)), None)
    if not result_field:
        st.info("Try asking about post-service expectations, booking triggers, repeat outcomes, local providers, workarounds, or unmet needs.")
    elif filtered.empty:
        st.info("No coded evidence is available with the current filters.")
    if result_field and not filtered.empty:
        scope = filtered
        if keyword.strip():
            searchable = scope[["text", result_field, "theme", "category"]].fillna("").agg(" ".join, axis=1)
            scope = scope[searchable.str.contains(keyword.strip(), case=False, regex=False)]
        evidence = scope[scope[result_field].ne("Unknown") & scope[result_field].str.strip().ne("")]
        if not len(evidence):
            st.info(f"No supporting evidence for this question in the {len(scope)} matching records.")
        else:
            if "90 days" in question_text:
                count = int(scope["outcome"].eq(OUTCOMES[0]).sum())
                st.write(f"{count} of {len(scope)} records in scope were labelled as reporting a repeat within 90 days.")
                st.caption("These counts describe public accounts. Missing evidence of repeat use stays unknown.")
            st.write(f"{len(evidence)} of {len(scope)} matching records address this question, "
                     f"across {evidence['source'].nunique()} source types.")
            if result_field == "outcome":
                st.dataframe(scope["outcome"].value_counts().rename_axis("Reported outcome").reset_index(name="Records"),
                             hide_index=True)
            else:
                themes = evidence["theme"].value_counts()
                top = ", ".join(f"{label} ({count})" for label, count in themes.head(3).items())
                st.write(f"Most common primary themes among these records: {top}.")
                st.dataframe(themes.rename_axis("Theme").reset_index(name="Records"), hide_index=True)
            evidence_quote = "outcome_quote" if result_field == "outcome" else "quote"
            st.dataframe(
                evidence[["feedback_id", result_field, evidence_quote, "source_url"]],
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
    if mode == "Analyze public feedback":
        counts = st.columns(4)
        counts[0].metric("Unique records", len(rows))
        counts[1].metric("Exact duplicates removed", duplicates)
        counts[2].metric("Passed current gate", len(approved))
        counts[3].metric("Rejected current output", len(records) - len(approved))
        if records:
            st.dataframe(result_table[["feedback_id", "source", "status", "error"]], hide_index=True)
            st.download_button(
                "Export current run CSV", result_table.to_csv(index=False).encode("utf-8-sig"), "run_results.csv"
            )
            st.caption("Session results reset on refresh or disconnect. Export after each batch.")
    if mode != "Synthetic demo":
        golden = st.file_uploader("Upload human labels CSV", type="csv", key="golden",
                                  help="Columns: feedback_id, human_theme, human_outcome.")
        bundled = Path(__file__).with_name("golden_reference.csv")
        reference = io.BytesIO(golden.getvalue()) if golden else bundled if mode == "Published research" and bundled.is_file() else None
        if reference is not None and approved:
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
    if mode == "Published research" and funnel.is_file():
        st.subheader("Collection funnel by source")
        st.dataframe(pd.read_csv(funnel).fillna("—"), hide_index=True)
        st.caption("Archive rows were screened separately. Only AI-coded passing records populate research charts. Collected archive entries may contain off-topic or unavailable text.")
    st.markdown("""
1. Collect permitted, public feedback. Save a unique ID, source, URL and original text for each record.
2. Upload the CSV. The app drops exact text duplicates and sends selected batches to Gemini for coding.
3. The app checks labels and quoted evidence before including records in charts. Inspect rejected rows in Quality & evals.
4. Filter by source and explicit context. Compare patterns and open the supporting evidence.
5. Label about 20 records independently, compare them with the engine and document real corrections.

Public reviews may over-represent negative experiences. Compare patterns across source types and include ordinary and positive accounts in the collection plan. Silence about rebooking stays Unknown. Validate missing perspectives through interviews with repeat and non-repeat customers.

The business denominator requires eligible customers with a completed core anchor booking and a full 90-day observation window. The numerator requires a later completed booking within that window, applying the brief's exclusions. Public posts provide examples of behavior and generally lack the data for that denominator.
""")
