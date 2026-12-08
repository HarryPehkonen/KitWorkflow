#!/usr/bin/env bash
# The suite, with the vacuous pass refused.
#
# `python3 -m unittest` prints "Ran 0 tests" and exits 0 when discovery finds nothing, which is the
# same green as a passing suite. So: 0 means it ran and passed, 1 means it ran and failed, 2 means
# nothing ran. A test script that cannot tell those apart is not evidence.
set -u
cd "$(dirname "$0")/.." || exit 2

out=$(python3 -m unittest discover -s tests 2>&1)
rc=$?
printf '%s\n' "$out"

ran=$(printf '%s\n' "$out" | sed -n 's/^Ran \([0-9][0-9]*\) tests\?.*/\1/p' | tail -1)
if [ -z "${ran:-}" ]; then
    echo "run-tests: NO 'Ran N tests' LINE -- nothing ran" >&2
    exit 2
fi
if [ "$ran" -eq 0 ]; then
    echo "run-tests: NOTHING RAN" >&2
    exit 2
fi
if [ "$rc" -ne 0 ]; then
    echo "run-tests: $ran tests ran, the suite failed (exit $rc)" >&2
    exit 1
fi
echo "run-tests: $ran tests ran and passed"
exit 0
