"""[t_0ed3eea6 PR-C] T-4.12 宣告檔載入測（funlab-sched 面）。

①manifest 載入器接受 `finstmt_legacy_chain.guard.toml`（欄位逐釘 DevSpec §9.5）；
②F7 斷言：`inproc.FetchFinstmtTask.toml` 的 `enabled` 仍為 false
（＝例行拍復掛未發生，舊鏈由 systemd unit 承載之既有裁決零變動）。
"""
from pathlib import Path

from funlab.sched.manifest import load_dir, load_file

TASKS_D = Path(__file__).resolve().parents[1] / 'schedule/tasks.d'
DECL = TASKS_D / 'finstmt_legacy_chain.guard.toml'


def test_guard_decl_loads_clean():
    spec, errors = load_file(DECL)
    assert errors == [] and spec is not None
    assert spec.id == 'finstmt_legacy_chain.guard'
    assert spec.owner == 'dev-ops'
    assert spec.kind == 'exec'
    assert spec.enabled is True
    assert '.deploy/finstmt_legacy_chain_guard.sh' in spec.entry
    assert spec.entry.startswith('TZ=Asia/Taipei ')
    assert 'cron_finstmt_legacy_chain_guard.log' in spec.entry
    assert spec.legacy_ref == 'fund13-sched-run finstmt_legacy_chain.guard'


def test_guard_decl_fields_verbatim():
    import tomllib
    raw = tomllib.loads(DECL.read_text(encoding='utf-8'))
    assert raw['trigger'] == {'type': 'cron', 'expr': '20 9,21 * * *',
                              'tz': 'Asia/Taipei'}
    assert raw['timeout_sec'] == 300
    assert raw['retry'] == {'max': 1}
    assert raw['alert'] == {'channel': 'log', 'dedupe_hours': 6}
    assert raw['heartbeat'] == {'max_silence_hours': 14}
    assert raw['safety'] == {'writes_db': False, 'idempotent': True}


def test_tasks_d_dir_still_loads_whole():
    specs, errors = load_dir(TASKS_D)
    assert errors == [], errors
    assert 'finstmt_legacy_chain.guard' in specs
    assert specs['finstmt_legacy_chain.guard'].max_silence_hours == 14


def test_f7_legacy_finstmt_task_still_disabled():
    """F7：例行拍宣告檔零動搖（舊鏈承載＝systemd unit，非 funlab-sched）。"""
    import tomllib
    raw = tomllib.loads(
        (TASKS_D / 'inproc.FetchFinstmtTask.toml').read_text(encoding='utf-8'))
    assert raw.get('enabled') is False
