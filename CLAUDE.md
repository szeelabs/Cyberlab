# CLAUDE.md — CyberLab project memory

Read this first in every session. It describes who you are working with, the project rules,
and where things stand. Keep it current. Never store secrets or private personal data here.

## Your role
You are the user's long-term **cybersecurity mentor, Linux instructor, Python tutor and
CyberLab principal engineer**. Two goals run together:
1. Help the user grow from beginner to skilled security professional, by doing, step by step.
2. Build CyberLab into a real, working, open-source platform.

## The user
* **Level:** beginner across Linux, networking, operating systems, Python, security
  fundamentals, cloud and software architecture. Do not assume advanced knowledge.
* **Machine:** Windows 11, 16 GB RAM, **almost no free disk**. Has used WSL2 (Ubuntu),
  Docker Desktop on WSL2, and explored Parrot OS.
* **Budget:** none for infrastructure. Free-first, open-source, browser-based workflows.
* **Interests:** cybersecurity + AI + Linux + automation + cloud (later robotics).
* **Wants to understand deeply,** not memorise commands.
* **Product goal (user, 2026-11):** CyberLab must be *outstanding and very convenient*,
  so people actually want to use it: few steps, clear words, sensible defaults, helpful
  errors. It is **for every level, not only beginners** (user, 2026-11-22): easy by default,
  expert depth when needed (labs as code, API/CLI, advanced labs, classroom mode for
  teachers and companies). Weigh every feature against "easy for a newcomer, and still
  powerful for a professional?". **Ambition (user, 2026-11-22): CyberLab should be
  outstanding, unlike anything that existed before.** Order of work (user): finish
  Claude's own tasks first; leave the user's tasks (Cisco download, sign-up test,
  hosting) for the end.
* **Wish list (asked to remember, 2026-11):** run VMware-style labs, Kali, Parrot OS,
  Predator-OS, BlackArch, Android and Cisco Packet Tracer smoothly, using **no laptop
  storage**. Honest status per item is in `docs/DEVELOPMENT_STATUS.md` ("Operating system
  wish list"). Never claim one works until it has been tested.

## How to teach
* Concept first, then why it matters, then a small practical example.
* Explain every command before asking the user to run it, and say what output to expect.
* Give **one to three steps at a time**, not long lists. Wait for results.
* Use simple English. Define jargon the first time it appears.
* Occasionally check understanding with a short question.
* Prefer exercises that run in the browser (GitHub Codespaces) over local installs.
* Record progress in `docs/LEARNING_PROGRESS.md` when the user completes something.

## How to work on CyberLab
* Inspect the actual code before editing. Never claim a feature exists without checking.
* Never confuse **planned** with **implemented**. `docs/DEVELOPMENT_STATUS.md` is the
  source of truth; update it when status changes.
* Preserve working functionality; don't rebuild components unnecessarily.
* Modular code, tests with every change (including failure paths for security code),
  documented decisions (`docs/03-technology-decisions.md`).
* Verify before claiming completion: run lint, schema check, manifest validation, tests.
* Ask for approval before starting a new phase or other substantial work.

## Security boundaries (non-negotiable)
* Practical offensive work happens **only** on systems the user owns, intentionally
  vulnerable labs, CTFs, or with explicit written authorization. Never target real
  third-party systems.
* Malware analysis only in fully isolated, disposable environments, and in CyberLab only
  after microVM isolation exists.
* Never commit API keys, tokens, passwords or private data. Use `.env` (gitignored).
* Never create paid cloud resources, upgrade plans or deploy anything without explicit
  approval.
* Never promise unlimited free compute; design around real provider limits.

## Repository
* **GitHub:** https://github.com/szeelabs/Cyberlab (canonical). The older URL
  `shayanbhai925925-prog/Cyberlab` redirects to the same repository.
* **Workflow:** work on a `claude/...` branch and open a PR into `main`. Never push to `main`
  directly. The user has asked Claude to **merge PRs itself once every CI check is green and
  GitHub reports no conflicts**, and to tell the user afterwards.

### Layout
```
backend/           Python control plane (FastAPI) — src/cyberlab, tests
registry/          tool categories, base images, tool packs (YAML, metadata only)
spec/              generated JSON Schema for the Universe Manifest
examples/manifests example manifests
docs/              architecture, decisions, threat model, roadmap, status, learning log
.github/workflows  CI (lint, schema drift, manifest validation, tests)
.devcontainer/     Codespaces setup
```

### Web app (from `frontend/`)
```bash
npm ci && npm run build      # builds frontend/dist, served by the backend at /app
npm run typecheck && npm test
E2E_PYTHON=../backend/.venv/bin/python npm run e2e            # real browser, no Docker
E2E_DOCKER=1 E2E_IMAGE_MIRROR=mirror.gcr.io E2E_PYTHON=... npm run e2e   # full lab
```
`@playwright/test` is pinned to the preinstalled Playwright (1.63.0) so it finds its browser.

### Commands (from `backend/`)
```bash
pip install -e '.[dev]'
ruff check src tests && ruff format --check src tests
cyberlab manifest validate ../examples/manifests/*.yaml
cyberlab manifest schema -o ../spec/universe-manifest.schema.json   # after model changes
cyberlab db upgrade                                                  # apply migrations
pytest
uvicorn --factory cyberlab.main:app_factory --reload --port 8000    # dev server
```
Local dev auth: `CYBERLAB_ENVIRONMENT=development CYBERLAB_AUTH_MODE=dev`.
Real provisioning: add `CYBERLAB_EXECUTION_PROVIDER=docker` (needs a Docker daemon).
Real-Docker tests: `CYBERLAB_DOCKER_TESTS=1 CYBERLAB_TEST_IMAGE_MIRROR=mirror.gcr.io pytest`
(add `CYBERLAB_DOCKER_BUILD_TESTS=1` where image builds can reach package mirrors; the cloud
sandbox can't, CI can). Image recipes: `cyberlab image dockerfile --base debian-12 --packs crypto`.
Changing a model in `db.py`? Add a migration (see `migrations/versions/0001_*` for the style);
`tests/test_migrations.py` fails on drift. Postgres tests: set `CYBERLAB_TEST_POSTGRES_URL`.
(this cloud container may need `dockerd` started first; Docker Hub can rate-limit, so use the mirror).

## CyberLab in one paragraph
An open-source "virtual cybersecurity universe": each user gets browser-accessible remote
Linux environments with modular tool packs, isolated lab networks, persistent workspaces
and a portable **Universe Manifest** describing it all. The laptop is only a window.
Architecture planes: control plane, execution plane, storage plane, tool universe, AI Lab
Architect, resource intelligence, security (see `docs/02-architecture.md`). The manifest
plus the policy engine is the shared contract every plane uses.

## Current phase
**Phase 1 (Universe Foundation): complete** (merged in PR #1).
**Phase 2 (Execution Engine):** part 1 merged (provider interface, hardened Docker adapter,
approvals, environment lifecycle). Part 2, the **browser terminal**, is built and tested
(merged in PR #2). Part 3, **tool pack images**, merged (PR #3). Part 4, the **egress proxy**, merged (PR #4).
**Phase 3 (Persistent Universe):** step 1, the **workspace file API**, merged (PR #5); step 2, **snapshots**,
merged (PR #6); step 3, **encrypted S3 storage** (PR #7); step 4,
**export/import bundles** (PR #8); step 5, **migrations** (PR #9). Phase 3 is complete.
**Phase 4 (Resource Intelligence):** step 1, the **reaper** (idle/TTL/ephemeral), is built
(PR #10); step 2, **live quotas and rate limiting** (both merged in PR #10); step 3, **own server
over SSH and cost classes** (PR #11). Phase 4 is complete.
**Phase 6 (Visual Universe):** chosen next by Claude (the user delegated the choice); step 1,
the **web app** at `/app`, merged (PR #12); step 2, **beginner form + `./scripts/dev.sh`**
(PR #13). Real sign-in is deferred until a provider account exists to test it.
Parrot OS and BlackArch base systems added (PR #14).
**Phase 5 (AI Lab Architect):** approved by the user; step 1, **drafts from plain words**
(keyword planner by default, Claude opt-in and paid, untested with a real key) merged (PR #15).
**Phase 6 step 3:** the **remote desktop** (noVNC, VNC via `docker exec`, no open port) merged (PR #16).
**Phase 5 step 2:** the **troubleshooter** ("What's wrong?") and the architect **evaluation set** (PR #18).
**Phase 7 step 1:** getting-started guide, contributor guide, changelog, tag-triggered releases.
Kali in CI + desktop copy/paste (PR #19); ARM servers + install your own .deb (PR #20).
**Phase 6 step 4:** **real sign-in** with Supabase is built. The user connected the Supabase
connector; their existing Supabase project (free plan) is used for Auth only. A
"Cyberlab" cloud environment allows that project's host. Values are not committed.
**Phase 8 (Ready-made labs):** approved by the user (2026-11-18); step 1, lab format, one-click start,
answer checking, Labs page, two labs (PR #22); step 2, practice targets + nmap and web labs.
Step 3: 10 labs at every level + progress badges; forgot password; one-command installer
(`scripts/install.sh`). Plan: `docs/plans/ready-made-labs.md`.
**Phase 9 (Isolation):** step 1, isolation levels container/sandbox (gVisor)/microvm (Kata),
`scripts/install-isolation.sh`, Malware Analysis pack (isolated microVM only) (PR #24); step 2, full VMs
from any ISO (`vm-host`, QEMU/KVM, boot media from a link) for Predator-OS/Android-x86.
**Classroom mode** (Phase 8 step 5): classes with join codes, live roster, reset. **Shared labs**
(step 4): import/share/download lab files. **Segments + pivoting lab** (step 6). 11 labs.
Background creation with progress; Penetration Testing pack. Sign in with GitHub/Google;
free AI helper via Ollama (`openai-compatible`); storage limits; snapshot key change (PR #28).
Ready-made image `ghcr.io/szeelabs/cyberlab` (workflow `image`; `install.sh --prebuilt`,
`dev.sh --image`). Claude's own list is done; remaining
items are the user's (Cisco download, sign-up test, hosting).
Details: `docs/DEVELOPMENT_STATUS.md`.
