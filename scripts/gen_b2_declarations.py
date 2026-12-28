#!/usr/bin/env python
"""B2 宣告檔產生器（卡 t_550d8e68；報告 §4-B2／§3.3）。

產生：6 支 Hermes 遷移 exec 宣告＋1 支 A05 enabler＋31 支 inproc 宣告
（層 C 宣告檔唯一來源，不改行為——SchedService 仍經 entry-point＋
plan_schedule＋config 註冊；宣告檔＝registry，inventory 防漂移工具強制對账）。

冪等：直接覆寫 tasks.d/ 對應檔（B0 stub → 完整宣告）。重跑安全。
"""
from __future__ import annotations

from pathlib import Path

TASKS_D = Path(__file__).resolve().parents[1] / 'schedule' / 'tasks.d'

VENV_PY = '/home/sunnylin/workspaces/fund13/.venv/bin/python'
OPS_SCRIPTS = '/home/sunnylin/.hermes/profiles/fund13-dev-ops/scripts'
QUANT_SCRIPTS = '/home/sunnylin/.hermes/profiles/fund13-quant/scripts'
SHADOW_LOG_DIR = '/home/sunnylin/workspaces/fund13/.deploy/logs/sched_shadow'

# ---- 共用 alert／heartbeat 形制（影子期 channel=log，B0 紅線沿用）----------
ALERT_CHANNEL = 'log'
ALERT_ON = ['failed', 'missed', 'timeout', 'retry_exhausted', 'skip']

# ---- depends_on（B2 首用落地；報告 §4-B2 驗收3：Top100←SignalRefresh）------
DEPENDS_ON = {
    'quant.top100_daily': [
        {'task': 'factor.signal_refresh', 'within': 'same_day',
         'on_fail': 'skip_and_alert'},
    ],
}

# ---- lifecycle（B2：Q3 收斂承接 c844f3a5cd87；報告 §3.3／D-261115-3 項1）----
LIFECYCLE = {
    'data.q3_convergence_daily': {'kind': 'converge',
                                  'stop_when': 'q3.data_convergence'},
}

# ---- 6 支 Hermes 遷移 exec 宣告＋1 A05 enabler ----------------------------
EXEC_DECLS = [
    # id, owner, entry, cron, safety, timeout, dedupe, hb, legacy_ref, hermes_job, note
    ('sr06.report_push', 'fund13-dev-ops',
     f'FUNFIN_ENV_PATH=/home/sunnylin/workspaces/fund13/finfun/.env {VENV_PY} '
     f'{OPS_SCRIPTS}/report_push.py --dry-run '
     f'>> {SHADOW_LOG_DIR}/sr06_report_push.log 2>&1',
     '*/10 * * * *', {'writes_db': True, 'idempotent': True}, 300, 2, 2,
     'sr06.report_push', '58b49b95110e',
     'SR-06 報告推送佇列消費。影子期 --dry-run（組文字＋輸出，零 mark；'
     '舊 job 仍實 deliver＋mark，禁雙寫）。切換＝去 --dry-run＋停舊 job。'),
    ('fx4.gap_probe_monthly', 'fund13-dev-ops',
     f'{OPS_SCRIPTS}/gap-probe.sh',
     '30 9 1 * *', {'writes_db': False, 'idempotent': True}, 1800, 24, 768,
     'fx4.gap_probe_monthly', '13008d1f80bb',
     'FX-4 缺口探針（月拍）。唯讀正式庫＋同日報告覆寫（冪等）。'
     '長間隔——影子窗內無自然觸發，機制以 --manual 驗證。'),
    ('xbrl.quarterly_sync', 'fund13-dev-ops',
     f'{VENV_PY} -m finfun.finfetch.xbrl_store.xbrl_quarterly_sync --dry-run '
     f'>> {SHADOW_LOG_DIR}/xbrl_quarterly_sync.log 2>&1',
     '20 3 20 5,8,11 *', {'writes_db': True, 'idempotent': True}, 3600, 24, 2400,
     'xbrl.quarterly_sync', '4234eafc2de2',
     'XBRL 源檔庫季後收檔（5/8/11 月 20 日）。影子期 --dry-run（零倉寫入比對報告；'
     'flock 串行紅欄 t_c41c0cd9）。切換＝去 --dry-run＋停舊 job。'),
    ('xbrl.q4_early_sync', 'fund13-dev-ops',
     f'{VENV_PY} -m finfun.finfetch.xbrl_store.xbrl_quarterly_sync --dry-run '
     f'>> {SHADOW_LOG_DIR}/xbrl_q4_early_sync.log 2>&1',
     '25 3 25 2 *', {'writes_db': True, 'idempotent': True}, 3600, 24, 2400,
     'xbrl.q4_early_sync', 'f2c4feafa56b',
     'XBRL 源檔庫 Q4 早收＋前二季修訂檢核（2 月 25 日）。影子期 --dry-run。'
     '切換＝去 --dry-run＋停舊 job。'),
    ('quant.top100_daily', 'fund13-quant',
     f'cd /home/sunnylin/workspaces/fund13/finfun-quantanlys && '
     f'{VENV_PY} {QUANT_SCRIPTS}/top100_daily_digest.py',
     '25 17 * * 1-5', {'writes_db': False, 'idempotent': True}, 900, 4, 80,
     'quant.top100_daily', '9dd715578ab7',
     '盤後 Top100 日摘要。唯讀正式庫＋md 覆寫（冪等）。'
     'depends_on 首用：←factor.signal_refresh same_day skip_and_alert（驗收3）。'),
    ('data.q3_convergence_daily', 'fund13-dev-ops',
     f'{VENV_PY} {Path(__file__).resolve().parent}/q3_convergence_check.py',
     '0 9 * * *', {'writes_db': False, 'idempotent': True}, 600, 4, 26,
     'data.q3_convergence_daily', 'c844f3a5cd87',
     'Q3 收斂每日檢查（c844f3a5cd87 確定性化，D-261115-3 項1）。'
     '唯讀三條件判定（scripts/q3_convergence_check.py）。'
     'lifecycle=converge：stop_when=q3.data_convergence（探針'
     'schedule/convergence/q3.data_convergence.py）。'),
    # A05 enabler（depends_on 依賴目標納管，使 Top100←SignalRefresh 閘實際生效）
    ('factor.signal_refresh', 'fund13-dev-ops',
     f'cd /home/sunnylin/workspaces/fund13 && TZ=Asia/Taipei '
     f'EXCEPTION_DETECT_ENABLED=true EXCEPTION_THESIS_CLIP_ENABLED=true '
     f'KB_DIR=/home/sunnylin/kb/fund13 FUND13_CAPITAL_INCREASE_ADJ=true '
     f'{VENV_PY} -m finfun.factor.signal.refresh_task '
     f'>> /home/sunnylin/workspaces/fund13/.deploy/logs/cron_signal_refresh.log 2>&1',
     '20 17 * * *', {'writes_db': True, 'idempotent': True}, 1800, 4, 26,
     'factor.signal_refresh', None,
     'A05 enabler（B2 depends_on 前置）：訊號刷新，crontab 行改調 '
     'fund13-sched-run（命令零變動，B1a 形制）。讓依賴目標 SignalRefresh '
     '有 sched_run 證據，使 Top100←SignalRefresh 閘實際生效。B3 再完整化 '
     'A04→A05→Top100 鏈。'),
]

# ---- 31 支 inproc 宣告（層 C registry；trigger type=plan 沿用 plan_schedule）--
# (TaskName, enabled, writes_db, idempotent, hb_hours, note)
INPROC_DECLS = [
    ('BookKeeping', True, True, True, 80,
     '讀本結帳（交易日傍晚 readiness tick 窗，plan_schedule 16-19 點每 15 分鐘）'),
    ('CalcQuant', False, True, True, 26,
     '量化計算——inproc 停用（config disable=true），系統 crontab 08:20 '
     'm1_daily.sh score 為唯一執行者直至 B3'),
    ('ChipFlowTask', True, True, True, 26,
     'Chip 資料流（新增 entry-point，B0 後）；排程隨 plan_schedule'),
    ('DealAuditWatch', True, True, True, 26,
     '成交稽核盯盤；排程隨 plan_schedule'),
    ('DividendWriteWatchTask', True, True, True, 26,
     '股利寫入監視（每日 21:50）；排程隨 plan_schedule'),
    ('FactorRefresh', False, True, True, 26,
     '因子刷新——inproc 停用（config disable=true），系統 crontab 17:10 '
     '為唯一執行者直至 B3'),
    ('FetchCapitalEventsTask', True, True, True, 26,
     '資本事件抓取；排程隨 plan_schedule'),
    ('FetchCompInfoTask', True, True, True, 26,
     '公司資訊抓取；排程隨 plan_schedule'),
    ('FetchDailyPriceTask', True, True, True, 26,
     '每日價格抓取（交易日 08:30）；排程隨 plan_schedule'),
    ('FetchExdividendsTask', True, True, True, 26,
     '除權息抓取；排程隨 plan_schedule'),
    ('FetchFinstmtTask', False, True, True, 252,
     '財報抓取——inproc 停用（config disable=true），systemd unit '
     'fund13-legacy-finstmt.service 為執行者（t_40c84a6d）；'
     'id=FetchFinstmt＋heartbeat 252h 為 ADR-101 死人開關釘值（不得改）',
     'FetchFinstmt'),
    ('FetchReturnIndexTask', True, True, True, 26,
     '報酬指數抓取；排程隨 plan_schedule'),
    ('FetchRevenueTask', True, True, True, 26,
     '月營收抓取；排程隨 plan_schedule'),
    ('FetchWarrantInfoTask', True, True, True, 26,
     '權證資訊抓取；排程隨 plan_schedule'),
    ('IcQuintileMonthly', True, True, True, 768,
     'IC 五分位月級產出；排程隨 plan_schedule'),
    ('MonthlyReport', True, True, True, 768,
     '月報產出；排程隨 plan_schedule'),
    ('PaperNav', True, True, True, 26,
     'Paper NAV（lab schema）；排程隨 plan_schedule'),
    ('PaperTrading', True, True, True, 26,
     'Paper Trading（lab schema）；排程隨 plan_schedule'),
    ('PreReadCompInfoRosterTask', True, True, True, 26,
     'compinfo 名冊預讀（每日 14:00 fail-closed）；新增 entry-point，B0 後'),
    ('QuarterlyReport', True, True, True, 2400,
     '季報產出；排程隨 plan_schedule'),
    ('ReconcileCompInfoTask', True, True, True, 26,
     'compinfo 對账；排程隨 plan_schedule'),
    ('ReportAlert', True, False, True, 26,
     '報告警報（唯讀＋告警）；排程隨 plan_schedule'),
    ('ReturnReconcile', True, True, True, 80,
     '報酬對账（交易日 18:00）；排程隨 plan_schedule'),
    ('RevenuePatrolTask', True, True, True, 2400,
     '營收巡檢（季級 1/4/7/10 月 1 日 03:10）；排程隨 plan_schedule'),
    ('RunQueueDrain', True, False, True, 26,
     '回測佇列排空（lab schema，plan trigger）'),
    ('RunQueueFinishPendingFs', True, False, True, 26,
     '回測佇列 finish-pending（新增 entry-point，B0 後；lab schema）'),
    ('SignalRefresh', False, True, True, 26,
     '訊號刷新——inproc 停用（config disable=true），系統 crontab 17:20 '
     '為唯一執行者直至 B3；A05 enabler 已納管 exec 面'),
    ('SipWatch', True, True, True, 26,
     'SIP 停損盯盤；排程隨 plan_schedule'),
    ('UniverseFlags', False, True, True, 26,
     '股票池旗標——inproc 停用（config disable=true），系統 crontab '
     '為唯一執行者直至 B3'),
    ('WalkForwardCalibrate', True, True, True, 80,
     'Walk-Forward 校準（每日 04:10＋季對 done-marker，D-261124-24；'
     '永不寫回權重）'),
    ('WeeklyBrief', True, True, True, 2400,
     '週報；排程隨 plan_schedule'),
]


def _toml_str(s: str) -> str:
    return '"' + s.replace('\\', '\\\\').replace('"', '\\"') + '"'


def write_exec(sid, owner, entry, cron, safety, timeout, dedupe, hb,
               legacy_ref, hermes_job, note):
    lines = [
        f'# B2 遷移宣告（卡 t_550d8e68；報告 §4-B2）。{note}',
        f'id = {_toml_str(sid)}',
        f'owner = {_toml_str(owner)}',
        'kind = "exec"',
        f'entry = {_toml_str(entry)}',
        f'enabled = true',
        f'timeout_sec = {timeout}',
        f'legacy_ref = {_toml_str(legacy_ref)}',
    ]
    if hermes_job:
        lines.append(f'hermes_job = {_toml_str(hermes_job)}')
    lines += [
        '',
        '[trigger]',
        'type = "cron"',
        f'expr = {_toml_str(cron)}',
        'tz = "Asia/Taipei"',
        '',
        '[safety]',
        f'writes_db = {"true" if safety["writes_db"] else "false"}',
        f'idempotent = {"true" if safety["idempotent"] else "false"}',
        '',
        '[alert]',
        f'channel = {_toml_str(ALERT_CHANNEL)}',
        'on = [' + ', '.join(_toml_str(e) for e in ALERT_ON) + ']',
        f'dedupe_hours = {dedupe}',
        '',
        '[heartbeat]',
        f'max_silence_hours = {hb}',
    ]
    for dep in DEPENDS_ON.get(sid, []):
        lines += [
            '',
            '[[depends_on]]',
            f'task = {_toml_str(dep["task"])}',
            f'within = {_toml_str(dep.get("within", "same_day"))}',
            f'on_fail = {_toml_str(dep.get("on_fail", "skip_and_alert"))}',
        ]
    lc = LIFECYCLE.get(sid)
    if lc:
        lines += ['', '[lifecycle]',
                  f'kind = {_toml_str(lc["kind"])}',
                  f'stop_when = {_toml_str(lc["stop_when"])}']
    (TASKS_D / f'{sid}.toml').write_text('\n'.join(lines) + '\n', encoding='utf-8')


def write_inproc(task, enabled, writes_db, idempotent, hb, note, decl_id=None):
    # 檔名用 task 名（inproc.<TaskName>.toml，legacy_chain_guard 測讀此檔名）；
    # 內部 id 預設 inproc.<TaskName>（B0 慣例），可由 decl_id 覆寫
    # （FetchFinstmt 釘值 id='FetchFinstmt'，ADR-101 死人開關 sched_run 鍵）。
    if decl_id is None:
        decl_id = f'inproc.{task}'
    lines = [
        f'# 層 C registry 宣告（卡 t_550d8e68；報告 §3.3）。{note}。',
        '# trigger type=plan：排程隨 plan_schedule（不改行為；宣告檔＝registry，',
        '# inventory 防漂移工具強制對账）。safety＝B0 保守預設（owner 可複核）。',
        f'id = {_toml_str(decl_id)}',
        'owner = "dev-ops"',
        'kind = "inproc"',
        f'entry = {_toml_str(task)}',
        f'enabled = {"true" if enabled else "false"}',
        '',
        '[trigger]',
        'type = "plan"',
        '',
        '[safety]',
        f'writes_db = {"true" if writes_db else "false"}',
        f'idempotent = {"true" if idempotent else "false"}',
        '',
        '[alert]',
        f'channel = {_toml_str(ALERT_CHANNEL)}',
        'on = [' + ', '.join(_toml_str(e) for e in ALERT_ON) + ']',
        f'dedupe_hours = {min(hb, 24)}',
        '',
        '[heartbeat]',
        f'max_silence_hours = {hb}',
    ]
    (TASKS_D / f'inproc.{task}.toml').write_text('\n'.join(lines) + '\n',
                                                 encoding='utf-8')


def main() -> int:
    TASKS_D.mkdir(parents=True, exist_ok=True)
    for decl in EXEC_DECLS:
        write_exec(*decl)
    for decl in INPROC_DECLS:
        write_inproc(*decl)
    print(f'[gen_b2] 寫入 {len(EXEC_DECLS)} exec＋{len(INPROC_DECLS)} inproc '
          f'宣告至 {TASKS_D}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())