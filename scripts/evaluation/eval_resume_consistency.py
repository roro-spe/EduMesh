"""以同份简历多次评分和人工分档评估稳定性、区分度。"""

from collections import defaultdict
from statistics import mean, pstdev

from scripts.evaluation.common import data_parser, load_rows, output


def evaluate(rows):
    groups = defaultdict(list)
    deviations = []
    for row in rows:
        scores = [float(score) for score in row["scores"]]
        if len(scores) < 2 or any(not 0 <= score <= 100 for score in scores):
            raise ValueError("每份简历需要至少两次有效评分（0–100）")
        deviations.append(pstdev(scores))
        groups[int(row["quality_tier"])].append(mean(scores))
    per_tier = {tier: mean(scores) for tier, scores in sorted(groups.items())}
    adjacent = list(zip(per_tier.values(), list(per_tier.values())[1:]))
    return {"samples": len(rows), "mean_within_resume_stddev": mean(deviations),
            "mean_score_by_tier": per_tier,
            "tiers_in_order": all(a < b for a, b in adjacent) if adjacent else None}


if __name__ == "__main__":
    output(evaluate(load_rows(data_parser(__doc__).parse_args().dataset)))
