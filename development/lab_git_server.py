"""Serve the lab's Golden Config repositories over HTTP (SPEC 14.2, MH-1 demo).

Nautobot clones Git repositories over HTTP(S) only, and Golden Config pushes backups and intended files, so the
lab needs a Git server it can push to. This wraps `git http-backend` in a small threaded WSGI server. It runs as
the `git` service of `development/docker-compose.clab.yml`, on the compose network only, without
authentication: it holds lab data and nothing else.

On start it creates the bare repositories `backup.git`, `intended.git` and `jinja.git` under `LAB_GIT_ROOT`, and
commits the app's SR Linux snippet pack plus `lab/golden-config/jinja/` to `jinja.git` whenever they changed, so
edited snippets reach Golden Config on the next `invoke lab-up`.

Pushes must fit in one request body: git sends larger packs chunked, which the WSGI server does not read. Lab
backups are far below git's 1 MiB `http.postBuffer`.
"""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIRequestHandler, WSGIServer, make_server

ROOT = Path(os.environ.get("LAB_GIT_ROOT", "/srv/git"))
PORT = int(os.environ.get("LAB_GIT_PORT", "8080"))
REPO_ROOT = Path(__file__).resolve().parent.parent
JINJA_SEEDS = (
    REPO_ROOT / "nautobot_golden_config_extension_yang" / "catalog" / "snippets",
    REPO_ROOT / "lab" / "golden-config" / "jinja",
)
REPOSITORIES = ("backup", "intended", "jinja")
GIT = shutil.which("git") or "/usr/bin/git"
AUTHOR = ("-c", "user.name=YANG Lab", "-c", "user.email=yang-lab@example.invalid")


def _git(*args: str, cwd: Path | str | None = None) -> str:
    # Arguments are fixed here or are paths this script creates; no request data reaches the command line.
    result = subprocess.run([GIT, *args], cwd=cwd, check=True, capture_output=True, text=True)  # noqa: S603
    return result.stdout


def _create(name: str) -> Path:
    bare = ROOT / f"{name}.git"
    if not bare.exists():
        _git("init", "--bare", "--initial-branch=main", str(bare))
        _git("config", "http.receivepack", "true", cwd=bare)
        with tempfile.TemporaryDirectory() as work:
            Path(work, "README.md").write_text(f"# YANG lab {name} repository\n", encoding="utf8")
            _git("init", "--initial-branch=main", cwd=work)
            _git("add", "-A", cwd=work)
            _git(*AUTHOR, "commit", "-m", "Create repository", cwd=work)
            _git("push", str(bare), "main", cwd=work)
        print(f"Created {bare}", flush=True)
    return bare


def _sync_jinja(bare: Path) -> None:
    """Make `jinja.git` hold the files of `JINJA_SEEDS`, committing only when they changed."""
    with tempfile.TemporaryDirectory() as work:
        _git("clone", "--quiet", str(bare), work)
        for child in Path(work).iterdir():
            if child.name != ".git":
                shutil.rmtree(child) if child.is_dir() else child.unlink()
        for seed in JINJA_SEEDS:
            shutil.copytree(seed, work, dirs_exist_ok=True)
        _git("add", "-A", cwd=work)
        if _git("status", "--porcelain", cwd=work).strip():
            _git(*AUTHOR, "commit", "-m", "Sync the snippet pack and lab templates", cwd=work)
            _git("push", "origin", "main", cwd=work)
            print(f"Updated {bare}", flush=True)


def application(environ, start_response):
    """Run `git http-backend` as a CGI program for one request."""
    length = int(environ.get("CONTENT_LENGTH") or 0)
    body = environ["wsgi.input"].read(length) if length else b""
    cgi_environment = {key: value for key, value in environ.items() if key.isupper() and isinstance(value, str)}
    cgi_environment.update(
        {"GIT_PROJECT_ROOT": str(ROOT), "GIT_HTTP_EXPORT_ALL": "1", "REMOTE_USER": "lab", "PATH": os.environ["PATH"]}
    )
    # The request only reaches git through the CGI environment and stdin, as with any CGI server.
    result = subprocess.run(  # noqa: S603
        [GIT, "http-backend"], input=body, env=cgi_environment, capture_output=True, check=False
    )
    separator = b"\r\n\r\n" if b"\r\n\r\n" in result.stdout else b"\n\n"
    header_block, _, payload = result.stdout.partition(separator)
    status, headers = "200 OK", []
    for line in header_block.decode("latin-1").splitlines():
        name, _, value = line.partition(":")
        if name.lower() == "status":
            status = value.strip()
        elif name:
            headers.append((name, value.strip()))
    if result.returncode and not header_block:
        status, headers, payload = "500 Internal Server Error", [("Content-Type", "text/plain")], result.stderr
    start_response(status, headers)
    return [payload]


class _ThreadingServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True


class _QuietHandler(WSGIRequestHandler):
    def log_request(self, code="-", size="-"):
        if str(code).startswith(("4", "5")):
            super().log_request(code, size)


def main() -> int:
    """Create the repositories, sync the snippets, then serve until stopped."""
    ROOT.mkdir(parents=True, exist_ok=True)
    for name in REPOSITORIES:
        bare = _create(name)
        if name == "jinja":
            _sync_jinja(bare)
    with make_server("", PORT, application, server_class=_ThreadingServer, handler_class=_QuietHandler) as server:
        print(f"Serving {ROOT} on port {PORT}", flush=True)
        server.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
