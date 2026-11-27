# FastAPI Task Manager

一个用于学习后端工程实践的 FastAPI 任务管理系统。六个阶段已全部完成：注册、JWT 登录、`/users/me`、管理员 CLI、任务 CRUD（分页筛选排序、软删除与恢复）、审计日志查询，以及 119 项测试（语句覆盖 99.9%、分支覆盖 97.8%）。

## 当前可用能力

- FastAPI 应用入口和 `/api/v1` 路由聚合点
- 基于环境变量及 `.env` 的类型化配置
- `GET /health` 存活检查
- SQLAlchemy 2.0 Engine、Session 和声明式 Base
- `users`、`tasks`、`audit_logs` 三张表的类型化模型
- 首次 Alembic 迁移：升级创建表、回滚删除表
- 统一异常处理：业务异常、422 参数校验、404/405、未知异常共用一套响应结构
- 注册、OAuth2 密码登录、JWT 校验与 `GET /users/me`
- Argon2id 密码哈希；管理员只能通过 CLI 创建或提升
- 任务 CRUD，按状态/优先级/关键字筛选，按创建时间/更新时间/截止时间排序
- 基于 `deleted_at` 的软删除：回收站视图、恢复、重复删除幂等
- 归属校验：普通用户只能操作自己的任务，管理员可操作全部
- 审计日志：注册、登录、任务增删改恢复自动留痕，与业务写入同一事务
- `GET /audit-logs` 管理员分页查询，可按动作、对象、操作者筛选
- SQLite 外键约束自动启用
- 非 root 用户运行的 Docker 镜像与 SQLite 持久化卷
- 119 项测试、覆盖率门槛 `fail_under = 95`，覆盖错误契约、认证与权限、任务 CRUD 与查询、审计写入与回滚、CLI 交互、会话释放、SQLite 外键、ORM 关系与迁移升级/回滚

## 设计决策

### 同步 SQLAlchemy，而非异步数据库栈

项目使用普通 `Session` 和同步路由。当前业务规模下，同步实现更直观，也便于理解事务边界。FastAPI 会在工作线程中执行同步路由，避免直接阻塞事件循环。

### Alembic 是唯一表结构来源

应用启动时不会调用 `Base.metadata.create_all()`。正式数据库结构由迁移文件维护，使升级、回滚和团队协作可追踪。首次业务迁移 `22a9aa0b058c` 创建三张表、字段约束、外键、枚举 CHECK 和索引；测试会在临时数据库中实际执行 `upgrade head` 与 `downgrade base`。`alembic check` 用于发现 ORM 模型与迁移结构漂移。

### 枚举存储小写值，并让数据库参与校验

`UserRole`、`TaskStatus` 和 `TaskPriority` 使用 `StrEnum`，但通过 `values_callable` 存成 `user`、`todo`、`medium` 等小写字符串，而不是 Python 成员名。SQLAlchemy 的非原生 Enum 同时生成 CHECK 约束，避免绕过应用直接写入非法值。

### 只对任务使用软删除

`tasks.deleted_at` 为空表示有效，非空表示进入回收状态；任务不物理删除，后续可以恢复。`users` 不软删除，因为当前阶段没有账号注销功能，避免引入未使用的复杂度。

软删除的状态规则集中写在 `task_service` 里，三条容易分歧的地方都做了明确选择：

| 场景 | 行为 | 理由 |
| --- | --- | --- |
| 重复 `DELETE` | 仍返回 204，且不重写 `deleted_at` | 幂等：网络重试不该报错，也不该改动原始删除时间 |
| 对已删除任务 `PATCH` | 409 `ConflictError` | 编辑一个"已删除"的对象没有明确语义，先恢复再改更清楚 |
| 读取已删除任务详情 | 200，`deleted_at` 非空 | 回收站视图里能列出来的条目，就应该能点开，否则列表与详情自相矛盾 |

### 用 `deleted_at` 而不是 `is_deleted` 布尔列

时间戳同时编码了两个信息：**是否删除**和**什么时候删除的**。布尔列要回答"三天前删了什么"就得再加一列，而时间戳一个字段就够；同时 `WHERE deleted_at IS NULL` 能直接命中 `(owner_id, deleted_at, created_at)` 复合索引。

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

### 密码只存 Argon2id 哈希

`pwdlib` 的 `PasswordHash.recommended()` 使用 Argon2id，哈希串自带盐和参数，因此后续提高计算成本不会让旧密码失效。`UserRead` 不声明 `password_hash` 字段，序列化层面就没有泄漏路径。哈希损坏时 `verify_password` 返回 `False` 而不是抛异常，避免一行坏数据让登录接口 500。

### JWT 只做身份证明，权限每次查库

令牌里只有 `sub`（用户 ID）、`iat`、`exp`、`type`，**不包含角色**。每次请求由 `get_current_user` 从数据库读取角色，这样把管理员降级后立即生效，而不是等到令牌过期。`decode_access_token` 显式传入算法列表并要求 `exp/iat/sub` 三个声明，阻断 `alg: none` 与算法混淆攻击。

### 只发 Access Token

不实现 Refresh Token：当前没有前端和长时间会话需求，多一套刷新与撤销逻辑只会增加未验证的复杂度。令牌 60 分钟过期，读取 `ACCESS_TOKEN_EXPIRE_MINUTES` 可调。

### 登录失败不区分原因

邮箱不存在和密码错误返回同一条 `Incorrect email or password`，且都带 `WWW-Authenticate: Bearer`，避免接口被用来枚举已注册邮箱。

### 角色只能由 CLI 授予

注册请求的 `role` 字段会被忽略（schema 里没有该字段），接口层没有任何提升角色的入口。管理员通过 `python -m app.cli create-admin` 创建或提升；已存在的账号会被提升为 `admin`，密码仅在显式传入时重置。

### 非开发环境必须配置密钥

`JWT_SECRET_KEY` 默认值是 `change-me-in-production`。当 `ENVIRONMENT` 不是 `development` 且仍在使用默认值时，`Settings` 校验直接失败，进程起不来——与其带着公开密钥上线，不如启动就报错。

### PATCH 区分"没传"和"传了 null"

`TaskUpdate` 每个字段都可省略，一律用 `model_dump(exclude_unset=True)` 取出**客户端真正发过的字段**，因此：

- 省略 `description` → 保持原值；
- `{"description": null}` → 清空；
- `{"title": null}` → 400，因为 `title` 是 NOT NULL 列，清空它属于客户端 bug，不该变成 SQLite 的 IntegrityError（500）；
- `{}` → 400 `No fields to update`，空更新几乎总是客户端拼错了请求体，静默成功会掩盖问题。

### 关键字搜索转义 LIKE 通配符

`keyword` 参数走 `title ILIKE '%<keyword>%'`。如果直接拼接，用户输入 `%` 会匹配全部任务、输入 `a_c` 会匹配 `abc`——这不是 SQL 注入（SQLAlchemy 仍然参数化绑定），但行为是错的。`_escape_like()` 会把 `\`、`%`、`_` 转义并配合 `escape="\\"`，让搜索框按字面意思工作，并有测试覆盖。

### 分页的总数用独立 count

`total` 来自 `SELECT count(*)` 而不是 `len(items)`：一页只有 `size` 行，用结果长度当总数会直接把"共多少页"算错。`size` 上限 100、`page` 最小 1 由 `Query(ge=..., le=...)` 在进入业务前挡住，越界返回 422。`pages` 由服务端统一计算，空结果是 0 页而不是 1 页。

### 排序用白名单，并保证顺序稳定

`?sort=` 的值通过 `SORT_COLUMNS` 字典映射到真实列，参数永远没法直接进入 `order_by`。每个排序都会追加主键作为**次级排序键**——时间戳相同（测试和批量插入时很常见）时，没有次级键会导致翻页出现重复或漏项。

截止时间排序额外把 `due_date IS NULL` 放在第一排序位，让"没有期限"的任务在升降序里都排在最后：把 NULL 当成最早时间会得到反直觉的结果。

### 归属校验放在服务层，他人资源返回 404

`get_task_for_user()` 同时完成"存在性 + 可见性"判断，四个写接口和详情接口都复用它，避免某个路由漏写校验。不可见的任务一律 404 而不是 403——403 会告诉探测者"这个 ID 确实存在"。列表接口的 `owner_id` 过滤同样在服务层完成，路由无法遗忘。

### 审计日志与业务写入共享一次 commit

服务层先 `flush()` 拿到主键，再 `record()` 添加日志行，最后一次 `commit()`。`record()` 自己**从不提交**：如果它单独提交，业务写入随后失败就会留下一条"记录了但实际没发生"的日志，审计反而变成误导。

反过来也成立——日志写入失败时业务必须回滚。`test_business_write_is_rolled_back_when_the_log_fails` 用 monkeypatch 让 `record()` 抛异常，断言任务没有被写入。这是"同事务"唯一可观察的证据，否则它只是一句注释。

### 审计日志只追加，且只能由服务写入

没有 `POST /audit-logs`：能创建日志行的客户端也能伪造历史。也没有修改和删除接口，`audit_logs` 表不设 `updated_at`。日志由业务操作作为副作用产生，读接口只有管理员的 `GET`。

### 失败登录不写日志

只记录成功登录。失败尝试如果落库，一来密码爆破脚本可以随意撑大表，二来每条失败记录都暗示"这个邮箱存在还是不存在"，反而成了一个枚举通道。失败登录该进的是 WAF 或限流计数，不是业务审计表。

### 只记录真正发生变化的字段

`PATCH` 会先比较新旧值，只有值确实变化才写入 `{"from": ..., "to": ...}`；重发当前值是 no-op，不产生日志行。重复 `DELETE` 同理——幂等操作不该在审计里留下多条"删除"。

### `entity_id` 必须与 `entity_type` 同时使用

任务 1 和用户 1 同时存在，只按 ID 查询会把两类对象混在一起。路由层强制要求二者成对出现，缺少类型直接返回 400，而不是返回一份含义不明的结果。

## 接口一览

| 方法与路径 | 权限 | 说明 |
| --- | --- | --- |
| `GET /health` | 公开 | 存活检查，不访问数据库 |
| `POST /api/v1/auth/register` | 公开 | 注册；成功 201；邮箱重复 409；`role` 恒为 `user` |
| `POST /api/v1/auth/login` | 公开 | OAuth2 密码登录，`username` 填邮箱，返回 `access_token` |
| `GET /api/v1/users/me` | 登录用户 | 返回当前账号，不含密码哈希 |
| `POST /api/v1/tasks` | 登录用户 | 创建任务；201；`owner_id` 取自令牌 |
| `GET /api/v1/tasks` | 登录用户 | 分页列表；普通用户只见自己的，管理员见全部 |
| `GET /api/v1/tasks/{id}` | 所有者/管理员 | 任务详情；软删除的任务也返回，带 `deleted_at` |
| `PATCH /api/v1/tasks/{id}` | 所有者/管理员 | 部分更新；已删除任务 409；空 body 400 |
| `DELETE /api/v1/tasks/{id}` | 所有者/管理员 | 软删除；204；重复调用仍 204 |
| `POST /api/v1/tasks/{id}/restore` | 所有者/管理员 | 恢复；未删除任务 409 |
| `GET /api/v1/audit-logs` | 仅管理员 | 审计日志分页查询；普通用户 403 |

`/tasks` 列表查询参数：

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `page` | `1` | 页码，最小 1 |
| `size` | `20` | 每页数量，1–100，超过返回 422 |
| `status` | 不限 | `todo` / `in_progress` / `done` |
| `priority` | 不限 | `low` / `medium` / `high` |
| `keyword` | 不限 | 匹配标题，忽略大小写，`%`、`_` 按字面处理 |
| `view` | `active` | `active` 未删除 / `trashed` 回收站 / `all` 全部 |
| `sort` | `created_at` | `created_at` / `updated_at` / `due_date` |
| `order` | `desc` | `asc` / `desc` |

响应统一为分页信封，空结果是 `pages: 0`：

```json
{"items": [], "total": 0, "page": 1, "size": 20, "pages": 0}
```

`/auth/register` 请求体：

```json
{"email": "alice@example.com", "password": "password123"}
```

密码长度 8–128。`/auth/login` 使用 `application/x-www-form-urlencoded` 而非 JSON，这是 OAuth2 密码流的规定，也让 Swagger 的 Authorize 按钮开箱可用。

`/audit-logs` 查询参数：

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `page` / `size` | `1` / `20` | 同任务列表，`size` 上限 100 |
| `action` | 不限 | `USER_REGISTERED`、`USER_LOGGED_IN`、`TASK_CREATED`、`TASK_UPDATED`、`TASK_DELETED`、`TASK_RESTORED` |
| `entity_type` | 不限 | `USER` / `TASK` |
| `entity_id` | 不限 | 被操作对象 ID，**必须与 `entity_type` 同时提供**，否则 400 |
| `actor_user_id` | 不限 | 操作者用户 ID |

结果按 `created_at DESC, id DESC` 排序，`id` 兜底保证同一毫秒内写入的多行也有稳定顺序。单条记录形如：

```json
{
  "id": 7,
  "action": "TASK_UPDATED",
  "entity_type": "TASK",
  "entity_id": 3,
  "details": {"changes": {"status": {"from": "todo", "to": "done"}}},
  "created_at": "2026-11-27T12:30:11.482913",
  "actor": {"id": 2, "email": "alice@example.com"}
}
```

`actor` 为 `null` 表示操作者账号已被删除——外键是 `ON DELETE SET NULL`，让历史记录比用户活得更久。日志本身不记录密码、密码哈希或令牌，`test_details_never_contain_the_password` 会对整个响应体做字符串检查。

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

| 表 | 核心字段 | 约束与用途 |
| --- | --- | --- |
| `users` | `email`、`password_hash`、`role`、时间戳 | 邮箱唯一；角色限定 `user/admin`；密码哈希不会出现在响应中 |
| `tasks` | `owner_id`、`title`、`description`、`status`、`priority`、`due_date`、`deleted_at`、时间戳 | 属于用户；状态/优先级受 CHECK 约束；`deleted_at` 实现软删除 |
| `audit_logs` | `actor_user_id`、`action`、`entity_type`、`entity_id`、`details`、`created_at` | 记录谁对哪个对象做了什么；只允许追加和查询 |

## 本地运行（逐步）

以下命令都在项目根目录 `fastapi-task-manager/` 下执行。项目支持 Python 3.12，本机实际使用 3.13 也验证通过。

### 第 1 步：准备虚拟环境

首次运行才需要创建；`.venv/` 已存在就跳过创建、直接激活。

```bash
python -m venv .venv
```

激活（两种 shell 写法不同，选你正在用的那个）：

```bash
# Git Bash / macOS / Linux
source .venv/Scripts/activate

# Windows PowerShell（注意是 .\ 开头）
.\.venv\Scripts\Activate.ps1
```

激活成功的标志是命令行提示符前出现 `(.venv)`。如果 PowerShell 报“禁止运行脚本”，执行一次
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` 后重开终端。

### 第 2 步：安装依赖

```bash
python -m pip install -r requirements-dev.txt
```

`requirements-dev.txt` 已经包含运行依赖（通过 `-r requirements.txt` 引用）加 pytest 等测试工具。
判断是否装好：

```bash
python -c "import fastapi, sqlalchemy, jwt, pwdlib, pytest; print('deps ok')"
```

### 第 3 步：准备配置

```bash
cp .env.example .env
```

不建 `.env` 也能跑：默认值就是 `development` + 本地 SQLite + 占位密钥。但 `.env` 更方便改端口、
数据库路径和令牌有效期。**唯一必须改的情况**是准备以 `ENVIRONMENT=production` 运行——此时占位密钥
会让进程直接启动失败，这是故意的。

### 第 4 步：建表（迁移）

```bash
alembic upgrade head     # 执行所有未应用的迁移
alembic current          # 应显示 22a9aa0b058c (head)
```

说明：

- 表结构只由 Alembic 管理，应用启动时不会自动建表；**跳过这步会得到 `no such table: users`**。
- `alembic current` 没有输出，说明连的是另一个数据库文件——注意 `.env` 里的 `DATABASE_URL` 是相对路径，
  相对的是你执行命令时所在的目录。
- 回滚用 `alembic downgrade base`，会删掉三张表，仅在本地实验时用。

### 第 5 步：启动服务

```bash
uvicorn app.main:app --reload
```

默认监听 `http://127.0.0.1:8000`。**注意端口冲突**：如果 Docker 容器正在运行，8000 已被它占用，
此时要么先 `docker compose down`，要么换端口：

```bash
uvicorn app.main:app --reload --port 8001
```

启动日志出现 `Application startup complete.` 即成功，改代码后 `--reload` 会自动重启。

> **Windows 上的一个坑（用 8000 时必看）**
>
> Docker Desktop 把容器端口发布在 `0.0.0.0:8000`（并额外转发 `[::1]:8000`）。在 Windows 上，
> uvicorn 绑定 `127.0.0.1:8000` **不会**因此报 `10048`，两个进程会同时"成功"监听，日志一切正常：
>
> | 你访问的地址 | 实际响应者 |
> | --- | --- |
> | `http://127.0.0.1:8000` | 你的 uvicorn（本地代码、本地 `task_manager.db`） |
> | `http://localhost:8000`（浏览器默认解析到 `::1`） | **Docker 容器**（容器内 `/data/task_manager.db`） |
>
> 表现为"刚注册的账号查不到了"或"改了代码没生效"。判断方法：请求后看容器日志有没有这条记录——
>
> ```bash
> docker compose logs --tail 5 app
> ```
>
> 要排除干扰：**本地开发统一用 8001**，或先 `docker compose down` 再用 8000。
> 只在浏览器里检查本地服务时，用 `127.0.0.1` 而不是 `localhost` 也能避开歧义。

### 第 6 步：确认能访问

| 地址（端口换成你实际启动的那个） | 期望结果 |
| --- | --- |
| `http://127.0.0.1:8001/health` | `{"status":"ok"}` |
| `http://127.0.0.1:8001/docs` | Swagger UI，能看到 system / auth / users 三组接口 |

命令行验证也可以：

```bash
curl http://127.0.0.1:8001/health
curl -i http://127.0.0.1:8001/api/v1/users/me      # 无令牌，应返回 401 和统一错误体
```

用 `127.0.0.1` 而不是 `localhost`，是为了明确指向本地进程，避免被 Docker 容器抢先响应。

### 第 7 步：在 Swagger 里走通认证

打开 `/docs` 后按顺序操作，这就是截图里的那个页面：

1. 展开 **auth → POST /api/v1/auth/register**，点 **Try it out**，把请求体改成：

   ```json
   {"email": "alice@example.com", "password": "password123"}
   ```

   点 **Execute**，期望 `201`，响应里 `role` 是 `user`，且**没有** `password_hash` 字段。
   再执行一次会得到 `409 CONFLICT`，说明唯一约束生效。

2. 展开 **auth → POST /api/v1/auth/login**，点 **Try it out**，填 `username` = 邮箱、
   `password` = 密码。注意这个接口收的是表单而不是 JSON，Swagger 已经按表单渲染好了。
   点 **Execute**，`200` 响应里有 `access_token`。

3. 点右上角 **Authorize**。这里显示的是 OAuth2 密码流表单（`tokenUrl` 指向 `/api/v1/auth/login`），
   直接填 `username` = 邮箱、`password` = 密码，点 **Authorize**。Swagger 会替你去调登录接口并把拿到的
   `access_token` 自动加到后续请求头里，**不需要手动粘贴令牌**。

4. 展开 **users → GET /api/v1/users/me**，直接 **Execute**，期望 `200` 并返回你自己的账号。
   点 **Authorize → Logout** 再执行，会变成 `401`。

### 第 8 步：创建管理员

```bash
python -m app.cli create-admin --email admin@example.com
```

会提示输入两次密码（不回显，长度至少 8 位）。这是唯一能获得 `admin` 角色的方式——注册接口的
`role` 字段会被忽略。已存在的账号会被提升为 `admin`；只有显式加 `--password` 才会重置密码。

想跳过交互（例如在脚本里）：

```bash
python -m app.cli create-admin --email admin@example.com --password 'change-me-123'
```

缺点是密码会留在 shell 历史里，本地临时用可以。

### 第 9 步：停止服务

`Ctrl + C` 停止 uvicorn。本地 SQLite 文件 `task_manager.db` 会保留，想重来就删掉它再执行一次
`alembic upgrade head`。

## 测试（逐步）

### 基本用法

```bash
pytest                                  # 跑全部（pytest.ini 已配置 testpaths=tests、-q）
pytest -v                               # 显示每个用例名称
pytest tests/api/test_auth.py           # 只跑某个文件
pytest tests/api/test_auth.py::test_login_rejects_wrong_password   # 只跑某个用例
pytest -k "login or me"                 # 按名称关键字筛选
pytest -x                               # 第一个失败就停
pytest --lf                             # 只重跑上次失败的用例
```

### 覆盖率

```bash
pytest --cov --cov-report=term-missing          # 终端表格
pytest --cov --cov-report=html                  # 生成 htmlcov/index.html，逐行看
```

配置在 `.coveragerc`：只统计 `app/`、开启**分支覆盖**、`skip_covered` 只显示有缺口的文件。
`term-missing` 会列出没被覆盖到的具体行号，比只看百分比有用。

当前数字：**语句覆盖 99.9%（700 条语句缺 1 条），分支覆盖 97.8%（92 条分支缺 2 条），合计 99.6%**。
`.coveragerc` 里设了 `fail_under = 95`，覆盖率掉到 95% 以下时 `pytest --cov` 会直接失败，
这条门槛是给以后加功能时用的——新增代码不该靠"还没写测试"混进主干。

**为什么不追到 100%**：剩下的不是漏测，是跑不到：

| 位置 | 为什么覆盖不到 |
| --- | --- |
| `app/cli.py` 的 `return 1` | `add_subparsers(required=True)` 已保证必有子命令，这一行是防御性兜底 |
| `app/db/session.py` 的 `if ... == "sqlite"` 假分支 | 测试环境全部是 SQLite，换成 PostgreSQL 才会走另一支 |

`if __name__ == "__main__"` 这个守卫没有靠覆盖率蒙过去：`test_module_entrypoint_help_exits_zero`
用 `runpy` 以 `__main__` 身份真实执行了一遍 `python -m app.cli --help`，所以 `app/cli.py` 只差 1 行。

为了把百分比凑到 100% 而写"断言 `True is True`"式的测试，比留下两处未覆盖更糟——面试时被问"这里为什么没覆盖"，
能答出"这是不可达的防御分支"才是加分项。

### 跑测试前需要知道的四件事

1. **不需要先启动服务**。测试用 `TestClient` 直接在进程内调用应用，不占用端口，也不访问 8000。
2. **不需要手动迁移数据库**。每个测试用 `tmp_path` 下的独立 SQLite 文件，用 `Base.metadata.create_all`
   建结构，跑完即弃，不会污染你的 `task_manager.db`。
3. **不需要设置环境变量**。`pytest.ini` 里 `pythonpath = .` 解决了导入路径；配置走 `Settings` 默认值。
4. **当前共 119 项，约 24 秒**。出现一条 `anyio.abc.BlockingPortal` 的 DeprecationWarning，来自 Starlette
   内部，与本项目代码无关。

### 怎么读结果

```text
tests/api/test_audit_logs.py ....................        [ 60%]
tests/unit/test_security.py .....................        [100%]
119 passed, 1 warning in 24.10s
```

失败时会给出三样东西：失败的断言表达式、左侧的实际值和右侧的期望值、以及一段请求/响应上下文。
定位顺序建议：先看断言行 → 再判断是代码问题还是测试期望写错了 → 最后才怀疑夹具。

常用调试手段：

```bash
pytest tests/api/test_auth.py -vv                 # 更详细，展示完整断言差异
pytest --showlocals                               # 失败时打印局部变量
pytest -s                                         # 不捕获输出，print 能直接看到
```

### 测试覆盖了什么

当前 **119 项**测试，按职责分文件：

| 文件 | 覆盖内容 |
| --- | --- |
| `tests/api/test_health.py` | 健康检查 |
| `tests/api/test_errors.py` | 统一错误响应：业务异常 / 422 / 405 / 未知路由 / 未捕获异常不泄露内部信息、5xx 业务异常要进日志但响应仍走契约、`detail` 非字符串时移到 `details` |
| `tests/api/test_auth.py` | 注册与邮箱规范化、重复邮箱 409、短密码 422、`role` 被忽略、登录失败文案一致、`/users/me` 的 401 分支（含过期/篡改/非数字 `sub`） |
| `tests/api/test_tasks.py` | 任务 CRUD、标题 trim、空描述归一为 `null`、`owner_id` 不可伪造、部分更新、空 body 400、`null` 标题 400、软删除幂等、409 与恢复 |
| `tests/api/test_task_queries.py` | 分页 `total`/`pages`、越界页、筛选、关键字（含 `%`/`_` 字面匹配）、三种视图、排序方向、无期限任务排最后 |
| `tests/api/test_permissions.py` | 他人任务的四个动词一律 404、列表按归属隔离（回收站视图也一样）、管理员可读改删任意任务 |
| `tests/api/test_audit_logs.py` | 六类动作各留一条日志、`PATCH` 记录前后值、同值不改不记、重复删除不重复记、拒绝的请求不留日志、日志失败则业务回滚、响应体不含密码、普通用户 403 / 未认证 401、`entity_id` 必须配 `entity_type`、分页与筛选 |
| `tests/unit/test_audit_service.py` | `record()` 不自己 commit（未提交前对其他 session 不可见）、枚举与时间戳在 JSON 列里被压平 |
| `tests/unit/test_security.py` | 哈希非明文、加盐随机、过期/伪造/错误类型令牌被拒 |
| `tests/unit/test_cli.py` | 管理员创建/提升/重复执行幂等、交互式输密码、两次密码不一致则中止、`python -m app.cli` 入口可执行 |
| `tests/unit/test_config.py` | 非 development 环境拒绝默认密钥 |
| `tests/db/*` | SQLite 外键、`get_db` 在正常结束与请求中断时都释放 session、ORM 默认值/关系/JSON、Alembic 升级与回滚 |

### `tests/conftest.py` 的关键夹具

| 夹具 | 作用 |
| --- | --- |
| `client` | 真实应用 + 覆盖 `get_db` 到临时 SQLite 文件，每个测试独立数据库 |
| `error_client` | 只注册生产异常处理器、并刻意抛错的探针应用，用于验证错误契约 |
| `db_session` / `session_factory` | 直接访问测试库，验证服务层与 CLI |
| `make_user` | 直接插入用户，跳过注册流程 |

测试库结构用 `Base.metadata.create_all` 建立以换取速度；迁移本身由 `tests/db/test_migrations.py`
单独验证升级与回滚，两者互补。

任务相关测试共用 `tests/api/helpers.py` 里的 `register_and_bearer()`、`bearer()`、`create_task()`，
避免每个文件重复实现"注册 → 登录 → 带上令牌"的样板。这些辅助函数只做"账号确实可用"的断言，业务规则仍由各测试自己验证。

## 常见问题

| 现象 | 原因与处理 |
| --- | --- |
| `ModuleNotFoundError: No module named 'app'` | 没激活虚拟环境，或不在项目根目录执行。确认提示符有 `(.venv)`，并 `cd` 到 `fastapi-task-manager/` |
| `no such table: users` | 跳过了 `alembic upgrade head`，或 `DATABASE_URL` 指向了另一个文件 |
| `[Errno 10048] address already in use` | 8000 被 Docker 容器占用：先 `docker compose down`，或 `--port 8001` |
| `ModuleNotFoundError: No module named 'pytest'` | 装的是 `requirements.txt` 而不是 `requirements-dev.txt` |
| 401 `Not authenticated` | 没带 `Authorization: Bearer <token>`，或 Swagger 里忘了点 Authorize |
| 401 `Invalid or expired token` | 令牌超过 `ACCESS_TOKEN_EXPIRE_MINUTES`，重新登录即可 |
| CLI 卡在 `Password:` | 缺 TTY（如 `docker compose exec -T`），改用 `--password` 显式传参 |
| 启动报 `JWT_SECRET_KEY must be private` | `ENVIRONMENT` 不是 development 且仍在用占位密钥，按提示生成随机值填入 `.env` |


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
docker compose exec app python -m app.cli create-admin --email admin@example.com --password 'change-me-123'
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
| `JWT_SECRET_KEY` | `change-me-in-production` | 令牌签名密钥；非 development 环境必须替换 |
| `JWT_ALGORITHM` | `HS256` | 签名算法，校验时只接受这一个 |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `60` | Access Token 有效期（分钟） |

生成密钥：

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

Compose 会将容器内数据库地址固定为 `sqlite:////data/task_manager.db`，确保持久化到挂载卷。

## 后续实施顺序

1. ~~数据模型与首次业务迁移~~（已完成）
2. ~~统一异常处理~~（已完成）
3. ~~用户注册、JWT 登录与权限依赖~~（已完成）
4. ~~任务 CRUD、查询和软删除~~（已完成）
5. ~~审计日志：关键操作留痕，管理员可查询~~（已完成）
6. ~~核心测试补齐与最终交付整理~~（已完成：119 项测试、合计覆盖率 99.6%）

## 如果继续做下去

这个项目的定位是"能独立跑通、能讲清取舍"的求职项目，所以刻意停在功能闭环，没有堆技术栈。
真要继续，按"能带来新讨论点"的顺序：

1. **用 PostgreSQL 替换 SQLite**：`DATABASE_URL` 一处切换即可，届时 `app/db/session.py` 里那条未覆盖的分支也会被真实使用。
   顺带能讲清并发写、`JSONB` 与索引差异。
2. **Refresh Token + 令牌吊销**：现在只有 Access Token，有效期到就重新登录；要做登出/踢人就需要一张令牌表或黑名单。
3. **按角色收窄任务可见范围**：现在管理员能看所有任务，真实业务往往按团队/项目隔离，这会引出数据权限模型。
4. **异步化**：同步 SQLAlchemy 在 SQLite 上完全够用，但接口一多就会碰到连接池瓶颈，那时再换 async 才有说服力。
5. **CI**：GitHub Actions 跑 `pytest --cov`（`fail_under` 已就位）+ `alembic check`，防止提交把表结构改漂。
