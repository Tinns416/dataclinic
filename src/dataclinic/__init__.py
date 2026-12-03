"""dataclinic — 训练之前，先看看你的数据里有什么。"""

from .funnel import Report, Stage, extract_pair, is_ai_slop, normalize, run_funnel
from .report import render_html

__version__ = "0.1.0"
__all__ = [
    "Report",
    "Stage",
    "run_funnel",
    "render_html",
    "normalize",
    "is_ai_slop",
    "extract_pair",
    "__version__",
]
