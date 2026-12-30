from backend.repositories.resume_versions import review_rows


_LEGACY_DIMENSION_FAILURE = '该维度评审失败，建议人工复核'


async def review_history(session, owner, version_id=None):
    history = {}
    for row in await review_rows(session, owner, version_id):
        history.setdefault(row["version_id"], []).append(review_summary(row))
    return history


def safe_scores(value):
    """Mask explicitly marked legacy fallback scores without altering stored reports."""
    import json
    scores = json.loads(value) if isinstance(value, str) else (value or {})
    dimensions = scores.get('dimension_scores') or []
    has_failure = any(_LEGACY_DIMENSION_FAILURE in (d.get('issues') or []) for d in dimensions)
    if not has_failure:
        return scores, False
    safe = dict(scores)
    safe['weighted_score'] = None
    safe['dimension_scores'] = [
        {**d, 'score': None} if _LEGACY_DIMENSION_FAILURE in (d.get('issues') or []) else d
        for d in dimensions
    ]
    return safe, True


def review_summary(row) -> dict:
    return {
        "review_id": row["id"], "version_id": row["version_id"], "status": row["status"],
        "created_at": row["created_at"],
        "weighted_score": safe_scores(row["scores"])[0].get("weighted_score"),
    }


def version_response(row, history: dict, interview_counts: dict | None = None) -> dict:
    reviews = history.get(row["id"], [])
    latest_done = next((review for review in reviews if review["status"] == "done"), None)
    return {
        **row, "status": reviews[0]["status"] if reviews else "draft", "reviews": reviews,
        "interview_count": interview_counts.get(row["id"], 0) if interview_counts else 0,
        "latest_review": latest_done, "latest_review_id": latest_done["review_id"] if latest_done else None,
    }
