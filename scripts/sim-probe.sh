#!/bin/bash
# The app in real iOS Safari, on the booted iPhone simulator, at each Text Size
# and in light and dark (docs/QUALITY.md, "The iPhone simulator").
#
#   bash scripts/sim-probe.sh            default, largest standard and first
#                                        accessibility Text Size, light and dark
#   bash scripts/sim-probe.sh --all      every Text Size up to the largest
#                                        accessibility one
#   SIM_PORT=5176 bash scripts/sim-probe.sh   another port (a second worktree)
#   SIM_LOOKS=light bash scripts/sim-probe.sh --all   one appearance only
#   SIM_CONTRAST=0 ...                    skip the Increase Contrast pass
#
# Each page is also checked for text under 4.5:1 (3:1 when large) on the
# solid color behind it, and for a control with no name for VoiceOver.
#
# Playwright's WebKit is the Mac's, so it cannot say how iOS sizes a select or
# a date field, or what Text Size does; this asks iOS itself. It serves the demo
# copy with the dev server, opens web/sim/probe.html in the simulator's Safari
# for each setting, and prints what each found: anything past the screen's
# edge, a control under 44pt, text under 11px, a field that would zoom, a
# 24-hour time. Exits 1 if anything was found at a size it is held to.
#
# Upright only: simctl cannot turn the device. Turn it with the simulator's
# Device menu (or the simulator tool) and run again to see it on its side.
# Leaves the simulator on the default Text Size and the appearance it found.
set -u
ROOT=$(git rev-parse --show-toplevel)
PORT=${SIM_PORT:-5175}
OUT=$(mktemp -d)
ALL=0
[ "${1:-}" = "--all" ] && ALL=1

if ! xcrun simctl list devices booted | grep -q Booted; then
  echo "sim-probe: no booted simulator. Open Simulator.app or boot one with xcrun simctl boot." >&2
  exit 2
fi

SIZES="large extra-extra-extra-large accessibility-medium"
[ "$ALL" = 1 ] && SIZES="large extra-large extra-extra-large extra-extra-extra-large accessibility-medium accessibility-large accessibility-extra-large accessibility-extra-extra-large accessibility-extra-extra-extra-large"
LOOK=$(xcrun simctl ui booted appearance)

cleanup() {
  [ -n "${VITE:-}" ] && kill "$VITE" 2>/dev/null
  [ -n "${COLLECT:-}" ] && kill "$COLLECT" 2>/dev/null
  xcrun simctl ui booted content_size large >/dev/null 2>&1
  xcrun simctl ui booted appearance "$LOOK" >/dev/null 2>&1
  xcrun simctl ui booted increase_contrast disabled >/dev/null 2>&1
}
trap cleanup EXIT

(cd "$ROOT/web" && SUPERAPP_SEED=demo exec npx vite --port "$PORT" --strictPort >"$OUT/vite.log" 2>&1) &
VITE=$!
python3 "$ROOT/scripts/sim/collector.py" "$OUT" 1800 &
COLLECT=$!
for _ in $(seq 1 60); do curl -s -o /dev/null "http://localhost:$PORT/sim/probe.html" && break; sleep 1; done

for look in ${SIM_LOOKS:-light dark}; do
  for size in $SIZES; do
    label="$size-$look"
    xcrun simctl ui booted appearance "$look"
    xcrun simctl ui booted content_size "$size"
    sleep 5   # or the page can load before iOS applies the size (the largest read 17px at 2s)
    xcrun simctl openurl booted "http://localhost:$PORT/sim/probe.html?label=$label"
    for _ in $(seq 1 120); do [ -e "$OUT/$label.json" ] && break; sleep 2; done
    [ -e "$OUT/$label.json" ] || echo "sim-probe: $label sent nothing in four minutes" >&2
  done
done

# Increase Contrast (Settings › Accessibility): the app's high-contrast
# palette, which nothing else ever looks at on iOS. Default Text Size.
if [ "${SIM_CONTRAST:-1}" = 1 ]; then
  for look in ${SIM_LOOKS:-light dark}; do
    label="contrast-$look"
    xcrun simctl ui booted appearance "$look"
    xcrun simctl ui booted content_size large
    xcrun simctl ui booted increase_contrast enabled
    sleep 5
    xcrun simctl openurl booted "http://localhost:$PORT/sim/probe.html?label=$label"
    for _ in $(seq 1 120); do [ -e "$OUT/$label.json" ] && break; sleep 2; done
    xcrun simctl ui booted increase_contrast disabled
  done
fi

python3 - "$OUT" <<'EOF'
import glob, json, sys
# Held to everything up to the first accessibility size; beyond it, reported.
HELD = ('contrast-', 'large-', 'extra-large-', 'extra-extra-large-', 'extra-extra-extra-large-', 'accessibility-medium-')
found = 0
for path in sorted(glob.glob(sys.argv[1] + '/*.json')):
    d = json.load(open(path))
    label = d.get('label', path)
    held = label.startswith(HELD)
    if d.get('error'):
        print(f'== {label}: the probe failed: {d["error"]}'); found += 1; continue
    lines = []
    for route, views in d.get('routes', {}).items():
        for view, kinds in views.items():
            for kind, items in kinds.items():
                if kind == 'fields':
                    continue
                for item in items:
                    lines.append(f'  {route} | {view} | {kind} | {item}')
    fields = sorted({f for views in d.get('routes', {}).values() for k in views.values() for f in k.get('fields', [])})
    heights = sorted({int(f.rsplit(' ', 1)[1]) for f in fields}) if fields else []
    print(f'== {label}  root {d.get("rootPx")}  {d.get("inner")}  fields {heights[0] if heights else "-"}–{heights[-1] if heights else "-"}pt'
          + ('' if held else '  (reported, not held)'))
    print('\n'.join(lines) if lines else '  nothing found')
    if held and lines:
        found += 1
sys.exit(1 if found else 0)
EOF
