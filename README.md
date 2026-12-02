# LibraryManager

[![Python 3.13](https://img.shields.io/badge/python-3.13-blue.svg)](https://www.python.org/downloads/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688.svg?logo=fastapi)](https://fastapi.tiangolo.com/)
[![SQLAlchemy 2.0](https://img.shields.io/badge/SQLAlchemy-2.0-red.svg)](https://www.sqlalchemy.org/)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16+-4169E1.svg?logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![Ruff](https://img.shields.io/badge/code%20style-ruff-000000.svg)](https://github.com/astral-sh/ruff)
[![Mypy](https://img.shields.io/badge/type%20checking-mypy--strict-blue.svg)](https://mypy-lang.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

> **Note:** Sample project to test my learning on AI Agents to create and maintain project. It does not use Agentic AI or Agent orchestration. Not for production.

**LibraryManager** is a sample project built to test and demonstrate learning on AI Agent capabilities for creating and maintaining software projects. Featuring a robust backend service design for a modern Library Management System following **Domain-Driven Design (DDD)** and **Clean Architecture (Ports and Adapters)** principles, it implements strict layering, event-driven notifications, optimistic locking, and the Unit of Work pattern. Not intended for production use.

---

## 📚 Overview

LibraryManager provides comprehensive domain logic and RESTful APIs for managing library operations, including catalogue inventory, member lifecycles, circulation and loans, reservations, secure authentication, and automated background jobs.

---

## 🏛️ Architecture & Design Principles

The codebase strictly enforces architectural boundaries to ensure high maintainability, testability, and separation of concerns:
- **Domain-Driven Design (DDD):** Rich domain entities, value objects (such as ISBN-10/ISBN-13 normalization), and aggregate roots encapsulating business invariants.
- **Clean Architecture / Ports & Adapters:** Clear separation between Domain core, Application services, Domain event bus, and Infrastructure adapters (SQLAlchemy repositories, FastAPI entrypoints).
- **Strict Layering & Dependency Inversion:** Validated via `import-linter` to prevent domain logic from depending on infrastructure or frameworks.
- **Unit of Work (UoW) Pattern:** Transaction boundary management ensuring atomic operations across repositories and event dispatching.
- **Optimistic Locking:** Version-controlled concurrency control on critical aggregates (e.g., loans and book copies).

---

## 🚀 Key Features & Business Rules

### 1. Inventory & Catalogue
- **Book & Copy Management:** Track unique book titles, authors, editions, and individual physical book copies.
- **ISBN Normalization:** Seamless handling and normalization between ISBN-10 and ISBN-13 formats.
- **Copy Lifecycle & Removal Rules:** Strict rules (`R8`, `R9`) governing copy status transitions (Available, On Loan, Reserved, Lost, Damaged, Withdrawn) and retirement eligibility.

### 2. Members
- **Enrolment & Profiles:** Comprehensive member tracking including contact details and membership lifecycle status.
- **Four-Eyes Contact Change Workflow (`R12`):** Secure verification workflow requiring secondary authorization or approval rules for sensitive contact information modifications.

### 3. Circulation & Loans
- **Loan Lifecycle:** Issue, return, and renewal workflows adhering to loan limits and overdue rules (`R1`-`R7`).
- **Concurrency Safety:** Optimistic locking during issue/return transactions to prevent race conditions.

### 4. Reservations
- **Queue Management:** Fair queueing system for checked-out or unavailable items.
- **Hold Shelf & Auto-Allocation:** Automated reservation allocation when a requested copy is returned, coupled with pickup deadlines and expiration jobs (`R5`, `R6`, `R7a`).

### 5. Authentication & Security
- **Secure Sessions:** Bearer token session authentication with 30-minute fixed session limits (`R13`).
- **Password Security:** Argon2 password hashing.
- **Role-Based Authorization:** Granular permissions (`R10`/`R11`) enforcing role checks across librarian, member, and administrator roles.

### 6. Background Jobs & Notifications
- **Event-Driven Architecture:** Idempotent domain event dispatching and handling.
- **Scheduled Tasks:** Automated overdue reminders, daily dues reporting, and expired session cleanup.

---

## 📦 Tech Stack

- **Language:** Python 3.13
- **Web Framework:** FastAPI with Pydantic v2
- **Database & ORM:** PostgreSQL 16+, SQLAlchemy 2.0 (Async/Sync core & ORM)
- **Migrations:** Alembic
- **API Spec:** OpenAPI 3.1 (`openapi.yaml`)
- **Testing:** Pytest (Unit, integration, and contract repository tests)
- **Quality & Linting:** Ruff (linter/formatter), Mypy (`--strict`), import-linter

---

## 🛠️ Development & Quality Gates

### Prerequisites
- Python 3.13
- Virtual environment pre-configured at `.venv`

### Setup & Installation
```bash
# Clone repository
git clone https://github.com/gokulraja2787/LibraryManager.git
cd LibraryManager

# Activate virtual environment
source .venv/bin/activate  # or use .venv/bin/python directly

# Install dependencies
pip install -e .
```

### Running the Application
```bash
.venv/bin/python main.py
```

### Running Tests & Quality Checks
- **Run Pytest Test Suite:**
  ```bash
  .venv/bin/pytest
  ```
- **Linting & Formatting (Ruff):**
  ```bash
  .venv/bin/ruff check src/ tests/
  ```
- **Type Checking (Mypy Strict):**
  ```bash
  .venv/bin/mypy --strict src
  ```
- **Architecture Import Linting:**
  ```bash
  .venv/bin/lint-imports
  ```

---

## 📁 Project Structure

```text
LibraryManager/
├── docs/
│   └── design/          # Architectural design docs & implementation plans
├── src/
│   └── library_manager/
│       ├── api/         # FastAPI routers, dependencies, and endpoints
│       ├── domain/      # Pure domain models, entities, value objects, and policies
│       ├── dto/         # Pydantic schemas and API/Domain DTOs
│       ├── entrypoints/ # Application entrypoint & FastAPI app factory
│       ├── events/      # Domain events and event bus infrastructure
│       └── repositories/# SQLAlchemy models, UoW, and repository implementations
├── tests/
│   ├── contract/        # Repository contract tests against databases/fakes
│   ├── unit/            # Domain, service, and DTO unit tests
│   └── fakes/           # In-memory test doubles
├── main.py              # Application runner
├── openapi.yaml         # OpenAPI 3.1 specification
├── pyproject.toml       # Project metadata, dependencies, and linter configs
└── README.md
```

---

## 📄 License

Distributed under the MIT License. See `LICENSE` or repository settings for details.
