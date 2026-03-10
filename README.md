# AssetCore HRMS v2.0

Enterprise Human Resource Management System — a full-stack platform for managing the employee lifecycle from pre-boarding to offboarding.

## Architecture

```
┌─────────────────────────────┐     ┌──────────────────────────────┐
│     React Frontend          │────▶│     FastAPI Backend           │
│     Vite + Tailwind CSS     │     │     Python 3.12 + async      │
│     Port 3000               │     │     Port 8000                │
└─────────────────────────────┘     └──────────┬───────────────────┘
                                               │
                                    ┌──────────┴───────────────────┐
                                    │     Event Bus                │
                                    │     30+ events, glob match   │
                                    └──────┬───────┬───────┬───────┘
                                           │       │       │
                                    ┌──────┴──┐ ┌──┴────┐ ┌┴──────────┐
                                    │ Audit   │ │Webhook│ │Notification│
                                    │ Service │ │Engine │ │ Service    │
                                    └─────────┘ └───────┘ └───────────┘
                                           │
                              ┌─────────────┴─────────────┐
                              │                           │
                         ┌────┴─────┐              ┌──────┴──┐
                         │PostgreSQL│              │  Redis   │
                         │  Port 5432│              │ Port 6379│
                         └──────────┘              └─────────┘
```

## Quick Start

### Option 1: Docker Compose (Recommended)

```bash
cd assetcore-backend
docker compose up
```

This starts PostgreSQL, Redis, and the API server. Seeds the database automatically.

For full stack with frontend + Celery worker:
```bash
docker compose --profile full up
```

### Option 2: Local Development

**Backend:**
```bash
cd assetcore-backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env  # edit DATABASE_URL, JWT_SECRET_KEY
python -m app.seed    # create tables + seed data
uvicorn app.main:app --reload --port 8000
```

**Frontend:**
```bash
cd assetcore-frontend
npm install
npm run dev   # starts at http://localhost:3000
```

### Login Credentials

| Role | Email | Password |
|------|-------|----------|
| Admin | admin@assetcore.io | Password123! |
| HR | hr@assetcore.io | Password123! |
| IT | it@assetcore.io | Password123! |
| Manager | manager@assetcore.io | Password123! |
| Employee | employee@assetcore.io | Password123! |

## Backend — 62 Python Files, 6,000+ Lines

### Stack
- **Framework:** FastAPI 0.115+ with async throughout
- **ORM:** SQLAlchemy 2.0 async with asyncpg
- **Database:** PostgreSQL 16
- **Cache/Queue:** Redis 7 + Celery
- **Auth:** JWT (HS256) + bcrypt

### API Endpoints (53)

| Domain | Endpoints | Notes |
|--------|-----------|-------|
| Auth | 4 | Login, refresh, me, user CRUD |
| Employees | 6 | CRUD + filters + pagination |
| Departments | 2 | List + create |
| Onboarding | 4 | Start, list, detail, toggle items |
| Offboarding | 4 | Start, list, detail, toggle items |
| Tasks | 5 | CRUD + status transitions |
| Devices | 6 | CRUD + assign + return |
| Training | 5 | Modules + enrollment + completion |
| Webhooks | 9 | CRUD + deliveries + test + events |
| Dashboard | 1 | Aggregate stats + activity |
| Notifications | 3 | List + mark read |
| Health | 2 | / and /health |

### Enterprise Patterns

**Event-Driven Architecture:**
Every mutation emits a named event (30+ event types). Three listeners auto-register at startup:
- `AuditService` → logs every event as an audit trail
- `WebhookDispatcher` → delivers HMAC-signed payloads to external URLs
- `NotificationService` → creates in-app notifications

**Webhook Engine:**
- HMAC-SHA256 signed delivery with per-endpoint secrets
- Glob pattern matching for event subscriptions
- Delivery tracking with retry logic and exponential backoff
- Test ping functionality

**RBAC:**
5-role hierarchy (Employee < Manager < IT < HR < Admin) with 30+ granular permissions enforced as FastAPI dependencies.

**Transaction Boundaries:**
All multi-step operations (onboarding start, offboarding start, device assign) are wrapped in a single database transaction.

**Cascading Completion:**
- Onboarding: toggle item → auto-complete phase → auto-complete onboarding → flip employee status to ACTIVE
- Offboarding: toggle item → auto-complete → flip employee status to OFFBOARDED

### Data Models (16)

User, RefreshToken, Department, Employee, OnboardingTemplate, OnboardingTemplatePhase, OnboardingTemplateItem, Onboarding, OnboardingPhase, OnboardingItem, Offboarding, OffboardingItem, Task, Device, DeviceAssignment, TrainingModule, TrainingCompletion, Notification, AuditLog, WebhookEndpoint, WebhookDelivery, Integration

### Background Tasks (Celery)

- Retry failed webhooks (every 5 minutes)
- Cleanup expired refresh tokens (daily)
- Archive audit logs >90 days (weekly)

## Frontend — 31 Files, 2,800+ Lines

### Stack
- **Framework:** React 18 + Vite
- **Styling:** Tailwind CSS 3.4
- **Routing:** React Router 6
- **Charts:** Chart.js + react-chartjs-2
- **Icons:** Lucide React

### Pages (13)

| Page | Features |
|------|----------|
| Login | Demo account quick-fill, password visibility toggle |
| Dashboard | 4 stat cards, doughnut + bar charts, activity feed |
| Employees | DataTable with filters, create/edit modals, delete confirm, quick onboard/offboard |
| Onboarding | Progress cards, phase checklists with toggle, auto-completion |
| Offboarding | 3-lane kanban (Access/Devices/HR), progress tracking |
| Tasks | Tab filters, create/edit/delete, status transitions, blocked reason |
| Devices | Status tabs, assign/return actions, create modal |
| Training | Module cards, create form |
| Webhooks | CRUD, event picker, delivery history, test ping, delete confirm |
| Users | CRUD with role management, delete protection for self |
| Notifications | Read/unread tabs, mark all read |
| Settings | General, Integrations, Security, Audit tabs |
| 404 | Go back / go home |

### Components
- `Layout` — Collapsible sidebar with RBAC-filtered nav, header with search + notifications
- `Modal` — Animated backdrop + scale-in content
- `DataTable` — Generic table with loading, empty state, row click
- `Badge` — Status-aware color mapping (40+ statuses)
- `ConfirmDialog` — Danger-styled confirmation with cancel/confirm
- `Tabs` — Segmented tab control with optional counts
- `StatCard` — Metric display with icon and color
- `ErrorBoundary` — React error boundary with reload
- `ToastProvider` — Stacked toast notifications with auto-dismiss

### Auth Flow
1. Login → store JWT in localStorage
2. Every API call attaches `Authorization: Bearer <token>`
3. On 401 → auto-refresh with refresh token
4. Refresh fails → redirect to /login
5. Route guards redirect unauthenticated users

## Seed Data

The seed script creates:
- 8 departments
- 15 employees across all statuses
- 5 user accounts with different roles
- Onboarding template with 4 phases and 22 items
- 10 devices (laptops, monitors, peripherals)
- 11 tasks across onboarding, offboarding, and ad-hoc
- 7 training modules
- 1 sample webhook endpoint
- 2 welcome notifications

## Project Structure

```
assetcore-backend/
├── app/
│   ├── main.py              # FastAPI app, middleware, exception handlers
│   ├── config.py             # Pydantic Settings from env vars
│   ├── database.py           # Async SQLAlchemy engine + session
│   ├── seed.py               # Demo data seeder
│   ├── worker.py             # Celery background tasks
│   ├── core/
│   │   ├── __init__.py       # Exception hierarchy (8 types)
│   │   ├── auth.py           # JWT + bcrypt + CurrentUser
│   │   ├── events.py         # EventBus + 30 event constants
│   │   ├── pagination.py     # Cursor-based pagination
│   │   ├── permissions.py    # RBAC roles + permissions
│   │   └── rate_limit.py     # Sliding window rate limiter
│   ├── models/               # 16 SQLAlchemy models
│   ├── schemas/              # Pydantic v2 request/response schemas
│   ├── services/             # Business logic + event emission
│   ├── routes/               # Thin FastAPI route handlers
│   └── integrations/         # Microsoft 365 Graph API
├── alembic/                  # Database migrations
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
└── .env.example

assetcore-frontend/
├── src/
│   ├── App.jsx               # Routes with auth guards
│   ├── main.jsx              # React entry point
│   ├── index.css             # Tailwind + custom styles
│   ├── components/
│   │   ├── Layout.jsx        # Sidebar + header
│   │   ├── UI.jsx            # Reusable components
│   │   └── ErrorBoundary.jsx # Error catch
│   ├── contexts/
│   │   ├── AuthContext.jsx    # JWT auth state
│   │   └── ToastContext.jsx   # Toast notifications
│   ├── hooks/
│   │   └── useApi.js         # Data fetching + mutation hooks
│   ├── lib/
│   │   ├── api.js            # HTTP client with auto-refresh
│   │   └── utils.js          # Formatters, role checks, status colors
│   └── pages/                # 13 page components
├── Dockerfile
├── nginx.conf
├── vite.config.js
├── tailwind.config.js
└── package.json
```
