from backend.core.assistant_workflows import prepare_workflow


async def emit_workflow(req, current_user, actions, full, career, pending):
    reply, workflow, drafts = await prepare_workflow(
        req.message, actions, full, career, current_user, req.course_id,
    )
    pending.extend(drafts)
    yield {"type": "token", "content": reply}
    yield {"type": "meta", "answer_mode": "assistant_draft" if drafts else "assistant_data",
           "assistant_role": "student", "assistant_workflow": workflow}
