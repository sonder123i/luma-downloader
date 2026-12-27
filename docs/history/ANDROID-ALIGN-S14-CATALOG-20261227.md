# S14 网盘目录与账号核对 · 2026-12-27


> **主对话复跑定稿确认（2026-12-27 08:54）**：该 GPT-6.3 Astra（medium）worker 只新增白名单 4 个文件、未改 `PanShareSessionGuard`。主对话经 `run_serial.py` 串行锁运行 `python -B android/tests/check_pan_catalog.py` 一次通过：`PASS 254 PanCatalogChecks`、`PASS check_pan_catalog`。下方草稿表内凡「开发中/待复跑」离线状态均已由本次复跑取代为**离线通过**；逐网盘实际取得成品、生产接线与真机撤权/冷启隐私检查未做的边界保持原声明。


[验收清单](../plans/android-alignment/S14.md) · 本批仅编写纯 Java 内存模型和离线检查，未接生产，未执行编译或测试。待主对话通过串行锁运行项目虚拟环境下的 `android/tests/check_pan_catalog.py`。下表证据路径为源码定位，尚无运行结果。

[PanShareSessionGuard](../../android/src/app/link/mobile/PanShareSessionGuard.java) 管理提取码、分享会话票据、代次隔离与失败分类。[PanCatalogPlan](../../android/src/app/link/mobile/PanCatalogPlan.java) 仅消费授权有效性和调用方递增的代次，核对目录快照与文件身份。提取码分享无需登录，提交前须有有效私密会话。调用方应在登录、重授权、注销时递增代次，提交时仅使用票据内的选择。路径摘要限核对界面展示。

| 编号与场景 | 前置、样本与操作 | 预期与实际 | 本地状态 | 证据路径 | Windows / 竞品差异 | 阻塞与复测 |
|---|---|---|---|---|---|---|
| S14-1 123 网盘 | www.123pan.com 五类模拟路径 | 直链、公开、提取码、个人文件为候选，跳转不可提交。未实取成品 | 开发中 | android/tests/PanCatalogChecks.java entries | 未取证 | 主对话串行复跑，再核官方接口、授权及各入口成品 |
| S14-1 百度 | pan.baidu.com 同组路径 | 预期区分五类，未实取成品 | 开发中 | android/tests/PanCatalogChecks.java entries | 未取证 | 串行复跑，再逐项实取核验 |
| S14-1 夸克 | pan.quark.cn 同组路径 | 预期区分五类，未实取成品 | 开发中 | android/tests/PanCatalogChecks.java entries | 未取证 | 串行复跑，再逐项实取核验 |
| S14-1 阿里云盘与通用链接 | www.alipan.com 五类、未知主机文件后缀与页面 | 预期仅白名单后缀可作通用直链候选，未实取成品 | 开发中 | android/tests/PanCatalogChecks.java entries | 未取证 | 串行复跑，真实接口未验证，Dropbox 和 SAF 未改未测 |
| S14-2 两层目录选三项 | 资料下课程 A、B 各一份讲义，另选 B 的练习 | 预期按完整路径排序，核对大小及可选 SHA-256。未运行 | 开发中 | android/tests/PanCatalogChecks.java trees | 未取证 | 串行复跑并核对三条路径 |
| S14-2 异常目录 | 同级重名、父节点为文件、缺父、自指、环、非法路径段 | 预期整批拒绝，选择限 1 至 1000 个文件。未运行 | 开发中 | android/tests/PanCatalogChecks.java trees | 未取证 | 串行复跑异常样本 |
| S14-2 重授权与换账号 | 保留文件 ID，依次变更代次、账号、目录、大小与摘要 | 预期旧确认失效，同账号同资源可重建草稿，换账号隔离缓存与回调。未运行 | 开发中 | android/tests/PanCatalogChecks.java sessions | 未取证 | 串行复跑，后续接真实账号生命周期 |
| S14-3 撤权和隐私 | 模拟授权失效、凭据查询字段、非法 URL | 预期拒绝私密提交，摘要隐藏查询值，异常不回显。真机撤权、冷启、日志、通知、历史均未做 | 开发中 | android/tests/PanCatalogChecks.java entries、sessions | 未取证 | 串行复跑后另用授权设备核验全链路 |
