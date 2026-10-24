# 03 — Data Transfer Objects (DTOs)

Status: **Approved (Goal 2b)**, with review decisions applied (self-service, four-eyes contact change, 30-minute sessions); paths updated to the `dto/` package after 2c review

Builds on [01-architecture](01-architecture.md) and [02-entities](02-entities.md). Rule numbers (R1–R11) refer to 02-entities §4.

## 1. Two kinds of DTO

| Kind | Where | Technology | Purpose |
|---|---|---|---|
| **API DTOs** | `dto/api/<module>.py` | Pydantic v2 | HTTP request/response bodies. Defined by `openapi.yaml` (Goal 2d). Validate shape and format. |
| **Application DTOs** | `dto/app/<module>.py` | Frozen `dataclass` | Commands into services and read models (views) out of them. No Pydantic, no HTTP. |

Shared types (`Actor`, `PageRequest`, `Page[T]`) are in `dto/common.py`.

The API layer (`api/routers/`) maps one to the other. This keeps services independent of the HTTP shape (Dependency Inversion), and lets the scheduler call the same services without Pydantic.

Every service call also receives an **`Actor`**: `user_id: UUID`, `role: Role`, `member_id: UUID | None`. Services use it for ownership checks (R11) and for `loan_version.performed_by`.

## 2. Conventions

| Topic | Convention |
|---|---|
| JSON field names | `snake_case` (the generated TypeScript types use the same names) |
| IDs | `uuid` strings |
| Dates | `date` = `YYYY-MM-DD` (library timezone); `datetime` = RFC 3339 in UTC (`2026-10-16T07:00:00Z`) |
| Strings | Leading/trailing whitespace stripped; empty strings rejected for required fields |
| Naming | `XxxCreate` (POST body), `XxxUpdate` (PATCH body, all fields optional), `XxxRead` (full), `XxxSummary` (list item), `XxxQuery` (query parameters) |
| Partial updates | PATCH: only the fields sent are changed. `null` clears an optional field. |
| Optimistic locking | Mutable resources expose `version: int`. Update requests must send the `version` they read; a mismatch returns 409 `VERSION_CONFLICT`. |
| Read-only fields | `id`, `version`, `created_at`, `updated_at` and all derived fields are never accepted in requests (unknown fields are rejected: `extra="forbid"`). |
| Lists | Always wrapped in `Page[T]` |
| Errors | Always `Problem` (RFC 9457) |

## 3. Common DTOs

### `Page[T]`
| Field | Type | Notes |
|---|---|---|
| `items` | `T[]` | |
| `total` | int | Total matching rows |
| `limit` | int | 1–100, default 20 |
| `offset` | int | ≥ 0, default 0 |

### `Problem` (all 4xx/5xx responses)
| Field | Type | Notes |
|---|---|---|
| `type` | string (URI) | e.g. `https://library.local/problems/loan-limit-reached` |
| `title` | string | Short, human-readable |
| `status` | int | HTTP status |
| `detail` | string | Specific explanation |
| `code` | string | Machine-readable error code (§10) |
| `errors` | `FieldError[]` | Only for 422: `{field, message}` |

### Embedded references (read-only, used inside other DTOs)
| DTO | Fields |
|---|---|
| `BookRef` | `id`, `isbn`, `title`, `author` |
| `CopyRef` | `id`, `barcode` |
| `MemberRef` | `id`, `membership_no`, `full_name` |
| `UserRef` | `id`, `email`, `role` |

## 4. Auth

| DTO | Fields | Validation / notes |
|---|---|---|
| `LoginRequest` | `email`, `password` | JSON body. Email is the login (approved). |
| `TokenResponse` | `access_token`, `token_type` (`"bearer"`), `expires_in` (1800), `expires_at` (datetime) | No refresh token. Session ends exactly 30 minutes after login, whether the user is active or idle (R13). |
| `CurrentUser` | `id`, `email`, `role` (`librarian`\|`member`), `member_id` (null for librarians), `full_name`, `session_expires_at` | `GET /auth/me`; the React app uses it to choose the librarian console or the member dashboard |
| `PasswordChange` | `current_password`, `new_password` | `new_password`: 12–128 characters, must differ from current |

Wrong email and wrong password return the same 401 `INVALID_CREDENTIALS`, so attackers can't tell which emails exist.

**Session behaviour (R13):** `POST /auth/logout` (no body, 204) revokes the session. `CurrentUser` also returns `session_expires_at`; the React app sets a timer to sign the user out at that moment and treats any 401 as "signed out". Password change revokes all of that user's sessions, so the user must sign in again.

## 5. Inventory

### Books
| DTO | Fields |
|---|---|
| `BookCreate` | `isbn`, `title`, `author`, `publisher?`, `published_year?`, `initial_copies` (default 1) |
| `BookUpdate` | `version` (required), `isbn?`, `title?`, `author?`, `publisher?`, `published_year?` |
| `BookSummary` | `id`, `isbn`, `title`, `author`, `total_copies`, `available_copies`, `is_archived` |
| `BookRead` | `BookSummary` fields + `publisher`, `published_year`, `waiting_reservations`, `version`, `created_at`, `updated_at` |
| `BookQuery` | `q?` (matches title, author or ISBN), `available_only?` (bool), `include_archived?` (librarian only), `limit`, `offset` |

| Field | Rule |
|---|---|
| `isbn` | ISBN-10 or ISBN-13 with valid checksum; hyphens/spaces allowed on input; **stored and returned as ISBN-13 digits** |
| `title` | 1–300 chars |
| `author` | 1–200 chars |
| `publisher` | ≤ 200 chars |
| `published_year` | 1450 – current year |
| `initial_copies` | 0–100; copies get auto-generated barcodes |

`total_copies`, `available_copies` and `waiting_reservations` are derived (02-entities: availability is never stored). `total_copies` excludes `WITHDRAWN` copies.

### Copies (librarian only)
| DTO | Fields |
|---|---|
| `CopyCreate` | `barcode?` (auto-generated if omitted), `acquired_on?` (default today) |
| `CopyStatusChange` | `status`: `WITHDRAWN` \| `LOST` \| `AVAILABLE` (found), `note?` (≤ 500 chars) |
| `CopyRead` | `id`, `book` (`BookRef`), `barcode`, `status`, `acquired_on`, `current_loan?` (`CopyLoanInfo`), `held_for?` (`MemberRef`, when `ON_HOLD_SHELF`) |
| `CopyLoanInfo` | `loan_id`, `member` (`MemberRef`), `due_date`, `is_overdue` |

- `barcode`: 4–32 chars, `^[A-Z0-9-]+$` (upper-cased on input).
- `CopyStatusChange` only allows the transitions in the copy state machine. `ON_LOAN` and `ON_HOLD_SHELF` are set only by circulation, never directly.
- "Track books" = `CopyRead` with `current_loan` / `held_for`.

## 6. Members

| DTO | Fields |
|---|---|
| `MemberEnrol` | `full_name`, `email`, `phone?`, `address?`, `initial_password` (name is set at enrolment only, R12a) |
| `MemberContactUpdate` | `version` (required), `email?`, `phone?`, `address?` (no name field in v1, R12a) |
| `MemberStatusChange` | `version`, `status` (`ACTIVE` \| `SUSPENDED` \| `CLOSED`), `reason?` (≤ 500 chars) |
| `MemberSummary` | `id`, `membership_no`, `full_name`, `email`, `status`, `active_loans`, `has_overdue` |
| `MemberRead` | `MemberSummary` fields + `phone`, `address`, `enrolled_on`, `version`, `created_at`, `updated_at` |
| `MemberQuery` | `q?` (name, email or membership number), `status?`, `has_overdue?`, `limit`, `offset` |

| Field | Rule |
|---|---|
| `full_name` | 1–200 chars |
| `email` | Valid email; stored lower-case; unique across all accounts (409 `EMAIL_EXISTS`). **Also the login.** |
| `phone` | E.164-style: `^\+?[1-9][0-9]{6,14}$` |
| `address` | ≤ 500 chars |
| `initial_password` | 12–128 chars; librarian gives it to the member, who can change it with `PasswordChange` |

- `membership_no` is generated (`M-000123`), never accepted in requests.
- `MemberContactUpdate` is **librarian only** and applies immediately (no approval).
- Changing `email` updates the login email in the same transaction and revokes the member's sessions.
- `CLOSED` is rejected while the member has active loans (409 `MEMBER_HAS_ACTIVE_LOANS`).

### Contact change requests (four-eyes, R12)

| DTO | Fields |
|---|---|
| `ContactChangeCreate` | `email?`, `phone?`, `address?` (at least one; must differ from current values) |
| `ContactChangeDecision` | `reason?` (≤ 500 chars; **required for reject**) |
| `ContactChangeRead` | `id`, `member` (`MemberRef`), `status` (`PENDING` \| `APPROVED` \| `REJECTED` \| `CANCELLED`), `changes` (`FieldChange[]`), `requested_at`, `decided_by?` (`UserRef`), `decided_at?`, `decision_reason?` |
| `FieldChange` | `field` (`email` \| `phone` \| `address`), `current_value` (live value now), `proposed_value` |
| `ContactChangeQuery` | `status?` (default `PENDING` for librarians), `member_id?`, `limit`, `offset` |

- Same field rules as `MemberEnrol`. Name changes are not supported in v1 for anyone (R12a); a request field can be added later without breaking clients.
- Members: create, list own, cancel own `PENDING`. Librarians: list all, approve, reject.
- `current_value` is read live, so the librarian sees what will actually change even if the member was edited after the request.
- Approve re-checks email uniqueness (409 `EMAIL_EXISTS`); if email changes, the member's sessions are revoked.
- The member's dashboard shows their pending request (`MemberDashboard.pending_contact_change`).

## 7. Circulation (loans and renewals)

| DTO | Fields |
|---|---|
| `LoanIssue` | `member_id`, `copy_barcode` |
| `LoanReturn` | `copy_barcode` (the return desk scans the copy) |
| `LoanRenew` | `expected_version` (the loan's `current_version` as shown to the user) |
| `LoanRead` | see below |
| `LoanVersionRead` | `version_no`, `kind` (`ISSUE` \| `RENEWAL`), `due_date`, `created_at`, `performed_by` (`UserRef`) |
| `LoanDetail` | `LoanRead` fields + `versions` (`LoanVersionRead[]`, oldest first) |
| `ReturnResult` | `loan` (`LoanRead`), `copy_status` (`AVAILABLE` \| `ON_HOLD_SHELF`), `reservation_ready?` (`{reservation_id, member: MemberRef, pickup_deadline}`) |
| `LoanQuery` | `member_id?`, `book_id?`, `status?` (`ACTIVE` \| `RETURNED`), `overdue?` (bool), `due_on_or_before?` (date), `limit`, `offset` |

### `LoanRead`
| Field | Type | Notes |
|---|---|---|
| `id` | uuid | |
| `member` | `MemberRef` | |
| `book` | `BookRef` | |
| `copy` | `CopyRef` | |
| `status` | `ACTIVE` \| `RETURNED` | Derived from `returned_at` |
| `issued_at` | datetime | |
| `due_date` | date | Current due date (latest version) |
| `returned_at` | datetime \| null | |
| `current_version` | int | 1 at issue, +1 per renewal |
| `renewals_used` | int | `current_version - 1` |
| `renewals_remaining` | int | `2 - renewals_used` |
| `is_overdue` | bool | Active and `due_date` < today |
| `days_overdue` | int | 0 when not overdue |
| `can_renew` | bool | Pre-computed with rule R7 so the UI can show/hide the button |
| `renew_blocked_reason` | error code \| null | e.g. `LOAN_OVERDUE`, `RENEWAL_LIMIT_REACHED`, `BOOK_HAS_WAITING_RESERVATIONS` |

`LoanRenew.expected_version` makes renewal safe against double-clicks: a second identical request gets 409 `VERSION_CONFLICT` instead of using up the second renewal.

## 8. Reservations

| DTO | Fields |
|---|---|
| `ReservationCreate` | `book_id`, `member_id?` (librarians only; members always reserve for themselves) |
| `ReservationRead` | `id`, `book` (`BookRef`), `member` (`MemberRef`), `status`, `reserved_at`, `queue_position?` (`WAITING` only, 1 = next), `ready_at?`, `pickup_deadline?`, `copy?` (`CopyRef`, `READY` only; librarian only) |
| `ReservationQuery` | `member_id?`, `book_id?`, `status?`, `limit`, `offset` |

Cancel has no body (`POST /reservations/{id}/cancel`).

## 9. Member dashboard

| DTO | Fields |
|---|---|
| `MemberDashboard` | `member` (`MemberSummary`), `borrowing` (`BorrowingStatus`), `current_loans` (`DashboardLoan[]`, soonest due first), `reservations` (`ReservationRead[]`, open only), `pending_contact_change?` (`ContactChangeRead`) |
| `BorrowingStatus` | `active_loans`, `max_active_loans` (5), `overdue_loans`, `can_borrow`, `borrow_blocked_reason?` (`MEMBER_NOT_ACTIVE` \| `LOAN_LIMIT_REACHED` \| `MEMBER_HAS_OVERDUE`) |
| `DashboardLoan` | `loan_id`, `book` (`BookRef`), `issued_at`, `due_date`, `days_until_due` (negative when overdue), `is_overdue`, `renewals_remaining`, `can_renew`, `renew_blocked_reason?` |
| `LoanHistoryItem` | `loan_id`, `book` (`BookRef`), `issued_at`, `returned_at`, `final_due_date`, `renewals_used`, `returned_late` |

History is a separate paginated endpoint returning `Page[LoanHistoryItem]`, newest first, so the dashboard stays small for long-time members. Member DTOs never include copy barcodes or other members' data.

## 10. System (reports, notifications, jobs) — librarian only

| DTO | Fields |
|---|---|
| `DuesReport` | `report_date`, `generated_at`, `overdue` (`DueItem[]`, most overdue first), `due_today` (`DueItem[]`), `totals` (`{overdue_loans, overdue_members, due_today}`) |
| `DueItem` | `loan_id`, `member` (`MemberRef` + `email`, `phone`), `book` (`BookRef`), `copy` (`CopyRef`), `due_date`, `days_overdue`, `reminders_sent` |
| `NotificationRead` | `id`, `kind` (`OVERDUE_REMINDER` \| `DUES_REPORT` \| `RESERVATION_READY` \| `CONTACT_CHANGE_DECIDED`), `recipient_email`, `subject`, `body`, `status` (`SENT` \| `FAILED`), `error?`, `attempts`, `sent_at?`, `dedupe_key` |
| `NotificationQuery` | `kind?`, `status?` (`SENT` \| `FAILED`), `recipient_email?`, `sent_from?`, `sent_to?`, `limit`, `offset` |
| `NotificationResendRequest` | No body; `POST /system/notifications/{id}/resend` (librarian). Only allowed when `status = FAILED`; returns the updated `NotificationRead`. |
| `NotificationFailureAlert` | Shown to librarians on the system dashboard: `open_failures` (int), `latest` (`NotificationRead[]`, up to 10, failed only) |
| `JobRunRequest` | `run_date?` (default today) |
| `JobRunRead` | `id`, `job_name` (`overdue_reminders` \| `daily_dues_report` \| `expire_reservations` \| `purge_sessions`), `run_date`, `status`, `started_at`, `finished_at?`, `stats` (e.g. `{"sent": 3, "skipped_duplicates": 1}`) |

Because email is mocked, `NotificationRead` is the "outbox": librarians (and tests) can see exactly what would have been sent. Failed sends appear there with their `error`, and `NotificationFailureAlert` is shown on the librarian dashboard until each is resent successfully. `JobRunRequest` lets a librarian run a job manually; the uniqueness rules still prevent duplicate emails.

### Application DTOs (internal, not in OpenAPI)
| DTO | Used by | Fields |
|---|---|---|
| `EmailMessage` | `Notifier.send` | `to`, `subject`, `body`, `kind`, `dedupe_key`, `context` |
| `DuesReportView` | `DuesQueries` → email composer and `DuesReport` | same content as `DuesReport` |
| `TokenClaims` | `TokenCodec` | `session_id`, `user_id`, `role`, `issued_at`, `expires_at` |

All application DTOs live in `dto/app/<module>.py`.

## 11. Error codes

| HTTP | Code | When |
|---|---|---|
| 401 | `INVALID_CREDENTIALS`, `SESSION_EXPIRED`, `SESSION_REVOKED`, `TOKEN_INVALID` | Login / session problems (R13) |
| 403 | `FORBIDDEN` | Wrong role, or someone else's data (R10, R11) |
| 403 | `ACCOUNT_INACTIVE` | Login with a deactivated account |
| 404 | `NOT_FOUND` | Unknown id or barcode, or another member's resource (404, not 403, so ids aren't revealed) |
| 409 | `VERSION_CONFLICT` | Stale `version` / `expected_version` |
| 409 | `ISBN_EXISTS`, `BARCODE_EXISTS`, `EMAIL_EXISTS` | Uniqueness |
| 409 | `MEMBER_NOT_ACTIVE`, `LOAN_LIMIT_REACHED`, `MEMBER_HAS_OVERDUE` | Issue blocked (R2, R3) |
| 409 | `COPY_NOT_AVAILABLE`, `COPY_RESERVED_FOR_OTHER` | Issue blocked (R4) |
| 409 | `LOAN_OVERDUE`, `RENEWAL_LIMIT_REACHED`, `BOOK_HAS_WAITING_RESERVATIONS`, `LOAN_NOT_ACTIVE` | Renewal blocked (R7) |
| 409 | `COPIES_AVAILABLE`, `DUPLICATE_RESERVATION`, `ALREADY_BORROWED`, `BOOK_ARCHIVED` | Reservation blocked (R5) |
| 409 | `COPY_NOT_WITHDRAWABLE`, `INVALID_STATUS_TRANSITION`, `MEMBER_HAS_ACTIVE_LOANS` | Inventory/member state (R9) |
| 409 | `BOOK_IN_USE` | Book removal refused while a copy is on loan or on the hold shelf, or a reservation is open (R8). Books with only past loans are archived, not refused. |
| 409 | `RESERVATION_NOT_OPEN` | Cancel requested for a reservation that is not `WAITING` or `READY` |
| 409 | `CURRENT_PASSWORD_INCORRECT` | Wrong current password on password change. It is 409, not 401, because the SPA treats every 401 as "signed out". |
| 409 | `CONTACT_CHANGE_PENDING`, `CONTACT_CHANGE_NOT_PENDING`, `NO_CHANGES` | Contact change workflow (R12) |
| 409 | `NOTIFICATION_NOT_FAILED` | Resend requested for a notification that is not in `FAILED` (R14) |
| 422 | `VALIDATION_ERROR` | Request shape/format (`errors[]` filled) |

Rule: **422** = the request itself is malformed; **409** = the request is valid but the current state doesn't allow it.

## 13. Contract notes (added in 2d)

[`openapi.yaml`](../../openapi.yaml) is the source of truth for paths and schemas. Decisions made while writing it:

| Topic | Decision |
|---|---|
| OpenAPI version | 3.1.0, as agreed. Nullable fields use `type: [x, 'null']`. |
| Query DTOs | `BookQuery`, `MemberQuery`, `LoanQuery`, ... are query parameters, not schemas. `Page[T]` is expressed as `PageMeta` + `items`, one named page schema per list. |
| Required vs nullable | A property in `required` is always present (possibly `null`). Properties not in `required` are omitted when they do not apply, such as `error` and `sent_at` on a notification. |
| Configurable limits | The schemas do not hard-code `5` loans, `2` renewals or `1800` seconds, because they are settings. They are only described as defaults. |
| Member filters | For members, `member_id` filters on `/loans`, `/reservations` and `/contact-changes` are ignored; they only see their own rows. `include_archived=true` from a member is 403. A member sending `member_id` when reserving is 403. |
| Login changes | `/auth/password` is the password-change path. `POST /auth/login` is the only public call besides `/health`. |
| Dashboard paths | `/me/dashboard`, `/me/history` (member); `/members/{id}/dashboard`, `/members/{id}/history` (librarian). A librarian calling `/me/*` gets 403. |
| Extra operations | `GET /books/{id}/copies`, `GET /system/job-runs`, `GET /system/notification-failures` and `GET /health` were implied by the design but not listed; they are in the contract. |
| `x-required-role` | Every operation declares `public`, `any`, `librarian` or `member`, so tests can check the role matrix. |

## 12. Role visibility

| DTO / data | Librarian | Member |
|---|---|---|
| `BookSummary`, `BookRead` | ✔ | ✔ (archived books hidden) |
| `CopyRead`, copy barcodes | ✔ | ✘ |
| `MemberRead` / `MemberSummary` | All members | Own only (via dashboard) |
| `MemberContactUpdate` (direct) | Any member, all fields | ✘ |
| `ContactChangeCreate` / cancel | ✘ | Own only |
| `ContactChangeRead` | All; approve / reject | Own only |
| `LoanRead`, `LoanDetail` | All | Own only |
| `ReservationRead` | All | Own only; `copy` omitted |
| `MemberDashboard`, history | Any member (`/members/{id}/dashboard`) | Own (`/me/dashboard`) |
| `DuesReport`, `NotificationRead`, `JobRunRead` | ✔ | ✘ |
