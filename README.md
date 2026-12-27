# LabelGuard 食安哨兵

[在线体验（魔搭，HTTPS 免登录）](https://modelscope.cn/studios/xixilars/labelguard-demo) · [GitHub 源码](https://github.com/xixixixi-haha/LabelGuard) · [Day 5 部署与人工验收记录](docs/day5_acceptance_report.md)

LabelGuard 辅助解读预包装食品标签。线上独立部署包提供两张团队实拍的案例图片。本地基线的案例素材仍为占位，体验以下流程请使用线上版本。

## 体验两个案例

点击首页案例会填入图片和可编辑的提示词。确认后点击“发送”才会开始分析。

1. **酸奶块减脂热量分析**。选择减脂热量分析案例，确认图片为酸奶块并发送。收到结果后，在同一对话中直接追问“吃 30 克是多少千焦、多少千卡？”，无需重新上传图片。
2. **快熟面乳制品过敏筛查**。回到首页，选择过敏原风险筛查案例，确认图片为快熟面、筛查对象为乳制品过敏者后发送。对照包装查看含乳声明和配料表中的酪蛋白酸钠。

结果仅供辅助核对。图片模糊、字段缺失或知识库未覆盖时，结论可能受限。未检出风险不能保证可安全食用。发送的图片会交给模型服务，请避开个人信息。

两个案例仅用于演示。正式独立对照评测、生产环境代理 IP 识别及全局支出保护的完整验收、独立 HTTP 接口状态码核验和手机真机验收均未完成。

## 本机运行

使用 Python 3.11。主要依赖包括 FastAPI、Uvicorn、OpenAI SDK、HTTPX、Pillow、Pydantic、jsonschema、python-multipart 和 python-dotenv，完整版本见 [requirements.txt](requirements.txt)。

以下为 PowerShell 命令。已有虚拟环境且依赖齐备时只需最后一行。
~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers --no-access-log
~~~

打开 [工作台](http://127.0.0.1:8000/) 或 [存活检查](http://127.0.0.1:8000/healthz)。首页、静态资源、健康检查和 /api/v1/catalog 无需密钥。发送图片或分析请求可能产生费用。仅检查界面时可先在当前终端设置 $env:MODEL_REQUEST_LIMIT='0'。

服务端读取进程环境变量，优先于私有 .env。变量名见 .env.example。只在授权后配置 MODEL_BASE_URL、MODEL_API_KEY、VISION_MODEL 和 TEXT_MODEL。图片解析使用 /api/v1/labels/parse，分析及追问使用 /api/v1/analyze。视觉上限 60 秒，文本 30 秒，每 HTTP 请求总计 90 秒，重试不重置。停止等待不保证停止计费。按接口约定，无公开评测时 /api/v1/evaluation/latest 返回 404。

## 容器与发布条件

魔搭使用独立部署包（45 个文件），通过 Docker 云端构建，免费 CPU 2 核、8 GB 内存，部署包的 Dockerfile 已适配 7860 端口。以下命令针对仓库基线。

本仓库 Dockerfile 使用 python -m app.main，APP_HOST=0.0.0.0，端口 PORT 优先于 APP_PORT（默认 8000）。镜像不含 .env，使用平台机密注入。单进程单副本，禁用转发头信任。入口按直接连接地址合计每 600 秒 10 次模型接口请求，最多同时 2 个，超限返回 429。代理后所有用户可能共用额度，需在可信入口验证来源和全局限额。MODEL_REQUEST_LIMIT 是可选的进程生命周期模型接口受理总数，包含无效请求，重启重置。镜像默认 0 拒绝模型接口，本地未配置时只执行频率和并发限制。一次受理可包含多次上游调用，生产使用前仍需单独核实供应商硬额度、HTTPS、手机来源哈希、隐私和教师网络可达性。

~~~powershell
docker build -t labelguard:local .
docker run --rm -p 127.0.0.1:18080:8000 labelguard:local
~~~

## 隔离验证

~~~powershell
.\.venv\Scripts\python.exe -m pytest -q
$env:PYTHON=(Resolve-Path .venv/Scripts/python.exe).Path
node tests/workbench_offline.cjs
$env:AGENT_SCENARIOS='1'
node tests/workbench_offline.cjs
~~~

浏览器脚本需可解析的 Playwright 和本机 Chrome，使用隔离回环服务和合成数据。普通 pytest 阻断外部网络。真实模型探针须独立授权，不属于上述命令。
