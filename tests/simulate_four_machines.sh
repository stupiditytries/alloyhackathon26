#!/usr/bin/env bash
# Simulates four people's computers sharing one remote, then exercises agentbus.
# Usage: bash tests/simulate_four_machines.sh   (from the kit root). Needs git + python3.
# Uses a throwaway git config so your personal git settings (signing, push.negotiate...) don't interfere.
set -u
KIT="$(cd "$(dirname "$0")/.." && pwd)"
T="$(mktemp -d)"
export GIT_CONFIG_GLOBAL="$T/gitconfig" GIT_CONFIG_NOSYSTEM=1
git config --global init.defaultBranch main
AB="python3 tools/agentbus.py"
pass=0; fail=0
ok()  { echo "PASS  $1"; pass=$((pass+1)); }
bad() { echo "FAIL  $1"; fail=$((fail+1)); }

git init -q --bare "$T/remote.git"
git init -q "$T/seed"; cd "$T/seed"
git config user.name seed; git config user.email seed@example.com
mkdir -p src/api src/web tools; echo a > src/api/a.py; echo w > src/web/w.ts
cp "$KIT/tools/agentbus.py" tools/
git add -A; git commit -qm init; git remote add origin "$T/remote.git"; git push -q origin main
for p in alex sam priya jordan; do
  git clone -q "$T/remote.git" "$T/$p"
  git -C "$T/$p" config user.name "$p"; git -C "$T/$p" config user.email "$p@example.com"
done

cd "$T/alex"
$AB brief | grep -q "not available" && ok "brief degrades gracefully before init" || bad "brief before init"
$AB init >/dev/null && ok "init creates agent-bus branch" || bad "init"

# A project hook that would fail if bus commits ran it
printf '#!/bin/sh\nexit 1\n' > "$T/sam/.git/hooks/pre-commit"; chmod +x "$T/sam/.git/hooks/pre-commit"
cd "$T/sam";   $AB claim "Auth API refactor" --paths 'src/api/**' >/dev/null && ok "claim (project hooks bypassed)" || bad "claim"
cd "$T/priya"; $AB claim "auth api refactor" 2>/dev/null && bad "duplicate claim refused" || ok "duplicate claim refused"
cd "$T/sam";   $AB send "Renamed /login to /session" --to priya >/dev/null
cd "$T/jordan";$AB send "Bumping node to 22" >/dev/null
cd "$T/priya"; out="$($AB brief)"
echo "$out" | grep -q "Renamed /login" && echo "$out" | grep -q "Bumping node" && ok "direct + broadcast messages delivered" || bad "messages"
$AB brief | grep -q "(no new messages)" && ok "messages marked read" || bad "mark read"

for p in alex sam priya jordan; do (cd "$T/$p" && $AB claim "DB migration" >/dev/null 2>&1; echo $? > "$T/race-$p") & done; wait
winners=$(cat "$T"/race-* | grep -c '^0$')
[ "$winners" = 1 ] && ok "4-way race: exactly one winner" || bad "race winners=$winners"

cd "$T/alex";  $AB claim "Flaky test" --hours 0.0001 >/dev/null; sleep 2
cd "$T/jordan";$AB claim "Flaky test" >/dev/null && ok "expired claim can be taken" || bad "expiry"
cd "$T/alex";  $AB release "Auth API refactor" 2>/dev/null && bad "non-owner release refused" || ok "non-owner release refused"
cd "$T/priya"; $AB send "thanks" --to sam >/dev/null
cd "$T/sam";   AGENTBUS_NAME=sam-web $AB inbox | grep -q thanks && ok "sam-web receives messages to sam" || bad "name prefix"

cd "$T/jordan"; $AB install-hook >/dev/null
echo y >> src/api/a.py; git add -A
git commit -qm "touch api" 2>/dev/null && bad "pre-commit blocks claimed files" || ok "pre-commit blocks claimed files"
git reset -q --hard; mkdir -p docs; echo d > docs/x.md; git add -A
git commit -qm docs 2>/dev/null && ok "pre-commit allows unclaimed files" || bad "unclaimed commit"
[ -z "$(git status --porcelain)" ] && ok "main checkout untouched by bus" || bad "dirty checkout"

# Two agents in one repo (main checkout + a git worktree) share one bus worktree.
cd "$T/sam"; git worktree add -q "$T/sam-wt2" -b sam/two
before=$(cd "$T/alex" && git fetch -q origin agent-bus && git ls-tree --name-only origin/agent-bus messages/ | wc -l)
for i in 1 2 3 4 5; do
  (cd "$T/sam"     && AGENTBUS_NAME=sam-api $AB send "api $i" >/dev/null 2>&1) &
  (cd "$T/sam-wt2" && AGENTBUS_NAME=sam-web $AB send "web $i" >/dev/null 2>&1) &
done; wait
after=$(cd "$T/alex" && git fetch -q origin agent-bus && git ls-tree --name-only origin/agent-bus messages/ | wc -l)
[ $((after - before)) = 10 ] && ok "concurrent agents in one repo lose no messages" || bad "same-repo concurrency: $((after - before))/10 sent"

# A message stamped earlier than ones already read (sender's clock behind) still arrives.
cd "$T/jordan"; $AB brief >/dev/null
cd "$T/alex"; $AB send "late clock" --to jordan >/dev/null
f=$(cd "$T/alex/.git/agentbus-wt" && ls messages | grep -- '-alex-' | tail -1)
(cd "$T/alex/.git/agentbus-wt" && python3 - "messages/$f" <<'PY'
import json, sys; p = sys.argv[1]; m = json.load(open(p)); m["ts"] = "2000-01-01T00:00:00Z"; json.dump(m, open(p, "w"))
PY
git -c core.hooksPath=/dev/null commit -qam skew && git push -q origin HEAD:refs/heads/agent-bus)
cd "$T/jordan"; $AB inbox | grep -q "late clock" && ok "message with a skewed clock still delivered" || bad "clock skew"

# A plain folder path in a claim covers the files under it.
cd "$T/priya"; $AB claim "Web cleanup" --paths src/web >/dev/null
cd "$T/jordan"; $AB check src/web/w.ts 2>/dev/null && bad "folder claim covers files" || ok "folder claim covers files"

# watch: a background watcher must not block other bus commands in the same repo,
# and --once returns as soon as a message arrives.
cd "$T/alex"; AGENTBUS_NAME=alex-stream $AB inbox >/dev/null; AGENTBUS_NAME=alex-once $AB inbox >/dev/null
AGENTBUS_NAME=alex-stream $AB watch --interval 1 --timeout 60 > "$T/watch-stream" 2>/dev/null & wpid=$!
AGENTBUS_NAME=alex-once $AB watch --once --interval 1 --timeout 60 > "$T/watch-once" 2>/dev/null & opid=$!
sleep 2
s=$(date +%s); $AB status "busy while watching" >/dev/null; e=$(date +%s)
[ $((e - s)) -lt 15 ] && ok "watcher doesn't block other commands in its repo" || bad "watch blocks for $((e - s))s"
cd "$T/sam"; $AB send "watch me" --to alex >/dev/null
for i in $(seq 1 20); do grep -q "watch me" "$T/watch-stream" && break; sleep 1; done
grep -q "watch me" "$T/watch-stream" && ok "watch prints new messages" || bad "watch stream"
for i in $(seq 1 20); do kill -0 $opid 2>/dev/null || break; sleep 1; done
kill -0 $opid 2>/dev/null && { bad "watch --once returns"; kill $opid; } || { grep -q "watch me" "$T/watch-once" && ok "watch --once returns with the message" || bad "watch --once output"; }
kill $wpid 2>/dev/null; wait 2>/dev/null

# watch backs off instead of crashing when the remote can't be reached.
cd "$T/jordan"; AGENTBUS_REMOTE=nowhere $AB watch --interval 1 --timeout 5 >/dev/null 2>"$T/watch-err"; rc=$?
[ $rc = 0 ] && grep -q "next try in 2s" "$T/watch-err" && grep -q "next try in 4s" "$T/watch-err" \
  && ok "watch backs off when the remote is unreachable" || bad "watch backoff (rc=$rc): $(head -c 200 "$T/watch-err")"

echo; echo "$pass passed, $fail failed   (scratch dir: $T)"
[ "$fail" = 0 ]
