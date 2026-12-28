# M1 开发树复核与 Windows 存储实测

输入为 2180876 加本地工作树，含前轮未提交修改。复核方式为同一执行者按[验收矩阵](LUMA-MILESTONES.md)重新检查代码和成品，先构造独立反例再回归。未冻结候选包，未取得第二位复核者签字。结论为继续限定测试，暂不放行。

## 差异和复测

| 范围 | 本轮证据 |
|---|---|
| D01、D02 | 复跑选集、刷新、输出确认、媒体一致性、调度、管理器与队列。10 份文件重开补缺属于普通文件回环，不能推算真实站点分集和轨道正确 |
| D03、D06 | 复跑断点、HTTP、DASH、私密链接与重新粘贴。真实账号切换、通知及 Android 系统回收仍缺设备证据 |
| D04 | 竞争者在检查后抢先创建同名文件时，旧实现捕获冲突后误认其为成品。现仅在移动成功且身份相符时记成功，冲突则按策略编号或验证已有文件。同名目录不再算跳过成功。保留普通零字节文件的合法发布 |
| D05 | 模拟 aria2 报完成但只有其他文件，或指定文件只有 3/6 字节，修复前均发布。现在只接受指定的常规文件，核对探测大小、引擎完成长度、总长度与实际大小。原生和 aria2 复用[发布检查](../../link_downloader/downloads/publication.py)，跳过的文件不授予删除权。另复跑长样本、附件与输出链 |
| D07 | 复跑同名替换、写库回退、跨卷模拟及下列真实 NTFS 往返，核对文件内容、目录清单和资源索引 |

项目虚拟环境、Qt 离屏、硬超时 115 秒。两组 Windows 回归 77 + 93 项通过。第一组包括 test_download_file_safety、test_parity127_b6_round3_followup、ReviewFixesIngestTests、test_general_download_core、test_download_dispatch_quality、test_download_checkpoint_quality、test_queue_regression。第二组包括 test_episode_actions、test_episode_refresh、test_output_confirmation_parity、test_parity127_media_consistency、test_general_download_manager、test_download_security_edges、test_queue_repaste、test_organize_quality、test_output_pipeline、test_http_resume、test_dash_resume。追加 aria2 反例后定向 15 项通过，含重复，见[文件回归](../../tests/test_download_file_safety.py)。Android 未改，沿用[选集](LUMA-Q1-DISPATCH.md)、[恢复](LUMA-Q1-RECOVERY.md)、[文件](LUMA-Q1-FILES.md)首轮 JVM 证据。

## 真实存储

使用项目虚拟环境执行 `python -B -m scripts.check_m1_storage -v`，见[可复测脚本](../../scripts/check_m1_storage.py)。需系统临时目录与项目位于不同卷，使用新建空目录，不接触用户下载。最终两项均通过。

- E → C → E 两个 NTFS 卷，3 轮各用 1 MiB 加 0、1、2 字节随机样本。对新建目标临时目录拒绝创建文件，确认系统拒写、移动失败、源完整、目标为空。恢复权限后持有源文件句柄，确认失败不留重复。释放后按同一预览重试，仅一份目标，撤销后原字节及索引位置恢复。未证明两个不同物理磁盘。
- 本地 E01 锁定摘要的 aria2c 1.37.0，回环服务，3 轮共 9 次。新下载对照 SHA-256，已有相同内容只跳过，换为不同内容则拒绝并保留原件。检查输出目录无多余文件。直接走引擎，未启用产品默认开关。
- 后续见[限容卷、异常中断和真机补验](LUMA-M1-STORAGE.md)。首轮未验真实满盘、物理掉电、移动中突然掉盘、长时间抢占及大文件成本。当前无专用可写满测试卷，不能填满在用卷。下次在可丢弃限容卷上验证剩余空间不足与写入中耗尽，扩容重试后逐字节核对并确认仅一份成品。掉电用隔离虚拟机复核发布前后及写库前后。真实包、站点和双厂商 Android 真机仍待 M2。
