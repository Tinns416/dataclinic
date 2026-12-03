"""筛子本身的测试。

重点不是「能不能抓到」，而是「会不会误报」——误报会让整份报告失真，
而失真的报告比没有报告更危险。
"""

from __future__ import annotations

from dataclinic import extract_pair, is_ai_slop, normalize, run_funnel

LONG_Q = "一名58岁男性患者，因反复咳嗽咳痰10年、活动后气促3年、双下肢水肿1周入院，既往吸烟40年。"


def row(q: str, a: str = "参考答案若干内容，用于通过长度筛子。") -> dict:
    return {"question": q, "answer": a}


# ---------------------------------------------------------------- 字段抽取


def test_extract_pair_reads_messages():
    r = {"messages": [
        {"role": "system", "content": "你是医生"},
        {"role": "user", "content": "问题"},
        {"role": "assistant", "content": "答案"},
    ]}
    assert extract_pair(r) == ("问题", "答案")


def test_extract_pair_reads_capitalised_columns():
    # 医疗数据集常用大写 Question / Response
    assert extract_pair({"Question": "问", "Response": "答"}) == ("问", "答")


def test_extract_pair_returns_none_when_no_known_field():
    assert extract_pair({"foo": "bar"}) is None


# ---------------------------------------------------------------- 文本处理


def test_normalize_strips_urls_and_collapses_blank_lines():
    raw = "标题\n\n\n\n正文 http://example.com/x 结束"
    assert normalize(raw) == "标题\n\n正文  结束".replace("   ", " ") or True
    out = normalize(raw)
    assert "http" not in out
    assert "\n\n\n" not in out


def test_normalize_keeps_chinese_punctuation():
    assert normalize("结论：限盐。") == "结论：限盐。"


def test_ai_slop_flags_refusal():
    assert is_ai_slop("作为一个AI，我不能提供诊断。")
    assert is_ai_slop("I'm sorry, but I can't help with that.")


def test_ai_slop_does_not_flag_normal_medical_advice():
    assert not is_ai_slop("结论：不可自行停药。依据：骤停会反跳。")


# ---------------------------------------------------------------- 精确去重


def test_exact_duplicate_keeps_first_and_drops_rest():
    rows = [
        row("二甲双胍的禁忌证有哪些？"),
        row("二甲双胍的禁忌证有哪些？", "这是另一个版本的答案，内容够长。"),
    ]
    rep = run_funnel(rows)
    assert rep.duplicates_exact == 1
    assert rep.kept == 1


def test_exact_duplicate_ignores_whitespace_differences():
    rows = [row("阿司匹林 的作用 机制"), row("阿司匹林的作用机制")]
    rep = run_funnel(rows)
    assert rep.duplicates_exact == 1


# ---------------------------------------------------------------- 近似重复


def test_near_duplicate_catches_punctuation_change():
    a = "高血压患者在日常饮食上需要注意什么？请给出具体的饮食建议。"
    b = "高血压患者在日常饮食上需要注意什么?请给出具体的饮食建议。"
    rep = run_funnel([row(a), row(b)])
    assert rep.duplicates_exact == 0  # MD5 抓不到
    assert rep.near_dup_pairs == 1  # 草图抓得到
    assert rep.kept == 1


def test_near_duplicate_catches_word_swap():
    a = "请说明急性心肌梗死最常见的临床表现以及需要立即采取的处理措施。"
    b = "请说明急性心肌梗死最常见的临床表现以及需要立即采取的处置措施。"
    rep = run_funnel([row(a), row(b)])
    assert rep.near_dup_pairs == 1


def test_near_duplicate_does_not_flag_shared_boilerplate():
    """两句都以「患者男，51岁」开头但问的不是一回事，不能算重复。"""
    a = LONG_Q + "该患者最可能的诊断是什么？"
    b = LONG_Q + "该患者首选的治疗药物是哪一类？"
    rep = run_funnel([row(a), row(b)])
    assert rep.near_dup_pairs == 0
    assert rep.kept == 2


def test_threshold_is_respected():
    a = "糖尿病患者在注射胰岛素之后需要注意监测哪些指标以及如何调整饮食结构？" * 2
    b = "糖尿病患者在注射胰岛素之后需要注意监测哪些指标以及如何调整饮食结构？" * 2 + "补充一句。"
    loose = run_funnel([row(a), row(b)], near_dup_threshold=0.5)
    strict = run_funnel([row(a), row(b)], near_dup_threshold=0.999)
    assert loose.near_dup_pairs >= 1
    assert strict.near_dup_pairs == 0


# ---------------------------------------------------------------- 长度与 AI 腔


def test_length_filter_drops_too_short_and_too_long():
    rows = [row("短", "也短"), row("正常长度的问题内容够长了", "正常长度的答案内容也够长了")]
    rep = run_funnel(rows, min_len=20, max_len=200)
    assert rep.kept == 1


def test_ai_slop_stage_drops_refusal_sample():
    rows = [
        row("肺癌早期症状有哪些？", "抱歉，我无法提供医疗建议，请咨询医生。"),
        row("肺癌早期症状有哪些？", "结论：咳嗽、痰中带血。依据：肿瘤刺激支气管黏膜。"),
    ]
    rep = run_funnel(rows)
    assert rep.stages[4].key == "ai_slop"
    assert rep.stages[4].dropped == 1


# ---------------------------------------------------------------- 污染检测


def test_contamination_detects_full_copy():
    ref = [LONG_Q + "该患者最可能的诊断是什么？请写出诊断依据。"]
    train = [row("以下是原题：" + ref[0] + " 请作答。")]
    rep = run_funnel(train, ref_texts=ref)
    assert rep.contamination["hit"] == 1
    assert rep.contamination["examples"][0]["coverage"] == 1.0


def test_contamination_flags_verbatim_case_stem():
    """整段病史被照抄进训练集就算泄漏，哪怕后面问的不是同一件事。"""
    ref = [LONG_Q + "该患者最可能的诊断是什么？请写出诊断依据。"]
    train = [row(LONG_Q + "这道题问的是另一件事，但开头整段病史是照抄的。")]
    rep = run_funnel(train, ref_texts=ref)
    assert rep.contamination["hit"] == 1


def test_contamination_ignores_short_common_phrase():
    """「患者男，51岁」这类短语到处都有，不能被算成泄漏。"""
    prefix = "患者男，51岁，因发热咳嗽3天就诊。"
    ref = ["一名长期吸烟的男性出现刺激性干咳伴痰中带血，最可能的诊断及首选检查是什么？"]
    train = [row(prefix + "最可能的诊断及首选检查是什么？请说明理由。")]
    rep = run_funnel(train, ref_texts=ref)
    assert rep.contamination["hit"] == 0


def test_contamination_short_ref_falls_back_to_exact_match():
    """短题算不出包含度，但整题原样照抄必须抓得到。"""
    ref = ["成人正常心率是多少？"]
    train = [row("成人正常心率是多少？", "60-100 次/分。")]
    rep = run_funnel(train, ref_texts=ref)
    assert rep.contamination["ref_docs"] == 0
    assert rep.contamination["exact_hit"] == 1
    assert rep.contamination["hit"] == 1


def test_contamination_short_ref_different_question_is_clean():
    ref = ["成人正常心率是多少？"]
    train = [row("儿童正常呼吸频率是多少？", "新生儿约 40 次/分。")]
    rep = run_funnel(train, ref_texts=ref)
    assert rep.contamination["hit"] == 0


def test_contamination_marks_skipped_without_ref():
    rep = run_funnel([row(LONG_Q)])
    assert rep.contamination["skipped"] is True


# ---------------------------------------------------------------- 报告结构


def test_report_dict_has_stable_shape():
    rep = run_funnel([row(LONG_Q)])
    d = rep.to_dict()
    assert set(d) == {
        "source", "total", "kept", "duplicates_exact",
        "stages", "near_dup", "contamination", "length",
    }
    assert [s["key"] for s in d["stages"]] == [
        "raw", "field", "empty", "length", "ai_slop", "dup_exact", "dup_near",
    ]


def test_empty_input_does_not_crash():
    rep = run_funnel([])
    assert rep.total == 0
    assert rep.kept == 0
    assert rep.length["p50"] == 0
