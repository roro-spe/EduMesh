import re
from contextlib import aclosing

from pydantic import ValidationError
from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.utils.json import parse_json_markdown

from backend.core.llm_factory import get_llm
from backend.schemas.exam import PaperDraft


def format_paper(draft: PaperDraft) -> str:
    """An incomplete draft stays editable. Publication validates every score."""
    missing = any(q.score is None for q in draft.questions)
    total = "待确认" if missing else f"{sum(q.score for q in draft.questions)} 分"
    lines = [f"### {draft.title or '试卷草稿'}", draft.description, f"总分 {total}"]
    for index, question in enumerate(draft.questions, 1):
        score = "分值待确认" if question.score is None else f"{question.score} 分"
        lines.extend((f"**第 {index} 题（{score}）**", question.content,
                      f"参考答案：{question.correct_answer}"))
    return "\n\n".join(lines)


async def teaching_draft(task):
    label = "教案" if task.name == "lesson" else "试卷"
    if not task.subject:
        yield {"type": "token", "content": f"请提供主题，例如「生成{label}草稿：Java 集合」。也可以附上年级、课时或总分。"}
    else:
        yield {"type": "progress", "stage": f"正在生成{label}草稿"}
        specification = (
            "提供教学目标、45 分钟环节分配、一个课堂案例、随堂检查和课后任务。"
            if task.name == "lesson" else
            "默认 3 至 5 道题，给出总分、各题分值和单独的参考答案与评分要点。确保分值相加等于总分。"
        )
        instruction = (
            f"你是教师的备课助手。按用户给定的主题编写{label}草稿，使用中文 Markdown。"
            f"{specification} 按用户指定的课时或总分调整。"
            "仅交付供教师核对的文本草稿。你没有执行发布、写入成绩、访问学员资料或调用业务接口的能力。"
        )
        llm = get_llm("qa", streaming=True)
        raw_paper = []
        if task.name == "paper":
            instruction = (
                "按教师给定主题生成中文试卷草稿，仅输出 JSON，格式为 "
                '{"title":"考试名称","description":"给学生的作答说明，不含答案",'
                '"questions":[{"question_type":"single_choice","content":"题干和选项",'
                '"correct_answer":"A","score":5,"knowledge_tag":"知识点"}]}。'
                "题型仅限 single_choice、multi_choice、judge、short_answer、code。"
                "单选填一个大写字母，多选填连续的大写字母，判断填正确或错误。"
                "简答和代码题填写满分参考答案。题干中不能提前公布答案。"
                "默认 3 至 5 题，有指定题数、总分或难度时按要求。"
            )
        prompt = [SystemMessage(content=instruction), HumanMessage(content=task.subject)]
        async with aclosing(llm.astream(prompt)) as chunks:
            async for chunk in chunks:
                if isinstance(chunk.content, str) and chunk.content:
                    if task.name == "paper":
                        raw_paper.append(chunk.content)
                    else:
                        yield {"type": "token", "content": chunk.content}
        if raw_paper:
            raw = "".join(raw_paper)
            try:
                draft = PaperDraft.model_validate(parse_json_markdown(raw))
            except (ValueError, ValidationError):
                draft = None
            if draft and draft.questions:
                yield {"type": "paper_draft", "draft": draft.model_dump()}
                yield {"type": "token", "content": format_paper(draft)}
            else:
                yield {"type": "token", "content": raw + "\n\n保存为草稿后，可在试卷管理中按题录入。"}


def teaching_link(message: str) -> dict | None:
    if re.search(r"发布成绩|试卷分享|分享试卷|知识补充|收录知识", message):
        knowledge = bool(re.search(r"知识补充|收录知识", message))
        share = bool(re.search(r"试卷分享|分享试卷", message))
        return {
            "type": "guidance",
            "message": "请在教学任务中查看目标记录并确认操作。",
            "action_label": "打开知识补充" if knowledge else "打开教学任务",
            "action_url": "/teacher/knowledge-pending" if knowledge else (
                "/teacher/exam-review?share=1" if share else "/teacher/exam-review"
            ),
        }
    return None
