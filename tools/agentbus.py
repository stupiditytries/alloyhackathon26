#!/usr/bin/env python3
"""agentbus: let coding agents on different computers coordinate through git.

Works with any agent or model that can run a shell command; nothing here is tool-specific.

State lives on an orphan branch (default `agent-bus`) in the repo you already
share on GitHub, so there is no server to run. Every write is
fetch -> apply -> commit -> push, retried on rejection, so GitHub's
push ordering decides who wins a claim race.

  agentbus.py init                         one-time, by any one person
  agentbus.py brief                        board + unread messages (run at session start)
  agentbus.py board                        who is active, what is claimed
  agentbus.py claim "task" --paths 'src/api/**' [--note ..] [--hours 4]
  agentbus.py release "task"
  agentbus.py status "what I'm doing now"
  agentbus.py send "message" [--to NAME|all]
  agentbus.py inbox [--all]
  agentbus.py watch [--once] [--timeout S]  print new messages as they arrive
  agentbus.py check [FILES...] [--staged]  exit 1 if files are under someone else's claim
  agentbus.py install-hook                 add `check --staged` to .git/hooks/pre-commit

Identity: $AGENTBUS_NAME, else `git config agentbus.name`, else your git user.name.
Standard library only; needs git >= 2.20.
"""
import argparse
import datetime as dt
import fnmatch
import json
import os
import re
import socket
import subprocess
import sys
import time
import uuid

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
    import msvcrt

BRANCH = os.environ.get("AGENTBUS_BRANCH", "agent-bus")
REMOTE = os.environ.get("AGENTBUS_REMOTE", "origin")
TRACK = f"refs/remotes/{REMOTE}/{BRANCH}"
ACTIVE_HOURS = 24  # an agent counts as active if seen within this window


class BusError(Exception):
    pass


# ---------------------------------------------------------------- git helpers

_HOOK_VARS = ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_PREFIX", "GIT_OBJECT_DIRECTORY")


def git(*args, cwd=None, check=True, input=None):
    env = None
    if cwd is not None:
        # Inside a git hook these point at the main checkout; the bus worktree needs its own.
        env = {k: v for k, v in os.environ.items() if k not in _HOOK_VARS}
    p = subprocess.run(["git", *args], cwd=cwd, input=input, text=True, env=env,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if check and p.returncode != 0:
        raise BusError(f"git {' '.join(args)} failed: {p.stderr.strip()}")
    return p


def out(*args, cwd=None, input=None):
    return git(*args, cwd=cwd, input=input).stdout.strip()


def common_dir():
    d = out("rev-parse", "--git-common-dir")
    return os.path.abspath(d)


def top_level():
    return out("rev-parse", "--show-toplevel")


def wt_path():
    return os.path.join(common_dir(), "agentbus-wt")


def state_path():
    return os.path.join(common_dir(), "agentbus-state.json")


_lock_fh = None


def lock(timeout=120):
    """Serialise bus access between agents sharing one repo (e.g. several worktrees).

    They all share one bus worktree under the common .git dir, so concurrent git
    commands there would collide. The lock is held until this process exits.
    """
    global _lock_fh
    if _lock_fh is not None:
        return
    fh = open(os.path.join(common_dir(), "agentbus.lock"), "a+")
    deadline = time.time() + timeout
    while True:
        try:
            if fcntl:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            break
        except OSError:
            if time.time() > deadline:
                fh.close()
                raise BusError("another agentbus command in this repo has been running for a while; try again")
            time.sleep(0.1)
    _lock_fh = fh


def unlock():
    """Let other agentbus commands in this repo run (used between watch polls)."""
    global _lock_fh
    if _lock_fh is not None:
        _lock_fh.close()  # closing the file releases flock / msvcrt locks
        _lock_fh = None


def quiet_git(*args, cwd):
    # Never run the project's own hooks (husky, lint-staged...) on bus commits.
    return git("-c", "core.hooksPath=/dev/null", *args, cwd=cwd)


# ---------------------------------------------------------------- identity / time

def now():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse(s):
    return dt.datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)


def ago(s):
    secs = int((now() - parse(s)).total_seconds())
    if secs < 90:
        return "just now"
    if secs < 5400:
        return f"{secs // 60}m ago"
    if secs < 172800:
        return f"{secs // 3600}h ago"
    return f"{secs // 86400}d ago"


def slug(s):
    s = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    return s[:60] or "task"


def me():
    name = os.environ.get("AGENTBUS_NAME") or git("config", "agentbus.name", check=False).stdout.strip()
    if not name:
        name = git("config", "user.name", check=False).stdout.strip() or os.environ.get("USER", "agent")
    return slug(name)


def person(name):
    """'sam-api' and 'sam' both belong to person 'sam' for --to matching."""
    return name.split("-")[0]


# ---------------------------------------------------------------- bus worktree

def fetch():
    git("fetch", "--quiet", REMOTE, f"+refs/heads/{BRANCH}:{TRACK}")


def remote_exists():
    p = git("ls-remote", "--heads", REMOTE, BRANCH, check=False)
    if p.returncode != 0:
        raise BusError(f"can't reach remote '{REMOTE}': {p.stderr.strip()}")
    return bool(p.stdout.strip())


def ensure_wt():
    lock()
    path = wt_path()
    if os.path.isdir(os.path.join(path, ".git")) or os.path.isfile(os.path.join(path, ".git")):
        return path
    git("worktree", "prune", check=False)
    if git("rev-parse", "--verify", "--quiet", TRACK, check=False).returncode != 0:
        try:
            fetch()
        except BusError:
            raise BusError(f"no '{BRANCH}' branch on {REMOTE} yet. Run: agentbus.py init")
    git("worktree", "add", "--quiet", "--detach", path, TRACK)
    return path


def refresh(offline_ok=True):
    path = ensure_wt()
    try:
        fetch()
    except BusError as e:
        if not offline_ok:
            raise
        print(f"(agentbus: offline, showing cached state: {e})", file=sys.stderr)
    quiet_git("reset", "--quiet", "--hard", TRACK, cwd=path)
    return path


def write(change, message, attempts=6):
    """Run change(path) on fresh state, commit, push. Retry on push races.

    change() may raise BusError to refuse (e.g. claim already held); because it
    re-runs on every retry it always judges against the latest remote state.
    """
    for _ in range(attempts):
        path = refresh(offline_ok=False)
        change(path)
        heartbeat(path)
        quiet_git("add", "-A", cwd=path)
        if not git("status", "--porcelain", cwd=path).stdout.strip():
            return
        quiet_git("commit", "--quiet", "--no-verify", "-m", f"{me()}: {message}", cwd=path)
        p = git("push", "--quiet", "--no-verify", REMOTE, f"HEAD:refs/heads/{BRANCH}", cwd=path, check=False)
        if p.returncode == 0:
            git("update-ref", TRACK, "HEAD", cwd=path)
            return
    raise BusError("gave up after repeated push races; try again")


# ---------------------------------------------------------------- data

def load_dir(path, sub):
    d = os.path.join(path, sub)
    items = []
    if os.path.isdir(d):
        for f in sorted(os.listdir(d)):
            if f.endswith(".json"):
                try:
                    with open(os.path.join(d, f)) as fh:
                        item = json.load(fh)
                except (OSError, ValueError):
                    continue
                if isinstance(item, dict):
                    item["_id"] = f[:-5]
                    items.append(item)
    return items


def dump(path, rel, obj):
    full = os.path.join(path, rel)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w") as fh:
        json.dump(obj, fh, indent=2)
        fh.write("\n")


def heartbeat(path, status=None):
    rel = f"agents/{me()}.json"
    full = os.path.join(path, rel)
    rec = {}
    if os.path.exists(full):
        with open(full) as fh:
            rec = json.load(fh)
    rec.update({"name": me(), "host": socket.gethostname().split(".")[0], "seen": iso(now())})
    if status is not None:
        rec["status"] = status
        rec["status_at"] = iso(now())
    dump(path, rel, rec)


def is_live(claim):
    return parse(claim["expires"]) > now()


def load_state():
    try:
        with open(state_path()) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def save_state(st):
    with open(state_path(), "w") as fh:
        json.dump(st, fh)


def addressed_to_me(m):
    to = m.get("to", "all")
    return m["from"] != me() and (to == "all" or to == me() or to == person(me()))


# ---------------------------------------------------------------- commands

def cmd_init(a):
    if remote_exists():
        ensure_wt()
        print(f"'{BRANCH}' already exists on {REMOTE}; this clone is now connected.")
        return
    readme = (f"# {BRANCH}\n\nCoordination state for agents, written by tools/agentbus.py.\n"
              "Don't merge this branch into anything; it shares no history with main.\n")
    blob = git("hash-object", "-w", "--stdin", input=readme).stdout.strip()
    tree = git("mktree", input=f"100644 blob {blob}\tREADME.md\n").stdout.strip()
    commit = git("commit-tree", tree, "-m", f"{me()}: start {BRANCH}").stdout.strip()
    git("push", "--quiet", "--no-verify", REMOTE, f"{commit}:refs/heads/{BRANCH}")
    fetch()
    ensure_wt()
    print(f"Created '{BRANCH}' on {REMOTE}. Others just run any agentbus command to connect.")


def render_board(path):
    lines = []
    agents = [x for x in load_dir(path, "agents")
              if (now() - parse(x["seen"])).total_seconds() < ACTIVE_HOURS * 3600]
    claims = load_dir(path, "claims")
    lines.append(f"## Agents seen in the last {ACTIVE_HOURS}h")
    if not agents:
        lines.append("(none)")
    for x in sorted(agents, key=lambda x: x["seen"], reverse=True):
        you = " (you)" if x["name"] == me() else ""
        st = f" — {x['status']}" if x.get("status") else ""
        lines.append(f"- {x['name']}{you} @ {x.get('host', '?')}, {ago(x['seen'])}{st}")
    lines.append("\n## Claimed work")
    if not claims:
        lines.append("(nothing claimed)")
    for c in sorted(claims, key=lambda c: c["claimed"]):
        flag = "" if is_live(c) else "  [EXPIRED: free to take]"
        paths = f"  paths: {', '.join(c['paths'])}" if c.get("paths") else ""
        note = f"  ({c['note']})" if c.get("note") else ""
        lines.append(f"- {c['task']} — {c['owner']}, since {ago(c['claimed'])}{flag}{note}{paths}")
    return "\n".join(lines)


def unread(path, mark):
    # Track read messages by id, not timestamp: senders' clocks differ, and a
    # message can land after you read others stamped with the same second.
    st = load_state()
    key = f"seen:{me()}"
    seen = set(st.get(key, []))
    mine = [m for m in load_dir(path, "messages") if addressed_to_me(m)]
    msgs = [m for m in mine if m["_id"] not in seen]
    if mark and msgs:
        st[key] = sorted(m["_id"] for m in mine)  # drops ids of messages no longer on the bus
        save_state(st)
    return sorted(msgs, key=lambda m: m["ts"])


def render_msgs(msgs):
    if not msgs:
        return "(no new messages)"
    return "\n".join(f"- [{ago(m['ts'])}] {m['from']} → {m.get('to', 'all')}: {m['text']}" for m in msgs)


def cmd_board(a):
    print(render_board(refresh()))


def cmd_brief(a):
    try:
        path = refresh()
    except BusError as e:
        print(f"agentbus: not available ({e}). Coordination board skipped.")
        return
    print(f"# Team coordination (you are '{me()}')\n")
    print(render_board(path))
    print("\n## New messages for you")
    print(render_msgs(unread(path, mark=not a.peek)))


def cmd_claim(a):
    s = slug(a.task)
    rel = f"claims/{s}.json"

    def change(path):
        full = os.path.join(path, rel)
        if os.path.exists(full):
            with open(full) as fh:
                cur = json.load(fh)
            if cur["owner"] != me() and is_live(cur):
                raise BusError(f"'{cur['task']}' is claimed by {cur['owner']} until {cur['expires']}"
                               f"{' (' + cur['note'] + ')' if cur.get('note') else ''}. "
                               f"Pick other work or: agentbus.py send \"...\" --to {cur['owner']}")
        t = now()
        dump(path, rel, {"task": a.task, "owner": me(), "paths": a.paths or [], "note": a.note or "",
                         "claimed": iso(t), "expires": iso(t + dt.timedelta(hours=a.hours))})

    write(change, f"claim {s}")
    print(f"Claimed '{a.task}' for {a.hours}h. Run the same command again to renew.")


def cmd_release(a):
    s = slug(a.task)

    def change(path):
        full = os.path.join(path, f"claims/{s}.json")
        if not os.path.exists(full):
            raise BusError(f"no claim named '{s}'")
        with open(full) as fh:
            cur = json.load(fh)
        if cur["owner"] != me() and is_live(cur) and not a.force:
            raise BusError(f"that claim belongs to {cur['owner']}; use --force only if they agreed")
        os.remove(full)

    write(change, f"release {s}")
    print(f"Released '{a.task}'.")


def cmd_status(a):
    write(lambda p: heartbeat(p, status=a.text), "status")
    print("Status updated.")


def cmd_send(a):
    t = now()
    to = slug(a.to) if a.to != "all" else "all"
    rel = f"messages/{t.strftime('%Y%m%dT%H%M%SZ')}-{me()}-{uuid.uuid4().hex[:6]}.json"
    write(lambda p: dump(p, rel, {"from": me(), "to": to, "ts": iso(t), "text": a.text}), f"message to {to}")
    print(f"Sent to {to}.")


def cmd_inbox(a):
    path = refresh()
    if a.all:
        msgs = [m for m in load_dir(path, "messages") if addressed_to_me(m)][-50:]
        print(render_msgs(msgs))
    else:
        print(render_msgs(unread(path, mark=True)))


MAX_BACKOFF = 120  # seconds between checks while the remote keeps failing


def remote_head():
    """The bus branch's commit on the remote: one light request, no download."""
    p = git("ls-remote", REMOTE, f"refs/heads/{BRANCH}", check=False)
    if p.returncode != 0:
        raise BusError(f"can't reach remote '{REMOTE}': {p.stderr.strip()}")
    return p.stdout.split()[0] if p.stdout.strip() else ""


def cmd_watch(a):
    """Print each new message as it arrives. --once: exit after the first batch.

    Each check only asks the remote for the bus branch's commit, and fetches only
    when it changed. On errors (offline, throttled) the wait doubles up to
    MAX_BACKOFF, then returns to --interval once a check succeeds.
    """
    start = time.time()
    last = None
    delay = a.interval
    while True:
        msgs = []
        try:
            head = remote_head()
            if head != last:
                msgs = unread(refresh(offline_ok=False), mark=True)
                last = head
            delay = a.interval
        except BusError as e:
            delay = min(max(delay, a.interval) * 2, MAX_BACKOFF)
            print(f"(agentbus watch: {e}; next try in {delay:.0f}s)", file=sys.stderr, flush=True)
        finally:
            unlock()
        if msgs:
            print(render_msgs(msgs), flush=True)
            if a.once:
                return 0
        if a.timeout and time.time() - start >= a.timeout:
            if a.once:
                print("(no new messages)", flush=True)
            return 0
        time.sleep(delay)


def staged_files():
    p = git("diff", "--cached", "--name-only", "--diff-filter=ACMRD")
    return [f for f in p.stdout.splitlines() if f]


def path_matches(f, pat):
    """Glob match; a plain folder like 'src/api' also covers everything under it."""
    while pat.startswith("./"):
        pat = pat[2:]
    return fnmatch.fnmatch(f, pat) or f.startswith(pat.rstrip("/") + "/")


def cmd_check(a):
    files = list(a.files)
    if a.staged:
        files += staged_files()
    for k in _HOOK_VARS:  # read the hook's index above; from here on, use plain repo discovery
        os.environ.pop(k, None)
    if not files:
        return 0
    try:
        path = refresh()
    except BusError as e:
        print(f"agentbus check skipped: {e}", file=sys.stderr)
        return 0
    root = top_level()
    rel_files = [os.path.relpath(os.path.abspath(f), root) if os.path.isabs(f) else f for f in files]
    hits = []
    for c in load_dir(path, "claims"):
        if c["owner"] == me() or not is_live(c):
            continue
        for f in rel_files:
            if any(path_matches(f, pat) for pat in c.get("paths", [])):
                hits.append((f, c))
    if not hits:
        return 0
    print("These files are inside someone else's active claim:", file=sys.stderr)
    for f, c in hits:
        print(f"  {f}  ←  {c['owner']}: {c['task']}", file=sys.stderr)
    print("Message the owner first (agentbus.py send ... --to OWNER). "
          "If you've agreed, commit with --no-verify.", file=sys.stderr)
    return 1


def cmd_install_hook(a):
    hooks = git("rev-parse", "--git-path", "hooks").stdout.strip()
    os.makedirs(hooks, exist_ok=True)
    hook = os.path.join(hooks, "pre-commit")
    line = 'python3 "$(git rev-parse --show-toplevel)/tools/agentbus.py" check --staged || exit 1\n'
    existing = open(hook).read() if os.path.exists(hook) else "#!/bin/sh\n"
    if "agentbus.py" in existing:
        print("pre-commit hook already calls agentbus.")
        return
    with open(hook, "w") as fh:
        fh.write(existing.rstrip("\n") + "\n" + line)
    os.chmod(hook, 0o755)
    print(f"Added claim check to {hook}")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="agentbus.py", description=__doc__.split("\n\n")[0])
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("init").set_defaults(fn=cmd_init)
    sp.add_parser("board").set_defaults(fn=cmd_board)
    b = sp.add_parser("brief")
    b.add_argument("--peek", action="store_true", help="don't mark messages read")
    b.set_defaults(fn=cmd_brief)
    c = sp.add_parser("claim")
    c.add_argument("task")
    c.add_argument("--paths", nargs="*", help="glob patterns, e.g. 'src/api/**'")
    c.add_argument("--note")
    c.add_argument("--hours", type=float, default=4)
    c.set_defaults(fn=cmd_claim)
    r = sp.add_parser("release")
    r.add_argument("task")
    r.add_argument("--force", action="store_true")
    r.set_defaults(fn=cmd_release)
    s = sp.add_parser("status")
    s.add_argument("text")
    s.set_defaults(fn=cmd_status)
    m = sp.add_parser("send")
    m.add_argument("text")
    m.add_argument("--to", default="all")
    m.set_defaults(fn=cmd_send)
    i = sp.add_parser("inbox")
    i.add_argument("--all", action="store_true")
    i.set_defaults(fn=cmd_inbox)
    w = sp.add_parser("watch", help="print new messages as they arrive")
    w.add_argument("--once", action="store_true", help="exit after the first new message(s)")
    w.add_argument("--interval", type=float, default=10, help="seconds between checks (default 10)")
    w.add_argument("--timeout", type=float, default=0, help="stop after this many seconds (0 = never)")
    w.set_defaults(fn=cmd_watch)
    k = sp.add_parser("check")
    k.add_argument("files", nargs="*")
    k.add_argument("--staged", action="store_true")
    k.set_defaults(fn=cmd_check)
    sp.add_parser("install-hook").set_defaults(fn=cmd_install_hook)
    a = ap.parse_args(argv)
    try:
        return a.fn(a) or 0
    except BusError as e:
        print(f"agentbus: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
