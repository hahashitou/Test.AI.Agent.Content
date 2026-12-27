# AI.ContentService 解决方案设计与复建指南

## 1. 文档目标

本文档描述 `AI.ContentService` 的架构、公开契约、当前实现行为和复建
步骤。按照本文档可以从零搭建可运行的 Python 内容服务；若要求与某一
版本的源码逐行或逐分支完全一致，仍必须同时固定源码版本、OpenAPI
Schema、依赖锁文件和自动化测试基线。

本文档适用于：

- 从零复建 `AI.ContentService`
- 理解项目架构和模块职责
- 在本地运行和测试服务
- 接入 Azure Cosmos DB 和 Azure Blob Storage
- 将服务部署到测试或生产环境
- 在保持 API 兼容性的前提下继续开发

项目使用 Python 3.11+、FastAPI、Pydantic、Azure SDK 和异步 I/O。

### 1.1 文档范围和完成度定义

本文档中的内容分为三类：

1. **当前实现**
   - 描述本仓库代码现在实际执行的行为
   - 复建兼容版本时必须保持
2. **必要前置条件**
   - 例如 Catalog 数据、Azure 资源和托管身份
   - 不满足时服务可能可以启动，但相关功能不可用
3. **生产建议**
   - 例如缓存、重试、OpenTelemetry 和基础设施即代码
   - 属于增强项，不代表当前代码已经实现

“可运行”与“生产完整”不是同一个标准：

| 级别 | 定义 |
| --- | --- |
| 本地可运行 | 服务可启动，内存数据和本地文件 API 可执行 |
| 接口兼容 | OpenAPI 路径、模型、状态码和业务约束与当前实现一致 |
| Azure 可用 | Cosmos、Blob、身份权限和 Catalog 数据均已准备 |
| 生产完整 | 还具有可观测性、弹性、并发控制、部署自动化和完整测试 |

本文档优先保证“本地可运行”和“接口兼容”。Azure 资源创建和生产增强
部分提供实施要求，但当前仓库不包含完整 IaC。

### 1.2 示例数据脱敏约定

本文档不包含真实凭据、租户、订阅、账户、用户或内部数据。所有尖括号
包围的值都是占位符，例如：

- `<user-id>`
- `<catalog-id>`
- `<session-id>`
- `<database-name>`
- `<storage-account>`
- `<content-domain>`

使用时必须替换为目标环境自己的值。不得把生产 Token、Key、SAS、
Connection String 或个人数据写入本文档、源码、测试数据和 `.env.example`。
`learn.microsoft.com`、`api.github.com` 和本机回环地址属于公开或本地
地址，不代表任何私有环境。

---

## 2. 解决方案概述

`AI.ContentService` 是一个内容服务 API，主要提供以下能力：

1. 查询目录项（Catalog Item）
2. 管理播放器会话（Player Session）
3. 管理学习进度（Learner Progress）
4. 查询目录学习对象（Catalog Learning Object）
5. 创建和管理 AI 学习对象
6. 读取和下载内容文件
7. 从 Microsoft Learn 和 GitHub 动态解析课程内容
8. 在本地开发和 Azure 生产环境之间切换存储后端

服务提供两类可切换后端：

| 能力 | 本地开发后端 | Azure 后端 |
| --- | --- | --- |
| 文档数据库 | 进程内内存存储 | Azure Cosmos DB |
| 文件存储 | 本地文件系统 | Azure Blob Storage |
| 身份凭据 | 不需要 | `DefaultAzureCredential` |

本地模式不要求 Azure 资源，可以直接启动服务并执行 API 测试。

---

## 3. 技术栈

| 分类 | 技术 |
| --- | --- |
| 编程语言 | Python 3.11 或更高版本 |
| Web 框架 | FastAPI |
| ASGI Server | Uvicorn |
| 数据验证 | Pydantic 2 |
| 配置管理 | pydantic-settings |
| HTTP Client | HTTPX |
| HTML 解析 | Beautiful Soup |
| YAML 解析 | PyYAML |
| Azure 数据库 | azure-cosmos |
| Azure 身份认证 | azure-identity |
| Azure 文件存储 | azure-storage-blob |
| 测试框架 | pytest、pytest-asyncio |
| 构建后端 | Hatchling |

---

## 4. 总体架构

```mermaid
flowchart TD
    Client[Web / Mobile / API Client]
    Gateway[API Gateway or APIM]
    API[FastAPI Routes]
    Services[Domain Services]
    Catalog[Catalog Service]
    Progress[Learner Progress Service]
    Sessions[Player Session Service]
    Objects[Learning Object Service]
    Content[Content Service]
    Learn[Microsoft Learn Processor]
    MainStore[(Main Document Store)]
    CatalogStore[(Catalog Document Store)]
    Blob[(Content Storage)]
    MS[Microsoft Learn Catalog API]
    GitHub[GitHub API / Raw Content]

    Client --> Gateway
    Gateway -->|X-User-Id| API
    API --> Services
    Services --> Catalog
    Services --> Progress
    Services --> Sessions
    Services --> Objects
    Services --> Content
    Catalog --> CatalogStore
    Progress --> MainStore
    Sessions --> MainStore
    Objects --> MainStore
    Objects --> Catalog
    Objects --> Learn
    Content --> Blob
    Learn --> MS
    Learn --> GitHub
```

### 4.1 分层设计

项目分为以下层次：

1. **API 层**
   - 定义 HTTP 路由
   - 读取用户身份
   - 验证请求参数
   - 执行业务级 HTTP 状态转换

2. **服务层**
   - 实现目录、会话、进度、学习对象和内容业务逻辑
   - 不直接依赖 FastAPI
   - 通过抽象存储接口访问数据

3. **模型层**
   - 定义请求、响应、枚举和元数据结构
   - 统一使用 camelCase JSON
   - 使用 Pydantic 进行输入验证和 OpenAPI 生成

4. **存储层**
   - 定义文档和内容存储协议
   - 实现本地与 Azure 双后端

5. **外部内容处理层**
   - 调用 Microsoft Learn Catalog API
   - 调用 GitHub API 和 Raw Content
   - 解析课程 YAML、HTML 元数据和 Markdown

---

## 5. 项目目录

从零复建时创建以下目录：

```text
AI.ContentService/
├── .env.example
├── pyproject.toml
├── README.md
├── SOLUTION.md
├── data/
│   └── content/
├── src/
│   └── ai_content_service/
│       ├── __init__.py
│       ├── api.py
│       ├── main.py
│       ├── microsoft_learn.py
│       ├── models.py
│       ├── services.py
│       ├── settings.py
│       └── stores.py
└── tests/
    └── test_api.py
```

### 5.1 文件职责

| 文件 | 职责 |
| --- | --- |
| `main.py` | 创建 FastAPI 应用、生命周期管理和启动入口 |
| `api.py` | 定义所有 v1 API 路由和 HTTP 业务约束 |
| `models.py` | 定义 DTO、请求模型、枚举和 JSON 规则 |
| `services.py` | 定义核心业务服务 |
| `stores.py` | 定义存储协议以及内存、Cosmos、文件和 Blob 实现 |
| `microsoft_learn.py` | Microsoft Learn 和 GitHub 内容解析 |
| `settings.py` | 环境变量、默认值和启动配置校验 |
| `test_api.py` | API 生命周期、身份、状态约束和文件下载测试 |

---

## 6. 从零创建项目

### 6.1 创建目录

在 PowerShell 中执行：

```powershell
New-Item -ItemType Directory -Path "AI.ContentService"
Set-Location "AI.ContentService"

New-Item -ItemType Directory -Path "src\ai_content_service"
New-Item -ItemType Directory -Path "tests"
New-Item -ItemType Directory -Path "data\content"
New-Item -ItemType File -Path "src\ai_content_service\__init__.py"
```

### 6.2 创建虚拟环境

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
```

如果 PowerShell 阻止激活脚本，可仅对当前进程调整策略：

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\.venv\Scripts\Activate.ps1
```

### 6.3 创建 `pyproject.toml`

项目元数据：

```toml
[build-system]
requires = ["hatchling>=1.27"]
build-backend = "hatchling.build"

[project]
name = "AI.ContentService"
version = "0.1.0"
description = "Python implementation of an AI content service"
readme = "README.md"
requires-python = ">=3.11"
dependencies = [
    "azure-cosmos>=4.9,<5",
    "azure-identity>=1.19,<2",
    "azure-storage-blob>=12.24,<13",
    "beautifulsoup4>=4.12,<5",
    "fastapi>=0.115,<1",
    "httpx>=0.28,<1",
    "pydantic-settings>=2.7,<3",
    "PyYAML>=6.0,<7",
    "uvicorn[standard]>=0.34,<1",
]

[project.optional-dependencies]
dev = [
    "pytest>=8.3,<9",
    "pytest-asyncio>=0.25,<1",
]

[project.scripts]
ai-content-service = "ai_content_service.main:run"

[tool.hatch.build.targets.wheel]
packages = ["src/ai_content_service"]

[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests"]
```

安装项目和开发依赖：

```powershell
python -m pip install -e ".[dev]"
```

检查依赖一致性：

```powershell
python -m pip check
```

### 6.4 依赖可重复性

`pyproject.toml` 使用兼容版本范围，不保证不同日期安装得到完全相同的
依赖版本。需要长期复建或生产发布时，应在验证通过后生成并提交锁文件，
并在 CI 和部署环境使用锁文件安装。

可选择 `uv`、Poetry 或 `pip-tools`，但整个项目只能选用一种锁定流程。
锁定后仍需保留 `pyproject.toml` 中的直接依赖声明。

当前仓库没有锁文件，因此本文档中的版本范围是兼容范围，而不是精确的
构建快照。

---

## 7. 配置设计

所有环境变量使用 `AI_CONTENT_` 前缀。

### 7.1 完整配置项

| 环境变量 | 默认值 | 说明 |
| --- | --- | --- |
| `AI_CONTENT_APP_NAME` | `AI.ContentService` | OpenAPI 服务名称 |
| `AI_CONTENT_DOCUMENT_BACKEND` | `memory` | `memory` 或 `cosmos` |
| `AI_CONTENT_STORAGE_BACKEND` | `local` | `local` 或 `azure` |
| `AI_CONTENT_LOCAL_CONTENT_PATH` | `data/content` | 本地内容目录 |
| `AI_CONTENT_ALLOW_ANONYMOUS` | `false` | 是否允许无用户头请求 |
| `AI_CONTENT_ANONYMOUS_USER_ID` | 全零 GUID | 匿名模式用户 ID |
| `AI_CONTENT_USER_HEADER` | `X-User-Id` | 用户身份请求头 |
| `AI_CONTENT_COSMOS_ENDPOINT` | 无 | Cosmos DB Endpoint |
| `AI_CONTENT_COSMOS_DATABASE_NAME` | 无 | Cosmos 数据库名 |
| `AI_CONTENT_COSMOS_MAIN_CONTAINER_NAME` | 无 | 用户数据容器名 |
| `AI_CONTENT_COSMOS_CATALOG_CONTAINER_NAME` | 无 | 目录数据容器名 |
| `AI_CONTENT_STORAGE_ACCOUNT_NAME` | 无 | Storage Account 名称 |
| `AI_CONTENT_BLOB_CONTAINER_NAME` | `content` | Blob Container 名称 |
| `AI_CONTENT_FRONT_DOOR_STORAGE_ENDPOINT` | 无 | 对外内容访问域名 |
| `AI_CONTENT_MS_LEARN_CATALOG_URL` | Microsoft Learn API | Catalog API URL |
| `AI_CONTENT_GITHUB_API_URL` | `https://api.github.com` | GitHub API URL |
| `AI_CONTENT_GITHUB_TOKEN` | 无 | 可选 GitHub Token |

### 7.2 本地开发配置

创建 `.env`：

```dotenv
AI_CONTENT_DOCUMENT_BACKEND=memory
AI_CONTENT_STORAGE_BACKEND=local
AI_CONTENT_LOCAL_CONTENT_PATH=./data/content
AI_CONTENT_ALLOW_ANONYMOUS=true
AI_CONTENT_USER_HEADER=X-User-Id
```

该模式的注意事项：

- 文档数据仅存在于当前 Python 进程
- 服务重启后，会话、进度和 AI 学习对象会被清空
- 文件内容存放在 `data/content`
- 适合开发、测试和 API 验证

### 7.3 Azure 配置

```dotenv
AI_CONTENT_DOCUMENT_BACKEND=cosmos
AI_CONTENT_STORAGE_BACKEND=azure

AI_CONTENT_COSMOS_ENDPOINT=https://<account>.documents.azure.com:443/
AI_CONTENT_COSMOS_DATABASE_NAME=<database-name>
AI_CONTENT_COSMOS_MAIN_CONTAINER_NAME=main
AI_CONTENT_COSMOS_CATALOG_CONTAINER_NAME=catalog

AI_CONTENT_STORAGE_ACCOUNT_NAME=<storage-account>
AI_CONTENT_BLOB_CONTAINER_NAME=content
AI_CONTENT_FRONT_DOOR_STORAGE_ENDPOINT=https://<content-domain>

AI_CONTENT_ALLOW_ANONYMOUS=false
AI_CONTENT_USER_HEADER=X-User-Id
```

配置类必须在启动时执行严格校验：

- `cosmos` 模式缺少任一 Cosmos 设置时立即终止启动
- `azure` 存储模式缺少 Storage Account 时立即终止启动
- 不允许在错误配置下静默退回本地后端

### 7.4 配置加载和当前校验边界

当前 `Settings` 行为如下：

- 自动读取当前工作目录下的 `.env`
- 环境变量前缀固定为 `AI_CONTENT_`
- 未识别的 `.env` 字段被忽略
- `document_backend` 只接受 `memory` 或 `cosmos`
- `storage_backend` 只接受 `local` 或 `azure`
- `cosmos` 模式只校验四个配置值非空，不在构造 Settings 时测试连通性
- `azure` 模式只校验 Storage Account Name，不在构造 Settings 时检查
  Container、RBAC 或 Front Door
- `.env` 不应提交到源码仓库；`.env.example` 只能包含示例值

因此，“Settings 创建成功”只表示配置形状有效，不表示 Azure 资源已经
可访问。实际权限和连通性必须通过集成测试或 Readiness Check 验证。

---

## 8. 身份认证设计

服务通过请求头获得用户 ID：

```http
X-User-Id: <user-id>
```

推荐生产调用链：

```text
Client
  -> Azure API Management / API Gateway
  -> 验证 JWT 或会话
  -> 写入可信 X-User-Id
  -> AI.ContentService
```

生产环境要求：

1. `AI_CONTENT_ALLOW_ANONYMOUS=false`
2. 外部客户端不能绕过网关直接访问服务
3. 网关必须删除客户端自行提交的 `X-User-Id`
4. 网关验证身份后重新写入可信用户 ID

缺少用户头时，服务返回：

```http
HTTP/1.1 401 Unauthorized
```

本地开发可设置：

```powershell
$env:AI_CONTENT_ALLOW_ANONYMOUS = "true"
```

---

## 9. 数据模型

### 9.1 通用 Cosmos 文档结构

所有 Cosmos 文档使用以下信封：

```json
{
  "id": "DocumentType-UUID",
  "partition": "partition-key",
  "type": "DocumentType",
  "createdAt": "2025-01-01T00:00:00+00:00",
  "updatedAt": "2025-01-01T00:00:00+00:00",
  "deleted": false,
  "data": {}
}
```

### 9.2 文档类型

| 文档类型 | 容器 | 用途 |
| --- | --- | --- |
| `catalog-metadata` | catalog | 目录项 |
| `LearningObject` | main | AI 学习对象 |
| `PlayerSession` | main | 播放器会话 |
| `LearnerProgress` | main | 学习进度 |

目录学习对象从 Microsoft Learn 动态生成，不写入 main 容器。

### 9.3 Catalog Item

```json
{
  "id": "<catalog-id>",
  "status": "active",
  "gated": false,
  "title": "Azure Fundamentals",
  "description": "Course description",
  "prerequisites": "",
  "learningObjective": "Understand Azure",
  "subjects": [],
  "levels": [],
  "roles": [],
  "products": [],
  "skills": [],
  "tags": [],
  "locale": "en-us",
  "format": "online",
  "lengthsInMinutes": 60,
  "contributors": [],
  "provider": "mslearn",
  "sourceId": "learn.module.uid",
  "sourceUrl": "https://learn.microsoft.com/...",
  "learningObjectType": "module",
  "transcript": null,
  "thumbnail": null,
  "relatedLearningObjects": []
}
```

支持的 Provider：

- `mslearn`
- `youtube`
- `linkedin`
- `simulive`

### 9.4 Player Session

```json
{
  "id": "PlayerSession-UUID",
  "createdAt": "2025-01-01T00:00:00Z",
  "updatedAt": "2025-01-01T00:00:00Z",
  "userId": "<user-id>",
  "type": "ContentConsumption",
  "name": "Study Session",
  "playlistId": null,
  "catalogIds": ["<catalog-id>"],
  "learningObjectsStream": [],
  "messageCount": 0
}
```

`type` 支持：

- `AgentChat`
- `ContentConsumption`
- `PlaylistConsumption`

业务约束：

1. 用户只能读取和删除自己的会话
2. 更新请求的 `userId` 必须与当前用户一致
3. Playlist 会话不能改为普通内容消费会话
4. 已有关联 Playlist 或 Catalog 的会话不能改为纯 Agent Chat
5. 更新时 `catalogIds` 和 `learningObjectsStream` 自动去重

### 9.5 Learner Progress

```json
{
  "id": "LearnerProgress-UUID",
  "createdAt": "2025-01-01T00:00:00Z",
  "updatedAt": "2025-01-01T00:00:00Z",
  "userId": "<user-id>",
  "catalogId": "<catalog-id>",
  "catalogName": "Azure Fundamentals",
  "state": "Started",
  "progress": 25,
  "secondsWatched": 120
}
```

`state` 支持：

- `NotStarted`
- `Started`
- `Completed`

业务约束：

1. `progress` 范围为 0 到 100
2. 已完成记录不能退回未完成状态
3. 已开始记录不能退回 `NotStarted`
4. 已存在记录不能修改 `catalogId`
5. 首次按用户和目录查询时自动创建 `NotStarted` 记录

### 9.6 Learning Object

公共字段：

```json
{
  "id": "LearningObject-UUID",
  "name": "Introduction",
  "description": "",
  "position": "0",
  "type": "InlineMarkdown",
  "catalogId": "<catalog-id>",
  "ancestorCatalogIds": [],
  "wasGeneratedByAI": true,
  "userId": "<user-id>",
  "sessionId": "PlayerSession-UUID",
  "generationStatus": "Pending",
  "children": []
}
```

支持的类型：

- `LevelThree`
- `LevelTwo`
- `InlineMarkdown`
- `Video`
- `Audio`
- `Simulive`
- `WebEmbed`
- `CatalogDetail`

AI 生成状态：

- `Pending`
- `Processing`
- `ScriptGenerating`
- `ScriptGenerated`
- `AudioGenerating`
- `Completed`
- `Failed`

### 9.7 Pydantic 精确规则

所有 API 模型继承相同基础配置：

| 规则 | 当前行为 |
| --- | --- |
| JSON 字段名 | snake_case 自动转换为 camelCase |
| 输入字段名 | camelCase 和 Python snake_case 均可接受 |
| 枚举输出 | 输出枚举的字符串值 |
| 未声明字段 | 忽略，不返回 `422` |
| 时间 | 使用带时区的 `datetime`；新建默认使用 UTC |

主要 DTO 的字段契约如下。未标记默认值的字段为必填字段。

#### CatalogItemDto

| 字段 | 类型 | 默认值/约束 |
| --- | --- | --- |
| `id` | string | 必填 |
| `status` | string | 必填 |
| `gated` | boolean | 必填 |
| `title` | string | 必填 |
| `description` | string | 必填 |
| `prerequisites` | string | 必填 |
| `learningObjective` | string | 必填 |
| `subjects`、`levels`、`roles` | string[] | `[]` |
| `products`、`skills`、`tags` | string[] | `[]` |
| `locale`、`format` | string | 必填 |
| `lengthsInMinutes` | integer | 必填 |
| `contributors` | string[] | `[]` |
| `provider` | CatalogProvider | 必填 |
| `sourceId`、`sourceUrl` | string | 必填 |
| `learningObjectType` | CatalogLearningObjectType | 必填 |
| `transcript` | string/null | `null` |
| `thumbnail` | CatalogItemThumbnail/null | `null` |
| `relatedLearningObjects` | CatalogItemRelation[] | `[]` |

`CatalogLearningObjectType` 的完整取值为：

- `module`
- `learningpath`
- `appliedskill`
- `exam`
- `course`
- `video`
- `cert`
- `iltcourse`
- `practiceassessment`
- `skillingsession`

#### PlayerSessionDto

| 字段 | 类型 | 默认值/约束 |
| --- | --- | --- |
| `id` | string | `""` |
| `createdAt`、`updatedAt` | datetime | 当前 UTC |
| `userId` | string | 必填 |
| `type` | PlayerSessionType | 必填 |
| `name` | string | 必填，可为空字符串 |
| `playlistId` | string/null | `null` |
| `catalogIds` | string[] | `[]` |
| `learningObjectsStream` | string[] | `[]` |
| `messageCount` | integer | `0`，最小值 0 |

创建 Player Session 时，请求体不接受客户端控制 `id`、`userId` 和时间。
更新时使用完整 `PlayerSessionDto`；路径中的 ID 决定被更新记录，Body 中
的 `id` 不用于选择记录。

#### LearnerProgressDto

| 字段 | 类型 | 默认值/约束 |
| --- | --- | --- |
| `id` | string | 必填；自动创建时服务内部传入空字符串 |
| `createdAt`、`updatedAt` | datetime | 当前 UTC |
| `userId` | string | 必填 |
| `catalogId`、`catalogName` | string | 必填，长度至少 1 |
| `state` | LearnerProgressState | 必填 |
| `progress` | number | 必填，0 到 100，含边界 |
| `secondsWatched` | integer/null | `null`；当前模型不限制负数 |

#### LearningObjectDto

| 字段 | 类型 | 默认值/约束 |
| --- | --- | --- |
| `id`、`name`、`position` | string | 必填 |
| `description` | string/null | `null` |
| `type` | LearningObjectType | 必填 |
| `catalogId` | string/null | `null` |
| `ancestorCatalogIds` | string[] | `[]` |
| `wasGeneratedByAI` | boolean | `false` |
| `userId`、`sessionId` | string/null | `null` |
| `generationStatus` | enum/null | `null` |
| `children` | LearningObjectDto[] | `[]` |
| `inlineMarkdown` | `{content: string}`/null | `null` |
| `video` | `{isEmbed, url, transcript}`/null | `null` |
| `audio` | `{url, transcript}`/null | `null` |
| `webEmbed` | `{url, fallbackText}`/null | `null` |
| `simulive`、`catalogDetail` | object/null | `null` |
| `source` | CatalogSource/null | `null` |
| `sourceId` | string/null | `null` |

当前模型不强制 `type` 与 metadata 字段一一对应；例如 Pydantic 本身不会
阻止 `Audio` 对象携带 `inlineMarkdown`。创建和更新路径只写入其业务需要
的字段。若增加跨字段验证，会改变当前兼容行为，必须同步更新测试和
OpenAPI。

---

## 10. 存储抽象

### 10.1 DocumentStore 协议

文档存储接口应提供：

```python
class DocumentStore(Protocol):
    async def get(self, document_id: str) -> dict | None: ...

    async def find(
        self,
        document_type: str,
        *,
        filters: dict | None = None,
    ) -> list[dict]: ...

    async def create(self, document: dict) -> dict: ...

    async def replace(self, document: dict) -> dict: ...

    async def delete(self, document: dict) -> None: ...
```

实现：

- `MemoryDocumentStore`
- `CosmosDocumentStore`

### 10.2 ContentStorage 协议

内容存储接口应提供：

```python
class ContentStorage(Protocol):
    async def list_names(self, prefix: str) -> list[str]: ...
    async def read(self, name: str) -> StoredContent | None: ...
    async def public_url(self, name: str) -> str | None: ...
```

实现：

- `LocalContentStorage`
- `AzureContentStorage`

### 10.3 本地文件安全

本地存储必须将请求路径解析到配置根目录，并检查最终路径仍位于根目录内。

以下请求必须拒绝：

```text
../../secret.txt
<catalog-id>/../../../secret.txt
```

禁止仅使用字符串拼接读取文件，否则会产生路径穿越风险。

### 10.4 当前持久化语义

| 文档类型 | ID | Partition 值 | 删除方式 |
| --- | --- | --- | --- |
| PlayerSession | `PlayerSession-{uuid4}` | `userId` | 软删除 |
| LearnerProgress | `LearnerProgress-{uuid4}` | `userId` | 软删除 |
| LearningObject | `LearningObject-{uuid4}` | `userId` | 物理删除 |
| catalog-metadata | 外部导入时提供 | 外部导入时提供 | 当前服务不删除 |

软删除会设置：

```json
{
  "deleted": true,
  "updatedAt": "<current UTC ISO timestamp>"
}
```

Memory 和 Cosmos 的 `get`、`find` 都不返回 `deleted=true` 的文档。

当前实现没有：

- ETag 或乐观并发控制
- 事务批处理
- 自动重试和 429 退避
- Catalog 写入 API
- 数据库迁移或 Catalog 同步任务

因此多个客户端同时更新同一文档时是最后写入者获胜。生产环境如果要求
并发一致性，应在 `replace` 中加入 `_etag`/`IfNotModified`，并为冲突定义
明确的 `409` 响应。

### 10.5 Catalog 数据前置条件

Catalog API 只有读取能力。服务不会在启动时自动下载或创建 Catalog
文档。

- `memory` 后端启动时 Catalog Store 为空
- `cosmos` 后端要求 Catalog Container 已经预先导入数据
- 未找到 Catalog 时，`GET /v1/Catalog/{id}` 返回 `404`
- Learning Object 查询在 Catalog 未命中时，会把请求的 `catalogId`
  当作 Microsoft Learn UID 尝试动态解析

Catalog Container 中的文档必须符合以下形状：

```json
{
  "id": "<catalog-id>",
  "partition": "catalog",
  "type": "catalog-metadata",
  "createdAt": "2025-01-01T00:00:00+00:00",
  "updatedAt": "2025-01-01T00:00:00+00:00",
  "deleted": false,
  "data": {
    "status": "active",
    "gated": false,
    "title": "Azure Fundamentals",
    "description": "Course description",
    "prerequisites": "",
    "learningObjective": "Understand Azure",
    "subjects": [],
    "levels": [],
    "roles": [],
    "products": [],
    "skills": [],
    "tags": [],
    "locale": "en-us",
    "format": "online",
    "lengthsInMinutes": 60,
    "contributors": [],
    "provider": "mslearn",
    "sourceId": "learn.module.uid",
    "sourceUrl": "https://learn.microsoft.com/training/modules/example/",
    "learningObjectType": "module",
    "transcript": null,
    "thumbnail": null,
    "relatedLearningObjects": []
  }
}
```

示例使用固定分区值 `catalog`。实际导入可以选择其他值，但必须写入
`partition` 字段，并与 Container 的 `/partition` 定义一致。当前读取使用
查询而不是 point read，不依赖调用方提供分区值。

若本地开发需要可查询的 Catalog，必须在创建应用的同一进程中向
`app.state.services.resources.catalog` 注入测试数据，或者实现独立的
Catalog seed 功能。不能使用另一个 Python 进程向内存后端导入，因为
两个进程不会共享内存。

---

## 11. API 设计

所有业务 API 使用 `/v1` 前缀。

### 11.1 Catalog

#### 获取目录项

```http
GET /v1/Catalog/{catalogId}
X-User-Id: <user-id>
```

响应：

- `200`：返回 `CatalogItemDto`
- `404`：目录项不存在
- `401`：缺少用户身份

### 11.2 Content

#### 按目录列出内容

```http
GET /v1/Content/all-content?catalogId=<catalog-id>
X-User-Id: <user-id>
```

返回固定文件夹分组：

- `Video`
- `Close Caption`
- `Download Resources`
- `Transcript`
- `Thumbnail image`

本地目录格式：

```text
data/content/
└── <catalog-id>/
    ├── Video/
    ├── Close Caption/
    ├── Download Resources/
    ├── Transcript/
    └── Thumbnail image/
```

`.url` 文件按 Windows Internet Shortcut 格式解析：

```ini
[InternetShortcut]
URL=https://example.com/content
```

其他文件：

- Azure 模式优先返回带用户委托 SAS 的 Front Door URL
- 本地模式返回 `/v1/Content/download` API URL

#### 下载内容

```http
GET /v1/Content/download?blobName=<catalog-id>/Video/lesson.mp4
X-User-Id: <user-id>
```

响应：

- `200`：文件流
- `400`：路径非法
- `404`：文件不存在

### 11.3 Player Sessions

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/v1/PlayerSessions` | 当前用户全部会话 |
| GET | `/v1/PlayerSessions/{id}` | 获取单个会话 |
| POST | `/v1/PlayerSessions` | 创建会话 |
| PUT | `/v1/PlayerSessions/{id}` | 更新会话 |
| DELETE | `/v1/PlayerSessions/{id}` | 软删除会话 |

创建示例：

```http
POST /v1/PlayerSessions
Content-Type: application/json
X-User-Id: <user-id>

{
  "type": "ContentConsumption",
  "name": "Study",
  "playlistId": null,
  "messageCount": 0,
  "catalogIds": ["<catalog-id>"],
  "learningObjectsStream": []
}
```

列表接口支持 `$select`：

```http
GET /v1/PlayerSessions?$select=id,name
```

### 11.4 Learner Progress

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/v1/LearnerProgress` | 当前用户全部进度 |
| GET | `/v1/LearnerProgress/Catalog/{catalogId}` | 查询或创建进度 |
| PUT | `/v1/LearnerProgress/{id}` | 更新进度 |
| DELETE | `/v1/LearnerProgress/{id}` | 软删除进度 |
| GET | `/v1/LearnerProgress/Bulk` | 批量查询 |

批量查询使用重复 Query 参数：

```http
GET /v1/LearnerProgress/Bulk?userIds=u1&userIds=u2&catalogIds=c1&catalogIds=c2
```

返回按用户分组：

```json
{
  "u1": [],
  "u2": []
}
```

### 11.5 Learning Objects

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/v1/LearningObjects/Catalog/{catalogId}` | 按目录获取学习对象 |
| GET | `/v1/LearningObjects/Sessions/{sessionId}` | 获取会话中的 AI 对象 |
| GET | `/v1/LearningObjects/{id}` | 获取 AI 学习对象 |
| POST | `/v1/LearningObjects/Summary` | 创建摘要对象 |
| POST | `/v1/LearningObjects/Podcast` | 克隆已完成播客 |
| PUT | `/v1/LearningObjects/AI/{id}` | 更新 AI 对象 |
| DELETE | `/v1/LearningObjects/AI/{id}` | 删除 AI 对象 |

创建摘要：

```http
POST /v1/LearningObjects/Summary
Content-Type: application/json
X-User-Id: <user-id>

{
  "name": "Course Summary",
  "sessionId": "<session-id>",
  "catalogId": "<catalog-id>"
}
```

行为：

1. 查找相同 `catalogId` 的第一个已完成 Inline Markdown 对象
2. 如果存在，克隆其内容并标记为 `Completed`
3. 如果不存在，创建空内容并标记为 `Pending`

创建 Podcast：

1. 查找相同目录的第一个已完成 Audio 对象
2. 复制音频 URL 和 Transcript
3. 不存在时返回 `404`

### 11.6 精确 HTTP 行为

除特别说明外，创建接口当前使用 FastAPI 默认状态码 `200`，不是 `201`。
删除成功返回 `204` 且无响应体。Pydantic 请求校验失败返回 `422`。

| 接口/情况 | 当前响应 |
| --- | --- |
| 缺少用户头且不允许匿名 | `401` |
| Catalog 不存在 | `404` |
| 下载路径逃逸本地根目录 | `400`，包含明确 detail |
| 下载文件不存在 | `404` |
| 读取其他用户的 Player Session | `404` |
| 更新 Session 时 Body `userId` 与当前用户不同 | `400` |
| 更新不存在的 Session | `404` |
| 更新其他用户的 Progress | `400` |
| 删除其他用户的 Progress | `404` |
| 获取其他用户的 AI Learning Object | `401` |
| 更新或删除其他用户的 AI Learning Object | `404` |
| Podcast 没有可克隆的已完成 Audio | `404` |
| AI 更新请求中 `wasGeneratedByAI=false` | `400` |

`$select` 的当前规则：

- 使用逗号分隔字段
- 只识别响应 JSON 中的 camelCase 字段名
- 未知字段被忽略
- 不提供 `$select` 时返回完整 DTO
- 如果所有字段都未知，每个结果会变成空对象

Bulk Progress 的当前实现有一个兼容性例外：

- 路由本身没有声明 `user_id` 依赖，因此当前不要求 `X-User-Id`
- `userIds` 和 `catalogIds` 都是必填的重复 Query 参数
- 缺少参数通常由 FastAPI 返回 `422`
- 只返回实际存在记录的用户 Key；没有结果的用户不会自动出现在对象中

如果生产策略要求所有 `/v1` API 都经过身份验证，应为 Bulk 路由增加
身份依赖。该调整属于有意的 API 安全行为变更，需要同步测试。

### 11.7 AI Learning Object 的所有权边界

当前读取、更新和删除单个 AI 对象时会校验 `userId`。按 Session 列表也
同时按 `sessionId` 和当前 `userId` 过滤。

但 Summary 和 Podcast 查找可复用的已完成对象时，只按以下字段过滤：

- `catalogId`
- `type`
- `generationStatus=Completed`

当前没有按 `userId` 过滤，因此可能复用其他用户创建的同目录内容。若
这些内容不是租户共享资产，生产部署前必须增加租户/用户过滤，并定义
共享内容与私有内容的边界。

---

## 12. Microsoft Learn 内容处理

### 12.1 数据来源

处理器访问：

1. Microsoft Learn Catalog API
2. Microsoft Learn 课程 HTML 页面
3. GitHub Contents API
4. GitHub Raw Content

### 12.2 处理流程

```mermaid
sequenceDiagram
    participant API
    participant Catalog
    participant Processor
    participant Learn as Microsoft Learn
    participant GitHub

    API->>Catalog: Get catalog item
    Catalog-->>API: Provider=mslearn, SourceId
    API->>Processor: process(SourceId, CatalogId)
    Processor->>Learn: Query module/path/unit metadata
    Learn-->>Processor: Catalog metadata
    Processor->>Learn: Load course HTML
    Learn-->>Processor: source_path and git URL
    Processor->>GitHub: List module files
    GitHub-->>Processor: index.yml and unit YAML files
    Processor->>GitHub: Download Markdown includes
    GitHub-->>Processor: Raw Markdown
    Processor-->>API: Learning object hierarchy
```

### 12.3 HTML 元数据

从 Microsoft Learn 页面读取：

- `meta[name='source_path']`
- `meta[name='original_content_git_url']`
- `meta[name='gitcommit']`

从 GitHub URL 解析：

- Organization
- Repository
- Branch
- Content Path

如果缺少必要元数据，应抛出明确异常，不能返回空成功响应。

### 12.4 Markdown 处理规则

按以下顺序处理：

1. 删除 YAML Frontmatter
2. 递归展开 `[!include]`
3. 防止递归 include 循环
4. 转换 `:::no-loc`
5. 删除 Knowledge Check 部分
6. 将 Microsoft Learn 根相对链接转换为绝对 URL

Include 示例：

```markdown
[!include[](includes/introduction.md)]
```

Frontmatter 示例：

```yaml
---
title: Introduction
---
```

No-localization 示例：

```markdown
:::no-loc text="Azure AI":::
```

Knowledge Check 标题示例：

```markdown
## Knowledge check
```

### 12.5 学习对象层级

| Microsoft Learn 类型 | Learning Object 类型 |
| --- | --- |
| Learning Path | `LevelThree` |
| Module | `LevelTwo` |
| Unit | `InlineMarkdown` |

Learning Path 的输出结构：

```text
LevelThree
├── LevelTwo
│   ├── InlineMarkdown
│   └── InlineMarkdown
└── LevelTwo
    └── InlineMarkdown
```

`ancestorCatalogIds` 用于建立无数据库关系的层次：

- Module：`[learningPathCatalogId]`
- Unit：`[learningPathCatalogId, moduleCatalogId]`

### 12.6 当前解析算法的确定性规则

#### Catalog 查询

1. 请求 Catalog API 时传递
   `type=modules,learningPaths,units&uid=<uid>`
2. 按 `units`、`modules`、`learningPaths` 的顺序检查响应
3. 使用第一个非空数组中的第一项
4. 没有结果或类型无法识别时返回空集合，最终 API 返回 `404`

#### Unit

1. 请求完整 Module 列表
2. 选择第一个 `units` 数组包含当前 Unit UID 的 Module
3. 尝试按 Module UID 查找内部 Catalog Item
4. 找不到时直接使用 Module UID 作为 Module Catalog ID
5. 解析整个 Module 后，只保留 `sourceId` 等于 Unit UID 的对象

#### Module

1. 加载 Module 的 Microsoft Learn HTML 页面
2. 从 `source_path` 和 `gitcommit`/`original_content_git_url` 解析仓库
3. 调用 GitHub Contents API 列出 Module 目录
4. 选择第一个文件名以 `index.` 开头的文件作为 Module YAML
5. 选择所有扩展名为 `.yml` 且不以 `index.` 开头的文件作为 Unit YAML
6. Unit 位置优先取 `index.yml` 中 `units` 数组的索引；找不到时为 0
7. Knowledge Check Unit 被跳过
8. 单个 Unit 的 HTTP、值或缺字段错误会记录日志并跳过该 Unit
9. Module HTML、目录列表或 Module YAML 失败会向上传播，不转换为空成功

GitHub Contents API 返回顺序可能影响“第一个 index 文件”和 Unit 读取
顺序；最终 Unit 的 `position` 字段才是调用方应使用的排序依据。

#### Learning Path

1. 创建一个 `LevelThree` 根对象
2. 按 Learning Path 的 `modules` 数组顺序逐个处理 Module
3. Catalog 中找不到 Module 时使用 Module UID 作为 Catalog ID
4. Catalog API 找不到某个 Module 时跳过该 Module
5. Module 的 `LevelTwo.position` 使用其在 Learning Path 中的索引

### 12.7 Markdown 精确处理顺序

每个 Markdown 文件执行：

1. 仅删除文件开头的第一段 YAML Frontmatter
2. 从当前 Markdown 文件所在目录解析相对 Include
3. 深度优先递归展开 Include
4. 已在当前递归路径中的 Include 不再展开，原 Include 标记保持原样
5. 将 `:::no-loc text="...":::` 替换为其中的文本
6. 删除标题中包含 `knowledge check` 的整个章节
7. 只转换 Markdown 链接形式的根相对 URL
8. 去除最终内容首尾空白

当前实现不会转换 HTML `href`、Markdown 图片或非根相对链接。

### 12.8 外部错误和降级边界

- HTTPX 客户端超时为 30 秒
- GitHub Token 存在时发送 `Authorization: Bearer <token>`
- HTTP 非成功状态通过 `raise_for_status()` 抛出
- 页面缺少 `source_path` 或 Git URL 时抛出 `ValueError`
- Git URL不符合预期模式时，仓库信息回退为
  `MicrosoftDocs/learn` 的 `main` 分支
- 服务当前没有重试、断路器、缓存或并发上限
- 单 Unit 失败允许部分成功；Module 级失败不允许伪装成成功空结果

---

## 13. FastAPI 应用生命周期

应用创建流程：

1. 加载 `Settings`
2. 验证后端配置
3. 创建 `StoreResources`
4. 创建所有业务服务
5. 将 Settings 和 Services 放入 `app.state`
6. 注册 `/v1` Router
7. 注册 `/health`
8. 应用停止时关闭：
   - HTTPX Client
   - Cosmos Client
   - Blob Service Client
   - Azure Credential

应用工厂必须支持注入 Settings：

```python
def create_app(settings: Settings | None = None) -> FastAPI:
    ...
```

这样测试可以创建独立的内存应用，不依赖进程环境变量。

---

## 14. 本地运行

### 14.1 启动命令

```powershell
Set-Location "AI.ContentService"
.\.venv\Scripts\Activate.ps1
$env:AI_CONTENT_ALLOW_ANONYMOUS = "true"
uvicorn ai_content_service.main:app --reload
```

默认地址：

```text
http://127.0.0.1:8000
```

### 14.2 验证健康状态

```powershell
Invoke-RestMethod "http://127.0.0.1:8000/health"
```

预期：

```json
{
  "status": "Healthy"
}
```

### 14.3 OpenAPI

| 页面 | URL |
| --- | --- |
| Swagger UI | `http://127.0.0.1:8000/docs` |
| ReDoc | `http://127.0.0.1:8000/redoc` |
| OpenAPI JSON | `http://127.0.0.1:8000/openapi.json` |

---

## 15. 测试方案

### 15.1 测试原则

测试应用必须使用：

- 内存文档存储
- 临时本地内容目录
- ASGI Transport
- 显式 `X-User-Id`

不应在单元/API 测试中访问真实 Azure 资源。

### 15.2 必要测试

至少覆盖以下场景：

1. Player Session 创建、列表、读取和删除
2. `$select` 字段过滤
3. 已完成 Learner Progress 不能回退
4. Summary 默认创建 `Pending`
5. 本地内容列表和下载
6. 缺少用户身份返回 `401`

### 15.3 执行测试

```powershell
python -m compileall -q src tests
python -m pytest -q
python -m pip check
```

当前解决方案的基准结果：

```text
4 passed
No broken requirements found.
```

四个测试函数实际覆盖：

1. Player Session 创建、`$select`、读取和软删除
2. Completed Progress 不允许回退
3. Summary Pending、本地内容列表和文件下载
4. 缺少用户身份返回 `401`

“4 passed”是当前最小回归基线，不等于全部 16 个路径、Azure 后端或
Microsoft Learn 解析已经通过验证。

### 15.5 完整兼容测试矩阵

要声明“接口兼容”，还应增加以下测试：

| 领域 | 必测内容 |
| --- | --- |
| Models | camelCase、额外字段忽略、枚举和边界值 |
| Sessions | 两个类型转换限制、去重、跨用户访问 |
| Progress | 自动创建、Catalog 不可变、Bulk、删除所有权 |
| Learning Objects | Summary 克隆、Podcast、AI 更新字段、所有权 |
| Content | 五个固定分组、`.url`、404、路径穿越 |
| Microsoft Learn | Module、Path、Unit、Include 循环、部分失败 |
| Cosmos | 分区字段、软删除过滤、替换和权限失败 |
| Blob | 列表、下载、Content-Type、Front Door SAS |
| Lifespan | HTTPX、Credential、Cosmos 和 Blob 客户端关闭 |

外部 HTTP 测试应使用 `httpx.MockTransport` 或等价 Mock，不依赖实时
Microsoft Learn/GitHub。Azure 集成测试应单独标记，不能混入默认单元
测试。

### 15.4 OpenAPI 验证

```powershell
python -c "from ai_content_service.main import app; schema=app.openapi(); print(schema['info']['title']); print(len(schema['paths']))"
```

预期：

```text
AI.ContentService
16
```

---

## 16. Azure 资源搭建

### 16.1 Cosmos DB

创建：

1. Azure Cosmos DB for NoSQL Account
2. Database，例如 `<database-name>`
3. Main Container，例如 `main`
4. Catalog Container，例如 `catalog`

两个容器的 Partition Key 均配置为：

```text
/partition
```

推荐为服务托管身份授予：

```text
Cosmos DB Built-in Data Contributor
```

### 16.2 Storage Account

创建：

1. Storage Account
2. Blob Container：`content`
3. 可选 Azure Front Door 或 CDN

推荐为服务托管身份授予：

```text
Storage Blob Data Reader
Storage Blob Delegator
```

如果服务将来需要上传内容，再增加：

```text
Storage Blob Data Contributor
```

### 16.3 Managed Identity

部署环境使用系统分配或用户分配托管身份。

代码统一使用：

```python
DefaultAzureCredential()
```

不要将以下内容写入源码或 `.env`：

- Client Secret
- Storage Account Key
- Cosmos Primary Key
- SAS Token

### 16.4 GitHub Token

Microsoft Learn 处理会访问 GitHub API。匿名 GitHub API 有较低的速率限制。

生产环境建议通过 Secret Store 注入：

```text
AI_CONTENT_GITHUB_TOKEN
```

Token 只需要只读公开内容的最小权限。

---

## 17. 容器化部署建议

项目当前可直接使用 Uvicorn 运行。生产容器可使用以下 Dockerfile：

```dockerfile
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src

RUN python -m pip install --no-cache-dir .

EXPOSE 8000

CMD ["uvicorn", "ai_content_service.main:app", \
     "--host", "0.0.0.0", "--port", "8000"]
```

构建：

```powershell
docker build -t ai-content-service:latest .
```

运行本地模式：

```powershell
docker run --rm -p 8000:8000 `
  -e AI_CONTENT_ALLOW_ANONYMOUS=true `
  -e AI_CONTENT_DOCUMENT_BACKEND=memory `
  -e AI_CONTENT_STORAGE_BACKEND=local `
  -v "${PWD}\data\content:/app/data/content:ro" `
  ai-content-service:latest
```

Dockerfile 没有把 `data/content` 复制进镜像，因此本地文件模式需要挂载
目录；不挂载时服务仍可启动，但内容列表为空，下载返回 `404`。

生产环境建议：

- Azure Container Apps、AKS 或 App Service for Containers
- 启用 Managed Identity
- 配置最小 RBAC 权限
- 设置健康探针 `/health`
- 将配置作为环境变量注入
- 不在镜像内写入生产 `.env`

---

## 18. 可观测性建议

当前健康检查只报告进程健康：

```http
GET /health
```

生产增强建议：

1. 添加结构化 JSON 日志
2. 添加 Correlation ID
3. 集成 OpenTelemetry
4. 区分 Liveness 与 Readiness
5. Readiness 检查 Cosmos 和 Blob 连通性
6. 记录外部 Microsoft Learn/GitHub 请求耗时
7. 对外部 API 的非成功响应记录状态码和目标域名
8. 不在日志中记录 Token、SAS 或用户隐私数据

---

## 19. 可靠性与错误处理

实现时必须遵守以下规则：

1. Azure 配置不完整时启动失败
2. 外部 API 返回错误时保留明确异常
3. 不将外部失败转换为成功空结果
4. 文件不存在返回 `404`
5. 路径穿越返回 `400`
6. 身份缺失返回 `401`
7. 不属于当前用户的资源按接口规则返回 `401`、`404` 或 `400`
8. Pydantic 输入错误由 FastAPI 返回 `422`
9. 资源关闭放在 FastAPI Lifespan 中

---

## 20. 性能和扩展建议

当前内存后端是开发实现，不适合多实例生产部署。

生产扩展建议：

1. 使用 Cosmos DB 替代内存后端
2. 为常用查询建立合适索引
3. 缓存 Microsoft Learn Catalog 响应
4. 缓存已解析的 Markdown 学习对象
5. 为 GitHub 请求增加有限重试和指数退避
6. 对 Microsoft Learn 内容处理设置并发上限
7. 大文件下载使用流式 Blob 下载，避免一次性读取全部内容
8. 将耗时内容生成迁移到队列和后台 Worker

如果引入缓存，缓存 Key 至少包含：

- Catalog ID
- Source ID
- 内容版本或 Git Commit
- 处理器版本

---

## 21. 完整复建检查清单

### 项目

- [ ] 使用 Python 3.11+
- [ ] 创建 `src` 布局
- [ ] 创建 `pyproject.toml`
- [ ] 安装运行与开发依赖
- [ ] 创建应用工厂 `create_app`

### 模型

- [ ] 全部 JSON 字段使用 camelCase
- [ ] 枚举值与本文档一致
- [ ] Progress 限制在 0 到 100
- [ ] 时间字段使用带时区 UTC

### 存储

- [ ] 实现 `DocumentStore`
- [ ] 实现内存文档存储
- [ ] 实现 Cosmos 文档存储
- [ ] 实现 `ContentStorage`
- [ ] 实现本地内容存储
- [ ] 实现 Azure Blob 内容存储
- [ ] 本地路径有目录逃逸保护
- [ ] 明确 Catalog 数据导入方式
- [ ] Catalog Container 已有合法 `catalog-metadata` 文档
- [ ] 明确软删除与物理删除差异

### API

- [ ] 实现全部 16 个 OpenAPI 路径
- [ ] 实现 `X-User-Id`
- [ ] 实现 Player Session 状态约束
- [ ] 实现 Learner Progress 状态约束
- [ ] 实现 AI Learning Object 所有权检查
- [ ] 实现内容列表和下载

### Microsoft Learn

- [ ] 调用 Catalog API
- [ ] 解析 HTML Meta
- [ ] 读取 GitHub Contents
- [ ] 解析 Module 和 Unit YAML
- [ ] 展开 Markdown Include
- [ ] 删除 Frontmatter
- [ ] 删除 Knowledge Check
- [ ] 构建 L3/L2/L1 层级

### Azure

- [ ] 创建 Cosmos Database 和两个 Container
- [ ] Partition Key 为 `/partition`
- [ ] 创建 Blob Container
- [ ] 配置 Managed Identity
- [ ] 配置 Cosmos 和 Storage RBAC
- [ ] 不使用明文密钥

### 验证

- [ ] `python -m compileall -q src tests`
- [ ] `python -m pytest -q`
- [ ] `python -m pip check`
- [ ] `/health` 返回 `Healthy`
- [ ] `/openapi.json` 成功生成
- [ ] Swagger UI 可以调用本地接口
- [ ] 保存并比较 OpenAPI JSON
- [ ] 固定依赖锁文件或记录完整依赖快照
- [ ] Microsoft Learn/GitHub Mock 测试通过
- [ ] Azure 集成测试在独立环境通过

---

## 22. 完成标准

满足以下条件时，可认为已搭建出与当前公开契约兼容的项目：

1. 项目可以通过 editable install 安装
2. FastAPI 服务可以正常启动和关闭
3. OpenAPI 标题为 `AI.ContentService`
4. OpenAPI 包含 16 个路径
5. 5 组核心 API 可以正常调用
6. 本地内存和本地文件模式无需 Azure 即可运行
7. Azure 配置完整时可以切换到 Cosmos 和 Blob
8. 用户资源具有所有权隔离
9. Learner Progress 状态转换规则生效
10. Microsoft Learn Module、Learning Path 和 Unit 可以转换为学习对象
11. 最小回归测试和第 15.5 节的适用测试全部通过
12. 依赖检查不存在损坏项

若要进一步声明“生产完整”，还必须满足：

1. 使用锁文件构建可重复镜像
2. 使用 IaC 创建 Azure 资源和 RBAC
3. Catalog 数据有版本化导入或同步流程
4. 外部 HTTP 具备超时、有限重试、退避和监控
5. Cosmos 更新具备明确的并发策略
6. Readiness 能验证必要依赖
7. 完成租户隔离审查，尤其是 Summary/Podcast 内容复用
8. 完成负载、故障恢复和安全测试

本文档能够指导实现与当前 `AI.ContentService` 架构和公开行为兼容的
服务，但不是源码、锁文件、OpenAPI 快照和 IaC 的替代品。复建交付物应
同时保存这些资产，才能形成可审计、可重复的完整解决方案。

