# Homework Manager

邮件收取作业后端。学生发邮件提交作业 → worker 自动检查规范 → 合规入库 / 不合规 AI 回信。

走邮件的好处：所有提交和回信都有邮件留底，学生赖不掉"我没收到通知""我交了只是你没看到"——一切以邮件记录为准，不用跟学生扯皮。

## 架构

```
student → email → IMAP (QQ/Gmail/...) → worker → rule check → PostgreSQL
                                              ↓ fail
                                         SMTP ← AI reply
```

- **api** — FastAPI，管理课程/班级/学生/作业/规则/提交记录
- **worker** — 轮询 IMAP 未读邮件，解析、检查、入库或退回
- **postgres** — 业务数据存储
- **前端** — `http://localhost:8000` 直接操作，无需命令行

## 启动

```bash
cp .env.example .env          # 编辑填入邮箱和 AI 配置
docker compose up -d          # 启动 api(:8000) + worker + postgres
```

## 必填环境变量

| 变量 | 说明 |
|---|---|
| `IMAP_HOST` / `IMAP_PORT` / `IMAP_USERNAME` / `IMAP_PASSWORD` | 收件邮箱（QQ 邮箱需用授权码） |
| `SMTP_HOST` / `SMTP_PORT` / `SMTP_USERNAME` / `SMTP_PASSWORD` | 发件邮箱 |
| `AGENT_API_KEY` | AI API Key（兼容 OpenAI 接口） |

## 快速开始

```bash
# 1. 创建课程
curl -X POST http://localhost:8000/api/courses \
  -H "X-Admin-API-Key: change-me-to-a-secure-random-string" \
  -H "Content-Type: application/json" \
  -d '{"name":"数据结构","code":"CS201"}'

# 2. CSV 导入学生
curl -X POST http://localhost:8000/api/students/import-csv \
  -H "X-Admin-API-Key: change-me-to-a-secure-random-string" \
  -F "course_id=1" \
  -F "file=@students.csv"
```

CSV 格式（表头行可选）：

```csv
student_id,name,email,class_name,group_number
2021001001,张三,zs@qq.com,1班,1
2021001002,李四,,1班,2
```

- `student_id` 和 `name` 必填，其余可选
- `class_name` 不存在时自动创建班级
- 自动识别 UTF-8 / GBK / GB18030 编码
- 重复学号自动跳过
- 也可打开 Web 界面 `http://localhost:8000` → "导入 CSV" 拖拽上传

```bash
# 3. 创建作业并设规则
curl -X POST http://localhost:8000/api/assignments \
  -H "X-Admin-API-Key: ..." -H "Content-Type: application/json" \
  -d '{"title":"作业1","course_id":1}'

curl -X POST http://localhost:8000/api/assignments/1/rules \
  -H "X-Admin-API-Key: ..." -H "Content-Type: application/json" \
  -d '{"allowed_extensions":["pdf","docx","zip"],"max_file_size_bytes":10485760,"min_files":1,"max_files":3,"deadline":"2026-06-10T23:59:59","allow_late":false}'

# 4. 发送测试邮件（模板见下方）
```

## 学生邮件模板

学生发邮件时复制以下模板，替换方括号内容：

```
收件人：homework@example.com
主题：作业1 张三 2021001001

姓名：[姓名]
学号：[学号]

[作业名称]，请查收附件。

附件：
- [文件名].pdf
```

关键要求：
- 主题必须包含课程中已创建的**作业标题**（如"作业1"）
- 正文必须包含 `姓名：` 和 `学号：`（中英文冒号均可）
- 学号为 8-12 位数字
- 附件后缀和大小需符合作业规则
- 姓名和学号需与系统中录入的一致

## 邮件规范

- **主题**：包含 `作业` / `homework` / `hw` / `提交` / `submission`
- **正文**：包含 `姓名：xxx` 和 `学号：xxx`（8-12 位数字）
- 姓名和学号缺任一直接退回
- 姓名与系统中该学号不匹配也会退回

## Web 界面

启动后打开 `http://localhost:8000`，顶部导航栏五个页面：

| 页面 | 功能 |
|---|---|
| **概览** | 课程/学生/作业/提交统计，最近提交列表 |
| **课程 & 班级** | 新建/删除课程、查看/新建/删除班级 |
| **学生管理** | 按课程和班级筛选学生列表 |
| **作业提交** | 按作业和状态筛选提交记录，查看文件名和审核结果 |
| **导入 CSV** | 拖拽或点击上传 CSV 文件批量导入学生 |

Admin Key 输入后自动保存在浏览器，不需要每次都填。

## API 概览

所有管理接口需 `X-Admin-API-Key` 头。完整文档：`http://localhost:8000/docs`

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/courses` | 创建课程 |
| GET | `/api/courses` | 课程列表 |
| POST | `/api/courses/{id}/classes` | 创建班级 |
| GET | `/api/courses/{id}/classes` | 班级列表 |
| POST | `/api/students` | 添加学生 |
| POST | `/api/students/import` | JSON 批量导入 |
| POST | `/api/students/import-csv` | CSV 文件导入 |
| GET | `/api/students?course_id=&class_id=` | 学生列表 |
| POST | `/api/assignments` | 创建作业 |
| POST | `/api/assignments/{id}/rules` | 设置/更新规则 |
| GET | `/api/submissions?assignment_id=&student_id=&status=` | 提交列表 |
| GET | `/api/admin/stats` | 统计概览 |
| GET | `/api/admin/email-messages` | 邮件处理记录 |
| GET | `/api/admin/reply-logs` | 回信记录 |

## 作业规则

| 规则 | 说明 |
|---|---|
| `allowed_extensions` | 允许的文件后缀 `["pdf","docx"]` |
| `max_file_size_bytes` | 单个文件最大字节数 |
| `min_files` / `max_files` | 附件数量范围 |
| `filename_pattern` | 文件名正则，如 `\w+_\d+_作业1\.\w+` |
| `deadline` | 截止时间 ISO8601 |
| `allow_late` | 是否允许补交 |

## 处理流程

1. worker 每 60s 搜索未读邮件（仅主题含作业关键词的）
2. 提取姓名和学号 → 匹配学生记录 → 验证姓名一致性
3. 匹配作业 → 加载规则 → 逐项检查
4. 通过 → 保存附件到 `uploads/` → 提交状态 `approved`
5. 不通过 → AI 生成退回说明 → SMTP 回信 → 记录回信日志

## 测试

```bash
pip install -r requirements.txt
pytest tests/ -v
```
