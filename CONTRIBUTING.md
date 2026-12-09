# Contributing

Thanks for helping. These are the rules the project follows.

## Workflow

1. Open an issue first for anything bigger than a small fix, so the approach can be agreed.
2. Fork, branch from `main`, and keep each pull request to one logical change.
3. Use clear commit messages in the imperative mood ("Add login rate limit", not "added stuff").
4. Make sure every check passes before you open the pull request (see below).
5. Describe what changed and why, and link the issue.

## Checks

Python (in the root for the core, in `features/<name>` for a module; `uv sync` first):

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest
```

Web (core and UI code):

```bash
cd web && pnpm install
export HUB_FEATURES="hub-tasks hub-status hub-morning hub-gifts hub-fitness hub-trading hub-hello"
pnpm lint && pnpm test && pnpm build
```

A module's own tests run in its folder; its README has the commands.

## Standards

- Add tests for behaviour changes. A fix should come with a test that fails before the fix.
- Fixtures and sample data must be synthetic. Never commit real credentials, tokens, copied web pages or
  personal data, even in tests. Secrets belong in environment variables, never in code.
- Keep public APIs stable within a minor version, and note breaking changes in the pull request.
- Security issues are reported privately; see [SECURITY.md](SECURITY.md).

## License

By contributing, you agree that your contribution is licensed under the Apache License 2.0, the same
as the project (see [LICENSE](LICENSE)).
