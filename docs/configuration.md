# Configuration

Copy `.env.example` to `.env`. Compose overrides internal service addresses, so local container DNS remains correct even when host defaults differ.

| Variable | Default or example | Purpose |
|---|---|---|
| `DATABASE_URL` | local PostgreSQL DSN fallback | Application and checkpoint database; any `postgres://`, `postgresql://` or `postgresql+asyncpg://` URL, including `sslmode`/`channel_binding` parameters |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | `10` / `20` | Per-process SQLAlchemy pool; lower both on small hosted databases |
| `CELERY_BROKER_URL` | `redis://localhost:6379/0` | Celery broker |
| `CELERY_RESULT_BACKEND` | `redis://localhost:6379/1` | Short-lived task results |
| `CELERY_CONCURRENCY` | `4` in Compose command | Worker child count |
| `CHECKPOINT_POOL_SIZE` | `5` | Per-worker-process checkpoint pool cap |
| `DEFAULT_TENANT_ID` | `default` | Workspace for tenant-less scripts and seed data |
| `BOOTSTRAP_AUTH_ENABLED` | `true` | Accept the shared demo login (`DEMO_USERNAME`/`DEMO_PASSWORD`) |
| `DEMO_RESET_HOURS` | `6` | Age after which the next demo sign-in resets the shared demo |
| `SESSION_TTL_HOURS` | `12` | Bearer session lifetime |
| `LOGIN_FAILURES_PER_ACCOUNT` / `LOGIN_FAILURE_WINDOW_SECONDS` | `10` / `900` | Failed sign-ins that lock an account for the failing client (`429`), so others cannot lock the owner out; `LOGIN_FAILURES_PER_ACCOUNT_ALL_CLIENTS` (`100`) caps all clients together. The demo login is exempt. Counted per API process |
| `LOGIN_ATTEMPTS_PER_CLIENT` / `SIGNUPS_PER_CLIENT` | `30` per 5 min / `10` per hour | Sign-in and sign-up attempts per client address; looser `*_PER_NETWORK` budgets count the last forwarding hop, which a caller cannot forge |
| `API_REQUESTS_PER_MINUTE` / `API_WRITES_PER_MINUTE` | `600` / `120` | API-wide per-client limits (`API_NETWORK_REQUESTS_PER_MINUTE`, `3000`, per forwarding hop) |
| `MAX_REQUEST_BYTES` | `2000000` | Request-body cap (`413`) |
| `WORKSPACE_BILLS_PER_DAY` / `DEMO_WORKSPACE_MAX_BILLS` | `2000` / `1000` | Invoices a workspace may add per 24 hours; total held by the shared demo |
| `CORS_ALLOWED_ORIGINS` | Vite dev origins | Browser origins allowed to call the API directly (the bundled UI uses its `/api` proxy) |
| `OIDC_ISSUER/CLIENT_ID/CLIENT_SECRET/REDIRECT_URI` | empty | OpenID Connect single sign-on; enabled when issuer, client ID and redirect URI are set |
| `OIDC_PROVIDER_NAME` / `OIDC_SCOPES` | `SSO` / `openid email profile` | Button label and requested scopes |
| `FRONTEND_URL` | `http://127.0.0.1:3000` | App origin the SSO callback returns to |
| `DEMO_TENANT_ID/USERNAME/PASSWORD` | `demo/demo/demo` | Demo login: workspace admin of the demo workspace only, without workspace-wide settings changes |
| `GRAPH_BACKEND` | `neo4j` | `neo4j` or test/local `memory` |
| `NEO4J_URI/USER/PASSWORD/DATABASE` | environment-specific | Graph connection |
| `OPENAI_API_KEY` | empty | Optional; without it every model path uses its deterministic fallback |
| `LLM_OPENAI_MODEL` | `gpt-5.4-mini` | OpenAI model name |
| `LLM_TIMEOUT_SECONDS` / `LLM_MAX_RETRIES` | `20` / `2` | Per-call bound before falling back |
| `LLM_EXPLAIN_AUTO_DECISIONS` | `false` | Also ask the model to explain automatic decisions |
| `TOTAL_ABS_TOLERANCE` and other `*_TOLERANCE*` | see `.env.example` | Rupee rounding and weight tolerances for the exact checks |
| `LLM_DEBUG_PAYLOADS` | `false` | Logs prompts/responses; avoid with sensitive data |
| `AUTO_APPROVE_THRESHOLD` | `0.85` | Direct approval boundary |
| `DISPUTE_THRESHOLD` | `0.40` | Low-confidence dispute boundary |
| `VITE_SHOW_DEV_ACCOUNTS` | `true` in Compose, otherwise `false` | Frontend build flag showing the demo-login hint |

`.env.example` also lists the logging, circuit-breaker and graph-pool settings.

## Single sign-on

Set `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_REDIRECT_URI` (and `OIDC_CLIENT_SECRET` for a confidential client) to enable **Continue with SSO** on the sign-in screen; see `.env.example`. Register the redirect URI `<app origin>/api/auth/oidc/callback` with your provider and set `FRONTEND_URL` to the app origin. Sign-in uses the authorization code flow with PKCE; the ID token's signature, issuer, audience, expiry and nonce are verified and only a verified email that belongs to an active account signs in. People are invited on the **Team** page as usual and then use either method. A workspace admin can require SSO under **Settings → Sign-in**; members' passwords then stop working, while workspace admins keep password sign-in as a fallback. Multi-factor authentication is enforced by the identity provider.
