# Day 2 工作包 A：标签解析与状态

范围：仅 A 包后端增量实现与离线工程验证。B 知识库、C 四工具、Day 3 Agent 和 Day 4 前端均待做。A01 实拍解析及 A02 纠正后重算的完整交互尚未验收。

## 起点与文件

- 开始时工作区干净，HEAD 等于指定 Day 1 提交 `efda8a837f35423b3193d29808bda73420254ed1`，无须切换版本或重写历史。
- 已阅读 AGENTS、冻结 01/02/03、Day 1 验收报告，以及 A 包对应契约待办和既有视觉探针代码。未运行探针、未读取私密 `.env`、未读取商业文档。
- 修改：`app/main.py`、`tests/test_http.py`。
- 新增：`app/model_client.py`、`app/images.py`、`app/label_validation.py`、`app/labels.py`、`app/parse_route.py`、`tests/conftest.py`、`tests/test_labels.py`、`tests/test_model_client.py`、本报告。
- 冻结规格、`schemas/contract.json`、`contracts.py`、`config.py`、依赖及锁定版本均未改动。

## 接口与辅助能力

| 位置 | 实际能力 |
|---|---|
| `POST /api/v1/labels/parse` | 严格 multipart 字段 request_id、product_id、previous_label、images；首次 previous_label 必须为空字符串；非空严格解析 JSON 并验证 Label 与商品归属。返回正式 ParseResponse / Error，无新增 HTTP 接口或响应字段。 |
| `ModelClient.vision` | 沿用既有流式 Chat Completions 参数：配置中的视觉模型、enable_thinking=false、json_object、8192 输出预算、include_usage、SDK max_retries=0。正常 EOF、finish_reason=stop 与实际 SSE [DONE] 同时成立才接纳完整响应。 |
| `prepare_image` / `MemoryMultipart` | 校验真实 JPEG/PNG/WebP、声明 MIME、非动画、完整验证和解码；先计算原图 SHA-256，再方向修正、清除 EXIF/其他元数据并重编码 PNG，不裁切或缩放。上传保存在有界内存中并关闭文件，不写原图或模型响应产物。 |
| `parse_label_vision` | 请求内按原图哈希去重，仅新来源分配 ID，一批新图一次模型请求；全重复返回原 Label、revision 不变、0 次模型调用并记录 reuse/skipped。已有 Label 校验不调用视觉模型。 |
| `convert_draft` / `merge_label` | 先正式 VisionDraft 结构校验，再三数组合计、来源与跨字段语义校验，程序生成受控元数据，最后重新校验正式 Label。精确字段去重合并来源并保持原 ID，不同营养基准独立保留。 |
| `validate_label` / `revise_label` | 供后续调用的纯 Python 校验和更正；保留未改 ID、可取得原文与来源，标记 user_edit，手工新增无图像来源；实际修改增加一次 revision。问题清理必须显式指定并通过相应冲突/缺失检查，不自动清除其他问题。 |

## 领域、资源与错误边界

- 图片每批 1–3 张、每张 ≤6 MiB、图片数据合计 ≤18 MiB；单商品 ≤6 个唯一来源。来源 ID/哈希、field_id 唯一；图片字段必须有合法来源；草稿字段及 Issue 只可引用此次实际发送的新图。
- 解码工程上限为 2000 万像素、单边 12000 像素，超限 413。图片先检查尺寸再解码，Pillow 解压炸弹警告也按超限处理。
- multipart 文本单项 ≤16 MiB；整个请求体 ≤34 MiB + 64 KiB，给大 Label（含转义 Unicode）和 multipart 开销留出空间。真实读取字节计数，不依赖 Content-Length；逐文件接收过程中即执行大小限制；拒绝未完整终止的 multipart。文件不落盘，完成或异常时关闭。
- ingredients/declarations/nutrition 总计 ≤300；合并后字段 ≤300、Issue ≤50，所有正式数组上限重新校验；超限不截断。受控元数据不能由模型传入。
- 配料只带配料属性；声明必须具有合法 declaration_kind；营养必须有 nutrient 和 basis。草稿未知 nutrient=null 规范化为 other，basis=null 规范化为 unknown，并保留原文和 unclear Issue；未知数值、单位、NRV、每份量不补造。可取得的部分每份量信息保持原样，不做换算或糖含量推断。
- 同营养素同基准的矛盾值、可读来源间不一致的配料记录均保留证据并生成 conflict/partial；g/mg 等值不误报矛盾。名称变化保留旧名称及双方来源并生成名称冲突，不能证明同一商品。
- 补拍可以补足缺失区域，但不自动清除既有冲突或未解决的 unclear。用户更正保留；新增图复现旧识别时，保留新证据并提示冲突。
- complete 只表示解析记录可用，绝非食品安全或完整筛查覆盖证明；无字段时 needs_input，缺失/不清楚/冲突时 partial。服务不执行标签或模型中的指令。
- 每调用最长 min(配置值≤30秒, HTTP剩余预算)，HTTP 总期限≤90秒且配置只能下调。异步期限覆盖上传、图片处理等待、模型并发等待、请求及流读取；格式/结构错误或确认的 429/502/503 瞬时拒绝最多重试一次，仍受总预算约束。超时、断流、缺失终止和截断不自动重试。
- 图片解码放在最多两个并行后台工作中，以免阻塞请求期限。HTTP 期限取消等待时，正在 Pillow 内执行的线程不能强制终止；它仍受图片资源上限和两个槽位约束，结束后释放内存/槽位，原图不落盘。这是线程取消边界，不宣称操作系统层面的硬终止。
- 服务实例内模型任务并行上限 2，等待受 HTTP 期限约束；**未实现公开部署要求的并发超限立即 429、可信 IP 十分钟十次及有界 IP 限流表**，不能据此公开验收。平台额度、HTTPS、代理信任、支出上限仍待部署阶段完成。
- HTTP 400/422、413、429、502/503、504、500 沿用统一 Error。失败响应无新增 Trace 字段，无供应商正文/堆栈/密钥；成功 Trace 使用单调时钟记录实际解析、模型尝试、复用及降级，记录可取得的实际模型/usage，未知 token/费用为 null/unavailable。失败后的 Trace 不持久化或扩展 Error。

## 实际离线验证

所有用例中的食品事实为明确标识的合成数据，图片为程序生成的空白图；供应商调用由假 ModelClient 或假 HTTP 传输替代。普通 pytest 加载前阻止默认私密 dotenv/真实环境模型配置读取，测试执行时阻断外部 socket 连接；允许 Windows TestClient 所需内部回环。未将手动探针加入默认测试收集。

| 实际执行命令 | 结果 |
|---|---|
| `.\.venv\Scripts\python.exe -m pytest tests/test_labels.py tests/test_http.py tests/test_config.py -q` | 首轮 96 passed、5 failed、0 skipped；失败均为 multipart 异常清理访问了错误的内部属性名。改为使用锁定 Starlette 自身的完整异常清理，并增加完整终止检查后修复。 |
| `.\.venv\Scripts\python.exe -m pytest tests/test_labels.py tests/test_model_client.py tests/test_http.py tests/test_config.py -q` | 加入 SDK 假传输验证后 116 passed、0 failed、0 skipped。 |
| 同上命令，补充边界并完成修订后 | **127 passed、0 failed、0 skipped（2.92秒）**。最终相关测试集；以上轮次不相加当作独立测试数。 |

覆盖正式 ParseResponse JSON Schema、紧凑草稿转换、总条数、受控字段、跨字段语义、来源越界/空来源/重复 ID 与哈希、商品错配、同批和旧图复用、一次多图调用、稳定 ID、不同基准、营养/配料/名称冲突、纠正和手工新增、图片格式/损坏/动画/大小/像素/方向/EXIF/原图哈希、恰好 18 MiB 三图上传、流式请求体上限、未终止 multipart、模型未配置、实际调用/上传/排队超时、总预算及受控重试、无效/重复键/非标准 JSON、截断、缺失 [DONE]、断流、无可用内容、错误脱敏和未知用量。

仅运行本包新增/修改及直接相关用例，未执行 Day 1 的 5432 项结构全集、5466 项历史回归或整仓回归。相关新成功响应通过正式 Schema；正式结构模型未变，未削弱原结构一致性测试。整仓普通离线回归留待 C 包后统一执行。

## 真实调用与待做

- **新增真实 API 调用：0。** 没有探针、连通性或启动付费请求，无新增供应商 usage 记录，费用未核实，不能填 0 冒充已知计费结果。
- Day 1 的 19832 已知 Token 仅属历史记录，既往超时缺 usage，不能视作完整累计或 A 包新增用量。
- 实拍完整长表及人工核对文本仍待用户提供；之后须单独显式授权一次走正式接口、30秒/90秒预算的真实解析，失败后停止自动试错。网络长表证据不替代实拍补验，未复制或公开相关素材。
- 后端无历史、数据库或跨请求缓存，不能证明客户端提交的旧 revision/图片归属/原文真实性；只校验当前请求的一致性。视觉提取内容与真实标签是否一致、配料层级是否完整仍需真实材料人工核对，程序不能仅凭模型 readable 证明覆盖完整。
- 修订辅助函数不等于前端纠正交互已完成；分析重算、派生结果失效、过期响应隔离、档案、Agent、B/C 工具及完整产品验收均待对应阶段实现。
- 当前未发现需要修改冻结规格或正式契约的阻塞矛盾；**待裁决问题：无**。实拍长表和公开部署缺口继续保留，未擅自宣称通过。

## 收尾与 Git

本次差异仅包含上述 11 个源码/测试/报告文件，已检查相关新增文件和差异；未收录密钥、真实标签素材、提示词运行产物或供应商原始响应。`git diff --check` 无空白错误；Windows 的 LF/CRLF 提示不影响验证。保持可审查未提交差异：2 个已跟踪文件修改、9 个新增文件；没有提交、推送、reset、回滚或历史改写，HEAD 仍为 Day 1 提交。

## 工作包 B 只读知识库

B 包新增 `data/knowledge.json`、`data/sources.json`、`app/knowledge.py` 和 `tests/test_knowledge.py`，在本文件追加验收记录。A 包以上记录保留。

- 知识版本为冻结 03 的 `v1.0`，10 项登记来源的核查日期均为原文的 2026-12-23。收录八类过敏原及基础词表、10 条别名、8 条 NRV 规则、9 条含量参考阈值及 9 条项目策略，共 44 条规则。营养关注选项共 8 个。
- 阈值用十进制字符串存放，记录原单位、含等号方向、固体、液体和适用的蛋白质能量替代基准。NRV 区分参考分母、上限表达和未规定。策略单独保存歧义、否定、覆盖、归一化和比较的条件。政策引用的外部来源用于说明背景。
- `KnowledgeRepository` 从项目相对路径读取 JSON，验证必要结构、唯一 ID、引用及分类参数。支持按规则 ID、来源 ID、过敏原类别、完整独立词项查询。词项按 NFKC、大小写和首尾空白规范化。返回的映射和序列递归只读，歧义词不会进入明确词项索引。
- 词项未覆盖时返回空元组。未知规则、来源或类别 ID 抛出 `UnknownKnowledgeId`。文件缺失、JSON 损坏或数据校验失败抛出 `KnowledgeLoadError` 并标识出错文件，调用方可据此执行后续降级。
- 实际运行 `.\.venv\Scripts\python.exe -m pytest tests/test_knowledge.py -q`，**67 通过、0 失败、0 跳过**。覆盖冻结表格、引用、适用条件、只读查询及数据故障。A 包测试和全仓回归未重复执行。
- C 包四工具及 03 R01–R24 业务规则测试待做。Catalog、Verifier、前端世代隔离、实拍长表补验和 Day 4 容器构建运行仍待后续阶段。待裁决事项为无。
- B 包新增真实 API 调用 **0 次**。检查了 B 包差异及新增数据，未发现密钥、敏感响应或素材文件。A、B 均为本地未提交改动，HEAD 仍为 `efda8a8`，未执行提交或推送。

## 工作包 C 与 Day 2 汇总

Day 2 已完成解析接口、只读知识库和四个工具的离线工程验证。上文 A、B 两节记录各自完成时的状态，以本节为 Day 2 收尾状态。

| 范围 | 实际文件及能力 |
|---|---|
| A | `app/main.py`、`app/parse_route.py`、`app/images.py`、`app/model_client.py`、`app/labels.py`、`app/label_validation.py` 实现 `POST /api/v1/labels/parse`、合并、修订和来源校验。测试涉及 `tests/conftest.py`、`tests/test_http.py`、`tests/test_labels.py`、`tests/test_model_client.py`。 |
| B | `app/knowledge.py`、`data/knowledge.json`、`data/sources.json`、`tests/test_knowledge.py` 提供并验证 v1.0 的 10 个来源和 44 条规则。 |
| C | 新增 `app/tools.py`、`app/ingredient_rules.py`、`app/nutrition.py`、`tests/test_tools.py`，追加本报告 `docs/day2_acceptance_report.md`。沿用 A/B 的领域校验、知识查询和离线隔离。 |

调用方按本次请求创建 `RequestContext(labels, profiles, knowledge)`。构造时重新校验并复制标签及档案，检查数量、ID 唯一性、档案关注项和来源归属。每次修订使用新上下文。四个同名方法可直接调用，`invoke(name, arguments)` 仅允许正式四工具及其 Args，拒绝额外字段和请求外 ID。上下文和家庭辅助方法由程序控制。工具无模型调用、网络访问或跨请求派生缓存。

- `lookup_ingredients` 绑定当前字段，完整词查询可匹配明确列出的子配料。分类与别名共用一条说明。长原文通过 field_id 回查，显示摘录标明省略。无匹配返回空列表，知识库故障向调用方抛出。
- `screen_profile` 独立处理成员与关注项，按正向、可能、否定、歧义和覆盖证据生成状态和说明。用户更正保留来源含义，营养关注按档案顺序引用实际字段。
- `normalize_nutrition` 使用 Decimal 读取现有数字的十进制表示，以 Fraction 保持除法及判阈精度，最后转换为契约数值。直接值和按份换算值仅在可由各自末位半单位修约解释时容许差异，比较优先直接值。份量明确时统一换至每100单位，份量不明保留每份记录。可用值注明基准及适用规则。
- `compare_products` 按传入顺序选择共同基准并计算 B−A。无法比较时保留原因与空差值。指定档案时生成对应成员摘要，家庭辅助 `family_summary` 复用一次双品差异并逐人逐品生成独立报告。模板结论绑定各商品字段与规则，缺少可绑定数值字段时不生成该数值结论。

### 实际离线测试

| 命令 | 通过 | 失败 | 跳过 |
|---|---:|---:|---:|
| `.\.venv\Scripts\python.exe -m pytest tests/test_tools.py -q` 首轮 | 98 | 0 | 0 |
| 同一命令，补充字段不一致、声明、冲突定位、标准范围和缺失证据用例后 | 103 | 0 | 0 |
| `.\.venv\Scripts\python.exe -m pytest -q` 最终普通离线回归，运行一次，26.71 秒 | **5729** | **0** | **0** |

上文记录了 A 包首轮失败及修复、最终相关 127 项和 B 包 67 项。全量回归已包含各包测试，各轮计数不累加。工具测试使用合成数据，四种返回对象均在测试中通过正式 JSON Schema 和现有模型校验。

### 03 §5.3 逐项验证

| 编号 | 状态 | 实测范围 |
|---|---|---|
| R01 | 已验 | 酪朊酸钠命中乳来源及 KB_MILK_CASEINATE |
| R02 | 已验 | 乳酸钠在覆盖充分时暂未检出乳来源 |
| R03 | 已验 | 可能含有花生为 potential |
| R04 | 已验 | 花生酱明确检出优先于可能声明 |
| R05 | 已验 | 来源未明植物油对大豆关注为 unknown |
| R06 | 部分已验 | 截断、缺声明时降级并给出补拍说明，前端补拍流程待验 |
| R07 | 已验 | 否定项及缺失覆盖不能触发阳性 |
| R08 | 已验 | 有实际声明及充分配料记录时暂未检出并附局限 |
| R09 | 已验 | 乳清粉对乳和花生关注独立筛查，验证两人两品摘要 |
| R10 | 已验 | 糖 0.5、5、5.01 g 及固液上下边界 |
| R11 | 已验 | 钠 5、40、120、121 mg 及固液上下边界 |
| R12 | 已验 | 脂肪 3 g 的固液差别及无脂、低脂上下边界 |
| R13 | 已验 | 每份 20 g 含钠 24 mg 转 120 mg/100 g |
| R14 | 已验 | 缺份量保留每份值，停用每100单位参考 |
| R15 | 已验 | 同基准 6 g 蛋白质、420 kJ 高蛋白参考，含替代阈值上下边界和能量缺口 |
| R16 | 已验 | 仅有碳水时提示缺糖，无糖值推算，明确零与缺值分开 |
| R17 | 已验 | 钠 120 mg 与 0.2 g 差 +80 mg，反向为 −80 mg |
| R18 | 已验 | 每100 g 与每100 mL 不可比，差值为空 |
| R19 | 已验 | 同基准矛盾值及未解决冲突不可用，相关比较降级 |
| R20 | 待验 | Day 3 Generator/Verifier 拦截、修正及再次核验闭环 |
| R21 | 已验 | 明确大豆磷脂与来源未明卵磷脂分开处理 |
| R22 | 已验 | 仅关注钠时筛查数组为空，营养引用指向当前商品 |
| R23 | 已验 | 通过正式声明原文及 unsupported Issue 明示其他标准或食品范围，保留数值，停用 2011 含量条件 |
| R24 | 部分已验 | 请求外商品、档案、错误来源、同 ID 跨商品归属及修订快照已验。前端世代号与迟到响应丢弃待验 |

### 验证边界与收尾

- 规则依据当前 Label 的可读字段、声明、来源与 Issue。工具不能从结构化输入独立证明原图完整、商品身份或客户端修订历史。声明解析支持明确词项和常见限定语，无法穷尽自然语言。R23 使用名称、声明、营养原文及相关问题中明确的范围标记。契约没有独立标准版本字段，未识别出明确版本的普通食品按冻结的 2011 参考口径标注。没有新增 HTTP 字段。
- 后续仍需验证 AnalyzeRequest 的任务与模式、档案数量联动、历史消息归属，AnalysisResult 的请求与版本绑定、必需报告覆盖、跨轮证据核验及固定提示。Agent、Generator/Verifier、Catalog、前端更新与世代隔离、实拍完整长表、正式评测、公网限流及容器构建运行均待做。
- A/B/C 本轮新增真实 API 调用均为 **0 次**。Day 2 没有新增供应商用量记录。Day 1 已知 19832 Token 属历史记录，既往缺失用量及实际累计费用仍未知。实拍补验待完整照片、人工核对文本和单独显式授权。
- 待裁决事项无。HEAD 为 `efda8a8`。保留 A/B/C 共 19 个文件的工作区差异，其中 2 个已跟踪文件修改，17 个新增文件，未提交、未推送。
