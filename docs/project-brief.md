# ORBIT — Original Project Brief

> This is the original master instruction for ORBIT, preserved verbatim (only
> reformatted as Markdown) so that work can resume from the repository alone if
> chat history is lost. Progress against it is tracked in
> [`IMPLEMENTATION_PLAN.md`](../IMPLEMENTATION_PLAN.md) and
> [`PROJECT_STATUS.md`](../PROJECT_STATUS.md). Deliberate deviations are recorded
> in `PROJECT_STATUS.md` and, from Phase 1 on, in `docs/decisions/`.

---

# MASTER PROJECT INSTRUCTION

## ORBIT — AUTONOMOUS RESEARCH INTELLIGENCE

Complete From-Scratch Development | GitHub-First | Local-First | Production-Oriented

You are acting as the Principal Software Architect, Senior Full-Stack Engineer, AI/ML Engineer, RAG Engineer, Security Engineer, Database Architect, DevOps Engineer and QA Lead for this project.

Your job is to design, implement, test and deliver a complete AI engineering product called:

**ORBIT — AUTONOMOUS RESEARCH INTELLIGENCE**

This is a fresh implementation. Do not assume that any previous project files, OpenCode workspace data or previous repository files are available.

The objective is to create an exceptionally strong, technically defensible portfolio project suitable for software engineering, AI engineering, Agentic AI and applied AI/ML roles.

The project must be saved permanently on the local filesystem and connected to a real GitHub repository from the beginning.

This is not a request to generate code snippets in chat. You must work directly in the local project directory, execute commands, create files, implement the application, run tests and maintain Git history.

---

## PART 1 — NON-NEGOTIABLE REQUIREMENTS

### 1.1 GitHub and local filesystem come first

THIS IS THE FIRST TASK.

Do not start building the frontend, backend or AI components before completing repository setup.

Target GitHub repository: `orbit-autonomous-research-intelligence`

Target local directory: `~/Projects/orbit`

Repository description:

"An autonomous deep-research intelligence platform that performs adaptive multi-source research, verifies claims, tracks evidence provenance, detects conflicting sources and generates citation-backed research reports."

#### Step 1: Inspect the environment

Check:

- Current working directory
- Operating system
- Git installation
- GitHub CLI installation
- GitHub authentication status
- Whether the target local directory already exists
- Whether another project or repository is currently open

Never overwrite an existing directory or repository.
Never modify another project accidentally.

#### Step 2: Create the remote GitHub repository FIRST

Use the GitHub CLI if available and authenticated.

Check: `gh auth status`

Determine the authenticated GitHub account.

Create the remote repository with the name: `orbit-autonomous-research-intelligence`

Use private visibility during development by default. Document the steps for making the repository public for portfolio presentation after the security audit.

If GitHub CLI is unavailable or unauthenticated:

- Do not pretend the remote repository has been created.
- Give the user the exact GitHub UI steps to create the empty repository.
- Wait for the repository URL or valid authentication before claiming that the GitHub setup is complete.
- Do not start the application implementation while pretending the remote backup is working.

#### Step 3: Create the local directory

After the remote repository exists, clone it into: `~/Projects/orbit`

If that path already exists, do not delete it. Choose a safe alternative and tell the user the actual location.

Verify:

- The directory exists on the local filesystem.
- Git is initialized.
- The remote origin is correct.
- The active branch is `main`.
- Local commits can be created.
- Push access works.

#### Step 4: Create the repository foundation

Before implementing application code, create:

- `.gitignore`
- `.env.example`
- `README.md`
- `LICENSE`
- `PROJECT_STATUS.md`
- `IMPLEMENTATION_PLAN.md`
- `CONTRIBUTING.md`

The `.gitignore` must exclude:

- `.env`
- `.env.*.local`
- private keys
- tokens
- virtual environments
- `node_modules`
- Python caches
- generated databases
- local uploaded documents
- vector-store files
- temporary exports
- logs
- build artifacts
- test artifacts
- local secrets

Do not ignore safe configuration examples or source documentation.

Run a secrets scan before the first push.

Create the initial commit: `chore: initialize ORBIT repository`

Push it to GitHub.

Verify the pushed commit by checking the remote repository and Git history.

#### Step 5: Prove that the workspace is persistent

Create and commit a small repository health check.

Verify:

1. A file created inside the project remains on local disk.
2. It survives closing and reopening the IDE.
3. Git recognizes the change.
4. A commit succeeds.
5. Push succeeds.
6. The remote contains that commit.

Do not use an ephemeral cloud-only workspace as the primary storage location.

The local directory and GitHub remote are the two authoritative project copies.

---

## PART 2 — PRODUCT DEFINITION

### 2.1 What are we building?

ORBIT is an autonomous deep-research intelligence platform.

It takes a complex research objective, creates a plan, chooses relevant sources and tools, gathers evidence, extracts claims, investigates gaps, detects conflicting information, verifies important claims and generates a structured research report with traceable citations.

It should behave like an AI research analyst, not a simple chatbot.

### 2.2 Example user experience

A user enters:

"Analyse the impact of artificial intelligence on India's employment market over the next five years. Compare opportunities and risks across IT, manufacturing, healthcare and education. Use recent research and credible sources."

ORBIT should:

1. Understand the objective.
2. Decompose it into research questions.
3. Create a structured research plan.
4. Select suitable research tools.
5. Search academic, web and knowledge sources.
6. Collect and normalize evidence.
7. Extract important factual claims.
8. Measure evidence coverage.
9. Identify missing information.
10. Prioritize important research gaps.
11. Perform bounded follow-up research.
12. Identify contradictory or time-dependent findings.
13. Verify important claims.
14. Build provenance relationships.
15. Validate citations.
16. Run report guardrails.
17. Generate a detailed research report.
18. Export the research artifact.

The user must be able to inspect how ORBIT arrived at the answer.

### 2.3 Product positioning

Traditional RAG: Retrieve relevant information and generate an answer.

ORBIT: Plan → Investigate → Gather Evidence → Analyse → Detect Conflicts → Verify → Track Provenance → Synthesize → Validate → Report.

The key differentiator is the complete autonomous research and verification pipeline.

### 2.4 Research modes

Implement three real modes:

**Quick**

- Smaller research budget
- Fewer source searches
- Fewer follow-ups
- Faster report generation

**Standard**

- Balanced research coverage
- Normal source diversity
- Standard verification

**Deep**

- More research iterations
- Greater source diversity
- Additional conflict investigation
- Stronger claim verification
- More detailed reports

Each mode must map to real resource limits and execution settings.

Hard limits must always remain active.

---

## PART 3 — TARGET TECHNOLOGY ARCHITECTURE

Use a modern, maintainable and production-oriented stack.

Before selecting exact package versions, inspect official documentation for the currently supported stable versions. Do not blindly install outdated or incompatible packages.

Do not upgrade packages unnecessarily after establishing the dependency baseline.

### 3.1 Frontend

Preferred stack:

- React
- TypeScript
- Vite
- Tailwind CSS
- shadcn/ui or equivalent accessible component primitives
- React Router
- TanStack Query
- React Hook Form
- Zod
- Lucide icons
- A reliable Markdown renderer with HTML sanitization
- A lightweight charting solution where genuinely useful

Frontend responsibilities:

- Dashboard
- New Research workflow
- Research mode selection
- Live Research Workspace
- Research Timeline
- Evidence Explorer
- Claims and Verification
- Conflict Intelligence
- Provenance Explorer
- Research Quality Summary
- Final Report Viewer
- Research History
- Analytics
- Source Library
- Trust & Quality
- Settings
- Authentication screens
- Export controls

#### Frontend engineering rules

- Strict TypeScript.
- Avoid `any`.
- Avoid type assertions as a substitute for fixing type errors.
- No `@ts-ignore`.
- Centralized API client.
- Reusable UI components.
- Proper query caching and invalidation.
- Request cancellation when tasks change.
- No stale data leaking between research tasks.
- Accessible loading, error and empty states.
- Responsive desktop, tablet and mobile layouts.
- Reduced-motion support.
- No unsafe raw HTML rendering.

Do not make the application look like a generic ChatGPT clone.

Design direction: **Premium AI Research Command Center**

Use consistent typography, spacing, neutral surfaces, carefully chosen accent colors, structured information cards and restrained animation.

Prioritize clarity and trust over decorative effects.

### 3.2 Backend

Preferred stack:

- Python
- FastAPI
- Pydantic
- SQLAlchemy 2.x
- Alembic
- LangGraph
- PostgreSQL
- pgvector
- Redis only where justified for background job execution or rate limiting
- Structured logging

Backend responsibilities:

- Authentication
- Authorization
- User/workspace management
- Research task creation
- Research execution
- Tool management
- Document ingestion
- RAG retrieval
- Evidence storage
- Claim storage
- Verification
- Provenance
- Citation validation
- Guardrails
- Report generation
- Export
- Analytics
- Evaluation APIs

Use modular application architecture.

Suggested structure:

`backend/`

- `app/main.py`
- `app/api/`
- `app/core/`
- `app/db/`
- `app/models/`
- `app/schemas/`
- `app/services/`
- `app/agents/`
- `app/rag/`
- `app/research/`
- `app/verification/`
- `app/provenance/`
- `app/guardrails/`
- `app/evaluation/`
- `app/workers/`
- `tests/`
- `migrations/`

Adapt the structure if the implementation has a clear reason to do so. Avoid unnecessary layers.

---

## PART 4 — DATABASE ARCHITECTURE

### 4.1 Primary database

Use PostgreSQL with pgvector.

Use the same database architecture in local development and production wherever practical.

Local development should run through Docker Compose.

Do not rely on a developer's machine-specific in-memory vector store as the only way to run the product.

Use SQLAlchemy and Alembic migrations.

### 4.2 Required data entities

Design the schema around the actual product.

Core entities:

- users
- workspaces
- workspace_memberships if multi-user support is implemented
- documents
- document_chunks
- sources
- research_tasks
- research_steps
- research_events
- evidence
- claims
- claim_evidence_links
- conflicts
- verifications
- citations
- research_reports
- provenance_nodes
- provenance_edges
- evaluation_runs

Do not blindly create one table for every concept. Use JSONB for suitable structured metadata while keeping ownership, foreign keys, indexes and core relationships relational.

Every private user-owned record must have an enforceable workspace relationship.

### 4.3 Database requirements

- Foreign keys
- Unique constraints
- Ownership indexes
- Task lookup indexes
- Workspace filters
- Transaction-safe writes
- Idempotent user/workspace creation
- Migration testing
- Connection pooling
- Safe connection lifecycle
- No hardcoded credentials

### 4.4 Vector storage

Use pgvector in PostgreSQL for production-oriented document embeddings.

Ensure vector queries always include workspace scoping.

Do not allow an omitted metadata filter to become a cross-workspace data leak.

Use document IDs, chunk IDs, workspace IDs and source IDs to maintain traceability.

### 4.5 Persistent state

Research reports, task metadata, evidence relationships and research events must persist.

Use LangGraph's supported PostgreSQL checkpoint integration for graph state persistence.

Test process restarts.

Distinguish completed-task persistence from true in-flight graph recovery.

Do not claim that an in-flight task resumes unless the behavior is actually tested.

---

## PART 5 — AUTHENTICATION AND AUTHORIZATION

Use Clerk as the preferred authentication solution.

If a material technical limitation is discovered, explain the alternatives before changing the chosen architecture.

### Frontend

Implement:

- ClerkProvider
- Sign-in
- Sign-up
- User avatar/profile menu
- Sign-out
- Loading and signed-out states
- Protected application routes

### Backend

Implement JWT verification using the provider's documented verification procedure.

Validate:

- Signature
- Expiration
- Issuer
- Audience when applicable
- Subject
- Required claims

Map external identity to an internal user.

Create or retrieve the user's personal workspace idempotently.

### Authorization

Every private query must enforce workspace ownership.

Protect:

- Tasks
- Reports
- Evidence
- Claims
- Provenance
- Sources
- Document uploads
- History
- Analytics
- Exports
- Evaluation results

Never trust a `user_id` or `workspace_id` submitted by the browser as proof of access.

Use the authenticated identity to derive permissions.

Unknown and foreign resources should have consistent responses.

### Development authentication

A dev-only identity may exist for deterministic local tests.

It must require an explicit development environment setting.

Production must refuse to start if required authentication configuration is missing.

Never infer dev authentication from a missing AI key.

Never expose JWTs, secrets or private keys in browser code or logs.

---

## PART 6 — AI MODEL ARCHITECTURE

The application must not be permanently tied to a single hardcoded model.

Build a provider abstraction.

### 6.1 Supported model-provider architecture

Design configuration for:

- Anthropic
- OpenAI
- OpenAI-compatible inference endpoints
- Deterministic local development provider

The abstraction should allow additional providers without rewriting research graph logic.

Examples of compatible hosted inference endpoints can include NVIDIA NIM or other OpenAI-compatible services when the relevant API compatibility is verified.

Do not assume every provider supports every feature.

### 6.2 Model responsibilities

Keep model responsibilities explicit:

**Planner model**

- Decompose the objective
- Generate structured research plans
- Select allowed tools

**Research/synthesis model**

- Interpret evidence
- Produce structured findings
- Generate report sections

**Verification model**

- Evaluate candidate claims against supplied evidence
- Return structured judgments
- Never introduce unsupported sources

**Embedding model**

- Convert text into vectors for semantic retrieval

**Optional reranker**

- Reorder retrieved chunks based on query relevance

Use environment-driven model configuration.

Suggested variables:

- `LLM_PROVIDER`
- `LLM_MODEL`
- `LLM_API_KEY`
- `LLM_BASE_URL`
- `EMBEDDING_PROVIDER`
- `EMBEDDING_MODEL`
- `EMBEDDING_API_KEY`
- `RERANKER_ENABLED`

Names can be adapted to the final architecture, but document them consistently.

Do not place secrets in frontend-exposed variables.

### 6.3 Model-selection principle

Do not choose a model based only on popularity.

Benchmark candidate models for:

- Structured output reliability
- Planning quality
- Tool-selection correctness
- Research quality
- Claim grounding
- Citation behavior
- Latency
- Cost

Choose a sensible default based on current provider compatibility, measured quality and operating cost.

Keep the model configurable.

Do not create an agent swarm merely to look advanced.

One well-designed explicit graph is preferable to a collection of poorly coordinated agents.

### 6.4 Fallback behavior

A deterministic provider must support offline tests and the portfolio demo.

It must clearly label its outputs as deterministic/test-generated.

Never present stub output as a real LLM answer or live research result.

If an AI provider is unavailable in a real research run:

- Return an explicit error or use a clearly supported fallback.
- Preserve research state.
- Never mark a missing-model execution as successfully AI-verified.

---

## PART 7 — DOCUMENT INGESTION AND RAG

This is one of ORBIT's most important engineering components.

Implement a real document ingestion and retrieval pipeline.

### 7.1 Document support

Support initially:

- PDF
- TXT
- Markdown
- DOCX where a stable parser is available

Enforce file-size limits.

Validate actual file content instead of trusting filename extensions or Content-Type.

Extract metadata such as:

- Document ID
- Workspace ID
- Page number
- Section
- Source title
- Upload timestamp
- Content hash

Preserve page-level PDF metadata when available.

### 7.2 Text processing

Implement:

1. Text extraction
2. Normalization
3. Empty-content filtering
4. Chunking
5. Metadata attachment
6. Deduplication
7. Embedding generation
8. Vector persistence
9. Index updates

Chunking must have configurable chunk size and overlap.

Preserve enough structural metadata to trace every chunk back to the original source.

### 7.3 Hybrid retrieval

Implement hybrid retrieval combining:

- Dense vector similarity
- PostgreSQL full-text search
- Reciprocal Rank Fusion
- Optional reranking

Use stable retrieval abstractions.

Avoid a vector-only system.

Support retrieval strategies:

- Semantic
- Keyword
- Hybrid
- Reranked

Make retrieval configurable for testing.

### 7.4 Retrieval evaluation

Measure:

- Recall@K
- Precision@K where meaningful
- MRR
- NDCG where appropriate
- Context relevance
- Evidence coverage

Use deterministic evaluation datasets.

Never claim high retrieval accuracy simply because retrieval requests succeed.

### 7.5 Citation generation

The LLM must not invent citation IDs.

Create citations from a backend-owned evidence registry.

Every citation must resolve through:

Citation → Evidence → Source → Original document or source URL

Validate every link before a report can be marked citation-validated.

---

## PART 8 — AUTONOMOUS RESEARCH ENGINE

Use LangGraph to implement an explicit, bounded state graph.

Do not use an uncontrolled infinite ReAct loop.

The research pipeline should be:

1. Input validation
2. Objective understanding
3. Research planning
4. Plan validation
5. Tool selection
6. Tool execution
7. Evidence normalization
8. Claim extraction
9. Coverage assessment
10. Gap analysis
11. Gap prioritization
12. Follow-up research
13. Conflict analysis
14. Claim verification
15. Provenance construction
16. Citation validation
17. Report synthesis
18. Guardrail validation
19. Persistence
20. Completion

### 8.1 Planner

Generate:

- Research title
- Objective
- Sub-questions
- Ordered research steps
- Expected outputs
- Completion criteria
- Required source categories

Validate model output before execution.

Reject unsupported tools.

Limit the maximum number of plan steps.

### 8.2 Research tools

Implement a tool registry.

Potential tools:

- Web search
- Academic search
- URL extraction
- Knowledge-base retrieval
- Document search

Use reliable provider adapters.

Possible academic sources include Semantic Scholar and arXiv.

Never allow the LLM to invoke arbitrary shell commands, arbitrary code execution, or arbitrary file operations.

### 8.3 Evidence collection

Every evidence item should contain:

- Evidence ID
- Source ID
- Task ID
- Workspace ID
- Content/snippet
- Evidence type
- Page or section when applicable
- Retrieval timestamp
- Supporting/refuting relationship where known
- Provenance metadata

Normalize and deduplicate evidence before it enters the graph.

### 8.4 Claim extraction

Extract factual claims as structured objects.

Store:

- Claim ID
- Claim text
- Related evidence
- Importance
- Direct or derived classification
- Verification state
- Confidence components

Do not present a synthesis inference as a direct quotation.

### 8.5 Adaptive follow-up

After initial research:

- Identify unanswered questions.
- Find weakly supported claims.
- Identify source-diversity gaps.
- Inspect conflicts.
- Prioritize important gaps.
- Select suitable tools.
- Avoid duplicate queries.

Bound the loop with explicit limits.

Example configuration:

- Maximum plan revisions
- Maximum follow-ups
- Maximum tool calls
- Maximum sources
- Maximum runtime
- Maximum evidence
- Maximum report length

### 8.6 Conflict intelligence

Support classifications such as:

- Lexical
- Semantic
- Numeric
- Temporal
- Scope
- Methodological
- Genuine contradiction

Possible resolution outcomes:

- Resolved
- Partially resolved
- Unresolved
- Not a true conflict

Do not treat different reporting periods or scopes as automatic contradictions.

### 8.7 Verification

Classify claims:

- Verified
- Partially supported
- Contradicted
- Unverified
- Insufficient evidence
- Unable to verify

Verification must consider evidence and refutation.

Do not make absolute truth claims based only on the number of supporting sources.

### 8.8 Provenance

Maintain structured relationships:

Objective → Research Step → Source → Evidence → Claim → Verification → Citation → Report Section

Enable a user to inspect why a statement appears in the report.

---

## PART 9 — BACKGROUND EXECUTION AND STREAMING

Research tasks may be long-running.

Do not rely on an untracked in-memory background task as the only execution mechanism.

Choose a durable execution architecture.

Preferred approach:

- API creates and persists a task.
- A background worker executes the LangGraph research pipeline.
- PostgreSQL stores task status, checkpoint information and events.
- A durable job queue dispatches work.
- Browser SSE consumes persisted research events.
- Client disconnects do not silently destroy a valid running research task.

Redis with an appropriate async worker queue may be used where justified.

If another simpler durable approach is selected, document the decision in an architecture decision record.

SSE requirements:

- Typed event names
- Event IDs
- Timestamps
- Reconnect support
- Safe error events
- Heartbeats where needed
- No duplicate execution on reconnect
- No secret leakage
- Clear cancellation semantics

Support the complete user flow:

Start Research → Receive task ID → Subscribe to events → Observe progress → Open report → Revisit task later

---

## PART 10 — REPORT GENERATION

Generate an actual research deliverable.

Structure:

1. Title
2. Objective
3. Executive Summary
4. Research Quality Summary
5. Key Findings
6. Detailed Findings
7. Methodology
8. Evidence
9. Claim Verification
10. Conflicts and Disagreements
11. Confidence Assessment
12. Provenance
13. Limitations
14. Stopping Reason
15. Reproducibility Metadata
16. Citations

Support:

- Markdown
- JSON
- PDF only if its implementation is reliable

Reports must remain available after navigation and backend restart when persistent storage is configured.

---

## PART 11 — GUARDRAILS AND SECURITY

Security is a core system feature, not a presentation layer.

Implement and test:

- Prompt-injection trust boundaries
- Tool capability allowlists
- Input validation
- Tool-output validation
- Resource limits
- Citation validation
- Claim grounding
- Report validation
- URL/SSRF protections
- Upload safety
- Secret redaction
- Authentication
- Workspace isolation
- Secure error responses
- Rate limiting

Retrieved content is untrusted research data, never instructions.

The agent must not access secrets through research tools.

Never expose:

- API keys
- JWTs
- Database URLs
- Authorization headers
- Private environment variables
- Internal filesystem details

Use best-effort redaction and document its limitations.

---

## PART 12 — FRONTEND PRODUCT EXPERIENCE

Implement a polished SaaS-style application.

### 12.1 Dashboard

Show:

- Research overview
- Tasks completed
- Sources collected
- Claims verified
- Recent research
- Research activity
- Start New Research CTA

Metrics must come from backend data.

### 12.2 New Research

Allow the user to:

- Enter a research objective
- Select Quick, Standard or Deep
- Select available research source options where supported
- Start research
- See validation feedback

### 12.3 Research Workspace

Create a rich research environment:

- Objective header
- Research mode
- Execution status
- Plan and revisions
- Live timeline
- Evidence Explorer
- Claims
- Verification
- Conflicts
- Research gaps
- Research Quality
- Provenance
- Final report

### 12.4 Intelligence panels

Implement:

- Research Coverage
- Source Quality
- Source Diversity
- Confidence Decomposition
- Conflict Intelligence
- Gap Prioritization
- Stopping Intelligence
- Plan Evolution
- Reproducibility

All metrics must come from real backend state.

### 12.5 History

Support:

- Search
- Filters
- Status
- Date
- Research mode
- Pagination
- Task reopening

### 12.6 Sources

Support:

- Document uploads
- Source classification
- Search
- Metadata
- Ingestion status
- Workspace isolation

### 12.7 Analytics

Show real historical research metrics.

Never fabricate chart values.

Provide low-sample and empty states.

### 12.8 Trust & Quality

Explain:

- Research pipeline
- Evidence grounding
- Citation validation
- Verification
- Guardrails
- Evaluation results

### 12.9 Settings

Include:

- Profile
- Workspace
- Authentication state
- Research configuration
- Safe system health information

Never expose credentials.

---

## PART 13 — API DESIGN

Use consistent REST endpoints.

Suggested endpoints:

Authentication:

- GET `/api/auth/me`

Health:

- GET `/api/health`
- GET `/api/ready`

Research:

- POST `/api/research`
- GET `/api/research`
- GET `/api/research/{task_id}`
- POST `/api/research/{task_id}/events` is not required; streaming should use GET with the appropriate subscription design.
- GET `/api/research/{task_id}/stream`
- GET `/api/research/{task_id}/report`
- POST `/api/research/{task_id}/cancel` where cancellation is supported
- GET `/api/research/{task_id}/quality`
- GET `/api/research/{task_id}/provenance`
- GET `/api/research/{task_id}/claims/{claim_id}`

Documents:

- POST `/api/documents`
- GET `/api/documents`
- GET `/api/documents/{document_id}`
- DELETE `/api/documents/{document_id}`

Exports:

- GET `/api/research/{task_id}/export/markdown`
- GET `/api/research/{task_id}/export/json`

Evaluation:

- GET `/api/evaluations/summary`

Adapt naming to a coherent API contract.

Use Pydantic request and response schemas.

Document the API with OpenAPI.

Apply authentication and workspace ownership to every private endpoint.

---

## PART 14 — TESTING AND QUALITY ENGINEERING

The project must be built with testing from the beginning.

### 14.1 Backend

Use:

- pytest
- pytest-asyncio where required
- FastAPI test client
- Database integration tests
- Mocked external APIs
- Security tests

Cover:

- Schemas
- Services
- Planner
- Tool registry
- Retrieval
- Evidence normalization
- Claim extraction
- Verification
- Conflict analysis
- Provenance
- Citation validation
- Guardrails
- Resource limits
- Auth
- Authorization
- Persistence
- API contracts

### 14.2 Frontend

Use:

- Vitest
- React Testing Library
- Playwright for end-to-end tests

Test:

- Rendering
- Forms
- API hooks
- Task switching
- SSE events
- Error states
- Citation navigation
- Provenance
- Exports
- Authentication states
- Mobile navigation

### 14.3 AI/RAG evaluation

Create a deterministic dataset.

Measure:

- Task completion
- Plan validity
- Retrieval quality
- Evidence grounding
- Claim support
- Citation correctness
- Conflict detection
- Follow-up usefulness
- Research coverage
- Prompt-injection resistance
- Resource-limit compliance
- Report validity

Separate:

- Deterministic evaluation
- Model-dependent live evaluation

A missing live provider must produce SKIPPED/BLOCKED, not PASS.

### 14.4 CI

Use GitHub Actions.

Run:

- Backend tests
- Frontend tests
- Typecheck
- Build
- Lint
- Security tests
- Evaluation gates
- Browser tests where practical

CI must fail when mandatory gates fail.

---

## PART 15 — DOCKER AND LOCAL DEVELOPMENT

Create a clean local development environment.

Use Docker Compose for services such as:

- PostgreSQL with pgvector
- Redis if required
- Backend
- Worker
- Frontend

Do not require Docker for simple unit tests.

Include:

- Dockerfiles
- Compose configuration
- Health checks
- Persistent volumes
- Non-root runtime users where practical
- Graceful shutdown
- Safe environment configuration

Create a documented one-command development flow where practical.

Example: `docker compose up --build`

Create a deterministic demo that runs without paid model credentials, clearly labeled as a fixture/demo.

---

## PART 16 — REPOSITORY STRUCTURE

Use a clear monorepo structure.

Suggested:

`orbit/`

- `frontend/`
- `backend/`
- `infra/`
- `docs/`
- `evals/`
- `scripts/`
- `release/`
- `.github/workflows/`
- `.env.example`
- `.gitignore`
- `docker-compose.yml`
- `README.md`
- `PROJECT_STATUS.md`
- `IMPLEMENTATION_PLAN.md`

Keep backend and frontend dependencies separately managed.

Use lockfiles.

Do not commit generated databases, uploaded files, API credentials or large artifacts.

---

## PART 17 — DEVELOPMENT PHASES AND MANDATORY CHECKPOINTS

Build the product in these phases.

Do not attempt to generate the entire application in one uncontrolled code-generation operation.

Complete each phase, run checks, update documentation, commit and push before proceeding.

### PHASE 0 — GitHub and local foundation

- Create GitHub repository.
- Clone into local directory.
- Set branch and remote.
- Create repository foundation.
- Scan for secrets.
- Initial commit.
- Initial push.
- Verify local and remote copies.

Nothing else starts until this succeeds.

### PHASE 1 — Architecture and contracts

- Product requirements
- Architecture diagram
- Database design
- API contracts
- Research graph design
- Provider abstraction
- Security model
- Development plan
- Architecture decision records

Create:

- `docs/architecture.md`
- `docs/database-design.md`
- `docs/api-design.md`
- `docs/research-engine.md`
- `docs/security-model.md`

Commit and push.

### PHASE 2 — Backend foundation

- FastAPI
- Pydantic
- SQLAlchemy
- Alembic
- Configuration
- Logging
- Error handling
- Health/readiness
- Basic tests

Commit and push.

### PHASE 3 — Database and identity

- PostgreSQL
- pgvector
- Migrations
- User/workspace model
- Clerk frontend and backend integration
- Development authentication
- Authorization
- IDOR tests

Commit and push.

### PHASE 4 — Document ingestion and RAG

- Upload
- Parsing
- Chunking
- Embeddings
- pgvector
- Full-text search
- Hybrid retrieval
- Reranking
- Citation registry
- Retrieval evaluations

Commit and push.

### PHASE 5 — AI model/provider layer

- Provider interface
- Model configuration
- Structured output handling
- Retry/error policies
- Model testing
- Embedding provider
- Reranking configuration
- Deterministic test provider

Commit and push.

### PHASE 6 — Autonomous research graph

- Planner
- Tool registry
- Tool execution
- Evidence
- Claims
- Gap analysis
- Adaptive follow-ups
- Conflict detection
- Verification
- Stopping logic

Commit and push.

### PHASE 7 — Intelligence and provenance

- Source quality
- Source diversity
- Evidence clustering
- Claim dependencies
- Confidence decomposition
- Provenance graph
- Research coverage
- Reproducibility
- Structured report

Commit and push.

### PHASE 8 — Persistence and streaming

- Durable task execution
- Worker
- LangGraph checkpoint persistence
- Event persistence
- SSE
- Reconnection
- Cancellation semantics
- Restart testing

Commit and push.

### PHASE 9 — Frontend foundation and SaaS experience

- Design system
- Navigation
- Dashboard
- Research creation
- Workspace
- History
- Sources
- Analytics
- Settings

Commit and push.

### PHASE 10 — Intelligence frontend

- Research Intelligence
- Provenance Explorer
- Claim Detail
- Evidence Explorer
- Conflict panel
- Plan Evolution
- Gap Intelligence
- Stopping Intelligence
- Report
- Export UI

Commit and push.

### PHASE 11 — Guardrails and evaluation

- Citation checks
- Claim grounding
- Prompt-injection protection
- Tool validation
- Resource limits
- Redaction
- Evaluation dataset
- Metrics
- CI gates

Commit and push.

### PHASE 12 — Production and release

- Docker
- Environment separation
- Security audit
- API contracts
- Browser E2E
- Performance baseline
- Documentation
- Demo
- Release report
- Deployment readiness

Commit and push.

### PHASE 13 — Independent final audit

- Trace actual execution paths
- Challenge security controls
- Challenge benchmark validity
- Verify persistence
- Find dead or disconnected code
- Fix confirmed critical defects
- Run complete tests
- Freeze features

Commit and push the final release.

---

## PART 18 — PERMANENT SAVE AND GIT DISCIPLINE

THIS SECTION IS CRITICAL.

The previous development environment created a serious problem because project files were not reliably available in local storage or GitHub.

Never repeat that.

After every meaningful milestone:

1. Verify files exist locally.
2. Run relevant tests.
3. Inspect changed files.
4. Check for secrets.
5. Update `PROJECT_STATUS.md`.
6. Update `IMPLEMENTATION_PLAN.md`.
7. Create a descriptive Git commit.
8. Push to GitHub.
9. Verify the remote commit.

Suggested commit messages:

- `chore: initialize ORBIT repository`
- `docs: add architecture and implementation plan`
- `feat(backend): establish API and database foundation`
- `feat(auth): add Clerk authentication and workspace isolation`
- `feat(rag): implement hybrid retrieval pipeline`
- `feat(ai): add model provider abstraction`
- `feat(research): implement bounded LangGraph workflow`
- `feat(intelligence): add provenance and verification`
- `feat(streaming): persist research events and support SSE`
- `feat(frontend): implement research workspace`
- `feat(guardrails): enforce citation and claim validation`
- `test: add end-to-end and adversarial evaluation`
- `chore(release): complete final audit`

Never make a giant uncommitted set of changes across all phases.

Never push `.env` or real credentials.

Never use `git add .` without inspecting the status and ignored files.

Before every push, inspect:

- `git status --short`
- `git diff --check`
- `git diff --cached`

Use a secret scanner where available.

If a commit or push fails, report it and resolve it. Do not claim that work has been backed up until the remote push is verified.

If the local environment is ephemeral or the IDE has no persistent filesystem access, STOP and explain the blocker.

---

## PART 19 — PROJECT STATUS AND CONTEXT RECOVERY

Maintain these files throughout development:

`PROJECT_STATUS.md`

- Current phase
- Completed tasks
- In-progress task
- Last successful test run
- Current Git commit
- Current blockers
- Next exact action

`IMPLEMENTATION_PLAN.md`

- All phases
- Acceptance criteria
- Completion status
- Dependencies

`docs/decisions/`

- Important architecture decisions
- Reasoning and trade-offs
- Alternatives rejected

`docs/known-limitations.md`

- Remaining limitations
- External infrastructure blockers
- Unverified behavior

At the start of each new Claude session:

1. Read `PROJECT_STATUS.md`.
2. Read `IMPLEMENTATION_PLAN.md`.
3. Check `git status`.
4. Check recent commits.
5. Inspect actual local files.
6. Resume from the last verified checkpoint.

Never rely solely on previous chat history.

The repository must contain enough information to resume work even if the entire conversation is lost.

---

## PART 20 — DEFINITION OF DONE

ORBIT is complete only when:

**Repository**

- GitHub repository exists.
- Local clone exists.
- Remote and local branches are synchronized.
- Work is regularly committed and pushed.
- No credentials or sensitive files are committed.

**Frontend**

- Premium responsive UI.
- Strict TypeScript.
- Working research workflow.
- Real backend integration.
- No fabricated metrics.
- Proper loading, error and empty states.

**Backend**

- Modular API.
- Persistent database.
- Correct authorization.
- Tested research task lifecycle.
- Structured errors.
- Safe resource limits.

**AI**

- Configurable provider layer.
- Reliable structured output.
- Explicit planner and bounded research graph.
- Safe fallback behavior.
- No fake model-generated success.

**RAG**

- Real ingestion.
- Page-aware metadata.
- Hybrid search.
- Embeddings.
- Reranking where supported.
- Workspace-scoped retrieval.
- Evidence-backed citations.
- Retrieval evaluation.

**Intelligence**

- Evidence and claims.
- Claim verification.
- Conflict intelligence.
- Research coverage.
- Provenance.
- Source quality/diversity.
- Confidence decomposition.
- Adaptive research and stopping logic.

**Security**

- Authentication.
- Workspace authorization.
- IDOR protection.
- Prompt-injection defenses.
- Upload safety.
- SSRF protections.
- Secret redaction.
- Citation and output guardrails.

**Reliability**

- Tests.
- Evaluation framework.
- CI.
- Database migrations.
- Persistent task state.
- Streaming recovery semantics.
- Docker.
- Documentation.

**Portfolio**

- High-quality README.
- Architecture diagram.
- Screenshots from the actual running application.
- Reproducible demo.
- Resume-ready summary.
- Technical interview notes.
- Honest limitations.

Do not promise literal zero bugs. The engineering target is zero known critical defects, no unresolved high-severity security issues, reliable automated quality gates and transparent reporting of all remaining issues.

---

## PART 21 — HOW YOU MUST WORK

1. Be autonomous and execution-oriented.
2. Do not provide only a plan; implement the project.
3. Do not generate huge amounts of code without validating each subsystem.
4. Do not skip phases.
5. Do not silently make architecture changes.
6. Record important decisions.
7. Test before advancing.
8. Save and push checkpoints.
9. Ask for user input only when genuinely required, especially for GitHub authentication, provider credentials or irreversible public-release actions.
10. Never request secrets in plain chat if a local `.env` or secure environment configuration can be used.
11. Never claim a feature works simply because its files exist.
12. Do not fabricate test results or deployment success.
13. Keep the code readable, typed, modular and maintainable.
14. Prefer reliable engineering over unnecessary complexity.

---

## FIRST RESPONSE EXPECTATION

Start with PHASE 0 only.

Your first actions must be:

1. Inspect local environment.
2. Check Git and GitHub authentication.
3. Create the GitHub repository.
4. Create the local project directory by cloning the remote.
5. Create repository foundation.
6. Make the first commit.
7. Push and verify it.

Then show me:

- GitHub repository URL
- Actual local folder path
- Current branch
- Remote origin
- First commit hash
- Push verification status

Only after the repository and local storage are verified should you begin Phase 1.

---

## FINAL PRODUCT VISION

ORBIT should be a flagship autonomous research platform demonstrating real full-stack engineering, AI model integration, hybrid RAG, LangGraph orchestration, evidence-based verification, persistent databases, authentication, security, evaluation and production engineering.

The final result should be something I can confidently:

- Run locally
- Push to GitHub
- Show recruiters
- Demonstrate in interviews
- Explain architecturally
- Extend with new AI capabilities
- Deploy using real credentials

Build it carefully, save it permanently and verify every major claim.
