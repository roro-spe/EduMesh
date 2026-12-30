"""汇总来自真实 API 请求或 Langfuse 导出的延迟、错误和降级。"""

from math import ceil
from statistics import mean

from scripts.evaluation.common import data_parser, load_rows, output


def evaluate(rows):
    latency = sorted(float(row["latency_ms"]) for row in rows)
    if min(latency) < 0:
        raise ValueError("延迟不可为负")
    fallback = [row["fallback_used"] for row in rows if isinstance(row.get("fallback_used"), bool)]
    return {"requests": len(rows), "latency_ms_mean": mean(latency),
            "latency_ms_p95": latency[ceil(len(latency) * 0.95) - 1],
            "error_rate": mean(int(row["status"]) >= 400 or bool(row.get("error")) for row in rows),
            "fallback_samples": len(fallback), "fallback_rate": mean(fallback) if fallback else None}


if __name__ == "__main__":
    output(evaluate(load_rows(data_parser(__doc__).parse_args().dataset)))
