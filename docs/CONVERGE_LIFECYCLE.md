# `lifecycle=converge` 收斂生命週期（卡 t_850bddd3）

語義正本＝報告 `Report-fund13-schedule-task統一排程層規劃評估-2026-11-15.md`
（commit `4916dc697`）§3.3／裁決 D-261115-3 項4：

> `converge` 生命週期：每次執行後求值收斂判定，通過即自動置 enabled=false
> 並發「收斂完成」通知。

## 1. 宣告方式

宣告檔（`schedule/tasks.d/<id>.toml`）加：

```toml
[lifecycle]
kind = "converge"
stop_when = "q3.sentinel.done"   # 收斂判定 id（必填）
```

`stop_when` 格式＝`^[a-z][a-z0-9._-]{0,63}$`。不合規＝fail-closed 未收斂
（ERROR 日誌＋`probe_error` 告警，任務照常跑）。

## 2. 判定探針

- 路徑約定＝`<宣告目錄的父目錄>/convergence/<stop_when>.py`
  （預設＝倉內 `schedule/convergence/<id>.py`；`FUND13_SCHED_DECL_DIR`
  覆寫宣告目錄時探針根目錄隨覆寫值推導）。零新增 config 鍵。
- 執行方式＝現 interpreter（`sys.executable`）子行程，逾時固定 300 秒。
- 退出碼契約：
  - `0` ＝收斂（自動停用）。
  - `2` ＝未收斂（正常，照常排程，零通知）。
  - 其他（`1`／`3`／逾時／腳本缺失／未捕獲例外）＝fail-closed 未收斂
    ＋ERROR 日誌＋`probe_error` 告警，任務不受影響。
- 收斂時探針 stdout 末行截 500 字存入 `evidence`。

## 3. 求值時機與通知

- 每次 `status=ok` 執行完結後求值一次（cron／manual 皆爾）；
  `failed`／`timeout` 不求值。求值失敗不改狀態，下次成功執行自動重試。
- 收斂通過即經既有 Alerter 發 `event='converged'` 通知，內容含
  task_id／判定 id／evidence；通道＝任務 `alert.channel` →
  plugin `ALERT_CHANNEL` → log 兜底。零新增外投通道。

## 4. 「自動停用」的實作＝狀態疊加（偏離揭露照卡面）

報告原文為字面置 `enabled=false`；本機制**嚴禁回寫宣告檔／git 樹**，
以狀態檔疊加實作（行為等價，且不於 git 樹製造髒 config）：

- 狀態檔＝`runrec.default_state_dir()/sched_converged.json`
  （預設 `~/.local/state/fund13/sched_converged.json`，
  可用 `FUND13_STATE_DIR` 改根；tmp＋`os.replace` 原子寫，零 DDL、
  零正式庫讀寫）。
- 條目形制＝`{task_id: {converged_at, probe_id, evidence}}`。
- 命中條目的任務：
  - `fund13-sched-run <task_id>` 執行入口跳過（INFO 日誌，回 0）；
  - `missed`／`silence`（dead-man）／Watchdog 判定域全鏈剔除
    （收斂後不再報 missed）。
- 每次載入即讀狀態檔＝服務重載／重啟後保持。

## 5. 重新啟用手法（裁定 9，零新增 CLI）

1. 編輯狀態檔 `<state>/sched_converged.json`，刪除該 task_id 的條目
   （`python - <<'EOF'` 或編輯器皆可；檔為純 JSON dict）。
2. 重載排程服務（Web 端 plugin reload）或重啟服務；外殼路徑無需任何
   動作（下一拍自然執行）。

注意：探針腳本若仍會回 0，任務會在下次成功執行後再次收斂停用——
重新啟用前先確認判定條件本體已處理事務。

## 6. recurring／once 零行為變更

非 `converge` 生命週期任務：不求值、零狀態寫入、零探針行程。
manifest schema 鍵零變動（`stop_when` 原已在 `LIFECYCLE_KEYS`，
converge 必填驗證原已存在）。
