# Day 3 工作包 D 阶段记录

**Day 3 真实 Label 个人分析复测通过，业务状态为 `partial`。** 正式接口 HTTP 200，Verifier 首次通过，耗时 24,218 ms，实际用量 27,093 Token，费用未知。P0 的阶段切换已在真实请求中观察到，P1 异常降级仅有离线测试证据。详见文末「Day 3 最终证据审查」。E1-09 已用于词表修订，归入开发/回归集，排除在独立盲测集之外。以下按阶段保留历史配置、失败记录和当时结论。

## 起点和改动

起点 HEAD 为 `64771c233677e25fc3b8e6513d921fb828db5ff8`（feat: implement label service and deterministic tools）。开始时 `git status --short` 无输出。仅检查当前提交及工作区。Day 2 报告的 5729 通过为历史全仓结果，本轮未重跑全仓。

已核对 AGENTS、冻结 01/02/03、Day 2 报告和相关实现。复用 contracts、Settings、统一 Error、Day 2 的模型并发槽位、流终止检查、strict_json、validate_label、KnowledgeRepository、RequestContext.invoke 和 family_summary。原有解析 Trace 辅助位于 labels.py，固定使用 program，本次在文本协议层按同一 TraceEvent 记录多种来源。未读私密配置和商业文档，未改冻结规格、正式 Schema、结构模型、依赖和 Day 2 报告。

| 文件 | 职责 |
|---|---|
| 新增 `app/agent.py` | POST 请求读入、快照、路由、必要检查与成功集合、原生调用回传、程序补齐、草稿接收 |
| 新增 `app/text_protocol.py` | 从正式 Schema 展开四工具参数，校验调用信封，管理共享预算和脱敏 Trace |
| 新增 `app/analysis_result.py` | 按当前请求顺序组装确定性报告、修订号、澄清和固定 notice，校验输出 |
| 修改 `app/main.py` | 接通 POST /api/v1/analyze，限制分析后台工作并发 |
| 修改 `app/model_client.py` | 复用流式 SDK 传输，增加文本入口、分片组装、结束校验和可取得的用量适配 |
| 修改 `app/tools.py`、`app/ingredient_rules.py` | 提供区域覆盖判断，追问按 03 §3.1 对自定义词启用保守声明检查，默认工具行为不变 |
| 新增 `tests/test_agent.py`，修改 `tests/test_http.py` | 合成协议、路由、覆盖、错误及预算测试，替换原 analyze 未实现断言 |
| 新增 `docs/day3_acceptance_report.md` | 本阶段记录 |

## 运行与发布边界

- N1/N2 仅复用已提交 Label。请求与结果同时使用正式 Draft 2020-12 和 Pydantic。商品及成员数量、唯一性、关注项、非空问题、三轮六条上限、来源、A/B 顺序、修订及报告绑定属于领域校验或按当前快照构造的约束，JSON Schema 不能独自保证这些语义。消息按相邻 user/assistant 对计轮，未配对消息各计一轮。历史作为不可信数据提供，不能改变工具的输入快照。后端不能证明问题真实意图、历史归属及新旧、图片真实性或客户端修订链。
- N3 实现原生 Function Calling。正式四工具参数展开本地引用，所有参数必填。按 index 聚合 id、name、arguments，检查结束原因和 [DONE]，整批检查调用 ID 与白名单。协议损坏受控终止。参数错误或工具失败按原 ID 返回脱敏错误。模型调用保留 assistant.tool_calls 与 role=tool，程序补齐另用 user 消息的 program_results 数据，不生成虚构调用。只有当前快照同名同参的成功结果可复用。工具失败不计入完成集合，其他可用事实保留。
- 完整任务逐品完整检索和归一化，逐人逐品筛查，双品按输入顺序比较。家庭使用既有摘要模板，成员筛查失败时仍可保留独立的通用比较。追问允许模型选工具，明确匹配当前配料名的释义仅强制对应检索，其余保守检查配料、营养及当前成员。双品追问按比较意图限定比较。术语、比较及问题涉及的营养项依赖有限表达和词表，可能漏识或多查，未实现完整语义识别。
- D 的 N5 只发布确定性工具事实、比较和成员模板、程序澄清与 03 固定提示。顶层 claims 为空，不发布模型生成的问题。暂用 partial，所有商品均无字段时用 needs_input。GenerationDraft 仅接收和结构校验。请求内保留消息、草稿、快照、必要与已完成检查、工具事实及剩余预算，供 E 接续。未建设会话、历史库或跨请求结果缓存。
- 总期限最多 90 秒，单次最多 30 秒且不超过剩余时间。共用模型槽位，覆盖请求读入、排队、调用、流读取及结果处理。SDK max_retries=0，文本不自动重试。最多两轮、16 个模型工具调用，D 最多三次文本尝试，第四次额度留给 E 的一次修正，不能重置总期限。后台同步工作最多两个，取消等待不能强杀已进入线程的工作，结束才释放槽位。未实现公网 IP 限流和并发超限立即 429。
- Trace 用单调时钟，标明 model/program、执行、复用、失败与预算中止。工具摘要仅使用 A/B、成员序号、检索范围等。模型 ID 和可用 usage 来自响应，未知费用和币种保留 null/unavailable，显式零单独处理。失败事件仅在请求内可检查，测试通过合成观察器核查，Error 不增加 trace。不持久化输入、原始响应、推理或失败记录。

## 实际离线验证

沿用 tests/conftest.py 隔离真实配置与外网。商品、对话、模型、调用、费用、用量及延时场景均为合成测试，耗时来自本机测试运行。假 HTTP 传输经过锁定 SDK 和生产适配代码。各轮有重叠，不累加。

| 实际命令 | 通过 | 失败 | 跳过 | 说明 |
|---|---:|---:|---:|---|
| `.\.venv\Scripts\python.exe -m pytest tests/test_agent.py tests/test_http.py tests/test_model_client.py tests/test_tools.py -q --tb=short` | 191 | 0 | 0 | 首轮 4.44 秒 |
| `.\.venv\Scripts\python.exe -m pytest tests/test_agent.py -k "native or wire or timeout or no_config" -q --tb=short` | 10 | 0 | 0 | 新增传输测试，51 项未选中，2.30 秒 |
| `.\.venv\Scripts\python.exe -m pytest tests/test_agent.py tests/test_http.py tests/test_model_client.py tests/test_tools.py tests/test_labels.py -q --tb=short` | **287** | **0** | **0** | 最终相关集 5.47 秒，包含共享视觉适配与标签回归 |

本轮无 pytest 失败。差异审查发现家庭筛查缺项可能隐藏独立比较，已保留通用差异并补测五成员单项失败。另补测比较顺序纠正、缺失营养项定位、历史轮数、截断时用量、零费用及重复 SSE 键。离线协议已验证并行分片、第二轮调用、对应 ID 与结果进入后续请求、模型遗漏补齐、执行与复用区分、异常终止、排队及请求超时、两轮和 16 次边界、四次共享预算与修正预留。预算测试使用合成入口，未实现 E 修正流程。整仓回归留到 E 完成后。

## 规则衔接与待验

| 项目 | 已有与新增证据 | 尚待验证 |
|---|---|---|
| R06 | Day 2 已验证截断、缺声明时 unknown 和补拍说明。D 验证当前商品配料表、致敏声明、营养区域的 Clarification 和独立事实保留 | 前端补拍、回填及真实图片复验 |
| R24 | Day 2 已验证请求外 ID、来源归属、跨商品同 ID、修订快照。D 验证请求标识、任务模式、商品顺序、逐品版本、纠正重算和旧回答隔离 | E 核验生成证据的字段归属、当前修订、规则适用与语义。前端世代号及迟到响应丢弃 |
| R20 | D 已验证即使结构合法也不发布未核验的模型说明 | E 完成 Generator/Verifier、无依据断言拦截、一次修正、再核验与失败降级，未闭环 |

新增真实 API 请求 **0 次**，无新增供应商 Token 记录，费用未知。未执行探针、连通性测试或付费请求。真实供应商对本次流式四工具、自动选择、补齐反馈和生成路径的联调未验。实拍长表与真实解析须等用户提供实拍材料、人工核对文本并显式安排。届时逐次记录多个 API 请求，解析不通过即停止依赖分析，不自动批量重跑。

已审查本包差异，`git diff --check` 无空白错误。保留本地未提交、未推送状态。当前未发现需修改冻结条款的阻塞冲突，待裁决项无。停止等待阶段检查。

## 工作包 E 阶段记录

本节接续已审查的 D 包，D 包记录保留为当时状态。当前后端已有 N4 的生成、确定性核验、一次修正与降级路径，以下为离线工程证据。完整产品、真实供应商与课程阶段验收仍由总工程师另行检查。

### 基础、文件与本轮范围

从 D 包未提交的 10 个文件继续，HEAD 仍为 `64771c233677e25fc3b8e6513d921fb828db5ff8`。已重新核对 AGENTS、01 §3.4–3.6、02 §4/7/8、03 §3–5、D 记录以及工具、协议、报告与测试。E 只涉及以下文件。

| 文件 | E 包增量 |
|---|---|
| `app/verifier.py`（新增） | 检查工具返回覆盖，按当前快照构造允许的说明和澄清，严格解析草稿、核对证据与语义、记录两次核验 |
| `app/agent.py` | 交给模型当前可选证据和表述，衔接首次核验、一次定向修正及失败降级 |
| `app/analysis_result.py` | 拆分确定性报告构建与最终发布，按实际结果计算状态并合并已核验问题 |
| `app/tools.py` | 以请求局部的独立副本比对标签、修订、来源、字段及档案快照 |
| `tests/test_verifier.py`（新增） | 合成正反例、修正、降级、预算及假 HTTP 流式协议测试 |
| `tests/test_agent.py` | 保留原生回传断言，增加对后续生成候选消息的校验 |
| `docs/day3_acceptance_report.md` | 追加本节 |

未改冻结文件、正式 Schema、依赖、前端、部署或评测。沿用 D 的模型适配与共享预算，未新增审查模型或工具。

### 核验、修正与发布

1. 按实际成功的调用检查配料字段、营养字段、逐人逐品关注项、营养引用及比较行覆盖。工具返回缺行也记失败。模型只提交 GenerationDraft，产品报告、成员报告、差异和比较模板均来自已有程序。
2. 生成采用受限选择。服务端从当前工具事实生成候选，模型按问题选取并排序。逐条核对当前商品、字段、规则及其与完整表述的组合。核验涵盖配料独立词、来源说明、用户录入标识、营养数值及单位和基准、成员筛查状态与限制、比较方向及差值。引用为空、错属、额外捆绑、规则不适用、伪造数字和非候选自由文字均不放行。问题须匹配实际缺口、商品、区域与受控问法。程序保留未被覆盖的必要澄清和 03 固定 notice。
3. 首次失败将错误类别及允许证据交回同一消息上下文，最多一次无工具修正。修正经相同流程重新核验。缺少必要确定性检查时直接降级，语言模型不能补出工具事实。再次失败仅保留核验通过的条目和确定性结果。修正请求失败或单次超时且仍在总期限内，保留首次可验证部分。总期限用尽按 D 的统一超时 Error 处理。
4. 所有标签均无字段时为 needs_input。存在核验降级、工具失败、缺项、待澄清、无法判断或不可比较等情况为 partial。释义无规则依据或追问没有可发布说明也保守标 partial。其余检查及当前信息齐备时可为 complete，含成功修正的情况。完整分析可以只使用齐备的确定性报告，complete 不代表食用保证。
5. Trace 记录 verify、实际 correct 尝试、收到修正后的 reverify 和必要时的 verified_only。错误详情只含固定类别或缺项数。超时、预算耗尽与违规重启工具调用分别记录，未收到修正时不虚构再次核验。继续使用总期限、模型并发槽位、两轮工具、16 个模型工具调用和总计 4 次文本请求上限。

### 实际验证结果

普通 pytest 沿用 conftest 的私密配置隔离和外网阻断。全部食品事实、对话、供应商响应、用量和延时场景均为合成夹具。表中秒数为本机测试耗时。各轮重叠，不累计。

| 命令及轮次 | 通过 | 失败 | 跳过 | 耗时 |
|---|---:|---:|---:|---:|
| `.\.venv\Scripts\python.exe -m pytest tests/test_verifier.py tests/test_agent.py -q --tb=short` 首轮 | 93 | 0 | 0 | 4.36 秒 |
| 同一命令，增加比较覆盖检查、同名不同来源、差值方向和释义用例后 | 96 | 0 | 0 | 3.86 秒 |
| `.\.venv\Scripts\python.exe -m pytest -q` 唯一一次普通全仓回归 | **5825** | **0** | **0** | **15.79 秒** |

本包无 pytest 失败，未单独重跑 D 的 287 项。成功响应经现有 Pydantic 和正式 Draft 2020-12 校验。跨字段绑定、必要集合及语义属于程序领域核验。

- **R20 后端离线已验。** 合成保证性、医疗、无依据配料、假规则、真但不适用规则、错数值/单位/基准/成员状态均被拦截。假 HTTP 在两轮原生工具后第 3 次收到非法草稿，第 4 次无工具修正并通过，返回有据 Claim 和 complete。重复错误、空修正、单次超时、合成预算耗尽、修正时越权请求工具均未启动新循环，保留工具事实并降级。混合草稿可保留合法条目。
- **R24 后端生成证据部分离线已验。** 覆盖两商品同字段 ID、同名不同来源及基准、用户修订保留原 ID 后旧数值被拒、新值与更正标识通过、历史回答不能覆盖当前快照。前端世代号及迟到响应丢弃仍待验。
- **R06 后端分析澄清离线已验。** 截断、缺声明时保留 unknown 和必要区域问题。错商品、错区域及医疗式问题被拒，合法修正问题可替换同区域问法。释义任务不因无关营养缺失被阻断。前端补拍、回填和实拍复验待做。

### 能力限制、用量与收尾

核验依赖已有确定性工具、有限知识词表和受控模板，不能理解任意自然语言。语义相近的自由改写也可能被拒。生成上下文每次最多展示 20 条候选说明，未展示的事实仍保留在结构化报告。模型的选取与排序未做真实质量评测。程序核对当前快照与事实一致性，不能独立证明原图内容、提交前的修订链或问题意图。EvidenceRef 无 revision 字段，旧内容若与当前可证实的文本和引用完全一致，无法辨认其产生时间。

E 新增真实 API 请求 **0 次**，新增供应商 Token 无记录，费用未知。未调用真实模型、探针或连通性检查。实拍长表、人工核对、真实多请求联调、前端、公网限流与正式评测仍待另行安排。无阻塞规格冲突或待裁决项。已执行 `git diff --check`，无空白错误。未提交、未推送，停止等待总工程师检查。

## Day 3 首次实拍长表联调失败与只读排查

本节记录 D/E 离线阶段之后由用户手动执行的首次真实解析，保留前述阶段用量口径与历史结论。实拍长表解析未通过，依赖它的个人分析、原生工具回传和候选顺序均未实测。等待总工程师裁决。

### 失败证据与时间线

- 原记录位于仓库外 `LabelGuard_samples/day3_long_label_01/probe_outputs/228a789b77fa48159db480aad874c979/parse.evidence.json`，相对项目父目录。原件保留，SHA-256 为 `78f5baac55c452299dd3a19258357b2e29441cf6963c40049e10b4c0b7f41abb`。
- 2026-12-24 02:44:45.701721 UTC 启动。正式解析入口调用 1 次，视觉传输尝试 1 次，`transport_started=true`、`provider_http=200`、`adapter_status=interrupted`、`elapsed_ms=30016`。外层 `api_ms=32062`、`api_http=504`、`error=timeout`。未见第二次尝试或可复用的解析文件。实际响应模型、Token、费用均未知，不能按零计算。这次只读排查新增真实请求 **0 次**。
- `tests/probes/day3_live.py` 的 inbound 在 HTTP 响应钩子记录状态码。锁定 httpx2 在返回流式响应、消费完整正文之前调用该钩子。200 证明收到响应头，无法证明到达首个非空正文、完整 JSON、正常终止或用量块。
- `app/labels.py` 的 parse_label_vision 从调用 vision 前开始限时，`app/model_client.py` 的 _chat 内另有同预算超时。Observer 先把状态设为 interrupted，仅在正常返回或捕获 ModelFailure 时更新。外层期限先到、内部等待被取消时可留下本次组合，已读分片上的模型与 usage 也可能没有传到观察器。interrupted 本身不能证明供应商断流。
- 适配器测量约 30.016 秒，与单次 30 秒期限及取消清理相符。正式请求总时长与适配器相差约 2.046 秒，包括上传解析、图片准备、等待、适配器外的准备和返回处理等，不能全部归给 PNG 转码。未见 90 秒总期限耗尽的迹象。取消前尚未取得适配器正常返回，不能归因于后续 VisionDraft 校验失败。

### 与 Day 1 成功探针对照

核对 `docs/day1_probe_report.md` E1-04、`docs/day1_acceptance_report.md` 和仓库外 `probe_01/vision_probe_t8zedkl6/result.json`、`probe_long_01/vision_probe_adkl6wb4/result.json` 的元数据。两次成功实际模型均为 qwen4-max，临时单次期限均为 60 秒，总期限 90 秒。

| 历史输入 | 首非空正文 | 完整响应 | 正文字符 | 输入 / 输出 Token |
|---|---:|---:|---:|---:|
| 普通实拍 JPEG，1080×1920，771173 字节 | 3.362 秒 | 14.892 秒 | 3869 | 3391 / 1604 |
| 网络整理长表 PNG，1069×683，439866 字节 | 3.046 秒 | 11.988 秒 | 2777 | 2047 / 1227 |

两次均记录流完成及 finish_reason=stop。实际完成时间低于 30 秒，但样本、尺寸和请求路径都不同，不能证明正式 30 秒期限下本次实拍长表也应完成。

| 核对项 | Day 1 `tests/probes/vision.py` | Day 3 正式链路 |
|---|---|---|
| 模型与调用 | E1-04 显式选 qwen4-max，SDK chat.completions.create | 从 Settings 读取，进程环境优先。排查时本地有效配置为 qwen4-max、30/90 秒。失败记录没有请求模型，响应模型为 null，无法追认当次进程配置或实际服务模型。SDK post 访问 /chat/completions，指定 CompleteStream |
| 生成参数 | 非思考、json_object、max_tokens=8192、stream=true、include_usage=true、SDK 零重试 | 上述参数相同。8192 是输出上限，无证据表明本次耗尽上限或发生 length 截断。超时不触发正式解析重试 |
| 输入与提示 | 校验解码后直接发送原文件 Base64。单图 source_id 来自哈希前缀。明确要求无缩进紧凑 JSON，含该样本无每份量的特定提示 | `app/images.py` 校正方向、转 RGB、去元数据、原分辨率编码 PNG 后发送 Base64。随机 source_id，额外文本块标注图像来源。提示更通用，要求紧凑 JSON，不预填样本结论。两者均只给 VisionDraft 及依赖，探针子 Schema 另带 $schema。提示差异可能影响输出，实际变化量未知 |
| 计时与流 | 临时 60 秒覆盖创建请求和完整读流，逐片记录实际模型、首正文、累计字符、finish_reason 与 usage。以正常迭代结束及 stop 等判断，不单独核实 SSE 结束标记 | 正式单次最多 min(30 秒, 剩余期限)，涵盖发送与读流，分片不重置期限。逐事件严格解析，要求 stop、实际 [DONE] 及流正常结束。当前观察器缺少相应分段时间和进度，不能确定是否卡在末尾或清理 |

**图片体积的离线复核。** 仅在内存中用现有 prepare_image 处理当前 `label.jpg`，原 JPEG 为 3072×4096、4,380,224 字节，正式 PNG 同尺寸、13,601,448 字节，约为原文件 3.11 倍。图像 Base64 部分从直接编码 JPEG 的 5,840,300 字符增加至 18,135,264 字符，不含前缀及其他 JSON。原图解码与重编码在单次模型计时之前，较大载荷的序列化和传输在调用路径内。该复核没有改写图片，失败记录未保存原图哈希及实际发送字节数，不能把复核值当作当次网络抓包。字节比例也不能换算为视觉 Token 或耗时比例。

**可证实范围。** 已定位到收到 HTTP 响应头后，模型调用未能在正式单次预算内正常返回。请求体传输、响应头前等待、首正文等待、持续输出、末尾标记和流关闭各占多久均未知。大图载荷是可测差异，不能据此认定它、模型速度、服务排队、网络或严格流检查中的任何一项为根因。

### 最小补测建议（未执行，待裁决）

1. 建议先只批准补充手动观察入口的脱敏计时。记录请求模型、图像哈希及编码前后大小、实际超时预算、发送起点、响应头、首个非空正文、最后正文、累计字符、finish_reason、[DONE]、流关闭及取消位置。逐片保留可取得的实际模型和 usage，在 finally 保存计数。不要保存正文、提示、密钥、图片或人工参考文本。若观察入口无法读取流事件，先裁决只读观测点的范围。
2. 另获明确授权后，仅手动补测同图同参数的正式解析 **1 次**，沿用 30/90 秒、8192、现有 PNG 路径与完整终止判据，使用新目录。建议在手动入口限制最多一次供应商请求，防止其他可重试错误追加计费。先根据分段数据定位，再决定是否值得做单变量对照。暂不调整时限、模型、图片、提示或输出预算。
3. 无完整结果或人工核对未通过即停止，不继续个人分析。此次未运行 pytest、真实探针或任何自动重试，未修改生产代码、观察脚本、配置及冻结条款。

## E1-06 单次实拍解析观测准备

总工程师批准一次手动补测。本节仅记录准备及合成离线验证。**尚未执行实拍解析或个人分析，新增真实请求 0 次**，无新增供应商 Token 记录，费用未知。首次 504 原件和上节结论保留。未运行全仓回归，未提交或推送。

### 改动与边界

| 文件 | 本轮职责 |
|---|---|
| `tests/probes/day3_live.py` | 增加专用 `parse --e1-06 --live` 入口。检查 qwen4-max 和 30/90 秒配置，包装一次原有图片处理，记录元数据、传输及流进度，取消时保留已观测值，独占新目录 |
| `app/model_client.py` | 为已有 CompleteStream 与 SDK 分片处理提供默认关闭的观测点，保留适配前异常类型名。沿用原视觉消息、JSON 模式、非思考、8192 输出上限、流式 usage 和严格结束判据 |
| `app/labels.py` | 在应用层瞬时错误及格式错误两处增加调用方禁用重试的判断。仅 E1-06 客户端关闭重试，其他调用方默认逻辑不变 |
| `tests/test_day3_observation.py` | 合成 JPEG、临时目录、假 HTTP 传输与锁定 SDK 的定向测试 |
| `docs/day3_acceptance_report.md` | 追加本节 |

原图路径固定为项目同级 `LabelGuard_samples\day3_long_label_01\label.jpg`，不读取人工参考文本。没有修改 app/images.py、正式超时逻辑、接口、提示词、模型参数或正式契约。仅在手动探针进程中临时包装路由所引用的 prepare_image，返回原处理对象。处理前读原图头，处理后读实际 PNG 头并根据 Base64 长度和填充计算字节数，不二次转码。记录 SHA-256、格式、字节数、宽高及处理起止和耗时。首次失败证据没有图片哈希，不能独立证明历史文件未变。

SDK 维持 max_retries=0，关闭重定向。E1-06 禁用两类应用重试，适配入口及 HTTP 发送钩子分别拒绝重复请求。观测回调错误仅记录类型，不重复发送。固定目录独占创建，目录已存在时停止，禁止为重跑删除或改名。即使配置检查等本地步骤失败也可能已预留目录，请保留并提交裁决。

### 证据读法

- E1-06 统一用 monotonic，正式 API 调用开始为相对零点，单位毫秒。image.start_ms/end_ms/elapsed_ms 记录处理阶段，api_ms 为 API 总耗时。attempts 中 request_start_ms、send_ms、headers_ms、first_event_ms、first_content_ms、last_content_ms、last_event_ms、stream_closed_ms、request_end_ms 分别对应适配调用、发送钩子、响应头、首个 SSE 事件、首末非空正文、最后事件、流关闭及适配终止。elapsed_ms 是适配耗时。发送钩子时间不代表全部字节已上传。
- event_count 统计 SDK 解码出的 SSE 事件，包括空正文、用量事件及实际 [DONE]。content_chars 仅累计 delta.content 字符。finish_reason 和 done 分别记录结束原因和是否观测到该标记。requested_model 为配置值，model 只取已收到且通过适配器脱敏检查的响应模型。usage_received、usage、exception_type、observer_error 分别标识可取得的用量、实际用量字段、中断或异常类型和观测异常。未到达的时间点和未取得的值保留 null，未观测到不等于供应商一定未发送。
- E1-06 只写脱敏证据，不生成 parse.private.json，不保存原图副本、Base64、密钥、请求头、正文、完整响应或模型推理。即使结构通过，也不能单凭该文件完成逐字人工核验或后续个人分析。

### 离线验证

最终定向命令如下。

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_day3_observation.py tests/test_model_client.py tests/test_labels.py::test_failures_retries_and_sanitized_error tests/test_labels.py::test_one_format_retry_can_succeed_and_trace_records_both tests/test_labels.py::test_actual_call_timeout_and_remaining_budget_not_just_sdk_parameter tests/test_labels.py::test_retry_cannot_exceed_remaining_budget -q --tb=short
```

- 首轮上述命令 24 通过、12 个夹具初始化错误。对 Starlette State 属性的临时替换未正确恢复，改为每例独立替换合成应用实例。
- `.\.venv\Scripts\python.exe -m pytest tests/test_day3_observation.py -q --tb=short` 复查 10 通过、3 失败。测试预期为 APIStatusError 基类，实际 SDK 对 429 和 502/503 分别报告 RateLimitError 和 InternalServerError。改为断言实际具体类型，保留一次发送检查。
- 补充断流、响应未返回模型和传输层重复发送拦截测试后，最终定向 **38 通过，0 失败，0 跳过，2.10 秒**。覆盖图像方向和 PNG 字节、请求内容与原提示词一致、事件顺序、取消前后元数据保留、缺终止标记、截断、错误脱敏、观测异常、一次请求限制与普通解析既有重试行为。各轮不累加。CLI 帮助及 git diff --check 已检查。

### 仅由用户手动执行一次

```powershell
Set-Location -LiteralPath 'D:\document\人工智能创新创业课程\LabelGuard'
.\.venv\Scripts\python.exe .\tests\probes\day3_live.py parse --e1-06 --live
```

预期唯一证据文件为 `D:\document\人工智能创新创业课程\LabelGuard_samples\day3_long_label_01\probe_outputs\e1-06\parse.evidence.json`。不要使用旧版 --run 命令替代本次入口。运行后无论成功或失败均停止，不自动重试或转入个人分析。

## E1-08 裁剪 PNG 单次真实视觉解析

**本次向 qwen4-max 发起 1 次真实请求，最终返回 HTTP 504（timeout）。** 供应商返回 HTTP 200 并开始流式输出，但单次模型调用在 30 秒期限内未完成解析。未自动重试，未执行个人分析。未取得 usage，Token 用量和费用均未知。

新增 `parse --e1-08 --live`，复用 SingleVision、正式解析路由及流式观测。固定上传 cropped_label.png（image/png），发送前核验裁剪图及原图哈希，任一不符即停止。仅上传裁剪图，使用其 SHA-256 校验 Label.sources。保留 qwen4-max、正式提示词、8192 Token、单次 30 秒和 HTTP 总期限 90 秒，禁用自动重试及重定向。

### 图片来源与真实请求元数据

E1-06 上传的原图 `label.jpg` 与本次记录的 original 哈希一致。E1-08 仅上传由该原图裁剪得到的 `cropped_label.png`（image.before），以裁剪 PNG 的哈希作为来源绑定依据。后端按正式流程将其转换为 RGB、清除元数据并无损重编码为模型输入 PNG（image.after），尺寸保持不变。

| 证据字段 | 格式 | 尺寸 | 字节 | SHA-256 |
|---|---|---|---:|---|
| original | JPEG | 3072 × 4096 | 4,380,224 | `40b92804fd7780ec42c42549e471f3a6861b35fef23696cf30cb8a6dbb459f19` |
| image.before | PNG | 2029 × 1688 | 6,150,837 | `0a377e2302142963217bc348daa7303e172613bfc12027a80e435527e7c23e99` |
| image.after | PNG | 2029 × 1688 | 5,551,792 | `bc4193c111074b9b9f80c797bca6dd3fa7077a74ef631a1827b93004f7fcfa02` |

image.after 对正式 prepare_image 返回的 Data URL 解码后计算哈希。离线检查从 SDK 序列化请求独立提取图片并核对一致。该字段说明准备发送的内容，不能证明供应商已收到图片。

### E1-06 与 E1-08 真实请求对照

两次实验均使用 qwen4-max，单次模型调用期限为 30 秒，HTTP 总期限为 90 秒。下表的时间点均从正式解析接口开始处理请求时算起。

| 观测项 | E1-06 原图 | E1-08 裁剪图 |
|---|---:|---:|
| 模型输入 PNG 字节数 | 13,601,448 | 5,551,792 |
| 供应商 HTTP / 最终 HTTP | 200 / 504 | 200 / 504 |
| 模型调用开始 | 1.781 秒 | 0.688 秒 |
| 首次收到正文 | 8.812 秒 | 11.407 秒 |
| 最后收到正文 | 31.734 秒 | 30.594 秒 |
| 流关闭及模型调用结束 | 31.796 秒 | 30.688 秒 |
| 解析接口总耗时 | 31.812 秒 | 30.703 秒 |
| 流事件数 | 568 | 490 |
| 正文字符数 | 5,675 | 4,873 |
| finish_reason | 未知 | 未知 |
| 观测到 [DONE] | false | false |
| usage | 未取得 | 未取得 |
| 异常 | CancelledError | CancelledError |

裁剪后，模型输入 PNG 减少了 8,049,656 字节（约 59.18%）。E1-08 的模型调用从第 0.688 秒持续至第 30.688 秒，耗时 30.000 秒，仍未完成解析。此时 HTTP 总期限尚未耗尽。已收到的 4,873 个正文字符不能作为完整解析结果，也不能据此推算 Token 用量或费用。

**单样本对照不能证明总体性能，也不能单独证明超时根因。** 体积变化仅比较后端处理后的模型输入 PNG，不能直接推断传输或生成耗时的变化。

### 准备阶段的定向离线检查

```powershell
.\.venv\Scripts\python.exe -B -m pytest tests/test_day3_observation.py -q --tb=short -p no:cacheprovider
.\.venv\Scripts\python.exe -B tests/probes/day3_live.py --help
```

- 既有观测测试 15 通过、0 失败、0 跳过（5.34 秒）。帮助输出确认三个入口互斥。
- 另用 PowerShell 管道将临时脚本传给 `.\.venv\Scripts\python.exe -B -`，使用样本副本、临时目录、MockTransport 和合成 SSE。前两次检查在发起模型调用前失败，临时脚本把模拟凭据作为普通字符串传入 Settings，改用 SecretStr 后四个场景全部通过。临时脚本未入库。
- 成功场景核对提示词、预算、流结束、来源绑定及三组图片元数据。裁剪图或原图哈希不符各发送 0 次，模拟 503 仅发送 1 次。四个场景再次运行均被目录独占保护拦截，证据未覆盖。正式 E1-08 目录未创建，E1-06 证据哈希前后相同。

### 原始失败证据保留

两次原始失败证据均保留在样本目录 `LabelGuard_samples\day3_long_label_01` 下，分别为 `probe_outputs\e1-06\parse.evidence.json` 和 `probe_outputs\e1-08\parse.evidence.json`。E1-08 单次运行已结束，保留独占目录，不覆盖、删除或改名重跑。

## 独立真实验收（2026-12-24）

### 变更及离线检查

按 02 v1.2，`VISION_TIMEOUT_SECONDS=60`，文本沿用 `MODEL_TIMEOUT_SECONDS=30`，`REQUEST_DEADLINE_SECONDS=90`。每个 HTTP 请求独立计时，排队、调用和处理共享该请求的期限。单次预算取模型上限与剩余时间的较小值。E1-06、E1-08 的历史期限仍为 30 秒，两份失败证据哈希未变。

视觉提示词要求单行紧凑 JSON，逐项保留最短充分原文、全部可见配料与嵌套括号归属、比例、声明、营养口径和来源，排除广告和无关文案。未确认供应商明确支持 temperature=0，因此未传 temperature。保留 8192 输出上限、非思考模式、流式 JSON 和正式图片处理。未改 VisionDraft、Label、正式 Schema 或知识规则，未接入 OCR。

定向 pytest 覆盖配置上下限、视觉和文本单次期限、上传及排队、剩余预算、工具轮次与修正共享期限、模拟原生回传、哈希拒绝、流式取消与截断、独占目录及私密结果保存。未跑全仓。以下三轮按实际结果记录，不累加重叠用例。

1. 初轮 24 通过、2 失败、2 未选中（APP_PORT）。空观测事件读取 transport_started 触发 KeyError。文本非排队用例的 50 毫秒期限在进入模拟传输前已耗尽。
2. 改用安全字段读取后，定向复查 5 通过、1 失败。重复发送保护通过，文本非排队用例仍未进入模拟传输。
3. 仅调整该模拟测试的期限，保留 1 秒模拟响应和原断言。排队和非排队两例均通过。至此本轮选中的 26 个不同用例均已通过。CLI、实际配置及两份输入哈希预检通过后才执行真实任务。

### 执行记录

以下两条命令分别在仓库根目录执行过一次，按文本、视觉顺序列出。不得重复执行或清除独占目录。下文证据路径均相对于仓库外的 `D:\document\人工智能创新创业课程\LabelGuard_samples\day3_long_label_01\probe_outputs`。

```powershell
.\.venv\Scripts\python.exe -B .\tests\probes\day3_live.py personal --text-agent --live
.\.venv\Scripts\python.exe -B .\tests\probes\day3_live.py parse --e1-09 --live
```

### 文本 Agent 独立验收

未找到已人工核对的正式真实 Label。使用 `tests/fixtures/contract_synthetic.json` 明确标记的合成 AnalyzeRequest，替换本次 request_id，调用一次正式 `POST /api/v1/analyze`，视觉调用 0 次。样例的声明缺失、营养部分可读。证据为 `text-agent\personal.evidence.json`。

| qwen3.7-plus 请求 | Provider HTTP | 适配耗时 | 输入 Token | 输出 Token | 实际行为 |
|---|---:|---:|---:|---:|---|
| 1 | 200 | 4.078 秒 | 1,588 | 152 | auto，自主请求 lookup_ingredients（c1） |
| 2 | 200 | 7.812 秒 | 2,377 | 471 | 收到 c1 结果和程序补齐事实，再次请求 lookup_ingredients（c2） |
| 3 | 200 | 7.921 秒 | 2,537 | 599 | 历史含 c1、c2 对应结果，生成最终草稿 |

**本次文本链路验收通过，业务结果 partial。** 正式接口 HTTP 200，耗时 19.828 秒。1 个任务共 3 次真实模型请求，输入合计 6,502、输出 1,222 Token，费用未知。无失败请求、无修正、无自动重跑。两轮共 2 个真实原生 tool_calls，两个不同 tool_call_id 与回传结果均匹配，未强制工具选择。第二次查询复用已有结果，实际查询执行一次。normalize_nutrition 和 screen_profile 由程序补齐，compare_products 未调用。本次不能证明模型自主调用了全部四种工具。

Verifier 首次核验通过，AnalysisResult 通过正式 Schema、Pydantic 及请求和 Label 版本绑定检查。4 个候选均发布，含 2 条澄清，按正式状态规则返回 partial。

### E1-09 视觉独立复测

复用 E1-08 裁剪 PNG 及来源校验，调用一次正式 `POST /api/v1/labels/parse`。原图、上传 PNG、模型输入 PNG 的尺寸、字节数及哈希均与上文 E1-08 表一致。Label 的唯一来源绑定到上传 PNG 的 SHA-256。证据为 `e1-09\parse.evidence.json`。

| 指标 | 实测 |
|---|---|
| 模型及请求 | qwen4-max，真实请求 1 次，未重试，无异常 |
| Provider HTTP / 接口 HTTP | 200 / 200 |
| 模型适配耗时 / 接口总耗时 | 38.375 秒 / 39.016 秒 |
| 调用开始 / 首正文 / 末正文 / 流关闭（相对接口起点） | 0.609 / 14.672 / 38.969 / 38.984 秒 |
| 流结束 | 642 个事件，finish_reason=stop，收到 [DONE] |
| 正文统计 | 6,725 字符，空白 14 个（约 0.21%，含字符串内部），LF、CR 均为 0 |
| Usage | 输入 4,532、输出 3,673 Token，费用未知 |
| 解析结构 | 配料 44 条、声明 2 条、营养 8 条。配料 text 合计 571 字符，最长 120 字符，完全相同的重复 text 0 条 |

**流完整结束，结构及来源校验通过，内容尚未验收。** 接口返回 partial，配料区 partial，1 条 unclear，声明与营养区 readable，Trace 记录 incomplete_label。完全相同的 text 计数不能排除局部重复或归属错误。截断时仅记录已接收片段的字符、空白和事件等观测，不推断完整结构。

供人工核对的私密结果保存在 `e1-09\parse.private.json`，文件 SHA-256 已核对为 `1d02eae5a9cde4f86176f86ffe1f055cb0d94678dcebd995845abc71a8b32d66`。需对照实拍图检查配料缺漏与括号归属、声明及营养数值和单位。未将此结果送入文本分析。

### 验收边界与遗留问题

E1-09 适配耗时超过原 30 秒上限，在 60 秒内完成。本次同时调整了提示词和期限，单次结果不能分离两者贡献，也不能证明总体性能或历史超时根因。PNG 体积膨胀仍是遗留问题，E1-06 的 JPEG 从 4,380,224 字节转为 13,601,448 字节 PNG。本轮未改编码。

**完整端到端验收未执行。** 合成 Label 的文本验收与实拍图的视觉解析是独立任务，不能替代同一真实 Label 经人工核对后完成分析的证据。

### E1-09 离线知识库回归

2026-12-24，复用上述私密解析文件，SHA-256 与原记录一致。通过 ParseResponse 校验后，按 03 §6 的 demo_1 档案调用本地 screen_profile。仅核对 milk 筛查，未调用模型或重新解析图片。

| 知识库 | milk 状态 | 规则与证据 |
|---|---|---|
| v1.0 | unknown | “乳成分”未命中 A_MILK。配料区 partial，引用植脂末、食用香精和含复合调味料的字段，触发 LG_COVERAGE、LG_AMBIGUITY。 |
| v1.1 | detected | LG_MATCH、A_MILK、LG_DETECTED。唯一引用为原图解析的 contains 声明字段 `fld_8ae5cb491d894a8fa1a77ee9aa01a922`，已核对字段原文与 observation.text 一致。 |

实际提示为“当前标签列有与关注项相关的成分。其他区域信息不完备。”本次修订仅在 A_MILK 增加独立词“乳成分”。34 项定向测试与一致性检查通过，覆盖明示、可能含有、否定、配料不完整及来源歧义。真实 Label 离线复核单独通过，不计入上述测试数。个人 Agent 验收尚未执行。

### E1-09 真实 Label 个人 Agent 验收

2026-12-24，**未通过**。通过 TestClient 向正式 POST `/api/v1/analyze` 提交 1 次 personal / analyze 任务，档案 demo_1，知识库 v1.1。接口耗时 23,671 ms，返回 HTTP 502、`provider_unavailable`。两次供应商 HTTP 响应均为 200，未观测到欠费、鉴权拒绝或超时。无视觉调用、密钥探测、修正请求或重跑。

**输入与预算**。探针新增固定 E1-09 开发样本的个人入口，沿用独占证据文件。4 项相关模拟测试通过；离线拦截 POST 前验证了新入口。原图、裁剪图及上述 parse.private.json 的 SHA-256 均匹配，解析请求 `622ee3c608004da2b7b279315cbaf060`、裁剪图来源、ParseResponse、Label、AnalyzeRequest 与商品 `day3_long_label_01` 修订 1 的输入绑定通过。02 v1.2 总期限 90 秒，文本单次 30 秒，最多 2 轮、16 个工具调用、4 次模型请求。

| qwen3.7-plus 请求 | 耗时 ms | 输入 Token | 输出 Token | 供应商 HTTP | 原生 tool_calls |
|---|---:|---:|---:|---:|---|
| 1 | 2,905 | 9,965 | 80 | 200 | c1，lookup_ingredients |
| 2 | 20,717 | 16,022 | 1,574 | 200 | c2，未注册工具 |
| 合计 | 23,622 | 25,987 | 1,654 | — | 2 轮，2 个不同 ID |

合计 27,641 Token。两次费用和币种均未知，cost_kind 为 unavailable。两轮 tool_choice 均为 auto。原始 tool_call_id 与 c1、c2 的映射保存在仓库外证据中。

1. 第二次出站请求中，c1 的 assistant 调用与原始调用一致，role=tool 的 tool_call_id 匹配，返回列表 46 项，无工具错误。程序补齐 normalize_nutrition 和 screen_profile，未调用 compare_products。
2. 第二次请求携带 9 条候选。按 Label 字段从 1 起编号，依次为乳筛查（45，原始声明 `fld_8ae5cb491d894a8fa1a77ee9aa01a922`）、白砂糖筛查（9）、能量（47）、蛋白质（48）、脂肪（49）、饱和脂肪（50）、碳水化合物（52）、糖（53）、钠（54）。探针记录候选类别及字段序号，未记录完整候选正文。
3. 第二轮返回 c2。探针将白名单外名称记为 unregistered，无法从该记录恢复原名。按 app/text_protocol.py 的 accept 与 app/agent.py 的 dispatch 分支，该调用在执行前触发 invalid_tool_call，映射为接口 502。c2 未执行、无结果回传。未进入 Verifier.verify，未生成 AnalysisResult、业务状态、最终声明顺序或输出修订绑定。

**验收边界**。前次离线结果为 milk detected、A_MILK、原声明引用及信息不完备提示，糖 4.078947 g/100 g、钠 1739.473684 mg/100 g。本次只能确认相关候选字段已发送，以上内容均未通过最终输出核验。解析阶段的 partial 不代表本次分析业务状态。

分析请求 ID 为 `ff200429978d4de69b1cf4a4204ff8ee`。仓库外证据 `e1-09/personal.evidence.json` 的 SHA-256 为 `a97774048c52f5aff374c75168a00fb16c17963bd9222a4d6d8a0df435f6570e`。已停止，交总工程师裁决。

### P0/P1 离线回归与复测准备（历史阶段）

2026-12-24，按 02 v1.3 §4.2–4.3 修订。**仅有离线模拟证据，真实供应商链路尚未复测。** 本轮没有调用模型 API、重新识图或运行全仓测试。

| 修改文件 | 本次变化 |
|---|---|
| `docs/02_架构与数据契约.md`、本报告 | 更新工作流条款、版本记录及验收边界，正式 Schema 不变 |
| `app/agent.py`、`app/verifier.py` | 共用必要检查完成条件，完整分析就绪后直接无工具生成，保留追问探索、一次修正和已有事实降级 |
| `app/text_protocol.py`、`app/model_client.py` | 区分工具协议拒绝、模型次数不足、供应商异常及总超时。保留原始计数、期限和实际 Trace |
| `tests/test_agent.py`、`tests/test_verifier.py` | 合成 E1-09、非法批次、缺失检查、追问两轮、共享预算、修正及服务错误保护 |
| `tests/test_model_client.py` | 仅将模拟传输超时用例的等待窗口调至 200 ms，保留 1 秒模拟阻塞和原断言 |
| `tests/probes/day3_live.py`、`tests/test_day3_observation.py` | 独立复测入口、记录 response_format、临时目录模拟验证哈希拒绝与防重复执行 |

**离线结果**。最终定向 pytest 共 138 项通过，0 失败，0 跳过，用时 6.61 秒。范围为 test_agent、test_verifier、test_model_client、test_day3_observation 的 test_independent_live_entries 及 test_contracts 的 test_all_formal_definitions_covered。中间一轮 137 通过、1 失败，单测复查同样失败。原 20 ms 超时用例收到 504，但进入模拟传输的次数为 0；调整测试窗口后验证了恰好发送一次且不重试。正式预算未改，各轮不累加。

1. 合成案例模拟首轮全量配料查询，程序补齐归一化和筛查，第二次请求保留原生调用及结果关联，不注册 tools 和 tool_choice，使用 json_object。正常路径共 2 次模拟模型请求，核验通过。模拟非法调用后一次修正成功或再次非法均为 3 次。再次非法时无模型 Claims，仅返回可靠事实，不虚构核验事件。模拟名称仅为测试占位，真实第二轮工具名称依然未知。
2. 三条路径均保留 partial、milk detected、A_MILK、合成声明字段 f2 和信息不完备提示。每份 76 g 的糖 3.1 g、钠 1322 mg 分别折算为约 4.078947 g/100 g 和 1739.473684 mg/100 g。真实字段及数值仍待复测核验。
3. 追问可以继续协调。非法封装整批拒绝，已具备必要事实时不回放非法内容，改用无工具生成。首轮非法且无可靠事实时保留 502。预算不足时保留有据部分。模拟 401、402、503 沿用接口 502，429 和 504 保留对应状态。总期限耗尽返回 504，未将服务错误转换为成功结果。

**复测准备**。入口 `--e1-09-personal-p0p1` 复用原解析、商品修订 1、demo_1、知识库 v1.1、qwen3.7-plus，单次 30 秒、总计 90 秒，最多 2 轮、16 个工具调用、4 次文本请求。输入仍读取 `e1-09`，输出独占仓库外同级目录 `e1-09-personal-p0p1`。原解析和失败证据哈希已复核不变。

## Day 3 最终证据审查

2026-12-24，读取用户执行复测后保存的两份产物，核对 E1-09 原始 Label、探针观测和最终 AnalysisResult。审查期间未重新识图、调用 API 或重跑测试。

**验收范围**。本次验证了复用真实 Label 的个人分析链路。一次正式 POST `/api/v1/analyze` 请求返回 HTTP 200，`analysis_result_valid=true`，任务为 analyze / personal。分析请求 `d87db84a4e894404aa4634287e42ff18` 与最终结果一致。来源解析请求为 `622ee3c608004da2b7b279315cbaf060`，商品 `day3_long_label_01`、修订 1、档案 `demo_1` 和知识库 v1.1 与本次验收目标一致。

### 最终筛查与业务状态

1. **乳成分检出**。ProfileReport 的 milk 为 `detected`。第 1 条 Claim 与筛查项均只引用原解析第 45 个字段 `fld_8ae5cb491d894a8fa1a77ee9aa01a922`，规则为 `LG_MATCH`、`A_MILK`、`LG_DETECTED`。该字段为图片来源的 contains 声明，原文与 observation.text 一致，明确列出“乳成分”。最终提示保留“当前标签列有与关注项相关的成分。其他区域信息不完备。”
2. **配料覆盖不足**。原解析的配料区为 partial，反光及折痕造成一条 unclear。独立的致敏声明区可读。白砂糖虽有字段 `fld_b668f6ea243e40a988bc9ec50bd038ee`，但同来源配料区有未核实问题，第 2 条 Claim 对应的筛查状态为 `unknown`。结果要求核对完整配料表及子配料来源。该状态与营养表中的糖含量分别计算。
3. **营养核对项**。营养区可读，8 项中有 7 项可归一化。反式脂肪酸字段 `fld_0b13514d66574075b42189a975bca0ab` 在 Label 中归为 other，工具返回 unavailable、值为 null，提示“项目或单位不支持。”因此另有一条营养表核对请求。糖、钠均为 available。

最终结果包含 9 条 Claims 和 2 条 Clarifications。按 `app/analysis_result.py` 的状态判定，存在核对请求或 unknown 筛查项即足以返回 `partial`。本次 Trace 无失败、修正或 fallback，未触发 P1 异常降级。

### 糖、钠与原始证据

两项在原 Label 中均为 per_serving，每份 76 g。按原值乘 100 再除以 76 核对，最终 NutritionValue 与对应 Claim 的值、单位、per_100g 基准和字段引用一致，两条 Claim 均引用 `LG_NORMALIZE`。

| 最终 Claim | 每份标签值 | 每 100 g 结果 | 原始字段 ID |
|---|---:|---:|---|
| 第 8 条，糖 | 3.1 g | 4.078947368421052 g | `fld_85434f9458e04baeb55aa3284c86e224` |
| 第 9 条，钠 | 1,322 mg | 1739.4736842105262 mg | `fld_10a8104862f64bbfb05fec0f7f0d38ec` |

demo_1 的 nutrition_field_ids 引用糖字段。钠保留在商品报告及第 9 条 Claim 中。标签钠 NRV 66% 按每份标示，工具参考值 87% 按每 100 g 计算。

### 真实工具回传、P0 切换和核验

| 顺序 | 实际证据 |
|---|---|
| 1. 工具选择 | 首次请求注册 4 个工具，tool_choice 为 auto。模型仅发起 1 个原生调用 c1，Trace 为 lookup_ingredients、origin=model、A full、ok。 |
| 2. 执行与补齐 | lookup_ingredients 用时 16 ms。normalize_nutrition 和 screen_profile 均由程序补齐，origin=program、ok。未调用 compare_products。 |
| 3. 结果回传 | 第二次出站请求保留原 assistant.tool_calls，role=tool 的 tool_call_id 与 c1 匹配。探针记录 id_and_call_match=true、tool_error=false、列表 46 项、results_matched=true。两项程序结果同时进入 program_results。原始 ID 映射留在仓库外。 |
| 4. 无工具生成 | 第二次请求为 generate，注册工具为空，无 tool_choice，response_format 为 json_object，未返回工具调用。P0 在必要检查齐备后直接进入 N4。 |
| 5. 首次核验 | 候选共 9 条，发送 9 条。草稿和发布位置均依次为 1–9。Trace 的唯一 verify 事件为 ok，verifier_ok=true，无 correct、reverify 或 fallback。 |

P1 的非法调用拒绝、一次修正、预算不足时保留可靠事实和服务错误分流，证据来自前述 **138 项定向离线测试**。本次真实请求走正常生成路径，不能据此确认供应商异常场景的实际表现。原失败请求的未注册工具名称仍未知。

### 实际用量与耗时

| qwen3.7-plus 请求 | 供应商 HTTP | 耗时 ms | 输入 Token | 输出 Token | 合计 Token |
|---|---:|---:|---:|---:|---:|
| select_tools | 200 | 4,687 | 9,967 | 164 | 10,131 |
| generate | 200 | 19,483 | 15,384 | 1,578 | 16,962 |
| 两次模型请求合计 | — | 24,170 | 25,351 | 1,742 | **27,093** |

**接口全程 24,218 ms**，含两次模型请求及其余处理。探针与 AnalysisResult.trace 的两次用量一致，cost 和 currency 均为 null，cost_kind 为 unavailable，费用未知。该统计只覆盖本次个人分析，不合并历史失败、视觉解析或模拟测试。

### 证据留存与后续事项

仓库外目录为 `LabelGuard_samples/day3_long_label_01/probe_outputs/e1-09-personal-p0p1`。复测文件 SHA-256 如下。

| 文件 | SHA-256 |
|---|---|
| personal.evidence.json | `9c060eae862718a8870ce6d23fa983a3f39418871e2344e67cc8fb4828cde91f` |
| personal.private.json | `15a34177bdef518fc017fd32a038170260f0a31d0c75905e2a097774b36b0002` |

原目录 `e1-09` 的 parse.private.json 和首次失败的 personal.evidence.json 哈希均与前文记录一致。历史 HTTP 502 及此前视觉失败记录保留。

- **PNG 体积膨胀**。E1-06 的 JPEG 从 4,380,224 字节转为 13,601,448 字节 PNG，编码优化仍待处理。本次复用 Label，未评估视觉链路变化。
- **上下文开销**。第二次输入比首次增加 5,417 Token。完整 Label、工具历史、程序结果及候选证据仍有上下文成本。未做压缩，现有记录无法精确分摊各块 Token。
- **后续评测**。仍需人工逐字核图、核对复合配料归属与营养字段，完成独立样本金标及 03 规定的 V1/V2 对照评测。E1-09 仅用于开发和回归，本次单样本结果不计入独立盲测，不据此推断总体准确率、稳定性或成本。

## Day 3 提交前全仓离线回归

2026-12-24，使用项目虚拟环境 Python 3.11.5 执行一次普通全仓离线 pytest。测试配置隔离真实模型凭据并阻止外部连接。此次收尾未调用模型 API，未重复真实联调。

| 范围 | 通过 | 失败 | 跳过 | 耗时 |
|---|---:|---:|---:|---:|
| 全仓首次运行 | 5,874 | 1 | 0 | 21.38 秒 |
| 修复后仅复跑受影响用例 | 1 | 0 | 0 | 2.05 秒 |

唯一失败位于 `tests/test_agent.py::test_native_split_parallel_and_second_round`。模拟响应仅等待 10 ms，低于本机 Windows 单调时钟 GetTickCount64 的 15.625 ms 分辨率，未满足每次模型事件耗时至少 1 ms 的断言。仅将该用例的模拟等待改为 50 ms，保留原断言、生产计时和正式预算。该用例复跑通过。

按各用例最后一次执行结果汇总，5,875 项通过，0 项未解决失败，0 项跳过。修复后未再次运行全仓。此前 138 项定向测试不重复计数。规格核对结果为 01 v1.1、02 v1.3、03 v1.1，各文档版本与自身最新变更记录一致。02 的预算与 P0/P1 条款、03 的 A_MILK 词表修订均保留，知识库版本为 v1.1。
