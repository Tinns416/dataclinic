"""支持 `python -m dataclinic`，方便没装入口脚本时直接跑。"""

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
