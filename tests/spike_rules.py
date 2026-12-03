"""Spike's rules, exercised through the real contract against a stub of the GenLayer runtime.

    python tests/spike_rules.py           unit checks: receipts, block logs and old state served from memory
    python tests/spike_rules.py --live    the same contract code against the real RPCs, on real transactions
                                          (nothing is written to any chain)
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import stub  # noqa: E402

RESULTS = []
TX = "0x" + "ab" * 32
BLOCK = 20_000_000
SENDER, ATTACK = "0x" + "e0" * 20, "0x" + "c0" * 20
POOL, POOL3, CURVE = "0x" + "11" * 20, "0x" + "33" * 20, "0x" + "cc" * 20
LENDER, FLASH, HELPER = "0x" + "1e" * 20, "0x" + "f1" * 20, "0x" + "4e" * 20
USDC, WETH, TKN = "0x" + "aa" * 20, "0x" + "bb" * 20, "0x" + "dd" * 20
ZERO = "0x" + "0" * 40


def check_(label, cond):
    RESULTS.append((label, bool(cond)))
    print(("  ok   " if cond else "  FAIL ") + label)


def w(*values):
    return "0x" + "".join("%064x" % (v % (1 << 256)) for v in values)


def topic(a):
    return "0x" + "0" * 24 + a[2:]


def sync(pool, r0, r1):
    return {"address": pool, "topics": ["0x1c411e9a96e071241c2f21f7726b17ae89e3cab4c78be50e062b03a9fffbbad1"], "data": w(r0, r1)}


def swap3(pool, sqrt_price):
    return {"address": pool, "topics": ["0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67", topic(ATTACK), topic(ATTACK)],
            "data": w(1, (1 << 256) - 1, sqrt_price, 10 ** 18, 0)}


def transfer(token, frm, to, value):
    return {"address": token, "topics": ["0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef", topic(frm), topic(to)], "data": w(value)}


def curve_swap(pool):
    return {"address": pool, "topics": ["0x8b3e96f2b889fa771c53c981b40daf005f63f637f1869f707052d15a3dd97140", topic(ATTACK)], "data": w(0, 1, 1, 1)}


def receipt(logs, status=1, to=ATTACK, created=None, start=100):
    out = []
    for k, lg in enumerate(logs):
        out.append(dict(lg, logIndex=hex(start + k), blockNumber=hex(BLOCK), transactionHash=TX))
    return {"status": hex(status), "blockNumber": hex(BLOCK), "from": SENDER, "to": to, "contractAddress": created, "logs": out}


def attack(payer=LENDER, payer_token=USDC, flash=True, pump=(1000, 30000), back=(1010, 990), extra=()):
    """A flash loan attack on POOL: borrow, pump, payer pays out, pump back, repay. Reserves before: 1000 / 1000."""
    logs = []
    if flash:
        logs.append(transfer(WETH, FLASH, ATTACK, 5000))
    logs += [transfer(WETH, ATTACK, POOL, 100), sync(POOL, *pump)]
    logs += [transfer(payer_token, payer, ATTACK, 777)] if payer else []
    logs += list(extra)
    logs += [transfer(TKN, ATTACK, POOL, 100), sync(POOL, *back)]
    if flash:
        logs.append(transfer(WETH, ATTACK, FLASH, 5001))
    return logs


def world(m, gl, logs=None, rc=None, head=BLOCK + 100, block_logs=(), calls=None, chain=1, second=None):
    """Two RPCs of `chain` serving the same receipt, unless `second` changes the second one."""
    web = gl.nondet.web
    web.chains.clear(); web.calls.clear()
    _, a, b, _ = m.CHAINS[chain]
    for url in (a, b):
        c = stub.Chain(head)
        if rc is not None or logs is not None:
            c.receipts[TX] = rc if rc is not None else receipt(logs)
        c.logs[BLOCK] = [dict(lg, logIndex=hex(k)) for k, lg in enumerate(block_logs)]
        for key, val in (calls if calls is not None else {(POOL, "0x0902f1ac", hex(BLOCK - 1)): w(1000, 1000, 0)}).items():
            c.calls[key] = val
        web.chains[url] = c
    if second:
        second(web.chains[b])
    return web


def run(m, gl, c, chain=1, tx=TX):
    return json.loads(c.rule(chain, tx))


def main():
    m, gl = stub.load()

    print("verdicts")
    world(m, gl, attack())
    c = stub.fresh(m)
    r = run(m, gl, c)
    v = json.loads(c.verdict(1, TX))
    check_("a pool pumped 30x and put back while a lender paid out: MANIPULATED", r["ok"] and r["verdict"] == "MANIPULATED")
    check_("the lender is named as the payer, with the token and amount", v["payers"] == [{"payer": LENDER, "token": USDC, "paid": "777", "net": "-777", "first_log": 103, "pool": POOL}])
    check_("the path is read from where the pool stood at the block before", v["pools"][0]["start_from"] == "state" and v["pools"][0]["moves_bps"][:2] == [0, 290000])
    check_("manipulated() is true", c.manipulated(1, TX) is True)
    check_("paid_out() is true for the lender", c.paid_out(1, TX, LENDER) is True)
    check_("paid_out() is false for anybody else", c.paid_out(1, TX, FLASH) is False and c.paid_out(1, TX, SENDER) is False)
    check_("the ruling cannot be made twice", run(m, gl, c)["ok"] is False)

    world(m, gl, attack(payer=None))
    c = stub.fresh(m)
    r = run(m, gl, c)
    check_("the same spike with nobody outside the trade paying: PUSHED", r["verdict"] == "PUSHED" and c.manipulated(1, TX) is False)

    world(m, gl, attack(back=(1000, 29000)))
    r = run(m, gl, stub.fresh(m))
    check_("a pool pushed 29x and left there, a lender paying meanwhile: CLEAN (a move, not a spike)", r["verdict"] == "CLEAN")

    world(m, gl, attack(pump=(1000, 1190), back=(1000, 1000)))
    r = run(m, gl, stub.fresh(m))
    check_("a round trip of 19%: CLEAN", r["verdict"] == "CLEAN")

    world(m, gl, attack(pump=(1000, 1200), back=(1000, 1000)))
    r = run(m, gl, stub.fresh(m))
    check_("a round trip of exactly 20%: a spike", r["verdict"] == "MANIPULATED")

    world(m, gl, attack(pump=(30000, 1000), back=(1000, 1000)))
    r = run(m, gl, stub.fresh(m))
    check_("a pool crashed 97% and put back: a spike downward counts too", r["verdict"] == "MANIPULATED")

    world(m, gl, attack(pump=(1, 22_095_466), back=(1000, 2515)))
    v = run(m, gl, stub.fresh(m))
    check_("a 2,209,546% spike is measured exactly in integers", "+2209546" in v["why"])

    print("\nwho counts as a payer")
    for who, label in ((SENDER, "the sender"), (ATTACK, "the contract it called"), (ZERO, "the zero address (a mint)"), (POOL, "the pool itself")):
        world(m, gl, attack(payer=who))
        r = run(m, gl, stub.fresh(m))
        check_(label + " paying out is not a payer: PUSHED", r["verdict"] == "PUSHED")
    world(m, gl, rc=receipt(attack(payer=ATTACK), to=None, created=ATTACK))
    check_("an attack contract deployed by the transaction itself is not a payer", run(m, gl, stub.fresh(m))["verdict"] == "PUSHED")
    world(m, gl, attack(payer=CURVE, extra=[curve_swap(CURVE)]))
    check_("a Curve pool trading during the spike is a market, not a payer", run(m, gl, stub.fresh(m))["verdict"] == "PUSHED")
    world(m, gl, attack(payer=HELPER, extra=[transfer(USDC, ATTACK, HELPER, 777)]))
    check_("an address that sends what it was sent (net zero) is not a payer", run(m, gl, stub.fresh(m))["verdict"] == "PUSHED")
    world(m, gl, attack(payer=None, flash=False, extra=[transfer(WETH, FLASH, ATTACK, 5000)]) + [transfer(WETH, ATTACK, FLASH, 5001)])
    check_("a flash lender lending during the spike and repaid with a fee is not a payer", run(m, gl, stub.fresh(m))["verdict"] == "PUSHED")
    logs = attack(payer=None)
    logs.insert(1, transfer(USDC, LENDER, ATTACK, 500))
    world(m, gl, logs)
    check_("a lender that paid out before the spike, not during it: PUSHED", run(m, gl, stub.fresh(m))["verdict"] == "PUSHED")
    logs = attack(payer=None) + [transfer(USDC, LENDER, ATTACK, 500)]
    world(m, gl, logs)
    check_("a lender that paid out after the price came back: PUSHED", run(m, gl, stub.fresh(m))["verdict"] == "PUSHED")

    print("\nwhere a pool stood before the transaction")
    world(m, gl, attack(pump=(1000, 3000), back=(1000, 2950)), block_logs=[sync(POOL, 1000, 2900)])
    r = run(m, gl, stub.fresh(m))
    check_("an earlier event of the pool in the same block wins over the state at the block before: no spike from 2900", r["verdict"] == "CLEAN")
    world(m, gl, attack(pump=(1000, 3000), back=(1000, 2950)), block_logs=[sync(POOL, 1, 1)] * 0 + [sync(POOL, 1000, 2900)] + [sync(POOL, 5, 5)] * 300)
    r = run(m, gl, stub.fresh(m))
    check_("events of the pool later in the block do not count as its start", r["verdict"] == "CLEAN")
    world(m, gl, [swap3(POOL3, 10 * 2 ** 96), transfer(USDC, LENDER, ATTACK, 9), swap3(POOL3, 2 ** 96)],
          calls={(POOL3, "0x3850c7bd", hex(BLOCK - 1)): w(2 ** 96, 0, 0, 0, 0, 0, 1)})
    v = run(m, gl, stub.fresh(m))
    check_("a V3 pool: start from slot0 at the block before, price from sqrtPriceX96 squared", v["verdict"] == "MANIPULATED" and "+9900.00%" in v["why"])
    web = world(m, gl, attack(), second=None)
    for ch in web.chains.values():
        ch.multicall = BLOCK - 10
    r = m.check(1, TX)      # one validator's reading
    sent = [methods for url, methods in web.calls if url != "GET"]
    check_("where Multicall3 exists, a pool's start costs one call per RPC: three requests each in all",
           r["verdict"] == "MANIPULATED" and r["pools"][0]["start_from"] == "state" and len(sent) == 2 * 3)
    many = [sync("0x%040x" % (k + 1), 1000, 1000) for k in range(10)] + attack()
    STATES11 = {("0x%040x" % (k + 1), "0x0902f1ac", hex(BLOCK - 1)): w(1000, 1000, 0) for k in range(10)}
    STATES11[(POOL, "0x0902f1ac", hex(BLOCK - 1))] = w(1000, 1000, 0)
    web = world(m, gl, many, calls=STATES11)
    for ch in web.chains.values():
        ch.multicall = 1
    r = m.check(1, TX)
    posts = [x for x in web.calls if x[0] != "GET"]
    check_("eleven pools still cost three requests per RPC, not seven", r["verdict"] == "MANIPULATED" and len(posts) == 2 * 3)
    web = world(m, gl, many, calls=STATES11)
    for ch in web.chains.values():
        ch.multicall = BLOCK + 1
    r = run(m, gl, stub.fresh(m))
    check_("before Multicall3 existed (a 2020 block), the court falls back to calls of three", r["verdict"] == "MANIPULATED")
    world(m, gl, [sync(POOL, 1000, 30000), transfer(USDC, LENDER, ATTACK, 9), sync(POOL, 1000, 1000)], calls={})
    for ch in gl.nondet.web.chains.values():
        ch.multicall = 1
    r = run(m, gl, stub.fresh(m))
    check_("through Multicall3 too, a 'pool' whose getReserves reverts keeps no ruling away", r["ok"] and r["verdict"] == "CLEAN")
    world(m, gl, [sync(POOL, 1000, 30000), transfer(USDC, LENDER, ATTACK, 9), sync(POOL, 1000, 1000)], calls={})
    r = run(m, gl, stub.fresh(m))
    check_("a 'pool' whose getReserves reverts keeps no ruling away: its path starts at its first event", r["ok"] and r["verdict"] == "CLEAN")

    print("\nno ruling")
    world(m, gl, attack(), head=BLOCK + 5)
    c = stub.fresh(m)
    r = run(m, gl, c)
    check_("a block not 12 deep: PENDING, nothing stored", r["verdict"] == "PENDING" and json.loads(c.verdict(1, TX)) == {"exists": False})
    world(m, gl)
    check_("a transaction neither RPC shows: PENDING", run(m, gl, stub.fresh(m))["verdict"] == "PENDING")
    world(m, gl, rc=receipt([], status=0))
    check_("a failed transaction: UNCHECKABLE", run(m, gl, stub.fresh(m))["verdict"] == "UNCHECKABLE")
    world(m, gl, [transfer(USDC, SENDER, ATTACK, 5)])
    check_("a transaction that touched no pool: UNCHECKABLE", run(m, gl, stub.fresh(m))["verdict"] == "UNCHECKABLE")
    many = [sync("0x%040x" % (k + 1), 1000, 1000) for k in range(m.MAX_POOLS + 1)] + attack()
    world(m, gl, many, calls={("0x%040x" % (k + 1), "0x0902f1ac", hex(BLOCK - 1)): w(1000, 1000, 0) for k in range(m.MAX_POOLS + 1)})
    r = run(m, gl, stub.fresh(m))
    check_("more pools than the court reads: UNCHECKABLE, never a partial CLEAN", r["verdict"] == "UNCHECKABLE")
    world(m, gl, attack(), second=lambda ch: ch.receipts[TX]["logs"].pop(3))
    check_("two RPCs showing different logs: SPLIT", run(m, gl, stub.fresh(m))["verdict"] == "SPLIT")
    world(m, gl, attack(), second=lambda ch: ch.calls.update({(POOL, "0x0902f1ac", hex(BLOCK - 1)): w(1000, 1500, 0)}))
    check_("two RPCs disagreeing on where the pool stood before: SPLIT", run(m, gl, stub.fresh(m))["verdict"] == "SPLIT")
    world(m, gl, attack(), second=lambda ch: setattr(ch, "down", True))
    c = stub.fresh(m)
    r = run(m, gl, c)
    check_("one RPC down: UNREADABLE, nothing stored, can be asked again", r["verdict"] == "UNREADABLE" and json.loads(c.verdict(1, TX)) == {"exists": False})
    world(m, gl, attack(), second=lambda ch: ch.broken.add("eth_getLogs"))
    check_("one RPC refusing the block's logs: UNREADABLE", run(m, gl, stub.fresh(m))["verdict"] == "UNREADABLE")
    c = stub.fresh(m)
    check_("a chain the court does not read: refused", json.loads(c.rule(56, TX))["ok"] is False)
    check_("a malformed hash: refused", json.loads(c.rule(1, "0x1234"))["ok"] is False)

    print("\nconsensus")
    world(m, gl, attack())
    a, b = m.check(1, TX), m.check(1, TX)
    check_("two validators reading the same chain reach the same verdict and evidence", a["verdict"] == b["verdict"] and a["evidence"] == b["evidence"])
    c = stub.fresh(m)
    real = gl.vm.run_nondet

    def lying(lead, agree):
        told = dict(lead(), verdict="CLEAN")
        if not agree(gl.vm.Return(told)):
            raise stub.RoundFailed("validators did not agree")
        return told
    gl.vm.run_nondet = lying
    try:
        c.rule(1, TX)
        refused = False
    except stub.RoundFailed:
        refused = True
    gl.vm.run_nondet = real
    check_("a leader claiming CLEAN for a MANIPULATED transaction is voted down", refused)

    def forged(lead, agree):
        told = dict(lead())
        told["payers"] = [dict(told["payers"][0], payer=SENDER)]
        if not agree(gl.vm.Return(told)):
            raise stub.RoundFailed("validators did not agree")
        return told
    gl.vm.run_nondet = forged
    try:
        c.rule(1, TX)
        refused = False
    except stub.RoundFailed:
        refused = True
    gl.vm.run_nondet = real
    check_("a leader naming a different payer under the right verdict is voted down (the evidence differs)", refused)

    pol = json.loads(stub.fresh(m).policy())
    check_("policy() names no model and the chains it reads", pol["model"] == "none" and set(pol["chains"]) == {"1", "137", "8453"})

    failed = [label for label, ok in RESULTS if not ok]
    print("\n%d of %d checks pass" % (len(RESULTS) - len(failed), len(RESULTS)))
    return 0 if not failed else 1


CASES = [
    (1, "0x8bb8dc5c7c830bac85fa48acad2505e9300a91c3ff239c9517d0cae33b595090", "MANIPULATED", "Warp Finance, 2020-12-17"),
    (1, "0x600a869aa3a259158310a233b815ff67ca41eab8961a49918c2031297a02f1cc", "MANIPULATED", "Cheese Bank, 2020-11-06"),
    (1, "0x6ae3af4b2f25a56594de99cfb31369150dd9ac059c49efe04b9e3e0163dbc672", "MANIPULATED", "Arrakis G-UNI vault, 2026-08-23"),
    (1, "0x3d7549db65344da2a41067e17791b17fac16ec6b8e5132e82e243f6541de5cff", "MANIPULATED", "Float Protocol, 2026-08-31"),
    (137, "0x2bd7213a764dd93d18dedeca7f4e0cf5c3cdce1739d79b53e41b72ec9efed87e", "PUSHED", "ElevateFi on Polygon, 2026-05-19"),
    (1, "0xc7b1f5d89a723c5292db6188706a1477cc81b0488850dc44ab1ac93fa05730ee", "CLEAN", "an ordinary Uniswap V2 swap"),
    (1, "0x53a5583c5a99015777994e6915e43c14d95a984c55f92b8f0b8738ae6f9c9c35", "CLEAN", "a 14 pool routed trade"),
    (8453, "0xedbc46cf3c71c3a34508892525b9da1c0a38ad951f6a71073e2e0bccc7e25223", "CLEAN", "a Base swap that moved a thin pool 51% one way"),
]


def live():
    m, gl = stub.load(live=True)
    bad = 0
    for chain, tx, want, label in CASES:
        got = m.check(chain, tx)
        ok = got["verdict"] == want
        bad += not ok
        print(("  ok   " if ok else "  FAIL ") + label + ": " + got["verdict"] + ", wanted " + want)
        print("       " + str(got.get("why", ""))[:300])
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(live() if "--live" in sys.argv else main())
