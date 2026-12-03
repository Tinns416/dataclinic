"""HTML 报告的测试：不能崩、不能注入、不能每次不一样。"""

from __future__ import annotations

from dataclinic import render_html, run_funnel

Q = "一名58岁男性患者，因反复咳嗽咳痰10年、活动后气促3年、双下肢水肿1周入院，既往吸烟40年。"


def _rep(**kw):
    rows = [{"question": Q + "最可能的诊断是什么？", "answer": "结论：慢阻肺急性加重。"}]
    return run_funnel(rows, source="demo.jsonl", **kw)


def test_html_is_self_contained():
    out = render_html(_rep())
    assert "<script" not in out.lower()
    assert "src=" not in out
    assert "@import" not in out
    assert "http://" not in out and "https://" not in out


def test_html_escapes_dangerous_question_text():
    """题目原文会出现在泄漏清单里——这是唯一把用户数据写进 HTML 的路径，必须转义。"""
    danger = "<script>alert(1)</script>" + Q
    ref = [danger + "最可能的诊断是什么？"]
    rep = run_funnel(
        [{"question": "以下是原题：" + ref[0], "answer": "结论：就医。"}],
        ref_texts=ref,
        source="danger.jsonl",
    )
    assert rep.contamination["hit"] == 1
    out = render_html(rep)
    assert "<script>alert(1)</script>" not in out
    assert "&lt;script&gt;" in out


def test_html_is_byte_identical_across_renders():
    rep = _rep()
    assert render_html(rep) == render_html(rep)


def test_html_shows_key_numbers():
    rep = _rep()
    out = render_html(rep)
    assert f"{rep.total:,}" in out
    assert "筛选漏斗" in out
    assert "长度分布" in out


def test_html_renders_skip_hint_without_ref():
    out = render_html(_rep())
    assert "未检测" in out
    assert "--ref" in out


def test_html_handles_empty_dataset():
    out = render_html(run_funnel([], source="empty.jsonl"))
    assert "0" in out
    assert "empty.jsonl" in out


def test_html_custom_title_replaces_filename():
    out = render_html(_rep(), title="我的训练集")
    assert "我的训练集" in out
    assert "demo.jsonl" not in out.split("<footer>")[0]
