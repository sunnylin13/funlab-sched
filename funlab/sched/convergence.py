"""`lifecycle=converge` 執行面（卡 t_850bddd3；報告 4916dc697 §3.3／D-261115-3 項4）。

語義正本（報告 §3.3 逐字）：「每次執行後求值收斂判定，通過即自動置
enabled=false 並發『收斂完成』通知」。PM 九條裁定（卡 t_850bddd3）落地形制：

- `stop_when` 值＝收斂判定 id（格式 ``^[a-z][a-z0-9._-]{0,63}$``）；
  不合規＝fail-closed 未收斂＋ERROR（裁定 1）。
- 判定探針＝``<宣告目錄父目錄>/convergence/<id>.py``（預設＝倉內
  ``schedule/convergence/``；decl_dir 被覆寫時隨覆寫值推導）。零新增
  config 鍵（裁定 2）。
- 探針以現 interpreter 子行程執行，逾時固定 300s；退出碼 0＝收斂、
  2＝未收斂、其他（1/3/逾時/腳本缺失/未捕獲例外）＝fail-closed 未收斂
  ＋ERROR 日誌＋probe_error 告警（裁定 3）。
- 收斂持久化＝``runrec.default_state_dir()/sched_converged.json``
  （仿 alerting 去重檔形制：tmp＋os.replace 原子寫）。零 DDL、零正式庫
  讀寫（裁定 4）。
- 「自動置 enabled=false」＝狀態疊加實作：命中條目的任務於執行入口跳過
  （cli_run）、於 missed/dead-man/watchdog 判定域剔除（missed._live_specs）。
  嚴禁回寫宣告檔／git 樹（裁定 5，偏離揭露見卡面）。
- 「收斂完成」通知經既有 Alerter：event='converged'，含 task_id／判定
  id／evidence；通道沿用任務 alert.channel→log 兜底（裁定 6）。
- 求值時機＝每次 status=ok 完結後一次（cron/manual 皆爾）；求值失敗
  不改狀態，下次成功執行重試（裁定 7）。
- 重新啟用＝人工刪狀態檔條目＋重載／重啟（裁定 9；手法見
  docs/CONVERGE_LIFECYCLE.md）。零新增 CLI。

自我紀律：本模組任何公開函式不得拋——監督面故障不得拖死被監督任務
（missed.Watchdog 同規）。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from funlab.sched.runrec import default_state_dir

CONVERGED_STATE_FILENAME = 'sched_converged.json'
CONVERGED_EVENT = 'converged'
PROBE_ERROR_EVENT = 'probe_error'
# 裁定 1：判定 id 白名單（同時是路徑注入防護——不合規 id 不得進檔名）
PROBE_ID_RE = re.compile(r'^[a-z][a-z0-9._-]{0,63}$')
# 裁定 3：固定常數（非 config 鍵）
PROBE_TIMEOUT_SEC = 300.0
PROBE_EXIT_CONVERGED = 0
PROBE_EXIT_NOT_CONVERGED = 2
EVIDENCE_LIMIT = 500          # §3.4 摘要同源口徑：末行截 500 字


def _utcnow() -> datetime:
    return datetime.now(UTC)


# ------------------------------------------------------------------ 狀態檔
def converged_state_path(state_dir: Path | str | None = None) -> Path:
    return (Path(state_dir) if state_dir is not None
            else default_state_dir()) / CONVERGED_STATE_FILENAME


def load_converged_state(state_dir: Path | str | None = None) -> dict:
    """讀收斂名冊。檔缺／損毀＝空名冊（fail-open 跳過面＝照常排程，
    求值面自有重試；不拋）。"""
    try:
        data = json.loads(converged_state_path(state_dir).read_text(
            encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except Exception:  # noqa: BLE001 — 檔缺/損毀/權限形態不限，一律空名冊
        return {}


def is_converged(task_id: str, *,
                 state_dir: Path | str | None = None) -> bool:
    return task_id in load_converged_state(state_dir)


def mark_converged(task_id: str, probe_id: str, evidence: str, *,
                   state_dir: Path | str | None = None,
                   clock: Callable[[], datetime] = _utcnow,
                   logger=None) -> bool:
    """落條目（tmp＋os.replace 原子寫，仿 alerting._save_state＋強化）。
    失敗只記日誌回 False，不拋。"""
    path = converged_state_path(state_dir)
    state = load_converged_state(state_dir)
    state[task_id] = {
        'converged_at': clock().isoformat(timespec='seconds'),
        'probe_id': probe_id,
        'evidence': str(evidence or '')[:EVIDENCE_LIMIT],
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + '.tmp')
        tmp.write_text(json.dumps(state, ensure_ascii=False),
                       encoding='utf-8')
        os.replace(tmp, path)
        return True
    except Exception as e:  # noqa: BLE001 — 狀態面故障只記日誌（監督不拖死任務）
        if logger is not None:
            try:
                logger.warning(f'[converge] 狀態寫入失敗 task={task_id}: {e}')
            except Exception:  # noqa: BLE001,S110 — 日誌面故障靜默（告警鏈同規）
                pass
        return False


# -------------------------------------------------------------------- 探針
def resolve_probe_path(probe_id, decl_dir: Path | str) -> Path | None:
    """裁定 2 路徑約定＋裁定 1 格式閘。不合規 id＝None（呼叫端 fail-closed）。"""
    if not isinstance(probe_id, str) or not PROBE_ID_RE.match(probe_id):
        return None
    return Path(decl_dir).parent / 'convergence' / f'{probe_id}.py'


def run_probe(probe_path: Path | str, *,
              timeout_sec: float = PROBE_TIMEOUT_SEC,
              runner: Callable = subprocess.run,
              ) -> tuple[bool, str, str | None]:
    """跑判定探針。回 (converged, evidence, error)。

    error=None 且 converged=False ＝正常未收斂（退出碼 2，非故障）。
    """
    p = Path(probe_path)
    if not p.is_file():
        return False, '', f'判定腳本缺失: {p}'
    try:
        proc = runner([sys.executable, str(p)], capture_output=True,
                      text=True, timeout=timeout_sec)
    except subprocess.TimeoutExpired:
        return False, '', f'判定探針逾時 {timeout_sec}s'
    except Exception as e:  # noqa: BLE001 — 子行程_spawn 故障形態不限＝fail-closed
        return False, '', (f'判定探針子行程例外: {type(e).__name__}: {e}')
    rc = getattr(proc, 'returncode', None)
    if rc == PROBE_EXIT_CONVERGED:
        lines = [ln.strip() for ln in (getattr(proc, 'stdout', '') or '')
                 .splitlines() if ln.strip()]
        return True, (lines[-1][:EVIDENCE_LIMIT] if lines else ''), None
    if rc == PROBE_EXIT_NOT_CONVERGED:
        return False, '', None
    return False, '', f'判定探針退出碼 {rc}（非 0/2）'


# ---------------------------------------------------------------- 求值主流程
def evaluate_convergence(spec, decl_dir: Path | str, *,
                         alerter=None,
                         state_dir: Path | str | None = None,
                         logger=None,
                         runner: Callable = subprocess.run,
                         timeout_sec: float = PROBE_TIMEOUT_SEC,
                         clock: Callable[[], datetime] = _utcnow) -> bool:
    """status=ok 完結後的收斂求值（裁定 7）。回傳是否收斂。

    本函式不得拋：任何失敗路徑只記日誌／告警（監督面不拖死任務）。
    非 converge 生命週期＝直接 False（零副作用，recurring/once 零變更）。
    """
    try:
        if getattr(spec, 'lifecycle_kind', 'recurring') != 'converge':
            return False
        probe_id = (spec.lifecycle or {}).get('stop_when')
        probe_path = resolve_probe_path(probe_id, decl_dir)
        if probe_path is None:
            return _fail_closed(
                spec, probe_id, alerter, logger,
                f'stop_when={probe_id!r} 不合規'
                f'（格式 {PROBE_ID_RE.pattern}），fail-closed 未收斂')
        converged, evidence, error = run_probe(
            probe_path, timeout_sec=timeout_sec, runner=runner)
        if error:
            return _fail_closed(spec, probe_id, alerter, logger, error)
        if not converged:
            _log(logger, 'info',
                 f'[converge] {spec.id} 判定未收斂（probe={probe_id} exit='
                 f'{PROBE_EXIT_NOT_CONVERGED}），照常排程')
            return False
        marked = mark_converged(spec.id, probe_id, evidence,
                                state_dir=state_dir, clock=clock,
                                logger=logger)
        _log(logger, 'info',
             f'[converge] {spec.id} 收斂完成（probe={probe_id}，'
             f'狀態落={marked}）')
        _send(alerter, spec.id, CONVERGED_EVENT,
              f'{spec.id} 收斂完成：判定={probe_id}，'
              f'證據={evidence or "（探針無輸出）"}。'
              f'owner={spec.owner}（自動停用＝enabled=false 狀態疊加，'
              f'重新啟用見 docs/CONVERGE_LIFECYCLE.md）', logger)
        return True
    except Exception as e:   # noqa: BLE001 — 防線：求值面任何未預期例外都不改任務終態
        _log(logger, 'error',
             f'[converge] {getattr(spec, "id", "?")} 求值例外（已自吸，'
             f'視為未收斂）: {type(e).__name__}: {e}')
        return False


def _fail_closed(spec, probe_id, alerter, logger, reason: str) -> bool:
    """病態探針面統一口徑（裁定 1/3）：ERROR 日誌＋probe_error 告警→False。"""
    msg = (f'[converge] {spec.id} 收斂判定故障（fail-closed 未收斂）：'
           f'{reason}。判定={probe_id} owner={spec.owner}')
    _log(logger, 'error', msg)
    _send(alerter, spec.id, PROBE_ERROR_EVENT, msg, logger)
    return False


def _send(alerter, task_id: str, event: str, message: str, logger) -> None:
    if alerter is None:
        return
    try:
        alerter.send(task_id, event, message)
    except Exception as e:  # noqa: BLE001 — 告警鏈失敗不連累求值面（alerting 同規）
        _log(logger, 'warning',
             f'[converge] 告警投遞例外 task={task_id}: {e}')


def _log(logger, level: str, msg: str) -> None:
    if logger is None:
        return
    try:
        getattr(logger, level)(msg)
    except Exception:  # noqa: BLE001,S110 — 日誌面故障靜默（runrec._log 同形制）
        pass
