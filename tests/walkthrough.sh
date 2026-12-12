#!/usr/bin/env bash
# One slice, end to end, in a throwaway scene: real git, stub agent, stub gate.
#
#   ./tests/walkthrough.sh              build the scene, run the slice, throw it away
#   KWF_KEEP=1 ./tests/walkthrough.sh   keep the scene and print where it is
#
# Nothing outside the scene is touched; the test asserts that with a sentinel file.
set -u
cd "$(dirname "$0")/.." || exit 2
python3 -m unittest tests.test_walkthrough -v
