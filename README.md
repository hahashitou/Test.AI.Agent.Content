# AI.ContentService

`AI.ContentService` is a Python/FastAPI content service. It exposes v1 REST
routes with camelCase JSON fields and supports local and Azure-backed storage.

For the complete architecture and step-by-step reconstruction guide, see
[`SOLUTION.md`](./SOLUTION.md).

## Included

- Catalog lookup
- Player session CRUD
- Learner progress CRUD and bulk lookup
- Catalog and AI-generated learning objects
- Microsoft Learn catalog/GitHub ingestion and Markdown normalization
- Azure Cosmos DB and in-memory document backends
- Azure Blob Storage and local filesystem content backends
- OpenAPI at `/docs` and health checks at `/health`

## Run locally

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
$env:AI_CONTENT_ALLOW_ANONYMOUS = "true"
uvicorn ai_content_service.main:app --reload
```

The local defaults use in-memory documents and `data/content` for files.
API requests normally require an `X-User-Id` header. Anonymous access must be
enabled explicitly for local development.

## Azure configuration

Copy `.env.example` to `.env` or provide the equivalent environment variables.
Azure backends use `DefaultAzureCredential`, so no credentials are stored in
the project.

Use `AI_CONTENT_DOCUMENT_BACKEND=cosmos` with the Cosmos settings and
`AI_CONTENT_STORAGE_BACKEND=azure` with the Blob settings. Configuration is
validated at startup; incomplete Azure configuration fails immediately.

## API compatibility

The migrated routes retain the original casing and paths:

- `/v1/Catalog`
- `/v1/Content`
- `/v1/LearnerProgress`
- `/v1/LearningObjects`
- `/v1/PlayerSessions`

User identity is represented by the configurable `X-User-Id` request header.
An API gateway can validate the caller and populate that header before
forwarding requests.

