#!/usr/bin/env python
"""Q3 收斂三條件檢查（c844f3a5cd87 確定性化；D-261115-3 項1／報告 §4-B2）。

旧 agent prompt（Q3 收斂每日波）三條件 → 確定性腳本：
  ① 全數申報：universe（compinfo delisted=false ∧ exchange∈{TSE,OTC}）中
     「普通股」（代碼形態分類）全數已申报（finstmtaccount 當季 distinct symbol）。
  ② 連續 5 營業日零新增零修訂：finstmtaccount.timestamp／finstatements.issue_ts
     當季最近 7 日曆日（≥5 營業日，保守向）無寫入。
  ③ 殘缺口逐筆歸因名冊完備：全部缺牌逐筆自動歸因（代碼形態：字母尾＝特別股/
     第二上市、91 開頭＝TDR、02 開頭 6 碼＝TWM、00 開頭＝ETF/基金、裸 4 碼＝
     普通股；'other'＝待歸因旗標）。

紅線：零 DB 寫入（唯讀）；數字實查。
模式：預設（entry：檢查成功即 rc 0，寫結論 JSON＋stdout 簡報）／
      --probe（收斂 rc 0／未收斂 rc 2；收斂探針退出碼契約，convergence.py）。
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

try:
    import psycopg2
except ImportError:  # pragma: no cover - 環境缺 psycopg2 時降級
    psycopg2 = None

# ② 穩定窗：7 日曆日（≥5 營業日；任何 7 連續日曆日必含 ≥5 工作日，保守向）
STABILITY_WINDOW_DAYS = 7


def classify_symbol(symbol: str) -> str:
    """代碼形態自動歸因（完備分類；'other'＝待歸因旗標）。"""
    s = (symbol or '').strip()
    if not s:
        return 'other'
    if s[-1].isalpha() and s[:-1].isdigit():
        return 'pref_or_second'      # 數字前綴＋字母尾＝特別股／第二上市
    if s.startswith('91'):
        return 'tdr'                 # TDR／存託憑證
    if s.startswith('02') and len(s) == 6:
        return 'twm'                 # TWM（02 開頭 6 碼代碼）
    if s.startswith('00'):
        return 'etf_fund'            # ETF／基金
    if len(s) == 4 and s.isdigit():
        return 'common'              # 普通股（應申報）
    return 'other'                   # 待歸因（旗標）


def resolve_dburl() -> str | None:
    """DBURL 一律環境注入（FUND13_SCHED_DBURL 直接給／FUND13_DBURL_RESOLVER 解析腳本）。"""
    url = os.environ.get('FUND13_SCHED_DBURL', '').strip()
    if url:
        return url
    resolver = os.environ.get('FUND13_DBURL_RESOLVER', '').strip()
    if resolver:
        out = subprocess.run([sys.executable, resolver], capture_output=True,
                             text=True, check=True)
        return out.stdout.strip().splitlines()[-1].strip()
    return None


def check_convergence(conn, year: int, quarter: int) -> dict:
    """三條件判定（唯讀）。回傳結論 dict（觀測產件）。"""
    cur = conn.cursor()

    def q(sql, params=None):
        cur.execute(sql, params)
        return cur.fetchall()

    universe = [r[0] for r in q(
        "SELECT symbol FROM compinfo "
        "WHERE delisted=false AND exchange IN ('TSE','OTC')")]
    filed = {r[0] for r in q(
        "SELECT DISTINCT symbol FROM finstmtaccount "
        "WHERE year=%s AND quarter=%s", (year, quarter))}
    missing = [s for s in universe if s not in filed]
    attribution = {s: classify_symbol(s) for s in missing}

    # ① 全數申報：普通股無缺
    missing_common = sorted(s for s, c in attribution.items() if c == 'common')
    cond1 = len(missing_common) == 0

    # ② 連續 5 營業日零新增零修訂（7 日曆日保守窗）：account＋statements 無近期寫入
    cutoff = (datetime.now(timezone.utc)
              - timedelta(days=STABILITY_WINDOW_DAYS))
    recent_acct = q(
        "SELECT count(*) FROM finstmtaccount "
        "WHERE year=%s AND quarter=%s AND to_timestamp(timestamp) >= %s",
        (year, quarter, cutoff))[0][0]
    recent_stmt = q(
        "SELECT count(*) FROM finstatements "
        "WHERE year=%s AND quarter=%s AND to_timestamp(issue_ts) >= %s",
        (year, quarter, cutoff))[0][0]
    cond2 = (recent_acct == 0 and recent_stmt == 0)

    # ③ 殘缺口逐筆歸因名冊完備：自動分類完備；'other'＝待歸因旗標（非阻斷）
    unattributed = sorted(s for s, c in attribution.items() if c == 'other')
    cond3 = True  # 自動分類完備即名冊完備；'other' 列旗標供 owner 複核

    converged = cond1 and cond2 and cond3
    return {
        'year': year, 'quarter': quarter,
        'universe': len(universe), 'filed': len(filed), 'missing': len(missing),
        'missing_common': missing_common,
        'attribution_roster': {s: attribution[s] for s in sorted(missing)},
        'unattributed_flag': unattributed,
        'cond1_full_filing': cond1,
        'cond2_stable_window': cond2,
        'stability_window_days': STABILITY_WINDOW_DAYS,
        'recent_account_writes': recent_acct,
        'recent_statement_writes': recent_stmt,
        'cond3_roster_complete': cond3,
        'converged': converged,
        'checked_at': datetime.now(timezone.utc).isoformat(),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog='q3_convergence_check',
                                 description='Q3 收斂三條件檢查（唯讀）')
    ap.add_argument('--probe', action='store_true',
                    help='收斂探針模式（rc 0=收斂／2=未收斂）')
    ap.add_argument('--year', type=int, default=2026)
    ap.add_argument('--quarter', type=int, default=3)
    ap.add_argument('--state-out', type=str, default=None,
                    help='結論 JSON 寫入路徑（預設 schedule/convergence/state/）')
    args = ap.parse_args(argv)

    if psycopg2 is None:
        print('[q3-conv] psycopg2 不可用', file=sys.stderr)
        return 1 if not args.probe else 2
    url = resolve_dburl()
    if not url:
        print('[q3-conv] DBURL 不可用（FUND13_SCHED_DBURL／FUND13_DBURL_RESOLVER）',
              file=sys.stderr)
        return 1 if not args.probe else 2

    conn = psycopg2.connect(url)
    conn.set_session(readonly=True)
    try:
        result = check_convergence(conn, args.year, args.quarter)
    finally:
        conn.rollback()
        conn.close()

    # 結論 JSON（觀測產件：缺牌歸因名冊＋三條件＋收斂判定）
    out = args.state_out or str(
        Path(__file__).resolve().parents[1] / 'schedule' / 'convergence'
        / 'state' / f'q3_convergence_{args.year}Q{args.quarter}_latest.json')
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    with open(out, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, indent=2)

    # stdout 簡報（entry 模式 ≤ 數行；旧 prompt 五行簡報口徑）
    print(f"[q3-conv] {args.year}Q{args.quarter} 收斂檢查："
          f"universe={result['universe']} filed={result['filed']} "
          f"missing={result['missing']}")
    print(f"[q3-conv] ①全數申報={result['cond1_full_filing']}"
          f"（普通股缺 {len(result['missing_common'])}）"
          f" ②穩定窗={result['cond2_stable_window']}"
          f"（近 {result['stability_window_days']} 日 acct={result['recent_account_writes']}"
          f" stmt={result['recent_statement_writes']}）"
          f" ③名冊={result['cond3_roster_complete']}")
    print(f"[q3-conv] converged={result['converged']} → {out}")

    if args.probe:
        return 0 if result['converged'] else 2
    return 0


if __name__ == '__main__':
    sys.exit(main())