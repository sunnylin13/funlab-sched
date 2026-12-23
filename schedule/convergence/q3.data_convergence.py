#!/usr/bin/env python
"""收斂判定探針：q3.data_convergence（lifecycle=converge，報告 §3.3／§4-B2）。

薄包覆——轉呼 scripts/q3_convergence_check.py --probe，轉譯退出碼：
  收斂 rc 0／未收斂 rc 2（convergence.py 探針契約；其他 rc＝probe_error fail-closed）。
判定三條件（全數申報 ∧ 連續 5 營業日零新增零修訂 ∧ 殘缺口逐筆歸因名冊完備）
實現在 scripts/q3_convergence_check.py（唯讀、數字實查）。
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

# schedule/convergence/<this> → parents[2] = 倉根
_CHECK = Path(__file__).resolve().parents[2] / 'scripts' / 'q3_convergence_check.py'


def main() -> int:
    if not _CHECK.exists():
        print(f'[q3-probe] 檢查腳本缺席: {_CHECK}', file=sys.stderr)
        return 3  # probe_error（腳本缺失）→ convergence fail-closed
    proc = subprocess.run([sys.executable, str(_CHECK), '--probe'])
    return proc.returncode


if __name__ == '__main__':
    sys.exit(main())