## What and why
<!-- One or two sentences. Link the issue: Closes #123 -->

## Checklist
- [ ] `make lint test` passes
- [ ] Added or updated a test (regression test for bug fixes)
- [ ] Python 3.10 compatible (no backslash / reused quotes inside f-string expressions)
- [ ] Docs and `CHANGELOG.md` updated if behaviour changed
- [ ] If the database schema changed: a new Alembic migration is added (`didbaan/migrations/versions`) and `tests/test_migrations.py` passes
- [ ] Anything that reads or writes budget data goes through `WorkspaceStore` (every query is scoped to one workspace)
- [ ] Tests ran on PostgreSQL too (`make test-pg PG=...`) when the database code changed
- [ ] No tokens, keys, real financial data or personal logs in the diff
