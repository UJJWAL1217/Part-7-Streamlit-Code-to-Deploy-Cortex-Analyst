
import streamlit as st
import json
import re
import pandas as pd
import _snowflake
from snowflake.snowpark.context import get_active_session

# ------------------------------------------------------------
# Page config & global styling
# ------------------------------------------------------------
st.set_page_config(
    page_title="Cortex Analyst — Data Copilot",
    page_icon="🧠",
    layout="centered",
)

# Minimal CSS to tighten layout & style blocks
st.markdown("""
<style>
/* Make the main container a bit narrower for readability */
.main > div {max-width: 980px; margin: 0 auto;}
/* Header title spacing */
h1 {margin-bottom: 0.25rem;}
/* Subtle card look */
.block-container {padding-top: 1.25rem;}
div[data-testid="stSidebar"] > div {padding-top: 1rem;}
/* Code blocks: smaller font and rounded corners */
code, pre {font-size: 0.9rem !important; border-radius: 10px;}
/* Expander: rounded and subtle shadow */
details {border-radius: 10px !important; box-shadow: 0 2px 8px rgba(0,0,0,0.06);}
details > summary {font-weight: 600;}
/* Chat bubbles */
.chat-user, .chat-agent {
  padding: 0.75rem 1rem; border-radius: 12px; margin: 0.35rem 0;
}
.chat-user {
  background: #EFF6FF; border: 1px solid #CFE4FF;
}
.chat-agent {
  background: #F8FAFC; border: 1px solid #E5E7EB;
}
.small-note {
  font-size: 0.85rem; color: #6b7280;
}
footer {visibility: hidden;}
</style>
""", unsafe_allow_html=True)

# ------------------------------------------------------------
# Header
# ------------------------------------------------------------
st.title("Cortex Analyst — Data Copilot")
st.caption("Ask natural‑language questions. Get SQL, answers, and charts—securely inside Snowflake.")

# ✅ SiS pattern: use the active session
session = get_active_session()

# ------------------------------------------------------------
# Configuration (edit to match your environment)
# ------------------------------------------------------------
SEMANTIC_MODEL_FILE = "@CORTEX_ANALYST_TUTORIAL.CORTEX_ANALYST.CORTEX_ANALYST_MODEL_STAGE/IPL_TOURNAMENT.yaml"  # Replace This with your agent path 
API_ENDPOINT = "/api/v2/cortex/analyst/message"   # relative path for internal Snowflake REST

# ------------------------------------------------------------
# Sidebar
# ------------------------------------------------------------
with st.sidebar:
    st.subheader("⚙️ App Settings")
    run_sql = st.toggle("Execute generated SQL", value=True, help="Run the SQL and show results below")
    show_chart = st.toggle("Show chart when possible", value=True, help="Plot common time-series automatically")
    st.divider()
    st.subheader("💡 Prompt Ideas")
    st.caption("Click to auto-fill:")
    suggestions = [
        "Total revenue by month for last 12 months",
        "Top 5 regions by total revenue YTD",
        "Revenue trend for the last 6 months",
        "Breakdown of revenue by product category this quarter",
    ]
    for s in suggestions:
        if st.button(f"• {s}", use_container_width=True):
            st.session_state["prefill"] = s
    st.divider()
    st.subheader("ℹ️ About")
    st.caption("This app runs **inside Snowflake** using Streamlit in Snowsight. Your data never leaves Snowflake.")

# ------------------------------------------------------------
# Utilities
# ------------------------------------------------------------
def sanitize_sql(sql_txt: str) -> str:
    """
    Remove markdown fences, leading/trailing semicolons, and keep only the first statement.
    """
    if not sql_txt:
        return ""
    # Strip code fences like ```sql ... ``` or ``` ... ```
    sql = re.sub(r"^```sql\s*|^```\s*|```$", "", sql_txt.strip(), flags=re.IGNORECASE | re.MULTILINE)
    # Remove leading/trailing semicolons
    sql = sql.lstrip(";").rstrip(";").strip()
    # If there are multiple statements, take the first non-empty one
    parts = [p.strip() for p in re.split(r";\s*", sql) if p.strip()]
    return parts[0] if parts else ""

def call_analyst(question: str) -> dict:
    """
    Call Cortex Analyst REST endpoint from Streamlit in Snowflake using internal helper.
    """
    body = {
        "messages": [{"role": "user", "content": [{"type": "text", "text": question}]}],
        "semantic_model_file": SEMANTIC_MODEL_FILE,  # or "semantic_view": "DB.SCHEMA.VIEW"
        # "stream": True,  # optional
    }
    resp = _snowflake.send_snow_api_request(
        "POST", API_ENDPOINT, {}, {}, body, None, 50000
    )
    parsed = json.loads(resp["content"])
    status = int(resp.get("status", 500))
    if status >= 400:
        raise RuntimeError(
            f"Analyst API error {status} | request_id={parsed.get('request_id')} "
            f"| error_code={parsed.get('error_code')} | message={parsed.get('message')}"
        )
    return parsed

def render_sql_and_results(raw_sql: str, run_sql_flag: bool, show_chart_flag: bool):
    # Show nicely with expander
    with st.expander("🧩 Generated SQL", expanded=False):
        st.code(raw_sql, language="sql")
        st.caption(f"Raw string: {repr(raw_sql)}")

    if run_sql_flag and raw_sql.strip():
        clean_sql = sanitize_sql(raw_sql)
        if not clean_sql:
            st.warning("Sanitized SQL is empty; skipping execution.")
            return
        if not clean_sql.lower().startswith(("select", "with")):
            st.info("Skipping non-SELECT statement for safety.")
            return

        with st.expander("📊 Results", expanded=True):
            with st.spinner("Running SQL..."):
                try:
                    df = session.sql(clean_sql).limit(2000).to_pandas()
                    if df.empty:
                        st.info("Query returned no data.")
                        return
                    # Tabs: data + chart
                    data_tab, chart_tab = st.tabs(["Data 🗂️", "Chart 📈"])
                    with data_tab:
                        st.dataframe(df, use_container_width=True)

                    with chart_tab:
                        if show_chart_flag and len(df.columns) >= 2:
                            # Heuristic: try first datetime-like column as X and first numeric as Y
                            x_candidates = [c for c in df.columns if "date" in c.lower() or "time" in c.lower() or "ts" in c.lower()]
                            y_candidates = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])]

                            x_col = x_candidates[0] if x_candidates else df.columns[0]
                            y_col = y_candidates[0] if y_candidates else None

                            st.caption("Tip: choose columns below to customize the plot.")
                            col1, col2 = st.columns(2)
                            x_sel = col1.selectbox("X axis", df.columns, index=df.columns.get_loc(x_col) if x_col in df.columns else 0)
                            y_sel = col2.selectbox("Y axis (numeric)", [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])], index=0 if y_col else 0)

                            if y_sel:
                                # Plot with index as X if possible
                                try:
                                    chart_df = df[[x_sel, y_sel]].dropna()
                                    if pd.api.types.is_datetime64_any_dtype(chart_df[x_sel]) or "date" in x_sel.lower() or "time" in x_sel.lower():
                                        chart_df = chart_df.sort_values(by=x_sel)
                                    st.line_chart(chart_df.set_index(x_sel)[y_sel])
                                except Exception as pe:
                                    st.warning(f"Could not render chart: {pe}")
                            else:
                                st.info("No numeric column available to chart.")
                        else:
                            st.info("Enable 'Show chart when possible' in the sidebar.")
                except Exception as qe:
                    st.warning(f"Query execution error: {qe}")

def render_message_block(role: str, content: str):
    # Pretty chat bubbles
    css_class = "chat-user" if role == "user" else "chat-agent"
    st.markdown(f"""<div class="{css_class}">{content}</div>""", unsafe_allow_html=True)

# ------------------------------------------------------------
# Main interaction area
# ------------------------------------------------------------
# Prefill support
prefill = st.session_state.get("prefill", "")
q = st.text_input(
    "Your question",
    value=prefill,
    placeholder="e.g., total revenue by month, last 12 months",
    help="Ask in plain English. The agent will generate SQL and answers.",
)

# History container
hist_container = st.container()
with hist_container:
    if "history" not in st.session_state:
        st.session_state["history"] = []  # list of dicts: {role, text}

    # Show prior messages
    for h in st.session_state["history"]:
        render_message_block(h["role"], h["text"])

# Action row
colA, colB = st.columns([1, 1])
ask_clicked = colA.button("🧠 Ask", type="primary", use_container_width=True)
clear_clicked = colB.button("🧹 Clear", use_container_width=True)

if clear_clicked:
    st.session_state["history"] = []
    st.session_state["prefill"] = ""
    st.experimental_rerun()

if ask_clicked:
    if not q.strip():
        st.warning("Please enter a question.")
    else:
        # Show the user message
        render_message_block("user", f"**You:** {q}")
        st.session_state["history"].append({"role": "user", "text": f"**You:** {q}"})

        with st.spinner("Running Cortex Analyst…"):
            try:
                payload = call_analyst(q)

                # Iterate returned content blocks
                for item in payload.get("message", {}).get("content", []):
                    t = item.get("type")
                    if t == "text":
                        agent_text = item.get("text", "")
                        render_message_block("agent", f"**Analyst:** {agent_text}")
                        st.session_state["history"].append({"role": "agent", "text": f"**Analyst:** {agent_text}"})

                    elif t == "suggestions":
                        st.caption("💡 Suggestions: " + ", ".join(item.get("suggestions", [])))

                    elif t == "sql":
                        raw_sql = item.get("statement") or item.get("sql", "")
                        render_sql_and_results(raw_sql, run_sql_flag=run_sql, show_chart_flag=show_chart)

            except Exception as err:
                st.error(f"Error: {err}")
