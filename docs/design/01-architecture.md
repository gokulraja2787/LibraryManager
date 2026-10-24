# 01 — Architecture

Status: **Approved (Goal 2a)**, package layout revised after 2c review (layer-first: `domains/`, `dto/`, `events/`, `repositories/`, `service/` + `impl/`)

## 1. Decisions carried in

| Topic | Decision |
|---|---|
| Backend | Python 3.13, FastAPI on uvicorn, Pydantic v2 |
| Persistence | PostgreSQL 16 (Docker), SQLAlchemy 2.0 (sync) + psycopg 3, Alembic |
| Frontend | React + TypeScript + Vite (client generated from OpenAPI) |
| Auth | JWT bearer tokens, argon2 hashing; roles `librarian` (also admin), `member`; 30-minute fixed session, no refresh, server-side revocation (`auth_session`) |
| Jobs | APScheduler, separate `scheduler` process |
| Email | Mocked: `Notifier` interface with a logging implementation (in-memory fake for tests) |
| API contract | **OpenAPI 3.1** (`openapi.yaml`), design-first, matches FastAPI output |
| Principles | SOLID; future features (fines, eBooks) not modelled yet, but the design must allow adding them without modifying existing services (Open/Closed) |

## 2. Tiers

```mermaid
flowchart TB
    subgraph T1[Presentation tier]
        UI[React SPA<br/>librarian console + member dashboard]
    end
    subgraph T2[Application tier - Python]
        API[api/<br/>FastAPI routers, auth dependencies, DTO mapping]
        SVC[service/<br/>service interfaces]
        SVCI[service/impl/<br/>use cases, transactions, authorisation checks]
        EVT[events/<br/>domain events, event bus, handlers]
        REPO[repositories/<br/>repository + UnitOfWork interfaces]
        REPOI[repositories/impl/<br/>SQLAlchemy repositories and queries]
        DOM[domains/<br/>entities, value objects, policies, errors - pure Python]
        DTO[dto/<br/>commands, views, API models]
        JOBS[entrypoints/scheduler<br/>APScheduler triggers]
    end
    subgraph T3[Data tier]
        DB[(PostgreSQL 16)]
    end

    UI -- HTTPS / JSON, OpenAPI 3.1 --> API
    API --> SVC
    JOBS --> SVC
    SVCI -. implements .-> SVC
    SVCI --> REPO
    SVCI --> EVT
    SVCI --> DOM
    REPOI -. implements .-> REPO
    REPOI --> DB
```
`dto/` is used by every layer above `domains/` and is left out of the arrows for readability.

### Layers and dependency rule
The code is organised **layer first**: each top-level package is one layer, and the business modules (`inventory`, `member`, `auth`, `system`) are files or sub-packages inside each layer. Interfaces and implementations are separated: `service/` holds interfaces, `service/impl/` holds implementations, and the same pattern applies to `repositories/` and `events/`.

| Package | Owns | May import | Must not import |
|---|---|---|---|
| `domains/` | Entities, value objects, enums, `LoanPolicy`, domain errors, authorisation rules | stdlib only | Any other package; FastAPI, SQLAlchemy, Pydantic |
| `dto/` | `dto/app/`: frozen dataclass commands and views; `dto/api/`: Pydantic request/response models; shared `Actor`, `Page` | `domains/` (enums, value objects); Pydantic in `dto/api/` only | `service/`, `repositories/`, `api/` |
| `events/` | `DomainEvent` types, `EventBus` interface; `events/impl/` bus; `events/handlers/` | `domains/`, `dto/`, `service/` (interfaces, for handlers) | Any `impl/` outside `events/` |
| `repositories/` | Repository, query and `UnitOfWork` interfaces (`typing.Protocol`) | `domains/`, `dto/`, `events/` | Any `impl/` |
| `repositories/impl/` | SQLAlchemy ORM mapping, repositories, read queries, UoW | `repositories/`, `domains/`, `dto/`, `events/`, SQLAlchemy | `service/`, `api/` |
| `service/` | Service interfaces: use cases (`CatalogueService`, ...) and technical services (`Clock`, `Notifier`, `PasswordHasher`, `TokenCodec`, ...) | `domains/`, `dto/` | Any `impl/`, `repositories/` |
| `service/impl/` | Use-case implementations (one transaction each, role/ownership checks) and technical implementations (`SystemClock`, `LoggingNotifier`, `Argon2Hasher`, `JwtCodec`) | `service/`, `repositories/`, `events/`, `domains/`, `dto/` | `repositories/impl/`, `api/`, SQLAlchemy |
| `api/` | Routers, auth dependencies, DTO ↔ command/view mapping, error → HTTP mapping | `service/` (interfaces), `dto/`, `domains/` (errors) | Any `impl/`, `repositories/` |
| `entrypoints/` | Settings, composition root, FastAPI app, scheduler | Everything | — |

Only `entrypoints/` knows the `impl/` classes. The rules are checked in CI with **import-linter** (layer contract + "no imports from `impl` outside `entrypoints`" + module independence).



### SOLID mapping
- **S** — one service per use-case group (e.g. `CirculationService` issues/returns/renews; it does not send email or build reports).
- **O** — new behaviour plugs in via new service implementations and event handlers. Example: overdue fines later = a new `FineService` subscribing to `LoanReturned`, no change to `CirculationService`.
- **L** — every repository interface has a SQL implementation and a test fake that both pass the same contract tests.
- **I** — small interfaces (`BookRepository`, `LoanRepository`, ...) instead of one generic repository; `Notifier` only knows `send(message)`.
- **D** — `api/` and `service/impl/` depend on interfaces in `service/` and `repositories/`; implementations are injected in `entrypoints/`.

### Domain events (in-process)
Events live in `events/`. Service implementations record events (`LoanIssued`, `LoanReturned`, `LoanRenewed`, `ReservationReady`, `ReservationExpired`, `ContactChangeDecided`) on the unit of work; they are dispatched to handlers in `events/handlers/` **after commit**. v1 handlers: notify the member when a reservation becomes ready. This is the extension point for fines/eBooks.

## 3. Modules (bounded contexts)

The modules are **files or sub-packages inside each layer** (for example `domains/inventory.py`, `service/inventory.py`, `service/impl/inventory.py`), not top-level packages.

| Module | Purpose | Owns entities | May depend on |
|---|---|---|---|
| `inventory` | Catalogue maintenance; copies; copy tracking | `Book`, `BookCopy` | `common` |
| `member` | Enrol members, update contact (four-eyes for member requests); circulation: issue, return, renew; reservations; dashboard | `Member`, `ContactChangeRequest`, `Loan`, `LoanVersion`, `Reservation` | `common`, `inventory` (copy repository only) |
| `auth` | Login, logout, sessions, role checks, current-user resolution | `UserAccount`, `AuthSession` | `common` |
| `system` | Scheduled jobs: daily dues report, overdue reminders, reservation expiry, session purge; notification log | `NotificationLog`, `JobRun` | `common`, `member` and `auth` (read queries only) |
| `common` | Shared within each layer: base errors, `Role`, `Actor`, `Page`, `Clock`, `UnitOfWork` base | — | — |

Circulation lives in `member` as you specified (*borrow/return books*). `inventory` never imports `member`, so there are no cycles. These module rules are also checked by import-linter.

### Package layout (target, `src` layout)

```
src/library_manager/
  domains/                  pure business model (no frameworks)
    common.py               DomainError hierarchy, Role, value objects (Isbn, Email, Barcode, Phone)
    authz.py                require_librarian, require_self_or_librarian
    policy.py               LoanPolicy
    inventory.py            Book, BookCopy, CopyStatus
    member.py               Member, ContactChangeRequest, Loan, LoanVersion, Reservation
    auth.py                 UserAccount, AuthSession
    system.py               NotificationLogEntry, JobRun
  dto/
    common.py               Actor, PageRequest, Page[T]
    app/                    frozen dataclasses: commands in, views out
      inventory.py  member.py  auth.py  system.py
    api/                    Pydantic models matching openapi.yaml
      common.py (Problem, Page)  inventory.py  member.py  auth.py  system.py
  events/
    base.py                 DomainEvent, EventBus (interface)
    inventory.py  member.py event types (LoanIssued, ReservationReady, ...)
    impl/bus.py             InProcessEventBus
    handlers/notifications.py   NotifyReservationReady, NotifyContactChangeDecision
  repositories/             interfaces only
    uow.py                  UnitOfWork, InventoryUoW, MembersUoW, CirculationUoW, AuthUoW, SystemUoW
    inventory.py  member.py  auth.py  system.py      repository interfaces
    queries.py              read-side query interfaces
    impl/                   SQLAlchemy implementations
      orm.py  uow.py  inventory.py  member.py  auth.py  system.py  queries.py
  service/                  interfaces only
    common.py               Clock, IdGenerator
    security.py             PasswordHasher, TokenCodec
    notification.py         Notifier, EmailComposer, NotificationService
    inventory.py            CatalogueService
    member.py               MemberService, ContactChangeService, CirculationService, ReservationService, DashboardService
    auth.py                 AuthService
    system.py               Job, JobRunner, query services
    impl/                   implementations
      clock.py  ids.py  security.py  notifier.py  composer.py
      inventory.py  member/{members,contact_changes,circulation,reservations,dashboard}.py
      auth.py  notification.py  jobs.py  system.py
  api/
    deps.py                 current_actor, librarian
    errors.py               DomainError → Problem (RFC 9457)
    routers/inventory.py  member.py  auth.py  system.py
  entrypoints/
    settings.py             pydantic-settings
    container.py            composition root (the only place that imports impl/)
    app.py                  FastAPI app
    scheduler.py            APScheduler
migrations/                 Alembic
tests/                      unit/, contract/, integration/, fakes/
frontend/                   React app
openapi.yaml                API contract (source of truth)
```

Test fakes (in-memory repositories, `FixedClock`, `InMemoryNotifier`) live in `tests/fakes/`, not in `impl/`, so they can never be wired into production.

The current scaffolding (`main.py`, the in-memory `inventory/` package) will be replaced; its add/remove-copies logic moves into `service/impl/inventory.py` and `domains/inventory.py`.

## 4. Key flows

### Issue a book (librarian)
```mermaid
sequenceDiagram
    actor L as Librarian
    participant API
    participant C as CirculationService
    participant U as UnitOfWork
    L->>API: POST /loans {member_id, copy_barcode}
    API->>C: issue(member_id, barcode, actor)
    C->>U: begin
    C->>U: lock member row, lock copy row (SELECT ... FOR UPDATE)
    C->>C: check member active, active loans < 5, no overdue loans
    C->>C: copy AVAILABLE, or ON_HOLD_SHELF reserved for this member
    C->>U: insert Loan + LoanVersion v1 (due = today + 31 days)
    C->>U: copy -> ON_LOAN; reservation -> FULFILLED (if any)
    C->>U: commit, then dispatch LoanIssued
    API-->>L: 201 LoanDTO
```

### Return a book
Loan closed → if a `WAITING` reservation exists for the book, the copy goes `ON_HOLD_SHELF`, the oldest reservation becomes `READY` (pickup deadline set), and the member is notified. Otherwise the copy becomes `AVAILABLE` (first come, first served).

### Renew a loan
Allowed when the loan is active, not overdue, renewals < max, and **no `WAITING` reservation** exists for that book (reservation first). It appends a new `LoanVersion` (n+1) with a new due date; earlier versions are never modified.

### Daily jobs (scheduler)

| Job | Default schedule | Action | Idempotency |
|---|---|---|---|
| `overdue_reminders` | daily 07:00 | Email each borrower with overdue loans | `notification_log.dedupe_key` unique |
| `daily_dues_report` | daily 07:30 | Email all librarians: pending dues (overdue and due today) | `job_run (job_name, run_date)` unique + dedupe key |
| `expire_reservations` | hourly | `READY` past pickup deadline → `EXPIRED`; copy goes to next reservation or `AVAILABLE` | Conditional update on status |
| `purge_sessions` | daily 03:00 | Delete `auth_session` rows expired more than 1 day ago | Plain delete, safe to repeat |

Jobs call the same services as the API, so the API and the scheduler share one set of business rules.

## 5. Runtime (local, Docker Compose)

| Service | Image / command | Port |
|---|---|---|
| `db` | `postgres:16` with a named volume | 5432 |
| `api` | `uvicorn library_manager.entrypoints.app:app` | 8000 |
| `scheduler` | `python -m library_manager.entrypoints.scheduler` | — |
| `frontend` | Vite dev server | 5173 |

Email is mocked: `LoggingNotifier` writes to the log and the `notification_log` table. Tests use `InMemoryNotifier`. Failed sends are logged at ERROR, stored as `FAILED`, and shown to librarians as an alert; they are resent manually, never automatically (R14).

## 6. Cross-cutting

- **Authorisation**: route-level role dependency (`librarian` in `api/deps.py`), plus ownership checks in service implementations using `domains/authz.py` (a member can only see their own loans/dashboard).
- **Errors**: domain errors from `domains/common.py` (`NotFound`, `Conflict`, `RuleViolation`, `Forbidden`, `Unauthenticated`) are mapped to HTTP 404/409/403/401 by `api/errors.py` using RFC 9457 problem details; request-shape errors are 422.
- **Time**: all timestamps stored as UTC `timestamptz`; due dates are `date` in the library timezone (config). Services take time from `Clock`, so tests can fix the date.
- **Concurrency**: row locks in issue/return/renew; partial unique indexes as a final guard (see 02-entities).
- **Configuration** (`pydantic-settings`, `.env`): `LOAN_PERIOD_DAYS=31`, `MAX_ACTIVE_LOANS=5`, `MAX_RENEWALS=2`, `HOLD_PICKUP_DAYS=3`, `LIBRARY_TIMEZONE`, job schedules, `JWT_SECRET`, `DATABASE_URL`.
