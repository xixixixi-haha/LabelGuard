# LabelGuard 食安哨兵

预包装食品标签辅助解读工作台。当前可在本地运行，暂无公网原型、正式评测结果或可公开的真实样品。三个入口显示素材待准备。使用边界和离线证据见 [Day 4 验收报告](docs/day4_acceptance_report.md)。

## 本机运行

Python 3.11，以下为 PowerShell 命令。已有虚拟环境且依赖齐备时只需最后一行。

~~~powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers --no-access-log
~~~

打开 [工作台](http://127.0.0.1:8000/) 或 [存活检查](http://127.0.0.1:8000/healthz)。首页、静态资源、健康检查和 /api/v1/catalog 无需密钥。发送图片或分析请求可能产生费用。仅检查界面时可先在当前终端设置 $env:MODEL_REQUEST_LIMIT='0'。

服务端读取进程环境变量，优先于私有 .env。变量名见 .env.example。只在授权后配置 MODEL_BASE_URL、MODEL_API_KEY、VISION_MODEL 和 TEXT_MODEL。图片解析使用 /api/v1/labels/parse，分析及追问使用 /api/v1/analyze。视觉上限 60 秒，文本 30 秒，每 HTTP 请求总计 90 秒，重试不重置。停止等待不保证停止计费。无公开评测时 /api/v1/evaluation/latest 返回 404。

## 容器与发布条件

Dockerfile 使用 python -m app.main，APP_HOST=0.0.0.0，端口 PORT 优先于 APP_PORT（默认 8000）。镜像不含 .env，使用平台机密注入。单进程单副本，禁用转发头信任。入口按直接连接地址合计每 600 秒 10 次模型接口请求，最多同时 2 个，超限返回 429。代理后所有用户可能共用额度，需在可信入口验证来源和全局限额。MODEL_REQUEST_LIMIT 是可选的进程生命周期模型接口受理总数，包含无效请求，重启重置。镜像默认 0 拒绝模型接口，本地未配置时只执行频率和并发限制。一次受理可包含多次上游调用，公开前必须单独核实供应商硬额度、HTTPS、手机来源哈希、隐私和教师网络可达性。

~~~powershell
docker build -t labelguard:day4 .
docker run --rm -p 127.0.0.1:18080:8000 labelguard:day4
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
