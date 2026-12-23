"""B2 depends_on 閘測試（卡 t_550d8e68；報告 §4-B2 驗收3 首用落地）。

測面：
1. check_dependencies 純函式：無依賴→satisfied；依賴全符→satisfied；
   任一未符→unmet 清單。
2. same_day_window_utc：台北日界→UTC 窗口正確（跨日邊界）。
3. SchedRunDependencyEvidence：有 ok 紀錄→True；無→False；DB 不可用→fail-open。
4. main() 接線：依賴未符→skipped 終態＋skip 告警＋回 0（不執行 entry）。
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path

import pytest

from funlab.sched.cli_run import (
    SchedRunDependencyEvidence,
    check_dependencies,
    main,
    same_day_window_utc,
)
from funlab.sched.manifest import TaskSpec


# ---------- 1. check_dependencies 純函式 ----------

def _spec(deps):
    return TaskSpec(id='t.x', owner='tester', kind='exec', entry='true',
                    safety={'writes_db': False, 'idempotent': True},
                    depends_on=deps)


def test_no_dependencies_satisfied():
    sat, unmet = check_dependencies(_spec([]), lambda *a: False,
                                    datetime(2026, 12, 23, 9, 0,
                                             tzinfo=timezone.utc))
    assert sat is True
    assert unmet == []


def test_all_deps_satisfied():
    sat, unmet = check_dependencies(
        _spec([{'task': 'a', 'within': 'same_day', 'on_fail': 'skip_and_alert'}]),
        lambda task_id, s, e: True,
        datetime(2026, 12, 23, 9, 0, tzinfo=timezone.utc))
    assert sat is True
    assert unmet == []


def test_one_dep_unmet():
    sat, unmet = check_dependencies(
        _spec([{'task': 'a', 'within': 'same_day', 'on_fail': 'skip_and_alert'},
               {'task': 'b', 'within': 'same_day', 'on_fail': 'skip_and_alert'}]),
        lambda task_id, s, e: task_id == 'a',   # a 符、b 未符
        datetime(2026, 12, 23, 9, 0, tzinfo=timezone.utc))
    assert sat is False
    assert unmet == ['b']


def test_evidence_receives_same_day_window():
    seen = {}

    def ev(task_id, s, e):
        seen['window'] = (s, e)
        return True

    check_dependencies(_spec([{'task': 'a', 'within': 'same_day',
                               'on_fail': 'skip_and_alert'}]), ev,
                       datetime(2026, 12, 23, 9, 30, tzinfo=timezone.utc))
    s, e = seen['window']
    # 2026-12-23 台北日 → UTC 前一日 16:00 起、次日 16:00 止
    assert s == datetime(2026, 12, 22, 16, 0, tzinfo=timezone.utc)
    assert e == datetime(2026, 12, 23, 16, 0, tzinfo=timezone.utc)


# ---------- 2. same_day_window_utc ----------

def test_same_day_window_midnight_taipei():
    # 台北 2026-12-23 00:30 ＝ UTC 2026-12-22 16:30 → 窗口仍為 12-23 台北日
    s, e = same_day_window_utc(datetime(2026, 12, 22, 16, 30,
                                        tzinfo=timezone.utc))
    assert s == datetime(2026, 12, 22, 16, 0, tzinfo=timezone.utc)
    assert e == datetime(2026, 12, 23, 16, 0, tzinfo=timezone.utc)


def test_same_day_window_utc_noon():
    s, e = same_day_window_utc(datetime(2026, 12, 23, 4, 0, tzinfo=timezone.utc))
    # UTC 12-23 04:00 ＝ 台北 12-23 12:00 → 窗口 12-23 台北日
    assert s == datetime(2026, 12, 22, 16, 0, tzinfo=timezone.utc)
    assert e == datetime(2026, 12, 23, 16, 0, tzinfo=timezone.utc)


# ---------- 3. SchedRunDependencyEvidence ----------

class _FakeEngine:
    """sqlite 模擬 sched_run 證據表。"""

    def __init__(self, rows):
        self._rows = rows

    def connect(self):
        return _FakeConn(self._rows)


class _FakeConn:
    def __init__(self, rows):
        self._rows = rows

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def execute(self, stmt, params):
        hit = any(r['task_id'] == params['t'] and r['status'] == 'ok'
                  and r['s'] <= params['s'] < params['e'] for r in self._rows)
        return _FakeResult(hit)


class _FakeResult:
    def __init__(self, hit):
        self._hit = hit

    def first(self):
        return (1,) if self._hit else None


def test_evidence_has_ok_record():
    rows = [{'task_id': 'a', 'status': 'ok',
             's': datetime(2026, 12, 22, 16, 0, tzinfo=timezone.utc)}]
    ev = SchedRunDependencyEvidence(lambda: 'sqlite://',
                                    engine_factory=lambda url: _FakeEngine(rows))
    assert ev.has_ok_in_window(
        'a', datetime(2026, 12, 22, 16, 0, tzinfo=timezone.utc),
        datetime(2026, 12, 23, 16, 0, tzinfo=timezone.utc)) is True


def test_evidence_no_record():
    ev = SchedRunDependencyEvidence(lambda: 'sqlite://',
                                    engine_factory=lambda url: _FakeEngine([]))
    assert ev.has_ok_in_window(
        'a', datetime(2026, 12, 22, 16, 0, tzinfo=timezone.utc),
        datetime(2026, 12, 23, 16, 0, tzinfo=timezone.utc)) is False


def test_evidence_db_unavailable_fail_open():
    # url_provider 回 None → DB 不可用 → fail-open（True，不阻斷任務）
    ev = SchedRunDependencyEvidence(lambda: None)
    assert ev.has_ok_in_window(
        'a', datetime(2026, 12, 22, 16, 0, tzinfo=timezone.utc),
        datetime(2026, 12, 23, 16, 0, tzinfo=timezone.utc)) is True


def test_evidence_query_error_fail_open():
    def boom(url):
        raise RuntimeError('engine 构造失败')

    ev = SchedRunDependencyEvidence(lambda: 'postgresql://x', engine_factory=boom)
    assert ev.has_ok_in_window(
        'a', datetime(2026, 12, 22, 16, 0, tzinfo=timezone.utc),
        datetime(2026, 12, 23, 16, 0, tzinfo=timezone.utc)) is True


# ---------- 4. main() 接線：依賴未符 → skipped ----------

def _write_decl(dirpath: Path, task_id: str, deps):
    dep_lines = '\n'.join(
        f'[[depends_on]]\ntask = "{d}"\nwithin = "same_day"\n'
        f'on_fail = "skip_and_alert"' for d in deps)
    (dirpath / f'{task_id}.toml').write_text(
        f'id = "{task_id}"\nowner = "tester"\nkind = "exec"\n'
        f'entry = "echo RUN-{task_id}"\n\n[safety]\n'
        f'writes_db = false\nidempotent = true\n\n{dep_lines}\n',
        encoding='utf-8')


class _RecordingRecorder:
    def __init__(self):
        self.records = []

    def write(self, record):
        self.records.append(record)


class _RecordingAlerter:
    def __init__(self):
        self.sent = []

    def send(self, task_id, event, message):
        self.sent.append((task_id, event, message))


def test_main_dep_unmet_skips_with_record_and_alert(tmp_path):
    decl = tmp_path / 'decls'
    decl.mkdir()
    _write_decl(decl, 'top100', ['signal_refresh'])
    rec = _RecordingRecorder()
    alt = _RecordingAlerter()
    # 依賴證據：signal_refresh 無 ok 紀錄（未符）
    ev = SchedRunDependencyEvidence(lambda: None)  # fail-open? 不——這測未符路徑
    # 用注入口：dependency_evidence 給一個恒 False 的樁
    class _FalseEv:
        def has_ok_in_window(self, task_id, s, e):
            return False

    rc = main(['top100'], declarations=decl, recorder=rec, alerter=alt,
              runner=lambda *a, **k: None,
              dependency_evidence=_FalseEv())
    assert rc == 0
    assert len(rec.records) == 1
    assert rec.records[0].status == 'skipped'
    assert rec.records[0].trigger_kind == 'dependency'
    assert 'signal_refresh' in rec.records[0].error_summary
    assert len(alt.sent) == 1
    assert alt.sent[0][1] == 'skip'


def test_main_dep_met_runs(tmp_path):
    decl = tmp_path / 'decls'
    decl.mkdir()
    _write_decl(decl, 'top100', ['signal_refresh'])
    rec = _RecordingRecorder()
    alt = _RecordingAlerter()
    ran = {}

    class _TrueEv:
        def has_ok_in_window(self, task_id, s, e):
            return True

    def runner(cmd, **k):
        ran['cmd'] = cmd
        class P:
            returncode = 0
        return P()

    rc = main(['top100'], declarations=decl, recorder=rec, alerter=alt,
              runner=runner, dependency_evidence=_TrueEv())
    assert rc == 0
    assert ran['cmd'] == 'echo RUN-top100'
    assert any(r.status == 'ok' for r in rec.records)