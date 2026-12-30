"""读取经过标注的 JSONL 评估样本，每行一个对象。"""

import argparse
import json
from pathlib import Path


def data_parser(description):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("dataset", type=Path, help="UTF-8 JSONL 数据集")
    return parser


def load_rows(path):
    rows = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if line.strip():
            row = json.loads(line)
            if not isinstance(row, dict):
                raise ValueError(f"第 {line_no} 行必须为 JSON 对象")
            rows.append(row)
    if not rows:
        raise ValueError("评估数据集为空")
    return rows


def output(result):
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
