# Kagaz

Kagaz is an AI-assisted document workflow automation platform that helps organizations ingest, classify, extract, validate, and approve documents with an auditable trail. It is designed for **Academic**, **HR**, **Finance**, and general organizational workflows.

## Workflow Overview

```text
Upload → Text Extraction / OCR → AI Classification → Structured Field Extraction → Policy Validation (RAG) → Review & Approval → Audit Trail
```

## Key Features

- **Document Ingestion & OCR**: Upload PDF, PNG, JPG, and JPEG files (up to 10 MiB). Extracts text from digital PDFs via `pypdf` and runs local OCR (`rapidocr_onnxruntime` + `pdf2image`) on scanned PDFs and images.
- **AI Classification & Field Extraction**: Classifies documents (e.g., invoices, contracts, HR forms, academic records) and extracts structured fields using OpenRouter (`OPENROUTER_API_KEY`).
- **Policy Knowledge Base (RAG) & Validation**: Ingest organization policies (PDF, DOCX, TXT, or inline text), split into clauses, embed with Google Gemini (`GEMINI_API_KEY`), and store in PostgreSQL with `pgvector`. Validates extracted document fields against applicable policy clauses with verified quotes, and provides a cited document Q&A assistant.
- **Review, Approval & Audit Trail**: Role-based review and approval queues, workflow state transitions, in-app notifications, and full document audit history.
- **Multi-Organization & Auth**: Supabase Auth (email/password) paired with backend-enforced organization memberships, workspace roles, and system/org administration.
- **Flexible Storage & Caching**: Supports local disk or private AWS S3 buckets for documents and policies, plus optional Redis caching for validated Supabase tokens and user/organization context.

## Tech Stack

| Layer | Technologies |
|---|---|
| **Frontend** | Next.js 16, React 19, TypeScript, Tailwind CSS 4, Supabase JS |
| **Backend** | Python 3.11+, FastAPI, SQLAlchemy, Alembic, Pydantic, Uvicorn |
| **Database & Vector Store** | PostgreSQL with `pgvector` |
| **Cache** | Redis (optional, for token & membership caching) |
| **Auth** | Supabase Auth |
| **OCR & Parsing** | `pypdf`, `python-docx`, `rapidocr_onnxruntime`, `pdf2image` (Poppler) |
| **AI & Embeddings** | OpenRouter (classification & extraction), Google Gemini (RAG embeddings & assistant) |
| **Storage** | Local filesystem or AWS S3 (`boto3`) |
| **Deployment** | Vercel (Frontend), Render (Backend + Redis via `render.yaml`), Supabase, Docker Compose |

## Getting Started

### Prerequisites

- **Python 3.11+**
- **Node.js 20+** (or 24+) and **npm**
- **PostgreSQL** with the `vector` (`pgvector`) extension enabled
- **Supabase** project with Email/Password auth enabled
- *(Optional)* **Docker & Docker Compose** for containerized local setup
- *(Optional)* **Poppler** (for rendering scanned PDFs during OCR)

### Option 1: Docker Compose (Recommended for full local stack)

Docker Compose starts PostgreSQL (`pgvector/pgvector:pg16`), Redis (`redis:7-alpine`), the FastAPI backend, and the Next.js frontend. Supabase Auth remains hosted.

1. Configure `backend/.env` from `backend/.env.example` with your `SUPABASE_URL`, `SUPABASE_ANON_KEY`, and optional AI keys (`OPENROUTER_API_KEY`, `GEMINI_API_KEY`).
2. Set the frontend build-time Supabase variables and start the stack:

```powershell
$env:NEXT_PUBLIC_SUPABASE_URL="https://your-project.supabase.co"
$env:NEXT_PUBLIC_SUPABASE_ANON_KEY="your-supabase-anon-key"
docker compose up --build
```

- **Frontend**: `http://localhost:3001`
- **Backend API**: `http://localhost:8001`

### Option 2: Run Manually

#### 1. Backend

From the repository root (PowerShell):

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
Copy-Item backend\.env.example backend\.env
```

Edit `backend/.env` and set at minimum:
- `DATABASE_URL` (PostgreSQL connection string; ensure `CREATE EXTENSION IF NOT EXISTS vector;` is enabled)
- `SUPABASE_URL` and `SUPABASE_ANON_KEY`
- `OPENROUTER_API_KEY` *(optional; required for classification & field extraction)*
- `GEMINI_API_KEY` *(optional; required for policy RAG & assistant)*
- `ENABLE_API_DOCS=true` *(optional; enables `/docs` and `/redoc` locally)*

Run migrations and start the API server:

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m alembic upgrade head
..\.venv\Scripts\python.exe -m uvicorn main:app --reload --port 8001
```

- **Health Check**: `http://127.0.0.1:8001/api/health`
- **Readiness Check**: `http://127.0.0.1:8001/api/health/ready`
- **Interactive API Docs** (when `ENABLE_API_DOCS=true`): `http://127.0.0.1:8001/docs`

#### 2. Frontend

In a second terminal from the repository root:

```powershell
Set-Location frontend
npm ci
Copy-Item .env.example .env.local
```

Edit `frontend/.env.local` with your `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY`, and `NEXT_PUBLIC_API_URL` (e.g., `http://127.0.0.1:8001`), then start the dev server:

```powershell
npm run dev -- --port 3001
```

- **Frontend**: `http://localhost:3001`

## Deployment

Kagaz is deployed using the following production architecture:

- **Frontend (Vercel)**: Next.js app deployed from `frontend/` with `NEXT_PUBLIC_SUPABASE_URL`, `NEXT_PUBLIC_SUPABASE_ANON_KEY`, and `NEXT_PUBLIC_API_URL` configured in Vercel Project Settings.
- **Backend & Cache (Render)**: FastAPI API (`kagaz-api`) and Redis (`kagaz-redis`) provisioned via [render.yaml](render.yaml). Database migrations (`alembic upgrade head`) run automatically on startup.
- **Auth & Database (Supabase)**: Supabase Auth for email/password authentication and Supabase PostgreSQL with the `vector` (`pgvector`) extension enabled.
- **File Storage (AWS S3)**: Private S3 buckets (`S3_DOCUMENT_BUCKET`, `S3_POLICY_BUCKET`) for uploaded documents and policy source files.

### Health & Readiness Endpoints

- `GET /api/health` — Liveness check (used by Render/Docker).
- `GET /api/health/ready` — Readiness check verifying PostgreSQL, Redis, S3, and Supabase connectivity (returns `503` if any dependency is unavailable).

For full setup and production rules, see [docs/deployment.md](docs/deployment.md).

## Testing & Verification

### Backend

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m compileall -q .
..\.venv\Scripts\python.exe -m alembic upgrade head --sql
..\.venv\Scripts\python.exe -m pytest tests -v
```

### Mutation testing

The latest targeted backend mutation run recorded a **mutation score of 85.79%**, with **471 killed and 78 surviving mutants**. The run selected 552 mutants; two timeouts and one suspicious result are excluded from the calculation. See the [QA-16 mutation report](docs/testing/mutation-test-report.md) for its scope and evidence.

### Frontend

```powershell
Set-Location frontend
npm run lint
npx tsc --noEmit
npm run build
```

## Repository Structure

```text
backend/        FastAPI application, API routes, services, Alembic migrations, and pytest suite
frontend/       Next.js application, pages, components, and auth/API client
docs/           Architecture, API design, RAG, deployment, requirements, and testing docs
sample/         Sample documents and policy files for development and testing
scripts/        Evaluation and smoke-test scripts
database/       Database documentation
docker-compose.yml  Local multi-container setup (Postgres + pgvector, Redis, Backend, Frontend)
render.yaml     Render Blueprint for deploying the backend API and Redis
```

## Documentation

- [Architecture](docs/architecture.md)
- [API Design](docs/api-design.md)
- [Policy Knowledge Base & RAG](docs/rag.md)
- [Deployment Guide](docs/deployment.md)
- [Technology Stack](docs/tech_stack.md)
- [Testing Strategy](docs/testing-strategy.md)
- [Functional Requirements](docs/Functional_Requirement.md)
- [Non-Functional Requirements](docs/Non_Functional_Requirements.md)
- [User Stories](docs/user-stories.md)
- [Backend Setup](backend/README.md)
- [Frontend Setup](frontend/README.md)
- [Contributing Guidelines](CONTRIBUTING.md)

## Contributing

Please follow the branch naming, commit conventions, and PR rules in [CONTRIBUTING.md](CONTRIBUTING.md).
