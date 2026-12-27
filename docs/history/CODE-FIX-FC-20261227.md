# 漫画校验与合卷修复 · 2026-12-27

- **R2-03 已修复**。ComicImage 对 JPEG 逐段检查长度，先验 SOF/SOS 分量结构和 long 像素积，再逐扫描检查数据。FF 00 计入数据，RST 不计，拒绝空扫描、纯 ASCII 空白、假结束、尾随字节及超限页。ComicLocalChecks 覆盖上述边界、单字节数据、短帧头和 ImageIO 生成的基线及渐进图。仍是结构校验，未做全量熵解码。纯空白判定是启发式，极短二进制扫描恰好全为该类字节时可能误拒。
- **R2-02 已修复**。ComicMangaDex 按语言保留原话号和标题排序，再对数字卷号所在位置按 BigDecimal 稳定排序。缺失和非数字卷号保留原位置。ComicPlan 和 ComicDownloadJob 已沿用目录序号，无需重复修改。ComicOnlineChecks 逆序选取两卷各两话，逐页比对 CBZ、EPUB 目录和两种回执，并保留原语言及版本测试。
- **R2-05 部分缓解**。ComicImage 从通过 CRC 校验的原数组逐块向 Inflater 提交 IDAT，省去整页聚合缓冲及其复制。保留中断、字典与无进展保护，新增单字节分块、空块和截断回归。为保持接口和写入语义，未改网络读取、临时文件复验和跨任务预算。未做低堆压测，多页并发仍有 OOM 风险。

## 最终离线验证

在仓库根目录逐条执行，均返回 0。未运行 Gradle、设备验证或压测。

```powershell
E:\link\.venv\Scripts\python.exe -B E:\link\.tmp\android-alignment\run_serial_wait.py --label fcjpeglocal --timeout 120 -- E:\link\.venv\Scripts\python.exe -B android/tests/check_comic_local.py
E:\link\.venv\Scripts\python.exe -B E:\link\.tmp\android-alignment\run_serial_wait.py --label fcjpegonline --timeout 120 -- E:\link\.venv\Scripts\python.exe -B android/tests/check_comic_online.py
E:\link\.venv\Scripts\python.exe -B E:\link\.tmp\android-alignment\run_serial_wait.py --label fcjpegplan_contract --timeout 120 -- E:\link\.venv\Scripts\python.exe -B android/tests/check_comic_plan_contract.py
```

```text
PASS ComicLocalChecks 40 checks
PASS ComicReviewChecks 9 checks
check_comic_local: OK
PASS ComicOnlineChecks 109 checks
check_comic_online: PASS
PASS comic-plan-contract v1: cases=77 java_cases=77 tamper_negatives=4 stale_injection=1 output_injections=9 validation_negatives=17 jdk_major=21 seconds=2.78
```
