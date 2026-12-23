"""B2 Q3 收斂三條件檢查測試（卡 t_550d8e68；c844f3a5cd87 確定性化）。

測面：
1. classify_symbol 代碼形態歸因（完備分類）。
2. check_convergence 三條件判定（假 DB）：全符→converged；缺普通股→未收斂；
   近期寫入→未收斂。
3. main() 模式退出碼：預設 rc 0；--probe 收斂 rc 0／未收斂 rc 2。
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[1] / 'scripts' / 'q3_convergence_check.py'
_spec = importlib.util.spec_from_file_location('q3_convergence_check', _SCRIPT)
_q3 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_q3)


# ---------- 1. classify_symbol ----------

@pytest.mark.parametrize('symbol,expected', [
    ('1101B', 'pref_or_second'),     # 字母尾＝特別股/第二上市
    ('2881A', 'pref_or_second'),
    ('9103', 'tdr'),                 # 91 開頭＝TDR
    ('910322', 'tdr'),
    ('020001', 'twm'),               # 02 開頭 6 碼＝TWM
    ('0050', 'etf_fund'),            # 00 開頭＝ETF/基金
    ('006201', 'etf_fund'),
    ('1101', 'common'),              # 裸 4 碼＝普通股
    ('2330', 'common'),
    ('XYZ', 'other'),                # 非典型＝待歸因
    ('', 'other'),                   # 空＝待歸因
])
def test_classify_symbol(symbol, expected):
    assert _q3.classify_symbol(symbol) == expected


# ---------- 2. check_convergence（假 DB）----------

class _FakeCursor:
    def __init__(self, universe, filed, recent_acct, recent_stmt):
        self._universe = universe
        self._filed = filed
        self._recent_acct = recent_acct
        self._recent_stmt = recent_stmt

    def execute(self, sql, params=None):
        self._sql = sql

    def fetchall(self):
        s = self._sql
        if 'compinfo' in s:
            return [(sym,) for sym in self._universe]
        if 'DISTINCT symbol FROM finstmtaccount' in s:
            return [(sym,) for sym in self._filed]
        if 'count(*) FROM finstmtaccount' in s:
            return [(self._recent_acct,)]
        if 'count(*) FROM finstatements' in s:
            return [(self._recent_stmt,)]
        return []


class _FakeConn:
    def __init__(self, cursor):
        self._cursor = cursor

    def cursor(self):
        return self._cursor

    def set_session(self, **kw):
        pass

    def rollback(self):
        pass

    def close(self):
        pass


def _conn(universe, filed, recent_acct=0, recent_stmt=0):
    return _FakeConn(_FakeCursor(universe, filed, recent_acct, recent_stmt))


def test_convergence_all_common_filed_stable():
    # universe 含普通股＋特別股＋TDR；普通股全申報；無近期寫入
    universe = ['1101', '2330', '1101B', '9103', '0050']
    filed = {'1101', '2330'}          # 普通股全申報；特別股/TDR/ETF 豁免
    r = _q3.check_convergence(_conn(universe, filed), 2026, 3)
    assert r['cond1_full_filing'] is True
    assert r['cond2_stable_window'] is True
    assert r['cond3_roster_complete'] is True
    assert r['converged'] is True
    assert r['missing_common'] == []
    # 歸因名冊完備（缺牌逐筆歸因）
    assert r['attribution_roster']['1101B'] == 'pref_or_second'
    assert r['attribution_roster']['9103'] == 'tdr'
    assert r['attribution_roster']['0050'] == 'etf_fund'


def test_convergence_common_missing():
    # 普通股 2330 未申報 → 條件1 未符 → 未收斂
    universe = ['1101', '2330']
    filed = {'1101'}                  # 2330 缺
    r = _q3.check_convergence(_conn(universe, filed), 2026, 3)
    assert r['cond1_full_filing'] is False
    assert r['missing_common'] == ['2330']
    assert r['converged'] is False


def test_convergence_recent_write_blocks():
    # 普通股全申報但近期有寫入（account）→ 條件2 未符 → 未收斂
    universe = ['1101']
    filed = {'1101'}
    r = _q3.check_convergence(_conn(universe, filed, recent_acct=5), 2026, 3)
    assert r['cond1_full_filing'] is True
    assert r['cond2_stable_window'] is False
    assert r['converged'] is False


def test_convergence_recent_statement_write_blocks():
    universe = ['1101']
    filed = {'1101'}
    r = _q3.check_convergence(_conn(universe, filed, recent_stmt=3), 2026, 3)
    assert r['cond2_stable_window'] is False
    assert r['converged'] is False


# ---------- 3. main() 模式退出碼 ----------

class _FakePsycopg2:
    def __init__(self, conn):
        self._conn = conn

    def connect(self, url):
        return self._conn


def test_main_default_mode_rc0(tmp_path, monkeypatch):
    monkeypatch.setattr(_q3, 'psycopg2',
                        _FakePsycopg2(_conn(['1101', '2330'], {'1101', '2330'})))
    monkeypatch.setattr(_q3, 'resolve_dburl', lambda: 'postgresql://fake')
    out = tmp_path / 'state.json'
    rc = _q3.main(['--state-out', str(out)])
    assert rc == 0
    assert out.exists()
    data = json.loads(out.read_text(encoding='utf-8'))
    assert data['converged'] is True


def test_main_probe_mode_converged_rc0(tmp_path, monkeypatch):
    monkeypatch.setattr(_q3, 'psycopg2',
                        _FakePsycopg2(_conn(['1101'], {'1101'})))
    monkeypatch.setattr(_q3, 'resolve_dburl', lambda: 'postgresql://fake')
    rc = _q3.main(['--probe', '--state-out', str(tmp_path / 's.json')])
    assert rc == 0


def test_main_probe_mode_not_converged_rc2(tmp_path, monkeypatch):
    # 普通股缺 → 未收斂 → --probe rc 2
    monkeypatch.setattr(_q3, 'psycopg2',
                        _FakePsycopg2(_conn(['1101', '2330'], {'1101'})))
    monkeypatch.setattr(_q3, 'resolve_dburl', lambda: 'postgresql://fake')
    rc = _q3.main(['--probe', '--state-out', str(tmp_path / 's.json')])
    assert rc == 2


def test_main_no_dburl_rc1(tmp_path, monkeypatch):
    monkeypatch.setattr(_q3, 'resolve_dburl', lambda: None)
    rc = _q3.main(['--state-out', str(tmp_path / 's.json')])
    assert rc == 1