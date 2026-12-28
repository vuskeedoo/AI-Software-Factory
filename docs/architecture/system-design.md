# System design

[Master specification](../specs/spec.md) · Proposed architecture

## Runtime

Use a Python 3.12 modular monolith with a FastAPI API, Pydantic contracts and independently scalable workers. Keep code and packaging in a public monorepo. The trusted orchestration service owns the state machine. Models propose work through typed actions. An executor validates each requested operation against policy, current user authority and the target environment.

```mermaid
flowchart LR
    CLI[CLI] --> API[Factory API]
    UI[Grafana app] --> API
    API --> Gate[Identity and policy]
    Gate --> Flow[Run coordinator]
    Flow <--> State[(Checkpoints and scoped memory)]
    Flow --> Queue[(Work queue)]
    Queue --> Worker[Environment worker]
    Worker --> Verify[Local authorization]
    Verify --> Lab[Disposable workspace]
    Verify --> Model[Approved model endpoint]
    Worker --> Report[Evidence and metrics]
    Report --> Flow
    Report --> Dash[Grafana views]
```

## Run and task ownership

1. Persist the caller, target, authorized outcome, work ID, base revision and budget. Derive permissions from the authenticated identity.
2. Load the relevant [project decisions](memory-architecture.md). Ask only questions that can change the plan. Identify missing approvals before dispatch.
3. Use LangGraph behind an orchestration interface. Persist each stage transition and runnable task together. A checkpoint records progress. It never grants permission.
4. A worker leases the next eligible task. Use isolated worktrees for independent edits, serialize overlapping changes and cap concurrent inference separately. A worktree alone provides no execution isolation.
5. Record an operation ID before a side effect and reconcile it with the destination after interruption. On uncertain success, pause for reconciliation. Never treat a missing acknowledgement as proof the action failed.
6. Integrate the feature once. The independent reviewer checks the combined change, links evidence to criteria and reports unresolved decisions to the operator.

## Storage and capacity

Use SQLAlchemy and Alembic for application state. Lite uses a single local SQLite writer. Full uses PostgreSQL with transactional task claiming. Support priorities, bounded retries, lease recovery, cancellation and a dead-letter queue. Preserve the same behavior with an external broker. Use a transactionally recorded delivery request when queue publication is external.

The budget service reserves tokens, money, time and concurrency across workers before dispatch. Operators can inspect the effective ceiling, preview a change and restore a known configuration through either API client. Queue excess work and reject requests that cannot meet a hard policy limit. A failed dashboard must never disable enforcement.
