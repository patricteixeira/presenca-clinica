# DOCUMENTATION.md

Mandatory guidelines for project documentation, code comments, and text encoding.

## Core principle

Documentation is a foundational part of the project architecture.

No relevant change should be considered complete if the corresponding documentation is missing, outdated, misleading, or ambiguous.

## Mandatory language

All project documentation and all code comments must be written in **Portuguese**.

This includes:

- `README.md`
- Markdown files
- Technical specifications
- Docstrings
- Inline comments
- Block comments
- Usage examples
- Architecture notes
- Configuration documentation
- Decision records

English technical terms may be kept when they are more precise or widely used in the field, such as `pipeline`, `factory`, `orchestrator`, `schema`, `dataset`, `feature`, `model`, `training`, `inference`, `commit`, `branch`, and `pull request`.

Even in those cases, the surrounding explanation must remain in Portuguese.

## Encoding standard

The agent must assume **UTF-8** as the standard encoding for every file that contains documentation, comments, or explanatory text.

Portuguese accents and special characters must be preserved correctly.

Do not remove accents to work around encoding problems. Fix the file encoding instead.

## Code comments

Comments must explain intent, domain rules, constraints, assumptions, or non-obvious decisions.

Avoid comments that merely repeat what the code already shows.

Bad example:

```python
# Soma 1 ao contador
contador += 1
```

Good example:

```python
# O contador começa em 1 porque a primeira linha já foi tratada como cabeçalho.
contador += 1
```

## Docstrings

Public docstrings must be written in Portuguese and used whenever a function, class, or module exposes relevant behavior.

When applicable, a docstring should make clear:

- Purpose
- Parameters
- Return value
- Constraints
- Side effects
- Expected errors
- Domain assumptions

## Mandatory updates

Always update documentation when a change affects:

- Public behavior
- Inputs or outputs
- Domain rules
- Mathematical rules
- Validations
- Pipeline structure
- Configuration
- Security assumptions
- Execution flow
- Architectural decisions

If code and documentation conflict, the agent must stop and fix the inconsistency before proceeding.

## Final rule

Every relevant change must leave the project easier to understand than it was before.