# LabelGuard Day 4 统一验收报告

## 2026-12-27 收尾验收 · 待总工程师验收

**普通离线回归 6,019 项通过，52.39 秒。真实模型调用和视觉探针均为 0 次。两个真实演示仍阻塞，A11/E4 未通过。** 以下记录以本轮开始时的工作区为基线。后文保留 F、F+、G、G+、H 历史记录，历史计数不累加。

### 工作区与版本

main 与 origin/main 同步，HEAD 为 `6de9299`。开始时 Git 简表有 26 个已修改、28 个未跟踪条目，结束时为 26 和 30，按 Git 默认目录折叠计数。暂存区为空，未提交、推送或新建备份。沿用 01 v1.5、02 v1.7、03 v1.4 和知识库 v1.4。AGENTS.md、冻结规格、HTTP Schema、五节点和模型配置均未改。本轮版本按工作区文件 SHA-256 前 12 位区分。

| 本轮文件 | 版本 | 变更 |
| --- | --- | --- |
| app/agent.py | 3CD58B679C32 | 本轮过敏自述识别和单指标比较范围 |
| app/analysis_result.py | FA2AF9E92F48 | 单指标比较过滤无关补拍 |
| app/verifier.py | 503C9D589897 | 分离明确与可能证据、乳糖依据、缺失提示及漏选纠正 |
| app/static/render.js | 26DC00A0477B | 两个待准备入口的名称 |
| tests/test_day4_allergy.py | BE05B39BBF13 | 新增 10 项专项 |
| tests/test_day4_matrix.py | A8177138700E | 新增 40 项矩阵 |
| tests/workbench_offline.cjs | 9F9C912E97E1 | 桌面和移动入口检查 |
| docs/day4_acceptance_report.md | 2026-12-27 | 本节 |

### 乳制品过敏修复前后

未在仓库找到独立的《Day 4 过敏原场景阻塞诊断报告》。按任务列出的诊断项复现，保留工作区已有实现。开始时标准问句已可用乳清粉和含乳声明形成候选，无需营养表。带空格的“我对 乳制品 过敏”却会要求补营养表，只给配料事实。乳糖配料与可能含牛奶声明并存时，候选只保留乳糖。成员档案的其他结论也可能掩盖漏选。

现在明确自述仅作用于本轮，纯筛查不强制归一化或补拍营养表，混合热量问题仍取数。保留 contains、may_contain 的原词与各自字段，明确匹配优先，可能声明不升级。契约无 free_from 枚举，使用 other 加否定原文，内部按 negative 处理，不能保证安全。仅乳糖时绑定 LG_READ_LACTOSE，不推断乳蛋白或个人耐受。缺项保留提示。漏选时使用原有一次纠正，失败保留已核验项并降级。未改原安全负例。

### 六类能力与异常组

复用 Synthetic、TestClient、合成 Label 及既有生成草稿，按当前工具候选选择并交给实际 Verifier。成功组检查目标字段、规则或独立预期读数，负例另造错误草稿。矩阵首次单跑 40/40，2.84 秒，后续定向和全仓均覆盖。

| 场景 | 通过 | 观察 |
| --- | --- | --- |
| 营养分析 | 5/5 | 单项读数和字段，无关配料缺失不补拍 |
| 减脂与饮食 | 5/5 | 原能量、kcal、NRV、糖、三项估算、实际 50 克折算和局限 |
| 过敏原 | 8/8 | 乳清、定量牛乳、声明极性、乳糖、否定冲突和缺项 |
| 配料解释 | 5/5 | 一般用途、别名、未覆盖降级 |
| 营养知识 | 4/4 | 脂肪、饱和脂肪、蔗糖与乳糖解释的规则绑定 |
| 商品比较 | 5/5 | B 减 A 的正负和零差、份量归一化、不同基准拒比 |
| 异常与证据 | 8/8 | 无效问题、缺失、冲突、旧极性、错单位、错数值、商品错绑、医疗越界 |

- 定向执行 `.venv/Scripts/python.exe -m pytest -q tests/test_day4_allergy.py tests/test_day4_matrix.py tests/test_natural.py tests/test_energy_fallback.py tests/test_day4.py tests/test_verifier.py tests/test_admission.py tests/test_agent.py --tb=short`，248 通过，8.89 秒。保留既有测试，未找到历史 119 项的精确筛选清单，不单独声称复现该批次。
- 普通全仓 `.venv/Scripts/python.exe -m pytest -q` 一次，6,019 通过，52.39 秒，退出码 0。未跳过失败项。合成结果不计入正式金标或真实语义质量指标。
- 本地 Chrome + Playwright 执行 `node tests/workbench_offline.cjs` 默认组和 AGENT_SCENARIOS=1 组，均退出 0。1360×850、390×850 下两个入口可见、横向未越界、均标明素材待准备且无可点击控件。合成上传、裁剪、更正、追问历史、档案增删改及持久化、家庭模式请求、双品、失败重试、会话隔离和 Trace 通过。脚本中的 504 为受控失败路径。未做真机和真实样例点击验收。

### 演示素材与阻塞

Catalog.examples 为空，data 仅有知识库、来源和虚构档案。仓库外 LabelGuard_samples 有探针材料，未找到可用于首页的核验及授权记录，未复制私有数据。仅更新既有占位名称，以下问题用于离线矩阵，未接入首页自动发送。

| 案例及问题 | 核查结果 |
| --- | --- |
| A 减脂与热量分析 · 我想减肥，这个热量高吗，能吃吗？ | probe_01 有人工核查记录，首次请求超时。另见历史 parse.private.json 含 revision 1、营养行及部分配料，整体 partial。未认定为获准案例。合成 rows() 验证能量、糖、结构和份量。 |
| B 乳制品过敏筛查 · 我对乳制品过敏，这款食品能吃吗？ | day3_long_label_01/manual_reference.txt 记录乳成分且声明开头反光，不能据此填补极性或推定授权。合成配料和声明验证明确、可能及无法判断三种路径。 |

02 §6 要求内置样例图片转 Blob 并走解析，03 §6.1 要求完整解析和分析，本次指定复用已有 Label 且禁止重复视觉识别。按 AGENTS.md 暂停冲突接线，待裁决允许复用已核验 Label 的路径及明确样例展示授权。未硬编码答案、伪造 Trace 或用合成数据填充真实入口。第三个双品样例也仍待准备。

语义核验仅覆盖有限词表、规则、受支持的自然表达和当前请求快照。商品、字段和规则在 Claim 中绑定，修订在 label_versions 中绑定，不能鉴别文本与证据完全相同的旧稿或独立证明原图真实性。Mock 选取候选不能证明真实模型的理解、排序、覆盖率或成本。仍需独立金标、真实语言与真机验证。§6 的容器构建、供应商硬限额、隐私、代理、HTTPS 和教师公网访问尚未验收，本轮未安装 Docker、未部署。

---

## 以下为历史记录

2026-12-26 · F / F+ / G / G+ / H 预部署 · 工作区验收，未发布

**最终 G+ 普通离线回归 5,955 项通过，46.59 秒。本轮新增真实模型调用 0 次。** 已完成代码与离线验证，等待总工程师验收。真实语言质量、真实商品和部署仍待验。下列最终记录优先于后附的历史基线。

## 最终 G+ · 自然生成与事实核验

- 当前 HEAD 为 6de92993e038498d11ccc3bf66658163d3cd7186。修改前按 Git 清单独立备份至 D:\document\人工智能创新创业课程\LabelGuard_backup_20261226_152812_178689。82 个必要文件逐件校验 SHA-256，含 26 个已修改和 31 个未跟踪文件。排除 .git、.env、私密运行材料、密钥、虚拟环境与缓存，保留无密钥示例。没有覆盖旧备份。
- [01 v1.5](01_产品与交互规格.md) §3.5 规定按目的作答和默认折叠。[02 v1.7](02_架构与数据契约.md) §4.3 允许改写并分项复核。[03 v1.4](03_知识库与评测规则.md) §4.5 明确三项估算与实际量边界。知识库 v1.4。AGENTS、正式 HTTP Schema、五节点、型号、超时、一次纠正和共享预算不变。
- 相对本次备份，后端涉及 app 下 agent.py、intent.py、verifier.py、semantics.py（新增）、nutrition.py、knowledge.py，数据为 data/knowledge.json 与 sources.json，前端为 app/static 下 app.js、references.js、reports.js、trace.js、styles.css。测试为 tests 下 test_natural.py（新增）、test_day4.py、test_knowledge.py、test_day3_observation.py、agent_browser.cjs、workbench_offline.cjs、workbench_server.py。文档为上述三份规格、本报告及六张 natural-*.png。

### 如何生成、核验和修正

1. app/intent.py 的 structure 与 app/agent.py 的 Analysis 根据问题决定数值、成分、控制体重或完整比较等重点。首选工具后补齐必要检查，简单问答进入 generate，复杂追问保留探索。保留当前完整 Label、有限历史和原生调用关联。程序给出可引用的事实、适用说明和已计算读数，模型可取舍、改写、合并、分段，使用现有 GenerationDraft、Claim.text 和 EvidenceRef。没有新增模型调用环节。
2. app/verifier.py 的 claim_error（283 行）对程序原有表述及对应证据直接复用确定性证明。其他表述由 app/semantics.py 的 verified_language（189 行）、clauses（257 行）、comparison（39 行）处理。先限制当前快照、工具产物、规则、商品、成员和修订，再分解受支持的中文事实。数字须对应营养项、单位、原份量或统一基准。校验双品角色、共同基准、B−A、相对方向、NRV、声明极性和已批准用途。解析不了的断言整条不发布，不从历史或任意字段找同值代替证据。
3. verify（302 行）先检查草稿外层和数量限制，逐项校验，最终再校验正式对象。定位错误条目和白名单类别，保留已核验的独立条目。只向 correct 提供问题位置、错误类别与必要变化，无变化时复用上下文。再失败时仅输出核实内容和程序报告，按信息覆盖降级。无效 JSON、错误外层、超限列表无法安全拆分。局部保留粒度为 Claim，同一条里夹带错误仍会整条拒绝。
4. app/static/reports.js 的 paragraphs（305 行）和 reply（318 行）按回答顺序创建文本和加粗节点，不执行模型 HTML。单图显示完整卡片，附图提问收起分析与证据，连续问答不重复整表，明确要求详细分析或完整比较时展开。部分工具未运行时显示标签原文，可显式复用标签发起完整分析，展开本身不调用模型。固定安全文案保留在最新回答，Trace 分开显示来源、型号与脱敏类别。

**核验边界**　语序、同义词、段落和多事实组合在有限语法内可变。复杂指代、嵌套否定、含蓄因果、多重条件和罕见口语仍可能误拒或误解。能通过格式核验不能证明解答有帮助，自动检查也无法证明任意自然语言语义、图像识别正确性或顾及所有特殊成分。需要实测相关性、拒绝率和首轮成功率。不可从含乳断言乳糖数量，不输出食用许可、个人处方、医疗判断或无依据高低评价。

### 营养结构与依据

保留原七个主题。新增 [国家卫生计生委问答修订版（二十三）](https://amr.hanzhong.gov.cn/hzsjgj/aqbz/201808/9837c0154f0847619dcece2549f30624/files/%E9%97%AE%E7%AD%94.pdf#page=5) 和 [二七区政府公开问答表 2 与碳水化合物口径](https://public.erqi.gov.cn/D48Y/1943216.jhtml)，复用 [NHS 脂肪分类](https://www.nhs.uk/live-well/eat-well/food-types/different-fats-nutrition/) 与 [NIST 热量单位](https://www.nist.gov/glossary-term/19621)。本轮未增加待核实的百科条目。

- app/nutrition.py 的 energy_split（290 行）按相同每 100 g 或每 100 mL 的碳水、脂肪、蛋白质分别乘 17、37、17 kJ/g。糖和饱和脂肪不再加一次。占比分母为三项估算合计。采用有理数计算，展示时修约。缺项、超范围、不可比、子项超母项、特殊供能线索或合计与标示差异超修约容差时跳过。估算区间交叠时不判最大项。末位半单位传播是项目保护条件，不作监管判定。
- consumed（331 行）只使用当前明确的单一食用量，按标示能量折算，辅助千卡除以 4.184。净含量不自动视作摄入，NRV 不作个人配额。合成样本每 100 g 三项分别为 1429.7、196.1、110.5 kJ，合计 1736.3 kJ，碳水约占 82%。如果明确吃 30 g，按包装 1736 kJ/100 g 折算为 520.8 kJ，展示约 521 kJ、约 124 kcal。

### 离线验收与真实复测

- 定向测试中修正了测试夹具误读 RequestContext、浏览器脚本跨环境访问 process 的问题。初组 77 项通过。扩展组 270 通过、2 失败，发现明确单项声明缺少素材，已补齐正反极性并复测两项通过。随后自然语言、核验、Day 4 组 89 通过，最后增加跨商品及特殊成分反例的受影响组 10 通过。各组重叠，不累加。多措辞草稿独立构造，覆盖营养错位、单位/基准、正负差、用户更正、声明、乳糖推断、无依据健康结论、局部错误保留与预算。
- 普通全仓仅执行一次，python -m pytest -q --tb=short --disable-warnings，退出 0，5,955 passed in 46.59s。合成 correct 序列化输入对照 7,104 / 6,530 UTF-8 字节，不能换算为真实节省的 Token 或费用。
- Chrome + Playwright 隔离回环的 NATURAL_CAPTURE 和 AGENT_SCENARIOS 通过。覆盖单图、明确附问、追问、完整报告、比较折叠、复用、显示安全、档案、会话和模拟超时重试。界面使用合成 Label、离线草稿，经实际 HTTP、核验和渲染。截图只证明展示，不能证明真实模型稳定生成。未重跑 Docker 替代、图片膨胀或真实视觉探针。

| 实际界面与合成回答节选 | 桌面 1280 × 890 | 手机视口 390 × 930 |
|---|---|---|
| 减脂追问 · 碳水化合物贡献最多，约占三项估算总量的 82%。你打算吃多少克？ | [桌面](day4_screens/natural-weight.png) | [手机](day4_screens/natural-weight-mobile.png) |
| 简单数值 · 每 100 g 提供 1736 kJ（约 415 kcal）。 | [桌面](day4_screens/natural-simple.png) | [手机](day4_screens/natural-simple-mobile.png) |
| 附图用途 · 谷氨酸钠一般用于增味，可以用来提鲜。依据与完整分析默认收起 | [桌面](day4_screens/natural-ingredient.png) | [手机](day4_screens/natural-ingredient-mobile.png) |

**真实开发观测，来自用户，发生在本次自然生成改造前。** select_tools 输入 4,830 / 输出 163，generate 输入 6,609 / 输出 467，首次 verify 通过，无 correct。总计 12,069 Token，累计模型耗时 11.249 秒。与更早 21,143 Token 样本商品不同，不计算同条件优化比例，未计入本轮调用。

**最小人工复测**　先对照六张截图检查折叠、可读性及标签更正入口。仅由用户明确启动真实复测，按 §7 核实预算与权限，优先在已有 Label 会话依次问热量、减脂结构及实际食用克数。有对应证据时再问配料用途和同基准双品比较。记录每轮首验、错误位置、纠正次数、实际 Token 和时延，人工核对依据及是否出现无关解释。没有授权不上传新图。§6 的 Docker、真实样例、真机和教师公网访问阻塞保持未解除。

---

**以下 §1–§5 为上一轮 5,901 项回归及旧机制的历史快照，旧版逐字候选与界面规则已由上文替代。§6–§7 保留部署限制与操作说明。**

## 1. 基线与变更

- 基线和终检 HEAD 均为 `6de92993e038498d11ccc3bf66658163d3cd7186`。修改前 7 个已修改项、19 个未跟踪项。独立备份保存在 `D:\document\人工智能创新创业课程\LabelGuard_backup_20261226_135823_178746`。按 Git 已跟踪与非忽略新增文件清单复制 70 个文件，逐文件比对 SHA-256，包含未提交工作。排除 .git、环境、缓存、.env 和私密运行记录，仅保留空模板。未执行暂存、清理、提交或推送。
- [01 v1.4](01_产品与交互规格.md) §3.5 增补解释、等待及摘要。[02 v1.6](02_架构与数据契约.md) §4.2 明确简单追问、复杂探索、修正去重和诊断。[03 v1.3](03_知识库与评测规则.md) §1.2、§4.4 登记来源、解释条件及修约。知识库从 v1.1 到 v1.3，以区分未改知识的 03 v1.2。AGENTS.md、schemas/contract.json、正式 HTTP 契约、五节点和超时预算不变。
- F/F+ 保留原生前端、图片选择与用户确认、裁剪及恢复、同源提交、来源哈希、标签修订、三个内存会话。G 保留档案、连续对话、比较、证据、Trace 和合规文案。目录使用真实本地规则和三个虚构档案，未写入演示商品或虚构评测。
- G+ 调整 app/intent.py、agent.py、ingredient_rules.py、nutrition.py、tools.py、knowledge.py、verifier.py、analysis_result.py、静态工作台及 data 下知识与来源。H 调整 app/main.py、config.py、Dockerfile、.dockerignore、.env.example、README。测试使用现有 Mock 及新增定向用例。历史 E1-09 探针仍锁定 v1.1，仅把版本锁提为常量，离线夹具在临时环境显式指定 v1.3，未重跑真实探针。

## 2. 回答、核验与六个离线场景

程序先生成绑定字段和适用规则的完整句子，模型只能选取、排序。Verifier 继续检查正式草稿、请求快照、必要检查、商品/字段/规则和候选全文，逐条去重。错误允许一次修正，再失败保留可核验部分。无昵称下发，不接受模型自创数字、来源、用途、食用裁决。界面按受控模板映射商品和本地成员，优先呈现知识与比较解释，保留折叠证据、用户更正及固定 notice。

| 测试问题 | 真实执行过的合成断言或观察 | 限制 |
|---|---|---|
| 减肥、热量高吗、能吃吗 | 每份 76 g，1527 kJ，约 365 kcal，原标签 NRV 18%，每100 g 约 2009 kJ。含参考值意义、高低判断局限与个人边界。无关 other 不产生补拍 | 不设高热量线，不给处方或个体适用裁决。缺能量时按目标提示核对 |
| 为什么配料里会有棕榈油 | 独立配料字段绑定油炸方便面的一般用油说明 | 不推断厂商实际目的或添加量 |
| 谷氨酸钠是什么，有什么作用 | 说明谷氨酸的钠盐及增味、鲜味，绑定原字段与用途规则 | 不推断健康影响，其他配料的证据不能替换 |
| 无蔗糖为什么还有糖 | 糖字段 2 g，解释蔗糖与其他糖的范围，可举果糖为例 | 不据问题认定包装有声明，不从碳水反推 |
| 乳糖不耐受与乳成分有什么区别 | 明确含乳成分的声明支持来源、消化和免疫概念解释 | 可能含有不作实含，不能确认乳糖含量、耐受或过敏诊断 |
| 两款同基准差异 | A 每100 g 1800 kJ，B 每50 g 800 kJ，折算 1600 kJ，B − A 为 −200 kJ。混用 g/mL 的反例差值为空 | 不评价总体优劣，保留缺失原因 |

原始值及差值继续使用精确有理数计算、按未修约值判阈。展示时能量与 mg 默认整数，g 默认一位小数，必要时增位，保留原文。原标签 NRV 和归一化参考按独立基准展示。kcal 仅辅助阅读，直接以不支持单位标示时不可反算。纯术语、单一营养问题在检查齐备后走无工具生成，复杂问题保留原生工具探索。未知用途或不支持单位按受控限制回答，不单为知识不足要求重拍。意图映射为有限规则，复杂口语和复合配料的解释覆盖仍有限。

## 3. 知识来源与适用边界

17 条来源、51 条规则。七个主题沿用 project_policy 的 conditions、source_ids 和 locator，未把用途混入过敏原别名。固定只读，离线运行不联网。以下按 2026-12-26 查阅版本核实，完整 URL、来源标识和定位见 [来源登记](../data/sources.json) 与 03 §1.2。网页版本按查阅日，现行参考沿用 GB 28050—2011，项目登记的 2025 版替代日为 2027-03-16，上线前复核，不混用。

| 主题 | 经核对的原文位置 | 启用范围 |
|---|---|---|
| 能量 / NRV / kcal | [卫健委 GB 28050—2011](https://www.nhc.gov.cn/sps/c100088/201111/714fdca49f15450580fc03a2ee3163f9/files/1732844863395_24655.pdf) §2.6、附录 A，[NIST Calorie](https://www.nist.gov/glossary-term/19621) 2023 的 4.184 J/cal | 可靠 kJ 除以 4.184，NRV 供比较，不作个体配额 |
| 脂肪 | [NHS Facts about fat](https://www.nhs.uk/live-well/eat-well/food-types/different-fats-nutrition/) 供能和必需脂肪酸 | 可靠脂肪字段，不推断减重效果 |
| 饱和脂肪 | 同一 NHS 原文的饱和及不饱和脂肪分类 | 可靠字段，解释从属关系，不重复加总或推断疾病风险 |
| 棕榈油 | [MPOB Palm Oil Technical Bulletin](https://palmoilis.mpob.gov.my/publications/POTB/59dc42aff032c-potbv6n4.pdf#page=3) 2000 年 7–8 月，方便面炸制段 | 独立、可靠正向配料，只举一般工艺 |
| 谷氨酸钠 | [FDA 定义](https://www.fda.gov/food/food-additives-petitions/questions-and-answers-monosodium-glutamate-msg) 及 [FDA 技术功能](https://hfpappexternal.fda.gov/scripts/fdcc/index.cfm?id=MONOSODIUMGLUTAMATE&set=FoodSubstances) 项 | 同上，不认定国内使用许可 |
| 无蔗糖与无糖 | [北京市市场监管局 2021 年问答](https://scjgj.beijing.gov.cn/hdjl/xfts/202104/t20210422_2366291.html) 无蔗糖段，S_28050 附录 C | 结合糖字段或明确原文，不能代替合规判定 |
| 乳成分和乳糖 | [Health Canada](https://www.canada.ca/en/health-canada/services/food-nutrition/reports-publications/food-safety/milk-priority-food-allergen.html) 乳蛋白过敏问答及 [NIDDK](https://www.niddk.nih.gov/health-information/digestive-diseases/lactose-intolerance/definition-facts) 消化和免疫区别 | 正向乳来源词及规则，限术语解释 |

七项限定内容均已启用，无待补齐的基础条目。未启用的推断包括具体厂商工艺/剂量、乳糖实测量、个人安全判定和高热量阈值。若需前两类产品特定事实，须另取得厂家明示或可靠检测材料。个人医学判断与减重处方不纳入本项目。

## 4. 测试证据

| 范围 | 结果 |
|---|---|
| 定向 pytest，day4、agent、knowledge、verifier、tools | 首轮 307 通过、2 失败，20.77 秒。旧 Mock 读取修正消息中已去重的 allowed、比较断言使用旧文案。改为读取最近候选并核对新版有符号差值，失败两项复测通过，4.36 秒 |
| 预部署、HTTP、配置、G+ 及历史离线入口 | 首轮 57 通过、1 失败，9.23 秒。测试捕获了错误的异常子类，改为与服务一致的 Starlette HTTPException。该项和两项新增反例共 3 项通过，1.48 秒 |
| 最后定向筛选 | 69 通过、57 未选中，1.92 秒。覆盖解释、适用范围、错绑、单位、边界、比较、限流等。不同批次不累加 |
| 普通全仓 | 一次执行 python -m pytest -q --tb=short，退出 0，5,901 通过、0 失败、0 跳过，17.05 秒。conftest 隔离私密配置并阻断外部网络 |
| 浏览器 | Chrome + Playwright 连接独立回环端口，使用 tests/workbench_server.py。此前异步等待断言在请求结束前读取分析数、证据或 JPEG Label，改为等待渲染的 busy 结束；另一次定位到折叠的旧说明，改为检查最新回答。分场景复测通过。全仓后仅完善截图服务和截图断言，最终截图模式通过，未重复全仓 |

浏览器脚本分别跑默认路径、JPEG_SCENARIOS、AGENT_SCENARIOS 和 DAY4_CAPTURE。高频隔离夹具只在测试进程替换受理限制，限流另用未替换的 ASGI 服务验证。截图服务的延迟由浏览器拦截控制。合成结果由 Mock 选择受控候选，不能代表真实模型选择质量。

| 01 验收 | 已验证范围与余项 |
|---|---|
| A01–A02 | 选择不上传、A/B 独立、补拍与去重、跨品拒绝、触控裁剪、EXIF、恢复原图、超限和 JPEG 二次确认、上传哈希、纠正及修订重新分析通过。实拍识别准确率待验 |
| A03–A05 | 通用速查、三个演示档案、本地增删改、恢复、关注排序、切换复用、个人和两人家庭分项证据通过。A05 同一真实商品双成员待验 |
| A06–A09 | 双品同基准及不可比、家庭摘要、缺失与部分结果、800 字与输入法、附图首问和持续追问、错误重试、核验拒绝/修正/降级、三会话切换删除与迟到响应、文本注入防护均有离线覆盖 |
| A10 | 日志、来源白名单、核验错误类别过滤、空评测状态通过。真实评测尚未执行 |
| A11 | 未通过素材验收。Catalog.examples 为空，三个入口显示待准备，不使用测试图片填充 |
| A12 | 桌面和手机宽度、等待阶段、秒数、停止等待和计费提示、执行摘要、减少动态效果已测。真实软键盘、摄像头权限及教师网络待验 |

### 实际浏览器截图

全部为本机隔离服务的实际界面。食品名、字段和附件是合成测试输入，不用于真实食品结论。运行耗时包含受控等待，不能用于生产性能统计。

[等待与停止入口](day4_screens/waiting.png) · [完整分析和配料释义](day4_screens/analysis.png) · [热量追问与依据](day4_screens/energy.png) · [附图问题](day4_screens/attached.png) · [家庭分析](day4_screens/family.png) · [双品比较](day4_screens/comparison.png) · [手机追问](day4_screens/mobile.png) · [手机附图](day4_screens/attached-mobile.png)

## 5. 用量和图像

修复前用户 Trace 截图记录为视觉 5,765、单品 12,172、追问 21,143，共 39,080 Token。追问输入/输出依次为 4,253/55、7,251/634、8,381/569。首次 verify 失败，correct 后 reverify 完成，具体拒绝类别和草稿不可还原。另有 [Day 3 独立记录](day3_acceptance_report.md) 的个人分析 27,093 Token，不合并统计。

此次真实调用为 0，费用和优化后真实 Token 均未测。模拟单一追问首轮选工具、第二次无工具生成，故意错误后一次修正，保留工具历史与错误类别。最终合成钠案例用相同序列化方式比较 messages，重复附加候选时 6,410 字节，去重后 5,836 字节。早期文案版本为 6,312 与 5,783 字节。单位为 UTF-8 字节，不是供应商 Token 或费用。仍发送完整 Label、必要工具与有限历史，未使用投影、编号协议或新模型。

Day 3 的离线 JPEG 4,380,224 字节转 PNG 13,601,448 字节。本轮随机图原始 PNG 23,075,227 字节，裁剪 PNG 10,949,622 字节，确认 JPEG 3,247,174 字节，后端重新编码 PNG 9,593,918 字节。重编码和 Base64 增加内存、传输及超时压力。维持现有策略。后续可在核实供应商格式、方向、哈希和可读性后单独对照原 JPEG 透传与无损 PNG，不自动压缩或缩放。

## 6. H 预部署与发布阻塞

- 原 Docker 清单缺少运行模块、静态 JS 和 data。已修复允许清单，复制 app、schemas、data，容器 10001 非 root，入口 python -m app.main，PORT 优先，默认 8000，/healthz 检查。依赖 37 个固定版本与本机逐项一致，pip check 无冲突。未发现 Docker 命令或默认 Docker Desktop 可执行文件，未构建镜像，未验证 Linux 安装、容器身份和真实 HEALTHCHECK。
- 以临时目录按允许清单复制 41 个文件，清空模型配置，使用独立 127.0.0.1:55985 和 PORT 启动，/、17 个静态文件、/healthz、/api/v1/catalog 成功，三个虚构档案，零商品，/.env 和 /data/knowledge.json 返回 404。验证后进程已停止。这是本地替代验证。
- 单进程共享受理限制为每直接来源 600 秒 10 次、并发 2、计数表 4,096 项，满表拒绝新来源。解析和分析共用预算，保留模型信号量及 60/30/90 秒限制。默认入口关闭代理头信任和访问日志。模型密钥只从服务端配置读取，.env 被忽略，镜像不复制，未查看真实密钥。部署时需要验证代理后来源，单副本限制不覆盖其他实例。
- MODEL_REQUEST_LIMIT 是可选的每进程模型接口受理上限，含无效请求，重启归零。镜像默认 0，模型接口返回 429，静态与目录仍可用。本地未配置时按频率与并发限制。不能替代供应商账单硬上限。公网前须确认平台机密、供应商硬额度、日志脱敏和单实例可信入口。
- 未向公网发布，没有已验证教师链接。需在教师网络实际验证 HTTPS、证书、上传大小及响应期限。前端依赖 [Web Crypto](https://developer.mozilla.org/en-US/docs/Web/API/Crypto/subtle) 和 [安全上下文](https://developer.mozilla.org/en-US/docs/Web/Security/Defenses/Secure_Contexts)，手机访问普通局域网 HTTP 地址不等于访问本机回环。拍照入口使用 [capture 提示](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Attributes/capture)，须在真机验证系统相机、相册和权限拒绝路径。

## 7. 启动和人工验收

已有虚拟环境时在项目根目录运行。若只查界面，先在独立 PowerShell 终端设置 $env:MODEL_REQUEST_LIMIT='0'。未设置且本地已有密钥时，发送可能计费。

~~~powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers --no-access-log
~~~

1. 打开 [本地工作台](http://127.0.0.1:8000/)，检查健康、目录、档案、三会话及待准备素材。容器条件就绪后按 [README](../README.md) 构建并在未占用端口只绑定回环，先验静态资源和禁用模型的路径。
2. **仅由用户明确启动真实复测**。先核对预算、供应商权限和已授权开发 Label 修订。优先复用已有 Label 按六个场景逐项测试；当前页面刷新不保留 Label，需复用尚在内存的会话或已授权本地请求材料。缺少对应证据时验证受控降级，禁止以模型猜测填空。
3. 记录每次真实工具 origin、检查补齐、首次核验、修正、实际模型、耗时、Token 与可取得费用。首个简单热量问题优先检查每份和每100 g、单位、参考意义及无个体裁决；复合问题验证继续探索。仅在另获授权后做新图解析。保留集不参与调参。
4. 人工补齐三个获授权且逐字核实的商品样例、真机验证和独立金标评测。完成账单硬限额、隐私、教师访问和实际部署核验前，不宣称 A11、E5 或公开交付完成。

## 8. 工作区终检

HEAD 未变。Git 逐文件统计为 26 个已修改、39 个未跟踪，未暂存、未提交、未推送。git diff --check 退出 0，仅 index.html、test_http.py 有 Windows 换行提示。以下为本轮 git status --short，未跟踪目录按默认折叠。

~~~text
 M .dockerignore
 M .env.example
 M Dockerfile
 M README.md
 M app/agent.py
 M app/analysis_result.py
 M app/config.py
 M app/ingredient_rules.py
 M app/knowledge.py
 M app/main.py
 M app/nutrition.py
 M app/static/index.html
 M app/static/styles.css
 M app/tools.py
 M app/verifier.py
 M data/knowledge.json
 M data/sources.json
 M docs/01_产品与交互规格.md
 M docs/02_架构与数据契约.md
 M docs/03_知识库与评测规则.md
 M tests/probes/day3_live.py
 M tests/test_agent.py
 M tests/test_day3_observation.py
 M tests/test_http.py
 M tests/test_knowledge.py
 M tests/test_verifier.py
?? app/intent.py
?? app/semantics.py
?? app/static/agent.js
?? app/static/api.js
?? app/static/app.js
?? app/static/crop.js
?? app/static/images.js
?? app/static/navigation.js
?? app/static/profiles.js
?? app/static/references.js
?? app/static/render.js
?? app/static/reports.js
?? app/static/schema.js
?? app/static/selection.js
?? app/static/state.js
?? app/static/trace.js
?? app/static/validation.js
?? data/demo_profiles.json
?? docs/day4_acceptance_report.md
?? docs/day4_screens/
?? tests/agent_browser.cjs
?? tests/test_admission.py
?? tests/test_day4.py
?? tests/test_natural.py
?? tests/workbench_offline.cjs
?? tests/workbench_server.py
~~~
