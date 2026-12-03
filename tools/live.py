"""Run the contract's own check() against the real RPCs on the given transactions (reads only).
   python tools/live.py <chain> <tx> [<chain> <tx> ...]"""
import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tests"))
import stub
m, gl = stub.load(live=True)
args = sys.argv[1:]
for k in range(0, len(args), 2):
    chain, tx = int(args[k]), args[k + 1]
    got = m.check(chain, tx)
    print(chain, tx[:12], got["verdict"])
    print("  ", got.get("why"))
    for p in got.get("pools", []):
        mv = p["moves_bps"]
        print("   pool", p["pool"][:10], p["kind"], p["start_from"], "spiked" if p["spiked"] else "-", [m_ // 100 for m_ in mv[:8]], "..." if len(mv) > 8 else "")
    for x in got.get("payers", []):
        print("   payer", x)
