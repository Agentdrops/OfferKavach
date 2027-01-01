#!/usr/bin/env bash
# End-to-end smoke test of the local stack, fully offline (fake provider, demo model, console
# email). Starts its own copy of the stack on spare ports, walks the real flow through the
# dashboard's routes, and removes everything afterwards.
#
#   upload a sheet -> monitors set up -> simulated change -> alert with evidence
#   -> approve -> exactly one email -> second decision refused
set -euo pipefail
cd "$(dirname "$0")/.."

export POSTGRES_PORT="${SMOKE_POSTGRES_PORT:-55441}" SQS_PORT="${SMOKE_SQS_PORT:-59325}"
export API_PORT="${SMOKE_API_PORT:-58001}" FRONTEND_PORT="${SMOKE_FRONTEND_PORT:-53001}"
export AGENT_MODEL=demo WEB_PROVIDER=fake
COMPOSE=(docker compose -p offerkavach-smoke)
WEB="http://localhost:${FRONTEND_PORT}"
TMP="$(mktemp -d)"
JAR="$TMP/cookies"
PASSWORD="smoke-test-password"

cleanup() {
  status=$?
  if [ "$status" -ne 0 ]; then
    echo "--- smoke test FAILED; last worker and api logs:" >&2
    "${COMPOSE[@]}" logs --tail 40 worker api >&2 || true
  fi
  "${COMPOSE[@]}" down --volumes >/dev/null 2>&1 || true
  rm -rf "$TMP"
  exit "$status"
}
trap cleanup EXIT

step() { echo "==> $*"; }
fail() { echo "FAIL: $*" >&2; exit 1; }
post() { curl -sS -b "$JAR" -H "Origin: $WEB" -H 'Content-Type: application/json' "$@"; }
field() { python3 -c "import sys,json; d=json.load(sys.stdin); print(eval(sys.argv[1], {'d': d}))" "$1"; }
# wait_for <seconds> <description> <command...>: retry until the command succeeds.
wait_for() {
  local seconds=$1 what=$2; shift 2
  for _ in $(seq "$seconds"); do "$@" >/dev/null 2>&1 && return 0; sleep 1; done
  fail "timed out waiting for $what"
}

step "starting the stack"
"${COMPOSE[@]}" up --build -d >/dev/null
wait_for 90 "the dashboard" curl -sf "$WEB/login"

step "creating an officer and signing in"
SEED_PASSWORD="$PASSWORD" "${COMPOSE[@]}" run --rm -e SEED_PASSWORD api python -m offerkavach.seed \
  --college "Smoke College" --email officer@college.example --name "Smoke Officer" >/dev/null
code=$(curl -sS -o /dev/null -w '%{http_code}' -c "$JAR" -H "Origin: $WEB" -H 'Content-Type: application/json' \
  -d "{\"email\":\"officer@college.example\",\"password\":\"$PASSWORD\"}" "$WEB/api/auth/login")
[ "$code" = 200 ] || fail "login returned $code"

step "uploading an offer sheet (one good row, one bad row)"
printf 'company,role,students,joining_date,hr_email\nNimbus Kart,Software Engineer,24,2027-07-01,campus@nimbuskart.example\nBad Row Co,Engineer,abc,2027-07-01,\n' >"$TMP/offers.csv"
upload=$(curl -sS -b "$JAR" -H "Origin: $WEB" -F "file=@$TMP/offers.csv;type=text/csv" "$WEB/api/offers/upload")
[ "$(echo "$upload" | field "(d['offers_created'], len(d['errors']))")" = "(1, 1)" ] || fail "upload: $upload"

step "waiting for monitors, then simulating a change from the provider"
simulate() { "${COMPOSE[@]}" exec -T api python -m offerkavach.monitoring.simulate "Nimbus Kart" --api http://localhost:8000; }
wait_for 60 "monitors to be set up" simulate

step "waiting for the alert"
alert_ready() { [ "$(curl -sS -b "$JAR" "$WEB/api/alerts?state=awaiting_review" | field "len(d)")" -ge 1 ]; }
wait_for 90 "an alert awaiting review" alert_ready
ALERT=$(curl -sS -b "$JAR" "$WEB/api/alerts" | field "d[0]['id']")
detail=$(curl -sS -b "$JAR" "$WEB/api/alerts/$ALERT")
[ "$(echo "$detail" | field "d['proposed_status']")" = prepare_backup ] || fail "unexpected status: $detail"
[ "$(echo "$detail" | field "d['email_to']")" = campus@nimbuskart.example ] || fail "wrong recipient"
[ "$(echo "$detail" | field "all(e['url'].startswith('http') for e in d['evidence']) and len(d['evidence']) >= 2")" = True ] \
  || fail "evidence is missing sources"
[ "$(echo "$detail" | field "d['students_affected']")" = 24 ] || fail "wrong student count"

step "opening a saved copy of the evidence"
copy=$(echo "$detail" | field "d['evidence'][0]['snapshot_url'].replace('/api/v1/', '/api/')")
curl -sSf -b "$JAR" "$WEB$copy" | grep -q "URL:" || fail "saved copy did not open"

step "approving the email twice, and checking a different decision is refused"
[ "$(post -o /dev/null -w '%{http_code}' -d '{"decision":"approve"}' "$WEB/api/alerts/$ALERT/decision")" = 200 ] || fail "approve failed"
# The same decision again is accepted while it is pending (200) or refused once it is done (409).
# Either way the email must go out exactly once, which is checked below.
again=$(post -o /dev/null -w '%{http_code}' -d '{"decision":"approve"}' "$WEB/api/alerts/$ALERT/decision")
[ "$again" = 200 ] || [ "$again" = 409 ] || fail "repeated approve returned $again"
[ "$(post -o /dev/null -w '%{http_code}' -d '{"decision":"reject"}' "$WEB/api/alerts/$ALERT/decision")" = 409 ] || fail "a different decision was not refused"
sent() { [ "$(curl -sS -b "$JAR" "$WEB/api/alerts/$ALERT" | field "d['state']")" = email_sent ]; }
wait_for 60 "the email to be sent" sent
emails=$("${COMPOSE[@]}" logs worker 2>&1 | grep -c "EMAIL (console" || true)
[ "$emails" = 1 ] || fail "expected exactly one email, saw $emails"

step "loading each page"
for page in / /alerts "/alerts/$ALERT" /upload; do
  [ "$(curl -sS -o /dev/null -w '%{http_code}' -b "$JAR" "$WEB$page")" = 200 ] || fail "page $page did not load"
done

step "changing the password: still signed in, old password refused, new one accepted"
NEW_PASSWORD="smoke-test-password-2"
code=$(curl -sS -o /dev/null -w '%{http_code}' -b "$JAR" -c "$JAR" -H "Origin: $WEB" -H 'Content-Type: application/json' \
  -d "{\"current_password\":\"$PASSWORD\",\"new_password\":\"$NEW_PASSWORD\"}" "$WEB/api/auth/password")
[ "$code" = 204 ] || fail "password change returned $code"
[ "$(curl -sS -o /dev/null -w '%{http_code}' -b "$JAR" "$WEB/api/alerts")" = 200 ] || fail "signed out by own password change"
login_code() {
  curl -sS -o /dev/null -w '%{http_code}' -H "Origin: $WEB" -H 'Content-Type: application/json' \
    -d "{\"email\":\"officer@college.example\",\"password\":\"$1\"}" "$WEB/api/auth/login"
}
[ "$(login_code "$PASSWORD")" = 401 ] || fail "the old password still works"
[ "$(login_code "$NEW_PASSWORD")" = 200 ] || fail "the new password does not work"

echo "Smoke test passed."
