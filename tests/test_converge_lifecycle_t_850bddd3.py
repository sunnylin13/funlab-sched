"""lifecycle=converge 執行面測試（卡 t_850bddd3；報告 4916dc697 §3.3／D-261115-3 項4）。

邊界＝funlab.sched.convergence（求值／狀態疊加）＋ cli_run.main 掛點
＋ missed._live_specs 過濾。期望值出處＝卡面 PM 九條裁定：
1. stop_when 格式 `^[a-z][a-z0-9._-]{0,63}$`，不合規＝fail-closed＋ERROR。
2. 探針路徑＝<宣告目錄父目錄>/convergence/<id>.py（decl_dir 覆寫隨推導）。
3. 探針＝sys.executable 子行程、逾時 300s；0 收斂／2 未收斂／其他 fail-closed。
4. 狀態檔 default_state_dir()/sched_converged.json（tmp+os.replace 原子寫）。
5. 狀態疊加＝註冊段跳過＋missed/dead-man/watchdog 全鏈（禁回寫宣告檔）。
6. 通知 event='converged' 經既有 Alerter，含 task_id／判定 id／evidence。
7. 僅 status=ok 完結後求值；failed/timeout 不求值。
9. 重新啟用＝人工刪條目（文件 docs/CONVERGE_LIFECYCLE.md）。
"""
from __future__ import annotations

import json
import logging
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from funlab.sched import convergence
from funlab.sched.cli_run import main
from funlab.sched.manifest import TaskSpec
from funlab.sched.missed import Watchdog, find_missed
from funlab.sched.runrec import RunRecorder

# ---------------------------------------------------------------- fixtures
OWNER = 'dev-ops'


def _tree(tmp_path: Path, stop_when: str = 'q3.done') -> str:
    """臨時宣告樹：<tmp>/schedule/tasks.d/q3.toml（錨點形制＝預設倉內同構）。"""
    decl = tmp_path / 'schedule' / 'tasks.d'
    decl.mkdir(parents=True, exist_ok=True)
    (tmp_path / 'schedule' / 'convergence').mkdir(parents=True, exist_ok=True)
    (decl / 'q3.toml').write_text(
        'id = "q3.sentinel"\n'
        f'owner = "{OWNER}"\n'
        'kind = "exec"\n'
        'entry = "true"\n'
        'trigger = { type = "cron", expr = "0 10 * * *", tz = "Asia/Taipei" }\n'
        'safety = { writes_db = false, idempotent = true }\n'
        'legacy_ref = "fund13-sched-run q3.sentinel"\n'
        'lifecycle = { kind = "converge", stop_when = "%s" }\n' % stop_when,
        encoding='utf-8')
    return str(decl)


def _probe(tmp_path: Path, probe_id: str, body: str) -> Path:
    p = tmp_path / 'schedule' / 'convergence' / f'{probe_id}.py'
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(body, encoding='utf-8')
    return p


def _rows(spool_dir: Path):
    rows = []
    for f in sorted(spool_dir.glob('*.jsonl')):
        rows += [json.loads(line)
                 for line in f.read_text(encoding='utf-8').splitlines()
                 if line.strip()]
    return rows


class _Proc:
    def __init__(self, returncode):
        self.returncode = returncode


class _Runner:
    """外殼任務子行程替身（探針不受影響：求值走預設 subprocess.run）。"""

    def __init__(self, rcs):
        self.rcs = list(rcs)
        self.calls = []

    def __call__(self, argv, **kw):
        self.calls.append(argv)
        rc = self.rcs.pop(0) if self.rcs else 0
        if rc == 'TIMEOUT':
            raise subprocess.TimeoutExpired(argv, kw.get('timeout', 0))
        return _Proc(rc)


class _Alerts:
    def __init__(self):
        self.sent = []

    def send(self, task_id, event, message, **kw):
        self.sent.append((task_id, event, message))
        return True


PASS_EVIDENCE = 'ALL_DECLARED zero-new-5d gap-registry-complete'


def _probe_script(exit_code: int, evidence: str = 'ok-line') -> str:
    return (f'print("{evidence}")\n'
            f'import sys\nsys.exit({exit_code})\n')


# ------------------------------------------------------------ 驗收標準 1/4
class TestConvergedSkipChain:
    def test_ok_run_converges_marks_state_and_alerts(self, tmp_path, monkeypatch):
        decl = _tree(tmp_path)
        _probe(tmp_path, 'q3.done',
               _probe_script(0, evidence=PASS_EVIDENCE))
        state = tmp_path / 'state'
        monkeypatch.setenv('FUND13_STATE_DIR', str(state))
        rec = RunRecorder(spool_dir=tmp_path / 'spool')
        al = _Alerts()
        rc = main(['q3.sentinel'], declarations=decl, recorder=rec, alerter=al,
                  runner=_Runner([0]), sleeper=lambda s: None)
        assert rc == 0
        st = json.loads((state / 'sched_converged.json').read_text(
            encoding='utf-8'))
        entry = st['q3.sentinel']
        assert entry['probe_id'] == 'q3.done'
        assert 'ALL_DECLARED' in entry['evidence']
        assert entry['converged_at']
        conv = [s for s in al.sent if s[1] == 'converged']
        assert len(conv) == 1
        tid, _ev, msg = conv[0]
        assert tid == 'q3.sentinel'
        assert 'q3.done' in msg and 'ALL_DECLARED' in msg

    def test_next_round_skipped_zero_new_run(self, tmp_path, monkeypatch,
                                             caplog):
        decl = _tree(tmp_path)
        _probe(tmp_path, 'q3.done', _probe_script(0, evidence=PASS_EVIDENCE))
        monkeypatch.setenv('FUND13_STATE_DIR', str(tmp_path / 'state'))
        rec = RunRecorder(spool_dir=tmp_path / 'spool')
        main(['q3.sentinel'], declarations=decl, recorder=rec,
             alerter=_Alerts(), runner=_Runner([0]), sleeper=lambda s: None)
        runner2 = _Runner([0])
        with caplog.at_level(logging.INFO, logger='funlab.sched.cli_run'):
            rc = main(['q3.sentinel'], declarations=decl, recorder=rec,
                      alerter=_Alerts(), runner=runner2,
                      sleeper=lambda s: None)
        assert rc == 0
        assert runner2.calls == []                    # 零執行
        assert len(_rows(tmp_path / 'spool')) == 1    # 零新 run
        assert any('q3.sentinel' in r.message and '跳過' in r.message
                   for r in caplog.records
                   if r.levelno == logging.INFO)

    def test_converged_task_never_missed(self, tmp_path, monkeypatch):
        """收斂後 --check-missed 全鏈零 missed（裁定 5；含 heartbeat 除外）。"""
        decl = _tree(tmp_path)
        _probe(tmp_path, 'q3.done', _probe_script(0))
        monkeypatch.setenv('FUND13_STATE_DIR', str(tmp_path / 'state'))
        rec = RunRecorder(spool_dir=tmp_path / 'spool')
        main(['q3.sentinel'], declarations=decl, recorder=rec,
             alerter=_Alerts(), runner=_Runner([0]), sleeper=lambda s: None)
        al2 = _Alerts()
        rc = main(['--check-missed'], declarations=decl, recorder=rec,
                  alerter=al2)
        assert rc == 0
        assert [r for r in _rows(tmp_path / 'spool')
                if r['task_id'] == 'q3.sentinel' and r['status'] == 'missed'
                ] == []
        assert [s for s in al2.sent if s[1] == 'missed'] == []

    def test_state_persists_across_loader_instances(self, tmp_path,
                                                    monkeypatch):
        """AC4：新 loader 實例（＝新程序呼叫 load）即讀到條目。"""
        decl = _tree(tmp_path)
        _probe(tmp_path, 'q3.done', _probe_script(0))
        state = tmp_path / 'state'
        monkeypatch.setenv('FUND13_STATE_DIR', str(state))
        main(['q3.sentinel'], declarations=decl,
             recorder=RunRecorder(spool_dir=tmp_path / 'spool'),
             alerter=_Alerts(), runner=_Runner([0]), sleeper=lambda s: None)
        assert convergence.is_converged('q3.sentinel') is True
        st = convergence.load_converged_state()   # 全新載入＝重啟語意
        assert 'q3.sentinel' in st


# ------------------------------------------------------------ 驗收標準 2
class TestProbeNotConverged:
    def test_exit2_no_state_task_continues(self, tmp_path, monkeypatch):
        decl = _tree(tmp_path)
        _probe(tmp_path, 'q3.done', _probe_script(2))
        monkeypatch.setenv('FUND13_STATE_DIR', str(tmp_path / 'state'))
        rec = RunRecorder(spool_dir=tmp_path / 'spool')
        al = _Alerts()
        rc = main(['q3.sentinel'], declarations=decl, recorder=rec,
                  alerter=al, runner=_Runner([0, 0]), sleeper=lambda s: None)
        assert rc == 0
        assert not (tmp_path / 'state' / 'sched_converged.json').exists()
        assert al.sent == []                          # 零通知零告警
        rc2 = main(['q3.sentinel'], declarations=decl, recorder=rec,
                   alerter=al, runner=_Runner([0]), sleeper=lambda s: None)
        assert rc2 == 0                               # 照常排程執行
        assert len(_rows(tmp_path / 'spool')) == 2


# ------------------------------------------------------------ 驗收標準 3
class TestProbeFailClosed:
    def _assert_fail_closed(self, tmp_path, monkeypatch, body,
                            stop_when='q3.done'):
        decl = _tree(tmp_path, stop_when=stop_when)
        if body is not None:
            _probe(tmp_path, 'q3.done', body)
        monkeypatch.setenv('FUND13_STATE_DIR', str(tmp_path / 'state'))
        rec = RunRecorder(spool_dir=tmp_path / 'spool')
        al = _Alerts()
        with caplog_at_error() as records:
            rc = main(['q3.sentinel'], declarations=decl, recorder=rec,
                      alerter=al, runner=_Runner([0]),
                      sleeper=lambda s: None)
        assert rc == 0                                # 任務照常成功
        assert not (tmp_path / 'state' /
                    'sched_converged.json').exists()  # 狀態不變
        assert [s for s in al.sent if s[1] == 'probe_error']
        assert any(r.levelno == logging.ERROR for r in records)

    def test_exit1_fail_closed(self, tmp_path, monkeypatch):
        self._assert_fail_closed(tmp_path, monkeypatch, _probe_script(1))

    def test_exit3_fail_closed(self, tmp_path, monkeypatch):
        self._assert_fail_closed(tmp_path, monkeypatch, _probe_script(3))

    def test_missing_script_fail_closed(self, tmp_path, monkeypatch):
        self._assert_fail_closed(tmp_path, monkeypatch, None)

    def test_malformed_stop_when_fail_closed(self, tmp_path, monkeypatch):
        # 裁定1：格式 `^[a-z][a-z0-9._-]{0,63}$`；不合規＝fail-closed＋ERROR。
        # 不合規 id 不得被拼成路徑（零腳本執行）。
        decl = _tree(tmp_path, stop_when='Bad ID!')
        monkeypatch.setenv('FUND13_STATE_DIR', str(tmp_path / 'state'))
        rec = RunRecorder(spool_dir=tmp_path / 'spool')
        al = _Alerts()
        with caplog_at_error() as records:
            rc = main(['q3.sentinel'], declarations=decl, recorder=rec,
                      alerter=al, runner=_Runner([0]),
                      sleeper=lambda s: None)
        assert rc == 0
        assert not (tmp_path / 'state' /
                    'sched_converged.json').exists()
        assert [s for s in al.sent if s[1] == 'probe_error']
        assert any(r.levelno == logging.ERROR for r in records)

    def test_timeout_fail_closed_unit(self, tmp_path, monkeypatch):
        monkeypatch.setenv('FUND13_STATE_DIR', str(tmp_path / 'state'))
        p = _probe(tmp_path, 'q3.done',
                   'import time\ntime.sleep(5)\n')
        converged, _ev, err = convergence.run_probe(p, timeout_sec=0.2)
        assert converged is False and err and '逾時' in err

    def test_probe_error_not_retried_state(self, tmp_path, monkeypatch):
        """求值失敗不改狀態，下次成功執行重試（裁定7）：補放通過探針即收斂。"""
        decl = _tree(tmp_path)
        _probe(tmp_path, 'q3.done', _probe_script(1))
        monkeypatch.setenv('FUND13_STATE_DIR', str(tmp_path / 'state'))
        rec = RunRecorder(spool_dir=tmp_path / 'spool')
        main(['q3.sentinel'], declarations=decl, recorder=rec,
             alerter=_Alerts(), runner=_Runner([0]), sleeper=lambda s: None)
        _probe(tmp_path, 'q3.done', _probe_script(0, evidence='late-ok'))
        main(['q3.sentinel'], declarations=decl, recorder=rec,
             alerter=_Alerts(), runner=_Runner([0]), sleeper=lambda s: None)
        st = convergence.load_converged_state()
        assert st['q3.sentinel']['evidence'] == 'late-ok'


# ------------------------------------------------- 求值時機（裁定7）／8
class TestEvalTiming:
    def test_failed_run_not_evaluated(self, tmp_path, monkeypatch):
        decl = _tree(tmp_path)
        _probe(tmp_path, 'q3.done', _probe_script(0))
        monkeypatch.setenv('FUND13_STATE_DIR', str(tmp_path / 'state'))
        rec = RunRecorder(spool_dir=tmp_path / 'spool')
        rc = main(['q3.sentinel'], declarations=decl, recorder=rec,
                  alerter=_Alerts(), runner=_Runner([7]),
                  sleeper=lambda s: None)
        assert rc == 7
        assert not convergence.is_converged('q3.sentinel')

    def test_timeout_run_not_evaluated(self, tmp_path, monkeypatch):
        decl = _tree(tmp_path)
        _probe(tmp_path, 'q3.done', _probe_script(0))
        monkeypatch.setenv('FUND13_STATE_DIR', str(tmp_path / 'state'))
        rec = RunRecorder(spool_dir=tmp_path / 'spool')
        rc = main(['q3.sentinel'], declarations=decl, recorder=rec,
                  alerter=_Alerts(), runner=_Runner(['TIMEOUT']),
                  sleeper=lambda s: None)
        assert rc == 124
        assert not convergence.is_converged('q3.sentinel')

    def test_manual_ok_also_evaluates(self, tmp_path, monkeypatch):
        decl = _tree(tmp_path)
        _probe(tmp_path, 'q3.done', _probe_script(0, evidence='manual-ev'))
        monkeypatch.setenv('FUND13_STATE_DIR', str(tmp_path / 'state'))
        rec = RunRecorder(spool_dir=tmp_path / 'spool')
        rc = main(['q3.sentinel', '--manual'], declarations=decl,
                  recorder=rec, alerter=_Alerts(), runner=_Runner([0]),
                  sleeper=lambda s: None)
        assert rc == 0
        assert convergence.is_converged('q3.sentinel')

    def test_recurring_never_evaluates(self, tmp_path, monkeypatch):
        """裁定8：recurring 零行為變更——不求值、零狀態、零探針行程。"""
        decl = _tree(tmp_path)
        (Path(decl) / 'q3.toml').write_text(
            'id = "q3.sentinel"\nowner = "dev-ops"\nkind = "exec"\n'
            'entry = "true"\n'
            'trigger = { type = "cron", expr = "0 10 * * *" }\n'
            'safety = { writes_db = false, idempotent = true }\n',
            encoding='utf-8')
        _probe(tmp_path, 'q3.done', _probe_script(0))
        monkeypatch.setenv('FUND13_STATE_DIR', str(tmp_path / 'state'))
        rec = RunRecorder(spool_dir=tmp_path / 'spool')
        rc = main(['q3.sentinel'], declarations=decl, recorder=rec,
                  alerter=_Alerts(), runner=_Runner([0]),
                  sleeper=lambda s: None)
        assert rc == 0
        assert not (tmp_path / 'state' / 'sched_converged.json').exists()

    def test_failed_run_zero_alert_change_probe_free(self, tmp_path,
                                                     monkeypatch):
        """病態排除面：failed 終態不得觸發探針（求值只在 ok 後）。"""
        decl = _tree(tmp_path)
        marker = tmp_path / 'touched'
        p = _probe(tmp_path, 'q3.done',
                   f'open(r"{marker}", "w").close()\nimport sys\n'
                   'sys.exit(0)\n')
        monkeypatch.setenv('FUND13_STATE_DIR', str(tmp_path / 'state'))
        rec = RunRecorder(spool_dir=tmp_path / 'spool')
        main(['q3.sentinel'], declarations=decl, recorder=rec,
             alerter=_Alerts(), runner=_Runner([5]), sleeper=lambda s: None)
        assert not marker.exists()
        assert p.exists()


# -------------------------------------------------- convergence 單元面
class TestConvergenceUnits:
    def test_resolve_probe_path_default_shape(self, tmp_path):
        decl = tmp_path / 'schedule' / 'tasks.d'
        p = convergence.resolve_probe_path('q3.done', decl)
        assert p == decl.parent / 'convergence' / 'q3.done.py'

    def test_resolve_probe_path_env_override_shape(self, tmp_path):
        # 裁定2：decl_dir 被覆寫時隨覆寫值推導（此處覆寫值直接注入）
        decl = tmp_path / 'elsewhere' / 'decls'
        p = convergence.resolve_probe_path('a.b-c_1', decl)
        assert p.parts[-3:] == ('elsewhere', 'convergence', 'a.b-c_1.py')

    def test_resolve_rejects_malformed_ids(self, tmp_path):
        decl = tmp_path / 'd'
        for bad in ('Bad', '1abc', '', 'a' * 65, 'a b', 'a/b', '..'):
            assert convergence.resolve_probe_path(bad, decl) is None
        assert convergence.resolve_probe_path('a' * 64, decl) is not None

    def test_run_probe_rc_mapping(self, tmp_path):
        ok = _probe(tmp_path, 'p0', _probe_script(0, evidence='EV-LINE'))
        conv, ev, err = convergence.run_probe(ok)
        assert (conv, err) == (True, None) and ev == 'EV-LINE'
        nc = _probe(tmp_path, 'p2', _probe_script(2))
        conv, ev, err = convergence.run_probe(nc)
        assert (conv, ev, err) == (False, '', None)
        bad = _probe(tmp_path, 'p1', _probe_script(1))
        conv, ev, err = convergence.run_probe(bad)
        assert conv is False and err

    def test_run_probe_evidence_last_line_truncated_500(self, tmp_path):
        long = 'x' * 800
        p = _probe(tmp_path, 'pe', f'print("first")\nprint("{long}")\n'
                                   'import sys\nsys.exit(0)\n')
        conv, ev, err = convergence.run_probe(p)
        assert conv and err is None
        assert ev == long[:500]

    def test_mark_converged_merges_and_atomic(self, tmp_path, monkeypatch):
        state = tmp_path / 'state'
        monkeypatch.setenv('FUND13_STATE_DIR', str(state))
        convergence.mark_converged('t1', 'p.a', 'ev1')
        convergence.mark_converged('t2', 'p.b', 'ev2')
        st = convergence.load_converged_state()
        assert set(st) == {'t1', 't2'}
        leftovers = [f.name for f in state.iterdir()
                     if f.name != convergence.CONVERGED_STATE_FILENAME]
        assert leftovers == []

    def test_evaluating_recurring_returns_false_no_side_effects(
            self, tmp_path, monkeypatch):
        monkeypatch.setenv('FUND13_STATE_DIR', str(tmp_path / 'state'))
        spec = TaskSpec(id='t', owner='o', kind='exec',
                        lifecycle={'kind': 'recurring'})
        assert convergence.evaluate_convergence(
            spec, tmp_path / 'schedule' / 'tasks.d') is False
        assert not (tmp_path / 'state' /
                    convergence.CONVERGED_STATE_FILENAME).exists()

    def test_state_corrupt_json_treated_empty(self, tmp_path, monkeypatch):
        state = tmp_path / 'state'
        state.mkdir()
        (state / convergence.CONVERGED_STATE_FILENAME).write_text(
            '{ broken', encoding='utf-8')
        monkeypatch.setenv('FUND13_STATE_DIR', str(state))
        assert convergence.load_converged_state() == {}
        assert convergence.is_converged('q3.sentinel') is False


# ----------------------------------------------------- missed 疊加面（裁定5）
class TestLiveSpecsOverlay:
    def _spec(self):
        return TaskSpec(
            id='q3.sentinel', owner='dev-ops', kind='exec',
            legacy_ref='fund13-sched-run q3.sentinel',
            trigger={'type': 'cron', 'expr': '0 10 * * *',
                     'tz': 'Asia/Taipei'},
            lifecycle={'kind': 'converge', 'stop_when': 'q3.done'})

    def test_find_missed_without_state_reports(self, tmp_path, monkeypatch):
        monkeypatch.setenv('FUND13_STATE_DIR', str(tmp_path / 'state'))
        now = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
        hits = find_missed({'q3.sentinel': self._spec()},
                           _EmptyStore(), now=now)
        assert hits    # 基線：hosted-exec cron 任務應有 missed 判定

    def test_find_missed_converged_excluded(self, tmp_path, monkeypatch):
        monkeypatch.setenv('FUND13_STATE_DIR', str(tmp_path / 'state'))
        now = datetime(2026, 12, 19, 12, 0, tzinfo=UTC)
        hits = find_missed({'q3.sentinel': self._spec()}, _EmptyStore(),
                           now=now,
                           converged={'q3.sentinel': {'probe_id': 'q3.done'}})
        assert hits == []

    def test_watchdog_default_reads_state_file(self, tmp_path, monkeypatch):
        """Watchdog 預設路徑（不注入 converged）也吃到狀態檔疊加。"""
        monkeypatch.setenv('FUND13_STATE_DIR', str(tmp_path / 'state'))
        convergence.mark_converged('q3.sentinel', 'q3.done', 'ev')
        rec = RunRecorder(spool_dir=tmp_path / 'spool')
        wd = Watchdog(specs_provider=lambda: {'q3.sentinel': self._spec()},
                      recorder=rec, alerter=_Alerts(),
                      spool_dir=tmp_path / 'spool')
        wd.tick()
        assert [r for r in _rows(tmp_path / 'spool')
                if r['task_id'] == 'q3.sentinel'
                and r['status'] == 'missed'] == []


class _EmptyStore:
    def has_row_at_or_after(self, task_id, when):
        return False

    def last_ok(self, task_id):
        return None


class caplog_at_error:
    """context manager：捕集 funlab.sched ERROR 級日誌（探針 fail-closed 面）。"""

    def __enter__(self):
        self.records = []
        self.handler = _Capture(self.records)
        self.logger = logging.getLogger('funlab.sched')
        self.logger.addHandler(self.handler)
        self.logger.setLevel(logging.DEBUG)
        self._propagate = self.logger.propagate
        self.logger.propagate = False
        return self.records

    def __exit__(self, *exc):
        self.logger.removeHandler(self.handler)
        self.logger.propagate = self._propagate
        return False


class _Capture(logging.Handler):
    def __init__(self, records):
        super().__init__(level=logging.DEBUG)
        self.records = records

    def emit(self, record):
        self.records.append(record)
