#!/bin/sh
# Runs every test suite side by side (a few seconds in total). Fails if any suite fails.
export PYTHONUTF8=1; PY=.venv/Scripts/python.exe; [ -x $PY ] || PY=.venv/bin/python
D=$(mktemp -d)
$PY -m pytest -q --tb=short tests >$D/1 2>&1 & a=$!
$PY eval/run.py >$D/2 2>&1 & b=$!
$PY eval/run.py --faults >$D/3 2>&1 & c=$!
$PY eval/hard.py >$D/4 2>&1 & d=$!
rc=0; for p in $a $b $c $d; do wait $p || rc=1; done
tail -n 25 $D/1; tail -n 12 $D/2; tail -n 5 $D/3; cat $D/4; echo "exit $rc"; rm -r $D; exit $rc
