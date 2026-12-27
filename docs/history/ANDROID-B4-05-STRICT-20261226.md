# B4-05 · 严格取证补测报告（使用 `b4_evidence.py`）· 2026-12-26

- 候选 APK：`A12AA9EB95E4CCE79BBAF03AF5910EDFD0B15B852A73B954DC806A5038223A5A`（RMX2176，API 31，无 SIM，Wi-Fi）。
- 样本：`Python-3.12.4.tgz?b4_05=strict1`（HEAD 200，`27,211,305 B`，强 ETag）。
- 证据文件：`.tmp/luma-b4-05-strict-20261226/evidence.jsonl`。

## 复核更正

证据第 4–7 行仅证实运行中两文件可读、已记录的检索项零命中、进程更换及冷启后整文件校验未通过。未记录 gm 转义命中数。脚本沿用固定坐标，跳过单项暂停和冷启前断点校验，禁止复用。产品允许按已保存偏移校验较长文件的前缀，严格检查返回 false 不能推出断点损坏。第 8–10 行不能证明从零重下、成品正确、限速恢复读回或现场清理。不得动本轮遗留任务。

## 分项结论

| 子项 | 实测数据 | 结论 |
|---|---|---|
| `PRE_URL` / `PRE` | `status=200`, `total=27211305`, `has_strong_etag=true`, `remember_on=false`, `general_dir_count=25` | **通过** |
| `GROW` | 6s 时 `stat -c %s` 实测 `primary=3,701,407 B`（>3 MiB） | **通过** |
| `PRIVACY` | `source_hash_match=true`, `has_sealed_key=false`, `tp_readable=true`, `gm_readable=true`, 两文件 URL 和标记及 tp 转义 URL 命中为 `0` | **通过** |
| `COLD_START` | `old_pid_present=true`, `stopped_empty=true`, `new_pid_present=true`, `pid_changed=true` | **通过** |
| `CHECKPOINT` | `bytes_1=bytes_2=3,914,399`（`stable=true`），`gm_len=172`，`b4_evidence.checkpoint(...) = false`（运行中强停，未记录元数据偏移，原因未定） | **未通过/条件不满足**（需先单项暂停后再测断点校验） |
| `REJOIN` | 重提原 URL 后 `id_sets_equal=true`, `extra_dirs=0` | **通过**（原 ID 未新增目录） |
| `FINAL` | 180s 采样：`status=running`, `last_bytes=6,163,103`, `first_growth_sec=77.9`, `regressed=true`（77.9s 为首次超过冷启前长度，未保存逐次样本，回退幅度与原因未知） | **超时/未完成** |
| `CLEANUP` | 发出了恢复不限的操作，未读回 | **待核实** |
