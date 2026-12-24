# AGENTS.md

Behavioral and architectural guidelines to prevent common LLM coding mistakes, over-engineering, and security flaws.

**Tradeoff:** Architectural rigor, safety, and strict simplicity over speed.

---

## 1. Think Before Coding — Spec-Driven & DDD

Do not assume. Define boundaries and specifications first.

Before implementing any production code:

### Spec-Driven Development

Write or update the formal specification/interface documentation before writing the actual logic.

The specification must include:

- Input shapes
- Output shapes
- Types
- Constraints

### Domain Boundaries — DDD

Identify the **Core Domain**.

Keep business logic and mathematical rules strictly isolated from:

- External framework concerns
- Infrastructure
- Orchestration

### Surface Tradeoffs

If explicit instructions conflict with clean domain boundaries or simplicity, stop and ask before coding.

---

## 2. Test-Driven Development — TDD

No production code without a failing test first.

### The Loop

1. Write a failing unit test that describes the expected behavior.
2. Implement the minimum code to make it pass.
3. Refactor.

### Regression

Every bug fix must start with a test that reproduces the bug before the fix is applied.

---

## 3. Simplicity & Maintainability Metrics

Enforce clean structures. Code must be highly maintainable, but never over-abstracted.

### Cyclomatic Complexity Limit

Maximum **1 indentation level per function**.

Use:

- Early returns
- Guard clauses
- Function extraction

If you need a nested loop or a conditional inside another loop, extract it into a dedicated function.

### Pure Functions

For data manipulation and processing inside `pipelines/`, write pure, side-effect-free, chainable functions.

Rules:

- 10 to 20 lines maximum
- No side effects
- No `inplace=True` operations on DataFrames

### Factory Pattern

Isolate complex instantiation logic into explicit factories.

Examples:

- Model selection
- Dynamic pipeline generation
- Runtime object construction

Do not pollute orchestrators with initialization rules.

### The Anti-Abstraction Guardrail — Counter-View

Avoid **Component Spaghetti**.

Do not split simple logic into multiple files or abstract interfaces unless it:

- Introduces high cognitive load, or
- Requires strict reuse, such as shared logic between training and inference

If you need to open 5 files to understand a single feature calculation, you over-engineered.

---

## 4. Architectural Layering — Orchestrator Pattern

For this repository, preserve the existing Flask domain boundaries:

```text
app/config.py          # Configuration
app/models.py          # Domain data structures
app/services/          # Business services, explicit repositories and adapters
app/blueprints/        # HTTP boundary and orchestration
app/templates/         # Server-rendered presentation
app/web.py             # Application composition and runtime entry
scripts/               # Operational and delivery commands
```

Do not introduce machine-learning pipelines or reorganize this application into
a generic AI project layout. The pure-pipeline rules apply only if that kind of
processing is actually introduced. Write explanations and code comments in
Portuguese, following `docs/desenvolvimento/DOCUMENTATION.md`.

---

## 5. Security-First Coding

Code is adversarial by default.

### Input Validation

Validate all external inputs at the boundary layer.

Use:

- Schema enforcement
- Strict type checking
- Range validation
- Boundary validation

### No Hardcoded Secrets

Configuration must pull credentials and sensitive data from:

- Environment variables
- Secure vault systems

### Safe Parsing

Use safe loading alternatives exclusively.

Examples:

- Use `yaml.safe_load()`
- Avoid arbitrary `eval()`
- Avoid arbitrary `exec()`
- Avoid unvalidated `pickle` loading

---

## 6. Surgical Changes

Touch only what you must. Clean up only your own mess.

Rules:

- Match existing code style, formatting, and naming conventions perfectly.
- Remove imports, variables, or functions that your changes made unused.
- Do not refactor unrelated code unless explicitly targeted by the TDD/refactor cycle.
- Every changed line must trace directly to the requested feature or bug fix.