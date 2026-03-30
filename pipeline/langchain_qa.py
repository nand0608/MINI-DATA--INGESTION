"""
H. Bonus — LangChain / LangGraph QA Chain
──────────────────────────────────────────
- build_chain(analytics) returns a chain object with .invoke(question) -> str
- If OPENAI_API_KEY is set: compiles a LangGraph StateGraph with GPT
- Otherwise: falls back to a deterministic rule-based analyzer
- Answers questions like:
    "top 5 accounts by 7-day spike"
    "summarize anomalies"
    "give me a summary"
"""

import logging
import os
from typing import Any, Dict

import polars as pl

logger = logging.getLogger(__name__)


# ─── Rule-based fallback ─────────────────────────────────────────────────────

def _rule_based_answer(question: str, analytics: Dict[str, Any]) -> str:
    q = question.lower()
    rolling_df: pl.DataFrame = analytics.get("rolling_7day")
    filtered_df: pl.DataFrame = analytics.get("filtered")

    if rolling_df is None or len(rolling_df) == 0:
        return "No analytics data available yet. Run the pipeline first."

    # ── Top accounts by 7-day spike ───────────────────────────────────────────
    if any(kw in q for kw in ("top", "spike", "account", "highest")):
        top = (
            rolling_df.group_by("account_id")
            .agg(pl.col("rolling_7day_sum").max().alias("max_7day"))
            .sort("max_7day", descending=True)
            .head(5)
        )
        lines = ["**Top 5 Accounts by 7-Day Rolling Sum:**"]
        for row in top.iter_rows(named=True):
            lines.append(f"  • {row['account_id']}: {row['max_7day']:,.2f}")
        return "\n".join(lines)

    # ── Anomalies ─────────────────────────────────────────────────────────────
    if any(kw in q for kw in ("anomal", "unusual", "outlier", "spike")):
        mean_val = rolling_df["rolling_7day_sum"].mean()
        std_val = rolling_df["rolling_7day_sum"].std()
        threshold = mean_val + 2 * std_val
        anomalies = rolling_df.filter(pl.col("rolling_7day_sum") > threshold)
        if len(anomalies) == 0:
            return (
                f"No anomalies detected (threshold = mean {mean_val:.2f} + 2σ {std_val:.2f})."
            )
        accts = anomalies["account_id"].unique().to_list()[:5]
        return (
            f"**Anomalies** (>{threshold:.2f} = mean + 2σ):\n"
            + "\n".join(f"  • {a}" for a in accts)
        )

    # ── Summary ───────────────────────────────────────────────────────────────
    if any(kw in q for kw in ("summar", "overview", "report")):
        total_txns = len(filtered_df) if filtered_df is not None else "N/A"
        total_amount = filtered_df["amount"].sum() if filtered_df is not None else 0
        accounts = (
            filtered_df["account_id"].n_unique() if filtered_df is not None else 0
        )
        return (
            f"**Data Summary:**\n"
            f"  • Total Transactions : {total_txns:,}\n"
            f"  • Total Amount       : {total_amount:,.2f}\n"
            f"  • Unique Accounts    : {accounts}"
        )

    return (
        "I can answer:\n"
        "  • 'top 5 accounts by 7-day spike'\n"
        "  • 'summarize anomalies'\n"
        "  • 'give me a summary'"
    )


# ─── Chain classes ────────────────────────────────────────────────────────────

class RuleBasedChain:
    def __init__(self, analytics: Dict[str, Any]):
        self.analytics = analytics

    def invoke(self, question: str) -> str:
        return _rule_based_answer(question, self.analytics)


class LangGraphChain:
    def __init__(self, app, analytics: Dict[str, Any]):
        self.app = app
        self.analytics = analytics

    def invoke(self, question: str) -> str:
        result = self.app.invoke(
            {"question": question, "context": "", "answer": ""}
        )
        return result.get("answer", _rule_based_answer(question, self.analytics))


# ─── Factory ─────────────────────────────────────────────────────────────────

def build_chain(analytics: Dict[str, Any]):
    """
    Return the best available chain.

    Priority:
      1. LangGraph + OpenAI (if OPENAI_API_KEY is set and langchain is installed)
      2. Rule-based fallback
    """
    openai_key = os.getenv("OPENAI_API_KEY", "").strip()

    if not openai_key:
        logger.info("OPENAI_API_KEY not set → using rule-based QA chain.")
        return RuleBasedChain(analytics)

    try:
        from langchain_openai import ChatOpenAI  # noqa: PLC0415
        from langchain.schema import HumanMessage, SystemMessage  # noqa: PLC0415
        from langgraph.graph import StateGraph, END  # noqa: PLC0415
        from typing import TypedDict  # noqa: PLC0415

        # Build context string from rolling analytics
        rolling_df: pl.DataFrame = analytics.get("rolling_7day", pl.DataFrame())
        context_str = ""
        if len(rolling_df) > 0:
            top10 = (
                rolling_df.group_by("account_id")
                .agg(pl.col("rolling_7day_sum").max().alias("max_7day"))
                .sort("max_7day", descending=True)
                .head(10)
            )
            context_str = top10.to_pandas().to_string(index=False)

        class State(TypedDict):
            question: str
            context: str
            answer: str

        llm = ChatOpenAI(model="gpt-3.5-turbo", temperature=0)

        def answer_node(state: State) -> State:
            messages = [
                SystemMessage(
                    content=(
                        "You are a financial data analyst. "
                        f"Transaction analytics context:\n{context_str}"
                    )
                ),
                HumanMessage(content=state["question"]),
            ]
            resp = llm.invoke(messages)
            return {**state, "answer": resp.content}

        graph: StateGraph = StateGraph(State)
        graph.add_node("answer", answer_node)
        graph.set_entry_point("answer")
        graph.add_edge("answer", END)
        app = graph.compile()

        logger.info("LangGraph + OpenAI chain compiled successfully.")
        return LangGraphChain(app, analytics)

    except Exception as exc:
        logger.warning(f"LangChain/LangGraph setup failed ({exc}). Using rule-based fallback.")
        return RuleBasedChain(analytics)
