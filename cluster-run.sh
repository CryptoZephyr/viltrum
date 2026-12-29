#!/bin/bash
# Every check that needs the cluster, in one go. It clears the cluster, so the first
# time it saves the ledger on the disk named wbill and stops if the copy is not whole.
#
#   nohup bash cluster-run.sh > cluster-run.log 2>&1 &
#
# STEPS="claude rig" runs only those. Needs VIRTAX_LOCAL, VIRTAX_API and VIRTAX_KEY_FILE. Prints no key.
set -uo pipefail
cd "$(dirname "$0")"
OUT="${OUT:-$HOME/viltrum-cluster}"
mkdir -p "$OUT"
if [ ! -f "$OUT/cleared" ]; then
  echo "== save the old ledger, then clear the cluster"
  python3 - "$OUT" "${MAX_MACHINES:-1}" "${MAX_DISKS:-18}" <<'PY' || { echo "STOPPED before clearing the disks"; exit 1; }
import hashlib, re, sys, time
import harness, viltrum as w
out, most_m, most_d = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
rig = harness.Rig()
disks = [l for l in w.vx("vx disk list 2>/dev/null").splitlines() if l.startswith("dsk_")]
before = "\n".join([w.vx("vx machine list 2>&1"), w.vx("vx disk list 2>&1"), w.vx("vx point list 2>&1")])
print(before)
open(out + "/before.txt", "w").write(before)
if len(rig.machines()) > most_m or len(disks) > most_d:
    sys.exit("more on the cluster than was agreed to clear, nothing touched")
bill = [l.split()[0] for l in disks if l.split()[1] == "wbill"]
if len(bill) != 1:
    sys.exit("no single wbill disk, nothing touched")
# A stopped machine still holds its disks, so machines go first. The bill stays.
w.remove_all_machines()
r = rig.run("mkdir -p /mnt; mount -o ro /dev/vdb /mnt; echo SUM=$(sha256sum < /mnt/ledger.jsonl | cut -c1-64); "
            "sed 's/^/BILL /' /mnt/ledger.jsonl", "read-bill", "docker.io/library/alpine:3.20",
            block="data=" + bill[0], timeout=90)
text = "".join(l[5:] + "\n" for l in r.log.splitlines() if l.startswith("BILL "))
if not text or hashlib.sha256(text.encode()).hexdigest() != r.line("SUM="):
    open(out + "/wbill-unverified.txt", "w").write(r.log)
    sys.exit("the copy of the ledger does not match the disk, disks not cleared")
open(out + "/wbill-ledger.jsonl", "w").write(text)
print("saved %d ledger lines to %s/wbill-ledger.jsonl, checksum matches" % (text.count("\n"), out))
rig.clean(keep_disks=())
open(out + "/cleared", "w").close()
print("cleared"); print(w.vx("vx disk list 2>&1"))
PY
fi
bad=0
step() { echo; echo "== $1"; shift; "$@" 2>&1 | tee "$OUT/$NAME.txt"; [ "${PIPESTATUS[0]}" = 0 ] || { bad=1; echo "STEP FAILED: $NAME"; }; }
for NAME in ${STEPS:-claude cluster rig persist}; do
  case $NAME in
    claude)  step "Claude Code inside the wall" python3 live_claude.py --out "$OUT" ;;
    cluster) step "the guarantees" python3 test_all.py ;;
    rig)     step "the harness on itself" python3 selftest.py ;;
    persist) step "the bill outlives the proxy" python3 live_persist.py ;;
    *) echo "no step called $NAME"; bad=1 ;;
  esac
done
echo; echo "CLUSTER RUN DONE, failures: $bad, files in $OUT"
exit $bad
