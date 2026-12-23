# 工作区约定

开工先读 [当前状态](docs/NEXT.md) 和 [开发规则](docs/DEVELOPMENT-RULES.md)，按任务查阅[文档索引](docs/README.md)。历史记录中的命令和版本仅供追溯。

- 保持根目录简洁。功能规格放 docs/specs，计划放 docs/plans，完成的阶段记录移至 docs/history，同时修正引用。
- 临时输出放 .tmp，构建放 build。保留已有启动路径和快捷方式。正式交付时将已验收产物复制到 dist。仅在里程碑归档源码。
- 保留本地工具、虚拟环境、验收数据和用户配置。不要把凭据、私密链接或个人数据写入日志和交接文件。
- 改动后用项目虚拟环境运行相关离线测试，执行 scripts/workspace_audit.ps1。维护脚本先预览，核对范围后再执行。不要批量清空 build 或 .tmp。
- 在 docs/NEXT.md 保留当前交接要点，控制在 15 行内。记录未验证范围。
