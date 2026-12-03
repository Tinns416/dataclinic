"""把 Report 渲染成一页单文件 HTML。

零依赖、零请求：不引用任何外部字体、脚本、图片，双击就能离线打开。
输出是确定性的——同一份 Report 渲染两次，字节完全相同（没有时间戳、没有随机 id）。
"""

from __future__ import annotations

import html
from pathlib import Path
from typing import Any

from .funnel import Report

__all__ = ["render_html"]


def _e(v: Any) -> str:
    """任何进入 HTML 的数据都必须过这里。"""
    return html.escape(str(v), quote=True)


def _n(v: int) -> str:
    return f"{v:,}"


def _pct(v: float, digits: int = 2) -> str:
    return f"{v * 100:.{digits}f}%"


_CSS = """
:root{
  --paper:#f4f2ee; --surface:#fff; --ink:#15171b; --muted:#6d7278;
  --line:#e3dfd7; --warn:#a8232b; --ok:#136a58; --bar:#2b3138; --ghost:#eae6df;
}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{
  margin:0; background:var(--paper); color:var(--ink);
  font:15px/1.65 system-ui,-apple-system,"Segoe UI","Microsoft YaHei",sans-serif;
  -webkit-font-smoothing:antialiased; font-variant-numeric:tabular-nums;
}
.wrap{max-width:1040px;margin:0 auto;padding:46px 30px 76px}

/* header */
.top{display:flex;justify-content:space-between;align-items:flex-end;gap:28px;
  border-bottom:2px solid var(--ink);padding-bottom:18px}
.eyebrow{font:600 11px/1 ui-monospace,"SF Mono",Consolas,monospace;
  letter-spacing:.18em;text-transform:uppercase;color:var(--muted)}
h1{font-size:29px;line-height:1.22;margin:12px 0 0;letter-spacing:-.02em;font-weight:650;
  word-break:break-all}
.path{font:12px/1.5 ui-monospace,"SF Mono",Consolas,monospace;color:var(--muted);
  margin-top:8px;word-break:break-all}
.stamp{text-align:right;flex:none}
.stamp .big{font:650 22px/1 ui-monospace,monospace}
.stamp .cap{font-size:11.5px;color:var(--muted);margin-top:6px;letter-spacing:.04em}

/* kpi */
.kpis{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));
  gap:1px;background:var(--line);border:1px solid var(--line);margin-top:30px}
.kpi{background:var(--surface);padding:18px 20px 20px}
.kpi .k{font:600 10.5px/1 ui-monospace,monospace;letter-spacing:.12em;
  text-transform:uppercase;color:var(--muted)}
.kpi .v{font-size:27px;font-weight:650;margin-top:11px;letter-spacing:-.02em;line-height:1}
.kpi .s{font-size:12px;color:var(--muted);margin-top:7px}
.v.warn{color:var(--warn)} .v.ok{color:var(--ok)}

/* verdict */
.verdict{display:flex;gap:13px;align-items:flex-start;margin-top:26px;
  padding:15px 18px;background:#fbf1f1;border-left:3px solid var(--warn)}
.verdict.ok{background:#eff5f3;border-left-color:var(--ok)}
.verdict .mark{font:650 13px/1.5 ui-monospace,monospace;color:var(--warn);flex:none}
.verdict.ok .mark{color:var(--ok)}
.verdict ul{margin:0;padding-left:18px}
.verdict li{margin:2px 0;font-size:13.8px;color:#2c3037}
.verdict .h{font-weight:650;font-size:13.8px;margin:0 0 3px}

/* section */
h2{font-size:12px;font-weight:650;letter-spacing:.14em;text-transform:uppercase;
  color:var(--muted);margin:44px 0 0;padding-bottom:9px;border-bottom:1px solid var(--line)}
.note{font-size:12.8px;color:var(--muted);margin:10px 0 0}
.empty{font-size:13.5px;color:var(--muted);padding:16px 0 4px}

/* funnel */
.funnel{margin-top:6px}
.frow{display:grid;grid-template-columns:216px minmax(0,1fr) 82px 82px;
  align-items:center;gap:14px;padding:8px 0;border-bottom:1px solid #eeebe4}
.flabel{font-size:13.4px;color:#33373d}
.lpct{font:600 11px/1 ui-monospace,monospace;color:var(--warn);
  margin-left:8px;letter-spacing:.02em}
.ftrack{position:relative;height:13px;background:var(--ghost);overflow:hidden}
.slice{position:absolute;left:0;top:0;height:100%}
.slice.drop{background:var(--warn);opacity:.9}
.slice.keep{background:var(--bar)}
.fdrop{font:600 12.5px/1 ui-monospace,monospace;text-align:right;color:var(--warn)}
.fdrop.zero{color:#bdb8ae}
.fkeep{font:600 12.5px/1 ui-monospace,monospace;text-align:right}

/* two-col */
.cols{display:grid;grid-template-columns:1fr 1fr;gap:26px;margin-top:14px;align-items:start}
.card{background:var(--surface);border:1px solid var(--line);padding:18px 20px 20px}
.card h3{margin:0 0 4px;font-size:13px;font-weight:650;letter-spacing:.02em}
.card .sub{font-size:12px;color:var(--muted);margin:0 0 12px}
.cluster{padding:11px 0;border-top:1px solid #f0ede6}
.cluster:first-of-type{border-top:none;padding-top:2px}
.cluster .meta{font:600 11.5px/1.4 ui-monospace,monospace;color:var(--warn);margin-bottom:5px}
.sample{font:11.8px/1.55 ui-monospace,"SF Mono",Consolas,monospace;color:#4a4f57;
  padding:2px 0 2px 10px;border-left:2px solid #e8e4dc;word-break:break-all}
.leakq{font-size:13px;color:#2a2e34;margin:0 0 7px;word-break:break-all}
.cov{height:5px;background:var(--ghost);position:relative;margin-bottom:13px}
.cov i{position:absolute;left:0;top:0;height:100%;background:var(--warn);display:block}
.covcap{font:11px/1 ui-monospace,monospace;color:var(--muted);margin-bottom:4px}

/* length */
.lens{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:1px;
  background:var(--line);border:1px solid var(--line);margin-top:14px}
.len{background:var(--surface);padding:14px 16px}
.len .k{font:600 10.5px/1 ui-monospace,monospace;letter-spacing:.1em;
  text-transform:uppercase;color:var(--muted)}
.len .v{font:650 19px/1.2 ui-monospace,monospace;margin-top:7px}

/* footer */
footer{margin-top:52px;padding-top:16px;border-top:1px solid var(--line);
  font:11.5px/1.7 ui-monospace,monospace;color:var(--muted);word-break:break-all}
footer b{color:#4a4f57;font-weight:600}

@media (max-width:820px){
  .wrap{padding:32px 18px 56px}
  .kpis{grid-template-columns:repeat(2,minmax(0,1fr))}
  .cols{grid-template-columns:1fr}
  .frow{grid-template-columns:1fr 62px 62px;row-gap:6px}
  .flabel{grid-column:1/-1}
  .lens{grid-template-columns:repeat(2,minmax(0,1fr))}
  /* 栏目排布时 align-items:flex-start 会让子项按 max-content 撑开，长标题就不换行了 */
  .top{flex-direction:column;align-items:stretch;gap:14px}
  h1{font-size:23px}
  .stamp{text-align:left}
}
@media print{
  body{background:#fff}
  .wrap{padding:0;max-width:none}
  h2{margin-top:28px}
}
"""


def _header(rep: Report, name: str, show_path: bool) -> str:
    keep_rate = rep.kept / rep.total if rep.total else 0.0
    path_line = (
        f'<div class="path">{_e(rep.source)}</div>'
        if show_path and str(rep.source) != name
        else ""
    )
    return f"""
<header class="top">
  <div>
    <div class="eyebrow">dataclinic report</div>
    <h1>{_e(name)}</h1>
    {path_line}
  </div>
  <div class="stamp">
    <div class="big">{_pct(keep_rate, 1)}</div>
    <div class="cap">保留率</div>
  </div>
</header>"""


def _findings(rep: Report) -> tuple[bool, list[str]]:
    out: list[str] = []
    con = rep.contamination or {}
    if con.get("hit"):
        out.append(
            f"{con['hit']} 条训练样本与评测集重叠，"
            f"最高覆盖该题 {_pct(float(con.get('max_coverage', 0)), 0)}。"
            "这些题在评测时等于开卷，先把它们从训练集里剔掉再信分数。"
        )
    dup_rate = rep.duplicates_exact / rep.total if rep.total else 0.0
    if dup_rate >= 0.05:
        out.append(
            f"题干完全重复 {_n(rep.duplicates_exact)} 条（{_pct(dup_rate)}）。"
            "重复样本会让模型对同一句话反复过拟合，并放大它在总损失里的权重。"
        )
    if rep.near_dup_groups:
        out.append(
            f"{rep.near_dup_groups} 组近似重复是 MD5 抓不到的："
            "改标点、换同义词就能绕过精确去重。"
        )
    if rep.length:
        lg = rep.length
        out.append(
            f"最长样本 {_n(lg.get('max', 0))} 字，p99 为 {_n(lg.get('p99', 0))} 字。"
            "训练时若 max_seq_length 小于最长样本，长样本会被截断（截断的往往是答案结尾）。"
        )
    if not out:
        out.append("五道筛子全部通过，未发现重复、污染或长度异常。")
    return (not (con.get("hit") or dup_rate >= 0.05), out)


def _verdict(rep: Report) -> str:
    ok, items = _findings(rep)
    lis = "".join(f"<li>{_e(t)}</li>" for t in items)
    return f"""
<div class="verdict{' ok' if ok else ''}">
  <div class="mark">{'OK' if ok else '!'}</div>
  <div>
    <p class="h">{'未发现阻断性问题' if ok else '发现阻断性问题'}</p>
    <ul>{lis}</ul>
  </div>
</div>"""


def _funnel(rep: Report) -> str:
    raw = rep.total or 1
    rows: list[str] = []
    stages = [s for s in rep.stages if s.key != "raw"]
    for i, st in enumerate(stages):
        before = st.kept + st.dropped
        keep_w = st.kept / raw * 100
        before_w = before / raw * 100
        last = " last" if i == len(stages) - 1 else ""
        drop_cls = "fdrop zero" if st.dropped == 0 else "fdrop"
        share = st.dropped / before * 100 if before else 0.0
        pct_tag = f'<span class="lpct">{share:.2f}%</span>' if st.dropped else ""
        rows.append(
            f'<div class="frow{last}">'
            f'<div class="flabel">{_e(st.label)}{pct_tag}</div>'
            f'<div class="ftrack">'
            f'<div class="slice drop" style="width:{before_w:.3f}%"></div>'
            f'<div class="slice keep" style="width:{keep_w:.3f}%"></div>'
            f"</div>"
            f'<div class="{drop_cls}">{"−" + _n(st.dropped) if st.dropped else "0"}</div>'
            f'<div class="fkeep">{_n(st.kept)}</div>'
            f"</div>"
        )
    return f"""
<h2>筛选漏斗</h2>
<p class="note">每一行的黑条 = 这一步之后还剩多少（相对原始 {_n(rep.total)} 条）。
条尾的红色 = 这一步丢掉的量，再往右的浅灰 = 更早的步骤已经丢掉的。
丢掉只是报告，删不删由你决定。</p>
<div class="funnel">{''.join(rows)}</div>"""


def _clusters(rep: Report) -> str:
    if not rep.near_dup_groups:
        body = '<p class="empty">没有发现近似重复。同一份数据里每道题干都足够不同。</p>'
    else:
        shown = rep.near_dup_examples[:3]
        items: list[str] = []
        for ex in shown:
            samples = "".join(
                f'<div class="sample">{_e(s)}</div>' for s in ex.get("samples", [])
            )
            items.append(
                f'<div class="cluster">'
                f'<div class="meta">{_n(int(ex.get("size", 0)))} 条相似 · '
                f'最小 Jaccard {float(ex.get("similarity", 0)):.2f}</div>'
                f"{samples}</div>"
            )
        rest = rep.near_dup_groups - len(shown)
        if rest > 0:
            items.append(f'<p class="empty">另有 {_n(rest)} 组未展开。</p>')
        body = "".join(items)
    return f"""
<div class="card">
  <h3>近似重复簇</h3>
  <p class="sub">{_n(rep.near_dup_pairs)} 对 · {_n(rep.near_dup_groups)} 组 ·
  阈值 Jaccard ≥ {rep.near_dup_threshold:.2f}</p>
  {body}
</div>"""


def _leak(rep: Report) -> str:
    con = rep.contamination or {}
    if con.get("skipped"):
        return """
<div class="card">
  <h3>评测集污染</h3>
  <p class="sub">未检测</p>
  <p class="empty">加一个 <code>--ref 评测集</code> 就能查：训练样本里有多少条
  完整包含了评测题。这是最常见、也最容易被忽略的分数虚高来源。</p>
</div>"""

    ref_total = int(con.get("ref_total", con.get("ref_docs", 0)))
    ref_docs = int(con.get("ref_docs", 0))
    exact_hit = int(con.get("exact_hit", 0))
    sub = (
        f"{_n(int(con.get('hit', 0)))} 条命中 · "
        f"{_n(ref_docs)}/{_n(ref_total)} 道题可比对包含度 · "
        f"{_n(int(con.get('ngram', 13)))}-gram"
    )

    if not con.get("hit"):
        body = (
            f'<p class="empty">0 条命中。最长的连续重合是 '
            f"{_n(int(con.get('max_shared', 0)))} 个 {_n(int(con.get('ngram', 13)))}-gram"
            f"（判定线 20 个 ≈ 32 字），属于医学题干天然共有的短语，不算泄漏。"
            f"其余 {_n(ref_total - ref_docs)} 道短题按「整题是否原样照抄」比对，同样未命中。</p>"
        )
    else:
        items: list[str] = []
        for ex in con.get("examples", []):
            cov = float(ex.get("coverage", 0))
            kind = "整题照抄" if ex.get("kind") == "exact" else (
                f"连续重合 {_n(int(ex.get('overlap', 0)))} 个 {_n(int(con.get('ngram', 13)))}-gram"
            )
            items.append(
                f'<div class="covcap">覆盖该题 {_pct(cov, 0)} · {kind}</div>'
                f'<div class="cov"><i style="width:{cov * 100:.1f}%"></i></div>'
                f'<p class="leakq">{_e(ex.get("question", ""))}</p>'
            )
        if exact_hit:
            items.insert(
                0,
                f'<p class="empty">其中 {_n(exact_hit)} 条是整题原样照抄，'
                "这类题在评测时等于开卷。</p>",
            )
        body = "".join(items)
    return f"""
<div class="card">
  <h3>评测集污染</h3>
  <p class="sub">{sub}</p>
  {body}
</div>"""


def _length(rep: Report) -> str:
    lg = rep.length or {}
    if not lg:
        return ""
    cells = [
        ("p50", lg.get("p50", 0)),
        ("p90", lg.get("p90", 0)),
        ("p99", lg.get("p99", 0)),
        ("max", lg.get("max", 0)),
    ]
    inner = "".join(
        f'<div class="len"><div class="k">{_e(k)}</div>'
        f'<div class="v">{_n(int(v))}</div></div>'
        for k, v in cells
    )
    return f"""
<h2>长度分布</h2>
<p class="note">字符数（问 + 答）。min {_n(int(lg.get("min", 0)))} /
max {_n(int(lg.get("max", 0)))}。p99 决定 max_seq_length 至少要设多大。</p>
<div class="lens">{inner}</div>"""


def render_html(rep: Report, *, title: str | None = None) -> str:
    """返回完整 HTML 文本。不写文件——由调用方决定落到哪里。"""
    name = title or Path(str(rep.source)).name or str(rep.source)
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>dataclinic · {_e(name)}</title>
<style>{_CSS}</style>
</head>
<body>
<div class="wrap">
{_header(rep, name, show_path=title is None)}
<div class="kpis">
  <div class="kpi"><div class="k">原始</div>
    <div class="v">{_n(rep.total)}</div><div class="s">条样本</div></div>
  <div class="kpi"><div class="k">保留</div>
    <div class="v ok">{_n(rep.kept)}</div>
    <div class="s">丢掉 {_n(rep.total - rep.kept)} 条</div></div>
  <div class="kpi"><div class="k">精确重复</div>
    <div class="v">{_n(rep.duplicates_exact)}</div>
    <div class="s">{_pct(rep.duplicates_exact / rep.total if rep.total else 0)}</div></div>
  <div class="kpi"><div class="k">疑似泄漏</div>
    <div class="v{' warn' if (rep.contamination or {}).get('hit') else ''}">{
        _n(int((rep.contamination or {}).get('hit', 0)))
    }</div>
    <div class="s">{'需要处理' if (rep.contamination or {}).get('hit') else '未发现'}</div></div>
</div>
{_verdict(rep)}
{_funnel(rep)}
<h2>重复与污染</h2>
<div class="cols">
{_clusters(rep)}
{_leak(rep)}
</div>
{_length(rep)}
<footer>
  <b>dataclinic</b> · 五道筛子 + 近似重复聚类 + 评测集污染检测 · 零依赖，可离线打开<br>
  数据来源 {_e(rep.source)} · 本页不含时间戳，同样的数据每次渲染结果相同
</footer>
</div>
</body>
</html>
"""
