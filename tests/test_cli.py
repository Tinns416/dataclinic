"""命令行端到端：一条命令进去，json + html 出来。"""

from __future__ import annotations

import json

from dataclinic.cli import main

Q = "一名58岁男性患者，因反复咳嗽咳痰10年、活动后气促3年、双下肢水肿1周入院，既往吸烟40年。"


def _write(path, rows):
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows), encoding="utf-8")
    return path


def test_check_writes_json_and_html(tmp_path, capsys):
    src = _write(tmp_path / "train.jsonl", [
        {"question": Q + "最可能的诊断是什么？", "answer": "结论：慢阻肺。"},
        {"question": Q + "最可能的诊断是什么？", "answer": "结论：慢阻肺急性加重。"},
        {"question": Q + "首选哪类药物治疗？", "answer": "结论：支气管扩张剂。"},
    ])
    ref = tmp_path / "bench.json"
    ref.write_text(json.dumps([{"question": Q + "最可能的诊断是什么？", "answer": "A"}],
                              ensure_ascii=False), encoding="utf-8")

    out_json = tmp_path / "deep" / "report.json"
    out_html = tmp_path / "deep" / "report.html"

    code = main(["check", str(src), "--ref", str(ref),
                 "--json", str(out_json), "--html", str(out_html)])

    assert code == 0
    assert out_json.exists() and out_html.exists()

    d = json.loads(out_json.read_text(encoding="utf-8"))
    assert d["total"] == 3
    assert d["duplicates_exact"] == 1
    # 第 3 行和第 1 行共用同一段病史，先被近似重复丢掉；留下的 1 条是整题照抄
    assert d["contamination"]["hit"] == 1
    assert "<html" in out_html.read_text(encoding="utf-8").lower()

    printed = capsys.readouterr().out
    assert "保留" in printed and "疑似泄漏" in printed


def test_check_accepts_json_array_file(tmp_path, capsys):
    src = tmp_path / "train.json"
    src.write_text(json.dumps([{"Question": Q, "Response": "答案内容够长可以通过筛子。"}],
                              ensure_ascii=False), encoding="utf-8")
    assert main(["check", str(src)]) == 0
    assert "保留 1 / 1" in capsys.readouterr().out


def test_missing_file_raises_friendly_error(tmp_path):
    import pytest

    with pytest.raises(SystemExit) as exc:
        main(["check", str(tmp_path / "nope.jsonl")])
    assert "找不到文件" in str(exc.value)


def test_broken_jsonl_reports_line_number(tmp_path):
    import pytest

    bad = tmp_path / "bad.jsonl"
    bad.write_text('{"question":"a","answer":"b"}\n{不是json}\n', encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        main(["check", str(bad)])
    assert "第 2 行" in str(exc.value)


def test_rows_that_are_not_objects_are_counted_not_crashed(tmp_path, capsys):
    src = tmp_path / "weird.jsonl"
    src.write_text('"just a string"\n{"question":"' + Q + '","answer":"答案内容够长。"}\n',
                   encoding="utf-8")
    assert main(["check", str(src)]) == 0
    out = capsys.readouterr().out
    assert "字段缺失" in out
