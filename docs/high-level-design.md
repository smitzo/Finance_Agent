# High-Level Design

## Container architecture

```mermaid
flowchart LR
    USER[Finance operator] -->|HTTPS in production| WEB[React UI<br/>Nginx]
    CLIENT[ERP or TMS client] -->|JSON API| API[FastAPI]
    WEB -->|/api proxy| API

    API -->|transactional reads and writes| PG[(PostgreSQL)]
    API -->|enqueue bill or review| REDIS[(Redis)]
    API -->|full tenant graph rebuild| NEO[(Neo4j)]

    REDIS --> WORKER[Celery workers]
    WORKER -->|business results| PG
    WORKER -->|LangGraph checkpoints| PG
    WORKER -->|audit context in ingestion order| PG
    WORKER -->|supplemental anomalies and incremental bill nodes| NEO
    WORKER -. bounded ambiguity .-> LLM[OpenAI]

    MIGRATE[One-shot migrate job] -->|Alembic schema| PG
    MIGRATE -->|checkpoint setup| PG
    MIGRATE -->|seed reference data| PG
```

## Responsibilities

| Component | Owns | Does not own |
|---|---|---|
| React + Nginx | Operator interaction and `/api` proxy | Financial decisions or authorization policy |
| FastAPI | Accounts and sessions, role checks, tenant binding, validation, record management, query and metrics APIs, enqueueing | Long-running agent execution |
| Celery | New agent runs and review resumes | Durable business truth |
| Redis | Task delivery and short-lived results | Final workflow state |
| PostgreSQL | Transactional records, the context every audit decides on, evidence, audit entries, workflow status, sessions, checkpoints | Relationship-optimized traversal |
| Neo4j | Tenant-scoped relationship projection and supplemental anomaly queries | Authoritative bill status or audit context |
| LangGraph | Ordered agent state machine and interrupts | Schema migrations or queue delivery |
| OpenAI | Genuinely fuzzy carrier matching, bounded contract choice, explanation wording | Arithmetic, date boundaries, duplicates, policy thresholds, human decisions |
| Alembic | Application-schema history | LangGraph-owned checkpoint schema |

## Deployment topology

Docker Compose provides a complete local topology. In production, the same boundaries should be deployed as independently managed services:

- stateless API replicas behind a TLS load balancer;
- independently autoscaled Celery worker pools;
- managed PostgreSQL with backups and high availability;
- managed Redis with authentication and eviction policy review;
- persistent Neo4j cluster or managed graph service;
- a release job for Alembic and checkpoint initialization;
- centralized logs, metrics, traces, alerts, and secret management.

## Trust boundaries

```mermaid
flowchart TB
    INTERNET[Untrusted client] --> EDGE[Identity, TLS, rate limit<br/>future production edge]
    EDGE --> API[Trusted application boundary]
    API --> TENANT[Tenant authorization]
    TENANT --> DATA[(Tenant-scoped data stores)]
    API --> QUEUE[Internal queue]
    QUEUE --> WORKER[Privileged worker]
    WORKER --> LLM[External model provider]

    classDef current fill:#dff7e8,stroke:#147a4b,color:#102e27
    classDef future fill:#fff3cd,stroke:#9a6b00,color:#3d2c00
    class API,TENANT,DATA,QUEUE,WORKER current
    class EDGE future
```

The application authenticates workspace users with tenant-bound bearer sessions, supports OpenID Connect single sign-on, enforces viewer, user, manager and admin roles, and limits CORS to configured origins. The API applies per-client and per-network rate limits, a request-size cap and daily invoice quotas; TLS and an identity provider that enforces MFA remain deployment responsibilities. The only built-in identity is the public demo login, confined to the shared demo workspace.

## Availability and consistency choices

- PostgreSQL commits a bill before it is enqueued, preventing workers from reading an uncommitted record.
- Queue submission is currently not protected by a transactional outbox. A crash after commit but before enqueue can leave a pending record; an outbox is a priority improvement.
- Celery uses late acknowledgement, worker-loss rejection, and prefetch `1`. Workers claim bills atomically, so redelivery is harmless; transient errors return the bill to `pending` and retry with backoff, and other errors mark it `failed`.
- Audit outcomes depend only on ingestion order, never on which worker finishes first.
- Agent checkpoints allow review state to outlive an API or worker process.
- Neo4j is rebuilt by API/admin flows and updated incrementally by workers to avoid destructive rebuild races.
