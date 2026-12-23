# Link 第二批 · Orca 启动指令

先读本文件、docs/ORCA-NEXT.md、docs/Link-Parity-Plan.md 的 C01–C03。第一批已由核心方把媒体卡接入真实页面，请保留当前实现。直接连续执行 O05–O08，完成后写交接，不等待逐项确认。本批只交付可独立运行的 Qt 组件、测试和演示。

## 第一批交接

核心方保留解析结果表、混合队列和历史父子文件树，用缩略图和选中项卡片保持选择、筛选和操作兼容。卡片动作调用既有控制器，缩略图只在当前会话共享。第二批不要替换上述页面或修改 MediaCard。真实数据转换、批量队列、格式选择与回退、成品验证由核心方负责。

## 写入范围

新增 link_downloader/ui/episode_picker.py、同目录 episode_picker_*.py、tests/test_orca_picker_*.py、scripts/orca_picker_demo.py、.tmp/orca-picker/。可更新 docs/ORCA-NEXT.md 和 docs/ORCA-REQUESTS.md。其他文件只读，禁止改原页、登录、引擎、队列、共享样式及依赖。优先使用已有 Qt 组件和样式，避免再次创建同类图像缓存或下载器。

## 接口与任务

- O05 在 episode_picker.py 导出不可变数据类 EpisodeRow，字段依次为 uid: str、number: int、title: str、duration_ms: int | None = None、size_bytes: int | None = None、reason: str = ""。uid 为控制器提供的稳定不透明标识，number 是从 1 开始的原始序号，reason 非空即禁选。另导出 EpisodePicker(QWidget)，构造函数 parent=None。
- O06 实现 set_rows(rows, checked=())、checked_ids() 和 selection_changed = Signal(object)。rows 为当前已加载的完整序列，checked 为 uid 可迭代对象。返回及信号值为按原始顺序的 uid 元组。set_rows 不触发用户信号。清空、重复绑定、禁选、重复标题、列表追加均测。重复 uid 明确报错。选择以 uid 为准，禁止用行号、标题绑定。无需网络分页，后续由核心传入扩充后的完整列表及旧勾选集。
- O07 标题搜索、当前过滤结果全选/反选、全部清空、序号范围输入（例如 1-3,5,8）、已选数、已知大小小计及未知项目数。范围与当前筛选求交，越界、倒序、无效输入整体拒绝，不能悄悄改选。筛选保留隐藏行选择，明确提示隐藏已选数。键盘 Space 切换，浅深主题，纯文本长标题，原因可见。不要为每行创建 QWidget。
- O08 离屏测 1/20/100/500/2000 行，含全禁选、同名、中文、时长缺失、0 字节、切换筛选、跨批次刷新。记录选择信号次数，批量操作至多一次。940×620 与 1200×880 各测浅深色。保存截图和结果，更新交接，列出真实入口待接事项。

## 验收与回退

在项目根目录用 PowerShell 执行。真实账号和网络不参与本批。

~~~powershell
$env:QT_QPA_PLATFORM='offscreen'
.\.venv\Scripts\python.exe -m unittest discover -s tests -p 'test_orca_picker_*.py'
.\.venv\Scripts\python.exe -m scripts.orca_picker_demo
~~~

提交时附通过、失败、跳过、未执行数量及文件清单。回退限本批新增组件、测试、演示和交接改动。不得把离屏样例当成真实站点对标证据。
