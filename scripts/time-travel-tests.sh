#!/usr/bin/env bash
# Run the web tests as if it were each of these moments (web/src/test-setup.js,
# SUPERAPP_TEST_NOW). A test that passes today and fails on one of them reads
# the real clock somewhere its fixture assumes a fixed day.
#
#   bash scripts/time-travel-tests.sh                 the default dates
#   bash scripts/time-travel-tests.sh 2027-01-01T09:00
set -u
cd "$(dirname "$0")/../web" || exit 1
dates=("$@")
if [ ${#dates[@]} -eq 0 ]; then
  # Moments ahead of today, worked out each run (Nov 20): the fixed list it
  # replaced was the trip's days and the Nov 1 clock change, nine of ten of
  # them already past, so it asked about dates that had been lived through.
  # A week out and a month out (a fixture that turns into "next week"), the
  # next nights New York's clocks change at 01:30 and 02:30 (spring forward
  # skips 02:30; fall back has 01:30 twice), and the next New Year's Eve
  # 23:30. Local time, as the suite reads it: these Macs are on New York's.
  # Name a trip's days on the command line while one is live.
  while IFS= read -r d; do dates+=("$d"); done < <(node -e '
    const pad = (n) => String(n).padStart(2, "0");
    const at = (d, hm) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${hm}`;
    const now = new Date();
    const plus = (days) => new Date(now.getFullYear(), now.getMonth(), now.getDate() + days);
    // The nth Sunday of a month, the next one after today.
    const sunday = (month, nth) => {
      for (let y = now.getFullYear(); ; y += 1) {
        const first = new Date(y, month, 1);
        const d = new Date(y, month, 1 + ((7 - first.getDay()) % 7) + 7 * (nth - 1));
        if (d > now) return d;
      }
    };
    const spring = sunday(2, 2);   // second Sunday of March
    const fall = sunday(10, 1);    // first Sunday of November
    const eve = new Date(now.getFullYear(), 11, 31) > now ? new Date(now.getFullYear(), 11, 31) : new Date(now.getFullYear() + 1, 11, 31);
    console.log([at(plus(7), "12:00"), at(plus(30), "12:00"), at(spring, "01:30"), at(spring, "02:30"),
      at(fall, "01:30"), at(fall, "02:30"), at(eve, "23:30")].join("\n"));
  ')
fi
status=0
for when in "${dates[@]}"; do
  # Both runs `npm test` makes: the main suite and the late-effects one.
  out=$(SUPERAPP_TEST_NOW="$when" npx --no-install vitest run 2>&1 \
    && SUPERAPP_TEST_NOW="$when" npx --no-install vitest run --config vitest.late.config.js 2>&1)
  code=$?
  summary=$(printf '%s\n' "$out" | grep -E "^\s+Tests " | sed 's/^ *//' | paste -sd '|' - | sed 's/|/ · /g')
  echo "$when  ${summary:-no summary}"
  if [ $code -ne 0 ]; then
    status=1
    printf '%s\n' "$out" | grep -E "^\s+(×|✗) |FAIL " | sed 's/^/    /' | head -20
  fi
done
exit $status
