# v0.4.0
# { "Depends": "py-genlayer:kzybg95x1gn21dw72m7hyg0maaap04n4nx55j9yt6fkdqxtz6bz0" }
"""Spike: Internet Court rulings on whether a pool's price was pushed and put back inside one transaction, and who
paid out while it stood there.

A lending market that reads a pool's spot price can be emptied in one transaction: borrow a flash loan, push the pool,
borrow against the pushed price, push it back, repay. Afterwards the victim, its users and its insurers have a block
explorer and a thread of screenshots. Spike makes it a ruling other contracts can act on: a cover pool that pays the
protocol named as the payer, a risk desk that scores the integrations reading spot prices, a DAO that pauses a market.

rule(chain_id, tx_hash), open to anybody, names the transaction. Everything else comes from the chain, read from two
RPCs that must agree:

  the path     every Uniswap V2 style pool (its Sync events) and V3 style pool (its Swap events) the transaction
               touched, and the price each one stood at after every one of them
  the start    where each pool stood just before the transaction: its last event earlier in the same block, or its
               own state at the end of the block before (getReserves or slot0, read at that block)
  the payouts  every ERC-20 Transfer in the transaction, and who ended it with less of a token than they began

A spike is a point of a pool's path at least 20% above both something before it and something after it (or 20% below
both): the price was pushed and put back within the transaction. It rules:

  MANIPULATED  a pool spiked, and while it stood at the spike a party outside the trade paid out a token it ended the
               transaction short of: not a pool, not the sender, not the contract it called or created
  PUSHED       a pool spiked, and nobody outside the trade paid out while it stood there
  CLEAN        no pool the court reads spiked

A transaction not found or not yet buried, a failed one, one touching no pool the court reads, a chain the court does
not list, two RPCs that disagree: no ruling, and the same call can be made again.

No model is asked anything: every step is arithmetic on the chain's own records, in integers. Other contracts read it
with verdict(chain_id, tx_hash), manipulated(chain_id, tx_hash) and paid_out(chain_id, tx_hash, address).
"""

import genlayer as gl
import hashlib
import json
import re

SPIKE = (6, 5)        # a spike is a move of at least 6/5 (20%) both ways
MAX_POOLS = 24        # a transaction touching more pools than this gets no ruling, rather than a partial one
MAX_EVENTS = 200      # the same for events of one pool
MAX_PAYERS = 8        # payers named in a ruling

# chain id -> (name, first RPC, second RPC, blocks a ruling waits for). Both RPCs serve old receipts and state at old
# blocks, and GenLayer's validators reach both.
CHAINS = {
    1: ("ethereum", "https://rpc.mevblocker.io", "https://gateway.tenderly.co/public/mainnet", 12),
    137: ("polygon", "https://gateway.tenderly.co/public/polygon", "https://polygon.drpc.org", 64),
    8453: ("base", "https://base.drpc.org", "https://gateway.tenderly.co/public/base", 60),

}

SYNC = "0x1c411e9a96e071241c2f21f7726b17ae89e3cab4c78be50e062b03a9fffbbad1"        # Sync(uint112,uint112): V2 style
SWAP_V3 = "0xc42079f94a6350d7e6235f29174924f928cc2ac818eb64fed8004e115fbcca67"     # Uniswap V3 Swap
SWAP_PCS = "0x19b47279256b2a23a1665c810c8d55a1758940ee09377d4f8d26497a3577dc83"    # PancakeSwap V3 Swap
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"
# Any address that emits one of these is a market making a trade, not a party paying out.
MARKETS = {
    SYNC, SWAP_V3, SWAP_PCS,
    "0xd78ad95fa46c994b6551d0da85fc275fe613ce37657fb8d5e3d130840159d822",   # Uniswap V2 Swap
    "0x8b3e96f2b889fa771c53c981b40daf005f63f637f1869f707052d15a3dd97140",   # Curve TokenExchange
    "0xd013ca23e77a65003c2c659c5442c00c805371b7fc1ebd4c206c41d1536bd90b",   # Curve TokenExchangeUnderlying
    "0xb2e76ae99761dc136e598d4a629bb347eccb9532a5f8bbd72e18467c3c34cc98",   # Curve crypto TokenExchange
    "0x143f1f8e861fbdeddd5b46e844b7d3ac7b86a122f36e8c463859ee6811b1f29c",   # Curve TokenExchange (newer pools)
    "0x2170c741c41531aec20e7c107c24eecfdd15e69c9bb0a8dd37b1840b9e0b207b",   # Balancer V2 Vault Swap
}
GET_RESERVES, SLOT0 = "0x0902f1ac", "0x3850c7bd"
MULTICALL3 = "0xca11bde05977b3631167028862be2a173976ca11"   # the same address on every chain the court reads
ZERO = "0x" + "0" * 40

MANIPULATED, PUSHED, CLEAN = "MANIPULATED", "PUSHED", "CLEAN"
FINAL = (MANIPULATED, PUSHED, CLEAN)
PENDING, UNCHECKABLE, SPLIT, UNREADABLE = "PENDING", "UNCHECKABLE", "SPLIT", "UNREADABLE"

HASH = re.compile(r"^0x[0-9a-f]{64}$")
ADDR = re.compile(r"^0x[0-9a-f]{40}$")


def _now() -> int:
    from datetime import datetime, timezone
    return int(datetime.now(timezone.utc).timestamp())


def tx_of(text) -> str:
    t = str(text if text is not None else "").strip().lower()
    return t if HASH.match(t) else ""


def addr_of(text) -> str:
    t = str(text if text is not None else "").strip().lower()
    return t if ADDR.match(t) else ""


def hex_int(text) -> int:
    try:
        return int(str(text), 16)
    except Exception:
        return -1


def _b(value) -> bytes:
    return bytes(value) if isinstance(value, (bytes, bytearray, memoryview)) else str(value).encode("utf-8")


# ------------------------------------------------------------------ talking to a chain

BATCH = 3   # requests per batch: drpc's free tier serves three


def _req(i: int, method: str, params: list) -> dict:
    return {"jsonrpc": "2.0", "id": i, "method": method, "params": params}


def _reverted(item) -> bool:
    return "revert" in json.dumps(item.get("error")).lower()


def _batch(url: str, reqs: list, calls: bool = False):
    """The results of the requests, in order, or None if any of them failed. With calls=True an eth_call that reverted
    is an answer (None), not a failure: a contract that only pretends to be a pool must not keep a ruling away."""
    got = {}
    for start in range(0, len(reqs), BATCH):
        doc = None
        for _ in range(3):      # public RPCs shed load now and then: two more tries before giving up
            try:
                res = gl.nondet.web.post(url, body=json.dumps(reqs[start:start + BATCH]).encode("utf-8"),
                                         headers={"Content-Type": "application/json"})
            except Exception:
                return None     # not reachable at all: trying again would only wait out the same timeout
            try:
                doc = json.loads(_b(getattr(res, "body", b"") or b"").decode("utf-8")) if int(getattr(res, "status", 0) or 0) < 400 else None
            except Exception:
                doc = None
            if isinstance(doc, list) and all(isinstance(i, dict) and ("error" not in i or (calls and _reverted(i))) for i in doc):
                break
            doc = None
        if doc is None:
            return None
        for item in doc:
            got[str(item.get("id"))] = item.get("result")
    ids = [str(q["id"]) for q in reqs]
    return [got[i] for i in ids] if all(i in got for i in ids) else None


def _log(raw):
    """(address, topics, data, log index) of a log, or None."""
    if not isinstance(raw, dict):
        return None
    topics = [str(t).lower() for t in (raw.get("topics") or [])]
    a, i = addr_of(raw.get("address")), hex_int(raw.get("logIndex"))
    if not a or i < 0:
        return None
    return a, topics, str(raw.get("data") or "0x").lower(), i


def _word(data: str, k: int) -> int:
    return int(data[2 + 64 * k: 2 + 64 * (k + 1)], 16)


def _price(kind: str, data: str):
    """A pool's price as an exact fraction [numerator, denominator] from one of its events, or None.
    V2: reserve1 / reserve0. V3: sqrtPriceX96 squared (the fixed 2^192 cancels in every comparison)."""
    try:
        if kind == "v2":
            if len(data) != 2 + 128:
                return None
            r0, r1 = _word(data, 0), _word(data, 1)
            return [r1, r0] if r0 > 0 and r1 > 0 else None
        if len(data) < 2 + 64 * 5:
            return None
        s = _word(data, 2)
        return [s * s, 1] if s > 0 else None
    except Exception:
        return None


def _kind(topics: list) -> str:
    if not topics:
        return ""
    return "v2" if topics[0] == SYNC else "v3" if topics[0] in (SWAP_V3, SWAP_PCS) else ""


def read(url: str, tx: str):
    """What one RPC shows: {found, head, ...facts}, or None if it could not be read in full."""
    first = _batch(url, [_req(0, "eth_getTransactionReceipt", [tx]), _req(1, "eth_blockNumber", [])])
    if first is None:
        return None
    receipt, head = first
    if not isinstance(receipt, dict):
        return {"found": False, "head": hex_int(head)}
    block = hex_int(receipt.get("blockNumber"))
    if block < 1:
        return None
    logs = [lg for lg in (_log(x) for x in (receipt.get("logs") or [])) if lg is not None]
    if len(logs) != len(receipt.get("logs") or []):
        return None
    out = {"found": True, "head": hex_int(head), "block": block, "ok": hex_int(receipt.get("status")) == 1,
           "from": addr_of(receipt.get("from")), "to": addr_of(receipt.get("to")),
           "created": addr_of(receipt.get("contractAddress")), "pools": [], "transfers": [], "markets": []}
    pools, order, markets = {}, [], set()
    for a, topics, data, i in logs:
        if topics and topics[0] in MARKETS:
            markets.add(a)
        kind = _kind(topics)
        if kind:
            if a not in pools:
                pools[a] = {"pool": a, "kind": kind, "events": []}
                order.append(a)
            p = pools[a]
            if p["kind"] == kind:
                price = _price(kind, data)
                if price is not None:
                    p["events"].append([i] + price)
        elif len(topics) == 3 and topics[0] == TRANSFER and len(data) == 66:
            out["transfers"].append([i, a, "0x" + topics[1][-40:], "0x" + topics[2][-40:], str(int(data, 16))])
    out["markets"] = sorted(markets)
    order = [a for a in order if pools[a]["events"]]
    if len(order) > MAX_POOLS or any(len(pools[a]["events"]) > MAX_EVENTS for a in order):
        out["too_many"] = True     # judge() refuses: a ruling on part of the transaction could miss the spike
        return out
    if not order:
        return out
    # where each pool stood just before the transaction: its last event earlier in this block ...
    prior = _batch(url, [_req(0, "eth_getLogs", [{"fromBlock": hex(block), "toBlock": hex(block), "address": order,
                                                  "topics": [[SYNC, SWAP_V3, SWAP_PCS]]}])])
    if prior is None or not isinstance(prior[0], list):
        return None
    for raw in prior[0]:
        lg = _log(raw)
        if lg is None:
            return None
        a, topics, data, i = lg
        p = pools.get(a)
        if p is not None and _kind(topics) == p["kind"] and i < p["events"][0][0]:
            price = _price(p["kind"], data)
            if price is not None and ("start" not in p or i > p["start_at"]):
                p["start"], p["start_at"] = price, i
    # ... or else its own state at the end of the block before
    need = [a for a in order if "start" not in pools[a]]
    if need:
        got = _states(url, [(a, GET_RESERVES if pools[a]["kind"] == "v2" else SLOT0) for a in need], block - 1)
        if got is None:
            return None
        for a, res in zip(need, got):
            r = str(res or "")
            if pools[a]["kind"] == "v2":
                price = _price("v2", r[:130]) if len(r) >= 130 else None
            else:
                price = _price("v3", "0x" + "0" * 128 + r[2:66] + "0" * 128) if len(r) >= 66 else None
            pools[a]["start"], pools[a]["start_at"] = price, -1
    for a in order:
        p = pools[a]
        out["pools"].append({"pool": a, "kind": p["kind"], "start": p.get("start"), "start_from": "block" if p["start_at"] >= 0 else "state",
                             "events": p["events"]})
    return out


def _aggregate3(calls: list) -> str:
    """Calldata for Multicall3.aggregate3 over (target, 4-byte selector) pairs, each allowed to fail."""
    n = len(calls)
    head = ["%064x" % 0x20, "%064x" % n] + ["%064x" % (n * 32 + k * 160) for k in range(n)]
    body = [("0" * 24 + a[2:]) + "%064x" % 1 + "%064x" % 0x60 + "%064x" % 4 + sel[2:] + "0" * 56 for a, sel in calls]
    return "0x82ad56cb" + "".join(head) + "".join(body)


def _results(hexdata: str, n: int):
    """The returned bytes of aggregate3's n results as 0x strings, None for a call that failed, or False if the answer
    is not n results."""
    try:
        raw = bytes.fromhex(str(hexdata)[2:])
        word = lambda at: int.from_bytes(raw[at:at + 32], "big")
        base = word(0)
        if word(base) != n:
            return False
        out = []
        for k in range(n):
            at = base + 32 + word(base + 32 + 32 * k)
            ok, off = word(at), word(at + 32)
            size = word(at + off)
            data = raw[at + off + 32: at + off + 32 + size]
            if len(data) != size:
                return False
            out.append("0x" + data.hex() if ok == 1 else None)
        return out
    except Exception:
        return False


def _states(url: str, calls: list, block: int):
    """What each (pool, selector) call returned at `block`: one Multicall3 call where Multicall3 existed by then, so a
    rate-limited RPC is asked once, not once per pool; separate calls before it. None if the chain could not be read."""
    got = _batch(url, [_req(0, "eth_call", [{"to": MULTICALL3, "data": _aggregate3(calls)}, hex(block)])], calls=True)
    if got is None:
        return None
    if got[0] not in (None, "0x"):
        res = _results(got[0], len(calls))
        return None if res is False else res
    return _batch(url, [_req(k, "eth_call", [{"to": a, "data": sel}, hex(block)]) for k, (a, sel) in enumerate(calls)], calls=True)


# ------------------------------------------------------------------ the verdict

def _ge(a, b) -> bool:
    """a >= 6/5 of b, for prices as [numerator, denominator]."""
    return SPIKE[1] * a[0] * b[1] >= SPIKE[0] * b[0] * a[1]


def _bps(a, b) -> int:
    """How far a is from b, in basis points, rounded toward zero."""
    num, den = a[0] * b[1] * 10000, b[0] * a[1]
    return num // den - 10000 if num >= den * 10000 else -((den * 10000 - num) // den)


def spikes(path: list) -> list:
    """Indices of the spike points of a path of prices: at least 6/5 above something before it and something after
    it, or at least 6/5 below both."""
    out = []
    for i in range(1, len(path) - 1):
        before, after, here = path[:i], path[i + 1:], path[i]
        up = any(_ge(here, p) for p in before) and any(_ge(here, p) for p in after)
        down = any(_ge(p, here) for p in before) and any(_ge(p, here) for p in after)
        if up or down:
            out.append(i)
    return out


def analyse(facts: dict) -> dict:
    """The ruling from what the chain shows. Pure: unit tested."""
    pools_out, windows = [], []
    for p in facts["pools"]:
        events = p["events"]
        path = ([p["start"]] if p.get("start") else []) + [e[1:] for e in events]
        offset = 1 if p.get("start") else 0
        hits = spikes(path)
        moves = [_bps(x, path[0]) for x in path]
        entry = {"pool": p["pool"], "kind": p["kind"], "start_from": p["start_from"] if p.get("start") else "none",
                 "moves_bps": moves, "spiked": bool(hits)}
        if hits:
            i = max(hits, key=lambda k: (min(max(abs(_bps(path[k], x)) for x in path[:k]), max(abs(_bps(path[k], x)) for x in path[k + 1:])), -k))
            entry["peak_bps"] = moves[i]
            entry["back_bps"] = moves[-1]
            for k in hits:
                lo = events[k - offset][0]
                hi = events[k - offset + 1][0]
                windows.append((lo, hi, p["pool"]))
        pools_out.append(entry)
    out = {"pools": pools_out}
    if not windows:
        return dict(out, verdict=CLEAN)
    inside = set(facts["markets"]) | {ZERO, facts["from"]} | ({facts["to"]} if facts["to"] else set()) | ({facts["created"]} if facts["created"] else set())
    net = {}
    for _, token, frm, to, value in facts["transfers"]:
        v = int(value)
        net[(frm, token)] = net.get((frm, token), 0) - v
        net[(to, token)] = net.get((to, token), 0) + v
    payers = {}
    for i, token, frm, to, value in facts["transfers"]:
        if frm in inside or net.get((frm, token), 0) >= 0:
            continue
        for lo, hi, pool in windows:
            if lo < i < hi:
                k = (frm, token)
                if k not in payers:
                    payers[k] = {"payer": frm, "token": token, "paid": 0, "net": str(net[k]), "first_log": i, "pool": pool}
                payers[k]["paid"] += int(value)
                break
    named = sorted(payers.values(), key=lambda x: (x["first_log"], x["payer"], x["token"]))[:MAX_PAYERS]
    for x in named:
        x["paid"] = str(x["paid"])
    return dict(out, verdict=MANIPULATED if named else PUSHED, payers=named)


def _pct(bps: int) -> str:
    sign = "+" if bps >= 0 else "-"
    return sign + str(abs(bps) // 100) + "." + str(abs(bps) % 100).rjust(2, "0") + "%"


def judge(chain: int, first, second) -> dict:
    """The verdict from what two RPCs show. Pure: unit tested."""
    if chain not in CHAINS:
        return {"verdict": UNCHECKABLE, "why": "the court reads no chain with id " + str(chain) + "."}
    if first is None or second is None:
        return {"verdict": UNREADABLE, "why": "a source could not be read."}
    if not first.get("found") or not second.get("found"):
        if first.get("found") != second.get("found"):
            return {"verdict": SPLIT, "why": "one RPC shows the transaction and the other does not yet."}
        return {"verdict": PENDING, "why": "neither RPC shows this transaction; it may be unknown, or not mined yet."}
    keys = ("block", "ok", "from", "to", "created", "pools", "transfers", "markets", "too_many")
    if any(first.get(k) != second.get(k) for k in keys):
        return {"verdict": SPLIT, "why": "the two RPCs do not show the same transaction, or the same pools before it."}
    depth = CHAINS[chain][3]
    if min(first["head"], second["head"]) - first["block"] < depth:
        return {"verdict": PENDING, "why": "the block is not " + str(depth) + " blocks deep yet; ask again shortly."}
    if not first["ok"]:
        return {"verdict": UNCHECKABLE, "why": "the transaction failed, so it moved no price."}
    if first.get("too_many"):
        return {"verdict": UNCHECKABLE, "why": "the transaction touched more than " + str(MAX_POOLS) + " pools, or one pool more than "
                + str(MAX_EVENTS) + " times; the court does not rule on part of a transaction."}
    if not first["pools"]:
        return {"verdict": UNCHECKABLE, "why": "the transaction touched no Uniswap V2 or V3 style pool, the only prices the court reads."}
    got = analyse(first)
    got.update({"chain": chain, "block": first["block"], "from": first["from"], "to": first["to"] or first["created"]})
    hit = [p for p in got["pools"] if p["spiked"]]
    if got["verdict"] == CLEAN:
        widest = max((m for p in got["pools"] for m in p["moves_bps"]), key=abs, default=0)
        got["why"] = ("Read " + str(len(got["pools"])) + " pool(s); none was pushed 20% and put back within the transaction "
                      "(the widest move was " + _pct(widest) + ").")
        return got
    p = hit[0]
    head = ("Pool " + p["pool"] + " went " + _pct(p["peak_bps"]) + " from where it stood before the transaction and ended "
            + _pct(p["back_bps"]) + ": pushed and put back inside one transaction.")
    if got["verdict"] == PUSHED:
        got["why"] = head + " Nobody outside the trade paid out while it stood there."
        return got
    x = got["payers"][0]
    got["why"] = (head + " While it stood there " + x["payer"] + " paid out " + x["paid"] + " units of token " + x["token"]
                  + " and ended the transaction short of it" + (" (" + str(len(got["payers"]) - 1) + " more payer(s) named)." if len(got["payers"]) > 1 else "."))
    return got


def evidence(chain: int, tx: str, got: dict) -> str:
    """A digest of what the round agreed: anyone can recompute it from the chain."""
    body = json.dumps({"chain": chain, "tx": tx, "verdict": got.get("verdict"), "block": got.get("block"),
                       "pools": got.get("pools"), "payers": got.get("payers")}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def check(chain: int, tx: str) -> dict:
    first = second = None
    if chain in CHAINS:
        _, a, b, _ = CHAINS[chain]
        first = read(a, tx)
        second = read(b, tx) if first is not None else None
    got = judge(chain, first, second)
    got["evidence"] = evidence(chain, tx, got)
    return got


class Spike(gl.contract.Contract):
    # "chain:tx" -> ruling JSON
    rulings: gl.storage.TreeMap[str, str]
    ids: gl.storage.DynArray[str]

    def __init__(self) -> None:
        pass

    @gl.public.write
    def rule(self, chain_id: int, tx_hash: str) -> str:
        """Rule on whether transaction tx_hash on chain chain_id pushed a pool's price and put it back, and who paid
        out while it stood there. Open to anybody; a ruling is final."""
        tx = tx_of(tx_hash)
        try:
            chain = int(chain_id)
        except Exception:
            chain = -1
        if chain not in CHAINS:
            return json.dumps({"ok": False, "error": "the court reads chains " + ", ".join(str(c) for c in CHAINS)})
        if not tx:
            return json.dumps({"ok": False, "error": "give the transaction hash as 0x and 64 hex characters"})
        if self.rulings.get(str(chain) + ":" + tx, None) is not None:
            return json.dumps({"ok": False, "error": "the court has already ruled on this transaction"})

        def lead() -> dict:
            return check(chain, tx)

        def agree(leaders_res) -> bool:
            if not isinstance(leaders_res, gl.vm.Return) or not isinstance(leaders_res.calldata, dict):
                return False
            # every field of a ruling is arithmetic on the chain's records, so the whole of it must match: a leader
            # cannot keep the right verdict and evidence while changing a payer or a path
            return check(chain, tx) == leaders_res.calldata

        got = gl.vm.run_nondet(lead, agree)
        verdict = str(got.get("verdict", "")) if isinstance(got, dict) else ""
        if verdict not in FINAL:
            return json.dumps({"ok": False, "verdict": verdict, "error": str(got.get("why", "a source could not be read.")) + " Nothing changed."})
        record = dict(got)
        record.update({"tx": tx, "chain_name": CHAINS[chain][0], "ruled_at": _now(), "by": gl.message.sender_address.as_hex.lower(),
                       "sources": list(CHAINS[chain][1:3])})
        self.ids.append(str(chain) + ":" + tx)
        self.rulings[str(chain) + ":" + tx] = json.dumps(record)
        return json.dumps({"ok": True, "verdict": verdict, "why": got.get("why", ""), "evidence": got.get("evidence", "")})

    # ------------------------------------------------------------------ reads

    @gl.public.view
    def verdict(self, chain_id: int, tx_hash: str) -> str:
        """The ruling, or {"exists": false}."""
        stored = self.rulings.get(str(int(chain_id)) + ":" + tx_of(tx_hash), None)
        return stored if stored is not None else json.dumps({"exists": False})

    @gl.public.view
    def manipulated(self, chain_id: int, tx_hash: str) -> bool:
        """True only for a final MANIPULATED ruling."""
        stored = self.rulings.get(str(int(chain_id)) + ":" + tx_of(tx_hash), None)
        return stored is not None and json.loads(stored).get("verdict") == MANIPULATED

    @gl.public.view
    def paid_out(self, chain_id: int, tx_hash: str, address: str) -> bool:
        """True only if a MANIPULATED ruling names `address` as a party that paid out while the price stood pushed:
        what a cover pool checks before paying the protocol it insures."""
        stored = self.rulings.get(str(int(chain_id)) + ":" + tx_of(tx_hash), None)
        if stored is None:
            return False
        r, who = json.loads(stored), addr_of(address)
        return r.get("verdict") == MANIPULATED and bool(who) and any(x.get("payer") == who for x in r.get("payers", []))

    @gl.public.view
    def policy(self) -> str:
        return json.dumps({
            "prices": "every Uniswap V2 style pool (Sync) and V3 style pool (Uniswap or PancakeSwap Swap) the transaction touched, after each event",
            "start": "the pool's last event earlier in the same block, else getReserves or slot0 at the block before",
            "spike": "a point at least 20% above something before it and something after it in the same pool, or 20% below both",
            "payer": "an address that sent a token while a pool stood at a spike and ended the transaction short of that token; "
                     "never a market that traded, the zero address, the sender, or the contract it called or created",
            "verdicts": {MANIPULATED: "a spike and a payer", PUSHED: "a spike and no payer", CLEAN: "no spike"},
            "no_ruling": [PENDING, UNCHECKABLE, SPLIT, UNREADABLE], "model": "none",
            "chains": {str(k): {"name": v[0], "depth": v[3], "sources": [v[1], v[2]]} for k, v in CHAINS.items()},
        })

    @gl.public.view
    def page(self, start: int, count: int) -> str:
        total = len(self.ids)
        begin = max(0, int(start))
        want = min(50, max(1, int(count)))
        out = []
        pos = total - 1 - begin
        while pos >= 0 and len(out) < want:
            out.append(json.loads(self.rulings[self.ids[pos]]))
            pos -= 1
        return json.dumps({"total": total, "items": out})
