# Kagaz

Kagaz is a multi-organization document workflow platform. It helps teams upload documents, extract useful information, check that information against organizational policies, and route work for review and approval. AI assists with classification, extraction, and policy analysis; authorization rules and workflow decisions remain enforced by the backend.

## How it works

```mermaid
flowchart LR
    U[Submitter uploads a file] --> T[Read PDF text or run OCR]
    T --> C[Classify document]
    C --> E[Extract typed fields]
    E --> V[Check applicable policies]
    V --> R{Workflow decision}
    R -->|Needs attention| RV[Reviewer checks and comments]
    RV -->|Ready| AP[Approver decides]
    RV -->|Changes needed| U
    R -->|No review required yet| RV
    AP --> AT[Audit history and notifications]
    RV --> AT
```

The exact path depends on document state and user permissions. Low-confidence or inconclusive results can be sent to a person. Policy checks return evidence and may require human review; they do not replace workflow approval.

## System overview

```mermaid
flowchart TB
    Browser[Next.js web app] -->|REST API| API[FastAPI backend]
    Browser -->|Sign-in| Auth[Supabase Auth]
    API -->|Verify access token| Auth
    API -->|Profiles, memberships, workflow, policies| DB[(PostgreSQL + pgvector)]
    API -->|Document files| Files[Local file storage]
    API -->|Policy source files, when configured| S3[AWS S3]
    API -->|Classification and extraction| OR[OpenRouter]
    API -->|Policy embeddings and assistant| Gemini[Google Gemini]
    API -. optional identity cache .-> Redis[(Redis)]
```

Kagaz stores workspace roles and organization memberships in its database. Supabase Auth manages credentials and access tokens. The backend checks permissions and organization/document access for protected operations; frontend route visibility is not a security boundary. Redis is optional. Document uploads use the configured local storage directory; policy source files can use S3 when configured.

## Main capabilities

- Upload PDF and image documents, read embedded PDF text, and OCR scanned PDFs and images.
- Classify documents and extract structured fields with OpenRouter when configured.
- Ingest organization policies, index clauses with Gemini embeddings and pgvector, validate extracted fields, and ask evidence-grounded questions.
- Route documents through submit, review, changes, and approval states with comments, notifications, and audit history.
- Manage organizations, memberships, roles, and policy access with backend-enforced authorization.

## Technology

| Area | Current implementation |
|---|---|
| Web app | Next.js, React, TypeScript, Tailwind CSS |
| API | Python 3.11+, FastAPI, SQLAlchemy, Alembic |
| Database | PostgreSQL; pgvector for policy embeddings |
| Identity | Supabase Auth; Kagaz database memberships and roles |
| Document AI | OpenRouter for classification and structured extraction |
| Policy AI | Gemini for embeddings, policy validation, and assistant answers |
| OCR | `pypdf`, `python-docx`, RapidOCR ONNX Runtime, `pdf2image` and Poppler for scanned PDFs |
| Optional services | Redis for identity/context caching; AWS S3 for policy source files |

## Get started

### Requirements

- Python 3.11 or newer
- Node.js 20 or newer and npm
- PostgreSQL with the `vector` extension, or Docker Compose
- A Supabase project with email/password authentication enabled
- Optional: Poppler for scanned PDF OCR, OpenRouter and Gemini API keys for AI features

### Docker Compose

Docker starts PostgreSQL with pgvector, Redis, the API, and the web app. Supabase Auth remains hosted.

1. Copy `backend/.env.example` to `backend/.env` and set the Supabase URL and anon/publishable key. Add AI keys to enable those features.
2. Set the frontend build-time Supabase values, then run:

```powershell
$env:NEXT_PUBLIC_SUPABASE_URL="https://your-project.supabase.co"
$env:NEXT_PUBLIC_SUPABASE_ANON_KEY="your-supabase-anon-key"
docker compose up --build
```

Open the app at `http://localhost:3002`; the API is at `http://localhost:8001`.

### Run services directly

Set up the backend from the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
Copy-Item backend\.env.example backend\.env
```

Set `DATABASE_URL`, `SUPABASE_URL`, and `SUPABASE_ANON_KEY` in `backend/.env`. Enable the vector extension in the database, then apply migrations and start the API:

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m alembic upgrade head
..\.venv\Scripts\python.exe -m uvicorn main:app --reload --port 8001
```

In a second terminal, set up and start the frontend:

```powershell
Set-Location frontend
npm ci
Copy-Item .env.example .env.local
```

Set `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY`, and `NEXT_PUBLIC_API_URL` in `frontend/.env.local`, then run `npm run dev -- --port 3001`. The app is at `http://localhost:3001`.

### Configuration notes

- `OPENROUTER_API_KEY` enables classification and field extraction.
- `GEMINI_API_KEY` enables policy embeddings, validation, and assistant responses.
- `ENABLE_API_DOCS=true` enables FastAPI's `/docs` and `/redoc` locally.
- Never put Supabase service-role or secret keys in `NEXT_PUBLIC_` variables.

## Architecture and implementation map

```text
backend/
  api/             Health, authentication, and document upload endpoints
  app/api/routes/  Policy, workflow, review, admin, assistant, and notification endpoints
  services/        OCR, AI, policy retrieval, authorization, audit, and storage logic
  app/models/      Database models
  migrations/      Alembic schema history
  tests/           API, service, workflow, and security tests
frontend/
  app/             Next.js routes, workspace screens, and shared UI
docs/              Project documentation, design, requirements, and test evidence
sample/            Example documents and policies for development/manual evaluation
scripts/           Evaluation and operational scripts
```

For endpoint behavior, start with the [API design](docs/guides/api-design.md). For policy indexing and evidence checks, see the [RAG guide](docs/guides/rag.md). The docs index describes the rest of the repository material and identifies files that may need content updates.

## Deployment and operations

The repository includes a Render blueprint (`render.yaml`) and a Docker Compose setup for local development. Health endpoints are `GET /api/health` and `GET /api/health/ready`.

## Documentation

See [docs/README.md](docs/README.md) for the documentation map. Contribution workflow is in [CONTRIBUTING.md](CONTRIBUTING.md).
