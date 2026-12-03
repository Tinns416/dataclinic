"""五道筛子 + 近似重复聚类 + 评测集污染检测。

零依赖，只用标准库。同一份输入，输出逐字节相同（没有随机、没有 hash 随机化）。
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
import zlib
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

__all__ = [
    "Report",
    "Stage",
    "normalize",
    "is_ai_slop",
    "extract_pair",
    "run_funnel",
]

_URL = re.compile(r"https?://\S+|www\.\S+")
_TRAIL_SPACE = re.compile(r"[ \t]+\n")
_MULTI_NL = re.compile(r"\n{3,}")
_WS = re.compile(r"\s+")

# 一个 shingle 出现在超过这么多行里就当它没有区分度，不进候选索引。
_MAX_POSTING = 2000

_AI_PHRASES = (
    "作为一个ai",
    "作为ai",
    "作为人工智能",
    "抱歉，我无法",
    "我不能提供",
    "以下是翻译",
    "i'm sorry",
    "as an ai",
)


# --------------------------------------------------------------------------
# 文本处理
# --------------------------------------------------------------------------


def normalize(text: str) -> str:
    """统一空白、去 URL、压缩空行。不做任何语义改动。"""
    if not text:
        return ""
    t = text.replace("\u3000", " ").replace("\r\n", "\n").replace("\r", "\n")
    t = _URL.sub("", t)
    t = _TRAIL_SPACE.sub("\n", t)
    t = _MULTI_NL.sub("\n\n", t)
    return t.strip()


def is_ai_slop(text: str) -> bool:
    """拒答模板 / AI 腔。这类样本会让模型学会「拒绝」而不是「回答」。"""
    low = text.lower()
    return any(p in low for p in _AI_PHRASES)


def extract_pair(row: dict[str, Any]) -> tuple[str, str] | None:
    """从一行数据里取出 (问题, 答案)。支持三种常见格式。"""
    if not isinstance(row, dict):
        return None

    msgs = row.get("messages")
    if isinstance(msgs, list) and msgs:
        user = next((m.get("content", "") for m in msgs if m.get("role") == "user"), "")
        assistant = next(
            (m.get("content", "") for m in msgs if m.get("role") == "assistant"), ""
        )
        if user or assistant:
            return user, assistant

    q = row.get("question") or row.get("Question") or row.get("prompt")
    a = (
        row.get("answer")
        or row.get("Answer")
        or row.get("Response")
        or row.get("response")
        or row.get("chosen")
    )
    if q is None and a is None:
        return None
    return str(q or ""), str(a or "")


# --------------------------------------------------------------------------
# 指纹与近似重复
# --------------------------------------------------------------------------


def _md5(s: str) -> str:
    return hashlib.md5(s.encode("utf-8")).hexdigest()


def _brief(text: str, n: int) -> str:
    """压掉换行再截断——样本是要放进终端和 HTML 里给人看的，换行会毁掉排版。"""
    flat = " ".join(text.split())
    return flat if len(flat) <= n else flat[: n - 1] + "…"


def _skeleton(text: str) -> str:
    """去空白 + 去标点后的骨架。

    只差一个标点的两道题（`什么？` vs `什么?`）在 3-shingle 上只有约 79% 相似，
    够不到 0.85 的线——但它们确实是同一道题。先抹掉标点再切片，这类才抓得到。
    """
    return "".join(
        ch for ch in text if not ch.isspace() and not unicodedata.category(ch).startswith("P")
    )


def _shingles(text: str, k: int = 3) -> set[int]:
    """字符级 k-shingle，用 crc32 保证跨进程稳定（内置 hash 不行）。"""
    t = _skeleton(text)
    if not t:
        return set()
    if len(t) <= k:
        return {zlib.crc32(t.encode("utf-8"))}
    return {zlib.crc32(t[i : i + k].encode("utf-8")) for i in range(len(t) - k + 1)}


def _sketch(hashes: set[int], width: int = 16) -> tuple[int, ...]:
    """bottom-k 草图：取最小的 k 个哈希。两组草图的重合度是 Jaccard 的无偏估计。"""
    return tuple(sorted(hashes)[:width])


def _jaccard(a: set[int], b: set[int]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    return inter / (len(a) + len(b) - inter)


# --------------------------------------------------------------------------
# 报告结构
# --------------------------------------------------------------------------


@dataclass
class Stage:
    key: str
    label: str
    dropped: int
    kept: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "dropped": self.dropped,
            "kept": self.kept,
        }


@dataclass
class Report:
    source: str
    total: int
    stages: list[Stage] = field(default_factory=list)
    near_dup_threshold: float = 0.7
    near_dup_pairs: int = 0
    near_dup_groups: int = 0
    near_dup_examples: list[dict[str, Any]] = field(default_factory=list)
    contamination: dict[str, Any] = field(default_factory=dict)
    length: dict[str, Any] = field(default_factory=dict)
    duplicates_exact: int = 0

    @property
    def kept(self) -> int:
        return self.stages[-1].kept if self.stages else 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "total": self.total,
            "kept": self.kept,
            "duplicates_exact": self.duplicates_exact,
            "stages": [s.to_dict() for s in self.stages],
            "near_dup": {
                "threshold": self.near_dup_threshold,
                "pairs": self.near_dup_pairs,
                "groups": self.near_dup_groups,
                "examples": self.near_dup_examples,
            },
            "contamination": self.contamination,
            "length": self.length,
        }


# --------------------------------------------------------------------------
# 主流程
# --------------------------------------------------------------------------


def _percentile(sorted_vals: Sequence[int], p: float) -> int:
    if not sorted_vals:
        return 0
    idx = min(len(sorted_vals) - 1, int(round(p / 100 * (len(sorted_vals) - 1))))
    return sorted_vals[idx]


def run_funnel(
    rows: Iterable[dict[str, Any]],
    *,
    source: str = "<memory>",
    min_len: int = 20,
    max_len: int = 3000,
    near_dup_threshold: float = 0.70,
    ref_texts: Sequence[str] | None = None,
    ngram: int = 13,
    max_examples: int = 5,
) -> Report:
    """跑完全部检查，返回报告。不写文件、不打印。"""
    rows = list(rows)
    rep = Report(source=source, total=len(rows), near_dup_threshold=near_dup_threshold)

    def add(key: str, label: str, before: int, after: int) -> None:
        rep.stages.append(Stage(key, label, before - after, after))

    # 0 原始
    add("raw", "原始", len(rows), len(rows))

    pairs: list[tuple[str, str]] = []
    bad_field = 0
    for r in rows:
        p = extract_pair(r)
        if p is None:
            bad_field += 1
            continue
        pairs.append(p)
    add("field", "字段缺失（取不到问题/答案）", len(rows), len(pairs))

    # 1 归一化后为空
    norm: list[tuple[str, str]] = []
    empty = 0
    for q, a in pairs:
        q2, a2 = normalize(q), normalize(a)
        if not q2 or not a2:
            empty += 1
            continue
        norm.append((q2, a2))
    add("empty", "归一化后为空", len(pairs), len(norm))

    # 2 长度
    length_ok: list[tuple[str, str]] = []
    bad_len = 0
    for q, a in norm:
        n = len(q) + len(a)
        if n < min_len or n > max_len:
            bad_len += 1
            continue
        length_ok.append((q, a))
    add("length", f"长度不合规（{min_len}-{max_len} 字）", len(norm), len(length_ok))

    # 3 AI 腔
    clean: list[tuple[str, str]] = []
    slop = 0
    for q, a in length_ok:
        if is_ai_slop(a) or is_ai_slop(q):
            slop += 1
            continue
        clean.append((q, a))
    add("ai_slop", "拒答 / AI 腔", len(length_ok), len(clean))

    # 4 题干完全重复
    seen: dict[str, int] = {}
    exact: list[tuple[str, str]] = []
    dup = 0
    for q, a in clean:
        key = _md5(_WS.sub("", q))
        if key in seen:
            dup += 1
            continue
        seen[key] = len(exact)
        exact.append((q, a))
    rep.duplicates_exact = dup
    add("dup_exact", "题干完全重复", len(clean), len(exact))

    # 5 近似重复
    shingle_sets = [_shingles(q) for q, _ in exact]
    sizes = [len(s) for s in shingle_sets]
    sketches = [_sketch(s) for s in shingle_sets]

    index: dict[int, list[int]] = {}
    for i, sk in enumerate(sketches):
        for v in sk:
            index.setdefault(v, []).append(i)
    # 出现在太多行里的 shingle 没有区分度（比如「A. B. C. D.」这种选项骨架），
    # 留着只会把候选对撑成 O(n²)。直接不参与索引。
    broad = [v for v, ids in index.items() if len(ids) > _MAX_POSTING]
    for v in broad:
        del index[v]

    hit: dict[tuple[int, int], float] = {}
    for i, sk in enumerate(sketches):
        counter: dict[int, int] = {}
        for v in sk:
            for j in index.get(v, ()):
                if j > i:
                    counter[j] = counter.get(j, 0) + 1
        si = sizes[i]
        for j, shared in counter.items():
            if shared < 3:
                continue
            # Jaccard ≤ min(|A|,|B|) / max(|A|,|B|)。长度差太大的对子连上界都够不到，
            # 不必真去算交集——这一步挡掉的候选比其余所有优化加起来都多。
            sj = sizes[j]
            lo, hi = (si, sj) if si < sj else (sj, si)
            if hi and lo / hi < near_dup_threshold:
                continue
            score = _jaccard(shingle_sets[i], shingle_sets[j])
            if score >= near_dup_threshold:
                hit[(i, j)] = score

    dropped_near = {j for _, j in hit}
    near_kept = [p for i, p in enumerate(exact) if i not in dropped_near]
    add("dup_near", f"近似重复（Jaccard ≥ {near_dup_threshold:.2f}）", len(exact), len(near_kept))
    rep.near_dup_pairs = len(hit)

    # 近似重复的簇（只报前 max_examples 组，给人看）
    parent: dict[int, int] = {}

    def find(x: int) -> int:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, j in hit:
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[rj] = ri
    clusters: dict[int, list[int]] = {}
    for i in list(parent):
        clusters.setdefault(find(i), []).append(i)
    rep.near_dup_groups = sum(1 for members in clusters.values() if len(members) > 1)
    for members in sorted(clusters.values(), key=len, reverse=True)[:max_examples]:
        if len(members) < 2:
            continue
        best = 0.0
        for a_i in members:
            for b_i in members:
                if a_i < b_i:
                    best = max(best, hit.get((a_i, b_i), 0.0))
        rep.near_dup_examples.append(
            {
                "size": len(members),
                "similarity": round(best, 3),
                "samples": [_brief(exact[k][0], 80) for k in members[:3]],
            }
        )

    # 长度分布
    lens = sorted(len(q) + len(a) for q, a in near_kept)
    rep.length = {
        "p50": _percentile(lens, 50),
        "p90": _percentile(lens, 90),
        "p99": _percentile(lens, 99),
        "max": lens[-1] if lens else 0,
        "min": lens[0] if lens else 0,
    }

    # 评测集污染：n-gram 包含度
    # 只数「重合几个 gram」会误报——医学题干里「患者男，51岁」这类短语天然重复。
    # 正确判据是包含度：这道评测题有多少比例的 gram 出现在训练样本里。
    if ref_texts:
        # 短题（< 42 字）算不出有意义的包含度，但它们可以判「整题完全一样」。
        # 两条判据合起来才算查全：长题看包含度，短题看是否原样照抄。
        ref_norm = {_WS.sub("", normalize(t)) for t in ref_texts if normalize(t)}
        ref_grams: list[set[int]] = []
        for t in ref_texts:
            s = _WS.sub("", normalize(t))
            grams = {
                zlib.crc32(s[i : i + ngram].encode("utf-8"))
                for i in range(max(0, len(s) - ngram + 1))
            }
            if len(grams) >= 30:  # 太短的评测题（<42 字）无法判定包含度，会误报
                ref_grams.append(grams)

        index: dict[int, list[int]] = {}
        for rid, grams in enumerate(ref_grams):
            for g in grams:
                index.setdefault(g, []).append(rid)

        hits: list[dict[str, Any]] = []
        hit_count = 0
        exact_hit = 0
        max_cov = 0.0
        max_shared = 0
        for q, _a in near_kept:
            s = _WS.sub("", q)
            if s in ref_norm:
                exact_hit += 1
                hit_count += 1
                max_cov = 1.0
                # 整题照抄时它是「完全重合」，也要计入最长连续重合，
                # 否则会出现「连续重合 0 个 gram，最高覆盖 100%」这种自相矛盾的输出
                span = len(s) - ngram + 1
                if span > max_shared:
                    max_shared = span
                if len(hits) < max_examples:
                    hits.append(
                        {
                            "question": _brief(q, 80),
                            "overlap": span,
                            "coverage": 1.0,
                            "kind": "exact",
                        }
                    )
                continue

            grams = {
                zlib.crc32(s[i : i + ngram].encode("utf-8"))
                for i in range(max(0, len(s) - ngram + 1))
            }
            counter: dict[int, int] = {}
            for g in grams:
                for rid in index.get(g, ()):
                    counter[rid] = counter.get(rid, 0) + 1
            if not counter:
                continue
            rid = max(counter, key=lambda k: counter[k])
            shared = counter[rid]
            # max_shared 量的是「最长连续重合」，即使够不到判定线也要报出来：
            # 报一个没测过的 0% 比报 0 条更糟。
            if shared > max_shared:
                max_shared = shared
            if shared < 20:  # 少于 20 个连续重合 gram = 32 字，属短语巧合
                continue
            coverage = shared / len(ref_grams[rid])
            max_cov = max(max_cov, coverage)
            if coverage >= 0.5:
                hit_count += 1
                if len(hits) < max_examples:
                    hits.append(
                        {
                            "question": _brief(q, 80),
                            "overlap": shared,
                            "coverage": round(coverage, 3),
                            "kind": "coverage",
                        }
                    )
        rep.contamination = {
            "ngram": ngram,
            "ref_total": len(ref_norm),
            "ref_docs": len(ref_grams),
            "hit": hit_count,
            "exact_hit": exact_hit,
            "rate": round(hit_count / len(near_kept), 4) if near_kept else 0.0,
            "max_coverage": round(max_cov, 3),
            "max_shared": max_shared,
            "min_shared": 20,
            "coverage_threshold": 0.5,
            "examples": hits,
        }
    else:
        rep.contamination = {
            "ngram": ngram,
            "ref_total": 0,
            "ref_docs": 0,
            "hit": 0,
            "exact_hit": 0,
            "rate": 0.0,
            "skipped": True,
        }

    return rep
