# backend/agents/resume/graph.py

from langgraph.graph import StateGraph, START, END

from backend.agents.resume.state import ResumeState
from backend.agents.resume.nodes import (          # 导入 8 个节点函数
    upload_to_minio_node,
    download_pdf_node,
    extract_text_node,
    extract_structured_node,
    run_six_dimensions_node,
    diagnose_issues_node,
    generate_summary_node,
    save_results_node,
)


REVIEW_STAGES = (
    ("extract_text", extract_text_node),
    ("extract_structured", extract_structured_node),
    ("run_six_dimensions", run_six_dimensions_node),
    ("diagnose_issues", diagnose_issues_node),
    ("generate_summary", generate_summary_node),
)


def build_resume_graph():
    """构建用于一次性调用的简历审查图。"""
    builder = StateGraph(ResumeState)
    stages = (
        ("upload_to_minio", upload_to_minio_node),
        ("download_pdf", download_pdf_node),
        *REVIEW_STAGES,
        ("save_results", save_results_node),
    )
    previous = START
    for name, handler in stages:
        builder.add_node(name, handler)
        builder.add_edge(previous, name)
        previous = name
    builder.add_edge(previous, END)
    return builder.compile()


if __name__ == '__main__':
    g = build_resume_graph()
    nodes = [n for n in g.get_graph().nodes if n not in ("__start__", "__end__")]
    print("图编译成功:", g is not None)
    print("节点数:", len(nodes))
    print("节点:", nodes)