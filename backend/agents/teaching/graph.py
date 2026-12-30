from langgraph.graph import END, START, StateGraph

from backend.agents.teaching.nodes import (
    classify_teaching_task,
    gather_cohort_evidence,
    generate_teaching_draft,
    synthesize_analytics,
)
from backend.agents.teaching.state import TeachingCopilotState


def _route_after_evidence(state: TeachingCopilotState) -> str:
    if state.get("task_type") in {"lesson_draft", "paper_draft"} and not state.get("include_analytics"):
        return "draft"
    return "analytics"


def _route_after_analytics(state: TeachingCopilotState) -> str:
    if state.get("include_analytics") and state.get("task_type") in {"lesson_draft", "paper_draft"}:
        return "draft"
    return "done"


def build_teaching_copilot_graph(*, checkpointed: bool = False):
    builder = StateGraph(TeachingCopilotState)
    builder.add_node("classify_teaching_task", classify_teaching_task)
    builder.add_node("gather_cohort_evidence", gather_cohort_evidence)
    builder.add_node("synthesize_analytics", synthesize_analytics)
    builder.add_node("generate_teaching_draft", generate_teaching_draft)
    builder.add_edge(START, "classify_teaching_task")
    builder.add_edge("classify_teaching_task", "gather_cohort_evidence")
    builder.add_conditional_edges(
        "gather_cohort_evidence",
        _route_after_evidence,
        {"analytics": "synthesize_analytics", "draft": "generate_teaching_draft"},
    )
    builder.add_conditional_edges(
        "synthesize_analytics",
        _route_after_analytics,
        {"draft": "generate_teaching_draft", "done": END},
    )
    builder.add_edge("generate_teaching_draft", END)
    return builder.compile()
