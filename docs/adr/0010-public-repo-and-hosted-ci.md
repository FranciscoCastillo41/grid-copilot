# 0010 · Public repository: GitHub-hosted CI, Apache-2.0, HAI attribution

**Status:** Accepted (2026-12-19)

**Context:** The repository is a portfolio project and is going public. While private, CI ran on a self-hosted
runner on the owner's Mac (PR #4) because GitHub-hosted minutes were off. On a public repository that runner is
a security hole: a pull request from a fork brings its own workflow file, so it can target `self-hosted` and run
arbitrary code on the Mac. GitHub-hosted runners are free and unlimited for public repositories. The repository
also had no license, and it commits small HAI dataset slices that are CC BY-SA 4.0.

**Decision:**
1. CI runs on `ubuntu-latest` only. The self-hosted runner is unregistered from this repository before it is
   made public. The HAI 23.05 final exam (ADR 0009) stays a manual `just final-exam` on the Mac, never in CI.
2. Workflows are hardened for untrusted pull requests: a read-only `GITHUB_TOKEN` (`permissions: contents:
   read`), no `pull_request_target`, `persist-credentials: false` on checkout, and every action pinned to a
   commit SHA with the tag as a comment.
3. Code and docs are Apache-2.0: permissive like MIT, plus an explicit patent grant, which is what industrial
   and energy employers usually expect. The HAI fixtures keep CC BY-SA 4.0, credited in `README.md` and in
   each fixture's `NOTICE.md`.

**Alternatives considered:**
- Keep the self-hosted runner and require approval for fork PRs: one mistaken approval runs code on the Mac.
  Not worth it when hosted runners are free.
- MIT: shorter, but no patent grant. Either would be fine; Apache-2.0 is the safer default for code that
  touches industrial control monitoring.
- Stay private: no portfolio value, and CI would keep depending on the Mac being awake.

**Consequences:** CI no longer needs the Mac to be awake. Linux CI and the Mac can disagree slightly on
floating-point results (see the Mac-vs-Linux drift study in Phase 3); tests must stay tolerant of that. PyTorch
from PyPI on Linux pulls CUDA wheels, so a cold `uv sync` of `model/` is slow; the uv cache softens it. SHA pins
need updating by hand (or by Dependabot) when an action releases a fix.

**Verification:** CI is green on GitHub-hosted runners for this ADR's PR; the repository settings show no
self-hosted runner before the visibility change; a gitleaks scan of the full history reports no leaks.
