"""计算批改分数对教师基准的 MAE、RMSE 和二次加权 Kappa。"""

from collections import Counter
from math import sqrt
from statistics import mean

from scripts.evaluation.common import data_parser, load_rows, output


def evaluate(rows):
    pairs = [(float(row["ai_score"]), float(row["teacher_score"]),
              float(row["full_score"])) for row in rows]
    if any(not 0 <= ai <= full or not 0 <= human <= full or full <= 0
           for ai, human, full in pairs):
        raise ValueError("分数必须在 0 到满分之间，且满分大于 0")
    errors = [ai - human for ai, human, _ in pairs]
    buckets = [(round(10 * ai / full), round(10 * human / full)) for ai, human, full in pairs]
    ai_counts, human_counts = map(Counter, zip(*buckets))
    observed = mean((ai - human) ** 2 for ai, human in buckets)
    expected = sum((ai - human) ** 2 * na * nh for ai, na in ai_counts.items()
                   for human, nh in human_counts.items()) / len(pairs) ** 2
    return {"samples": len(pairs), "mae": mean(map(abs, errors)),
            "rmse": sqrt(mean(e ** 2 for e in errors)),
            "quadratic_weighted_kappa": 1 - observed / expected if expected else None}


if __name__ == "__main__":
    output(evaluate(load_rows(data_parser(__doc__).parse_args().dataset)))
