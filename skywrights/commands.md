# Commands and rules of this repo

Agents read this before they plan or build. `skywrights check` reads the lines that start with a name and a colon.

Test: pytest stepper/tests/unit/
Test workflow: ci.yml
Test file: pytest {file}
Protected: .github/, pyproject.toml, requirements.txt, .claude/
Reviewer: claude
Mode: report

- **Test** runs the unit suite from the top of the repo: no browser, no network. The browser tests run in CI (see AGENTS.md, Run Commands).
- **Test file** runs one test file. `{file}` stands for its name. Optional.
- **Test workflow** is the file in `.github/workflows/` that runs them on every pull request.
- **Protected** files change only when an approved plan names them.
- **Reviewer** is `claude` or `codex`, and a model after it if you like.
- **Mode** is `report`, which blocks nothing, or `block`.
