"""Prototype: the price path of every Uniswap V2 style pool a transaction touched, from its own Sync events.
   python tools/path.py <rpc> <tx>"""
import json, math, sys, urllib.request
SYNC = "0x1c411e9a96e071241c2f21f7726b17ae89e3cab4c78be50e062b03a9fffbbad1"
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
rpc, tx = sys.argv[1], sys.argv[2]
def call(m, p):
    req = urllib.request.Request(rpc, json.dumps({"jsonrpc": "2.0", "id": 1, "method": m, "params": p}).encode(), {"content-type": "application/json", "user-agent": "spike"})
    return json.load(urllib.request.urlopen(req, timeout=30))["result"]
rc = call("eth_getTransactionReceipt", [tx])
logs = rc["logs"]
pools = {}
for l in logs:
    if l["topics"][0] == SYNC and len(l["data"]) == 130:
        pools.setdefault(l["address"].lower(), []).append(l)
def word(addr, sel):
    try: return "0x" + call("eth_call", [{"to": addr, "data": sel}, "latest"])[-40:]
    except Exception: return None
V3 = "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67"
def sp(data):  # sqrtPriceX96 is the 5th word of a V3 Swap's data
    return int(data[2 + 64 * 2: 2 + 64 * 3], 16)
v3 = {}
for l in logs:
    if l["topics"][0] == V3: v3.setdefault(l["address"].lower(), []).append(l)
blk = int(rc["blockNumber"], 16)
for pool, sw in v3.items():
    first = int(sw[0]["logIndex"], 16)
    prior = [l for l in call("eth_getLogs", [{"fromBlock": hex(blk), "toBlock": hex(blk), "address": pool, "topics": [V3]}]) if int(l["logIndex"], 16) < first]
    if prior: before, how = sp(prior[-1]["data"]), "prior swap in block"
    else: before, how = int(call("eth_call", [{"to": pool, "data": "0x3850c7bd"}, hex(blk - 1)])[2:66], 16), "slot0 at block-1"
    path = [before ** 2] + [sp(l["data"]) ** 2 for l in sw]
    print(pool, "V3 swaps", len(sw), "before from", how)
    print("   moves %:", [round((p / path[0] - 1) * 100, 2) for p in path])
for pool, syncs in pools.items():
    t0, t1 = word(pool, "0x0dfe1681"), word(pool, "0xd21220a7")
    first = int(syncs[0]["logIndex"], 16)
    d0 = d1 = 0
    for l in logs:
        if int(l["logIndex"], 16) >= first: break
        if l["topics"][0] != TRANSFER or len(l["topics"]) != 3: continue
        tok = l["address"].lower(); frm = "0x" + l["topics"][1][-40:]; to = "0x" + l["topics"][2][-40:]; v = int(l["data"], 16)
        sgn = (1 if to == pool else 0) - (1 if frm == pool else 0)
        if tok == t0: d0 += sgn * v
        if tok == t1: d1 += sgn * v
    r = [(int(s["data"][2:66], 16), int(s["data"][66:130], 16), int(s["logIndex"], 16)) for s in syncs]
    before = (r[0][0] - d0, r[0][1] - d1)
    path = [before[1] / before[0]] + [b / a for a, b, _ in r]
    lg = [math.log(p / path[0]) for p in path]
    print(pool, "tokens", t0, t1, "syncs", len(r))
    print("   moves %:", [round((math.exp(x) - 1) * 100, 2) for x in lg])
