"""命令行入口：dataclinic check <文件> [--ref 评测集] [--json out] [--html out]。"""

from __future__ import annotations

import argparse
import json
import sys
import unicodedata
from pathlib import Path
from typing import Any

from .funnel import extract_pair, run_funnel
from .report import render_html

__all__ = ["main"]


def _load_rows(path: Path) -> list[dict[str, Any]]:
    """读 .jsonl / .json。支持 JSON 数组和常见的几层包裹（data / rows / records / train）。"""
    if not path.exists():
        raise SystemExit(f"找不到文件：{path}")
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise SystemExit(f"这个文件不是 UTF-8 编码，先转一下再跑：{path}")

    if path.suffix.lower() in (".jsonl", ".ndjson"):
        rows: list[dict[str, Any]] = []
        for i, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as exc:
                raise SystemExit(f"第 {i} 行不是合法 JSON（{exc.msg}）：{path}")
        return rows

    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"这个文件不是合法 JSON（第 {exc.lineno} 行 {exc.msg}）：{path}")

    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        for key in ("data", "rows", "records", "train"):
            if isinstance(data.get(key), list):
                return data[key]
        return [data]
    raise SystemExit(f"看不懂的文件结构：{path}")


def _load_ref_texts(path: Path) -> list[str]:
    """评测集只取题干——污染发生在题干上，答案本来就不该一样。"""
    texts: list[str] = []
    for row in _load_rows(path):
        pair = extract_pair(row)
        if pair and pair[0]:
            texts.append(pair[0])
    return texts


def _fmt(n: int) -> str:
    return f"{n:,}"


def _width(s: str) -> int:
    """终端显示宽度：中日韩全角字符占两列。按 len() 对齐会错位。"""
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in s)


def _pad(s: str, width: int, right: bool = False) -> str:
    space = " " * max(0, width - _width(s))
    return space + s if right else s + space


def main(argv: list[str] | None = None) -> int:
    from . import __version__

    ap = argparse.ArgumentParser(prog="dataclinic", description="数据集体检：训练之前先看数据")
    ap.add_argument("--version", action="version", version=f"dataclinic {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True)

    c = sub.add_parser("check", help="跑五道筛子并输出报告")
    c.add_argument("path", type=Path)
    c.add_argument("--ref", type=Path, default=None, help="评测集，用于 n-gram 污染检测")
    c.add_argument("--min-len", type=int, default=20)
    c.add_argument("--max-len", type=int, default=3000)
    c.add_argument("--threshold", type=float, default=0.70, help="近似重复的 Jaccard 阈值")
    c.add_argument("--ngram", type=int, default=13)
    c.add_argument("--json", type=Path, default=None, help="把完整报告写成 json")
    c.add_argument("--html", type=Path, default=None, help="生成单文件 HTML 报告")
    c.add_argument("--label", default=None, help="报告标题，默认取文件名")

    args = ap.parse_args(argv)

    rows = _load_rows(args.path)
    ref = _load_ref_texts(args.ref) if args.ref else None

    rep = run_funnel(
        rows,
        source=str(args.path),
        min_len=args.min_len,
        max_len=args.max_len,
        near_dup_threshold=args.threshold,
        ref_texts=ref,
        ngram=args.ngram,
    )

    width = 64
    print(f"\ndataclinic · {args.path}")
    print("─" * width)
    print(f"{_pad('原始', 32)}{_pad(_fmt(rep.total), 8, right=True)}")
    for st in rep.stages:
        if st.key == "raw":
            continue
        pct = (st.dropped / rep.total * 100) if rep.total else 0.0
        line = f"  - {_pad(st.label, 28)}{_pad(_fmt(st.dropped), 8, right=True)}"
        print(f"{line}  ({pct:5.2f}%)  →  {_fmt(st.kept)}")
    print("─" * width)
    keep_rate = rep.kept / rep.total * 100 if rep.total else 0.0
    print(f"保留 {_fmt(rep.kept)} / {_fmt(rep.total)}  ({keep_rate:.1f}%)")
    print(f"近似重复 {rep.near_dup_pairs} 对，聚成 {rep.near_dup_groups} 组")
    for ex in rep.near_dup_examples:
        print(f"  · {ex['size']} 条相似 —— {ex['samples'][0][:50]}")

    con = rep.contamination or {}
    if con.get("skipped"):
        print("评测集污染：未提供 --ref，跳过")
    else:
        minsh = con.get("min_shared", 20)
        cov_th = con.get("coverage_threshold", 0.5)
        if con["hit"]:
            detail = (
                f"其中整题照抄 {con['exact_hit']} 条"
                if con.get("exact_hit")
                else f"最长连续重合 {con.get('max_shared', 0)} 个 gram"
            )
            print(
                f"评测集污染：{con['hit']} / {_fmt(rep.kept)} 条疑似泄漏"
                f"（判定线 包含度 ≥ {cov_th:.0%} 且连续重合 ≥ {minsh} 个 gram；"
                f"{detail}，最高覆盖 {con.get('max_coverage', 0) * 100:.0f}%）"
            )
        else:
            # 0 条也要报出「最接近的那一题有多接近」，否则读者无法判断是真的干净还是没测
            print(
                f"评测集污染：0 / {_fmt(rep.kept)} 条"
                f"（最接近的一题连续重合 {con.get('max_shared', 0)} 个 gram，"
                f"判定线 {minsh} 个 ≈ {minsh + con.get('ngram', 13) - 1} 字）"
            )
        for ex in con.get("examples", []):
            what = (
                "整题照抄"
                if ex.get("kind") == "exact"
                else f"连续重合 {ex['overlap']} 个 gram"
            )
            print(f"  · 覆盖 {ex.get('coverage', 0) * 100:.0f}% / {what} —— {ex['question'][:44]}")
    lg = rep.length
    print(f"长度 p50 {lg['p50']} / p90 {lg['p90']} / p99 {lg['p99']} / max {lg['max']}")
    print()

    if args.json:
        args.json.parent.mkdir(parents=True, exist_ok=True)
        args.json.write_text(
            json.dumps(rep.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"json 报告已写入 {args.json}")

    if args.html:
        args.html.parent.mkdir(parents=True, exist_ok=True)
        args.html.write_text(render_html(rep, title=args.label), encoding="utf-8")
        print(f"html 报告已写入 {args.html}（双击即可打开，无需联网）")

    return 0


if __name__ == "__main__":
    sys.exit(main())
