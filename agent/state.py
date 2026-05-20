from typing import TypedDict, Annotated, Sequence
import operator
from langchain_core.messages import BaseMessage


class AgentState(TypedDict):
    messages: Annotated[Sequence[BaseMessage], operator.add]
    current_url: str
    raw_dom: str
    filtered_dom: str
    screenshot: str
    action_history: Annotated[list[str], operator.add]
    step_count: int  # ← НОВОЕ