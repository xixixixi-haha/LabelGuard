# LabelGuard
食安哨兵：预包装食品标签采购辅助决策智能体

当前为 E1 基础骨架，不代表 E1 整体验收通过。健康检查、静态工作台和统一错误响应可离线运行；不创建模型客户端，不需要模型密钥。

本地启动（Python 3.11，PowerShell）：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

浏览器访问 http://127.0.0.1:8000/ ，存活检查 http://127.0.0.1:8000/healthz 返回 `{"status":"ok"}`。仅挂载 `app/static/`，不公开项目目录。

配置按进程环境变量、项目根目录 `.env`、默认值的顺序读取，不写入 `.env`。基础启动无需创建 `.env`；需要配置时参考 `.env.example`，仅在不存在私密文件时自行创建，勿覆盖已有文件。模型地址、密钥及模型 ID 均为空占位，不向前端输出配置。正式单次模型调用上限为 30 秒，HTTP 总期限默认 90 秒；配置仅允许下调，探针临时 60 秒授权不进入运行配置。当前没有模型调用，尚不涉及业务调用的期限执行。

`APP_HOST` 默认 `127.0.0.1`，`APP_PORT` 默认 `8000`，平台 `PORT` 优先于 `APP_PORT`。若要按这些配置启动，运行：

```powershell
.\.venv\Scripts\python.exe -m app.main
```

使用 Uvicorn CLI 时，监听地址以其 `--host` / `--port` 参数为准。

当前 HTTP 行为：

| 路径 | 行为 |
|---|---|
| `GET /`、`GET /static/styles.css` | 静态工作台骨架及样式，无虚构分析或评测结果 |
| `GET /healthz` | 200，仅服务存活，不检测模型权限或能力 |
| `GET /api/v1/evaluation/latest` | 无真实评测记录，返回 404 正式 `Error` |
| `GET /api/v1/catalog` | 503 正式 `Error`，目录数据尚未实现 |
| `POST /api/v1/labels/parse`、`POST /api/v1/analyze` | 503 正式 `Error`，未处理输入或调用模型 |

业务路由的 503 使用正式枚举 `provider_unavailable`、`retryable=false`，消息明确说明尚未实现，等待后续阶段开发。未知路径、静态资源错误、方法错误、输入/输出校验及内部异常统一返回 `Error`；不回传异常正文。`request_id` 当前为契约允许的 `null`，尚未进入业务请求关联。无实际可公开评测文件的读取功能，不把测试记录作为评测结果提供。

本次离线验证（测试阻断外部网络，不调用真实模型）：

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_http.py tests/test_config.py -q
```

已有契约模型及契约测试未改动时，无需重跑此前已通过的 5432 项。模型探针是独立手动验证，本次不执行。既有探针证据见 `docs/day1_probe_report.md`：普通标签指定核心内容及原生函数调用已有记录；建议至少 30 项的长配料表完整性仍未验收。未提供真实线上原型链接，也未完成 E2–E5 业务、实际评测与部署。本地服务启动及骨架测试通过不等于整个 E1 或产品验收通过。
