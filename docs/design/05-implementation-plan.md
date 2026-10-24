# 05 — Implementation Plan and Unit Tests

Status: **Draft (Goal 3)**, awaiting approval

Builds on [01-architecture](01-architecture.md), [02-entities](02-entities.md), [03-dtos](03-dtos.md), [04-interfaces](04-interfaces.md) and [`openapi.yaml`](../../openapi.yaml).

No production code is written until this plan is approved.

## 1. Approach

| Topic | Decision |
|---|---|
| Order | Inside-out: domain → interfaces and fakes → services → (later) SQL, API, scheduler, frontend. Each phase works without the phases after it. |
| Method | Test first. For each unit, write the failing tests from §4, then the code. |
| Unit-test scope | `domains/`, `service/impl/`, `events/`, using only `tests/fakes/`. No database, no network, no FastAPI, no real clock. |
| Done for a phase | `pytest` green, `ruff` and `mypy --strict` clean, `import-linter` clean, and every rule in the phase's rows of §5 has at least one test. |
| Size | One phase = one reviewable change. I stop at the end of each phase for your review. |
| Test style | `pytest`, plain functions, builders in `tests/builders.py`, no mocks of our own code (fakes only). `FixedClock` and `SequentialIds` everywhere, so tests are deterministic. |
| Coverage gate | 100% line and branch on `domains/`, 95% on `service/impl/`. Coverage is a floor; the rule traceability in §5 is the real check. |

## 2. Phases

Phases 0–5 are the scope of the unit tests. Phases 6–9 are listed so the whole path is visible, and get their own detailed test plan when we reach them.

| Phase | Deliverable | Depends on |
|---|---|---|
| 0 | Project scaffolding and tooling | — |
| 1 | `domains/` shared kernel: errors, value objects, authz, `LoanPolicy` | 0 |
| 2 | `domains/` entities with behaviour | 1 |
| 3 | `dto/`, `events/`, `repositories/` and `service/` interfaces, `tests/fakes/`, repository contract tests (fakes only for now) | 2 |
| 4 | `service/impl/` write-side and technical services | 3 |
| 5 | `service/impl/` query services, dashboard, jobs, notification handlers | 4 |
| 6 | SQLAlchemy repositories, Alembic, Postgres integration tests; contract tests also run against SQL | 5 |
| 7 | FastAPI layer, error mapping, container; contract tests against `openapi.yaml` | 6 |
| 8 | Scheduler entrypoint, Docker Compose | 7 |
| 9 | React frontend from the generated client | 7 |

### Phase 0 — Scaffolding
1. Create `pyproject.toml` (src layout, package `library_manager`, Python 3.13). Runtime deps are added in the phase that needs them: nothing in phases 1–5 except `pydantic` (for `dto/api` only, phase 3).
2. Dev deps: `pytest`, `pytest-cov`, `ruff`, `mypy`, `import-linter`, `hypothesis` (value objects only).
3. Create the package tree from 01-architecture §3 with empty `__init__.py` files, plus `tests/{unit,fakes}/`.
4. Add the import-linter contracts from 04-interfaces §13 and make them run from the start, while the tree is still empty. Every later change is then checked.
5. Delete `main.py` and the old `inventory/` package. Their only logic (add and remove copies) is replaced by phase 4 tests; nothing else uses it.
6. Update `AGENTS.md` with the new run, test and lint commands.

Exit: `pytest` runs with 0 tests, linters pass.

### Phase 1 — Shared kernel (`domains/`)
Files: `common.py`, `authz.py`, `policy.py`.
Build: `DomainError` and subclasses, `Role`, `Isbn`, `Email`, `Barcode`, `Phone`, `require_librarian`, `require_self_or_librarian`, `LoanPolicy`.

### Phase 2 — Entities (`domains/`)
Files: `inventory.py`, `member.py`, `auth.py`, `system.py`.
Build, in this order (each depends on the previous): `BookCopy`, `Book`, `Member`, `Loan` + `LoanVersion`, `Reservation`, `ContactChangeRequest`, `AuthSession`, `UserAccount`, `NotificationLogEntry`, `JobRun`.

### Phase 3 — Interfaces, DTOs, fakes
1. `dto/common.py`, `dto/app/*` (frozen dataclasses), `dto/api/*` (Pydantic, mirrors `openapi.yaml`).
2. `events/base.py`, `events/member.py`, `events/impl/bus.py`.
3. `repositories/*` and `service/*` Protocols, exactly as in 04-interfaces.
4. `tests/fakes/`: `InMemoryUnitOfWork` and `InMemory*Repository`, `FixedClock`, `SequentialIds`, `InMemoryNotifier`, `PlainHasher`.
5. Repository contract suites in `tests/contract/repositories/`, parametrised by a factory fixture. Only the in-memory factory exists now; phase 6 adds the SQL one with no change to the tests.
6. A test that every `dto/api` model matches its schema in `openapi.yaml` (field names, required, nullability). This catches drift early.

### Phase 4 — Write-side services (`service/impl/`)
Order: `auth` → `inventory` (catalogue) → `member/members` → `member/contact_changes` → `member/circulation` → `member/reservations` → `notification`.
Technical implementations (`SystemClock`, `UuidGenerator`, `Argon2Hasher`, `JwtCodec`, `LoggingNotifier`, `PlainTextComposer`) are built together with the first service that needs them. They get small tests of their own.

### Phase 5 — Reads, jobs, handlers
`member/queries`, `member/dashboard`, `system` query service, `jobs` (four jobs + `JobRunnerImpl`), `events/handlers/notifications.py`.

## 3. Test layout

```
tests/
  builders.py              make_book(), make_member(), make_loan(...), with sensible defaults
  fakes/                   in-memory repositories, FixedClock, SequentialIds, InMemoryNotifier, PlainHasher
  unit/
    domains/               test_value_objects.py, test_authz.py, test_policy.py,
                           test_book_copy.py, test_member.py, test_loan.py, test_reservation.py,
                           test_contact_change.py, test_auth_session.py
    service/               test_auth.py, test_catalogue.py, test_members.py, test_contact_changes.py,
                           test_circulation.py, test_reservations.py, test_notification.py,
                           test_member_queries.py, test_dashboard.py, test_jobs.py, test_security.py
    events/                test_bus.py, test_notification_handlers.py
    dto/                   test_openapi_models.py
  contract/repositories/   one suite per repository interface (run against fakes now, SQL in phase 6)
  integration/             Postgres (phase 6+); not part of this plan's unit scope
```

A test file is named for the unit it covers. Test names state the behaviour, for example `test_renew_is_refused_when_loan_is_overdue`.

## 4. Unit test catalogue

Notation: **R#** = business rule in 02-entities §4. "Today" is set by `FixedClock`. Defaults are policy defaults (31 days, 5 loans, 2 renewals, 3 days).

### 4.1 Value objects (`test_value_objects.py`)
- `Isbn`: valid ISBN-13 and ISBN-10 accepted; ISBN-10 normalised to ISBN-13; hyphens and spaces stripped; bad checksum, wrong length and letters rejected. Property test (hypothesis): normalising twice equals normalising once.
- `Email`: lower-cased; missing `@`, empty and spaces rejected.
- `Barcode`: upper-cased; length 3 and 33 rejected, 4 and 32 accepted; characters outside `A-Z0-9-` rejected.
- `Phone`: `+` optional; leading `0` rejected; 6 and 16 digits rejected, 7 and 15 accepted.
- All failures raise `RuleViolation` with code `VALIDATION_ERROR`.

### 4.2 Authorisation and policy (`test_authz.py`, `test_policy.py`)
- `require_librarian`: passes for librarian; member raises `Forbidden`.
- `require_self_or_librarian`: librarian passes for any id; member passes for own id; member with another id raises `NotFound` (not `Forbidden`).
- `LoanPolicy.due_date_from`: issue on 2026-01-01 gives 2026-02-01; month and year boundary cases; leap day.
- `pickup_deadline_from`: now + 3 days. Custom policy values change the results (limits are not hard-coded).

### 4.3 `BookCopy` (`test_book_copy.py`) — R4, R9
- Every transition in the state diagram works.
- Every transition not in the diagram raises `INVALID_STATUS_TRANSITION` (parametrised over all status pairs, so a missing rule fails loudly).
- `WITHDRAWN` only from `AVAILABLE`; from any other status raises `COPY_NOT_WITHDRAWABLE`.
- `mark_returned(hold=True)` gives `ON_HOLD_SHELF`, `hold=False` gives `AVAILABLE`.

### 4.4 `Member` (`test_member.py`) — R3, R12
- `ensure_can_borrow`: ACTIVE passes; SUSPENDED and CLOSED raise `MEMBER_NOT_ACTIVE`.
- `change_status(CLOSED, active_loans>0)` raises `MEMBER_HAS_ACTIVE_LOANS`; with 0 loans it works.
- `update_contact` changes only the given fields, leaves the others, and has no way to change the name (R12a: the type has no name field).

### 4.5 `Loan` (`test_loan.py`) — R1, R7
- `issue`: due date is today + 31; version 1 is `ISSUE`; `current_version == 1`; `performed_by` recorded.
- `renew` happy path: new version n+1 `RENEWAL`; due date is **renewal date + 31**, not old due date + 31; `current_version` and `due_date` updated together; earlier versions unchanged (compare snapshots).
- Renewal on the due date itself is allowed; the day after is refused (`LOAN_OVERDUE`).
- Third renewal refused (`RENEWAL_LIMIT_REACHED`); the loan keeps exactly 3 versions.
- Renewal refused when `has_waiting` (`BOOK_HAS_WAITING_RESERVATIONS`), when returned (`LOAN_NOT_ACTIVE`).
- Blocker priority when several apply: `LOAN_NOT_ACTIVE` > `LOAN_OVERDUE` > `RENEWAL_LIMIT_REACHED` > `BOOK_HAS_WAITING_RESERVATIONS`. This is a decision for this plan; the docs do not say which one is reported. `renew_blocker` and `renew` agree for all combinations (parametrised), because the UI uses the first and the service the second.
- `is_overdue`: false on the due date, true the day after; false once returned.
- `close` twice raises `LOAN_NOT_ACTIVE`.
- Custom policy (max renewals 1) changes behaviour.

### 4.6 `Reservation` (`test_reservation.py`)
- Every transition in the diagram works; all others raise `INVALID_STATUS_TRANSITION` (parametrised), except `cancel` on a closed reservation, which raises `RESERVATION_NOT_OPEN`.
- `mark_ready` sets `copy_id`, `ready_at`, `pickup_deadline = now + 3 days`.
- `expire` before the deadline is refused; at or after it works.
- `cancel` from `WAITING` and `READY` works; from `FULFILLED`, `CANCELLED` or `EXPIRED` raises `RESERVATION_NOT_OPEN`.

### 4.7 `ContactChangeRequest` (`test_contact_change.py`) — R12
- `submit` stores only changed fields in `proposed` and the old values in `previous`.
- Submitting values equal to the current ones raises `NO_CHANGES`.
- `approve` returns the changes to apply, sets status, `decided_by`, `decided_at`.
- `reject` requires a non-empty reason.
- `approve`, `reject`, `cancel` on a non-pending request raise `CONTACT_CHANGE_NOT_PENDING`.

### 4.8 `AuthSession` (`test_auth_session.py`) — R13
- Valid just before `issued_at + 30 min`; invalid at exactly 30 min and after.
- Revoked session is invalid even when not expired.
- Activity does not extend: there is no method that changes `expires_at`.

### 4.9 Event bus (`test_bus.py`)
- Handlers are called for their event type only, in subscription order.
- A failing handler is logged, does not stop later handlers, and does not raise to the caller.
- Publishing with no subscribers is a no-op.

### 4.10 Repository contract suites (`tests/contract/repositories/`)
Run against the in-memory fakes now, and against SQL in phase 6.
- `get` raises `NotFound`; `find_*` returns `None`.
- `add` then `get` returns an equal entity.
- Uniqueness: duplicate ISBN, barcode, email, one open reservation per member and book, one pending contact change per member, one active loan per copy.
- `try_claim` returns `True` once and `False` for the same `dedupe_key` afterwards.
- `JobRunRepository.try_start` returns `None` for the same `(job_name, run_date)`.
- `SessionRepository.revoke_all_for_user` returns the count; `purge_expired` removes only rows before the cut-off.
- `next_waiting_for_update` returns the oldest `WAITING` only.
- Loans keep versions in order; versions are never updated.
- Optimistic locking: saving a stale `version` raises `VERSION_CONFLICT`.

### 4.11 `AuthServiceImpl` (`test_auth.py`) — R13
- Login success returns a token with `expires_in` of 1800 and creates one session.
- Unknown email and wrong password produce the same `INVALID_CREDENTIALS` error (same code and detail).
- Inactive account gives `ACCOUNT_INACTIVE`.
- `authenticate`: valid token gives an `Actor` (member has `member_id`, librarian has `None`); expired gives `SESSION_EXPIRED`; revoked gives `SESSION_REVOKED`; garbage gives `TOKEN_INVALID`; after the account is deactivated, its token gives `SESSION_REVOKED` (deactivation revokes sessions, R13).
- Advancing `FixedClock` by 29 min 59 s still works, 30 min fails, even after activity (R13).
- `logout` revokes only the current session.
- `change_password`: wrong current gives `CURRENT_PASSWORD_INCORRECT` (409); success revokes all of the user's sessions; new password equal to current is refused.

### 4.12 `CatalogueServiceImpl` (`test_catalogue.py`) — R8, R9, R10
- Only librarians can add, update, remove books and add or change copies (`Forbidden` for members); one parametrised test over all methods.
- `add_book`: duplicate ISBN gives `ISBN_EXISTS`; ISBN-10 input is stored as ISBN-13.
- `add_copy`: duplicate barcode gives `BARCODE_EXISTS`; archived book gives `BOOK_ARCHIVED`; barcode auto-generated when omitted.
- `update_book` with stale `version` gives `VERSION_CONFLICT`.
- `remove_book` (R8): never lent gives `DELETED`; lent before gives `ARCHIVED`; copy on loan, copy on hold shelf, or open reservation gives `BOOK_IN_USE` for both cases, and nothing changes.
- `change_copy_status`: withdrawing a non-available copy gives `COPY_NOT_WITHDRAWABLE`.
- Each write is atomic: a failure leaves the fake store unchanged (UoW rolled back).

### 4.13 `MemberServiceImpl` (`test_members.py`) — R10, R12
- `enrol` creates member **and** user account in one transaction, with `ACTIVE` status, a generated membership number, and a hashed password (never stored plain).
- Duplicate email gives `EMAIL_EXISTS`, and nothing is created (no orphan account).
- `update_contact` by librarian applies immediately and keeps `user_account.email` in sync; email already taken gives `EMAIL_EXISTS`; email change revokes that user's sessions.
- A pending contact change request stays pending after a librarian edit.
- Member actor gets `Forbidden`.
- `change_status` to `CLOSED` with active loans gives `MEMBER_HAS_ACTIVE_LOANS`; deactivating revokes sessions.

### 4.14 `ContactChangeServiceImpl` (`test_contact_changes.py`) — R12
- Member submits for self only; second pending request gives `CONTACT_CHANGE_PENDING`; after cancel, a new one is allowed.
- Member cannot cancel another member's request (`NotFound`).
- `approve` applies the proposed fields to `member`, updates `user_account.email` if email changed, re-checks uniqueness at approval time (`EMAIL_EXISTS` if taken meanwhile; request stays pending), revokes sessions if email changed, records `ContactChangeDecided` (approved).
- `reject` without reason is refused; with reason records the event (not approved) and changes nothing on the member.
- A member actor cannot approve or reject.

### 4.15 `CirculationServiceImpl` (`test_circulation.py`) — R1–R7, R10
Issue:
- Happy path: loan with due date today + 31, copy `ON_LOAN`, `LoanIssued` recorded, nothing published when the transaction fails.
- Refused with the right code: member not active (`MEMBER_NOT_ACTIVE`), 5 active loans (`LOAN_LIMIT_REACHED`; 4 loans still works), any overdue loan (`MEMBER_HAS_OVERDUE`), copy on loan (`COPY_NOT_AVAILABLE`), copy withdrawn or lost (`COPY_NOT_AVAILABLE`), unknown barcode (`NOT_FOUND`).
- Copy on hold shelf for another member gives `COPY_RESERVED_FOR_OTHER`; for the reserving member it works and the reservation becomes `FULFILLED`.
- Check order is deterministic (member checks, then copy checks), with one test for a member that fails several checks.
- Members cannot issue (`Forbidden`).

Return:
- No waiting reservation: copy `AVAILABLE`, no reservation change.
- Waiting reservations: copy `ON_HOLD_SHELF`; the **oldest** reservation becomes `READY` with deadline now + 3 days; `ReservationReady` recorded; the others stay `WAITING`.
- Late return sets `returned_late` in `LoanReturned`.
- Returning a copy that is not on loan gives `LOAN_NOT_ACTIVE`; unknown barcode gives `NOT_FOUND`.
- The returned outcome carries `reservation_ready` data (members' details only for the one reservation).

Renew:
- Happy path appends version and sets due date to renewal date + 31.
- Each blocker returns its code (R7). Check order: loan-level blockers first (§4.5 order), then member-level (`MEMBER_NOT_ACTIVE`, then `MEMBER_HAS_OVERDUE`). So a loan that is itself overdue reports `LOAN_OVERDUE`, and `MEMBER_HAS_OVERDUE` is reported only when a *different* loan is overdue (R3). Suspended member refused.
- Stale `expected_version` gives `VERSION_CONFLICT`; **calling renew twice with the same `expected_version` uses only one renewal** (double-click case from 03-dtos §7).
- Member can renew own loan; another member's loan gives `NotFound`; librarian can renew any.
- Lock order is member → copy → loan → reservation: the in-memory UoW records the order of `get_for_update` calls and the test asserts it for issue, return and renew.

### 4.16 `ReservationServiceImpl` (`test_reservations.py`) — R5, R6, R7a
- `reserve`: refused when a copy is `AVAILABLE` (`COPIES_AVAILABLE`); refused for archived book (`BOOK_ARCHIVED`); refused when the member has an open reservation for the book (`DUPLICATE_RESERVATION`); refused when the member has the book on loan (`ALREADY_BORROWED`); allowed when only a copy on hold shelf or on loan exists.
- Member reserves for self only; passing another `member_id` gives `Forbidden`; librarian may reserve for a member.
- `cancel`: own or librarian; other member's gives `NotFound`; already closed gives `RESERVATION_NOT_OPEN`.
- Cancelling a `READY` reservation passes the copy to the next `WAITING` one (`ReservationReady`), or releases it to `AVAILABLE` when the queue is empty.
- `expire_overdue_pickups`: only `READY` past deadline expire; returns the count; the copy goes to the next in queue or becomes `AVAILABLE`; `ReservationExpired` recorded; second call is a no-op (idempotent).

### 4.17 `NotificationServiceImpl` and technical services (`test_notification.py`, `test_security.py`) — R14
- `send_once`: first call sends and marks `SENT`; same `dedupe_key` again returns `DUPLICATE` and sends nothing.
- Notifier failure: row `FAILED` with `error`, `attempts == 1`, `NotificationFailed` recorded, no exception reaches the caller, the failure is logged at ERROR (`caplog`).
- A `FAILED` row is not retried by calling `send_once` again with the same key (it returns `DUPLICATE`; R14).
- `resend`: librarian only; requires `FAILED` (`NOTIFICATION_NOT_FAILED` otherwise); success marks `SENT` and increments `attempts` on the same row; failure again keeps `FAILED` and `attempts == 2`.
- `Argon2Hasher`: verify true and false; hashes differ for the same password (salt); hash is not the password.
- `JwtCodec`: round trip; tampered token, wrong secret, and expired token each give the right `Unauthenticated` code.
- `SystemClock`: `today()` follows `LIBRARY_TIMEZONE` near midnight (a time when UTC and library dates differ).
- `UuidGenerator`: ids are unique and time-ordered.
- `LoggingNotifier`: logs the message and does not raise.
- `PlainTextComposer`: each email contains the facts the member needs (title, due date, pickup deadline, decision and reason).

### 4.18 Query services and dashboard (`test_member_queries.py`, `test_dashboard.py`)
Query services use small hand-written stub query objects (see §7, item 2).
- Member actor: `member_id` filters from the request are overridden by `actor.member_id` for loans, reservations, contact changes (R11). Librarian filters pass through unchanged.
- Member listing members or copies gives `Forbidden`; `include_archived` from a member gives `Forbidden`.
- `can_renew` and `renew_blocked_reason` equal the result of `Loan.renew_blocker` for the same loan (the UI and the service cannot disagree).
- `can_borrow` and `borrow_blocked_reason` equal `Member.ensure_can_borrow` plus the limit and overdue checks.
- Dashboard: `for_member` own id works; another member's id gives `NotFound`; librarian can view any member; `days_until_due` is negative when overdue; current loans sorted soonest due first; member view has no barcodes.
- `history`: returned loans only, newest first, `returned_late` correct.

### 4.19 Jobs (`test_jobs.py`) — R7b, R14
- `overdue_reminders`: one email per overdue loan; none for loans due today or later; none after return; a second run on the same day sends nothing (stats show `skipped_duplicates`); a run on the next day sends again (R7b).
- `daily_dues_report`: one email per active librarian with overdue and due-today items; inactive librarian gets none; rerun the same day sends none; empty report still sends or skips as decided in §7 item 5.
- `expire_reservations`: delegates to `ReservationService.expire_overdue_pickups`; stats carry the count.
- `purge_sessions`: removes sessions expired more than 1 day ago and keeps the rest.
- `JobRunnerImpl`: first run records `RUNNING` then `SUCCEEDED` with stats; second run for the same job and date does not run the job again and returns the existing run; a job that raises is recorded `FAILED` with no stats and the error is re-raised or reported (decided in §7 item 6); unknown job name gives `NOT_FOUND`; a manual run and a scheduled run on the same date cannot both run.

### 4.20 Notification handlers (`test_notification_handlers.py`)
- `ReservationReady` sends one email to the member with the dedupe key `reservation-ready:{id}`; a second publish of the same event sends nothing.
- `ContactChangeDecided` sends approval or rejection (with reason) mail once.
- `NotificationFailed` logs at ERROR and updates the alert state per §7 item 3.
- A handler that fails does not undo the committed use case (service test through the bus).
- Events are published **after** commit: a service that rolls back publishes nothing; the handler never sees uncommitted data.

### 4.21 DTO/contract drift (`test_openapi_models.py`)
- For each `dto/api` model: field names, required fields and nullability equal the matching schema in `openapi.yaml`.
- Every `ErrorCode` used in `domains/` appears in the `Problem.code` enum of `openapi.yaml`, and the other way round.
- Every operation has `x-required-role`; this file is also where the role matrix test will read it in phase 7.

## 5. Rule traceability

Each rule has at least one test; the listed files must cover it before the phase can close.

| Rule | Test files (section) |
|---|---|
| R1 loan period | `test_policy` (4.2), `test_loan` (4.5), `test_circulation` (4.15) |
| R2 max loans | `test_circulation` (4.15) |
| R3 borrow blockers | `test_member` (4.4), `test_circulation` (4.15) |
| R4 copy issuable | `test_book_copy` (4.3), `test_circulation` (4.15) |
| R5 reservation allowed | `test_reservations` (4.16) |
| R6 reservation first | `test_circulation` return (4.15), `test_reservations` (4.16) |
| R7 renewal | `test_loan` (4.5), `test_circulation` (4.15) |
| R7a pickup window | `test_policy` (4.2), `test_reservation` (4.6), `test_reservations` (4.16) |
| R7b daily reminders | `test_jobs` (4.19) |
| R8 book removal | `test_catalogue` (4.12) |
| R9 withdraw | `test_book_copy` (4.3), `test_catalogue` (4.12) |
| R10 librarian only | `test_authz` (4.2), the "role" tests in 4.12–4.15 |
| R11 ownership | `test_authz` (4.2), `test_member_queries` and `test_dashboard` (4.18), 4.14–4.16 |
| R12 / R12a contact change | `test_contact_change` (4.7), `test_members` (4.13), `test_contact_changes` (4.14) |
| R13 sessions | `test_auth_session` (4.8), `test_auth` (4.11) |
| R14 failed emails | `test_notification` (4.17), `test_notification_handlers` (4.20) |

## 6. Later phases (outline only)

| Phase | Tests added there (not part of this unit plan) |
|---|---|
| 6 | Same contract suites against Postgres (testcontainers); partial unique indexes reject what the fakes reject; concurrent issue of one copy and concurrent renew from two threads (one wins, one gets `COPY_NOT_AVAILABLE` / `VERSION_CONFLICT`); Alembic upgrade and downgrade; SQL query implementations. |
| 7 | API tests with the fake container: role matrix from `x-required-role`; each domain error maps to the documented status and `code`; 422 shape; `schemathesis` or similar against `openapi.yaml`; FastAPI's generated schema compared with `openapi.yaml`. |
| 8 | Scheduler wiring test with a fake trigger; one end-to-end smoke run in Docker Compose. |
| 9 | Component tests for the session timer and the 401 handling; generated client compiles against `openapi.yaml`. |

## 7. Decisions needed from you

I have chosen a default for each so work is not blocked. Tell me if you want any of them changed.

| # | Gap in the design | Default I will use |
|---|---|---|
| 1 | `RemovalResult`, `ReturnOutcome`, `NotificationFailed` are used in 04-interfaces but never defined. | Define them in `dto/app/` and `events/`: `RemovalResult` = `DELETED \| ARCHIVED`; `ReturnOutcome` = `ReturnResult` fields from 03-dtos §7; `NotificationFailed(notification_id, error)`. I will add them to 04-interfaces. |
| 2 | Query services need query interfaces, but §11 says there are no fakes for them (Postgres only). | Unit tests use small stub query objects in the test files for the role and filter logic only. SQL correctness stays in the phase 6 integration tests. No shared in-memory query fakes. |
| 3 | `AlertLibrariansOnFailure` "records the alert", but `NotificationFailureAlert` can be computed from `FAILED` rows in `notification_log`. | Store nothing extra. The handler only logs at ERROR; the alert is a query over `FAILED` rows, so it cannot go stale when a resend succeeds. |
| 4 | Which renewal blocker is reported when several apply. | Order: loan-level first (not active, overdue, limit reached, waiting reservation, as in §4.5), then member-level (not active, other loan overdue). Member-level first would make `LOAN_OVERDUE` unreachable, because an overdue loan always makes the member overdue (R3). |
| 5 | Does the daily dues report email go out when there is nothing due? | Skip it (no email, job recorded as succeeded with `sent: 0`). |
| 6 | What `JobRunnerImpl` does when a job raises. | Record `FAILED`, log at ERROR, and re-raise so the scheduler and the manual endpoint see it. A failed run for a date can be retried (the unique guard applies to `RUNNING`/`SUCCEEDED` only); this needs `try_start` to accept an earlier `FAILED` row, which I will add to the interface and to 02-entities. |
| 7 | The `purge_sessions` job does not appear in the dues/reminder `Job` examples with an input date. | It uses `Clock.now()` and ignores `run_date`, except for the `job_run` guard. |
| 8 | Phase 0 deletes `main.py` and `inventory/`. The project is not under git, so the deletion cannot be undone. | Run `git init` and make a first commit of the current state before phase 0 (or copy the two files to `/tmp/opencode`). Your call. |
| 9 | Tooling is not in the design. | `ruff`, `mypy --strict`, `import-linter`, `pytest-cov`, `hypothesis` as in Phase 0. |

## 8. Risks

| Risk | Mitigation |
|---|---|
| Fakes drift from Postgres behaviour | Contract suites run on both from phase 6; no unit test relies on behaviour that is not in a contract suite. |
| Pydantic models drift from `openapi.yaml` | Drift test (4.21) runs in every phase after 3. |
| Concurrency rules cannot be proven by unit tests | Unit tests check lock order and the double-click case; real concurrency is tested in phase 6. This is a known limit of the unit scope. |
| Large phase 4 | Services are built and reviewed one at a time in the listed order; the phase is not closed until all of them pass. |
| Review depth | Design docs were reviewed by subagent once with a thin result; I will ask for a more specific review of each phase (named files and questions) instead of a generic pass. |
