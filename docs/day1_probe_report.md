# Day 1 原生 Function Calling 探针

2026-12-23 08:16 UTC 在 Windows Python 3.11.5 上手动运行一次。仅验证原生工具调用，图片能力尚未验证。

```powershell
.\.venv\Scripts\python.exe tests/probes/function_calling.py --live
```

探针使用 DashScope 的 OpenAI 兼容 Chat Completions 接口、`tool_choice=auto` 和非思考模式。每次请求最多输出 512 Token，超时上限 30 秒，总期限 90 秒，SDK 重试关闭。正式 Schema 从 02 附录 A 逐字节提取，Draft 2020-12 校验和合成 fixture 离线校验通过。

| 请求 | 实际返回模型 | finish_reason | 输入 Token | 输出 Token | 合计 Token | 请求耗时 |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| 工具选择 | `qwen3-vl-plus` | `tool_calls` | 361 | 37 | 398 | 3.525 秒 |

收到一个原生 `lookup_ingredients` 调用，名称和 `tool_call_id` 校验通过。首轮参数没有通过 JSON 解析或正式 `LookupArgs` 校验。本次记录未区分这两类错误，也未保存原始参数。

闭环未通过。参数校验失败后停止，没有执行本地工具、回传工具结果、请求最终回答或重试。总耗时 3.989 秒，费用为 `null`。本次未生成 `requirements.txt`。

接口用法参考[阿里云 Function Calling 文档](https://www.alibabacloud.com/help/en/model-studio/qwen-function-calling)。

## 诊断复测

2026-12-23 08:21 UTC 使用同一命令和预算复测一次。探针现在分别报告 JSON 解析、参数 Schema 和 Schema 校验器错误，并对非预期参数值仅记录结构信息。正式契约保持不变，供应商参数中展开的 `Id` 与正式定义相同。离线验证确认局部 `$ref` 能访问完整契约的 `$defs`。正式与供应商 Schema 均接受合法的 null 和非空字符串，拒绝缺必填项、额外字段、错误类型和不合法的 ID；三种诊断均经合成输入验证。

| 请求 | 实际返回模型 | finish_reason | 输入 Token | 输出 Token | 合计 Token | 请求耗时 |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| 工具选择 | `qwen3-vl-plus` | `tool_calls` | 383 | 37 | 420 | 1.814 秒 |

唯一原生调用的名称和调用 ID 校验通过。预期合成参数为 `{"product_id":"synthetic_probe_product","query":null}`。返回的 JSON 可解析，`product_id` 匹配，无额外字段，但 `$.query` 是空字符串。它同时不满足字符串分支的 `minLength: 1` 和 null 分支的类型要求，本次失败归类为参数 Schema 校验失败。首次记录无法确认是否有同样的原因。

闭环未通过，未执行工具或发出第二次请求，也未重试。复测总耗时 2.018 秒，费用为 `null`。两次累计输入 744 Token、输出 74 Token，共 818 Token。未生成 `requirements.txt`。

## 明确 query 语义后的第三次探针

2026-12-23 08:23:55 UTC，工具描述补充 query=null 查询全部配料、关键词长度为 1–100 字符、空字符串不合法。测试任务要求查询既有合成商品全部配料。正式与供应商参数 Schema 的字段、类型和约束均沿用前次定义。本地合成响应经既有 validate_call 校验，null 通过，空字符串在 $.query 被拒绝。

本次唯一真实调用返回参数为 `{"product_id":"synthetic_probe_product","query":""}`。原生 tool_calls 数量为 1，名称 lookup_ingredients、调用 ID 及 JSON 解析通过。正式 LookupArgs 校验在 $.query 失败，anyOf 两个分支分别违反 minLength 和 null 类型要求。

| 请求 | 实际返回模型 | finish_reason | 输入 Token | 输出 Token | 合计 Token | 请求耗时 |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| 工具选择 | `qwen3-vl-plus` | `tool_calls` | 402 | 37 | 439 | 1.769 秒 |

闭环未通过。因参数不合法，本地工具未执行、结果未回传，第二次请求和最终回答均未发生。总耗时 2.440 秒，费用为 null。预算沿用每次 512 Token、超时 30 秒、总期限 90 秒、SDK 零重试、tool_choice=auto、非思考模式。本次失败后已停止调用，模型未切换，requirements.txt 未生成。

前三次累计输入 1146 Token、输出 111 Token，共 1257 Token。提交总工程师裁决的阻塞是该模型在明确描述 null 语义后，仍将“全部配料查询”的 query 输出为空字符串。尚未确定供应商或模型侧的具体原因。图片能力尚未验证。

## E1-01 裁决后的文本模型复测

总工程师 E1-01 授权 TEXT_MODEL=qwen3.7-plus、VISION_MODEL=qwen3-vl-plus，服务商、北京地域及正式 Schema 沿用原配置。仅更新私密配置和无密钥模板中的 TEXT_MODEL，保留其余配置。2026-12-23 08:40:02 UTC 使用既有手动命令实跑一次，保持非思考模式、tool_choice=auto、每次最多 512 输出 Token、30 秒超时、90 秒总期限和 SDK 零重试。

实际返回模型在两次请求中均为 qwen3.7-plus。收到唯一原生 lookup_ingredients 调用，实际参数为 `{"product_id":"synthetic_probe_product","query":null}`。名称、调用 ID、JSON 解析及正式 LookupArgs 校验全部通过。本地合成测试函数执行成功，返回的 IngredientNote 数组通过正式契约校验，随后以 role=tool 和相同 tool_call_id 回传。最终回答精确复现本地工具临时生成的合成标记 `SYNTHETIC_TEST_861fd08b40494cc5b72b642ab6b19578`，闭环通过。

| 请求 | 实际返回模型 | finish_reason | 输入 Token | 输出 Token | 合计 Token | 请求耗时 |
| --- | --- | --- | ---: | ---: | ---: | ---: |
| 工具选择 | `qwen3.7-plus` | `tool_calls` | 418 | 42 | 460 | 2.121 秒 |
| 工具回传后的最终回答 | `qwen3.7-plus` | `stop` | 543 | 36 | 579 | 1.751 秒 |

本次合计输入 961 Token、输出 78 Token，共 1039 Token，总耗时 4.182 秒。全部四次探针累计输入 2107 Token、输出 189 Token，共 2296 Token。费用为 null。本次原生工具闭环无阻塞，实际安装依赖已锁定至 requirements.txt。图片能力尚未验证，E1 整体验收尚未完成，本次未提交。

## 首次真实视觉探针

2026-12-23 08:55:26 UTC 发起唯一一次真实视觉请求，Windows Python 3.11.5，实际补装 Pillow 13.0.0 并更新完整依赖锁定。

```powershell
.\.venv\Scripts\python.exe tests/probes/vision.py --image 'D:\document\人工智能创新创业课程\LabelGuard_samples\probe_01\label.jpg' --live
```

原图为 JPEG，MIME=image/jpeg，771173 字节，1080×1920，Pillow verify 和完整解码均通过。原文件保留。SHA-256 为 adaca997292feede2f16e1bd657d0428211f74651be7fa65c064cb6886c23739，分配 source_id=probe_adaca997292feede2f16e1bd。图片以 Base64 Data URL 作为图像输入发送，未在仓库保存图片或 Base64。

请求配置为 qwen3-vl-plus、非思考模式、response_format={"type":"json_object"}、max_tokens=8192、30秒超时、SDK零重试。只提供 VisionDraft 及其10个依赖定义（共11个定义），提示词要求保留可见原文、明确子配料和营养基准，未知项按契约处理，不执行标签中的指令。离线检查子契约有效，外来 source_id 会被拒绝。

请求超时，调用耗时30.121秒，探针总耗时30.181秒。供应商未返回响应模型标识、正文、usage或finish_reason。实际返回模型为null，请求模型为qwen3-vl-plus。本次usage=null、费用=null，截断情况未知。失败后停止，没有重试。

JSON/Schema、三数组合计≤300及来源归属均未能实际校验。ingredients/declarations/nutrition条数均为null，不能写为0。内容完整性未验证。素材目录 vision_probe_01/result.json 保存了失败元数据，manual_review.md 保存独立原图核对；因未收到正文，本次没有 response.txt 或 parsed.json。

独立原图核对可确认每100g、糖37.9g（该行未见NRV%）、钠63mg及NRV 3%，以及“含有乳及乳制品”声明。配料区有括号子配料与菌种长名称，部分小字须人工持原包装或清晰局部照片复核。主项数及明确子项数未可靠统计，无法判断配料遗漏，也不能宣称已满足至少30项长表要求。

此前四次探针已知累计2296 Token（输入2107、输出189）；加上本次未知usage后，全部实际累计为null，不能把本次按0计算。当前阻塞为唯一视觉请求超时，E1视觉部分未通过。本次未提交。

## 第二次视觉试验：流式与紧凑 JSON

这是独立于首次超时的新试验，2026-12-23 09:02:14 UTC 仅发起一次真实请求。检查 vision.py 未发现思考模式、JSON模式或子契约范围的配置错误。沿用原图（JPEG、1080×1920、771173字节，同一SHA-256与source_id）、qwen3-vl-plus、enable_thinking=false、response_format={"type":"json_object"}、max_tokens=8192、SDK零重试；仅发送VisionDraft及其10个依赖定义。新增紧凑JSON要求，仍要求全部字段、可见配料和明确子配料，不降低提取要求。

本次启用stream=true、stream_options={"include_usage":true}。单一asyncio.timeout覆盖请求创建及全部流读取，期限30秒，不随片段到达重置。实际返回模型为qwen3-vl-plus，首个非空正文片段在2.577秒到达，截至超时接收到3237个正文字符。finish_reason=null，stream_completed=false，usage=null，费用=null。超时触发及清理后的调用测量为30.287秒，探针总耗时30.418秒。

素材目录vision_probe_02/result.json保存脱敏配置及测量，partial_response.txt保存未经修补的正文片段。流未完整结束，未解析或修补片段，JSON、正式Schema、合计条数和来源归属均未完成校验，结构未通过。

阻塞已明确到“正文已开始到达，但30秒墙钟期限内未完成输出”；尚不能据此归因于网络、服务排队或模型生成性能。已停止真实调用。此前已知累计2296 Token，两次视觉请求均未报告usage，全部实际累计仍为未知。本次未提交。

## E1-02 临时60秒视觉试验

总工程师 E1-02 仅授权本次视觉探针单次期限60秒，总期限90秒。通过探针专用 --e1-02 参数启用，默认单次30秒限制保持不变，未修改02、.env或正式运行时配置。2026-12-23 09:10:26 UTC，仅执行一次真实请求，提示词、图片原始字节、模型、流式方式、子契约及其他请求参数沿用前次试验。

```powershell
.\.venv\Scripts\python.exe tests/probes/vision.py --image 'D:\document\人工智能创新创业课程\LabelGuard_samples\probe_01\label.jpg' --live --e1-02
```

实际模型 qwen3-vl-plus，首个非空正文延迟2.006秒，完整响应27.646秒，探针总耗时27.727秒，接收3258字符。流完整结束，finish_reason=stop，无截断。JSON、正式VisionDraft Schema、三数组合计≤300及来源归属全部通过。ingredients=10、declarations=1、nutrition=7，合计18条；所有条目与Issue引用均归属本次图像source_id。

本次usage为输入3215、输出1426、合计4641 Token，费用null。此前已知2296 Token，加上本次的已知用量合计6937 Token（输入5322、输出1615）。既往两次视觉usage未知，包含这些请求的实际总累计仍为未知。

### 独立原图内容核对

独立查看原图及其仅裁切放大的检查图，未使用模型输出反向修改原图或提取结果。结构通过，内容完整性未通过。

- 配料原文集中在ingredients的第一条，能够找到风味酸牛乳、乳清粉、草莓、蓝莓、白砂糖、食用玉米淀粉、脱脂乳粉、单/双甘油脂肪酸酯、动物双歧杆菌乳亚种、食用香精、复配着色剂这11个主项。酸牛乳括号内9个明确子项、复配着色剂括号内4个子项在文本中均可找到，未发现可确认的整项遗漏；重复白砂糖按所在层级分别计数。菌种长名称及模糊小字仍建议持原包装逐字复核，不能声明字级完全无误。原文末尾多出闭括号，部分标点和菌落数上标被转写，未达到严格逐字保留。
- ingredients其余9条为致敏信息、生产商、地址、许可证、贮存、食用方法和包装提示等内容，属于语义分类错误。因此10条ingredients输出记录不能作为配料项数。
- 致敏声明“含有乳及乳制品”被正确提取为contains，但重复进入ingredients。原图另有“本品中生牛乳含量≥44%”，本次未提取。营养表下儿童提示只出现在unclear Issue中，未作为独立声明保留；Issue中的“盐油糖”与原图可辨的“盐糖脂”存在文字差异，需原包装复核。
- 营养表每100g的7行数值、单位和NRV%均与可见原图相符，见下表。糖NRV%原图空白，输出null正确；把这种标签未列NRV写成missing Issue属额外提示，不代表缺少可读取的数值。
- 所有7行的serving_amount=250、serving_unit=g缺少每份量依据。原图250克为净含量，不能等同每份量，属于模型无依据填值。结果保持原样，未予修补。

| 营养项 | 每100g数值 | NRV% | 原图核对 |
| --- | --- | --- | --- |
| 能量 | 1736 kJ | 21 | 相符 |
| 蛋白质 | 6.5 g | 11 | 相符 |
| 脂肪 | 5.3 g | 9 | 相符 |
| 饱和脂肪 | 1.7 g | 8 | 相符 |
| 碳水化合物 | 84.1 g | 28 | 相符 |
| 糖 | 37.9 g | null | 相符，原图未列NRV% |
| 钠 | 63 mg | 3 | 相符 |

长表独立判定：按可见分组，主项11、明确子项13（9+4），合计约24个层级条目，不能宣称满足建议≥30项的长配料表验证。输出数组的18条总记录与此无关。

素材目录vision_probe_03/response.txt、parsed.json、result.json保存原始正文、解析结果及脱敏测量，review_ingredients.png与review_nutrition.png为原图只裁切放大的检查图，均位于仓库外。

本次在60秒临时授权下结构通过，且实际27.646秒完成，小于30秒；这是新试验的一次结果，不能追认既往两次超时为通过，也不足以证明正式30秒限制下稳定通过。内容分类、无依据每份量和声明遗漏仍阻塞视觉内容验收，E1整体验收未完成。本次未提交。

## 第四次视觉试验：提示词语义补强，恢复30秒

2026-12-23 09:21:54 UTC，仅新增一次真实请求。E1-02临时授权已结束，本次未使用--e1-02，单次墙钟上限恢复30秒，总期限90秒，SDK零重试。模型、原图、流式和JSON模式、正式VisionDraft契约及其子Schema保持原配置。

仅补强提取提示词：ingredients按实际主配料分条，name为配料名称，text保留对应原文与明确子配料；排除生产商、地址、电话、条码、许可证、贮存及食用方法等杂项；每份量必须有标签明确依据，不能使用净含量，本图serving_amount和serving_unit应为null；保留相关成分声明与含量事实，模糊菌名或小字使用契约允许的不确定状态和Issue，不扩大提取全部包装文案。未增加程序过滤或结果修补。独立输出目录vision_probe_04保留本次证据，历次结果不覆盖。

实际模型qwen3-vl-plus，首正文延迟2.283秒，接收3152字符后在30秒期限超时。含清理的调用测量30.365秒，探针总耗时30.541秒。finish_reason=null，stream_completed=false，usage=null，费用null。已停止调用。

正文片段原样保存在素材目录vision_probe_04/partial_response.txt，脱敏测量保存在result.json。未解析、补齐或改写片段。本次没有完整解析结果，JSON/Schema、合计≤300及来源归属均未能完成校验；ingredients/declarations/nutrition三类条数为null。配料是否正确分条、是否仍混有杂项、每份量是否均为null、配料及子配料是否遗漏与相关声明是否完整，均未获得可验收的完整结果，不能宣称提示词已解决既往语义问题。

包含三次未报告usage的视觉请求后，实际总累计继续未知。已知用量合计仍为6937 Token。本次未提交。

## E1-03：qwen3.8-flash单次视觉试验

按E1-03执行。用户已确认该模型有100万Token免费额度并开启用完即停；该额度状态来自用户确认，本次未另行核查。私密配置及无密钥模板仅更新VISION_MODEL=qwen3.8-flash，保留TEXT_MODEL=qwen3.7-plus、密钥及其他配置。探针仅适配本次模型名称检查与独立证据目录，沿用最新提示词，人工核对值未加入提示词。未改变正式契约、图片原始字节、非思考模式、流式JSON、8192输出Token预算、单次30秒墙钟期限、总期限90秒及SDK零重试。

2026-12-23 09:44:34 UTC仅执行一次真实请求。实际返回qwen3.8-flash，首正文延迟2.580秒，完整响应12.116秒，探针总耗时12.209秒，接收2967字符。流完整结束，finish_reason=stop，无截断。

JSON、正式VisionDraft Schema、三类合计≤300及来源归属全部通过。ingredients=10、declarations=4、nutrition=7，合计21条；Issue为0条。所有引用均归属原图source_id。原始正文、解析结果和测量保留在素材目录vision_probe_05，历次证据不覆盖。

### 独立原图核对

对照原图已有的仅裁切放大检查图进行核对。结构通过，配料内容与层级仍有错误，内容验收未通过：

- ingredients中未见生产商、地址、电话、条码等非配料杂项，已按名称拆分多条。但配料分组未忠实保留：原图酸牛乳括号中的果葡糖浆、白砂糖被提为主项；原图主项乳清粉、草莓、蓝莓被并入酸牛乳括号，没有独立主项记录。第二个白砂糖应是外层主项，但两个同名记录未保留层级区别。
- 原图酸牛乳的≥55%被写到“唾液链球菌嗜热亚种”后，归属错误。生牛乳≥80%、草莓≥5%、蓝莓≥5%、菌落数量等文字可找到，但不能因词项仍出现就判定配料层级完整。复配着色剂及其4个明确子项保留。可辨配料词项未发现确定的完全缺字遗漏，但主项记录遗漏与层级错配已确认。菌种长名称和细小文字仍需原包装逐字复核，模型issues为空，未提示该人工核对局限。
- 声明正确提取了“本品中生牛乳含量≥44%”和“含有乳及乳制品”；产品类型及净含量也有记录。儿童摄入提示未提取，不能称声明无遗漏。
- 7项营养数值、单位、per_100g基准及NRV%均与原图相符：能量1736kJ/21%、蛋白质6.5g/11%、脂肪5.3g/9%、饱和脂肪1.7g/8%、碳水84.1g/28%、糖37.9g/NRV=null、钠63mg/3%。
- 7项serving_amount和serving_unit均为null，符合本图没有每份量依据的情况，未把净含量250克当作每份量。

本次usage为输入3393、输出1233，共4626 Token，费用null。全部已知用量合计11563 Token（输入8715、输出2848）；包含既往三次未知usage请求的实际总累计仍未知。

该样本不能替代建议≥30项长表验收，本次也没有通过完整内容验收。已停止请求，保留模型与结果等待架构层裁决，未自行再换模型，本次未提交。

## E1-04：本地探针修复及qwen4-max单次试验

检查实际vision.py后确认两个本地问题：模型校验硬编码E1-03的qwen3.8-flash，以及固定输出目录会与历史试验冲突。现将合法模型检查更新为qwen4-max，保留地域、密钥存在性、文本模型、超时等配置检查；输出使用标准库tempfile.mkdtemp原子创建唯一目录，先写读preflight.json验证可用性。配置、原图格式/解码/大小、完整Schema及子Schema、输出路径与初始结果保存均在API请求前检查，request_attempted在请求入口才置true。

新增--e1-04临时授权参数，单次60秒、总期限90秒，默认仍30秒。移除已结束的旧--e1-02入口。本地.env仍配置先前视觉模型，本次仅通过命令进程环境变量VISION_MODEL=qwen4-max选择授权模型，.env与正式默认配置未修改；TEXT_MODEL=qwen3.7-plus保持不变。提示词及正式契约未改，未添加预处理、OCR或业务逻辑。未复制原图。

最小离线验证通过：语法合法、qwen4-max有效配置可通过、默认30/临时60期限正确、连续创建两个目录互不重名且旧标记文件保持、原图与Schema检查通过；离线阶段API被显式阻断，调用次数为0。

```powershell
$env:VISION_MODEL='qwen4-max'
.\.venv\Scripts\python.exe tests/probes/vision.py --image 'D:\document\人工智能创新创业课程\LabelGuard_samples\probe_01\label.jpg' --live --e1-04
```

2026-12-23 12:04:51 UTC仅发出一次真实请求，request_attempted=true、preflight_passed=true，SDK重试为0。实际模型qwen4-max，首正文3.362秒，完整响应14.892秒，含资源清理请求14.893秒，探针总耗时15.065秒。finish_reason=stop、流完整结束、无截断，接收3869字符。

JSON、正式VisionDraft Schema、三类合计≤300及来源归属均通过：ingredients=11、declarations=9、nutrition=7，共27条。Issue为1条，其引用也属于输入图像。原始结果保存于仓库外LabelGuard_samples/probe_01/vision_probe_t8zedkl6/，包含response.txt、parsed.json、result.json及preflight.json。没有覆盖旧记录。

### 独立内容核对

对照原图既有的只裁切放大检查图核对，本次指定核心内容通过，未发现可确认的主配料遗漏、子项错配或百分比归属错误；模糊小字不作逐字完全准确承诺：

- 11个可辨主配料均独立保留，无生产商、电话等非配料杂项。风味酸牛乳text保留9个明确子项，复配着色剂text保留4个子项。按当前平铺对象和父项text表达子项本身合法，不以没有新增层级字段为错误。
- ≥80%归生牛乳、≥55%归风味酸牛乳、草莓与蓝莓分别≥5%，本品生牛乳含量≥44%作为声明保留。菌落数≥1X10^6CFU/g位于动物双歧杆菌乳亚种项；模型对系数位不清楚添加了unclear Issue，仍需原包装确认该细小字符。
- “含有乳及乳制品”声明为contains，未遗漏该关键声明。其他包装声明有额外提取；儿童提示已返回但尾部细字仍待原包装确认，不新增该提示必提要求，也不以它作为本轮核心内容未通过的依据。
- 7行每100g的营养值、单位及NRV与可见原图一致：能量1736kJ/21%，蛋白质6.5g/11%，脂肪5.3g/9%，饱和脂肪1.7g/8%，碳水84.1g/28%，糖37.9g/NRV=null，钠63mg/3%。
- 所有7行serving_amount和serving_unit均为null，没有把净含量250克作为每份量。

本次usage输入3391、输出1604，共4995 Token，费用null。已知用量合计16558 Token（输入12106、输出4452）；既往超时请求usage未知，实际总累计继续未知。本次普通标签的结构及指定核心内容检查通过，不能替代≥30项长表验收或整体E1验收。未继续调用，未提交。
