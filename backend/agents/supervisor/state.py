from typing import Any
from typing_extensions import TypedDict


class SupervisorState(TypedDict, total=False):
    role: str
    message: str
    history: list[Any]
    action: str | None
    route: str
    trace: list[dict[str, Any]]
    error: str | None
    decision: Any
    load_history: Any
    route_message: Any
