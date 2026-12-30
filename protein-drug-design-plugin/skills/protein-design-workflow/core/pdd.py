#!/usr/bin/env python3
"""pdd — 通用核心的启动器（无需安装、无需 PYTHONPATH）。

  python3 <skill>/core/pdd.py validate      --scenario <scenarios/<id>/> [--set NAME=VALUE ...]
  python3 <skill>/core/pdd.py show          --scenario ...
  python3 <skill>/core/pdd.py build-controls --scenario ... --out DIR
  python3 <skill>/core/pdd.py schedule      --scenario ... --protocol s05 --candidates FILE --out DIR
  python3 <skill>/core/pdd.py cache         --scenario ... --protocol s05 --results GLOB --inputs-glob GLOB --out DIR
  python3 <skill>/core/pdd.py calibrate     --scenario ... --out DIR
  python3 <skill>/core/pdd.py label         --scenario ... --thresholds FILE --results GLOB...
  python3 <skill>/core/pdd.py geometry      --scenario ... --root DIR
  python3 <skill>/core/pdd.py pool          --scenario ... --gen-dir DIR --out DIR
  python3 <skill>/core/pdd.py liabilities   --scenario ... --candidates FILE --out DIR
  python3 <skill>/core/pdd.py wetlab-pkg    --scenario ... --candidates FILE --out DIR [--sitefree]
  python3 <skill>/core/pdd.py s1-concordance --scenario ... --primary-csv P.csv --orthogonal-csv O.csv [--dualaxis-csv D.csv] [--csv OUT]
  python3 <skill>/core/pdd.py selftest
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pdd_core.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
