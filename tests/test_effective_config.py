"""SCH-101/SCH-124：有效排程設定合併防線（套件預設 ⊕ app 覆寫）。

期望值獨立來源：
- floor 值 {misfire_grace_time:300, coalesce:True, max_instances:1}＝卡 body 修法條＋
  KB R-sched.md SCH-101 建議修法 _JOB_DEFAULTS_FLOOR。
- processpool 丟棄＝R-sched SCH-08（任務 func 是綁定方法，pickle 必失敗）。
- 正式段 fixture＝KB 附件 probes/sch_effective_config.py L10-16 逐字複製
 （審查時 finfun/config.toml [SchedService] 原文）。
Seam 宣告見卡 t_dd995fc8 comment #16324。
"""


def _eff(plugin_cfg):
    """防禦性访问器：修復前每測 independently 紅在自己的斷言（tdd-discipline RED 形制）。"""
    import funlab.sched.service as svc_mod
    fn = getattr(svc_mod, '_effective_scheduler_config', None)
    assert fn is not None, ('SCH-101 defect: service.py missing _effective_scheduler_config '
                            '(套件預設 ⊕ app 覆寫逐鍵深合併防線)')
    return fn(plugin_cfg)


# ---- Slice A：純函數合併語意（SCH-101 驗收測試 1）----

def test_effective_config_merges_app_override():
    """app 段只給 {coalesce=false} → floor 只補缺鍵；app 明示值保留。"""
    cfg = _eff({
        'BACKGROUND_TASK_LOADING': True,           # 非 APScheduler 鍵（對照：應被白名單濾掉）
        'job_defaults': {'coalesce': False},       # R-sched SCH-101 驗收 1 輸入
    })
    assert cfg['job_defaults'] == {
        'misfire_grace_time': 300,   # floor 補缺鍵（APScheduler 裸預設僅 1s，SCH-08）
        'coalesce': False,           # app 明示值不被 floor 覆寫
        'max_instances': 1,          # floor 補缺鍵（SCH-09）
    }

    # app 明示值不被 floor 強壓回預設（卡 body：floor 只補缺鍵，不強壓明示值）
    cfg2 = _eff({'job_defaults': {'misfire_grace_time': 600}})
    assert cfg2['job_defaults'] == {
        'misfire_grace_time': 600, 'coalesce': True, 'max_instances': 1,
    }


# ---- Slice B：_load_config 接線（SCH-101 驗收測試 2/3＋SCH-124）----
import types

from funlab.core.config import Config
from funlab.sched.service import SchedService


class _RecordingScheduler:
    """Seam B 替身：只記錄 configure() kwargs，不建真排程器。"""

    def __init__(self):
        self.calls = []

    def configure(self, **options):
        self.calls.append(options)


class _StubLogger:
    """mylogger 呼叫記錄（本卡斷言只用 info/warning）。"""

    def __init__(self):
        self.messages = []

    def info(self, msg='', *a, **k):
        self.messages.append(('info', str(msg)))

    def warning(self, msg='', *a, **k):
        self.messages.append(('warning', str(msg)))


def _svc(plugin_cfg, scheduler=None):
    """把真實 SchedService._load_config 綁到最小替身（沿 test_reload.py 形制）。

    plugin_cfg 可為 dict（直接包 Config）或既有 Config（正式段 fixture 路徑）。
    """
    svc = types.SimpleNamespace()
    svc._scheduler = scheduler if scheduler is not None else _RecordingScheduler()
    svc.mylogger = _StubLogger()
    svc.plugin_config = plugin_cfg if isinstance(plugin_cfg, Config) else Config(plugin_cfg)
    svc._load_config = types.MethodType(SchedService._load_config, svc)
    return svc


# ---- Slice C：正式段原文 toml fixture 回歸（SCH-101 驗收測試 6）----

# 逐字複製 finfun/config.toml:87-95 [SchedService]（KB probes/sch_effective_config.py L10-16，無機敏值）
_FORMAL_SCHED_SERVICE_TOML = """\
[SchedService]
    BACKGROUND_TASK_LOADING=true
    executors = {default = {type = 'threadpool', max_workers = 20}, processpool = {type='processpool', max_workers=5}}
    job_defaults = {coalesce=false, max_instances=3}
    timezone = 'Asia/Taipei'
"""


def test_formal_toml_fixture_regression(tmp_path):
    """SCH-101 驗收 6：以正式段原文 toml 做 fixture，走生產載入鏈回歸。

    路徑＝probes/sch_effective_config.py 的 effective()：app toml →
    get_section_config(keep_section=True) → SchedService.get_config(file_name=
    'plugin.toml')（套件預設 ⊕ app 覆寫）→ _load_config。期望值獨立來源＝卡 body
    floor 條文＋R-sched SCH-08（processpool 丟棄）；正式段明示值（coalesce=false、
    max_instances=3、timezone）必須保留，floor 只補缺鍵（misfire_grace_time）。
    """
    toml_path = tmp_path / 'formal_sched_service.toml'
    toml_path.write_text(_FORMAL_SCHED_SERVICE_TOML, encoding='utf-8')
    app_cfg = Config(str(toml_path))
    ext = app_cfg.get_section_config(section='SchedService',
                                      default=Config({'SchedService': {}}),
                                      keep_section=True)
    obj = SchedService.__new__(SchedService)   # 只借 get_config（沿探針形制）
    pc = obj.get_config(file_name='plugin.toml', ext_config=ext)

    svc = _svc(pc)                             # pc 已是 Config，helper 直接使用
    svc._load_config()
    kwargs = svc._scheduler.calls[0]

    # floor 只補缺鍵：app 明示 coalesce=false／max_instances=3 保留；缺的 misfire_grace_time 補 300
    assert kwargs['job_defaults'] == {
        'misfire_grace_time': 300, 'coalesce': False, 'max_instances': 3}
    # processpool 丟棄（SCH-08），僅留 threadpool default；app 明示 max_workers=20 保留
    assert kwargs['executors'] == {'default': {'type': 'threadpool', 'max_workers': 20}}
    assert kwargs['timezone'] == 'Asia/Taipei'
    assert 'BACKGROUND_TASK_LOADING' not in kwargs   # 非 APScheduler 鍵不進 configure（SCH-124）


def test_effective_config_drops_processpool_and_warns():
    """SCH-101 驗收 2：processpool 自 executors 丟棄並記 warning。

    期望值獨立來源：R-sched.md SCH-08（任務 func 是綁定方法，processpool
    pickle 必失敗）＋卡 body floor/丟棄條文。
    """
    svc = _svc({
        'executors': {
            'default': {'type': 'threadpool', 'max_workers': 20},
            'processpool': {'type': 'processpool', 'max_workers': 5},   # 必丟棄
        },
        'job_defaults': {'coalesce': False},
    })
    svc._load_config()
    assert len(svc._scheduler.calls) == 1          # init 路徑恰一次 configure
    kwargs = svc._scheduler.calls[0]
    assert set(kwargs['executors']) == {'default'}          # processpool 已丟棄
    assert kwargs['executors']['default']['type'] == 'threadpool'
    assert kwargs['job_defaults'] == {                       # floor 只補缺鍵
        'misfire_grace_time': 300, 'coalesce': False, 'max_instances': 1}
    warns = [m for lvl, m in svc.mylogger.messages if lvl == 'warning']
    assert any('processpool' in m for m in warns)            # 丟棄留痕


def test_effective_config_excludes_non_apscheduler_keys():
    """SCH-101 驗收 3／SCH-124：plugin 自有鍵不進 scheduler.configure。

    期望值獨立來源：apscheduler/schedulers/base.py BaseScheduler._configure
    實際讀取鍵（logger/timezone/jobstore_retry_interval/job_defaults/
    executors/jobstores）；RUN_RECORD 等鍵出處＝service.py setup_run_record/
    _on_start/_register_hook_examples 既有消費點。
    """
    svc = _svc({
        'BACKGROUND_TASK_LOADING': False,     # _load_config 仍須消費（原用途）
        'RUN_RECORD': True,                   # plugin 自有鍵 → 白名單排除
        'ALERT_CHANNEL': 'log',               # plugin 自有鍵 → 白名單排除
        'HOOK_EXAMPLES': True,                # plugin 自有鍵 → 白名單排除
        'ALLOW_MULTI_WORKER_SCHEDULER': True, # plugin 自有鍵 → 白名單排除
        'job_defaults': {'coalesce': False},
    })
    svc._load_config()
    assert svc._background_task_loading is False   # BACKGROUND_TASK_LOADING 原用途保留
    kwargs = svc._scheduler.calls[0]
    for leaked in ('RUN_RECORD', 'ALERT_CHANNEL', 'HOOK_EXAMPLES',
                   'ALLOW_MULTI_WORKER_SCHEDULER', 'BACKGROUND_TASK_LOADING'):
        assert leaked not in kwargs, f'{leaked} 不應進 scheduler.configure'
    # APScheduler 原生鍵白名單（literals，不讀實作常數＝反 tautological）
    assert set(kwargs) <= {'timezone', 'job_defaults', 'executors', 'jobstores',
                           'jobstore_retry_interval', 'logger'}


def test_load_config_logs_effective_settings():
    """卡 body 修法條：啟動時 mylogger.info 印出有效 job_defaults/executors/timezone。"""
    svc = _svc({
        'BACKGROUND_TASK_LOADING': True,
        'timezone': 'Asia/Taipei',
        'executors': {'default': {'type': 'threadpool', 'max_workers': 20}},
        'job_defaults': {'coalesce': True, 'max_instances': 1,
                         'misfire_grace_time': 300},
    })
    svc._load_config()
    infos = [m for lvl, m in svc.mylogger.messages if lvl == 'info']
    assert infos, '_load_config 應記 info 日誌（有效設定以啟動日誌為準）'
    joined = ' '.join(infos)
    for needle in ('job_defaults', 'executors', 'timezone'):
        assert needle in joined, f'啟動日誌缺 {needle}'


def test_low_misfire_grace_time_warns():
    """卡 body 修法條：misfire_grace_time < 60 時 warning（floor 只補缺鍵，
    app 明示低值合法但須留痕）。期望值獨立來源＝卡 body「misfire_grace_time < 60」。"""
    svc = _svc({'job_defaults': {'misfire_grace_time': 30}})
    svc._load_config()
    kwargs = svc._scheduler.calls[0]
    assert kwargs['job_defaults']['misfire_grace_time'] == 30   # app 明示值保留
    warns = [m for lvl, m in svc.mylogger.messages if lvl == 'warning']
    assert any('misfire_grace_time' in m for m in warns)