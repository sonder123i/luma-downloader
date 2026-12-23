# MEGA 客户端接口与验收规格

对应 [ROADMAP.md](../../ROADMAP.md) 第 2 阶段“网盘覆盖”中的 MEGA 接入，接续 `.tmp/drive-provider-research.md` 第 4、5、6.3 节。本文件只定规格：不实施、不改测试、不动 `engines.lock.json`、`pyproject.toml`、`uv.lock` 或任何现有代码。所有示例只用合成 handle 与合成密钥。本轮为复审后修订（rev2），改动集中在第 0、2、3、4、5、6、7、8、9、10、11、13 节，逐项对应复审意见。

## 0. 结论摘要（复审收口后的决定）

1. **来源值固定为 `mega`，界面名固定为 `Mega`**，与锁定 `pan-engine` 1.1.0 的 `providerName` 一致；界面队列键是 `("pan", taskId)`，历史关联键是 `("mega", taskId)`。
2. **已知 MEGA 主机的未支持变体一律拒绝**：`mega.nz`、`mega.co.nz`、`mega.io` 只接受精确主机、默认端口和 `http/https`；非默认或畸形端口、尾点、`www` 及其它真实主机子域、含 userinfo 的 URL 都返回**无回显的 `invalid_url`**，绝不进入视频解析器或网盘引擎，也不允许密钥原文出现在任何提示里。第三方相似域（如 `mega.nz.example.test`）不是 MEGA 主机，保持现有视频路由，单独验收。
3. **客户端先归一化，再把地址交给 `detect`**：候选地址永远是无 `#`、无查询、`https`、主机 `mega.nz` 的 **locator**；密钥单独放在 `password`。这样既不把密钥送进 `detect` 文本，也不受引擎 `detect` 的已知缺陷影响（`url` 保留密钥、邻近提取码串进 `pwd`、多余路径静默截断）。
4. **子节点 handle 的来源唯一或合并**：现代链接的 `#<key>/(folder|file)/<8>` 与路径 `/(folder|file)/<8>` 是同一信息的两种写法；同时出现且 kind 与 handle 相同则合并，任一不同按 `invalid_url` 拒绝。locator 带子节点、不带密钥，引擎无密钥 `detect` 仍返回 `extra.sub`（本轮探针确认）。根与子节点是两个 locator。
5. **旧式链接归一化为现代 locator**：`#!<8>!<key>` → `/file/<handle>`，`#F!<8>!<key>` → `/folder/<handle>`；整段 `#` 与密钥丢弃。旧式第四段子节点不支持，返回 `invalid_url` 并提示打开根目录后自行进入。
6. **密钥来源只有 fragment 与明确标记**：同一候选的 fragment 与同行/下一行标记密钥不同即拒绝（`conflicting_password`）；一行有多个链接时该行标记不归属任何一条，下一行标记只归属“上一行恰好一条 MEGA 候选”的情形；`?pwd=` 与 4–8 位提取码永远不是密钥。
7. **detect 后必须唯一匹配**：两个入口都核对 `provider`、完整无密钥 `url==locator`、`id`、`extra.kind`、`extra.sub`，并要求 `pwd` 与 `extra.key` 都为空，才把 `link` 原样交给 `openShare`；任何坏来源、错种类、意外 key 都失败关闭并给固定文案。
8. **匿名能力**：账号列表是顶层数组，MEGA 项 `canLogin=false`；账号行“无需登录”，二维码按钮隐藏；`download()`、`add_tasks()` 跳过 `loggedIn` 与 `refreshAccount`，直接 `addShareTasks`；“暂不支持登录：Mega”映射为“不需要登录”，不得落到“请先扫码登录”。
9. **密钥交接分两条路**：统一入口把**当前候选的内存密钥**经 `pan_requested` 交给网盘页（无需重填）；从历史重开只带 locator 和空密钥，必须重新输入；切换分享不得复用上一分享的密钥。空目录 `entries=[]` 且有 `sessionId` 是成功；缺密钥 `entries=[]` 且 `sessionId=""` 不是成功。
10. **状态文案按 provider 与上下文作用域**：只有 `provider=="mega"` 才走 MEGA 文案；509 只有“队列 failed 且 `retryAt` 指向未来”才承诺自动重试，否则只说稍后重试；MAC 失败会重置分段并从头下载，但引擎忽略 `os.Remove` 错误，页面不承诺“已删除临时文件”；未知错误用固定 fallback，绝不回显密钥、原文或 CDN 地址。

## 1. 依据与证据分级

| 标记 | 含义 | 本文件中的用途 |
| --- | --- | --- |
| [S] | 固定源码 `pan/`（提交 `fb5fca2980622fa8afbbbd8cd6a38bf08c76b6fa`）明确实现，可读未跑 | 密钥长度、MAC 算法、错误码、`tasks.json` 字段、IPC 返回形状 |
| [B] | 随包 `pan-engine.exe` 1.1.0 在隔离目录实测（无账号、无网络或仅公开样例） | `detect` 形状、`openShare` 的 needPassword 分支（本轮新跑）、`retryFailed`/`closeShare`/`accounts` 形状、真实文件夹列举、509 失败视图 |
| [A] | 本规格新增的客户端约定，需由后续实现与测试落实 | 归一化后送 `detect`、唯一匹配、locator 含子节点、密钥交接、历史只收规范 locator |
| [U] | 被账号、配额、网络或引擎边界阻塞，待正式验收 | 真实字节、MAC 通过、暂停恢复、旧式真实密钥、配额恢复 |

固定基准：`.tools/bin/pan-engine.exe`（版本 1.1.0，SHA-256 `a0c33b8c…0bc6b`）。本轮探针用临时 `-data`/`-download` 目录，只发送 `detect`、`openShare`（仅空/短/按 kind 长度错误，均在本地拒绝）、`retryFailed`、`closeShare`、`accounts`、`shutdown`；不访问网络、不读写 `AppData`、不涉及真实 handle 或密钥。

## 2. 术语与数据对象

| 名称 | 定义 |
| --- | --- |
| handle | 8 位 `[A-Za-z0-9_-]` 分享标识，大小写敏感；文件、文件夹、子节点都用它 |
| key | `#` 后的解密密钥，规范 base64url；文件 32 字节（43 字符），文件夹 16 字节（22 字符） |
| locator | 客户端生成的规范重开地址：`https://mega.nz/(file 或 folder)/<handle>`，可带 `/(folder 或 file)/<sub>`；永不含 `#`、查询、userinfo、端口或密钥 |
| sub | 现代文件夹链接里的子节点 handle，只以路径段形式存在于 locator |
| sessionId | 引擎 `openShare` 返回的会话标识，仅存在于引擎进程内存；进程退出即失效 |
| 内存密钥 | 统一入口当前候选携带、经 `pan_requested` 交给网盘页的密钥；只存在内存与掩码输入框 |
| 权威密钥 | 用户手输的密钥，优先级最高；候选/内存密钥仅在手输为空时使用 |

合成常量（全文统一，测试用同一表达式生成，避免手写随机串）：

```text
H_FILE     = AAAAAAA1      # 文件 handle
H_FOLDER   = IjKlMnOp      # 文件夹根 handle
H_SUB      = BBBBBBB1      # 子节点 handle
H_SUBFILE  = Sub12345      # 子目录里的文件 handle（路径形式示例）
H_FILE2    = CCCCCCC1      # 第二个文件 handle
K_FILE     = base64url(bytes(range(0, 32)))    # 43 字符，无 `=`
K_FILE2    = base64url(bytes(range(32, 64)))
K_FOLDER   = base64url(bytes(range(0, 16)))    # 22 字符，无 `=`
K_FOLDER2  = base64url(bytes(range(16, 32)))
K_SHORT    = 5 个 base64url 字符
```

以上全部为合成值；验收不得替换为真实分享。密钥长度 43/22，字符集 `A-Za-z0-9_-`，尾部无填充。

## 3. 链接识别与归一化

### 3.1 严格主机、端口与 scheme

| 输入 | 结果 |
| --- | --- |
| `mega.nz`、`mega.co.nz`、`mega.io`（任意大小写）+ `http/https` + 默认端口（80/443） | MEGA 候选；locator 固定 `https` + `mega.nz`，无端口 |
| 同一主机带非默认端口（如 `:8443`）或畸形端口（`:abc`、`:0`） | `invalid_url`，文案不含地址与密钥 |
| 主机带尾点（`mega.nz.`） | `invalid_url` |
| `www.mega.nz` 及其它真实主机子域（如 `drive.mega.nz`） | `invalid_url`（未获支持），不允许进入视频解析器 |
| URL 含 userinfo（`user:pw@mega.nz`） | `invalid_url` |
| `mega.nz.example.test`、`megan.z` 等第三方相似域 | **不是 MEGA**，保持现有视频路由；单独验收，且不得把它送网盘引擎 |
| 其它合法 HTTP(S) 主机 | 维持现有视频路由 |

理由 [A]：`detect` 的 `megaRe` 只接受精确 `mega.(nz|co.nz|io)`，遇到端口、尾点、子域时分别落入 `unknown`/`direct`；客户端必须在送引擎前判定，否则会把“另一个站点/另一个入口”当分享打开，或让密钥原文随 URL 进入视频解析器日志。

### 3.2 语法、归一化与尾部处理

路径必须完整匹配（大小写敏感）：

```text
/file/<8>
/folder/<8>
/folder/<8>/(folder|file)/<8>
```

fragment 只允许：

```text
#<key>
#<key>/(folder|file)/<8>
#!<8>!<key>            # 旧式文件
#F!<8>!<key>           # 旧式文件夹
```

规则：

- `<8>` 为 `[A-Za-z0-9_-]{8}`；`<key>` 为 22–43 位 base64url，允许尾部 0–2 个 `=`，解析时剥离。
- 链接末尾允许一个 `/`（去掉）；CRLF 的 `\r` 在按行切分时去掉；句末 `.`、`,`、`)`、中文标点按现有输入规则剥离；locator 内不得出现空格。
- scheme 归一为 `https`；host 归一为小写 `mega.nz`；默认端口去掉，非默认端口已在 3.1 拒绝。
- 查询参数一律丢弃，且**不得**把 `?pwd=`、`?password=`、`?passcode=` 当作密钥来源。
- 子节点有两个来源：fragment 中密钥后的 `/(folder|file)/<8>`，路径中根 handle 后的 `/(folder|file)/<8>`。两者都存在时，kind 与 handle 完全相同则合并；任一不同则整条 `invalid_url`（歧义不猜）；只有一个时取该值。
- 旧式链接若同时带路径子节点（如 `#F!…!<key>/folder/<8>`）不接受，按 3.3 拒绝。

### 3.3 拒绝规则（`invalid_url`，文案只带行号，不回显地址或密钥）

| 输入 | 原因 |
| --- | --- |
| `/file/<7 位>`、`/folder/<9 位>` | handle 长度不对；引擎会取前缀当 handle，可能打开另一个分享 |
| `/file/<8>/extra`、`/folder/<8>/folder/<8>/extra/file/<8>` | 多余层级；引擎会静默截断 |
| `/folder/<8>/folder/<7 位>` | 子 handle 不合法 |
| `#` 后不是 22–43 位 base64url（含 `#dummy`、`#中文`；空 `#` 除外，视为无密钥） | 不是有效密钥形状 |
| 旧式 `#F!<8>!<key>!<8>` 或旧式带路径子节点 | 旧式子节点语义无法安全表达；提示“请打开根目录后选择子目录” |
| `#!`/`#F!` 的 handle 不是 8 位 | 无法构成安全 locator |
| 3.1 中列出的端口/尾点/子域/userinfo 变体 | 未获支持的已知主机形态 |
| fragment 子节点与路径子节点不同 | 同一候选出现两个不同子节点，歧义 |

### 3.4 归一化函数（唯一实现）

新增于 `link_downloader/link_input.py`，供输入解析、网盘页、历史桥共同调用，禁止各自复制：

```python
MEGA_HOSTS = frozenset({"mega.nz", "mega.co.nz", "mega.io"})

def mega_locator(host: str, kind: str, handle: str,
                 sub_kind: str | None = None, sub: str | None = None) -> str | None:
    """返回规范 locator；handle/sub 不合法时返回 None。

    scheme 固定 https，host 固定 mega.nz，不带端口、查询、fragment；
    handle 与 sub 保留大小写。
    """
```

`None` 表示调用方必须按 `invalid_url` 处理，不得退化成“截断后的地址”。fragment 子节点与路径子节点的合并/冲突在调用本函数前完成。

### 3.5 已实测的引擎形状（[B]，本轮新跑）

| 输入 | 观测结果 | 对客户端的后果 |
| --- | --- | --- |
| 无密钥 `/file/AAAAAAA1` | `id=AAAAAAA1`、`url` 无 `#`、`pwd=""`、`extra.key=""`、`kind=file` | 无密钥 locator 可被 `detect` 原样识别 |
| 无密钥 `/folder/IjKlMnOp` | `id=IjKlMnOp`、`pwd=""`、`extra.key=""`、`kind=folder` | 同上 |
| 无密钥 `/folder/IjKlMnOp/file/Sub12345` | `pwd=""`、`extra.key=""`、`kind=folder`、`extra.sub=Sub12345`、`url` 含 sub | 子节点只靠 locator 路径即可传递 |
| 带 43 字符密钥的现代文件 | `url` 仍含 `#<key>`，`extra.key` 43 字符 | 引擎返回的 `url` 不可入历史；必须用客户端 locator |
| 带 22 字符密钥 + `#<key>/folder/<sub>` | `extra.sub` 正确，`url` 含密钥与 sub | 子节点信息可用，但须去密钥重建 |
| 旧式 `#F!…!<22>` / `#!…!<43>` | `url` 是整段 `#F!`/`#!` 原文，`kind` 正确 | 客户端提取 handle 后归一化 |
| `mega.nz.example.test/...` | 落入 `direct`，无 share | 机器校验必须由客户端完成 |
| `mega.io/#!…` 旧式 | 落入 `unknown` | 只有先归一化再 `detect` 才能打开 |
| `mega.nz:8443/...` | 落入 `unknown` | 同 3.1 |
| `/file/AAAAAAA1/extra` | `url` 被截断为 `/file/AAAAAAA1` | 必须由客户端拒绝 |
| 同一 handle 两条不同密钥 | 只返回第一条（`seen` 去重） | 批内冲突必须客户端发现 |
| MEGA 链接邻近 `提取码: 4321` | `pwd` 变成 4 字符 | **禁止把原文送 `detect`** |
| 密钥带尾部 `=` | `url` 与 `extra.key` 都不含 `=` | 客户端剥离 `=` 与其一致 |
| `?pwd=<22>` | `pwd` 为空、`url` 无查询 | 查询参数不是密钥来源 |

`openShare` 与队列方法的实测形状（合成 handle，未触网）：

| 调用 | 响应 |
| --- | --- |
| `openShare` 空 `pwd`（file 或 folder） | `needPassword=true`、`wrongPassword=false`、`passwordLabel="解密密钥"`、`entries=[]`、`sessionId=""`、`title=""` |
| `openShare` 5 字符 `pwd` | `needPassword=true`、`wrongPassword=true`，其余同上 |
| `openShare` 43 字符密钥 + `kind=folder` | `needPassword=true`、`wrongPassword=true`（长度按 kind 本地判定，未触网） |
| `openShare` 22 字符密钥 + `kind=file` | 同上 |
| `retryFailed`（空队列） | 整数 `0` |
| `closeShare`（任意 sessionId） | `null` |
| `accounts` | 顶层数组，依次含 `pan123/baidu/quark/mega`；MEGA 项 `loggedIn=false`、`canLogin=false`、`note="Mega 分享链接不需要登录即可下载"` |

## 4. 解密密钥要求

### 4.1 形状

- 合法形状：规范 base64url `[A-Za-z0-9_-]{22,43}`，允许尾部 0–2 个 `=`（客户端剥离）；空白去除；手输允许一个前导 `#`（客户端先剥）。
- 合成有效密钥必须用规范 base64url（第 2 节的 `base64url(bytes(...))`），长度 43/22，无填充；不得用重复字符凑长度。
- 链接内的密钥形状不在 22–43 时按 3.3 `invalid_url`；手输密钥形状不对交由 `openShare` 本地判定（`wrongPassword=true`）。

### 4.2 来源、归属与歧义

| 来源 | 规则 |
| --- | --- |
| fragment `#<key>` | 归该链接；空 `#` 视为无密钥 |
| fragment `#<key>/(folder 或 file)/<8>` | 密钥归该链接，子节点按 3.2 合并/冲突 |
| 同行标记 `密钥 / 解密密钥 / key:` | 仅当该行**恰好一条**候选链接、且标记位于该链接之后时归属它；多条链接时该标记不归属任何一条 |
| 下一行标记 | 仅当上一物理行只有这一条候选链接（不含其它 URL）、且该行只有标记文本时归属；否则不归属，标记行按 `no_url` 处理 |
| `?pwd=` / `?password=` / `?passcode=` | 忽略，不当作密钥 |
| `提取码 / 访问码` 与任何 4–8 位短码 | 永远不是 MEGA 密钥；也不与密钥形成冲突 |

同一候选同时得到 fragment 密钥与标记密钥：

- 两者相同 → 保留一个；
- 两者不同 → 该行返回单条 `conflicting_password`，文案为“第 N 行的 Mega 分享出现多个不同的解密密钥，请确认后重新提交。”，**不含任何密钥**；该候选不产出，后续独立条目继续处理。

### 4.3 批内去重与冲突

去重键为 `(source, locator)`，即 scheme、规范主机、路径（含 kind 与 sub）完全相同，**与密钥无关**。

| 情形 | 结果 |
| --- | --- |
| 同一 locator 多份，其中只有一份带密钥 | 合并为一条，采用带密钥的一份 |
| 同一 locator 多份相同非空密钥 | 合并为一条，保留首次位置 |
| 同一 locator 多份不同非空密钥 | 首次位置一条 `conflicting_password`；不打开该条；后续独立条目继续 |
| 同一 handle、`/file/` 与 `/folder/` 各一条 | 两个 locator，两条候选 |
| 根链接与子节点链接 | 两个 locator，两条候选（见 7.2） |
| 同一 locator 来自现代/旧式/不同主机/路径与 fragment 子节点 | 归一化后同一条，按上表合并（单独验收见 M3） |

理由 [A]：MEGA 密钥是凭据，客户端无法判断哪把正确；静默取其一会在错误密钥上浪费一次打开并给出误导性“密钥错误”。

### 4.4 传参与覆盖

- 统一入口与网盘页都只在 `openShare` 的 `pwd` 传密钥；`detect` 的 `text` 只放 locator。
- 用户手输的密钥优先于候选密钥；候选密钥只在手输为空时使用。
- 切换链接必须清空手输密钥与上一候选密钥；`LinkCandidate.password` 保持 `repr=False`；任何提示、日志、历史、工具提示不得出现密钥原值。

## 5. 引擎协议契约

不需要新增 IPC 方法。以下字段为该版本稳定契约；实现与测试按此断言。

### 5.1 方法、请求与响应（rev2 已按源码修正）

| 方法 | 请求 | 响应 | 备注 |
| --- | --- | --- | --- |
| `detect` | `{"text": locator}` | `shares[]{provider, providerName, url, id, pwd, extra{kind,key,sub}}`、`direct[]`、`unknown[]` | 无密钥时 `pwd=""`、`extra.key=""`（实测） |
| `openShare` | `{"link": shares[0], "pwd": key or ""}` | `sessionId, provider, providerName, title, entries[], needPassword, passwordLabel, wrongPassword, downloadNote` | `link` 原样回传；不重建、不删改 `extra`；MEGA `downloadNote` 恒空 |
| `listDir` | `{"sessionId": sid, "dirId": <目录节点 handle>}` | `Entry[]{id,name,isDir,size,path,modTime}` | 空目录返回 `[]`；对文件 handle 调用会报“目录不存在”，不得调用 |
| `addShareTasks` | `{"sessionId": sid, "entries": [...], "saveDir": "<绝对目录>"}` | `added[]{id,provider,name,size,saveDir,status}`、`errors[]` | 文件夹由引擎递归展开；每条任务的 `saveDir` 由引擎按 `Entry.path` 的目录部分拼接（含分享根名，名称经 `SanitizeName` 清理）；入参 `saveDir` 必须已存在且为绝对路径 |
| `downloadNote` | `{"sessionId": sid}` | 字符串 | MEGA 恒空；保留调用点，不新增登录门槛 |
| `closeShare` | `{"sessionId": sid}` | `null` | 关闭后该 sid 立即失效（“解析结果已过期”） |
| `listTasks` | — | `TaskView[]`（顶层数组） | 启动/重连时一次性拉取；响应是数组，不是事件对象 |
| `tasks` 事件 | — | `{event:"tasks", data:{updated:TaskView[], removed:string[]}}` | 推送是事件对象；`DownloadQueue` 的 `tasks` 分支（`engine_event`）读 `data["updated"]`/`data["removed"]`（锁定 `main.go tasksChanged`） |
| `pause` | `{"id": taskId}` | `null` | 单项暂停 |
| `resume` | `{"id": taskId}` | `null` | **暂停与失败共用**：引擎只处理 `paused`/`failed`，失败会清零自动重试计数 |
| `retryFailed` | `{}`（无单任务 ID） | 整数 | 对整个队列的 failed 任务重排，返回实际重排条数；空队列为 `0`（实测） |
| `removeMany` | `{"ids": [...], "deleteFile": bool}` | `null` | 删除单个/多个任务；`deleteFile` 决定是否删文件 |
| `accounts` | — | 顶层 `AccountView[]`，每项 `{provider, providerName, loggedIn, uid, nickname, vip, isVip, expiresAt, canLogin, note}` | MEGA 项见 3.5；`startQR/pollQR/loginToken/refreshAccount` 对 MEGA 返回“暂不支持登录：Mega”，客户端不得调用 |

形状示例（合成，仅示意字段；`openShare` 成功打开真实分享的字节级行为仍属 [U]）：

```json
{"sessionId":"<sid>","provider":"mega","providerName":"Mega","title":"Movies",
 "entries":[{"id":"BBBBBBB1","name":"Season 1","isDir":true,"size":-1,
             "path":"Movies/Season 1","modTime":0}],
 "needPassword":false,"passwordLabel":"","wrongPassword":false,"downloadNote":""}
```

### 5.2 调用顺序与唯一匹配

```text
候选(parsing) → detect(locator)
            → 唯一匹配校验 ─┬─ 失败 → failed，固定文案，不写历史
                            └─ 通过 → openShare(link 原样, pwd=权威密钥)
→ openShare ─┬─ needPassword（sessionId="", entries=[]）→ 停在 key 输入，不写历史
             ├─ error → failed，不写历史
             └─ sessionId 非空（entries 可为 []）→ 成功；entries 为空时提示“此目录为空”
→ 历史 record_parsed(locator, title)   # 空目录也记录
→ listDir 仅对 isDir 条目（可选）
→ addShareTasks → 逐个 bind(history_id, added[i].id) → 入队
→ completed + 绝对 filePath → history.record_completed
```

唯一匹配（两个入口都必须做，全部通过才 `openShare`）：

1. `shares` 恰好一条；
2. `provider == "mega"`；
3. `url` 与发送的 locator **完整字符串相等**（无 `#`、无查询）；
4. `id` 等于 locator 的根 handle（大小写敏感）；
5. `extra.kind` 等于候选 kind；
6. `extra.sub` 等于候选 sub（无 sub 时为空串）；
7. `pwd == ""` 且 `extra.key == ""`（意外密钥不得绕过手填覆盖）。

任一不符 → 该条 failed，文案“链接来源与识别结果不一致，请检查链接。”，不打开、不写历史、不回显 URL 或密钥。

顺序要求：

1. 统一入口对多条候选串行 `detect → openShare`；成功打开后立刻 `closeShare`，只保留“已解析 + 历史记录”；真正入队由网盘页重新打开一次（现有 123 路径）。网盘页保留会话直到下载或换链。
2. `record_parsed` 只在 `sessionId` 非空后调用；`needPassword`、传输错误、引擎断开都不写、也不更新既有记录。
3. `bind_task` 只使用 `added[]` 的真实任务 ID，包含文件夹展开后的每个文件；同 ID 重复绑定成功，不同历史返回冲突并保留原关联。
4. 完成事件早于绑定先挂起（`unbound`），绑定后补写；重启后由 `listTasks` 的 `observe` 补登，重复为 `duplicate`。

### 5.3 失败与恢复矩阵

| 失败点 | 引擎返回 | 客户端状态 | 必须做 / 不许做 |
| --- | --- | --- | --- |
| `detect` 空结果或多条 | `shares=[]` / `len>1` | failed | 固定文案；不打开、不写历史 |
| 唯一匹配任一项不符 | 见 5.2 | failed | 固定文案；不打开、不写历史 |
| 缺密钥 | `needPassword=true, wrong=false` | 停在 key 输入 | 提示粘贴 `#` 后内容；不得说“提取码”；不写历史 |
| 手输密钥长度不对 | `needPassword=true, wrong=true`（本地，无网络） | 停在 key 输入 | 提示“解密密钥不正确”；不写历史 |
| 密钥内容错 | `wrongPassword=true`（真实 handle） | 停在 key 输入 | 同上，允许重试 |
| 空目录 | `sessionId` 非空、`entries=[]` | 成功 | 提示“此目录为空”；照常写历史 |
| 分享失效 | `分享不存在、已取消或已过期（-9/-8/-11）` | failed | 复用现有“分享已取消或过期”文案 |
| 会话过期 | `解析结果已过期，请重新解析链接` | 操作 failed | 重新 `openShare`；不重建 locator |
| 请求的子节点未找到 | 引擎把 `sub` handle 设为 rootID，找不到时静默回退根 | 成功，但响应的 title/entries 是根 | 成功响应**不含根节点 ID**，引擎只按 `sub` handle 设 rootID、不校验节点种类也不回报是否回退；UI 只按 title/entries 如实显示，不凭 locator 承诺已直达；R2 用授权夹具的预期标题/条目确认实际层级 |
| `addShareTasks` 失败 | 错误串（session 失效、目录不可写等） | 操作 failed，无任务 | 不解绑、不补写历史；重试生成新任务 ID 并绑同一历史 |
| 部分成功 | `added` 非空、`errors` 非空 | 提示“已添加 N 个，另有 M 个未添加” | 只绑定 `added` |
| 引擎中途退出 | “网盘引擎已断开…” | 进行中的网盘条目 failed，后续在就绪后继续 | 与现有 `engine_stopped` 一致 |

### 5.4 队列任务字段与数据保护

沿用 `TaskView`：`id, provider="mega", name, saveDir, filePath, size, downloaded, status, phase, error, speed, eta, conns, createdAt, finishedAt, retryAt, verified`。

- `verified` 完成时为 `"Mega MAC"`，界面统一显示“校验通过”（非空即通过）。
- `size` 未知为负；MEGA 打开分享即知大小。
- **`filePath` 不能当作完成判据**：引擎在任务创建时就写入目标路径 `FilePath`，下载中的任务也可能已带最终 `filePath`。只有 `status=="completed"` 且 `filePath` 为绝对路径才入历史；失败/取消/暂停即使带 `filePath` 也不入，也不得断言其“必为空”。
- 队列键：界面行 `("pan", taskId)`，历史关联 `("mega", taskId)`；`taskId` 只取 `added[].id`，跨重启由 `tasks.json` 保持不变，客户端不得生成或改写。
- 引擎在 `tasks.json` 保存任务 `source`（含文件密钥，明文 base64），临时文件为 `<最终路径>.pandl`（通常与最终文件同目录）；两者都应视为敏感数据：不导出引擎目录、不打印任务 JSON、不把内部路径或 CDN URL 写入历史与日志。

## 6. 匿名能力与密钥交接

### 6.1 账号区

- `accounts` 是顶层数组（不是按 provider 分组的对象）；MEGA 项 `loggedIn=false`、`canLogin=false`、`note` 为“Mega 分享链接不需要登录即可下载”。
- 账号行显示“无需登录（匿名配额）”；二维码按钮**隐藏**，`open_login("mega")` 直接返回。
- 若收到“暂不支持登录：Mega”，映射为“MEGA 分享不需要登录，请直接下载。”，不得命中“网盘未登录/请先扫码登录”，不得弹登录框。

### 6.2 下载按钮与入队

`PanPage.download()`：

1. 校验保存目录（现有逻辑）。
2. `provider != "mega"` 才检查 `accounts[provider].loggedIn` 并 `refreshAccount`。
3. `mega` 直接 `begin("add", …) → addShareTasks(params)`；`add_tasks()` 允许 `account is None`，不调用 `show_account`、不检查 `loggedIn`。
4. `update_controls()` 对 MEGA 只要求 `session and selected`；`login_buttons["mega"]` 隐藏。

### 6.3 统一入口与两条交接路径

- **内存移交**：`LinkPage.open_in_pan` 通过 `pan_requested.emit(source, locator, key)` 把当前候选的 locator 与内存密钥交给 `__main__.open_pan_candidate` → `PanPage.load_candidate(source, locator, key)`。网盘页把 locator 填进链接框、密钥填进掩码框并立即解析，**不再要求重填**；密钥不进入链接框、工具提示或历史。
- **历史重开**：`__main__.reopen_history(source, locator)` 调用 `load_candidate(source, locator)`，密钥为空；`openShare` 返回 `needPassword`，提示“该记录不含解密密钥，请在右侧粘贴 # 后的密钥。”；成功后才更新同一条历史，不新增。
- **切换分享**：`load_candidate` 先 `clear_share` 并清空上一候选密钥与会话；`link_changed` 清空手输密钥；上一分享的密钥不得复用到下一条（包括从统一入口连续提交两条）。
- 统一入口打开成功即按 locator 记历史，然后 `closeShare`；提示“分享已解析，到网盘页选择文件后开始下载。无需登录；需要解密密钥时在网盘页粘贴 # 后的内容。”子节点链接的提示写“将请求打开该子节点；实际显示以引擎返回的标题和条目为准”，不承诺已直达。

### 6.4 网盘页密钥框

- 占位符按来源：MEGA 为“解密密钥（# 后的部分）”，123 为“提取码”，其余不变。
- 缺密钥/错密钥文案以引擎 `passwordLabel` 为准：`"解密密钥"` → “此分享需要解密密钥（# 后的部分）。”/“解密密钥不正确，请核对链接 # 后的内容。”；`"提取码"` → 现有文案。不得按 provider 硬编码。
- 手输密钥优先；候选密钥仅在手输为空时使用。

## 7. 历史、隐私与去重

### 7.1 写入时机

- 只在 `openShare` 返回非空 `sessionId` 后调用 `record_parsed`；`entries=[]`（空目录）也算成功并记录。
- `needPassword`、错误、引擎断开、用户取消都不写，也不更新既有记录的 `last_parsed_at` 或标题；同一 locator 先成功、后输错密钥，历史表逐字节不变。
- 标题取引擎 `title`，空标题不覆盖已有非空标题。
- `SOURCES` 加 `mega`；历史页增加“Mega”标签与筛选项。

### 7.2 历史只接受规范 locator 或 None（rev2）

| 传入 | 结果 |
| --- | --- |
| `https://mega.nz/file/<8>` / `https://mega.nz/folder/<8>` / 带 `/(folder 或 file)/<8>` | 接受 |
| `None` | 接受：只保留文件定位用途，不提供重开 |
| `http://`、`mega.co.nz`/`mega.io` 主机、大写主机、带端口、带 `/` 结尾、带查询、带 `#`、userinfo、额外路径、非 MEGA 主机 | **拒绝**（`ValueError`）；桥接层改为 `None` 记录，绝不保存无关 URL |

- 桥接 `reopen_url_for("mega", url)` 用 `mega_locator()` 重建规范 locator，丢弃查询与 fragment；不合法返回 `None`。
- 存储层 `_reopen_key` 再校验一次：只接受上表第一行文法或 `None`；`source=="mega"` 且仍有 fragment 直接抛 `ValueError`（失败关闭）。
- 现代/旧式/不同主机/不同子节点来源归一后相同 locator → 一条记录；根与子节点 locator 不同 → 两条（取舍见第 12 节）。
- 不从直接传参保存无关 URL：`record_parsed("mega", "https://example.com/x")` 必须拒绝，而不是当作普通重开地址入库。

### 7.3 没有密钥时的重开

1. 历史页把 locator 交给网盘页，密钥框为空；链接框只显示 locator。
2. `detect(locator)` 成功；`openShare("")` 返回 `needPassword`（`entries=[]`、`sessionId=""`），提示粘贴 `#` 后内容。
3. 输入正确密钥后列目录成功；历史仍一条，只更新 `last_parsed_at`/标题。
4. 取消或输错：历史不变，不新增记录。
5. 子节点 locator 重开：引擎若找不到该节点会回退到根 [S]，页面展示根目录；**这不证明打开了所请求的子节点**，不得据此写“已打开子目录”，也不改写历史 locator。

### 7.4 同一 handle、不同密钥

| 维度 | 语义 |
| --- | --- |
| 存储 | 与密钥无关，按 locator 去重；两把密钥指向同一条 |
| 打开 | 每次用当次权威密钥；历史从不提供密钥 |
| 成功/失败 | 只有成功的一次写/更新记录；失败的一次不留痕 |
| 批内 | 同批两把不同非空密钥 → `conflicting_password`，不打开该条 |
| fragment 与标记 | 同一候选两把不同密钥同样按冲突拒绝，不静默择一 |

### 7.5 密钥与地址不外泄（rev2 明确可观察边界）

必须满足：

- 历史表无密钥列；`reopen_url`/`reopen_key` 无 `#`、无查询、无 userinfo；`HistoryEntry` 与查询结果不含密钥。
- 直接读取 `history.sqlite3` 字节，断言测试生成的具体 43/22 密钥字符串不出现。
- 允许的例外只有两处：链接输入框内用户自己粘贴的原文，以及掩码密钥框里的内存密钥。除此之外的所有 Qt 文本/工具提示、队列错误列、历史详情、错误文案、日志都不得含密钥。
- `error_text` 的 MEGA 分支与 fallback 都是固定文案，不插值引擎 detail；未知错误不得回显密钥、粘贴原文或 CDN/签名地址。
- 引擎 stderr 不作为用户文案来源；`tasks.json` 与 `.pandl` 属敏感数据，不导出、不复制密钥。

### 7.6 引擎跨进程续传的数据边界

| 数据 | 归属 | 位置 | 客户端 | 重启后 |
| --- | --- | --- | --- | --- |
| 任务列表、状态、`retryAt`、`verified` | 引擎 | `-data/tasks.json` | 只读 `listTasks`/`tasks` | 恢复 |
| 分段进度 `state{size,started,segments}` | 引擎 | `tasks.json` | 不读不写 | 恢复，用于 `Range` 续传 |
| 文件密钥 `source.key`（base64 明文） | 引擎 | `tasks.json` | 不读不写、不复制 | 保留，续传所需 |
| 未完成数据 `<最终路径>.pandl` | 引擎 | 通常与最终文件同目录（`saveDir`） | 不触碰 | 保留，完成后重命名 |
| 会话 `sessionId` | 引擎内存 | — | 用后即弃 | 丢失，需重新 `openShare` |
| locator、taskId、最终路径、完成时间 | 客户端 | `history.sqlite3` | 读写 | 保留；不含密钥、不能续传 |
| 已完成文件 | 用户 | `filePath` | 只做存在性检查 | 保留 |

推论：

- 删除历史库不影响引擎续传；删除引擎 `-data` 会让任务与密钥一起丢失，客户端不得重建（引擎报“任务里的 Mega 密钥损坏”或任务消失）。
- 换机器或换 `-data` 后，历史仍能定位旧文件，但不能恢复下载。
- 客户端重启只做两件事：渲染 `listTasks` 与本库记录；绝不重发 `addShareTasks`。

## 8. 状态与文案（provider 作用域，rev2）

`error_text` 必须带来源上下文：

```python
def error_text(detail, fallback, *, provider: str | None = None) -> str: ...
```

- 只有 `provider == "mega"` 才进入 MEGA 分支；`provider` 为其它值或 `None` 时，现有百度/夸克/123 与通用分支逐字不变。
- 队列调用传 `task["provider"]`；网盘页传 `self.provider`；不得用全局字符串匹配把别的来源的“内容已损坏”“目录不存在”或含 509 的其它字符串改写成 MEGA。
- 所有 MEGA 文案固定，不插值引擎原文；fallback 也不插值。

| 触发（仅 provider=mega） | 前置条件 | 文案 |
| --- | --- | --- |
| API `-17`（“流量配额已用完”）或下载 HTTP 509 | 任务 `failed` 且 `retryAt` 指向未来 | MEGA 匿名下载配额已用完，任务会自动重试；也可稍后手动重试。 |
| 同上 | 任务 `failed` 且 `retryAt==0`（没有安排自动重试） | MEGA 匿名下载配额已用完，请稍后重试。 |
| MAC 校验失败（“文件校验失败（内容已损坏）”/“Mega 校验失败”） | 任意 | MEGA 校验失败（内容已损坏），将从头重新下载；请点“继续 / 重试”。 |
| 缺密钥 | `needPassword` 且 `wrongPassword=false` | 此分享需要解密密钥（# 后的部分），请粘贴后重试。 |
| 错密钥 | `needPassword` 且 `wrongPassword=true` | 解密密钥不正确，请核对链接 # 后的内容或重新粘贴。 |
| 暂不支持登录 | 误调用登录方法 | MEGA 分享不需要登录，请直接下载。 |
| 任务密钥损坏（引擎数据丢失） | 任意 | 任务的解密信息已损坏，请删除任务后重新解析分享。 |
| 分享失效 | `-8/-9/-11` | 复用现有“分享已取消或过期，请换一条链接。” |
| 未知错误 | 未命中以上分支 | MEGA 下载失败，请稍后重试；若持续失败请重新解析分享。 |

引擎行为差异（不得混用）：

- 509 可能来自 API `-17`（文案不含“509”）或下载层 HTTP 509（文案含“509”）；两者都只是限流。**只有**队列状态 `failed` 且 `retryAt` 在未来时才承诺自动重试；`retryAt==0` 时只说稍后重试。
- MAC 失败是永久失败：引擎删除 `.pandl`、重置 `state`（分段归零）、`downloaded=0`、`retryAt=0`，重试从头下载；`os.Remove` 的错误被引擎忽略，所以页面**不承诺“已删除临时文件”**。
- MEGA 无账号可登，任何“换账号提升配额”的提示都是错的。

## 9. 离线验收用例（无账号、无网络）

测试放新文件 `tests/test_mega.py`，不改现有测试。窗口用 offscreen Qt，目录用临时目录，引擎用记录请求的假引擎（参考 `tests/test_pan123.py` 的 `FakePanEngine`）。每个用例给合成设置、操作、可观察预期。

### M1 主机、端口与相似域

- 设置：逐条输入 `https://mega.nz/file/AAAAAAA1#<K_FILE>`、`http://mega.nz:80/folder/IjKlMnOp#<K_FOLDER>`、`https://MEGA.NZ/folder/IjKlMnOp#<K_FOLDER>`、`https://mega.nz:8443/file/AAAAAAA1#<K_FILE>`、`https://mega.nz./file/AAAAAAA1#<K_FILE>`、`https://www.mega.nz/file/AAAAAAA1#<K_FILE>`、`https://drive.mega.nz/file/AAAAAAA1#<K_FILE>`、`https://u:p@mega.nz/file/AAAAAAA1#<K_FILE>`、`https://mega.nz.example.test/file/AAAAAAA1#<K_FILE>`、`https://example.com/file/AAAAAAA1#<K_FILE>`。
- 操作：`parse_links`，并记录统一入口的路由。
- 预期：前三条各一条 MEGA 候选，locator 为 `https://mega.nz/...`，无端口无查询；第 4–8 条各 `invalid_url`，文案只带行号，不含 URL/密钥/主机变体；第 9–10 条不是 MEGA（视频路由），也不得调用网盘引擎；`mega.nz.example.test` 与 `example.com` 都要单独断言“没有 MEGA 候选”。

### M2 路径与密钥形状

- 设置：`/file/AAAAAAA1/extra`、`/folder/IjKlMnOp/folder/BBBBBBB1/extra`、`/folder/IjKlMnOp/folder/Bad`、`/file/AAAAAAA1#dummy`、`/folder/IjKlMnOp#`、旧式 `#F!AbC!<K_FOLDER>`、旧式 `#F!IjKlMnOp!<K_FOLDER>!BBBBBBB1`、旧式 `#F!…!<key>/folder/BBBBBBB1`。
- 操作：`parse_links`。
- 预期：除空 `#` 一条为“无密钥候选”外，其余各 `invalid_url`；文案不含地址/密钥；旧式第四段提示“请打开根目录后选择子目录”。

### M3 同一 locator 的多种写法 + 同批去重

- 设置：**分别单条**测试六种写法：①`https://mega.nz/file/AAAAAAA1#<K_FILE>`；②`https://mega.nz/#!AAAAAAA1!<K_FILE>`；③`https://mega.co.nz/file/AAAAAAA1#<K_FILE>`；④`https://mega.io/file/AAAAAAA1#<K_FILE>`；⑤`https://mega.nz/folder/IjKlMnOp#<K_FOLDER>/folder/BBBBBBB1`；⑥`https://mega.nz/folder/IjKlMnOp/folder/BBBBBBB1 密钥: <K_FOLDER>`。
- 操作：每次单独 `parse_links`。
- 预期：①–④ 得到同一个 `https://mega.nz/file/AAAAAAA1` 与同一把 `K_FILE`；⑤–⑥ 得到同一个 `https://mega.nz/folder/IjKlMnOp/folder/BBBBBBB1` 与同一把 `K_FOLDER`；六次结果在“locator + kind + sub”上①–④一致、⑤–⑥一致。
- 同批：把六种写法、两条重复的①、以及一条不带密钥的①（`https://mega.nz/file/AAAAAAA1`）放进一段文本 → 恰好两条候选（根、子节点），首次位置保留；根 locator 采用带 `K_FILE` 的那份，不带密钥的重复不覆盖；子节点按 ⑤/⑥ 合并；若另加一条带 `K_FILE2` 的根链接，则按 M4 冲突处理，根条目不产出、子节点条目照常。

### M4 密钥来源与歧义

- 设置：fragment 密钥 + 同行标记相同；fragment 密钥 + 同行标记不同；fragment 密钥 + 下一行标记不同；一行两个 MEGA 链接 + 行尾一个标记；上一行两个链接 + 下一行标记；上一行一个链接 + 下一行标记；`?pwd=<K_FOLDER>`；MEGA 链接后 4 位“提取码: Ab12”。
- 操作：`parse_links`。
- 预期：相同 → 一条候选；两种不同 → 单条 `conflicting_password`（首次位置，文案含“解密密钥”，不含任何密钥）；一行多链接的标记不归属任何链接（两条都无密钥，标记也不另成条目）；上一行多链接时下一行标记不归属（标记行 `no_url`）；上一行单链接时下一行标记归属；`?pwd=` 被丢弃且不产生密钥；4 位提取码不成为密钥也不造成冲突。

### M5 缺密钥、短密钥与按 kind 的长度错误

- 设置：假引擎按 3.5 的实测形状返回 `openShare`：空、5 字符、43 字符对 folder、22 字符对 file。
- 操作：网盘页解析 → 下载按钮前。
- 预期：四种都停在密钥输入、无 `sessionId`、不写历史、不调用 `addShareTasks`；空为“需要解密密钥”，其余为“解密密钥不正确”；页面文案不再出现“提取码”。

### M6 detect 唯一匹配守卫

- 设置：假引擎依次返回：`provider="baidu"`、`url` 含 `#<K_FILE>`、`id` 改一位、`kind` 由 file 变 folder、`sub` 不同、`shares` 两条。
- 操作：统一入口与网盘页各跑一遍。
- 预期：六种都 failed，`openShare` 未被调用；文案固定且不含 URL/密钥；没有历史记录；手填密钥没有被“意外 key”覆盖或绕过。

### M7 历史只收规范 locator（原 M5）

- 设置：临时库；直接调用 `record_parsed` 传入规范 locator、`None`、`http://mega.nz/file/AAAAAAA1`、`https://mega.co.nz/file/AAAAAAA1`、`https://mega.nz/file/AAAAAAA1?x=1`、`...#<K_FILE>`、`https://mega.nz/file/AAAAAAA1/`、`https://mega.nz/file/AAAAAAA1/extra`、`https://u:p@mega.nz/file/AAAAAAA1`、`https://example.com/x`。
- 操作：关闭、新实例重开，读原始字节与 `search()`。
- 预期：规范 locator 与 `None` 成功；其余全部 `ValueError`（桥接入参则落为 `None` 记录，不保存原 URL）；根与子节点各一条；字节中无密钥；`search("<K_FOLDER>")` 为空。

### M8 无密钥重开与内存移交（真实窗口回调）

- 设置：统一入口解析一条带密钥的 MEGA 分享；历史库另有一条同 locator 记录；网盘页为真实 `PanPage` 实例。
- 操作：点“在网盘页选择文件”；再从历史点重开；再提交另一条无密钥分享。
- 预期：统一入口触发 `pan_requested("mega", locator, K)`，网盘页链接框只有 locator 且密钥框已填、只解析一次、不要求重填；历史重开时密钥框为空并提示“该记录不含解密密钥”，成功前不写历史、成功后仍一条；切换后第二条的 `openShare.pwd==""`，第一条密钥未复用；所有非输入框文本不含密钥。

### M9 匿名列目录到入队

- 设置：假引擎账号数组含 MEGA（`canLogin=false`）；根目录 `Movies` 含文件夹 `Season 1` 与文件 `E01.mkv`；`Season 1` 含 `E02.mkv`；`Entry.path` 分别为 `Movies/Season 1`、`Movies/E01.mkv`、`Movies/Season 1/E02.mkv`。
- 操作：解析、点下载（根文件）；打开 `Season 1` 再下载；另测空目录与子文件 locator。
- 预期：账号行“无需登录”、无二维码按钮；`download()` 不调用 `refreshAccount`、不弹登录；两次请求的 `saveDir` 都是所选绝对目录，而返回的 `added[].saveDir` 分别为 `<所选目录>/Movies` 与 `<所选目录>/Movies/Season 1`（由 `Core.AddShareTasks` 按 `Entry.path` 经 `localDir`/`SanitizeName` 拼出，不直接取 handle）；`added` 绑到同一历史；空目录 `sessionId` 非空 + `entries=[]` 显示“此目录为空”并写历史；缺密钥 `sessionId=""` 不成功；`.../file/Sub12345` 的 `openShare` 只有一条文件、其 `path` 是文件名本身，请求 `saveDir` 为所选目录、返回 `added[].saveDir` 也是所选目录，且不调用 `listDir`。

### M10 IPC 形状与 filePath 判据

- 设置：假引擎断言参数并回 `pause/resume/removeMany/closeShare` 为 `null`、`retryFailed` 为整数。这些是引擎契约探针，直接发 IPC；界面当前只有暂停/继续，**不要求新增 `retryFailed`/`removeMany` 按钮**。
- 操作：暂停、继续（分别对 paused 与 failed 任务）、`retryFailed` 空队列与非空、`removeMany` 带/不带 `deleteFile`、`closeShare`；再喂一条 `running` 但已带最终 `filePath` 的任务。
- 预期：请求体分别是 `{"id"}`、`{}`、`{"ids":...,"deleteFile":...}`、`{"sessionId"}`；`retryFailed` 返回 `0`/`n` 由契约直接断言，不经过界面；`resume` 对 paused 与 failed 都成功；运行中带 `filePath` 的任务不入历史，只有 `completed` + 绝对路径才入。

### M11 509 配额（原 M9）

- 设置：两条失败任务：`A` 的 `retryAt` 在未来、`B` 的 `retryAt==0`，错误分别为 API `-17` 文本与含 509 文本；另加一条百度任务使用同样的 509 文本作对照。
- 操作：`update_task` + `error_text(provider=...)`。
- 预期：A 文案含“自动重试”；B 只说“稍后重试”，不含“自动”；两者都不含“登录”“损坏”“换账号”；百度对照文案与现状逐字一致（未被 MEGA 规则改写）。

### M12 MAC 校验失败（原 M10）

- 设置：MEGA 失败任务，`error="文件校验失败（内容已损坏），请重试，会重新下载"`、`retryAt=0`、`downloaded=0`；另一条百度任务同文本作对照。
- 操作：`update_task` + `error_text(provider=...)`；随后同 ID 上报 `completed` 与绝对路径。
- 预期：MEGA 文案讲“内容损坏/从头重新下载/手动重试”，不含“已删除临时文件”、配额、登录；百度文案不变；重试完成写入一条且 `verified="Mega MAC"`。

### M13 脱敏的实际可观察面（原 M11）

- 设置：把 `<K_FILE>`、`<K_FOLDER>` 注入候选、错误、历史、队列行、详情提示、工具提示、日志捕获。
- 操作：捕获所有 Qt 文本/工具提示、`repr`、`error_text` 各分支输出。
- 预期：除“链接输入框的原始粘贴文本”和“掩码密钥框”两处外，任何字符串都不含完整密钥或密钥片段；未知错误的 fallback 为固定句，不含 detail/URL/CDN。

### M14 完成、重放、重启

- 设置：同一分享两个任务，先绑定再完成；重放其一；再报不同路径；关闭后重建桥；先用 `listTasks` 拉取（响应 `TaskView[]`），再用假引擎推送 `{"event":"tasks","data":{"updated":[TaskView...],"removed":["<taskId>"]}}`。
- 操作：`observe`/`bind`/`search`；把数组响应与事件对象分别喂给 `DownloadQueue` 的加载分支与 `engine_event`。
- 预期：两条文件记录；重放不增不改时间；不同路径 `conflict` 保留原路径；重启补登只一次；`listTasks` 数组只用于初始渲染，后续新增/更新/移除只走 `tasks` 事件的 `updated`/`removed`（两种形状不得混用）；`removed` 只移除队列行、不动历史；取消/失败/暂停与只有 `saveDir` 的快照都不入库；完成先于绑定 `unbound`，绑定后补写。

### M15 兼容回归与锁定引擎探针

- 设置：不改旧测试；探针用临时目录，只发 `detect`（无密钥 file/folder/子文件）、`openShare`（空/5 字符/43 对 folder/22 对 file）、`retryFailed`、`closeShare`、`accounts`、`shutdown`。
- 操作：`unittest discover`、`check_queue.py --all`、`check.py`；探针单进程。
- 预期：现有测试全绿（当前 67 项）；`check.py` 的 `{baidu,quark}` 断言不变；探针逐条得到 3.5 的两个表（`pwd=""`/`extra.key=""`、四组 needPassword 返回值共两组组合、`retryFailed=0`、`closeShare=null`、`accounts` 为数组且 MEGA `canLogin=false`）；探针不联网、不调用会触网的 `openShare` 正例。

## 10. 真实样例验收（需授权，本次未执行）

前置：项目自有或获授权账号创建公开文件与文件夹分享；文件夹含一级、二级子目录和 ≥20 MB 文件；记录 handle、密钥长度与哈希前 8 位，不把完整密钥写入长期日志；确认出口匿名配额可用。

| 编号 | 步骤 | 通过条件 | 证据 |
| --- | --- | --- | --- |
| R1 | 小文件（≤20 MB）打开 → 入队 → 完成 | `title/size` 正确；`status=completed`；`verified="Mega MAC"`；本地哈希与对照客户端一致 | 任务视图、哈希、`verified` |
| R2 | 文件夹根 + 两层子目录 | 每层 `listDir` 完整；`path` 以**实际打开层级**的名称开头（根打开时以根名，子节点命中时以子节点名）；`saveDir` 等于所选目录加 `Entry.path` 的目录部分（含根名）；`openShare` 成功响应无根节点 ID，不能只凭 locator 证明直达；用授权夹具的预期标题与条目（例如根含 `Season 1` 与 `E01.mkv`，子节点含 `E02.mkv`）确认命中了请求的子节点还是回退到了根，并记录实际层级 | 条目表、`added[].saveDir`、实际 title/entries 对照 |
| R3 | ≥20 MB 文件在 30%–60% 暂停 → 恢复 | `tasks.json` 的 `state.segments` 字段为 `s/e/d`；恢复前至少一个未完成段满足 `d>0` 且 `s+d<e`（`s` 可以为 0，首段或单段续传同样有效）；续传请求的 `Range` 起点为该段 `s+d`；排除 `Range: bytes=0-0` 探测请求与 `d==0` 的新段；恢复后 `downloaded` 不归零；最终 MAC 通过。配额异常或无法观测 `Range` 时记为“未验证”，不得判通过 | `tasks.json` 脱敏片段（只留 `s/e/d`）、只含 offset 的请求日志 |
| R4 | 旧式链接用真实密钥重开 | 归一化 locator 能打开；历史无 `#`；字节无密钥 | 历史行、字节扫描 |
| R5 | 缺密钥/错密钥（R5 仅指密钥） | 分别得到 needPassword 与 wrongPassword；历史不新增 | 提示、库行数 |
| R6 | 两种重启分开：①暂停后重启；②运行中异常退出 | ①重启后仍 `paused`，手动继续有效；②重启后 `running` 被重新调度为 `queued` 并自动继续；均从保存点续传；历史与任务各归其位 | 重启前后任务视图、`Range` |

配额阻塞记录（不得省略、不得改成“产品失败”）：

- 本次公开样例 `TextMeshPro/Chinese7000.txt`（20,611 B）已成功创建任务，但 CDN 返回 509，8 次重试后 `failed`、`downloaded=0`、`error="连续重试 8 次仍失败：流量配额已用完（509），稍后会自动重试"`，`retryAt` 在未来 [B]。
- 因此**真实字节、Mega MAC 通过、暂停/恢复均未实测** [U]；只能在 R1/R3 的“配额分支”记录为环境阻塞，不能引用旁证充当实测（此前误写为“按 R5”，R5 是密钥用例，rev2 已修正）。
- 放行条件：R1 与 R2 必须通过；R3 必须带真实分段与 `Range` 证据；R4 的密钥零落库；509 若再次出现，按 R1/R3 的配额分支记录并重排时间，不得把合成结果写成真实实测。

## 11. 文件归属与实施顺序

原则：MEGA 与 123 一样跨 `link_input`、`pan_page`、`pan_engine`、`history*`、`link_page`；由集成负责人统一改公共文件，其他人只提差异与调用示例。

| 文件 | 责任 | 具体改动 |
| --- | --- | --- |
| `link_downloader/link_input.py` | 输入 | `Source` 加 `mega`；`MEGA_HOSTS`；3.1/3.2 主机与路径文法；`mega_locator()`；fragment/标记密钥与归属规则；fragment 子节点与路径子节点合并/冲突；批内冲突；`mega_share_input()`/`mega_canonical()`；`PROVIDER_LABELS` 加 Mega；不动 123 辅助函数 |
| `link_downloader/pan_engine.py` | 传输/文案 | `PROVIDERS` 加 `mega`；`error_text(detail, fallback, *, provider=None)` 增加 provider 作用域与第 8 节 MEGA 分支；新增 `is_loginless(provider)` 单一判断 |
| `link_downloader/pan_page.py` | 页面 | 账号行隐藏登录；`download()`/`add_tasks()` 跳过登录与 `refreshAccount`；唯一匹配校验（含 `pwd`/`extra.key` 为空）；空目录按成功处理；密码框占位与 `passwordLabel` 分支；`reopen_url()` 用候选 locator；子节点列表/路径；`load_candidate` 清空旧密钥与会话 |
| `link_downloader/pan_dialogs.py` | 对话框 | MEGA 不创建 `LoginDialog`；123 文案不变 |
| `link_downloader/link_page.py` | 统一入口 | `SOURCE_LABELS`；`detect` 只发 locator；唯一匹配；`openShare` 传权威密钥；`pan_requested` 带 locator + 内存密钥；成功后按 locator 记历史；详情文案 |
| `link_downloader/download_queue.py` | 队列 | 一般无需改（`PROVIDERS` 驱动来源列）；确认 MEGA 通过守卫；`error_text` 调用传 `task["provider"]`；`verified` 显示“校验通过”；不做自动客户端重试 |
| `link_downloader/history.py` | 存储 | `Source`/`SOURCES` 加 `mega`；`PASSWORD_PARAMS["mega"]`；`_reopen_key` 只接受规范 locator 或 `None`，拒绝 fragment/query/userinfo/非规范；不升 schema |
| `link_downloader/history_bridge.py` | 桥接 | `reopen_url_for` 走 `mega_locator`，非法返回 `None` |
| `link_downloader/history_page.py` | 历史界面 | 标签与筛选项加 Mega |
| `link_downloader/__main__.py` | 装配 | `reopen_history` 对 mega 只传 locator（空密钥）；统一入口移交保持 `pan_requested` 三参数 |
| `tests/test_mega.py` | 验收 | M1–M15，独立文件 |
| `scripts/check.py`、`scripts/verify_portable.py` | 回归 | **不改** `{baidu,quark}` 断言；MEGA 夹具只放新测试 |

建议顺序：① `link_input` + `history*`（M1–M4、M7 先绿）→ ② `pan_engine` + `pan_page`（M5、M6、M9–M12）→ ③ `link_page`/`__main__`（M8、M14）→ ④ 历史页、探针与真实样例（M15、R1–R6）。

接口差异示例（供复审）：

```python
# 输入
candidate = parse_links(text)[0]          # source == "mega"
candidate.url                              # locator，无 '#'
candidate.password                         # 密钥或 None，repr 不显示

# 唯一匹配 + 打开
assert shares[0]["url"] == candidate.url and shares[0]["extra"]["key"] == ""
engine.request("openShare", {"link": shares[0], "pwd": typed_key or candidate.password or ""})

# 交接：统一入口带内存密钥；历史重开只带 locator
pan_requested.emit("mega", candidate.url, candidate.password or "")
pan.load_candidate("mega", locator)        # 密钥为空，需重新输入
```

## 12. 取舍与开放问题

1. **locator 含子节点 vs 只存根**：选择含子节点。好处是重开时直接请求该层级（命中与否以引擎返回的 title/entries 为准），无需 `sub_handle` 列与 schema 升级；代价是同一分享根/子节点各一条历史。若复审要求“一分享一条”，改为存根并新增列，需 `SCHEMA_VERSION` 升级。
2. **`mega.io` 旧式**：客户端归一化后支持；引擎自身对该原文归 `unknown` [B]，只有先归一化再 `detect` 才能用。若要求“只做引擎认得的形式”，删除该分支并把 M3 对应项改为 `invalid_url`。
3. **已知主机的未支持变体 vs 第三方相似域**：前者（`www.*`、真实子域、尾点、端口、userinfo）选择 `invalid_url`，避免把“MEGA 的另一个入口”交给视频解析器；后者（`mega.nz.example.test`）不属于 MEGA，保留视频路由。两者在 M1 分开断言。
4. **一行多链接的标记密钥**：选择不归属任何一条，宁可让用户重填，也不猜归属造成错误密钥尝试；代价是这类粘贴需要用户补密钥。
5. **`filePath` 判据**：不把“未完成时 `filePath` 为空”写成契约，因为引擎可能提前保存目标路径；入库只看 `completed` + 绝对路径。
6. **大文件夹打开耗时**：`openShare` 一次性拉取整棵树 [S]，超大分享可能长时间无进度事件；不新增协议，若真实样例暴露体验问题另立需求。
7. **`tasks.json` 与 `.pandl` 明文**：属引擎继承行为 [S]，规格只要求不导出、不复制、不显示；静态加密需改引擎并重锁版本。
8. **界面名**：`PROVIDERS["mega"]="Mega"`（与引擎一致），说明文案可写“MEGA”。

## 13. 仍需验证的假设（不得当成已完成）

| 假设 | 现状 | 验证方式 |
| --- | --- | --- |
| 无密钥 locator（含 sub）经 `detect` 后 `openShare(pwd=key)` 可打开 | [A] + [S] 的 pwd 回退；未实测打开 | R1/R2；离线只能验 `detect` 与 needPassword 形状 |
| 空/短/按 kind 长度错误的 needPassword 分支 | [B] 本轮实测（4 种组合） | 已在 M5/M15 固化 |
| 真实密钥内容错给出 `wrongPassword=true` 且不产生会话 | [S] | R5 |
| MAC 规则与失败处理（重置分段、删除 `.pandl`、`retryAt=0`） | [S]，本次未跑到字节 | R1 + 真实重试 |
| 509 是出口配额、可退避重试、恢复后成功 | [B] 只观察到失败 | R3 或配额恢复后重测 |
| 暂停/恢复的真实分段与 `Range` 起点 | 引擎通用夹具 [B]，MEGA 未测 | R3，排除探测段 |
| 旧式真实链接（含 43 字符文件夹密钥）可归一化但打不开 | [B] detect 形状 + [S] 长度检查 | R4 正例 + M2 负例 |
| 子节点请求命中时 title/entries 为子节点；节点不存在时回退根 | [S]（`openFolder` 只按 `sub` 设 rootID，不校验种类、不回报回退），响应无根节点 ID | R2 用授权夹具的预期标题/条目确认实际层级 |
| 空目录 `listDir` 返回 `[]`、`openShare` 空目录仍给 `sessionId` | [B]/[S] | M9、R2 附带 |

以上任何一项与真实样例不符，以实测为准并回改本规格；合成夹具通过不得替代真实结论。

---

本任务只修订本文件。未改产品代码、测试、`scripts/`、`engines.lock.json`、`pyproject.toml`、`uv.lock`、`AB-SPEC.md` 或 `ROADMAP.md`。第 3.5、5.1 与第 8 节的引擎形状来自本地隔离探针（`detect`、needPassword 分支、`retryFailed`、`closeShare`、`accounts`）与固定源码；真实字节、MAC、暂停恢复与配额恢复仍待授权样例。
