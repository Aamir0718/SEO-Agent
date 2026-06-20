from typing import TypedDict, Annotated, Any
from langgraph.graph.message import add_messages


class AamirAgentState(TypedDict):
    messages: Annotated[list, add_messages]
    project_id: int
    project_data: dict
    crawl_data: dict
    seo_analysis: dict
    ranking_data: dict
    competitor_data: dict
    action_plan: list[dict]
    current_step: str
    reasoning: str
    approved: bool
    execution_results: list[dict]
    error: str | None
