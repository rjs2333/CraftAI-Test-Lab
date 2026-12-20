#!/usr/bin/env bash
set -euo pipefail
umask 077
for name in APPROVED_PRIMARY_KEY APPROVED_PRIMARY_URL APPROVED_PRIMARY_MODEL OPERATOR_RUN_GRANT MINEAI_API_KEY \
  MINEAI_PROTECTED_BASE_URL MINEAI_PROTECTED_MODEL MINEAI_PROTECTED_RUN_GRANT MINEAI_ENDPOINTS \
  OPENAI_API_KEY ANTHROPIC_API_KEY CRAFTAI_MOCK_PRIMARY_KEY; do
  if [[ -v "$name" ]]; then exit 2; fi
done
root=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)
qa="$root/qa/bag-gap-protected"
game_src="$root/game-src"
frozen=b062e57961988d081ca4fe832eeaefcde1a7e010
test "$(git -C "$game_src" rev-parse HEAD)" = "$frozen"
input="$RUNNER_TEMP/bag-protected-tool-in/call.json"
raw_report="$RUNNER_TEMP/bag-protected-private-result.json"
args=(--tool "$input" --tool-sha "${TOOL_SHA:?}")
call=$(python3 -B "$qa/middle.py" validate-call "${args[@]}")
[[ "$call" == "call_craftai_${GITHUB_RUN_ID}" ]]
git -C "$game_src" apply --check "$qa/game-overlay.patch"
git -C "$game_src" apply "$qa/game-overlay.patch"
test ! -e "$raw_report"
env -i PATH="$PATH" LC_ALL=C.UTF-8 GITHUB_ACTIONS=true \
    JAVA_HOME_21_X64="$JAVA_HOME_21_X64" JAVA_HOME_25_X64="$JAVA_HOME_25_X64" \
    RUNNER_TEMP="$RUNNER_TEMP" GITHUB_RUN_ID="$GITHUB_RUN_ID" GITHUB_SHA="$GITHUB_SHA" \
    GITHUB_REPOSITORY="$GITHUB_REPOSITORY" BOUND_CALL_FILE="$input" BOUND_CALL_SHA="$TOOL_SHA" \
    BOUND_CALL_ID="$call" NATIVE_GAME_RESULT_FILE="$raw_report" bash "$game_src/qa/bag-gap/run-ci.sh"
mkdir "$RUNNER_TEMP/bag-protected-receipt-out"
sha=$(python3 -B "$qa/middle.py" seal "${args[@]}" --report "$raw_report" \
    --out "$RUNNER_TEMP/bag-protected-receipt-out/receipt.json")
[[ "$sha" =~ ^[0-9a-f]{64}$ ]]
printf 'receipt_sha=%s\n' "$sha" >> "$GITHUB_OUTPUT"
printf 'PASS isolated .267 game: verified same native call and saved main inventory; no model or local answer.\n'
