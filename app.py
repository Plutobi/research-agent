import streamlit as st
import anthropic
import requests
import re
import json
from bs4 import BeautifulSoup
from datetime import datetime

st.set_page_config(
    page_title="Autonomous Research Agent",
    page_icon="🔬",
    layout="wide"
)

st.markdown("""
<style>
    .block-container { padding-top: 2rem; max-width: 1100px; }

    /* Log feed */
    .log-entry {
        display: flex;
        align-items: flex-start;
        gap: 10px;
        padding: 0.55rem 0.8rem;
        border-radius: 8px;
        margin: 4px 0;
        font-size: 0.86rem;
        color: #1F2937;
    }
    .log-think  { background: #F5F3FF; }
    .log-search { background: #EFF6FF; }
    .log-read   { background: #F0FDF4; }
    .log-found  { background: #FEFCE8; }
    .log-done   { background: #F0FDF4; border: 1px solid #BBF7D0; }

    .log-icon { font-size: 1rem; flex-shrink: 0; margin-top: 1px; }
    .log-text { line-height: 1.4; }
    .log-meta { font-size: 0.75rem; color: #6B7280; }

    /* Report card */
    .report-wrap {
        background: #111827;
        border-radius: 14px;
        padding: 2rem 2.2rem;
        color: #F9FAFB;
        font-size: 0.95rem;
        line-height: 1.8;
        white-space: pre-wrap;
    }
    .report-label {
        font-size: 0.7rem;
        font-weight: 700;
        letter-spacing: 0.1em;
        text-transform: uppercase;
        color: #6B7280;
        margin-bottom: 12px;
    }

    /* Source chips */
    .source-chip {
        display: inline-block;
        background: #1F2937;
        border: 1px solid #374151;
        color: #9CA3AF;
        border-radius: 6px;
        padding: 3px 10px;
        font-size: 0.75rem;
        margin: 3px 3px;
        font-family: monospace;
    }

    /* Stats strip */
    .stats-strip {
        display: flex;
        gap: 12px;
        margin: 1rem 0;
    }
    .stat-box {
        background: #F9FAFB;
        border: 1px solid #E5E7EB;
        border-radius: 10px;
        padding: 0.7rem 1.1rem;
        flex: 1;
        text-align: center;
        color: #1F2937;
    }
    .stat-val { font-size: 1.5rem; font-weight: 800; color: #111827; }
    .stat-lbl { font-size: 0.7rem; color: #6B7280; text-transform: uppercase; letter-spacing: 0.04em; }

    /* Run button */
    .stButton > button {
        background: linear-gradient(135deg, #0F766E, #0369A1);
        color: white; border: none; border-radius: 10px;
        font-weight: 700; font-size: 1rem;
        width: 100%; padding: 0.7rem;
    }
    .stButton > button:hover {
        background: linear-gradient(135deg, #0D6B63, #0258A5);
        color: white;
    }
    .stButton > button:disabled { background: #E5E7EB; color: #9CA3AF; }

    /* Section divider */
    .section-title {
        font-size: 0.78rem;
        font-weight: 700;
        text-transform: uppercase;
        letter-spacing: 0.07em;
        color: #6B7280;
        margin: 1.2rem 0 0.5rem;
    }
</style>
""", unsafe_allow_html=True)

# ── API key ───────────────────────────────────────────────────
api_key = ""
if hasattr(st, "secrets"):
    api_key = st.secrets.get("ANTHROPIC_API_KEY", "")
if not api_key:
    api_key = st.sidebar.text_input("🔑 Anthropic API Key", type="password")

# ── Sidebar ───────────────────────────────────────────────────
with st.sidebar:
    st.header("⚙️ Settings")
    model = st.selectbox("Model", ["claude-haiku-4-5-20251001", "claude-sonnet-4-6"])
    depth = st.selectbox("Research Depth", ["Quick (3 sources)", "Standard (5 sources)", "Deep (8 sources)"])
    report_type = st.selectbox("Report Type", ["Research Summary", "Technical Deep-Dive", "Executive Brief", "Comparative Analysis"])
    depth_map = {"Quick (3 sources)": 3, "Standard (5 sources)": 5, "Deep (8 sources)": 8}
    max_sources = depth_map[depth]
    st.divider()
    st.markdown("**Sample Topics**")
    samples = [
        "State of AI agents in 2025",
        "Nigeria fintech ecosystem",
        "Quantum computing breakthroughs",
        "Remote work productivity research",
        "Electric vehicle adoption Africa",
    ]
    for s in samples:
        if st.button(s, key=s):
            st.session_state["research_topic"] = s

# ── Tools ─────────────────────────────────────────────────────
def ddg_search(query: str, max_results: int = 5) -> list[dict]:
    """Search DuckDuckGo and return list of {title, url, snippet}."""
    try:
        r = requests.get(
            "https://api.duckduckgo.com/",
            params={"q": query, "format": "json", "no_html": 1, "skip_disambig": 1},
            timeout=8
        )
        data = r.json()
        results = []
        if data.get("AbstractURL") and data.get("AbstractText"):
            results.append({
                "title": data.get("Heading", query),
                "url": data["AbstractURL"],
                "snippet": data["AbstractText"][:300]
            })
        for t in data.get("RelatedTopics", [])[:max_results]:
            if "FirstURL" in t and "Text" in t:
                results.append({
                    "title": t.get("Text","")[:60],
                    "url": t["FirstURL"],
                    "snippet": t["Text"][:200]
                })
        return results[:max_results]
    except Exception as e:
        return [{"title": "Search error", "url": "", "snippet": str(e)}]

def wikipedia_search(query: str) -> dict:
    """Fetch Wikipedia summary."""
    try:
        r = requests.get(
            f"https://en.wikipedia.org/api/rest_v1/page/summary/{query.replace(' ','_')}",
            timeout=8
        )
        if r.status_code == 200:
            d = r.json()
            return {
                "title": d.get("title",""),
                "url": d.get("content_urls",{}).get("desktop",{}).get("page",""),
                "content": d.get("extract","")[:1200]
            }
    except:
        pass
    return {"title": "", "url": "", "content": ""}

def scrape_page(url: str, max_chars: int = 2000) -> str:
    """Scrape and clean text from a URL."""
    if not url or not url.startswith("http"):
        return ""
    try:
        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
        r = requests.get(url, headers=headers, timeout=10)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
        for tag in soup(["script","style","nav","footer","header","aside","noscript"]):
            tag.decompose()
        text = re.sub(r'\n{3,}', '\n\n', soup.get_text(separator="\n", strip=True))
        return text[:max_chars]
    except:
        return ""

# ── Agent functions ───────────────────────────────────────────
def generate_queries(client, topic, model, n=4) -> list[str]:
    """Ask Claude to generate targeted search queries."""
    prompt = f"""Generate {n} specific search queries to thoroughly research this topic: "{topic}"

Return ONLY a JSON array of query strings, nothing else.
Example: ["query 1", "query 2", "query 3"]

Make queries specific, varied, and covering different angles (overview, latest news, statistics, examples)."""
    resp = client.messages.create(
        model=model, max_tokens=256,
        messages=[{"role":"user","content":prompt}]
    )
    raw = resp.content[0].text.strip()
    raw = re.sub(r"^```[a-z]*\n?","",raw); raw = re.sub(r"\n?```$","",raw)
    try:
        return json.loads(raw.strip())[:n]
    except:
        return [topic, f"{topic} latest 2025", f"{topic} statistics", f"{topic} examples"]

def synthesize_report(client, topic, gathered_data, report_type, model) -> str:
    """Synthesize all gathered data into a final report."""
    data_block = "\n\n---\n\n".join(
        f"Source: {d['source']}\n{d['content']}" for d in gathered_data if d.get("content")
    )
    prompt = f"""You are a research synthesizer. Write a comprehensive {report_type} on: "{topic}"

Use ONLY the provided source material. Structure it well with clear sections.
Include specific facts, data points, and examples from the sources.
End with a "Key Takeaways" section (3-5 bullet points).
Do not mention which sources you used inline — write naturally.
Target length: 500-700 words.

SOURCE MATERIAL:
{data_block[:8000]}

Write the {report_type} now:"""
    resp = client.messages.create(
        model=model, max_tokens=1500,
        messages=[{"role":"user","content":prompt}]
    )
    return resp.content[0].text.strip()

def decide_next_action(client, topic, gathered_so_far, remaining_slots, model) -> dict:
    """Agent decides what to research next."""
    gathered_summary = "\n".join(f"- {d['source']}: {d['content'][:100]}..." for d in gathered_so_far)
    prompt = f"""You are an autonomous research agent studying: "{topic}"

You have gathered {len(gathered_so_far)} sources so far:
{gathered_summary}

You have {remaining_slots} more sources to gather. What should you look up next?

Reply ONLY with JSON:
{{"action": "search" or "wikipedia", "query": "exact query to use", "reason": "one sentence why"}}"""
    resp = client.messages.create(
        model=model, max_tokens=128,
        messages=[{"role":"user","content":prompt}]
    )
    raw = resp.content[0].text.strip()
    raw = re.sub(r"^```[a-z]*\n?","",raw); raw = re.sub(r"\n?```$","",raw)
    try:
        return json.loads(raw.strip())
    except:
        return {"action": "search", "query": topic, "reason": "fallback search"}

# ── Log renderer ──────────────────────────────────────────────
LOG_STYLES = {
    "think":  ("💭", "log-think"),
    "search": ("🔍", "log-search"),
    "read":   ("📄", "log-read"),
    "found":  ("✅", "log-found"),
    "done":   ("🎯", "log-done"),
}

def log(container, kind, text, meta=""):
    icon, cls = LOG_STYLES.get(kind, ("•","log-entry"))
    container.markdown(
        f'<div class="log-entry {cls}">'
        f'<span class="log-icon">{icon}</span>'
        f'<span class="log-text">{text}'
        + (f'<br><span class="log-meta">{meta}</span>' if meta else "")
        + '</span></div>',
        unsafe_allow_html=True
    )

# ── Main UI ───────────────────────────────────────────────────
st.title("🔬 Autonomous Research Agent")
st.caption("Give the agent a topic — it decides what to search, reads the pages, and writes a full research report.")
st.divider()

default_topic = st.session_state.get("research_topic", "")
topic = st.text_input("Research topic:", value=default_topic,
    placeholder="e.g. State of AI agents in 2025")
run_btn = st.button("🚀  Start Research", disabled=not (topic.strip() and api_key))

if run_btn and topic.strip() and api_key:
    client = anthropic.Anthropic(api_key=api_key)
    gathered = []
    sources_used = []
    n_queries = max(3, max_sources - 1)

    col_log, col_report = st.columns([1, 1.6], gap="large")

    with col_log:
        st.markdown('<div class="section-title">🤖 Agent Activity Log</div>', unsafe_allow_html=True)
        log_area = st.container()

    with col_report:
        st.markdown('<div class="section-title">📋 Research Report</div>', unsafe_allow_html=True)
        report_placeholder = st.empty()
        report_placeholder.info("Report will appear here when the agent finishes...")

    # Step 1 — generate queries
    log(log_area, "think", f"Planning research strategy for: <strong>{topic}</strong>")
    with st.spinner(""):
        queries = generate_queries(client, topic, model, n=n_queries)
    log(log_area, "found", f"Generated {len(queries)} search queries", " · ".join(f'"{q}"' for q in queries[:3]))

    # Step 2 — Wikipedia first
    log(log_area, "read", f"Checking Wikipedia for background...", topic)
    wiki = wikipedia_search(topic)
    if wiki["content"]:
        gathered.append({"source": f"Wikipedia: {wiki['title']}", "content": wiki["content"], "url": wiki["url"]})
        sources_used.append(wiki["url"])
        log(log_area, "found", f"Wikipedia: {wiki['title']}", f"{len(wiki['content'])} chars")

    # Step 3 — autonomous search loop
    slots_left = max_sources - len(gathered)
    query_idx = 0

    while len(gathered) < max_sources and slots_left > 0:
        # Agent decides next move after first query
        if len(gathered) >= 2 and query_idx >= len(queries):
            log(log_area, "think", "Deciding what to research next...")
            action = decide_next_action(client, topic, gathered, slots_left, model)
            query = action.get("query", topic)
            reason = action.get("reason", "")
            log(log_area, "think", f"Agent chose: <em>{reason}</em>", f'Query: "{query}"')
        else:
            query = queries[query_idx] if query_idx < len(queries) else topic
            query_idx += 1

        log(log_area, "search", f"Searching: <strong>{query}</strong>")
        results = ddg_search(query, max_results=3)

        for res in results:
            if len(gathered) >= max_sources:
                break
            url = res.get("url","")
            if url in sources_used or not url:
                continue
            snippet = res.get("snippet","")
            log(log_area, "read", f"Reading: {res['title'][:55]}...", url[:60])
            page_text = scrape_page(url)
            content = (page_text or snippet)[:1500]
            if content and len(content) > 80:
                gathered.append({"source": res["title"], "content": content, "url": url})
                sources_used.append(url)
                log(log_area, "found", f"Collected: {res['title'][:50]}", f"{len(content)} chars")

        slots_left = max_sources - len(gathered)

    # Step 4 — synthesize report
    log(log_area, "think", f"Synthesizing {len(gathered)} sources into {report_type}...")
    with st.spinner(""):
        report = synthesize_report(client, topic, gathered, report_type, model)

    log(log_area, "done", f"Research complete — {len(gathered)} sources · {len(report.split())} words")

    # Render report
    with col_report:
        report_placeholder.empty()
        word_count = len(report.split())

        st.markdown(f"""
        <div class="stats-strip">
            <div class="stat-box"><div class="stat-val">{len(gathered)}</div><div class="stat-lbl">Sources</div></div>
            <div class="stat-box"><div class="stat-val">{word_count}</div><div class="stat-lbl">Words</div></div>
            <div class="stat-box"><div class="stat-val">{len(queries)}</div><div class="stat-lbl">Queries</div></div>
        </div>""", unsafe_allow_html=True)

        st.markdown(f'<div class="report-wrap"><div class="report-label">📋 {report_type.upper()} · {topic.upper()}</div>{report}</div>',
            unsafe_allow_html=True)

        # Sources
        if sources_used:
            st.markdown('<div class="section-title" style="margin-top:1rem">Sources</div>', unsafe_allow_html=True)
            chips = "".join(f'<span class="source-chip">{u[:55]}...</span>' for u in sources_used if u)
            st.markdown(chips, unsafe_allow_html=True)

        # Download
        st.divider()
        download_text = f"# {report_type}: {topic}\n\n{report}\n\n---\nGenerated: {datetime.now().strftime('%Y-%m-%d %H:%M')}\nSources: {len(gathered)}"
        st.download_button(
            "⬇️ Download Report",
            data=download_text,
            file_name=f"{re.sub(r'[^a-z0-9]','_',topic.lower()[:30])}_report.md",
            mime="text/markdown"
        )

elif not api_key:
    st.sidebar.warning("Enter your Anthropic API key to get started.")
else:
    st.markdown("""
    <div style='text-align:center;padding:3.5rem 1rem;color:#9CA3AF;'>
        <div style='font-size:2.8rem;'>🔬</div>
        <div style='font-size:1.05rem;margin-top:0.6rem;font-weight:600;color:#6B7280;'>Enter a topic and let the agent research it autonomously</div>
        <div style='font-size:0.85rem;margin-top:0.4rem;'>Generates its own queries · Reads multiple sources · Decides what to explore next · Writes a full report</div>
    </div>""", unsafe_allow_html=True)

st.divider()
st.caption("Day 10 of 15-Day AI Automation Sprint · Autonomous Research Agent Capstone")
