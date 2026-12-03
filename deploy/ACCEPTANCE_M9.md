# M9 驗收狀態（TK-60）

範圍 T-058～T-086。日期 2026-12-03。這次沒有開拋棄式 VM，也沒有連上測試 VM 重跑。標成「通過」的項目，是儲存庫裡的自動測試，或是測試 VM（192.168.100.183）先前已經實跑過的指令。測試 VM 的管理預設是 `admin`／`admin`，只供這台功能測試機。

測試 VM 已實跑：`upgrade.sh`（多次成功）、`backup.sh`、`python -m worker capacity`（樣本不足）、`python -m worker eval-cer`（1 段）。

| ID | 項目 | 狀態 | 依據 |
|---|---|---|---|
| T-058 | migration 把既有 `demo/` 錄音標成測試資料；公開 API 不回 `is_test` | 通過 | `api/tests/test_admin_test_data.py` |
| T-059 | `GET /api/admin/test-data` 只計測試列 | 通過 | 同上 |
| T-060 | 確認碼不對時不刪任何資料 | 通過 | 同上 |
| T-061 | 確認碼正確時只刪測試資料 | 通過 | 同上 |
| T-062 | `test-data` 沒有 `--yes` 只列出，有 `--yes` 才刪 | 通過 | 同上 |
| T-063 | 管理頁一鍵刪除：確認字串不是 `DELETE-TEST-DATA` 不能送出；完成後顯示刪除筆數 | 通過 | `tests/e2e/test_data_t063.mjs`。Playwright 打開 `/admin/test-data`，API 由頁面攔截模擬，不打真實資料庫，也不在測試 VM 刪除。空字串與大小寫不符時送出鈕停用且沒有送出；正確字串送出後顯示已刪除的錄音、逐字稿與句子筆數 |
| T-064 | 發行包含程式、已建置前端、自檢音檔；`--with-model` 另含模型 | 通過 | `tests/test_release_install.py::test_T064_release_with_and_without_model` |
| T-065 | 乾淨 VM 離線安裝 | 暫緩（Bruce 2026-12-03 決定先不開拋棄式 VM） | 發行包內容由 T-064 檢查。沒有在乾淨機器上解開離線包裝一次 |
| T-066 | 模型缺失或損壞時安裝結束碼 4 | 通過 | `tests/test_release_install.py` 的 `test_T066_missing_model_exits_4`、`test_T066_corrupt_bundle_exits_4` |
| T-067 | `/api/health` 的 `version` 與 `VERSION` 一致；檔案缺失或空白時為 `unknown` | 通過 | `api/tests/test_health.py` |
| T-068 | 空資料庫 `upgrade head`、`downgrade base`、再 `upgrade head` | 通過 | `api/tests/test_migrations_roundtrip.py::test_T068_empty_db_upgrade_downgrade_base_upgrade` |
| T-069 | 拋棄式 VM 升級與回退演練 | 暫緩（Bruce 2026-12-03 決定先不開拋棄式 VM） | `tests/test_upgrade.py` 的 `test_T069_success_keeps_data_and_old_release`、`test_T069_health_failure_rolls_back` 用暫存資料庫模擬成功與 health 失敗回退。測試 VM 的 `upgrade.sh` 多次成功，但不是拋棄式機器上的回退演練 |
| T-070 | 備份內容、權限與保留份數 | 通過 | `tests/test_backup.py::test_T070_backup_contents_permissions_and_rotation`。測試 VM 已跑過 `backup.sh` |
| T-071 | 從零還原演練 | 暫緩（Bruce 2026-12-03 決定先不開拋棄式 VM） | `tests/test_restore.py` 覆蓋校驗失敗不停服務、已有資料沒有 `--force` 就拒絕、空庫可從備份還原。沒有在拋棄式 VM 上從零還原 |
| T-072 | 備份目的地不可寫時保留舊備份；告警失敗不改結束碼 | 通過 | `tests/test_backup.py` 的 `test_T072_unwritable_destination_keeps_old_backups`、`test_T072_alert_failure_does_not_change_exit` |
| T-073 | 匯入目錄不可讀時開啟告警，恢復後解除 | 通過 | `worker/tests/test_alerts.py::test_T073_unreadable_root_opens_and_resolves` |
| T-074 | 太久沒錄音只看真實錄音 | 通過 | `worker/tests/test_alerts.py` 的 `test_T074_stale_uses_real_recordings_only`、`test_T074_no_real_recording_uses_channel_created_at` |
| T-075 | 同一告警尊重 `ALERT_REPEAT_MINUTES` | 通過 | `worker/tests/test_alerts.py::test_T075_repeat_respects_interval` |
| T-076 | 一個管道失敗不中斷其他管道 | 通過 | `worker/tests/test_alerts.py::test_T076_one_channel_failure_does_not_stop_others` |
| T-077 | 測試通知寫 audit，回應不含 token | 通過 | `api/tests/test_admin_alerts.py::test_T077_test_notification_audits_without_token` |
| T-078 | 轉錄吞吐量；`rtf` 為 null 時 `keeping_up` 也是 null | 通過 | `api/tests/test_admin_metrics.py::test_T078_metrics_rtf_backlog_and_keeping_up` |
| T-079 | 轉錄積壓告警開啟，消化後解除 | 通過 | `worker/tests/test_alerts.py::test_T079_backlog_opens_and_resolves` |
| T-080 | `bench` 報告 RTF，不寫資料庫 | 通過 | `worker/tests/test_bench.py` |
| T-081 | `capacity` 依近 N 天真實錄音估算；跨度不足或沒有真實錄音時標示樣本不足 | 通過 | `api/tests/test_capacity.py`。測試 VM 實跑結果是樣本不足 |
| T-082 | `eval-cer` 的每段與整體 CER；樣本不能從公開或管理 API 取得 | 通過 | `worker/tests/test_eval_cer.py`、`api/tests/test_eval_samples_private.py`。測試 VM 跑過 1 段。正式 30 段見下方 O-10／O-11 |
| T-083 | 正式模式拒絕與帳號相同、過短或常見弱密碼；test 模式只警告 | 通過 | `tests/test_install_security.py` 的 `test_T083_prod_rejects_admin_equal_and_short`、`test_T083_test_mode_warns_and_continues` |
| T-084 | 正式模式拒絕 `0.0.0.0/0` 與 `::/0` | 通過 | `tests/test_install_security.py::test_T084_prod_rejects_world_cidrs` |
| T-085 | 真實 nginx 上的自簽憑證：80 轉 443，管理路徑要驗證 | 暫緩 | 要在測試機或正式機的 nginx 上實跑。自動測試 `tests/test_install_security.py::test_T085_nginx_selfsigned_redirect_and_admin_auth` 在有 `nginx` 時，用臨時設定檢查 301 轉址與未帶帳密的 401；沒有 nginx 就略過。本次驗收環境沒有 nginx，該測試略過，也沒有在 VM 的站台上重跑 |
| T-086 | 回歸樣本的解析、頻道、`started_at`、時長與去重 | 通過 | `worker/tests/test_regression_set.py`。只用暫存資料庫與暫存 `STORAGE_ROOT`。樣本目前是合成音 |

## 待補

| ID | 項目 | 狀態 |
|---|---|---|
| O-10／O-11 | CER 真實樣本 30 段。模型輸出只是初稿，由 Bruce 校正後才寫進 `reference` | 待補 |
