#!/bin/sh
# Host + cross-compile checks for the O04 SDK. Never touches hardware.
set -eu
cd "$(dirname "$0")/../.."
out=${1:-$(mktemp -d)}
mkdir -p "$out"
SDK=firmware/rosys_prof
cc -std=c11 -Wall -Wextra -Werror -O2 -DROSYS_PROF_ENABLE=1 -DROSYS_PROF_PORT_HOST -Itests/prof -I$SDK \
   tests/prof/test_prof.c $SDK/rosys_prof.c -o "$out/test_prof"
"$out/test_prof"
# Disabled build: same function with and without the macros must be identical code.
cc -std=c11 -Wall -Werror -O2 -c -Itests/prof -I$SDK tests/prof/disabled.c -o "$out/disabled.o"
printf 'volatile int sink;\nint work(int x) { sink = x * 3; return sink; }\n' > "$out/plain.c"
cc -std=c11 -O2 -c "$out/plain.c" -o "$out/plain.o"
objdump -d --no-show-raw-insn "$out/disabled.o" | grep -A20 '<work>:' | tail -n +2 | awk '{$1="";print}' > "$out/a.txt"
objdump -d --no-show-raw-insn "$out/plain.o" | grep -A20 '<work>:' | tail -n +2 | awk '{$1="";print}' > "$out/b.txt"
cmp "$out/a.txt" "$out/b.txt" && echo "ok disabled build emits identical code"
nm "$out/disabled.o" | grep -q rosys_prof && { echo "FAIL disabled build references SDK"; exit 1; } || echo "ok disabled build has no SDK symbols"
