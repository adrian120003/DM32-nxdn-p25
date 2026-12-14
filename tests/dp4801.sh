#!/bin/sh
set -eu
cd "$(dirname "$0")/../${TREE:-build/current}/tests/host"
make -B uiSim DP4801_SIM=1
select_style='ok 7 2 down down down down down down down down expect:shows=Visual_style ok ok ok ok ok ok ok ok ok ok ok ok ok ok ok ok expect:shows=DP4801'
./uiSim --geom 240x320 --map M --script "theme:light $select_style showhome reboot left expect:screen=contacts back right expect:screen=zones back ok 7 2 down down expect:shows=Light" --out /dev/null
./uiSim --geom 240x320 --script "$select_style showhome reboot ok 7 2 down down down down down down down down expect:shows=DP4801" --out /dev/null
./uiSim --geom 240x320 --script "$select_style showhome reboot ok 9 wait:3000 expect:vfo=1 expect:shows=Contact expect:shows=Zone" --out /dev/null
./uiSim --geom 240x320 --map M --script "$select_style showhome reboot dualkey wait:3000 expect:dual=1 expect:shows=A__Ch right expect:sel=B" --out /dev/null
voice() {
    ./uiSim --geom 240x320 --scale 1 --script "$select_style showhome reboot $1" --out /dev/null
}
voice 'pttdown wait:3000 expect:shows=TX expect:shows=Release_PTT expect:shows=3100 pttup wait:3000 expect:shows=Contact'
voice 'rx:9991234,201,g expect:shows=RX expect:shows=Joe expect:shows=201 rxend wait:3000 expect:shows=Contact'
voice 'down fmrx expect:shows=RX expect:shows=147.060 fmrxend pttdown expect:shows=TX expect:shows=147.660'
voice 'dualkey wait:2500 pttdown expect:shows=TX_A'
voice 'ok 9 wait:2200 pttdown expect:shows=Release_PTT'
