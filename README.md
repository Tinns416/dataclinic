# dataclinic

**训练之前，先看看你的数据里有什么。**

A zero-dependency CLI that inspects an instruction-tuning dataset **before** you pay for the training:
five filter stages, near-duplicate clustering, and benchmark-contamination detection. One command,
one self-contained HTML page you can hand to someone else.

[![Python](https://img.shields.io/badge/python-3.10%2B-2b3138)](https://www.python.org/)
[![License](https://img.shields.io/badge/license-MIT-136a58)](LICENSE)
[![Deps](https://img.shields.io/badge/dependencies-none-a8232b)](#)
[![tests](https://github.com/Tinns416/dataclinic/actions/workflows/tests.yml/badge.svg)](https://github.com/Tinns416/dataclinic/actions/workflows/tests.yml)

```bash
pip install git+https://github.com/Tinns416/dataclinic    # 还没发到 PyPI
dataclinic check train.jsonl --ref benchmark.json --html report.html
```

或者免安装，克隆下来直接跑：`python -m dataclinic check ...`（只要 Python 3.10+，没有任何第三方依赖）。

`--html` 生成的是一个**单文件、无外部请求**的页面：双击就能离线打开，也能直接丢进群里。
想先看它长什么样，用仓库自带的小样本（8 条，里面埋了一对近似重复和一条整题照抄）：

```bash
dataclinic check examples/train_demo.jsonl --ref examples/bench_demo.json --html demo.html
```

![报告预览](docs/preview.png)

---

## 它抓到过什么

两个真实数据集，下面的数字都能用一条命令复现。

**① 公开数据集 `FreedomIntelligence/medical-o1-reasoning-SFT`（中文，20,171 条）**

```text
原始                              20,171
  - 题干完全重复                   2,999  (14.87%)  →  17,172
  - 近似重复（Jaccard ≥ 0.70）        43  ( 0.21%)  →  17,129
保留 17,129 / 20,171  (84.9%)
近似重复 44 对，聚成 41 组
评测集污染：0 / 17,129 条疑似泄漏（最长连续重合 9 个 gram，最高覆盖 0%）
长度 p50 321 / p90 537 / p99 713 / max 1176
```

- 14.87% 是**完全一样**的题干，普通 MD5 去重就能抓。
- 剩下 41 组是 MD5 抓不到的：`直径6mm` / `直径6cm`、`病史10年` / `病史十年`、
  `（ ）` / `()`、全角斜杠 `／` / `/`。这类只能靠相似度。
- 和 CMB 验证集比对是 0 条泄漏，最长连续重合 9 个 13-gram（约 21 字），
  属于医学题干天然共有的短语——**工具要能报出 0，也要能解释为什么是 0**。

**② 自建混合训练集（16,000 条，长答案问答 + 四选一选择题）**

```text
保留 15,936 / 16,000  (99.6%)
近似重复 64 对，聚成 64 组
评测集污染：3 / 15,936 条疑似泄漏（覆盖度 100% / 100% / 79%，最长连续重合 102 个 gram）
```

第 3 条是重点。**3 条训练样本完整包含了 CMB 验证集的原题**，覆盖度 100%、100%、79%。
这 3 道题在评测时等于开卷，按 240 题算最多让准确率虚高 1.25 个百分点。

去重脚本不会报这个——它只关心"训练集里有没有重复"，不关心"你拿什么当考卷"。
而后者才是让分数失真的那一类问题。

---

## 一条命令，三件事

| 做 | 抓什么 | 为什么必须做 |
|---|---|---|
| **五道筛子** | 字段缺失 / 归一化后为空 / 长度不合规 / 拒答与 AI 腔 / 题干完全重复 | 前四类会教模型学会"不回答"，第五类会放大少数样本在损失里的权重 |
| **近似重复聚类** | 字符级 3-shingle 的 Jaccard ≥ 0.70 | 改标点、换同义词、全角半角，都能绕过 MD5 |
| **评测集污染** | 训练样本对评测题的**包含度** ≥ 0.5 | 泄漏的题在评测时是开卷，分数涨了也是假的 |

输出三份：终端报告、`--json`（完整数据，JSON 结构稳定）、`--html`（单文件，无外部请求，双击离线可开）。

---

## 判据是怎么定的

这一节是整个项目里唯一需要动脑的部分。规则不难写，**难的是不误报**——一份会误报的报告比没有报告更危险，因为它会让你删掉好数据，或者放过真问题。

### 近似重复：阈值为什么是 0.70

先把题干去掉标点和空白，切成字符级 3-shingle，算 Jaccard。三个实测数字决定了阈值：

| 情况 | Jaccard |
|---|---|
| 只差一个全角问号（`什么？` vs `什么?`） | **1.000**（去标点后完全一致） |
| 同一道题的两个副本，改了两个词 | **0.73 – 0.83** |
| 共用 48 字病史、但问的是两件不同的事 | **0.573** |
| 同一个指令模板、不同题目（选择题） | **0.463** |

真正重复的对全部落在 0.70 以上，最像重复却不是的那一对在 0.573。阈值取在两者之间。

在 20,171 条真实数据上验证过：`0.85` 抓到 18 组，`0.70` 抓到 41 组，**多出来的 23 组抽查了 8 组，全部是真重复**（`6mm`/`6cm` 这种）。所以默认 0.70 不是拍出来的。

另外两条工程上的坑，都写在代码注释里：

- **先去标点再切片**。只差一个标点的两道题，在原始文本上 Jaccard 只有 0.79，够不到线；去掉标点后是 1.0。
- **长度上界剪枝**。`Jaccard ≤ min(|A|,|B|) / max(|A|,|B|)`，长度差太大的对子连上界都够不到，不必去算交集。这一步让 16,000 条的选择题数据从"跑不完"变成 8 秒。

### 污染检测：为什么用"包含度"而不是"重合几处"

第一版数的是"这对样本和评测题有几个 n-gram 重合"。结果在 20,171 条上报了 **17 条**，在混合集上报了 **24 条**——人工看几乎全是 `患者男，51岁` 这种短语巧合。

改成"**这道评测题有多大比例被这条训练样本包含**"，再加两道门槛：

- 评测题干至少 42 字（更短的算不出有意义的比例）
- 连续重合至少 20 个 13-gram（约 32 字），否则算短语巧合

误报从 **17 → 0**、**24 → 3**。减掉的全是假的，剩下的是真的。

**短题兜底**：42 字以下的评测题算不出包含度，改为判断"整题是否原样照抄"。宁可换一种判据，也不要漏掉最直白的那种泄漏。

---

## 用法

```bash
dataclinic check <文件> [--ref 评测集] [--html out.html] [--json out.json]
                        [--min-len 20] [--max-len 3000]
                        [--threshold 0.70] [--ngram 13] [--label 标题]
```

| 参数 | 默认 | 说明 |
|---|---|---|
| `--ref` | 无 | 评测集。给了才查污染，不给就跳过（报告里会写明"未检测"，不会假装 0） |
| `--html` | 无 | 生成单文件 HTML 报告 |
| `--json` | 无 | 完整数据落盘，字段稳定，方便接 CI |
| `--min-len` / `--max-len` | 20 / 3000 | 字符数，按"问 + 答"合计 |
| `--threshold` | 0.70 | 近似重复的 Jaccard 阈值 |
| `--ngram` | 13 | 污染检测的 n-gram 长度 |
| `--label` | 文件名 | 报告标题，避免把本机绝对路径写进要分享的报告 |

输入格式自动识别：`.jsonl` / `.json`（数组，或 `data` / `rows` / `records` / `train` 包裹），
字段自动识别 `messages`（三段式对话）、`Question` + `Response`、`question` + `answer`、`prompt` + `chosen`。

也可以当库用：

```python
from dataclinic import run_funnel, render_html

rep = run_funnel(rows, ref_texts=benchmark_questions)
print(rep.kept, rep.near_dup_groups, rep.contamination["hit"])
open("report.html", "w", encoding="utf-8").write(render_html(rep))
```

---

## 性能

20,171 条中文医疗问答，**13 秒**，单核 CPython，纯标准库。
近似重复不是暴力两两比较：先用 bottom-k 草图建倒排索引，再用长度上界剪枝，
最后才在候选对上算精确 Jaccard。16,000 条选择题数据 8 秒。

---

## 明确不做

- **不打质量分**。质量评分需要模型，不是规则能做的。这个工具只回答"数据有没有结构性问题"。
- **不替你删数据**。只报告，删不删你决定，怎么删也不归它管。
- **不做 Web 服务**。报告是单文件 HTML，能发微信、能进 PR、能离线打开。

---

## 测试

```bash
pytest -q      # 35 passed
```

重点不在"能不能抓到"，而在**"会不会误报"**：共用长病史但问题不同的对子、只差一个标点的对子、
短题干、`<script>` 注入、空数据集、重复渲染是否逐字节一致——都有用例钉住。

---

## License

MIT
