# 双端草稿核验

未发布、未推送远端分支、未创建公开标签。main 保持 a5734282994c3003d1f2b65b0a70f4fde5449033。GitHub 自动生成的仓库归档不能代替附件。build/release-sync-020 内的两份 verified.json 为首次源码同步回执，原打包目录的回执仅记录初次上传。

## Git 来源

每个提交均从已核验的对应源码 ZIP 单独导入，无父提交，文件内容逐项匹配。Git 归档通过空仓库验证。下载对应 bundle 后使用 git clone -b 分支名 归档文件 目标目录，核对 git rev-parse HEAD。禁止将私钥放入仓库或归档。

- rc/windows-0.2.0  5ec7ddf3fc9d40bd108b439575438da28d1f40c1  367 files
- rc/android-0.1.0-beta.1-lite  4fd4410845919bf9a64381397bded9eff9a2f77d  364 files
- rc/android-0.1.0-beta.1-full  887b049658ab625782ed612ea9fd4e701d960bb7  376 files

## 公开前需处理

- Windows 更新清单由既有密钥签名，绑定当前安装器和 Windows 快照，0.1.0、0.2.0 随包验证器均已验签验包。安装器自身未签 Authenticode。若变更安装器必须重新签清单并更新摘要。客户端默认使用 latest/download/stable.json，预发布不进入默认更新。未来公开时需确保稳定版 Latest 指向 Windows，且安装器 URL 可下载。不要让安卓版本占用 Latest。
- 两个草稿目标均为 main，正式标签尚未创建。正式发版前决定对应提交的可见性与标签目标，不要触发已有的 v* 自动发布流程。草稿的对外文案仍需切换。
- 安卓完整包和精简包均含内部许可声明。须按实际源码公开供应安排处理门禁，更新许可和正式包、草稿附件与核验清单。运行库已从源码重建，旧声明里上游修订阻塞已过时。


## Android 最终签名包

本节替代前文的安卓内部候选状态。完整版与精简版共用本地分支 rc/android-0.1.0-beta.1-final，提交 d7bca2e889a04eb2c45404ac5e5fbaa6195c6a61。以 build/android-0.1.0-beta.1/final-r3 的 draft-verified.json 和 upload 目录为准。正式许可已随包签名。源码 ZIP、Git 归档、引擎与原生输入、签名包、清单均在同一草稿并通过 GitHub 摘要核验。下载内核未修改。安卓源码公开供应仍需与发布同步，私有草稿不等于已经公开。发布前核对标签目标与 Latest 设置，避免覆盖 Windows 的默认更新入口。


## 单 APK 交付

以 build/android-0.1.0-beta.1/single-r4/upload 和同级 draft-verified.json 为准。六包记录仅供历史回退。Android 只分发改名后的完整通用包，签名及 SHA-256 不变。编译输入保持冻结，文档版源码增加依赖锁、编译指南和补充许可。Windows 保持原签名清单与构建提交，双端整理版另存于 build/open-source-020。Windows failure_help.py 工作区更新未混入该快照。两端 Git 快照仅供本地准备，勿批量推送分支。公开前需确认目标提交、源码供应及 Latest 归属。
