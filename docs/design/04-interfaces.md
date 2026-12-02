# 04 — Interfaces

Status: **Revised after 2c review (package layout)** — awaiting approval

Builds on [01-architecture](01-architecture.md), [02-entities](02-entities.md) and [03-dtos](03-dtos.md).

Signatures below are the contract; bodies are not part of the design. All interfaces are `typing.Protocol` (structural typing), so test fakes need no inheritance. Application DTOs (`...Command`, `...View`) are frozen dataclasses with the same fields as the API DTOs in 03-dtos unless stated.

## 1. Where things live

Layer-first layout (full tree in 01-architecture §3). Interfaces and implementations are always in separate packages:

| Concern | Interface | Implementation |
|---|---|---|
| Business model, rules, errors | `domains/` (concrete; pure Python, nothing to swap) | — |
| Commands, views, API models | `dto/` (data only) | — |
| Events and bus | `events/base.py`, `events/<module>.py` | `events/impl/bus.py`; handlers in `events/handlers/` |
| Repositories, UoW, read queries | `repositories/` | `repositories/impl/` (SQLAlchemy) |
| Use-case services | `service/<module>.py` | `service/impl/<module>.py` |
| Technical services (clock, ids, hashing, tokens, email) | `service/common.py`, `service/security.py`, `service/notification.py` | `service/impl/clock.py`, `ids.py`, `security.py`, `notifier.py`, `composer.py` |
| Wiring | — | `entrypoints/container.py` (only place that imports `impl/`) |
| Test fakes | — | `tests/fakes/` |

```mermaid
flowchart LR
    subgraph ENTRY[api/ and entrypoints/scheduler]
        R[Routers]
        J[Scheduler]
    end
    subgraph SVC[service/ - interfaces]
        S[Use-case services]
        Q[Query services]
        T[Clock, IdGenerator, Notifier,<br/>PasswordHasher, TokenCodec]
    end
    SVCI[service/impl/]
    subgraph REPO[repositories/ - interfaces]
        UOW[UnitOfWork + repositories]
        QP[Read-side queries]
    end
    REPOI[repositories/impl/]
    subgraph EVT[events/]
        EB[DomainEvent, EventBus]
        H[handlers/]
    end
    DOM[domains/<br/>entities, LoanPolicy, errors]
    R --> S & Q
    J --> S
    SVCI -. implements .-> S & Q & T
    SVCI --> UOW & QP & EB & DOM
    REPOI -. implements .-> UOW & QP
    H --> S
```

Write side (commands) goes through service implementations → domain → repositories. Read side (lists, dashboards, reports) goes through **query interfaces** that return view DTOs directly from SQL. This keeps aggregates small and makes read screens fast (light CQRS, same database).

## 2. Shared types

### `domains/common.py`
```python
class Role(StrEnum):
    LIBRARIAN = "librarian"
    MEMBER = "member"
```

### `dto/common.py`
```python
@dataclass(frozen=True)
class Actor:
    user_id: UUID
    role: Role
    member_id: UUID | None          # set only for members
    session_id: UUID

@dataclass(frozen=True)
class PageRequest:
    limit: int = 20                 # 1..100
    offset: int = 0

@dataclass(frozen=True)
class Page(Generic[T]):
    items: Sequence[T]
    total: int
    limit: int
    offset: int
```

### `service/common.py`
```python
class Clock(Protocol):
    def now(self) -> datetime: ...          # timezone-aware UTC
    def today(self) -> date: ...            # date in LIBRARY_TIMEZONE

class IdGenerator(Protocol):
    def new_id(self) -> UUID: ...
```

### Errors (`domains/common.py`)
Plain exceptions carrying an error code from 03-dtos §11. The API layer is the only place that maps them to HTTP.

```python
class DomainError(Exception):
    code: str                        # e.g. "LOAN_LIMIT_REACHED"
    detail: str

class NotFound(DomainError): ...           # → 404
class Forbidden(DomainError): ...          # → 403
class Conflict(DomainError): ...           # → 409 (uniqueness, version)
class RuleViolation(DomainError): ...      # → 409 (business rule)
class Unauthenticated(DomainError): ...    # → 401
```

### Authorisation rules (`domains/authz.py`)
Pure functions on the `Actor` DTO, called by service implementations.
```python
def require_librarian(actor: Actor) -> None: ...                       # raises Forbidden
def require_self_or_librarian(actor: Actor, member_id: UUID) -> None: ...   # raises NotFound (not Forbidden) — hides ids
```
`domains/` must not import `dto/`, so `Actor` is declared as a small `Protocol` in `domains/authz.py` (`user_id`, `role`, `member_id`); `dto.common.Actor` satisfies it.

## 3. Events (`events/`)

### `events/base.py` — interfaces
```python
@dataclass(frozen=True)
class DomainEvent:
    occurred_at: datetime

Handler = Callable[[DomainEvent], None]

class EventBus(Protocol):
    def subscribe(self, event_type: type[DomainEvent], handler: Handler) -> None: ...
    def publish(self, events: Sequence[DomainEvent]) -> None: ...
```

### `events/member.py` — v1 event types
```python
class LoanIssued(DomainEvent):           loan_id: UUID; member_id: UUID; book_id: UUID
class LoanReturned(DomainEvent):         loan_id: UUID; member_id: UUID; returned_late: bool
class LoanRenewed(DomainEvent):          loan_id: UUID; version_no: int; due_date: date
class ReservationReady(DomainEvent):     reservation_id: UUID; member_id: UUID; pickup_deadline: datetime
class ReservationExpired(DomainEvent):   reservation_id: UUID
class ContactChangeDecided(DomainEvent): request_id: UUID; member_id: UUID; approved: bool
```
(`events/inventory.py` is reserved; inventory publishes no events in v1.)

### `events/impl/bus.py`
`InProcessEventBus`: a dict of event type → handlers, called synchronously.

### `events/handlers/notifications.py`
| Event | Handler | Action |
|---|---|---|
| `ReservationReady` | `NotifyReservationReady` | Email member (`reservation-ready:{id}`) |
| `ContactChangeDecided` | `NotifyContactChangeDecision` | Email member (`contact-change:{id}`) |
| `NotificationFailed` | `AlertLibrariansOnFailure` | Logs ERROR; records the alert shown on the librarian dashboard (R14) |

Handlers depend only on interfaces (`service.notification.NotificationService`, `EmailComposer`, query interfaces). They are subscribed in `entrypoints/container.py`.

Handlers run **after commit** (the UoW hands its collected events to the bus). A failing handler is logged and does not undo the committed use case. New features (fines) add handlers; existing services do not change (Open/Closed).

## 4. Repositories (`repositories/`) — interfaces

### Unit of Work (`repositories/uow.py`)
```python
class UnitOfWork(Protocol):
    def __enter__(self) -> Self: ...
    def __exit__(self, *exc) -> None: ...      # rolls back if commit() not called
    def commit(self) -> None: ...              # commit, then publish collected events
    def rollback(self) -> None: ...
    def record(self, event: DomainEvent) -> None: ...
```

Each service implementation depends on a **narrow UoW interface** listing only the repositories it uses (Interface Segregation). `repositories/impl/uow.py` (`SqlAlchemyUnitOfWork`) implements all of them.

```python
class InventoryUoW(UnitOfWork, Protocol):
    books: BookRepository
    copies: CopyRepository
    reservations: ReservationRepository   # R8: remove_book checks for open reservations

class MembersUoW(UnitOfWork, Protocol):
    members: MemberRepository
    accounts: UserAccountRepository
    sessions: SessionRepository
    contact_changes: ContactChangeRepository

class CirculationUoW(UnitOfWork, Protocol):
    members: MemberRepository
    copies: CopyRepository
    loans: LoanRepository
    reservations: ReservationRepository

class AuthUoW(UnitOfWork, Protocol):
    accounts: UserAccountRepository
    sessions: SessionRepository

class SystemUoW(UnitOfWork, Protocol):
    notifications: NotificationLogRepository
    job_runs: JobRunRepository
```

### Repository conventions
- `get(id)` raises `NotFound`; `find_...` returns `None`.
- `get_for_update(id)` takes a row lock (`SELECT ... FOR UPDATE`); used by issue/return/renew/approve.
- `add(entity)` stages an insert; changes to loaded entities are saved on commit.
- `update` with optimistic locking: if the row's `version` changed since it was read, commit raises `Conflict("VERSION_CONFLICT")`.
- Repositories return **domain entities** (`domains/`), never ORM objects. ORM mapping is private to `repositories/impl/orm.py`.

| File | Interfaces |
|---|---|
| `repositories/inventory.py` | `BookRepository`, `CopyRepository` |
| `repositories/member.py` | `MemberRepository`, `ContactChangeRepository`, `LoanRepository`, `ReservationRepository` |
| `repositories/auth.py` | `UserAccountRepository`, `SessionRepository` |
| `repositories/system.py` | `NotificationLogRepository`, `JobRunRepository` |
| `repositories/queries.py` | Read-side queries (§9) |

```python
class BookRepository(Protocol):
    def get(self, book_id: UUID) -> Book: ...
    def find_by_isbn(self, isbn: Isbn) -> Book | None: ...
    def add(self, book: Book) -> None: ...
    def delete(self, book: Book) -> None: ...                 # only when never lent (R8)
    def has_loan_history(self, book_id: UUID) -> bool: ...

class CopyRepository(Protocol):
    def get(self, copy_id: UUID) -> BookCopy: ...
    def get_by_barcode_for_update(self, barcode: Barcode) -> BookCopy: ...
    def find_by_barcode(self, barcode: Barcode) -> BookCopy | None: ...
    def list_for_book(self, book_id: UUID) -> Sequence[BookCopy]: ...
    def count_available(self, book_id: UUID) -> int: ...
    def add(self, copy: BookCopy) -> None: ...
    def delete(self, copy: BookCopy) -> None: ...            # hard delete with its book (R8)
    def next_barcode(self) -> Barcode: ...

class MemberRepository(Protocol):
    def get(self, member_id: UUID) -> Member: ...
    def get_for_update(self, member_id: UUID) -> Member: ...
    def get_by_user_id(self, user_id: UUID) -> Member: ...
    def add(self, member: Member) -> None: ...
    def next_membership_no(self) -> str: ...

class UserAccountRepository(Protocol):
    def get(self, user_id: UUID) -> UserAccount: ...
    def find_by_email(self, email: Email) -> UserAccount | None: ...
    def email_taken(self, email: Email, exclude_user_id: UUID | None = None) -> bool: ...
    def list_active_librarians(self) -> Sequence[UserAccount]: ...
    def add(self, account: UserAccount) -> None: ...

class SessionRepository(Protocol):
    def add(self, session: AuthSession) -> None: ...
    def find(self, session_id: UUID) -> AuthSession | None: ...
    def revoke(self, session_id: UUID, at: datetime) -> None: ...
    def revoke_all_for_user(self, user_id: UUID, at: datetime) -> int: ...
    def purge_expired(self, before: datetime) -> int: ...

class ContactChangeRepository(Protocol):
    def get(self, request_id: UUID) -> ContactChangeRequest: ...
    def get_for_update(self, request_id: UUID) -> ContactChangeRequest: ...
    def find_pending_for_member(self, member_id: UUID) -> ContactChangeRequest | None: ...
    def add(self, request: ContactChangeRequest) -> None: ...

class LoanRepository(Protocol):
    def get(self, loan_id: UUID) -> Loan: ...                    # includes versions
    def get_for_update(self, loan_id: UUID) -> Loan: ...
    def find_active_by_copy(self, copy_id: UUID) -> Loan | None: ...
    def count_active(self, member_id: UUID) -> int: ...
    def has_overdue(self, member_id: UUID, today: date) -> bool: ...
    def has_active_loan_of_book(self, member_id: UUID, book_id: UUID) -> bool: ...
    def list_overdue(self, today: date) -> Sequence[Loan]: ...   # used by reminder job
    def add(self, loan: Loan) -> None: ...                       # versions inserted with it; never updated

class ReservationRepository(Protocol):
    def get_for_update(self, reservation_id: UUID) -> Reservation: ...
    def find_open(self, member_id: UUID, book_id: UUID) -> Reservation | None: ...
    def find_ready_for(self, member_id: UUID, copy_id: UUID) -> Reservation | None: ...
    def next_waiting_for_update(self, book_id: UUID) -> Reservation | None: ...   # oldest WAITING, SKIP LOCKED
    def has_waiting(self, book_id: UUID) -> bool: ...
    def has_open_for_book(self, book_id: UUID) -> bool: ...  # WAITING or READY; R8
    def list_ready_expired(self, now: datetime) -> Sequence[Reservation]: ...
    def add(self, reservation: Reservation) -> None: ...

class NotificationLogRepository(Protocol):
    def try_claim(self, entry: NotificationLogEntry) -> bool: ...  # INSERT ... ON CONFLICT (dedupe_key) DO NOTHING
    def mark(self, dedupe_key: str, status: NotificationStatus, at: datetime) -> None: ...

class JobRunRepository(Protocol):
    def try_start(self, job_name: str, run_date: date, at: datetime) -> JobRun | None: ...  # None = already ran
    def finish(self, run: JobRun, status: JobStatus, stats: Mapping[str, int], at: datetime) -> None: ...
```

## 5. Domain (`domains/`) — pure Python

Files: `common.py` (errors, `Role`, value objects), `authz.py`, `policy.py`, `inventory.py`, `member.py`, `auth.py`, `system.py`. Concrete classes, no interfaces: there is nothing to swap, and they are unit-tested directly.

### Value objects
| Type | Rule |
|---|---|
| `Isbn` | Parses ISBN-10/13, validates checksum, normalises to ISBN-13 |
| `Email` | Lower-cased, basic format check |
| `Barcode` | Upper-cased, `^[A-Z0-9-]{4,32}$` |
| `Phone` | `^\+?[1-9][0-9]{6,14}$` |

Constructors raise `RuleViolation("VALIDATION_ERROR")`; the API usually rejects bad input earlier with 422.

### Entities with behaviour
State changes live **on the entity**, so every rule is in one place and unit-testable without a database.

```python
class BookCopy:
    def mark_on_loan(self) -> None: ...                 # AVAILABLE | ON_HOLD_SHELF → ON_LOAN
    def mark_returned(self, hold: bool) -> None: ...    # ON_LOAN → AVAILABLE or ON_HOLD_SHELF
    def release_hold(self) -> None: ...                 # ON_HOLD_SHELF → AVAILABLE
    def change_status(self, target: CopyStatus) -> None: ...   # librarian: WITHDRAWN / LOST / AVAILABLE (found); R9

class Member:
    def ensure_can_borrow(self) -> None: ...            # status ACTIVE, else MEMBER_NOT_ACTIVE
    def update_contact(self, changes: ContactChanges) -> None: ...
    def change_status(self, target: MemberStatus, active_loans: int) -> None: ...

class Loan:
    @classmethod
    def issue(cls, *, id, member_id, copy_id, book_id, issued_at, today, performed_by, policy) -> Loan: ...
    def renew(self, *, today, performed_by, created_at, policy, has_waiting: bool) -> LoanVersion: ...
    def close(self, returned_at: datetime) -> None: ...
    def is_overdue(self, today: date) -> bool: ...
    def renew_blocker(self, today: date, policy: LoanPolicy, has_waiting: bool) -> str | None: ...

class Reservation:
    def mark_ready(self, copy_id: UUID, now: datetime, policy: LoanPolicy) -> None: ...
    def fulfil(self) -> None: ...
    def cancel(self) -> None: ...
    def expire(self, now: datetime) -> None: ...

class ContactChangeRequest:
    @classmethod
    def submit(cls, *, member: Member, changes: ContactChanges, now: datetime) -> ContactChangeRequest: ...  # NO_CHANGES
    def approve(self, decided_by: UUID, now: datetime) -> ContactChanges: ...
    def reject(self, decided_by: UUID, now: datetime, reason: str) -> None: ...
    def cancel(self, now: datetime) -> None: ...

class AuthSession:
    def is_valid(self, now: datetime) -> bool: ...      # not revoked and now < expires_at
```

`Loan.renew_blocker` is reused by `can_renew` / `renew_blocked_reason` in the DTOs, so the UI and the service can never disagree.

### Loan policy (`domains/policy.py`)
```python
@dataclass(frozen=True)
class LoanPolicy:
    loan_period_days: int = 31          # R1
    max_active_loans: int = 5           # R2
    max_renewals: int = 2               # R7
    hold_pickup_days: int = 3           # R7a

    def due_date_from(self, start: date) -> date: ...           # issue and renewal date + 31 days
    def pickup_deadline_from(self, now: datetime) -> datetime: ...
```
Built from settings in `entrypoints/container.py`. A future rule (for example, different limits per member type) means a new policy, not edits to the services.

## 6. Technical service interfaces (`service/`)

Implementations are in `service/impl/` (see §11).

### `service/notification.py`
```python
class Notifier(Protocol):
    def send(self, message: EmailMessage) -> None: ...      # raises NotificationError on failure

class EmailComposer(Protocol):
    def overdue_reminder(self, view: OverdueReminderView) -> EmailMessage: ...
    def dues_report(self, report: DuesReportView, to: UserAccount) -> EmailMessage: ...
    def reservation_ready(self, view: ReservationReadyView) -> EmailMessage: ...
    def contact_change_decided(self, view: ContactChangeView) -> EmailMessage: ...

class NotificationService(Protocol):
    def send_once(self, message: EmailMessage, recipient_user_id: UUID | None) -> SendResult: ...  # SENT | DUPLICATE | FAILED
    def resend(self, actor: Actor, notification_id: UUID) -> SendResult: ...                       # librarian; FAILED only (R14)
```
Data types used here live in `dto/app/system.py`:
```python
@dataclass(frozen=True)
class EmailMessage:
    to: Email
    subject: str
    body: str
    kind: NotificationKind
    dedupe_key: str
    context: Mapping[str, Any]

class SendResult(StrEnum):
    SENT = "SENT"; DUPLICATE = "DUPLICATE"; FAILED = "FAILED"
```

`NotificationServiceImpl` flow: claim the `dedupe_key` (own short transaction) → `notifier.send` → mark `SENT`, or on exception mark `FAILED` with `error`, increment `attempts`, log at ERROR, and record a `NotificationFailed` event. A `FAILED` row is never retried by a job (R14). Librarians resend it with `NotificationService.resend(actor, notification_id)`, which requires `status = FAILED` (`NOTIFICATION_NOT_FAILED` otherwise) and repeats the send on the same row.

Failure alerting: `NotificationFailed` event → handler `events/handlers/notifications.py::AlertLibrariansOnFailure` → the alert is shown on the librarian dashboard (`NotificationFailureAlert`). The alert is not an email, because the email channel is the thing that failed.

### `service/security.py`
```python
class PasswordHasher(Protocol):
    def hash(self, password: str) -> str: ...
    def verify(self, password: str, password_hash: str) -> bool: ...

class TokenCodec(Protocol):
    def encode(self, claims: TokenClaims) -> str: ...
    def decode(self, token: str) -> TokenClaims: ...     # raises Unauthenticated(TOKEN_INVALID / SESSION_EXPIRED)
```
`TokenClaims` lives in `dto/app/auth.py`:
```python
@dataclass(frozen=True)
class TokenClaims:
    session_id: UUID         # jti
    user_id: UUID            # sub
    role: Role
    issued_at: datetime
    expires_at: datetime
```

## 7. Use-case service interfaces (`service/<module>.py`)

Interfaces are `Protocol`s with **no constructor**; callers (`api/`, `events/handlers/`, jobs) see only these. Every method takes an `Actor` (except login and jobs) and returns ids or view DTOs from `dto/app/`.

### `service/auth.py`
```python
class AuthService(Protocol):
    def login(self, email: str, password: str) -> TokenView: ...            # creates AuthSession, R13
    def authenticate(self, token: str) -> Actor: ...                        # decode + session check, every request
    def logout(self, actor: Actor) -> None: ...                             # revoke current session
    def change_password(self, actor: Actor, current: str, new: str) -> None: ...  # revokes all sessions
    def current_user(self, actor: Actor) -> CurrentUserView: ...
```

### `service/inventory.py`
```python
class CatalogueService(Protocol):
    def add_book(self, actor: Actor, cmd: BookCreateCommand) -> UUID: ...
    def update_book(self, actor: Actor, book_id: UUID, cmd: BookUpdateCommand) -> None: ...
    def remove_book(self, actor: Actor, book_id: UUID) -> RemovalResult: ...       # DELETED | ARCHIVED (R8)
    def add_copy(self, actor: Actor, book_id: UUID, cmd: CopyCreateCommand) -> UUID: ...
    def change_copy_status(self, actor: Actor, copy_id: UUID, cmd: CopyStatusCommand) -> None: ...

class CatalogueQueryService(Protocol):
    def list_books(self, actor: Actor, query: BookQuery, page: PageRequest) -> Page[BookSummaryView]: ...
    def get_book(self, actor: Actor, book_id: UUID) -> BookView: ...
    def list_copies(self, actor: Actor, book_id: UUID, page: PageRequest) -> Page[CopyView]: ...   # librarian only
    def get_copy(self, actor: Actor, copy_id: UUID) -> CopyView: ...             # librarian only
```

### `service/member.py`
```python
class MemberService(Protocol):
    def enrol(self, actor: Actor, cmd: EnrolCommand) -> UUID: ...                          # librarian only (R10)
    def update_contact(self, actor: Actor, member_id: UUID, cmd: ContactUpdateCommand) -> None: ...  # librarian, immediate
    def change_status(self, actor: Actor, member_id: UUID, cmd: MemberStatusCommand) -> None: ...

class ContactChangeService(Protocol):                                                     # four-eyes (R12); no name changes (R12a)
    def submit(self, actor: Actor, cmd: ContactChangeCommand) -> UUID: ...                 # member, own; CONTACT_CHANGE_PENDING
    def cancel(self, actor: Actor, request_id: UUID) -> None: ...                         # member, own, PENDING
    def approve(self, actor: Actor, request_id: UUID, reason: str | None) -> None: ...    # librarian; re-checks email; revokes sessions if email changed
    def reject(self, actor: Actor, request_id: UUID, reason: str) -> None: ...            # librarian; reason required

class CirculationService(Protocol):
    def issue(self, actor: Actor, member_id: UUID, barcode: str) -> UUID: ...       # librarian; R2–R4
    def return_copy(self, actor: Actor, barcode: str) -> ReturnOutcome: ...          # librarian; R6
    def renew(self, actor: Actor, loan_id: UUID, expected_version: int) -> None: ... # own or librarian; R7

class ReservationService(Protocol):
    def reserve(self, actor: Actor, book_id: UUID, member_id: UUID | None = None) -> UUID: ...   # R5
    def cancel(self, actor: Actor, reservation_id: UUID) -> None: ...                           # own or librarian; READY → pass copy on
    def expire_overdue_pickups(self, now: datetime) -> int: ...                                 # job; returns count

class MemberQueryService(Protocol):
    def list_members(self, actor: Actor, query: MemberQuery, page: PageRequest) -> Page[MemberSummaryView]: ...
    def get_member(self, actor: Actor, member_id: UUID) -> MemberView: ...
    def list_contact_changes(self, actor: Actor, query: ContactChangeQuery, page: PageRequest) -> Page[ContactChangeView]: ...
    def list_loans(self, actor: Actor, query: LoanQuery, page: PageRequest) -> Page[LoanView]: ...
    def get_loan(self, actor: Actor, loan_id: UUID) -> LoanDetailView: ...
    def list_reservations(self, actor: Actor, query: ReservationQuery, page: PageRequest) -> Page[ReservationView]: ...

class DashboardService(Protocol):
    def for_member(self, actor: Actor, member_id: UUID) -> MemberDashboardView: ...   # require_self_or_librarian
    def history(self, actor: Actor, member_id: UUID, page: PageRequest) -> Page[LoanHistoryItemView]: ...
```
Member-scoped query methods force `member_id = actor.member_id` for members, so a member can never list someone else's data.

### `service/system.py`
```python
class Job(Protocol):
    name: str
    def run(self, run_date: date) -> Mapping[str, int]: ...          # returns stats

class JobRunner(Protocol):
    def run(self, job_name: str, run_date: date | None = None) -> JobRunView: ...   # job_run guard + stats

class SystemQueryService(Protocol):                                   # librarian only
    def dues_report(self, actor: Actor, report_date: date) -> DuesReportView: ...
    def list_notifications(self, actor: Actor, query: NotificationQuery, page: PageRequest) -> Page[NotificationView]: ...
    def notification_failures(self, actor: Actor) -> NotificationFailureAlertView: ...               # R14
    def list_job_runs(self, actor: Actor, job_name: str | None, page: PageRequest) -> Page[JobRunView]: ...
```
APScheduler triggers and the manual `POST /system/jobs/{name}/run` both call `JobRunner.run`, so they share the same duplicate protection.

## 8. Service implementations (`service/impl/`)

Implementations depend only on interfaces (`repositories/`, `service/`, `events/base.py`) plus `domains/` and `dto/`. Constructors take everything they need; `entrypoints/container.py` builds them. Each write method: open one UoW → check authorisation (`domains/authz.py`) → call domain behaviour → record events → commit.

| Implementation | File | Implements | Constructor dependencies |
|---|---|---|---|
| `AuthServiceImpl` | `service/impl/auth.py` | `AuthService` | `Callable[[], AuthUoW]`, `PasswordHasher`, `TokenCodec`, `Clock`, `IdGenerator`, `session_minutes=30` |
| `CatalogueServiceImpl` | `service/impl/catalogue.py` | `CatalogueService` | `Callable[[], InventoryUoW]`, `Clock`, `IdGenerator` |
| `CatalogueQueryServiceImpl` | `service/impl/catalogue.py` | `CatalogueQueryService` | `CatalogueQueries` |
| `MemberServiceImpl` | `service/impl/member/members.py` | `MemberService` | `Callable[[], MembersUoW]`, `PasswordHasher`, `Clock`, `IdGenerator` |
| `ContactChangeServiceImpl` | `service/impl/member/contact_changes.py` | `ContactChangeService` | `Callable[[], MembersUoW]`, `Clock`, `IdGenerator` |
| `CirculationServiceImpl` | `service/impl/member/circulation.py` | `CirculationService` | `Callable[[], CirculationUoW]`, `LoanPolicy`, `Clock`, `IdGenerator` |
| `ReservationServiceImpl` | `service/impl/member/reservations.py` | `ReservationService` | `Callable[[], CirculationUoW]`, `LoanPolicy`, `Clock`, `IdGenerator` |
| `MemberQueryServiceImpl` | `service/impl/member/queries.py` | `MemberQueryService` | `MemberQueries`, `LoanQueries`, `LoanPolicy`, `Clock` |
| `DashboardServiceImpl` | `service/impl/member/dashboard.py` | `DashboardService` | `DashboardQueries`, `LoanPolicy`, `Clock` |
| `NotificationServiceImpl` | `service/impl/notification.py` | `NotificationService` | `Callable[[], SystemUoW]`, `Notifier`, `Clock`, `IdGenerator` |
| `JobRunnerImpl` | `service/impl/jobs.py` | `JobRunner` | `Mapping[str, Job]`, `Callable[[], SystemUoW]`, `Clock` |
| `OverdueRemindersJob` | `service/impl/jobs.py` | `Job` | `DuesQueries`, `EmailComposer`, `NotificationService` |
| `DailyDuesReportJob` | `service/impl/jobs.py` | `Job` | `DuesQueries`, `Callable[[], AuthUoW]`, `EmailComposer`, `NotificationService` |
| `ExpireReservationsJob` | `service/impl/jobs.py` | `Job` | `ReservationService`, `Clock` |
| `PurgeSessionsJob` | `service/impl/jobs.py` | `Job` | `Callable[[], AuthUoW]`, `Clock` |
| `SystemQueryServiceImpl` | `service/impl/system.py` | `SystemQueryService` | `DuesQueries`, `SystemQueries` |

Lock order in `CirculationServiceImpl` and `ReservationServiceImpl` is always **member → copy → loan → reservation**, to avoid deadlocks between concurrent issue/return.

`can_renew` / `can_borrow` in views are computed in the query service implementations by calling the same domain methods (`Loan.renew_blocker`, `Member.ensure_can_borrow`), not re-implemented in SQL.

## 9. Read-side query interfaces (`repositories/queries.py`)

Implemented with SQLAlchemy Core in `repositories/impl/queries.py`; return view DTOs that map 1:1 to API responses. Joins across modules are allowed here because they are reads only; Python imports still follow the module rules.

```python
class CatalogueQueries(Protocol):
    def list_books(self, query: BookQuery, include_archived: bool, page: PageRequest) -> Page[BookSummaryView]: ...
    def get_book(self, book_id: UUID) -> BookView: ...          # includes waiting_reservations
    def get_copy(self, copy_id: UUID) -> CopyView: ...          # current_loan, held_for

class MemberQueries(Protocol):
    def list_members(self, query: MemberQuery, page: PageRequest) -> Page[MemberSummaryView]: ...
    def get_member(self, member_id: UUID) -> MemberView: ...
    def list_contact_changes(self, query: ContactChangeQuery, page: PageRequest) -> Page[ContactChangeView]: ...

class LoanQueries(Protocol):
    def list_loans(self, query: LoanQuery, today: date, page: PageRequest) -> Page[LoanView]: ...
    def get_loan(self, loan_id: UUID, today: date) -> LoanDetailView: ...
    def list_reservations(self, query: ReservationQuery, page: PageRequest) -> Page[ReservationView]: ...

class DashboardQueries(Protocol):
    def dashboard(self, member_id: UUID, today: date) -> MemberDashboardView: ...
    def history(self, member_id: UUID, page: PageRequest) -> Page[LoanHistoryItemView]: ...

class DuesQueries(Protocol):
    def dues_report(self, report_date: date) -> DuesReportView: ...
    def overdue_reminders(self, today: date) -> Sequence[OverdueReminderView]: ...

class SystemQueries(Protocol):
    def list_notifications(self, query: NotificationQuery, page: PageRequest) -> Page[NotificationView]: ...
    def list_job_runs(self, job_name: str | None, page: PageRequest) -> Page[JobRunView]: ...
```

## 10. API layer (`api/`)

```python
# api/deps.py
def current_actor(token: str = Depends(oauth2_scheme), auth: AuthService = Depends(get_auth_service)) -> Actor: ...
def librarian(actor: Actor = Depends(current_actor)) -> Actor: ...      # 403 if not librarian

# api/errors.py
def problem_handler(request: Request, exc: DomainError) -> JSONResponse: ...   # DomainError → Problem (RFC 9457)
```
`get_auth_service` and the other `get_*` providers return the **interface** type and read the instance from `app.state.container`; `api/` never imports `impl/`.

Routers (`api/routers/<module>.py`) only: parse `dto/api` model → build `dto/app` command → call service interface → map view to response model. No business rules.

## 11. Implementations of technical interfaces and test fakes

| Interface | Production implementation | Test fake (`tests/fakes/`) |
|---|---|---|
| `UnitOfWork` + repositories | `repositories/impl/`: `SqlAlchemyUnitOfWork`, `Sql*Repository` | `InMemoryUnitOfWork`, `InMemory*Repository` (dicts) |
| Read-side queries | `repositories/impl/queries.py`: `Sql*Queries` (SQLAlchemy Core) | None; tested only against real PostgreSQL (testcontainers) |
| `Clock` | `service/impl/clock.py`: `SystemClock(tz)` | `FixedClock` (settable, `advance(days=…)`) |
| `IdGenerator` | `service/impl/ids.py`: `UuidGenerator` (uuid7) | `SequentialIds` |
| `Notifier` | `service/impl/notifier.py`: `LoggingNotifier` (mock, as agreed) | `InMemoryNotifier` (`.sent` list, `fail_next()`) |
| `EmailComposer` | `service/impl/composer.py`: `PlainTextComposer` | Same (pure) |
| `PasswordHasher` | `service/impl/security.py`: `Argon2Hasher` | `PlainHasher` (fast) |
| `TokenCodec` | `service/impl/security.py`: `JwtCodec` (HS256, secret from settings) | `JwtCodec` with test secret |
| `EventBus` | `events/impl/bus.py`: `InProcessEventBus` | Same, or `RecordingEventBus` |

**Contract tests**: one shared test suite per repository interface runs against both the in-memory fake and the SQL implementation, so the fakes used in unit tests behave like the real database (Liskov).

## 12. Composition root (`entrypoints/`)

```python
# entrypoints/container.py — the only module that imports impl/
@dataclass
class Container:
    settings: Settings
    clock: Clock
    ids: IdGenerator
    policy: LoanPolicy
    event_bus: EventBus
    notifier: Notifier
    # fields typed with interfaces from service/
    auth: AuthService
    catalogue: CatalogueService
    catalogue_queries: CatalogueQueryService
    members: MemberService
    contact_changes: ContactChangeService
    circulation: CirculationService
    reservations: ReservationService
    member_queries: MemberQueryService
    dashboard: DashboardService
    system_queries: SystemQueryService
    job_runner: JobRunner

def build_container(settings: Settings) -> Container: ...   # builds impl/ classes, subscribes event handlers
```
`entrypoints/app.py` and `entrypoints/scheduler.py` both call `build_container`. Tests build a container from `tests/fakes/` with `FixedClock`.

## 13. Import rules (checked by import-linter)

| Contract | Rule |
|---|---|
| Layers | `entrypoints` → `api` → `service` → `repositories` → `events` → `dto` → `domains` (a layer may import only layers below it) |
| No impl leaks | Only `entrypoints` imports `service.impl`, `repositories.impl` or `events.impl` (modules inside one `impl` package may import each other) |
| Pure domain | `domains` imports no third-party packages |
| Module independence | `*.inventory` never imports `*.member`, `*.auth` or `*.system` |

`service/impl/` sits in the `service` layer, so it may import `repositories/` and `events/` interfaces; `events/handlers/` call service interfaces, and that one upward edge is allowed explicitly because handlers run after commit.

## 14. Rule → interface traceability

| Rule | Enforced in |
|---|---|
| R1, R7 due dates | `LoanPolicy.due_date_from`, `Loan.issue`, `Loan.renew` |
| R2, R3 borrow limits | `CirculationServiceImpl.issue` (`LoanRepository.count_active`, `has_overdue`), `Member.ensure_can_borrow` |
| R4 copy issuable | `BookCopy.mark_on_loan`, `ReservationRepository.find_ready_for` |
| R5 reservation allowed | `ReservationServiceImpl.reserve` |
| R6 reservation first | `CirculationServiceImpl.return_copy` → `next_waiting_for_update` → `Reservation.mark_ready` |
| R7 renewal | `Loan.renew` / `Loan.renew_blocker` |
| R7a pickup | `LoanPolicy.pickup_deadline_from`, `ExpireReservationsJob` |
| R7b daily reminders | `OverdueRemindersJob`, dedupe key `overdue:{loan}:{date}` |
| R8, R9 | `CatalogueServiceImpl.remove_book`, `BookCopy.change_status` |
| R10, R11 | `domains/authz.py` (`require_librarian`, `require_self_or_librarian`), `api/deps.py` (`librarian`) |
| R12 four-eyes | `ContactChangeServiceImpl`, `ContactChangeRequest` |
| R12a no name change | `MemberContactUpdate` / `ContactChangeCreate` have no name field |
| R13 sessions | `AuthServiceImpl.login` / `authenticate`, `AuthSession.is_valid`, `SessionRepository.revoke_all_for_user` |
| R14 failed emails | `NotificationServiceImpl.send_once` / `resend`, `AlertLibrariansOnFailure` |
