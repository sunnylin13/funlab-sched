"""[t_2a2c557f] 收斂側心跳閘：FetchFinstmt 鏈存活查詢（AC-5 接線，ADR-101 §5.2）。

薄殼定位（卡面 PM 裁決逐字）：讀庫＋算窗＋轉譯退出碼，**零判定邏輯、零複製常數**。
- 判定語意全部在 finfun-finfetch `finstmt_wake_policy.chain_alive_from_rows`
  （單一定義源；本檔只 import，禁複製規則/門檻——口徑漂移＝AC-5 作廢）。
- reason／輔助欄＝診斷性轉譯（僅用 policy 公開 helpers 分類），不承載判定位。
- [t_2ea6ae79] 取數面雙源（判定口徑不動）：①sched_run 舊鏈心跳（SELECT 契約
  逐字不動）＋②v2 拍帳冊 `artifacts/v2_daily/ledger.jsonl` 機械轉譯行（僅收
  status=='ok'；缺席／損壞＝fail-closed rc 3）；轉譯行餵同一 chain_alive_from_rows。

輸出契約：stdout 恰一行 JSON {alive, last_beat, window_start, t, reason, 輔助欄}；
退出碼 0=鏈存活／2=鏈不明（拒判收斂）／3=查詢失敗或缺件（fail-closed）。
紅線：零正式庫寫入（僅 SELECT＋engine readonly）；零告警投遞——處置權在消費端。

用法：python scripts/finstmt_chain_alive_gate.py [--t ISO8601]（--t 預設 now；
naive 輸入視同 Asia/Taipei＝policy §3.3 規約）。
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

EXIT_ALIVE = 0      # 鏈存活（收斂判定可續行）
EXIT_UNKNOWN = 2    # 鏈不明（拒判收斂：不得回「零新增收斂」）
EXIT_FAIL = 3       # 查詢失敗／缺件／日曆不可達（fail-closed）

CST = ZoneInfo('Asia/Taipei')
WINDOW_TRADING_DAYS = 5   # 卡面「判定日前 5 個營業日」（ADR-101 §5.2 收斂窗 N=5）
DEPLOY_DIR = Path.home() / 'workspaces/fund13/.deploy'   # 連線唯一源（卡面指定路徑）


class GateError(Exception):
    """薄殼環境件不可達（缺件／日曆／連線），一律轉退出碼 3 fail-closed。"""


try:  # 缺件＝fail-closed（退出碼 3），不在 import 期崩棧
    from finfun.finfetch import finstmt_wake_policy as _policy
    _POLICY_IMPORT_ERR: str | None = None
except Exception as _e:  # noqa: BLE001 — 缺件形態不限，一律轉 rc 3
    _policy = None
    _POLICY_IMPORT_ERR = f'{type(_e).__name__}: {_e}'


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat(timespec='seconds') if dt else None


def parse_t(raw: str) -> datetime:
    """ISO 字串 → aware(CST)。naive 一律視同 Asia/Taipei（policy §3.3）。"""
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError as e:
        raise GateError(f'bad_t: {e}') from e
    return dt.replace(tzinfo=CST) if dt.tzinfo is None else dt.astimezone(CST)


def compute_window_start(t: datetime) -> datetime:
    """視窗起點＝判定日（CST）往前嚴格第 5 個營業日 00:00 CST。

    fin_cale（環境正本，MyXTAI＋supplement）不可達／越界 → GateError
    （卡面：日曆不可達＝fail-closed 退出碼 3 並給 reason）。
    """
    try:
        from finfun.utils import fin_cale
    except Exception as e:
        raise GateError(f'calendar_unreachable: fin_cale import {type(e).__name__}: {e}') from e
    cur = t.astimezone(CST).date()
    try:
        for _ in range(WINDOW_TRADING_DAYS):
            cur = fin_cale.prev_trading_day(cur - timedelta(days=1))
    except Exception as e:  # CalendarError/BoundsExceeded 一律轉 rc 3
        raise GateError(f'calendar_unreachable: {type(e).__name__}: {e}') from e
    return datetime.combine(cur, time.min, tzinfo=CST)


def resolve_production_url() -> str:
    """正式庫連線唯一源＝.deploy/resolve_dburl.py（卡面契約；值不入 stdout）。"""
    path = DEPLOY_DIR / 'resolve_dburl.py'
    if not path.is_file():
        raise GateError(f'missing_component: {path} 不存在')
    import importlib.util
    spec = importlib.util.spec_from_file_location('_finstmt_gate_dburl', path)
    if spec is None or spec.loader is None:
        raise GateError(f'missing_component: 無法載入 {path}')
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    try:
        spec.loader.exec_module(mod)
        env = mod.load_env()
        url = mod.ENV_VAR_RE.sub(lambda m: env[m.group(1)], mod.active_production_url())
    except GateError:
        raise
    except Exception as e:
        raise GateError(f'missing_component: resolve_dburl {type(e).__name__}: {e}') from e
    if 'ENV_VAR' in url:
        raise GateError('missing_component: DB url 展開後仍有佔位符')
    return url


def fetch_rows(engine, lower_bound: datetime) -> list[dict]:
    """sched_run 唯讀取數（卡面 SQL 契約逐字：僅四欄 SELECT，時間下界＝下推參數）。"""
    from sqlalchemy import text
    stmt = text('select task_id, status, trigger_kind, finished_at '
                'from sched_run where finished_at >= :lb order by finished_at')
    with engine.connect() as conn:
        return [dict(r) for r in conn.execute(stmt, {'lb': lower_bound}).mappings().all()]


def default_query(lower_bound: datetime) -> list[dict]:
    """雙源取數（[t_2ea6ae79] 卡面【目標】1）：①sched_run 舊鏈心跳——現行
    SELECT 契約逐字不動（fetch_rows）；②v2 拍帳冊轉譯行（ledger_heartbeat_rows，
    缺席／損壞 GateError fail-closed）。兩源行同餵 policy.chain_alive_from_rows
    （判定口徑零變動）；行序不承載語意（policy 內部自行排序）。"""
    from sqlalchemy import create_engine
    url = resolve_production_url()   # GateError → run_gate 呼叫端轉 rc 3
    eng = create_engine(url, execution_options={'readonly': True})
    try:
        sched_rows = [{**r, SOURCE_KEY: SOURCE_SCHED}
                      for r in fetch_rows(eng, lower_bound)]
    finally:
        eng.dispose()
    ledger_rows = ledger_heartbeat_rows(LEDGER_PATH, lower_bound)
    return sched_rows + ledger_rows


# --- v2 拍帳冊雙源取數（[t_2ea6ae79] 卡面【目標】1～2：僅取數面改錨，判定口徑不動） --
# 正本＝artifacts/v2_daily/ledger.jsonl（systemd timer 鏈，永不落 sched_run）。
# 本節只做「帳冊行 → policy 心跳行形」的機械轉譯：判定常數零複製
# （四欄字面一律 import policy 公開常數）、零正式庫寫入（純讀檔）。
LEDGER_PATH = Path.home() / 'workspaces/fund13/artifacts/v2_daily/ledger.jsonl'
SOURCE_SCHED = 'sched_run'
SOURCE_LEDGER = 'v2_daily_ledger'
SOURCE_KEY = 'heartbeat_source'   # 診斷性源標（policy 不讀此欄，僅薄殼轉譯用）


def _parse_ts(raw: str) -> datetime:
    """帳冊 ts（UTC ISO，慣例 Z 尾）→ aware(CST)。naive 視同 UTC（帳冊寫入端
    形制＝datetime.now(timezone.utc)；無偏移字尾亦按 UTC 機械換算，受測釘死）。"""
    try:
        dt = datetime.fromisoformat(raw)   # py3.12：Z 尾原生可解析（倉 requires-python>=3.12）
    except ValueError as e:
        raise GateError(f'ledger_corrupt: ts 不可解析 {raw!r} ({e})') from e
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ZoneInfo('UTC'))
    return dt.astimezone(CST)


def ledger_heartbeat_rows(path: Path, lower_bound: datetime) -> list[dict]:
    """拍帳冊末行起逐行機械轉譯成 policy 心跳行形（卡面映射釘死）：

    - 僅 status=='ok'（beat 成功態）構成心跳；gate-red／chain-red 一律不收。
    - finished_at ← ts（UTC→aware CST）。四欄字面引用 policy 公開常數＝零複製。
    - 時間下界過濾＝與 sched_run SELECT 下推同語意。
    - 缺席／損壞（JSON 壞行、缺 ts/status 必填、ts 不可解析）＝GateError
      → run_gate 轉 rc 3 fail-closed；空檔＝零心跳（合法空集，非損壞）。
    """
    if not path.is_file():
        raise GateError(f'ledger_missing: {path} 不存在')
    try:
        lines = path.read_text(encoding='utf-8').splitlines()
    except OSError as e:
        raise GateError(f'ledger_corrupt: {path} 讀取失敗 {type(e).__name__}: {e}') from e
    out: list[dict] = []
    for back, line in enumerate(reversed(lines), start=1):   # 末行起逐行（正本形制）
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except ValueError as e:
            raise GateError(f'ledger_corrupt: 倒數第 {back} 行 JSON 不可解析: {e}') from e
        if not isinstance(rec, dict):
            raise GateError(f'ledger_corrupt: 倒數第 {back} 行非 JSON object')
        ts_raw, status = rec.get('ts'), rec.get('status')
        if not isinstance(ts_raw, str) or not isinstance(status, str):
            raise GateError(f'ledger_corrupt: 倒數第 {back} 行缺 ts/status 必填字串欄')
        finished_at = _parse_ts(ts_raw)      # GateError（ledger_corrupt）直接上浮
        if status != _policy.HEARTBEAT_STATUS:
            continue                          # 非成功態不構成心跳（卡面 1 不收）
        if finished_at < lower_bound:
            continue                          # 下界過濾（同 sched_run 下推語意）
        out.append({
            'task_id': _policy.HEARTBEAT_TASK_ID,
            'status': _policy.HEARTBEAT_STATUS,
            'trigger_kind': _policy.HEARTBEAT_TRIGGER_KIND,
            'finished_at': finished_at,
            SOURCE_KEY: SOURCE_LEDGER,
        })
    out.sort(key=lambda r: r['finished_at'])
    return out


def _localize_rows(rows: list[dict]) -> list[dict]:
    """時間域歸一：全部轉 aware(CST) 再餵 policy（tier 邊界以 CST 日為準；
    PG timestamptz 回 UTC aware；naive 依 policy 規約視同 CST）。"""
    out = []
    for r in rows:
        dt = r.get('finished_at')
        if isinstance(dt, datetime):
            r = {**r, 'finished_at': dt.replace(tzinfo=CST) if dt.tzinfo is None
                 else dt.astimezone(CST)}
        out.append(r)
    return out


def judge(rows: list[dict], window_start: datetime, t: datetime) -> dict:
    """alive 判定＝轉呼 policy.chain_alive_from_rows（零複製）；reason＝診斷分類。"""
    loc = _localize_rows(rows)
    alive = _policy.chain_alive_from_rows(loc, window_start, t)
    # (時間, 源標) 對：源標缺省＝'sched_run'（歷史單源契約，形制不動＝卡面 4）
    beat_pairs = sorted(
        (r['finished_at'], str(r.get(SOURCE_KEY) or SOURCE_SCHED)) for r in loc
        if _policy.heartbeat_row_ok(r) and r.get('finished_at') is not None
        and r['finished_at'] <= t)
    beats = [d for d, _ in beat_pairs]
    in_win = [p for p in beat_pairs if p[0] >= window_start]
    last_beat = beats[-1] if beats else None
    if alive:
        reason = 'chain_alive'
    elif not in_win:
        reason = 'no_heartbeat_in_window'
    elif (t - in_win[-1][0]) > timedelta(
            hours=_policy.max_silence_hours_for(t.astimezone(CST).date())):
        reason = 'last_beat_stale'
    else:
        reason = 'interval_exceeded_or_cross_tier'
    return {
        'alive': alive,
        'last_beat': _iso(last_beat),
        'window_start': _iso(window_start),
        't': _iso(t),
        'reason': reason,
        # 判讀輔助欄（policy 公開 helpers 現算，非判定源）
        'tier_t': _policy.tier_of(t.astimezone(CST).date()),
        'max_silence_hours': _policy.max_silence_hours_for(t.astimezone(CST).date()),
        'beats_in_window': len(in_win),
        # 卡面 3：窗內末拍（無窗內拍則全体末拍）之心跳源；零心跳＝None
        'heartbeat_source': ((in_win or beat_pairs)[-1][1] if beat_pairs else None),
    }


def _fail(t: datetime | None, window_start: datetime | None, reason: str) -> dict:
    return {'alive': None, 'last_beat': None, 'window_start': _iso(window_start),
            't': _iso(t), 'reason': reason}


def run_gate(t: datetime, *, window_calc, query) -> tuple[int, dict]:
    """主 seam：日曆→視窗→取數→policy 判定→退出碼轉譯。"""
    if _policy is None:
        return EXIT_FAIL, _fail(t, None, f'missing_component: finstmt_wake_policy ({_POLICY_IMPORT_ERR})')
    try:
        window_start = window_calc(t)
    except Exception as e:  # noqa: BLE001 — 日曆類一律 fail-closed rc 3
        reason = str(e) if isinstance(e, GateError) else f'calendar_unreachable: {type(e).__name__}: {e}'
        return EXIT_FAIL, _fail(t, None, reason)
    lower = window_start - timedelta(hours=_policy.DEADMAN_MAX_SILENCE_HOURS)
    try:
        rows = query(lower)
    except GateError as e:  # 帳冊缺席／缺件類：reason 逐字＝診斷（卡面 2）
        return EXIT_FAIL, _fail(t, window_start, str(e))
    except Exception as e:  # noqa: BLE001 — 查詢例外 fail-closed（ADR §5.2 規則 4）
        return EXIT_FAIL, _fail(t, window_start, f'query_failed: {type(e).__name__}: {e}')
    if rows is None:
        return EXIT_FAIL, _fail(t, window_start, 'query_failed: rows=None（sched_run 不可達）')
    payload = judge(rows, window_start, t)
    return (EXIT_ALIVE if payload['alive'] else EXIT_UNKNOWN), payload


def main(argv: list[str] | None = None, *, query=None, window_calc=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('--t', default=None, help='判定時刻 ISO8601（預設 now；naive 視同 Asia/Taipei）')
    args = ap.parse_args(argv)
    try:
        t = parse_t(args.t) if args.t else datetime.now(CST)
    except GateError as e:
        print(json.dumps(_fail(None, None, str(e)), ensure_ascii=False))
        return EXIT_FAIL
    if window_calc is None:
        window_calc = compute_window_start
    if query is None:
        query = default_query
    # GateError（resolve_production_url／日曆類）均在 run_gate 內轉 rc 3，此處不再兜
    rc, payload = run_gate(t, window_calc=window_calc, query=query)
    print(json.dumps(payload, ensure_ascii=False))
    return rc


if __name__ == '__main__':
    sys.exit(main())
