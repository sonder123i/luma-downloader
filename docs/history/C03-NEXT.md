# Link C03 联合交接 · 2026-12-12

- 已接入两个单视频入口、列表缩略图、队列和历史的选中项卡片。保留原有树形文件层级和操作控制器。画质尺寸为估算，缺音轨或来源无数据时显示未知。
- SessionMedia 按历史 ID 与任务 ID 分开索引，最多 64 张会话图。未修改数据库或写入签名地址。重启后旧记录显示原有字段和占位，重新解析可取新图。未实现全列表虚拟卡、多分 P 独立取图、缺失文件重绑定。
- 217 项关联测试通过。首次启动开发目录的 pan-engine.exe 出现 WinError 5，复测将 test_queue_regression.PAN_BINARY 指向 release-test 包中 SHA-256 为 a0c33b8c128aa8f5d3e04d6c567ff2c6b43e115176ee991f16dfca160bdc0bc6 的同版文件。未修改原测试断言。
- 测试范围包括 media_binding、queue_regression、orca_media_card/list/states、preview_service、media_presentation、ui_shell、integrated_workflow、history、bilibili_parts、cover_download。并非全仓测试。
- 按 README 的 --verified-base 流程从 build/portable 原包复用引擎，输出 build/c03。ZIP SHA-256 为 f5542a1e9283687044d3eba826df1e1dc325332931aef6151e1940cbd082c8f4。verify_portable.py --expect-pan123 本机 25 项通过，真实 123 账号未测。
- 未测真实公网封面与播放质量，未与竞品做同条件实测。后续按 ORCA-PHASE2.md 分工，核心方负责选集数据和下载映射。
