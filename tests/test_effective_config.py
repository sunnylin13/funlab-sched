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