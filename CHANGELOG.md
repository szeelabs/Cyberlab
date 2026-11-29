# Changelog

All notable changes to CyberLab. Versions follow `MAJOR.MINOR.PATCH`; while the version starts
with `0.`, anything may still change. The release workflow publishes the section whose
heading matches the pushed tag.

## [Unreleased]
### Fixed
- `./scripts/dev.sh` works where the system Python has no pip: it uses the Codespace's own
  Python if it has CyberLab, otherwise sets up a private `.venv` (installing python3-venv
  with sudo when needed).

### Added
- A ready-made CyberLab image, `ghcr.io/szeelabs/cyberlab` (amd64 and arm64), published from
  `main`: `sudo ./scripts/install.sh --prebuilt` downloads it instead of building, and
  `./scripts/dev.sh --image` runs it in a Codespace. `dev.sh` uses it by itself when Python's
  packages can't be downloaded.
- Change the snapshot encryption key safely: old keys stay readable, and
  `cyberlab snapshots rekey` moves every snapshot to the new key (and encrypts snapshots
  taken before encryption was turned on).
- Storage limits: each machine's `/workspace` is measured against its `storageGiB`; it is
  warned when full and stopped (files kept) when it goes more than 10% over.
- A free AI helper on your own server: "Describe your lab" can use Ollama (or any
  OpenAI-compatible service) with `CYBERLAB_AI_PROVIDER=openai-compatible`.
- Sign in with GitHub, Google, GitLab or Microsoft: a button appears for each provider
  turned on in your Supabase project.
- Automatic snapshots: `snapshotPolicy: on-stop` (after every stop) and `daily`, keeping
  the newest three automatic ones and never touching your own.
- Labs and machines start in the background: the page answers at once and shows each step
  ("installing the system and its tools…", "starting the machine").
- Penetration Testing tool pack (Metasploit, sqlmap, Hydra, Nikto, gobuster) for lab
  networks only, with approval.
- Network segments for labs, and an advanced pivoting lab: reach a hidden server through a
  web app's link preview (SSRF).
- Write your own labs in the web app: import a lab file (checked like the built-in labs),
  share it with everyone, download any lab's file to adapt it.
- Classroom mode: a teacher creates a class for a lab and shares a code; every student
  gets their own copy, and the teacher follows progress live and can reset a student's lab.
- Full virtual machines: boot any ISO (for example Android-x86 or Predator-OS) with
  QEMU/KVM and use its screen in the browser; the server downloads the ISO from a link
  straight into the machine. Needs KVM on the server.
- Stronger isolation per machine: `sandbox` (gVisor) and `microvm` (Kata Containers, its
  own kernel), set up with `sudo ./scripts/install-isolation.sh`. A Malware Analysis tool
  pack, allowed only in an isolated microVM.
- Six more labs, from beginner to advanced: encodings and hashes, Linux permissions,
  incident response on a web server, weak logins and leaked keys, file forensics, and a
  multi-step recon chain. The Labs page filters by level and topic and shows your progress.
- One-command install on a server: `sudo ./scripts/install.sh` (private, or public with
  HTTPS and sign-in).
- Forgot password: a reset link by email, then choose a new password in CyberLab.
- Practice targets for labs: a second machine on the lab's private network to scan and
  test, reached by its name. New labs: *Scan a network with nmap* and *Web recon: find the
  secrets*. New Network Basics tool pack (curl, wget, netcat).
- `access.terminal: false` in a manifest is now enforced.
- Ready-made labs: pick a lab, press Start, and practise with tasks, hints and instant
  answer checking; fresh answers for every run. First labs: *First steps in Linux* and
  *Log detective* (find an SSH attacker in a log). Write your own in `registry/labs/`.
- Real sign-in with Supabase: sign-in and create-account screen, automatic token refresh,
  sign out; tokens checked with the project's public keys (ES256).
- Copy and paste between your computer and the remote desktop.
- Install your own software: upload a .deb (for example Cisco Packet Tracer) and click
  Install; the machine is rebuilt with it, keeping your files. Uploads can now be up to
  2 GiB.
- ARM (arm64) servers, such as free cloud ARM machines: Ubuntu, Debian, Kali and Parrot OS
  are built and tested on ARM in CI; systems that can't run on the server's processor are
  shown as unavailable and refused with a clear message.
- Kali is built and tested in CI like the other systems (all tool packs and the desktop);
  the detection-engineering pack (Suricata, YARA) is now offered on Kali.

### Fixed
- Leaving a terminal or desktop while it was closing could leave the machine-side process
  running and the session unaudited; teardown now always completes.

## [0.1.0] - not released yet
The first version. Everything below is built and tested; `docs/DEVELOPMENT_STATUS.md` lists
exactly how, and what does not work yet.

### Machines
- Hardened Linux machines (Ubuntu 24.04, Debian 12, Kali, Parrot OS, BlackArch) on Docker,
  locally or on your own server over SSH, with tool packs for network analysis, web
  application security, forensics, cryptography, OSINT/DNS, vulnerability assessment and
  detection engineering.
- Browser terminal and remote desktop, both with single-use tickets and no open ports.
- Isolated lab networks by default; full internet only after approval; allow-listed
  websites through an egress proxy.
- Workspace files, integrity-checked snapshots (optionally on S3 with client-side
  encryption), and portable export/import bundles.
- Resource limits: quotas, rate limits, idle stop, time limits and throwaway machines.

### Web app
- Dashboard, workspaces, tool universe, beginner form, manifest editor with live checks.
- "Describe your lab": plain words to a draft lab (free built-in planner; Claude optional
  and paid), refusing attacks on real systems.
- "What's wrong?": plain-language troubleshooting for every machine.

### Project
- Universe Manifest `cyberlab.dev/v1alpha1` with a JSON Schema, policy engine, audit log,
  database migrations, CLI, CI on every change, and an evaluation set for lab drafts.
