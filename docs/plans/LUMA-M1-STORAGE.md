# M1 补验 · 限容卷、异常中断和 Android 设备

输入沿用 [M1 复核](LUMA-M1-REVIEW.md) 加本地修改。开发树定向结果，未冻结、未发包、未放行。全程合成数据，不操作用户下载、账号或已安装应用。

## 文件系统及传输故障

项目 WSL2 环境使用 Linux Python 和同一份源码，独立挂载命名空间，外层 105 秒超时。每项三轮，使用 [限容与镜像脚本](../../scripts/check_m1_volume.py)。仅在新建临时卷上运行，未格式化在用卷。复测命令为

```sh
timeout 105 unshare -m --propagation private python3 -B -u -m scripts.check_m1_volume short full crash short full crash short full crash
```

| 工况 | 修复前证据 | 修复及最终结果 |
|---|---|---|
| 1 MiB tmpfs 只剩一页，写入大于一页的 JSON | 短写被当成成功，原快照被截断 JSON 替换 | 循环写完、同步后才原子替换，失败清理临时文件。原记录逐字节不变 |
| 16 MiB tmpfs 启动前剩余 0 字节 | 空归属标记阻止相同任务重试 | 先写临时标记、同步后无覆盖发布。未遗留空标记，已有他人标记不被覆盖。预检不足时未发请求 |
| 传输约 3 MiB 后占用 10 MiB，最终剩余 0 字节 | 写入失败后保存断点再次抛错，掩盖满盘。快速传输的首个有效断点又被初始空记录限流，重试报不兼容 | 正确返回 disk_full，首个 2 MiB 断点不被抑制，释放占位后续传成功 |
| 32 MiB ext4 镜像未卸载时复制底层镜像 | 重新挂载副本后暂存归属检查失败 | 归属标记同步，先同步数据再提交偏移，POSIX 同步目录。挂载前检查 needs_recovery，日志回放后从 2 MiB 发起 Range，未放宽归属验证 |

后两项均从回环服务下载 8 MiB，对照服务端 SHA-256、同名原件字节和目录清单。只新增一个自动编号成品。测试使用独立 tmpfs 真实 ENOSPC 和 ext4 未正常卸载副本，未切断宿主机电源。仅覆盖顺序传输中的一个中断点，未证明 NTFS 满盘、物理缓存掉电、发布和写库之间掉电或移动时掉盘的可靠性。

## Android 真机

realme Android 12，API 31，已授权 USB ADB。使用项目虚拟环境运行 `python -B -m scripts.check_m1_device E:/AndroidSdk`，115 秒硬超时，JDK 21 串行编译，512 MiB 堆。[设备脚本](../../scripts/check_m1_device.py)将当前传输源码与[测试入口](../../android/tests/M1Device.java)编译为 DEX，在一次性 shell 目录运行 ART，ADB reverse 连接本机合成服务。无 APK 安装或替换。

- 首轮三次在约 3.57 MiB 强制结束测试进程，新进程从 2 MiB 续传。
- 加测三次在相同中断后将本次临时文件改为只读。返回 failed / checkpoint_failed，临时文件及断点摘要均不变。恢复写权限后新进程从 2 MiB 续传，8 MiB 最终 SHA-256 全部匹配。Android 生产代码本轮未改。
- 旧 rcverify 包摘要与历史记录一致，非调试包。设备测试使用 shell 身份，未验证应用 UID、MediaStore 发布、系统权限弹窗、锁屏、前台服务或系统回收，不能算整包通过。后续见[应用级首台真机验收](LUMA-M1-ANDROID-DEVICE.md)。仍需第二厂商设备及真实站点。

## Windows 回归

项目虚拟环境、Qt 离屏、回环及本地样本，115 秒外层限制，最终 120 项通过。包括 [断点及短写回归](../../tests/test_download_checkpoint_quality.py)、test_download_file_safety、test_general_download_core、test_general_download_manager、test_download_dispatch_quality、test_fault_injection 的 Storage 和 Ownership、test_queue_regression、test_review_queue_c1、test_review_queue_c2。未做大文件吞吐对比，增加数据同步后的时延留待性能验收。
