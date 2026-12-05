"""[t_d6c7c507 範圍2] fund13-sched-run 卡口 scrub 哨兵測（形制對齊 finfetch PR#211 測案）。

背景（PM 裁決 t_c14f0a06 #9806·規格正本 REQ t_cf0902da #9781 D5／FR-3）：
OS crontab 13 條一律經本倉外殼 `fund13-sched-run`（cli_run.main，:191
runner(entry, shell=True) 子行程繼承 os.environ）。外殼被繼承髒 env
`FUND13_ALERT_SUPPRESS=1` 時，子行程（含 .deploy orphan/p1 兩 watch 的
lazy fi_guards.send_alert）整拍靜默告警＝零漏網缺口。修復＝main() 首行
pop＋warning 留痕；進程內稍後自設不受限（fi_guards 註解明文重放工具合法）。

閘a（洩漏負測）：注入 env='1' 打入 main → 斷言 env 已清＋含入口識別
  'fund13-sched-run' 的 warning 留痕＋fake runner 呼叫瞬間見證：
  os.environ 已淨 ∧ 未帶 `env=` kwarg（＝子行程透傳路徑就是被 scrub 的
  os.environ，scrub 生效等價於子行程拿到乾淨 env）。
閘b（乾淨對照）：無 env 打入 → 零 SUPPRESS 相關 warning（scrub 誤觸防線）。
閘c（AST 閘）：pyproject entry `fund13-sched-run` 解析出的模組，其
  main() 跳 docstring 後首語句必為 `os.environ.pop(ENV_KEY, None)` 形制，
  且函式內含含入口名的 warning 留痕；全倉 funlab/ 模組頂層 set 零命中。

紅線（卡 t_d6c7c507）：send_alert 判定與抑制邏輯、fi_guards、告警路由零
觸碰——本檔不 import fi_guards，只經 fake recorder/alerter/runner 注入
seam 觀察，零庫零外投。
"""
from __future__ import annotations

import ast
import logging
import os
import re
import subprocess
from pathlib import Path

import pytest

from funlab.sched import cli_run
from funlab.sched.cli_run import main

REPO_ROOT = Path(__file__).resolve().parents[1]
ENV_KEY = 'FUND13_ALERT_SUPPRESS'
ENTRY_TOKEN = 'fund13-sched-run'

# ── 外殼 harness（對齊 test_b0_cli_run.py 形制）────────────────────────────
BASE = """
owner = "dev-ops"

[retry]
max = 1
backoff_sec = 0
"""

OK_SPEC = """
id = "a"
kind = "exec"
entry = "true"
trigger = { type = "cron", expr = "0 10 * * *", tz = "Asia/Taipei" }
safety = { writes_db = false, idempotent = true }
"""


def _decl(tmp_path: Path, body: str) -> str:
    d = tmp_path / 'tasks.d'
    d.mkdir(exist_ok=True)
    (d / 'a.toml').write_text(body + BASE, encoding='utf-8')
    return str(d)


class _Proc:
    """subprocess.CompletedProcess 替身。"""

    def __init__(self, returncode):
        self.returncode = returncode


class _EnvSpyRunner:
    """runner 注入 seam：呼叫瞬間快照 os.environ（子行程透傳斷言靶）。

    真 runner=subprocess.run 未帶 env kwarg → 子行程在 spawn 瞬間繼承
    os.environ；本替身於同一時點取證，scrub 缺位時 env_at_spawn 仍髒。
    """

    def __init__(self):
        self.calls = []
        self.kws = []
        self.env_at_spawn = None

    def __call__(self, argv, **kw):
        self.calls.append(argv)
        self.kws.append(kw)
        self.env_at_spawn = os.environ.get(ENV_KEY, 'CLEAN')
        return _Proc(0)


class _Rec:
    def __init__(self):
        self.rows = []

    def write(self, record):
        self.rows.append(record)


class _Alerts:
    def __init__(self):
        self.sent = []

    def send(self, task_id, event, message, **kw):
        self.sent.append((task_id, event))
        return True


class _Capture(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.records: list[logging.LogRecord] = []

    def emit(self, record):
        self.records.append(record)


def _run_main_with_capture(decl, runner):
    """打入 main＋捕 mylogger 留痕（logger 取模組屬性，缺退回同名 logger）。"""
    cap = _Capture()
    logger = getattr(cli_run, 'mylogger', None) or logging.getLogger(
        cli_run.__name__)
    logger.addHandler(cap)
    try:
        rc = main(['a'], declarations=decl, recorder=_Rec(),
                  alerter=_Alerts(), runner=runner)
    finally:
        logger.removeHandler(cap)
    return rc, cap


# ── 閘a：洩漏負測（注入 env=1 → env 已清＋warning 留痕＋子行程透傳乾淨）──
def test_dirty_env_scrubbed_and_clean_env_passed_to_child(monkeypatch,
                                                          tmp_path):
    decl = _decl(tmp_path, OK_SPEC)
    monkeypatch.setenv(ENV_KEY, '1')
    # 判別紅側前置：髒 env 態確立（scrub 缺位時下方 env/env_at_spawn 斷言必紅）
    assert os.environ[ENV_KEY] == '1'

    runner = _EnvSpyRunner()
    rc, cap = _run_main_with_capture(decl, runner)

    assert rc == 0, f'外殼應正常完成，rc={rc}'
    assert runner.calls == ['true'], '任務未跑到＝seam 斷言全部失真'
    assert ENV_KEY not in os.environ, (
        f'main() 起動後 {ENV_KEY} 仍在 env＝scrub 缺位')
    # 子行程透傳斷言：spawn 瞬間 env 已淨，且 runner 未帶 env kwarg
    # （透傳路徑＝os.environ 本體；若改帶 env= 顯式傳參需同步修本斷言）
    assert runner.env_at_spawn == 'CLEAN', (
        f'子行程 spawn 瞬間 env 仍帶 {ENV_KEY}＝告警抑制外洩子行程')
    assert runner.kws[0].get('env') is None, (
        'runner 帶了 env= 顯式傳參＝透傳路徑變更，本斷言需隨之遷移')
    assert any(ENV_KEY in r.getMessage() and r.levelno >= logging.WARNING
               for r in cap.records), (
        'scrub 命中稽核留痕（warning）未見')
    assert any(ENTRY_TOKEN in r.getMessage()
               and r.levelno >= logging.WARNING for r in cap.records), (
        f'warning 留痕缺入口識別 {ENTRY_TOKEN!r}')


# ── 閘b：乾淨 env 對照（零 warning，scrub 誤觸防線）───────────────────────
def test_clean_env_produces_no_suppress_warning(monkeypatch, tmp_path):
    decl = _decl(tmp_path, OK_SPEC)
    monkeypatch.delenv(ENV_KEY, raising=False)

    runner = _EnvSpyRunner()
    rc, cap = _run_main_with_capture(decl, runner)

    assert rc == 0
    assert runner.calls == ['true']
    assert not [r for r in cap.records if ENV_KEY in r.getMessage()], (
        '乾淨 env 卻出現 SUPPRESS 相關留痕＝scrub 誤觸')


# ── AST 工具（錨 finfetch PR#211 測案同形）────────────────────────────────
def _parse(rel: str) -> ast.Module:
    return ast.parse((REPO_ROOT / rel).read_text(encoding='utf-8-sig'))


def _main_fn(tree: ast.Module) -> ast.FunctionDef:
    for n in tree.body:
        if isinstance(n, ast.FunctionDef) and n.name == 'main':
            return n
    raise AssertionError('模組頂層無 def main()')


def _strip_docstring(body: list[ast.stmt]) -> list[ast.stmt]:
    if (body and isinstance(body[0], ast.Expr)
            and isinstance(body[0].value, ast.Constant)
            and isinstance(body[0].value.value, str)):
        return body[1:]
    return body


def _is_scrub_stmt(st: ast.stmt) -> bool:
    """語句形制＝<target> = os.environ.pop(ENV_KEY, None)（或裸 Expr）。"""
    if isinstance(st, (ast.Assign, ast.Expr)):
        val = st.value
    else:
        return False
    if not isinstance(val, ast.Call) or not isinstance(val.func, ast.Attribute):
        return False
    f = val.func
    if f.attr != 'pop':
        return False
    if not (isinstance(f.value, ast.Attribute) and f.value.attr == 'environ'
            and isinstance(f.value.value, ast.Name)
            and f.value.value.id == 'os'):
        return False
    return bool(val.args) and (isinstance(val.args[0], ast.Constant)
                               and val.args[0].value == ENV_KEY)


def _warning_has_entry_token(fn: ast.FunctionDef, token: str) -> bool:
    for n in ast.walk(fn):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr == 'warning'
                and any(isinstance(a, ast.Constant)
                        and isinstance(a.value, str) and token in a.value
                        for a in n.args)):
            return True
    return False


def _entry_module_rel() -> tuple[str, str]:
    """pyproject entry 唯一正本：`fund13-sched-run = "mod:main"` → (模組, 相對路徑)。"""
    text = (REPO_ROOT / 'pyproject.toml').read_text(encoding='utf-8')
    m = re.search(r'^\s*fund13-sched-run\s*=\s*"([\w.]+):main"\s*$',
                  text, re.MULTILINE)
    assert m, 'pyproject 找不到 fund13-sched-run entry（entry 形制變更需同步遷移本閘）'
    mod = m.group(1)
    return mod, mod.replace('.', '/') + '.py'


# ── 閘c1：entry 模組 main() 首句級 scrub＋含入口名 warning ────────────────
def test_entry_main_first_statement_scrubs():
    mod, rel = _entry_module_rel()
    assert (REPO_ROOT / rel).is_file(), f'entry 模組檔缺失: {rel}'
    assert mod == cli_run.__name__, (
        f'entry 模組 {mod} 與受測模組 {cli_run.__name__} 不一致＝閘漂移')

    fn = _main_fn(_parse(rel))
    body = _strip_docstring(fn.body)
    assert body and _is_scrub_stmt(body[0]), (
        f'{rel}：main() 首句（跳 docstring）非 os.environ.pop({ENV_KEY!r}, None)'
        '＝scrub 後移至 import/subprocess 可達點或遭移除')
    assert _warning_has_entry_token(fn, ENTRY_TOKEN), (
        f'{rel}：main() 缺含入口名 {ENTRY_TOKEN!r} 的 warning 稽核留痕')


# ── 閘c2：全倉 funlab/ 模組頂層自設 SUPPRESS 零命中（本倉零污染源）────────
def test_no_module_top_self_set_in_repo():
    hits = []
    for p in (REPO_ROOT / 'funlab').rglob('*.py'):
        tree = ast.parse(p.read_text(encoding='utf-8-sig'))
        for n in tree.body:  # 僅頂層
            if (isinstance(n, ast.Assign)
                    and any(isinstance(t, ast.Subscript)
                            and isinstance(t.value, ast.Attribute)
                            and t.value.attr == 'environ'
                            and isinstance(t.value.value, ast.Name)
                            and t.value.value.id == 'os'
                            and isinstance(t.slice, ast.Constant)
                            and t.slice.value == ENV_KEY
                            for t in n.targets)):
                hits.append(p.relative_to(REPO_ROOT).as_posix())
    assert hits == [], f'本倉模組頂層自設 {ENV_KEY}（污染源）：{hits}'
