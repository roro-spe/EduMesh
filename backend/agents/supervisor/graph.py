from langgraph.graph import END, START, StateGraph

from backend.agents.supervisor.nodes import inspect_intent, llm_plan
from backend.agents.supervisor.state import SupervisorState


def _route(state: SupervisorState) -> str:
    return "done" if state.get("action") else "plan"


def build_supervisor_graph(*, checkpointed: bool = False):
    builder = StateGraph(SupervisorState)
    builder.add_node("inspect_intent", inspect_intent)
    builder.add_node("llm_plan", llm_plan)
    builder.add_edge(START, "inspect_intent")
    builder.add_conditional_edges("inspect_intent", _route, {"done": END, "plan": "llm_plan"})
    builder.add_edge("llm_plan", END)
    return builder.compile()
