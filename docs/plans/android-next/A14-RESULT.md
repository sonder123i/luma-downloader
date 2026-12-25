# A14 结果 · 分享、选集、网盘授权与成品离线核验

2026-12-24 · 仅离线/JVM 与本地既有样片核验；未改产品源码，未触碰设备或真实账号。

## 范围与基线

- 起点 `HEAD` `7349831`；复用 A12 parser/recovery 证据，不重复开发解析器。写集：无仓库源码/测试改动；仅 `.tmp/android-next/A14/run_media_checks.py` 临时运行器（忽略目录）。
- 因无 B01 设备授权与 B02 夹具，设备侧分享、SAF 撤销、真实站点与当前端 JoinTracks 均未执行。

## 实际验证

- `run_jvm.py --suite parser` exit 0（0.90s）：10 行夹具/6 个路由用例；`check_share_routing_contract.py` exit 0：15 cases / 30 java cases / 3 负例 / 7 校验反例。覆盖重复输入、无效输入、特殊标点与路由分类（合成向量）。
- MediaChecks（缓存 org.json + SDK android.jar 编译，JVM 运行，未传 JoinTracks 路径）exit 0：`PASS 39 media and share checks`；覆盖 BV/av 一致性与分集索引、缺集/重复页拒绝、画质选择与回退、H.264/AAC 轨道筛选、Dropbox/123 直链信任域与分享类型（合成响应）。
- PanChecks exit 0：`PASS 20 simulated Pan123 checks`；覆盖模拟 401/403 授权失效、HTTP 降级/重定向/429 拒绝、令牌不回显。
- 历史合成样片（`.tmp/a01/flower.mp4` + `.tmp/a03/audio.m4a` 与既有输出）用 `check_mux.py --ffmpeg .tools/bin/ffmpeg.exe`：`checked.mp4` 视频/音频 streamhash 一致 exit 0；旧截断 `joined.mp4` 失败 exit 1（证明截断反例可检出）。该对比为桌面 FFmpeg，非当前 APK 设备 `JoinTracks` 证据；5s 短样片，036/037 长样片仍缺。
- RecoveryChecks 60 项（A12/A18 沿用）含 B 站 `plan.locate` 按 cid 在重排列表定位、原分集/画质/组合不匹配拒绝及 DOCUMENT 恢复需重新授权提示；真实 SAF 撤销与真实 B 站重排/过期响应未验。

## 未验与交接

- 未验编号：A11-009/010/011/012 设备入口与热分享；036/037 当前端长样片/截断合并；038 SAF 撤销设备场景；013/014 仍为 FUTURE。真实 B 站、123 账号/文件、真实播放未验。
- 无新增生产缺陷；无回退项。下一步 A15：按交互路径处理可静态证实的取消/状态误导问题并隔离构建。
