#!/bin/sh
# Runs the project's tests. The last line says ALL_TESTS_PASS or SOME_TESTS_FAIL.
cd "$(dirname "$0")"
if python3 tests/test_stream.py 2>&1; then echo ALL_TESTS_PASS; else echo SOME_TESTS_FAIL; exit 1; fi
