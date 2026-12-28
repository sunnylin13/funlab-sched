# B2 遷移漂移稽核＋設計定案（卡 t_550d8e68）

> 稽核拍 2026-12-23（manager 增補項：停放 34 天後「宣告檔↔現況逐檔對拍」，
> 防把一個月的無聲漂移固化進新制）。規格正本＝KB
> `dev/reports/Report-fund13-schedule-task統一排程層規劃評估-2026-11-15.md`
> （commit 4916dc697）§4-B2；裁決 D-261115-3／D-261115-7（D1=S1）。
> 紅線：遷移採只讀同跑觀察、禁雙寫；Sentinel 未交付前不动 Q3 收斂鏈
> （Sentinel 已交付：PR#21 合併頭 644d14c 入 main）。

## 一、漂移稽核結果（宣告檔 ↔ 現況，2026-12-23 實查）

### 層 B：6 支 Hermes 遷移對象

| job id | 名稱 | 現況（實查） | B0 宣告 | 定性 | 處置 |
|---|---|---|---|---|---|
| `58b49b95110e` | SR-06 報告推送佇列消費 | 存在/enabled，`*/10 * * * *`，no_agent，`report-push.sh`，last_run 12-23 20:30 ok | `hermes.profiles.58b49b95110e.toml`（B0 stub） | 正常演化 | 升級 exec 宣告 `sr06.report_push` |
| `13008d1f80bb` | FX-4 缺口探針（月拍） | 存在/enabled，`30 9 1 * *`，`gap-probe.sh`，last_run 12-01 ok | B0 stub | 正常演化 | `fx4.gap_probe_monthly` |
| `4234eafc2de2` | XBRL 源檔庫季後收檔 | 存在/enabled，`20 3 20 5,8,11 *`，`xbrl-quarterly-sync.sh`，last_run 11-20 ok | B0 stub | 正常演化 | `xbrl.quarterly_sync` |
| `f2c4feafa56b` | XBRL 源檔庫 Q4 早收 | 存在/enabled，`25 3 25 2 *`，**從未執行**（next 2027-02-25） | B0 stub | 正常演化 | `xbrl.q4_early_sync` |
| `9dd715578ab7` | 盤後 Top100 日摘要 | 存在/enabled，`25 17 * * 1-5`，`top100_daily_digest.py`（workdir finfun-quantanlys），last_run 12-23 17:25 ok | B0 stub | 正常演化 | `quant.top100_daily`（depends_on 首用） |
| `c844f3a5cd87` | Q3 收斂每日檢查 | **已自删（12-21）**：executions.db 12-18/19/20 completed、12-21 cancelled「job removed while running」＝依其自身 prompt 收斂通過自删語義 | `hermes.profiles.c844f3a5cd87.toml`（B0 stub，現為 stale） | 正常演化（自然生命週期閉合——Q3 試行場收斂） | 取代為 `data.q3_convergence_daily`（lifecycle=converge） |

**稽核結論（層 B）**：5 支健康在跑（B0 stub 需升級為 exec 宣告）；1 支
（`c844f3a5cd87`）已依自身收斂 prompt 自删——屬自然生命週期閉合，非漂移。
B0 stub 宣告於影子期保留（inventory 對账舊 Hermes job 仍 active）；切換後移除。

### 層 C：inproc 任務（宣告檔唯一來源，不改行為）

- 現況 entry-point 全量＝**31**（報告 11-15 時 26 ＋ 其後新增 5：
  RunQueueDrain、WalkForwardCalibrate、ChipFlowTask、PreReadCompInfoRosterTask、
  RunQueueFinishPendingFs）。
- B0 快照宣告 28 檔（26 ＋ RunQueueDrain ＋ WalkForwardCalibrate 後補）。
- **缺宣告 3**：`ChipFlowTask`、`PreReadCompInfoRosterTask`、`RunQueueFinishPendingFs`
  ——定性：正常演化（B0 後新增任務）；處置：補建 inproc 宣告。
- **4 個 disable 項**（CalcQuant／UniverseFlags／FactorRefresh／SignalRefresh）：
  config 停用 inproc、系統 crontab（A01/A02/A04/A05）為唯一執行者直至 B3。
  處置：宣告 `enabled=false` ＋註記（B3 轉 inproc 啟用＋刪 crontab 行）。
- 既有 28 檔 B0 stub 標「TODO owner 複核 safety／trigger／heartbeat」——本卡補齊
  （trigger／alert／heartbeat／enabled），runtime 行為零變動（SchedService 仍經
  entry-point＋plan_schedule＋config 註冊；宣告檔＝registry 唯一來源，inventory
  防漂移工具強制對账）。

### 層 A／D（范圍外，僅稽核实查）

- 層 A crontab：B1a/B1b 已落地（backup／fi_guards gate1-3／logrotate／sdklog／
  cf_gap_watch／finstmt_selfcheck／host_watch 等改調 `fund13-sched-run`）；
  A01/A02/A04/A05 仍裸 python（B3 範圍）；A14 bkrej 股利監視一次性自除。
- 層 D systemd：fund13-web（active）、fund13-trade-event-listener（active）、
  chip-liveness／legacy-finstmt×2／runs-retention／sdklog-cleanup timers（在冊）。

## 二、遷移設計定案

### 2.1 六支遷移宣告（kind=exec，影子期安全形制）

| id | trigger | entry（影子期） | safety | 備註 |
|---|---|---|---|---|
| `sr06.report_push` | `*/10 * * * *` | `report_push.py --dry-run`（新增旗標：組文字不 mark） | writes_db=true / idempotent=true | 舊 job 仍實 deliver＋mark；新側影子觀測 |
| `fx4.gap_probe_monthly` | `30 9 1 * *` | `gap-probe.sh`（唯讀＋同日報告覆寫，冪等） | writes_db=false / idempotent=true | 月拍——影子窗內無自然觸發，機制以 --manual 驗證 |
| `xbrl.quarterly_sync` | `20 3 20 5,8,11 *` | `-m ...xbrl_quarterly_sync --dry-run`（零倉寫入比對報告） | writes_db=true / idempotent=true | 長間隔——影子窗內無自然觸發 |
| `xbrl.q4_early_sync` | `25 3 25 2 *` | 同上去（Q4 早收窗） | writes_db=true / idempotent=true | 同上 |
| `quant.top100_daily` | `25 17 * * 1-5` | `top100_daily_digest.py`（唯讀＋md 覆寫，冪等） | writes_db=false / idempotent=true | **depends_on 首用**：←`factor.signal_refresh` same_day skip_and_alert |
| `data.q3_convergence_daily` | `0 9 * * *` | `scripts/q3_convergence_check.py`（唯讀三條件判定） | writes_db=false / idempotent=true | **lifecycle=converge**，stop_when=`q3.data_convergence` |

切換（影子窗 5 日後 OPS 段）：寫庫類宣告 entry 改完整命令（去 `--dry-run`）＋
停用舊 Hermes job＋移除對應 B0 hermes stub；回退＝反向。

### 2.2 depends_on 閘（cli_run，首用落地）

- `check_dependencies(spec, evidence_fn, now)`：逐依賴查 sched_run 同日 ok 紀錄
  （窗口＝當日 00:00 Asia/Taipei→UTC）。全 satisfied→執行；任一未符→
  `on_fail=skip_and_alert`：寫 `skipped` 終態紀錄（status 已在
  runrec.TERMINAL_STATUSES）＋告警（新增 alert event `skip`）＋回 0（跳過非失敗）。
- 證據源＝PG sched_run 唯讀查詢（psycopg2 lazy import）；DB 不可用→fail-open
  ＋留痕（依賴暫未納管不阻斷任務）。
- **A05 enabler**：新增 `factor.signal_refresh`（exec）宣告＋crontab 行改調
  `fund13-sched-run factor.signal_refresh`（命令零變動，B1a 形制）——讓依賴目標
  SignalRefresh 有 sched_run 證據，使 Top100←SignalRefresh 閘實際生效（驗收3）。
  B3 再完整化 A04→A05→Top100 鏈。

### 2.3 Q3 收斂探針（三條件，確定性化 c844f3a5cd87）

旧 agent prompt 三條件（D-261115-3 項1）→ 確定性腳本 `scripts/q3_convergence_check.py`：
1. **全數申報**：universe＝compinfo delisted=false ∧ exchange∈{TSE,OTC}（實查
   2,480 家）；filed＝finstmtaccount 2026Q3 distinct symbol（實查 2,070）；
   缺牌自動歸因（代碼形態：字母尾＝特別股/第二上市、91 開頭＝TDR、02 開頭
   6 碼＝TWM、00 開頭＝ETF/基金、裸 4 碼＝普通股應申報）。條件1＝普通股無缺。
2. **連續 5 營業日零新增零修訂**：finstmtaccount.timestamp／finstatements.issue_ts
   2026Q3 最近 9 日曆日（≈5 營業日＋週末寬容，保守向）無寫入。
3. **殘缺口逐筆歸因名冊完備**：全部缺牌逐筆歸因（自動分類完備；'other'＝待歸因
   旗標）。
- 模式：預設（entry，檢查成功即 rc 0，寫結論 JSON＋stdout 簡報）／`--probe`
  （收斂 rc 0／未收斂 rc 2）。探針檔 `schedule/convergence/q3.data_convergence.py`
  ＝薄包覆（--probe 轉譯退出碼）。
- 紅線：零 DB 寫入（唯讀）；數字實查。Q3 試行場已收斂自删（12-21）——本機制為
  收斂制入排程層（未来申報期承接），首跑即判收斂→狀態疊加停用（正确行為）。

### 2.4 影子同跑觀測（只讀、禁雙寫）

- 新側＝crontab 行調 `fund13-sched-run <task_id>`（與旧 job 同刻觸發）；旧 job 续跑
  （實際寫入/deliver）。新側告警出口＝`log` 影子頻道（只記不發，B0 紅線沿用）。
- 觀測產件：sched_run 紀錄（新側 status／時刻）＋舊 job executions／side-effect
  產件（registry push_status／報告檔／store／md）。比對「觸發時刻、結論」一致。
- 寫庫類（SR-06／XBRL×2）新側走 dry-run（禁雙寫：新側零 commit／零 mark）。
- 長間隔 job（FX-4 月拍／XBRL×2 季拍）影子窗內無自然觸發——機制以
  `fund13-sched-run <task_id> --manual` 驗證，自然觸發留排程日。

## 三、紅線 compliance

- `ALLOW_REAL_TRADING=false` 不觸及（本卡零交易面）。
- 正式庫寫入兩段式：本卡零正式庫寫入（宣告檔＋腳本＋探針均唯讀或 shadow）。
- 密鑰零落盤：DBURL 一律環境注入（`FUND13_SCHED_DBURL`／`FUND13_DBURL_RESOLVER`）。
- 每批可一步退回：宣告檔 `enabled=false`＋旧 Hermes job `enabled` 重新啟用＋
  crontab 行恢復（backup `.deploy/crontab.backup.t_550d8e68_<日期>`）。