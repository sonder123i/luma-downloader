# A13 结果 · 发布中断持久索引失败补测

2026-12-24 · 仅本地 JVM 验证；未改产品源码，未触碰设备。

## 范围与基线

- 起点 `HEAD` `7349831`；复用 A12 publication 17 场景证据，源码未变。
- 选中 031–035 中未覆盖点：索引连续失败时两次重开应保持 CHECK、不重复发布、索引可补写且只出现同一成品。
- 写集：仅 `android/tests/PublicationChecks.java`（新增 `indexOutage` 场景断言）。

## 验证

- 命令：`.venv/Scripts/python.exe -B android/tests/check_publication.py`
- 结果：exit 0，2.0s，`PASS 17 publication scenarios + invalid journal, card, receipt`（新场景在旧 17 场景之外执行并通过）。
- 改前实际行为：索引返回 false 时 `Publication.finish` 抛 IOException；`recover` 连续两次返回 `CHECK`，日志、暂停标记与字节保持不变，`inserts=1/releases=1`；清故障后一次恢复为 `SAVED`，再恢复为 `FREE`，无重复插入/发布。行为已正确，无需生产修复。
- 未重跑 range/recovery/a09 全套：无生产代码与相邻逻辑变化，沿用 A12 记录（recovery 60、JVM all 3/3）。

## 未验与交接

- 031–035、016–021 的设备侧成品/断点验证仍受 B01 设备授权阻塞；无夹具（B02）。无新增缺陷。
- 回退：删除 `PublicationChecks.java` 中 `indexOutage` 调用与方法即可恢复原测试。
- 下一步 A14：先做独立离线的分享/选集/授权解析与成品判定检查；设备首测步骤不变。
