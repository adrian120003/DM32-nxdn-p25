#!/bin/sh
set -eu
cd "$(dirname "$0")/../${TREE:-build/current}/tests/host"
make uiSim
for size in 160x120 160x128 240x320; do
    ./uiSim --geom "$size" --script 'ok 7 2 down down ok ok ok ok ok ok expect:shows=DP4801 showhome reboot ok 7 2 down down expect:shows=DP4801' --out /dev/null
done
./uiSim --geom 240x320 --map M --script 'theme:dp4801 left expect:screen=contacts back right expect:screen=zones' --out /dev/null
