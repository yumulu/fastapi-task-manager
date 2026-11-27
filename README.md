# FastAPI Task Manager

[![CI](https://github.com/yumulu/fastapi-task-manager/actions/workflows/ci.yml/badge.svg)](https://github.com/yumulu/fastapi-task-manager/actions/workflows/ci.yml)

任务管理的后端，练手用。目标不是堆功能，而是把权限、软删除、审计、错误契约、迁移、容器化这几件事做完整，并且每处取舍都能说清理由。

FastAPI + SQLAlchemy 2.0（同步）+ Pydantic v2 + SQLite + Alembic + JWT + pytest + Docker Compose。

## 跑起来

需要 Python 3.12+。

```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env
alembic upgrade head
uvicorn app.main:app --reload
```

打开 http://127.0.0.1:8000/docs ，注册一个账号，登录拿到 `access_token`，点右上角 **Authorize** 填进去，之后所有接口都能在页面上直接试。

管理员没有注册入口，只能从命令行给：

```bash
python -m app.cli create-admin --email admin@example.com
```

Docker 也行，镜像启动前会自动跑迁移：

```bash
docker compose up --build
```

## 接口

| 方法 | 路径 | 谁能调 |
| --- | --- | --- |
| GET | `/health` | 公开 |
| POST | `/api/v1/auth/register` | 公开 |
| POST | `/api/v1/auth/login` | 公开，`application/x-www-form-urlencoded` |
| GET | `/api/v1/users/me` | 登录 |
| GET / POST | `/api/v1/tasks` | 登录（列表只看得到自己的） |
| GET / PATCH / DELETE | `/api/v1/tasks/{id}` | 所有者或管理员 |
| POST | `/api/v1/tasks/{id}/restore` | 所有者或管理员 |
| GET | `/api/v1/audit-logs` | 仅管理员 |

`/tasks` 支持 `page`、`size`（上限 100）、`status`、`priority`、`keyword`（`%` 和 `_` 按字面匹配）、`view=active|trashed|all`、`sort=created_at|updated_at|due_date` 配 `order`。

错误响应只有一个形状：

```json
{"code": "NOT_FOUND", "message": "Task not found", "details": null}
```

422 会把字段错误收进 `details`，只留 `field`/`message`/`type`，不回显你提交的值。

## 几个取舍

**表结构只认 Alembic，不用 `create_all`。** 唯一例外是测试：临时库用 `create_all` 换速度，迁移另有单独用例跑 `upgrade head` 和 `downgrade base`。

**角色不放进 token。** 每个请求查一次库取角色，代价是一次主键查询，换的是降级管理员立刻生效，不用等 token 过期。

**软删除用可空的 `deleted_at`，不用布尔列。** 布尔列答不出"什么时候删的"，也没法按删除时间排序。

**别人家的任务返回 404，不是 403。** 403 等于承认这个 id 存在。准确性让位给不泄露信息。

**审计日志和业务写入共用一次 commit。** 日志先落地的话，业务回滚会留下一条"描述没发生过的事"的记录。

**PATCH 区分"没传"和"传了 `null`"。** 靠 `model_dump(exclude_unset=True)`，否则清空描述和"别动描述"分不开。

## 测试

```bash
pytest                  # 119 项，20 秒左右
pytest --cov            # 覆盖率，低于 95% 直接失败
```

语句覆盖 99.9%，分支覆盖 97.8%，合计 99.6%。没追 100%：`app/cli.py` 有一行是 argparse 保证走不到的兜底，`app/db/session.py` 有个非 SQLite 分支，为这两处编测试没什么意思。

每个用例用 `tmp_path` 下的独立 SQLite 文件，跑完即弃，不会碰你的 `task_manager.db`。

## 目录

```
app/api/v1/routes/   路由，只做参数校验和调用 service
app/services/        业务逻辑，出错抛 AppError
app/models/          ORM 模型
app/schemas/         Pydantic 模型
app/core/            配置、密码与 JWT、异常及处理器
alembic/versions/    迁移
tests/               api / unit / db
```

## 环境变量

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `DATABASE_URL` | `sqlite:///./task_manager.db` | |
| `JWT_SECRET_KEY` | `change-me-in-production` | 非 development 环境仍是这个值，启动直接失败 |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `60` | |
| `DEBUG` | `false` | |

本地密钥：`python -c "import secrets; print(secrets.token_urlsafe(48))"`

## 没做的

- 只有 Access Token，没有 refresh，也没有登出/吊销
- 没有限流和验证码
- 管理员能看所有人的任务，没有团队/项目维度
- SQLite 单文件，并发写会锁表。真上线要换 PostgreSQL，`DATABASE_URL` 换一行就行；连接池的事等真到这个量级再谈

`/health` 只代表进程活着，不查数据库。库真挂了该由监控和迁移命令发现，不该让存活探针跟着变慢。
