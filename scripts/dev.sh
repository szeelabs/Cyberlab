#!/usr/bin/env bash
# Start CyberLab for development with one command: installs what's missing, builds the web
# app if needed, and runs the server on http://127.0.0.1:8000/app/
#
#   ./scripts/dev.sh            # start
#   ./scripts/dev.sh --rebuild  # rebuild the web app first
#   ./scripts/dev.sh --image    # run the ready-made image (ghcr.io/szeelabs/cyberlab) with
#                               # Docker: no Python or Node.js downloads at all
#
# If Python's packages can't be downloaded and Docker works, it uses the ready-made image.
#
# Development mode has NO sign-in: anyone who can reach the server is the owner. That's why
# it only listens on 127.0.0.1 (this machine). In a Codespace, the port is forwarded to you
# privately through your GitHub login.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PORT="${PORT:-8000}"
REBUILD=0
USE_IMAGE=0
case "${1:-}" in
  --rebuild) REBUILD=1 ;;
  --image) USE_IMAGE=1 ;;
  "") ;;
  *) echo "unknown option: $1 (use --rebuild or --image)" >&2; exit 2 ;;
esac
DEV_IMAGE="${CYBERLAB_DEV_IMAGE:-ghcr.io/szeelabs/cyberlab:main}"

say() { printf '\033[1;32m==>\033[0m %s\n' "$*"; }

# The ready-made image: CyberLab without installing anything here. Lab machines run on this
# machine's Docker. Listens on 127.0.0.1 only (no sign-in in development mode).
run_image() {
  say "Downloading the ready-made CyberLab image ($DEV_IMAGE)"
  if ! docker pull -q "$DEV_IMAGE" >/dev/null 2>&1 \
    && ! docker image inspect "$DEV_IMAGE" >/dev/null 2>&1; then  # an earlier download is fine too
    echo "Could not download $DEV_IMAGE either. Check the internet connection, or restart" >&2
    echo "the Codespace (github.com/codespaces: ... > Stop codespace, then open it again)." >&2
    exit 1
  fi
  docker rm -f cyberlab-dev >/dev/null 2>&1 || true
  say "CyberLab is starting: open http://127.0.0.1:$PORT/app/  (Ctrl+C to stop)"
  exec docker run --rm --name cyberlab-dev -p "127.0.0.1:$PORT:8000" \
    -e CYBERLAB_ENVIRONMENT=development -e CYBERLAB_AUTH_MODE=dev \
    -v /var/run/docker.sock:/var/run/docker.sock -v cyberlab-dev-data:/data \
    --security-opt no-new-privileges "$DEV_IMAGE"
}

if [[ $USE_IMAGE == 1 ]]; then
  docker info >/dev/null 2>&1 || { echo "--image needs Docker, and Docker isn't running here." >&2; exit 1; }
  run_image
fi

# Python: use one that already has CyberLab, else a private environment in .venv (works
# even where the system Python has no pip, e.g. Debian/Ubuntu without python3-pip).
PY=python3
# A Python that already has CyberLab (e.g. the Codespace's own, set up when it was created).
for cand in python3 /usr/local/python/current/bin/python3 /usr/local/bin/python3; do
  if command -v "$cand" >/dev/null 2>&1 && "$cand" -c 'import cyberlab, uvicorn' 2>/dev/null; then
    PY="$cand"
    break
  fi
done
if [[ "$PY" == python3 ]] && ! command -v python3 >/dev/null 2>&1; then
  echo "Python 3.11 or newer is needed: sudo apt-get install -y python3 python3-venv" >&2
  exit 1
fi
if [[ "$PY" == python3 ]] && ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
  echo "CyberLab needs Python 3.11 or newer; this is $(python3 --version)." >&2
  exit 1
fi
if ! "$PY" -c 'import cyberlab, uvicorn' 2>/dev/null; then
  VENV="$ROOT/.venv"
  if [[ ! -x "$VENV/bin/python" ]] || ! "$VENV/bin/python" -m pip --version >/dev/null 2>&1; then
    rm -rf "$VENV"
    if ! python3 -m venv "$VENV" >/dev/null 2>&1; then
      rm -rf "$VENV"
      if command -v apt-get >/dev/null 2>&1 && sudo -n true 2>/dev/null; then
        say "Installing Python's environment tool (python3-venv)"
        sudo apt-get update -qq
        sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3-venv python3-pip >/dev/null
        python3 -m venv "$VENV"
      else
        echo "Python can't create environments here. Run: sudo apt-get install -y python3-venv" >&2
        exit 1
      fi
    fi
  fi
  PY="$VENV/bin/python"
  if ! "$PY" -c 'import cyberlab, uvicorn' 2>/dev/null; then
    say "Installing the CyberLab backend (Python, about a minute the first time)"
    # Slow networks: wait longer than pip's 15 s and retry more before giving up.
    export PIP_DEFAULT_TIMEOUT="${PIP_DEFAULT_TIMEOUT:-60}" PIP_RETRIES="${PIP_RETRIES:-10}"
    "$PY" -m pip install --quiet --upgrade pip || true  # the bundled pip also works
    if ! "$PY" -m pip install --quiet -e "$ROOT/backend"; then
      if docker info >/dev/null 2>&1; then
        echo >&2
        echo "Python's packages couldn't be downloaded; trying the ready-made image instead." >&2
        run_image
      fi
      echo >&2
      echo "Could not download CyberLab's Python packages (pypi.org didn't answer in time)." >&2
      echo "Check the connection:  curl -sS -m 30 -o /dev/null -w '%{http_code}\\n' https://pypi.org/simple/pip/" >&2
      echo "Then try again with more patience:  PIP_DEFAULT_TIMEOUT=120 ./scripts/dev.sh" >&2
      exit 1
    fi
  fi
fi

if [[ $REBUILD == 1 || ! -f "$ROOT/frontend/dist/index.html" ]]; then
  if ! command -v npm >/dev/null 2>&1; then
    echo "npm is needed to build the web app (Node.js 20+). The API will still run." >&2
  else
    say "Building the web app"
    (cd "$ROOT/frontend" && npm ci --no-audit --no-fund && npm run build)
  fi
fi

if docker info >/dev/null 2>&1; then
  PROVIDER=docker
else
  PROVIDER=none
  say "Docker isn't reachable: environments will show NOT CONNECTED (everything else works)"
fi

mkdir -p "$ROOT/cyberlab-data"
export CYBERLAB_ENVIRONMENT="${CYBERLAB_ENVIRONMENT:-development}"
export CYBERLAB_AUTH_MODE="${CYBERLAB_AUTH_MODE:-dev}"
export CYBERLAB_EXECUTION_PROVIDER="${CYBERLAB_EXECUTION_PROVIDER:-$PROVIDER}"
export CYBERLAB_DATABASE_URL="${CYBERLAB_DATABASE_URL:-sqlite:///$ROOT/cyberlab-data/cyberlab.db}"
export CYBERLAB_SNAPSHOT_DIR="${CYBERLAB_SNAPSHOT_DIR:-$ROOT/cyberlab-data/snapshots}"

say "CyberLab is starting: open http://127.0.0.1:$PORT/app/  (Ctrl+C to stop)"
cd "$ROOT/backend"
exec "$PY" -m uvicorn --factory cyberlab.main:app_factory --host 127.0.0.1 --port "$PORT"
