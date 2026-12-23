# 工作区整理记录 · 2026-12-20

## 文件去向

- 迁移 15 份文档，保留同名的两份 Orca 记录。原始文档与 .gitignore 备份位于 .tmp/workspace-before-1219，hashes.csv 可校验备份。恢复前先比较后续改动。
- 同目录 moves.csv 记录文档路径，archive.csv 记录 32 个源码 ZIP 和 33 份构建日志的原路径、目标与哈希。verification.csv 记录移到 archives/verification 的 9 个验证目录。需要恢复时按清单从 To 移回 From，先检查目标是否已存在。
- clean.csv 记录 141 个 Python 字节码文件和 56 个空临时目录，清理文件逻辑大小合计 3,554,642 字节。归档移动不计入释放空间。224 个临时目录无法检查，已跳过。
- build 约 17.2 GiB，含测试包、快捷方式、Android 验收截图与签名文件。保留原路径。网盘验收、工具链和虚拟环境原位保留。没有 Git 元数据，未初始化仓库。
- scripts 和 tests 保持原有入口，避免影响模块导入和测试发现。没有修改业务代码。启动依赖检查及 history、mega 两组共 53 项离线测试通过。未验证干净 Windows 环境和安装包。

## 维护

在项目根目录用 PowerShell 运行以下命令。审计统计可访问的文件逻辑大小，检查根目录及根层与 docs 里的 Markdown 本地链接，不检查锚点。跳过的目录不计入容量。

~~~powershell
./scripts/workspace_audit.ps1
./scripts/workspace_clean.ps1
./scripts/workspace_archive.ps1
~~~

后两项默认预览。关闭相关测试和构建进程、检查清单后，可给对应命令追加 -Apply。清理范围为源码、测试和脚本的缓存字节码，以及 .tmp 下超过一小时、名称为八位小写字母数字或下划线的空目录。归档仅移动根层及 archives 下的 Link-*.zip 和 build 顶层日志，遇到重名停止。日志与源码快照仅本地保存。
