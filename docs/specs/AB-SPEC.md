# 混合输入和历史存储接口及验收

对应 [ROADMAP.md](../../ROADMAP.md) 下一轮任务 A、B。来源值统一为 `video`、`baidu`、`quark`。A 负责从粘贴文本提取可路由条目，B 负责历史持久化，集成负责调用现有解析器、队列和界面。A、B 可独立开发，B 通过公开接口接收来源字符串和普通数据。

## A · 混合输入

```python
Source = Literal["video", "baidu", "quark"]
IssueCode = Literal[
    "no_url", "invalid_url", "unsupported_scheme", "conflicting_password"
]

@dataclass(frozen=True)
class LinkCandidate:
    line: int
    source: Source
    url: str
    password: str | None = field(default=None, repr=False)

@dataclass(frozen=True)
class InputIssue:
    line: int
    code: IssueCode
    message: str

def parse_links(text: str) -> tuple[LinkCandidate | InputIssue, ...]: ...
```

- `line` 从 1 开始。按原文位置返回条目和问题，支持单条、多行和一行多条。忽略空白行，空输入返回空元组。带链接的分享文案可含说明和中文标点。一个非空行没有链接也没有被用作提取码行时，返回 `no_url`。发现坏链接或不支持的协议时，为对应条目返回问题，处理继续。
- 接受含有效主机的 HTTP(S) 链接，去除配对外层引号或括号及句末中文分隔符，保留链接内部编码。含用户名或密码的 URL 返回 `invalid_url`。按解析后的完整主机匹配 `pan.baidu.com` 和 `pan.quark.cn`，其他合法 HTTP(S) 交给视频解析器判断站点支持情况。规则可沿用已有引擎识别的明确网盘别名，每个新增别名须有夹具。
- 网盘提取码候选来自 URL 的 `pwd` 参数、同一行当前网盘链接之后且下一链接之前的 `提取码` 或 `访问码` 标记，或紧接的一整行提取码标记。独立提取码行只关联上一物理行中唯一的一条 URL，且它须为网盘来源。支持有无冒号及中英文冒号。提取码保留大小写，交由网盘引擎验证。网盘候选的 `url` 去掉 `pwd` 参数，其余查询参数及片段保留。
- 批内以 `(source, url)` 去重。比较时只忽略协议和主机的大小写以及默认端口。保留首次位置，一份有提取码、一份缺码时用有值的一份。对同一候选收到多个不同的非空提取码时，在首次位置返回一条 `conflicting_password`，并提示用户确认。问题文案包含行号所需上下文时使用安全摘要，避免回显提取码和完整粘贴内容。
- `parse_links` 只处理文本。集成对视频走现有视频解析，对每条网盘候选走现有 `detect` → `openShare`。`detect` 接收该条的 `url`，`openShare` 接收引擎返回的分享对象和该条 `password`。集成按条显示引擎错误。当前网盘页面持有一个分享会话，应串行衔接，或等用户完成当前网盘选项再进入下一条。

### A 的离线验收

混合夹具使用以下文本，断言结果为 3 条候选和 1 条问题，顺序为视频、百度、无效行、夸克。夸克候选归第 5 行，提取码来自第 6 行。夹具仅用于文本处理，验证时不访问这些地址。

```text
https://www.bilibili.com/video/BV1Fixture/?p=2
百度网盘：https://pan.baidu.com/s/1Fixture?pwd=Ab12，提取码：Ab12
https://pan.baidu.com/s/1Fixture
这一行没有链接
夸克网盘：https://pan.quark.cn/s/fixture
提取码: Qk34
```

| 编号 | 输入与断言 |
| --- | --- |
| A1 | 单个视频链接保留 `?p=2`。空输入和纯空白成功返回空元组。 |
| A2 | 上述混合夹具中百度保留首次位置，`url` 无 `pwd`，两条网盘各得到自己的提取码。第 4 行返回 `no_url`。 |
| A3 | 同行粘贴两个网盘 URL，各自后的提取码分别归属。改为只在下一行给一个提取码时，两条 URL 均保持缺码，该行返回 `no_url`。 |
| A4 | 同一百度链接先缺码、后带码时合并为一条，继承后者提取码。再给不同的非空码时，该链接变成单条 `conflicting_password`，夹具中的夸克仍可路由。 |
| A5 | 同行混入 `https://`、`file:///C:/test` 和正常视频链接时，分别得到 `invalid_url`、`unsupported_scheme` 和有效候选。外观相似的 `pan.baidu.com.example.test` 保持视频路由。两个不同 `p` 参数的 B 站地址保持两条。 |

## B · 历史存储

```python
class HistoryStore:
    def __init__(self, db_path: Path): ...
    def close(self) -> None: ...
    def record_parsed(
        self, *, source: Source, reopen_url: str | None, title: str = ""
    ) -> str: ...  # 返回 history_id
    def bind_task(self, *, history_id: str, task_id: str) -> None: ...
    def record_completed(
        self, *, source: Source, task_id: str, file_path: Path,
        completed_at: datetime | None = None,
    ) -> Literal["recorded", "duplicate", "unbound", "conflict"]: ...
    def search(
        self, query: str = "", *, source: Source | None = None
    ) -> tuple[HistoryEntry, ...]: ...

def file_status(path: Path) -> Literal["present", "missing", "unavailable"]: ...
```

`HistoryEntry` 返回 `history_id`、`source`、`reopen_url`、`title`、`last_parsed_at` 和 `files`。每个文件返回 `task_id`、`path` 和 `completed_at`。时间统一为 UTC，完成事件缺少可信时间时记第一次观察时间。下载文件按完成时间倒序，同一时间使用稳定的任务键排序。

- **解析记录。** 解析器实际成功后由集成调用 `record_parsed`。使用 `(source, reopen_url)` 去重，返回稳定的 `history_id`，更新最近解析时间和最新非空标题。集成传入来自 A 的可重新解析地址，使用与 A 相同的协议、主机和默认端口比较规则。网盘提取码不落历史库，重开需要时重新输入。普通页面地址保留影响重开的查询参数，含凭据、短期签名或来自引擎的下载直链不进入历史。遇到没有可保存地址的成功结果时传 `None`，每次解析创建独立记录，历史仍可定位其完成文件。
- **任务关联。** 任务被队列接受后，用实际任务 ID 调用 `bind_task`，在本地事务里保存 `(source, task_id) → history_id`。同一关联重复写入成功。关联被指向不同记录时报告冲突并保留原关联。集成应从视频入队响应、网盘 `addShareTasks` 的 `added` 列表逐个关联任务，包括网盘文件夹展开后的实际文件任务。完成事件早于入队回调时，先保留完成事件或在关联后补查任务快照。
- **下载完成。** 只有队列或引擎返回 `status == "completed"` 且携带最终 `filePath` 时调用 `record_completed`，路径必须为绝对文件路径。取消、失败、暂停、进度事件和只有 `saveDir` 的快照没有完成记录。同一来源、同一任务重复上报同一路径返回 `duplicate`，保留第一次完成时间。上报不同路径返回 `conflict` 并保留已提交记录。没有关联返回 `unbound`，可在绑定后重试。一次分享的不同任务分别保留文件。启动时由集成从视频任务和网盘 `listTasks` 补登已经关联的完成任务，两边的现有队列仍各自提供状态。历史启用前的任务继续在原队列恢复。
- **历史查询与定位。** `search` 支持先按来源过滤，再对标题、已保存链接和已下载文件路径做去首尾空白的 Unicode 大小写不敏感子串搜索。空查询返回符合来源条件的全部记录。按最近一次成功解析或首次记入完成文件的时间倒序，时间相同按 `history_id` 排序。查询直接读库，文件状态在显示或定位时用 `file_status` 重新检查。原路径已移动、删除或中间目录消失时返回 `missing`。无权限等访问错误或原位置被目录占用时返回 `unavailable`。界面给出对应提示，保留文件记录及原路径。
- **落盘。** 用 Python 标准库 `sqlite3`，默认库路径由集成传入，为当前应用数据根目录下的 `history.sqlite3`。每次写接口使用单一事务，公开写方法成功返回即已提交。数据库损坏或版本高于客户端时报告存储错误并保留原库。写事务失败时回滚，保留上次成功提交的记录。历史写入失败由集成提示，既有下载状态由其各自队列管理。离线测试在临时目录运行，读取校验使用新实例，重启场景另用新进程复读。

### B 的离线验收

| 编号 | 操作 | 预期 |
| --- | --- | --- |
| B1 | 同一百度地址成功解析两次，第二次提供新标题，再用空标题更新。加入一个带查询参数的公开视频地址和一条夸克记录。关闭后重新打开库。 | 百度只有一条且 ID 相同，保留最新非空标题。来源过滤、标题大小写搜索以及按链接子串查询均符合约定。 |
| B2 | 给同一分享绑定两个文件任务。分别完成，再重放其中一个完成事件，随后上报同一任务的不同路径。 | 两个文件路径都保留，可按文件名查回。重复事件不增加文件、不改时间。冲突保留原路径。 |
| B3 | 分别验证完成事件先到后绑定，以及绑定提交后退出、用新进程和完成快照补登两次。 | 前者首次返回 `unbound`，绑定后可成功补写。后者已保存关联可读且只新增一次。同步夹具验证取消、失败、暂停和仅有 `saveDir` 的任务均未调用完成接口。 |
| B4 | 将临时目录内的真实文件登记完成，重开库后先检查文件，再移动或删除它并重新查询。 | 第一遍 `present`，之后 `missing`，原路径及解析记录仍在。另用受控权限错误或同名目录验证 `unavailable`。 |
| B5 | 先提交一组记录，再注入事务写失败并尝试新增，随后由新进程读取原库。 | 调用报告写失败，已提交记录仍可查询，失败写入无半条记录。清除故障后重试成功。 |
| B6 | 将 A 的百度、夸克候选送入集成夹具，成功后记录历史并用新进程查回。再登记一条 `reopen_url=None` 的下载。 | 普通分享的重开地址可重新路由，库中和可见字段均无提取码。需提取码时重新输入。无安全重开地址的记录用途为文件定位。 |

## 联调验收

把 A 的混合文本送入统一入口，用受控视频解析器和网盘引擎夹具完成选项选择和入队。验证 3 个来源都被调用、无效项提示可读，单条解析失败后仍可处理后续项。为至少一个成功的网盘分享生成两个任务，完成后重启。队列恢复原有状态，历史从库中读回，能从任一已完成文件定位原路径，也能重新解析保存的普通地址。历史可以在队列仍保留原状态时单独报告存储失败。真实扫码、下载和干净 Windows 验收沿用路线图的后续步骤。
