# FastAPI Task Manager

一个用于学习后端工程实践的 FastAPI 任务管理系统。当前处于**统一异常处理阶段**：数据库结构和错误响应契约已准备完成，但尚未实现注册登录、任务或审计业务接口。

## 当前可用能力

- FastAPI 应用入口和 `/api/v1` 路由聚合点
- 基于环境变量及 `.env` 的类型化配置
- `GET /health` 存活检查
- SQLAlchemy 2.0 Engine、Session 和声明式 Base
- `users`、`tasks`、`audit_logs` 三张表的类型化模型
- 首次 Alembic 迁移：升级创建表、回滚删除表
- 统一异常处理：业务异常、422 参数校验、404/405、未知异常共用一套响应结构
- SQLite 外键约束自动启用
- 非 root 用户运行的 Docker 镜像与 SQLite 持久化卷
- 健康检查、错误契约、SQLite 外键、ORM 默认值/关系、迁移升级与回滚测试

## 设计决策

### 同步 SQLAlchemy，而非异步数据库栈

项目使用普通 `Session` 和同步路由。当前业务规模下，同步实现更直观，也便于理解事务边界。FastAPI 会在工作线程中执行同步路由，避免直接阻塞事件循环。

### Alembic 是唯一表结构来源

应用启动时不会调用 `Base.metadata.create_all()`。正式数据库结构由迁移文件维护，使升级、回滚和团队协作可追踪。首次业务迁移 `22a9aa0b058c` 创建三张表、字段约束、外键、枚举 CHECK 和索引；测试会在临时数据库中实际执行 `upgrade head` 与 `downgrade base`。`alembic check` 用于发现 ORM 模型与迁移结构漂移。

### 枚举存储小写值，并让数据库参与校验

`UserRole`、`TaskStatus` 和 `TaskPriority` 使用 `StrEnum`，但通过 `values_callable` 存成 `user`、`todo`、`medium` 等小写字符串，而不是 Python 成员名。SQLAlchemy 的非原生 Enum 同时生成 CHECK 约束，避免绕过应用直接写入非法值。

### 只对任务使用软删除

`tasks.deleted_at` 为空表示有效，非空表示进入回收状态；任务不物理删除，后续可以恢复。`users` 不软删除，因为当前阶段没有账号注销功能，避免引入未使用的复杂度。

### 审计日志按只追加设计

`audit_logs` 只有 `created_at`，没有 `updated_at`，也不提供修改或删除入口。`details` 使用 JSON 记录变更字段等结构化信息，后续业务阶段会在同一事务中写入审计记录，保证业务成功与日志成功一致。日志不会保存密码、密码哈希或 JWT。

### 索引围绕主要查询路径建立

任务表有 `(owner_id, deleted_at, created_at)` 复合索引，服务于“按用户查询有效任务并按时间排序”；状态和优先级也有单列索引，服务筛选。审计日志按操作者时间、实体对象和操作类型建立索引，避免管理员查询随着数据量增长直接全表扫描。

### 时间统一按 UTC 处理

ORM 默认值使用感知时区的 `datetime.now(timezone.utc)`。SQLite 读取时可能丢失时区信息，因此应用层统一把存储值视为 UTC，不混用本地时间。

### SQLite 显式启用外键

SQLite 默认不一定启用外键约束。项目在每个数据库连接建立时执行 `PRAGMA foreign_keys=ON`，避免模型有外键声明但数据库不实际校验的问题。

### 健康检查不访问数据库

`/health` 是轻量存活检查，只表示 Web 进程能够处理请求。数据库可用性由迁移命令和后续业务测试验证，避免把两种故障混在一起。

### 容器使用单进程和持久化卷

Compose 将 SQLite 文件保存在 `/data` 的命名卷中，容器重建后数据仍保留。容器启动命令先执行 `alembic upgrade head`，再启动 Uvicorn。当前只启动一个 Uvicorn worker，避免把 SQLite 当作高并发生产数据库使用。镜像使用 Python 3.12，并以非 root 用户运行。

### 配置集中管理

`pydantic-settings` 负责类型转换和环境变量读取，`get_settings()` 使用缓存避免反复解析 `.env`。后续测试可以通过清理缓存或依赖覆盖隔离配置。

### 业务异常与 HTTP 表现分离

Service 层只抛 `AppError` 及其子类（`NotFoundError`、`ConflictError` 等），不导入 `HTTPException`。状态码、错误码和响应结构统一由 `app/core/error_handlers.py` 决定，业务代码因此不依赖 Web 框架细节，测试也可以直接断言异常类型。

### 只包装错误响应，不包装成功响应

成功响应直接返回资源本身，失败响应统一为 `{"code", "message", "details"}`。这样前端只在出错时走一条分支，正常路径不需要多解一层 `data` 信封。

### 错误响应不回声请求输入

参数校验失败时，`details` 只包含字段位置、可读消息和错误类型，**不含被拒绝的原始值**。FastAPI 默认 422 会带上 `input`，直接返回会把请求体中的密码或 token 反射到响应和日志里。

### 未知异常只返回固定文案

未捕获异常由兜底处理器记录完整 traceback，但响应固定为 `{"code": "INTERNAL_ERROR", "message": "Internal server error"}`，不暴露堆栈、SQL、文件路径或表名。因此生产运行应保持 `DEBUG=false`：FastAPI 在调试模式下会用 traceback 页面替代自定义 500 处理器。

### 404 与 403 的语义区分

资源不存在用 404；已登录但权限不足用 403；**他人资源一律返回 404**。最后一条避免普通用户通过状态码差异探测某个任务是否存在。

## 错误响应契约

所有非 2xx 响应都是同一结构：

```json
{
  "code": "NOT_FOUND",
  "message": "Task not found",
  "details": null
}
```

| 场景 | HTTP | `code` | `details` |
| --- | --- | --- | --- |
| 参数或请求体校验失败 | 422 | `VALIDATION_ERROR` | 字段数组：`field`、`message`、`type` |
| 未认证 | 401 | `UNAUTHORIZED` | `null` |
| 角色或权限不足 | 403 | `FORBIDDEN` | `null` |
| 资源不存在或不可见 | 404 | `NOT_FOUND` | `null` |
| 状态冲突（重复邮箱、重复恢复） | 409 | `CONFLICT` | 视业务而定，可为结构化对象 |
| 业务规则拒绝请求 | 400 | `BAD_REQUEST` | `null` |
| 未知路径 / 方法不允许 | 404 / 405 | `NOT_FOUND` / `METHOD_NOT_ALLOWED` | `null`；405 保留 `Allow` 头 |
| 未捕获异常 | 500 | `INTERNAL_ERROR` | `null` |

422 的 `details` 示例（`field` 由参数位置拼接，可定位到 `body`、`query` 或 `path`）：

```json
{
  "code": "VALIDATION_ERROR",
  "message": "Request validation failed",
  "details": [
    {"field": "body.email", "message": "value is not a valid email address", "type": "value_error"}
  ]
}
```

`code` 供程序判断，`message` 供直接展示或兜底提示，两者都不包含内部实现细节。

## 数据库结构

## 数据库结构

| 表 | 核心字段 | 约束与用途 |
| --- | --- | --- |
| `users` | `email`、`password_hash`、`role`、时间戳 | 邮箱唯一；角色限定 `user/admin`；密码哈希不会出现在响应中 |
| `tasks` | `owner_id`、`title`、`description`、`status`、`priority`、`due_date`、`deleted_at`、时间戳 | 属于用户；状态/优先级受 CHECK 约束；`deleted_at` 实现软删除 |
| `audit_logs` | `actor_user_id`、`action`、`entity_type`、`entity_id`、`details`、`created_at` | 记录谁对哪个对象做了什么；只允许追加和查询 |

## 本地运行

推荐 Python 3.12；依赖也会在后续提交中持续进行实际安装验证。

```bash
python -m venv .venv
source .venv/Scripts/activate
# macOS/Linux 使用：source .venv/bin/activate
python -m pip install -r requirements-dev.txt
cp .env.example .env
alembic upgrade head
uvicorn app.main:app --reload
```

访问：

- 健康检查：`http://localhost:8000/health`
- OpenAPI 文档：`http://localhost:8000/docs`

## 测试

```bash
pytest
pytest --cov=app --cov-report=term-missing
```

当前 11 项测试覆盖健康检查、统一错误响应（业务异常 / 422 / 404 / 405 / 500 不泄露内部信息）、SQLite 外键启用、ORM 默认值/关系/JSON，以及 Alembic 升级与回滚。迁移测试使用临时数据库，不会污染本地开发数据。每个后续业务阶段会同步增加对应测试，而不是最后统一补测。

`tests/conftest.py` 提供两个夹具：`client` 连接真实应用，`error_client` 连接一个只注册了生产异常处理器、并刻意抛出各类错误的探针应用。这样错误契约可以独立测试，不必为了测试在生产路由里留下假接口。

## 在 PyCharm 中运行

直接用 PyCharm 打开项目根目录：

- 解释器选择 `$PROJECT_DIR$/.venv/Scripts/python.exe`。
- 项目共享运行配置提供 **pytest in tests**，可在右上角运行下拉框中直接选择并点击绿色按钮。
- 测试结果会显示在 PyCharm 的 Run 面板；也可以在 `tests` 目录上右键选择 Run 'pytest in tests'。

如果 PyCharm 尚未识别虚拟环境，在 **Settings → Project → Python Interpreter** 中添加本地 `.venv` 解释器即可。

## Docker Compose

需要本机已安装 Docker，并确保 Docker 服务正在运行：

```bash
docker compose up --build
```

另一个终端可检查容器和迁移状态：

```bash
docker compose ps
docker compose exec app alembic current
```

停止容器但保留数据库卷：

```bash
docker compose down
```

## 环境变量

| 变量 | 本地默认值 | 用途 |
| --- | --- | --- |
| `APP_NAME` | `FastAPI Task Manager` | OpenAPI 应用名称 |
| `ENVIRONMENT` | `development` | 运行环境标识 |
| `DEBUG` | `false` | FastAPI 调试模式 |
| `API_V1_PREFIX` | `/api/v1` | 业务 API 前缀 |
| `DATABASE_URL` | `sqlite:///./task_manager.db` | SQLAlchemy 数据库 URL |

Compose 会将容器内数据库地址固定为 `sqlite:////data/task_manager.db`，确保持久化到挂载卷。

## 后续实施顺序

1. ~~数据模型与首次业务迁移~~（已完成）
2. ~~统一异常处理~~（已完成）
3. 用户注册、JWT 登录与权限依赖
4. 任务 CRUD、查询和软删除
5. 审计日志
6. 核心测试补齐与最终交付整理
