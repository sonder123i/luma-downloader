# 国内直连候选 · 三款 Breeze 插件源码复核

[返回来源对照](SOURCES.md) · [契约](CONTRACT.md) · [M05 与 M06](ROADMAP.md) · [换 AI 交接](HANDOFF.md)

**建议以包子漫画普通版做第一个自有合成适配器，再用 Copy4000 验证分组与分页，用再漫画验证授权与隔离。** 这个次序依据接入成本和风险。三者仅有用户在一次国内网络下搜到结果的反馈，尚无微光端整话下载、速度或稳定性排名。原拷贝漫画与 Copy4000 分开看，包子普通版与 Plus、Fix 也分开看。

## 1. 先分清能用到哪一步

| 对象 | 现在怎么用 | 放行前还差什么 |
| --- | --- | --- |
| 微光已有组件 | 沿用[现有接入点](README.md)中的双端分享测试方式、任务代次和成品发布保护。每话一个任务，页是内部进度 | 漫画类型白名单、格式验证、重开核对仍要接入测试。不要把图片塞入有数量上限的图集批次 |
| 三源通用接口 | 自写一份转换规范与测试数据。对照[包子导出](https://github.com/deretame/Breeze-plugin-baozimh/blob/7cc92155c309ddce7f03af525fe372c112b37178/src/index.ts#L40)、[Copy4000 导出](https://github.com/k623615746/Breeze-plugin-copy4000/blob/7574f07efb0d8207550433b2fd96c467eef0033b/src/index.ts#L1246)、[再漫画导出](https://github.com/deretame/Breeze-plugin-zaiManHuan/blob/9fd1747a4a3343c2b88a160c5d5e3346a7ee4fd4/src/index.ts#L2731)。搜索可选，详情取目录，指定章节取清单，最后逐页取字节 | 先用自有样本双端跑通。不要求阅读快照、登录、收藏、评论、首页或全站搜索。各源保留独立身份、页数可信度和权限结果 |
| Breeze 宿主 | 三者锁定同一版 kit 0.18.0，见[包子锁文件](https://github.com/deretame/Breeze-plugin-baozimh/blob/7cc92155c309ddce7f03af525fe372c112b37178/pnpm-lock.yaml#L974)、[Copy4000 锁文件](https://github.com/k623615746/Breeze-plugin-copy4000/blob/7574f07efb0d8207550433b2fd96c467eef0033b/package-lock.json#L2132)、[再漫画锁文件](https://github.com/deretame/Breeze-plugin-zaiManHuan/blob/9fd1747a4a3343c2b88a160c5d5e3346a7ee4fd4/pnpm-lock.yaml#L977)。可评估现有 Rust 的 [BreezeHtml 注册](https://github.com/breeze-project-org/Breeze/blob/cf19b94b83eda853f409f48447b88e52d7ee5ca6/rust/rquickjs_playground/src/html/js_binding.rs#L231) | kit 只解决部分接口。需验证 DOM、受控请求、超时与中止、二进制、隔离存储和无界面构建。许可按[原调研](SOURCES.md)逐文件核对。仅自写适配器时可用常规 HTML 解析库，不必先移植完整 JS 环境 |
| 三款插件实现和测试文件 | 当前仅用作行为参考，未找到可据以直接复制、改编并随微光分发的明确项目许可 | 三仓根目录未见 LICENSE，三个 package.json 未见 license，两个 npm 压缩包文件表未见许可文件。Copy4000 的发布页列出普通与压缩脚本。先确认代码和依赖授权，另核对来源访问、下载权限。kit 许可不能代替插件许可 |

### 版本锁定与发布渠道

以下源码链接固定到提交。三个 manifest 的 UUID 均与[目录快照](SOURCES.md)一致。提交取自仓库 HEAD，未确认 tag 与构建产物逐字节对应。截图不能证明设备安装版本。

| 来源和清单 | 源码快照 | 本轮实际取得的发布物 | SHA-256，按左列标明的文件计算 |
| --- | --- | --- | --- |
| [包子漫画](https://github.com/deretame/Breeze-plugin-baozimh/blob/7cc92155c309ddce7f03af525fe372c112b37178/manifest.json#L2) | [0.1.0](https://github.com/deretame/Breeze-plugin-baozimh/blob/7cc92155c309ddce7f03af525fe372c112b37178/package.json#L3) · 7cc92155 | [npm 0.1.0](https://registry.npmjs.org/breeze-plugin-baozimh/0.1.0) 的 tgz，GitHub latest 本次返回 404 | `cc7726cc746e0b902a202acda61f9f894bf843419ff5bfd2afbebb9619e12b3f` |
| [拷贝漫画 Copy4000](https://github.com/k623615746/Breeze-plugin-copy4000/blob/7574f07efb0d8207550433b2fd96c467eef0033b/manifest.json#L2) | [0.1.4](https://github.com/k623615746/Breeze-plugin-copy4000/blob/7574f07efb0d8207550433b2fd96c467eef0033b/package.json#L3) · 7574f07e | [GitHub 0.1.4](https://github.com/k623615746/Breeze-plugin-copy4000/releases/tag/0.1.4) 的 bundle.cjs，34,632 字节，未设 npmName | `28f0c6c904401fdd57ea4ef2774e18e891d21526ef03cc33b47c8eeb3ae909a9` |
| [再漫画](https://github.com/deretame/Breeze-plugin-zaiManHuan/blob/9fd1747a4a3343c2b88a160c5d5e3346a7ee4fd4/manifest.json#L2) | [0.1.0](https://github.com/deretame/Breeze-plugin-zaiManHuan/blob/9fd1747a4a3343c2b88a160c5d5e3346a7ee4fd4/package.json#L3) · 9fd1747a | [npm 0.1.0](https://registry.npmjs.org/breeze-plugin-zai-man-hua/0.1.0) 的 tgz。GitHub latest 本次为 [v0.0.4](https://github.com/deretame/Breeze-plugin-zaiManHuan/releases/tag/v0.0.4)，不可自动回退 | `42ec76c96a3b1a64718a048206ab56fdd1213a7ddb21dcd6342faac9abc45b76` |

两份 tgz 与 npm 元数据的 SHA-512 一致，Copy4000 普通脚本与 GitHub 资产大小和 SHA-256 一致，压缩附件 .br 两次超时，未校验。三个普通脚本均检出对应 UUID 和搜索、章节、图片函数名。摘要用于定位文件，不能证明可信、实现等价或运行成功。未执行插件、上游测试或构建脚本，未访问漫画站点、账号、图片或真实作品。

## 2. 包子漫画普通版 · 先验证章节身份

- **入口**。[搜索](https://github.com/deretame/Breeze-plugin-baozimh/blob/7cc92155c309ddce7f03af525fe372c112b37178/src/baozimh-core.ts#L472)从 HTML 提取作品 slug，[卡片解析](https://github.com/deretame/Breeze-plugin-baozimh/blob/7cc92155c309ddce7f03af525fe372c112b37178/src/baozimh-core.ts#L173)按 slug 去重。搜索总数使用分页数和当前页长度估计。[作品 ID 清洗](https://github.com/deretame/Breeze-plugin-baozimh/blob/7cc92155c309ddce7f03af525fe372c112b37178/src/baozimh-core.ts#L159)可丢弃 URL 的主机部分，微光必须先核对来源和路径，不能靠路径相同判定来源。
- **目录**。[详情](https://github.com/deretame/Breeze-plugin-baozimh/blob/7cc92155c309ddce7f03af525fe372c112b37178/src/baozimh-core.ts#L504)先从[作品页](https://github.com/deretame/Breeze-plugin-baozimh/blob/7cc92155c309ddce7f03af525fe372c112b37178/src/baozimh-core.ts#L237)取得 mid，再查目录 JSON。[章节转换](https://github.com/deretame/Breeze-plugin-baozimh/blob/7cc92155c309ddce7f03af525fe372c112b37178/src/baozimh-core.ts#L280)跳过缺 ID 项，缺少顺序时归零，按 order 排序。[摘要](https://github.com/deretame/Breeze-plugin-baozimh/blob/7cc92155c309ddce7f03af525fe372c112b37178/src/baozimh-core.ts#L434)把章节 ID 用作 requestId 和存储 ID，却用 order 字符串做 logicalKey。微光需分开作品 slug、mid 和章节 ID。目录重排后，不能把序号当作旧章节身份。
- **易错例**。[查找函数](https://github.com/deretame/Breeze-plugin-baozimh/blob/7cc92155c309ddce7f03af525fe372c112b37178/src/baozimh-core.ts#L450)在一次 find 中同时比较 ID、slug 和顺序键，未命中取第一项。前一话 ID 为 A、顺序为 2，后一话 ID 为字符串 2 时，指定 ID 2 可能先命中 A。适配器要先全目录精确匹配唯一章节 ID，再核对返回身份。不存在或冲突则停止。只检查非空无法发现错章。
- **页序与传输**。[取章节](https://github.com/deretame/Breeze-plugin-baozimh/blob/7cc92155c309ddce7f03af525fe372c112b37178/src/baozimh-core.ts#L588)重新加载详情，取清单后[按来源顺序排序](https://github.com/deretame/Breeze-plugin-baozimh/blob/7cc92155c309ddce7f03af525fe372c112b37178/src/baozimh-core.ts#L375)，[页 ID](https://github.com/deretame/Breeze-plugin-baozimh/blob/7cc92155c309ddce7f03af525fe372c112b37178/src/baozimh-core.ts#L462)随后从 1 重新生成。清单解析是特有依赖，通用宿主只消费获准的规范页数据。上游已重新编号时不能反推原始缺口。[图片入口](https://github.com/deretame/Breeze-plugin-baozimh/blob/7cc92155c309ddce7f03af525fe372c112b37178/src/baozimh-core.ts#L658)走[二进制请求](https://github.com/deretame/Breeze-plugin-baozimh/blob/7cc92155c309ddce7f03af525fe372c112b37178/src/baozimh-core.ts#L115)，跟随重定向，错误中可带地址。宿主逐跳审查、限制响应大小、检查真实图片并脱敏。导出表未见 init 或下载并发声明，默认单请求。

**复用决定**。适合先用自有 HTML 和 JSON 模拟三段映射，无需账号模块。若走原包兼容路线，单独验 BreezeHtml.load 的选择器、属性和遍历语义。仅搜索成功不能推断目录 API、页清单解析或图片主机可用。来源缺少可授权的清单时只保留本地导入实验。

## 3. Copy4000 · 目录和缓存的边界

- **搜索与目录**。[搜索](https://github.com/k623615746/Breeze-plugin-copy4000/blob/7574f07efb0d8207550433b2fd96c467eef0033b/src/index.ts#L250)用偏移量分页，[列表映射](https://github.com/k623615746/Breeze-plugin-copy4000/blob/7574f07efb0d8207550433b2fd96c467eef0033b/src/index.ts#L120)要求可识别的 path_word。[详情](https://github.com/k623615746/Breeze-plugin-copy4000/blob/7574f07efb0d8207550433b2fd96c467eef0033b/src/index.ts#L282)按组加载，[分组汇总](https://github.com/k623615746/Breeze-plugin-copy4000/blob/7574f07efb0d8207550433b2fd96c467eef0033b/src/index.ts#L202)保存组键，章节 UUID 同时作为[四种 ID](https://github.com/k623615746/Breeze-plugin-copy4000/blob/7574f07efb0d8207550433b2fd96c467eef0033b/src/index.ts#L217)，展示顺序是扁平化后的索引。微光保存原始组键和章 UUID，组名、标题与显示次序只用于展示。
- **分页上限**。[每组最多八轮](https://github.com/k623615746/Breeze-plugin-copy4000/blob/7574f07efb0d8207550433b2fd96c467eef0033b/src/index.ts#L175)，[请求页长 500](https://github.com/k623615746/Breeze-plugin-copy4000/blob/7574f07efb0d8207550433b2fd96c467eef0033b/src/config.ts#L67)。在每轮返回 500 条时，第 4001 条不会被读取。短页也会触发提前结束，缺 UUID 的条目被丢弃。若返回总数大于唯一有效条数，明确标记目录不完整，禁止把当前列表标为全选全书。保留已核实的单话选择。
- **指定话与图像**。[内容缓存与页映射](https://github.com/k623615746/Breeze-plugin-copy4000/blob/7574f07efb0d8207550433b2fd96c467eef0033b/src/index.ts#L376)按作品和章节读取内容，按数组位置编号，空 URL 被过滤，文件名预设 jpg。[目录匹配失败](https://github.com/k623615746/Breeze-plugin-copy4000/blob/7574f07efb0d8207550433b2fd96c467eef0033b/src/index.ts#L407)仍可用请求 ID 构造摘要。因此相等的返回 ID 不足以证明目录存在该话，需独立验证分组和目录成员。不要假设缓存一定按[声明的时长](https://github.com/k623615746/Breeze-plugin-copy4000/blob/7574f07efb0d8207550433b2fd96c467eef0033b/src/config.ts#L68)过期，[缓存写入](https://github.com/k623615746/Breeze-plugin-copy4000/blob/7574f07efb0d8207550433b2fd96c467eef0033b/src/index.ts#L136)未传该参数。恢复前复核清单，扩展名按验证后的字节类型决定。
- **运行时**。[图片入口](https://github.com/k623615746/Breeze-plugin-copy4000/blob/7574f07efb0d8207550433b2fd96c467eef0033b/src/index.ts#L484)有请求前任务组取消检查，已取消可回空字节。还依赖请求上下文、超时和二进制能力。[并发建议为 4](https://github.com/k623615746/Breeze-plugin-copy4000/blob/7574f07efb0d8207550433b2fd96c467eef0033b/src/index.ts#L516)，原拷贝漫画为 1。微光初始仍串行，后续按每源、设备和用户预算取小，取消中空结果不能当成功或自动重试。
- **隔离**。[初始化](https://github.com/k623615746/Breeze-plugin-copy4000/blob/7574f07efb0d8207550433b2fd96c467eef0033b/src/index.ts#L1206)会解析网络目标，[目标选择](https://github.com/k623615746/Breeze-plugin-copy4000/blob/7574f07efb0d8207550433b2fd96c467eef0033b/src/domain.ts#L521)涉及动态探测和持久化状态，[请求重试](https://github.com/k623615746/Breeze-plugin-copy4000/blob/7574f07efb0d8207550433b2fd96c467eef0033b/src/api.ts#L69)可能更换目标。微光只允许经审查的固定目标，禁用自动发现和跨目标转发凭据。不能完全约束外发时停止原包实验。清单浏览期间不运行 init。

**复用决定**。优先借鉴分组与分页模型。[上游 smoke](https://github.com/k623615746/Breeze-plugin-copy4000/blob/7574f07efb0d8207550433b2fd96c467eef0033b/test/smoke.mjs#L49)检查目录顺序唯一、首话阅读快照和第一张 JPEG。独立重写这些断言时，改测显式选择的非首话、下载接口 getChapter、最后一页、缺口和错误格式，不能照此判整话通过。

## 4. 再漫画 · 先隔离账号和图片请求

- **目录顺序**。[搜索映射](https://github.com/deretame/Breeze-plugin-zaiManHuan/blob/9fd1747a4a3343c2b88a160c5d5e3346a7ee4fd4/src/index.ts#L1138)把特定前缀的数字作品 ID 归一。[详情](https://github.com/deretame/Breeze-plugin-zaiManHuan/blob/9fd1747a4a3343c2b88a160c5d5e3346a7ee4fd4/src/index.ts#L2289)还查收藏与评论，下载最小接口可省略。分组先反转再扁平化，[最终 order](https://github.com/deretame/Breeze-plugin-zaiManHuan/blob/9fd1747a4a3343c2b88a160c5d5e3346a7ee4fd4/src/index.ts#L2338)按总数倒计。按 order 升序才能保持原组顺序且反转组内新旧次序。不要再按标题排序。原始组只有展示名时，无法证明跨版本分组一致就要求重选。
- **下载与阅读路径不同**。[getChapter](https://github.com/deretame/Breeze-plugin-zaiManHuan/blob/9fd1747a4a3343c2b88a160c5d5e3346a7ee4fd4/src/index.ts#L2431)要求显式章 ID，优先采用章节响应的 ID。补查详情失败仍可返回。阅读侧才调用[含首项回退的选择函数](https://github.com/deretame/Breeze-plugin-zaiManHuan/blob/9fd1747a4a3343c2b88a160c5d5e3346a7ee4fd4/src/index.ts#L2151)，见[调用位置](https://github.com/deretame/Breeze-plugin-zaiManHuan/blob/9fd1747a4a3343c2b88a160c5d5e3346a7ee4fd4/src/index.ts#L2530)。微光仅走下载契约，校验请求与返回 ID，缓存目录不可靠时停止。
- **权限与页数**。[章节数据](https://github.com/deretame/Breeze-plugin-zaiManHuan/blob/9fd1747a4a3343c2b88a160c5d5e3346a7ee4fd4/src/index.ts#L2192)优先非空高清数组，随后才用普通数组。可读状态、是否收费和下载许可分别判断。无权或空列表时存在尝试使用已存凭据的分支。[清单输出](https://github.com/deretame/Breeze-plugin-zaiManHuan/blob/9fd1747a4a3343c2b88a160c5d5e3346a7ee4fd4/src/index.ts#L2250)先去空项，[页编号](https://github.com/deretame/Breeze-plugin-zaiManHuan/blob/9fd1747a4a3343c2b88a160c5d5e3346a7ee4fd4/src/index.ts#L2461)随后重建。高清数组含空项时不能悄悄拼接普通图补齐。若只看得到处理后的结果，回执只能证明清单内已完成。
- **账号边界**。[初始化](https://github.com/deretame/Breeze-plugin-zaiManHuan/blob/9fd1747a4a3343c2b88a160c5d5e3346a7ee4fd4/src/index.ts#L2644)检测已存账号后可能自动登录并调度签到。[默认头](https://github.com/deretame/Breeze-plugin-zaiManHuan/blob/9fd1747a4a3343c2b88a160c5d5e3346a7ee4fd4/src/index.ts#L894)可能包含令牌，[取图](https://github.com/deretame/Breeze-plugin-zaiManHuan/blob/9fd1747a4a3343c2b88a160c5d5e3346a7ee4fd4/src/index.ts#L2582)沿用此默认头。[实际传输](https://github.com/deretame/Breeze-plugin-zaiManHuan/blob/9fd1747a4a3343c2b88a160c5d5e3346a7ee4fd4/src/api.ts#L169)经 wretch，锁定[3.0.9](https://github.com/deretame/Breeze-plugin-zaiManHuan/blob/9fd1747a4a3343c2b88a160c5d5e3346a7ee4fd4/pnpm-lock.yaml#L1069)。请求计时器在取得响应后、读取完整字节前清理。宿主须独立约束慢响应体和取消。这里是静态风险，未观察到真实凭据外发。

**复用决定**。可复用分组顺序和错误分类的设计。先模拟无凭据模式，拒绝自动登录、签到和账号写入。图片请求另建最小头集合，不继承 API 令牌或设备标识。异常不得透传源站原文。若来源必须依赖无法隔离的账号能力，暂停该源。

## 5. 新 AI 直接可用的离线反例

下面是后续测试设计，当前未执行。M01 沿用 C01–C12，适用时扩成子例。需要 HTTP、脚本或计时器的场景放 M05，由自有脚本、虚拟时钟和假传输处理。两端断言相同决策，禁止把已归一的页码当作独立完整性证据。

| 编号 | 合成输入 | 必须断言 |
| --- | --- | --- |
| C02-B | 包子 A 的 order 为 2，B 的 ID 为字符串 2。显式选 B，分别模拟返回 A 和目录失效 | 仅精确身份可用。两种错误均为零页请求、零发布 |
| C04-C | Copy4000 同组总数 4001，8 次各 500。另测短页仍有剩余及找不到章节却回显 ID | 目录不完整，无全书成功，伪匹配不取图 |
| C04-Z | 再漫画高清页为有效、空、有效，普通页齐全。分别输入原始数组与只有两条的转换结果 | 前者明确缺页，后者无独立总数时仅标清单覆盖。禁止混画质补页 |
| C01-Z | 原始两组正篇 3、2、1 和番外 2、1 | 默认成书正篇 1、2、3 再番外 1、2。显式选话顺序优先 |
| C07-B | 包子目录重排后旧 order 对应新 ID，页数相同 | 不复用旧页。证据不足等待确认 |
| M05-C | Copy4000 缓存旧清单、换目标重试、取消回空、文件名 jpg 但字节为 PNG | 分别验证重新校验、拒绝未批准目标、取消不重试、真实类型决定文件名 |
| M05-Z | 伪造令牌哨兵，API 与图片不同主机。另模拟响应头正常但字节流停滞 | 图片头与日志无哨兵，禁止登录或签到，超时可中止且释放占用 |
| M05-X | 一个源搜索成功，另一个 403，第三个超时。成功源随后目录失败 | 分阶段报错，保留已选来源，不自动换源，不混用页回执 |

**实施顺序**。M01 先固定来源、作品、组、章、页序、清单可信度。M05 在 Windows 与 Android 使用同一份自有合成来源和宿主能力表。M06 按[国内直连验收](ROADMAP.md)对一个已获许可的候选逐阶段取证。每次交接附版本、文件摘要、已验阶段、负例结果与剩余阻塞。暂不新增生产代码、插件商店或构建依赖。
