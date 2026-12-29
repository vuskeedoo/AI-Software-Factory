# Working in AI Software Factory

Use [the master specification](docs/specs/spec.md), [local operator guide](docs/local-factory.md), [threat model](docs/security/threat-model.md) and [delivery plan](docs/roadmap/implementation-roadmap.md). The issue tracker is GitHub Issues in `vuskeedoo/AI-Software-Factory`. Capture private work only in the owner's private system.

- Preserve concurrent edits. Keep local runtime state, visitor credentials and private integration details out of Git.
- Keep the public example synthetic. Never execute a generated patch on the operator host. Require authorization before publishing, merging, provisioning paid infrastructure or deploying.
- Use Python 3.12, Ruff and pytest. Keep tests offline by default. Add negative cases for security and state transitions. Preserve approval checks outside model context.
- Keep one integrated feature branch for the first runnable local implementation. Before each PR use the owner's `code-review` skill with the actual target merge base. Review Standards and Spec separately. Resolve verified defects, retest and report remaining trade-offs to the owner.
- Keep GitHub Actions disabled. Run affected tests during development, then combined local verification at the candidate. Document skipped checks and limitations. Do not merge automatically.
