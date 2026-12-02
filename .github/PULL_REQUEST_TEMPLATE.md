## What does this change?

<!-- One or two sentences. Link the issue it fixes, e.g. "Fixes #12". -->

## Checklist

- [ ] Tests added/updated (`pytest --cov` stays at or above 90 %, new code covered)
- [ ] `ruff check .`, `ruff format --check .`, `mypy` and `bandit -c pyproject.toml -r src` pass
- [ ] No new runtime dependency (loyaltex is standard-library only by design)
- [ ] No network access added to the conversion path
- [ ] `CHANGELOG.md` updated
- [ ] If the DOCX output changed: opened the result in Word (see `scripts/verify-in-word.ps1`)
