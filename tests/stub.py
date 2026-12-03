"""A stub of the GenLayer runtime, enough to run contracts/spike.py in plain Python.

The chain is served from memory, or the real RPCs when live=True (reads only: no chain is ever written).
"""

import io
import json
import os
import subprocess
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
CONTRACT = os.path.join(HERE, "..", "contracts", "spike.py")


class _Store:
    def __init__(self, kind): self.kind = kind
    def __class_getitem__(cls, item): return cls("map" if isinstance(item, tuple) else "list")
    def make(self): return {} if self.kind == "map" else []


class _Address:
    def __init__(self, h): self.as_hex = str(h)


class _Return:
    def __init__(self, calldata): self.calldata = calldata


class RoundFailed(Exception):
    pass


class _Res:
    def __init__(self, status, body): self.status, self.body = status, body


def _curl(url, body=None, headers=None):
    # curl, not urllib: some public RPCs refuse Python's default client
    cmd = ["curl", "-s", "-m", "60", "-w", "\n%{http_code}"]
    for k, v in (headers or {}).items():
        cmd += ["-H", k + ": " + (v.decode() if isinstance(v, bytes) else v)]
    if body is not None:
        cmd += ["-X", "POST", "--data-binary", "@-"]
    out = subprocess.run(cmd + [url], input=body, capture_output=True).stdout
    raw, _, code = out.rpartition(b"\n")
    return _Res(int(code or 0), raw)


MULTICALL3 = "0xca11bde05977b3631167028862be2a173976ca11"


class Chain:
    """One RPC's view of a chain: a head, receipts, logs per block, and eth_call answers keyed by (to, data, block)."""

    def __init__(self, head=0):
        self.head, self.receipts, self.logs, self.calls = head, {}, {}, {}
        self.down, self.broken = False, set()     # broken: methods that answer with a JSON-RPC error
        self.multicall = None   # the block Multicall3 exists from, or None for a chain without it

    def aggregate3(self, data, block):
        """Multicall3.aggregate3, answered from self.calls: each call's success and returned bytes."""
        raw = bytes.fromhex(data[10:])
        word = lambda at: int.from_bytes(raw[at:at + 32], "big")
        base = word(0)
        n = word(base)
        results = []
        for k in range(n):
            at = base + 32 + word(base + 32 + 32 * k)
            target = "0x" + raw[at + 12:at + 32].hex()
            off = word(at + 64)
            size = word(at + off)
            sel = "0x" + raw[at + off + 32:at + off + 32 + size].hex()
            got = self.calls.get((target, sel, block))
            results.append((got is not None, bytes.fromhex(got[2:]) if got else b""))
        enc = lambda v: v.to_bytes(32, "big")
        parts, tails = [], b""
        for ok, ret in results:
            pad = ret + b"\x00" * (-len(ret) % 32)
            tup = enc(1 if ok else 0) + enc(64) + enc(len(ret)) + pad
            parts.append(len(results) * 32 + len(tails))
            tails += tup
        out = enc(32) + enc(len(results)) + b"".join(enc(x) for x in parts) + tails
        return "0x" + out.hex()

    def answer(self, req):
        method, params = req["method"], req["params"]
        if method in self.broken:
            return {"jsonrpc": "2.0", "id": req["id"], "error": {"code": -32000, "message": "refused"}}
        if method == "eth_blockNumber":
            result = hex(self.head)
        elif method == "eth_getTransactionReceipt":
            result = self.receipts.get(params[0])
        elif method == "eth_getLogs":
            f = params[0]
            want = {a.lower() for a in f["address"]}
            topics = set(f["topics"][0])
            result = [l for l in self.logs.get(int(f["fromBlock"], 16), []) if l["address"].lower() in want and l["topics"][0] in topics]
        elif method == "eth_call" and params[0]["to"].lower() == MULTICALL3 and self.multicall is not None:
            if int(params[1], 16) < self.multicall:
                result = "0x"           # not deployed yet at that block: no code answers with nothing
            else:
                result = self.aggregate3(params[0]["data"], params[1])
        elif method == "eth_call":
            key = (params[0]["to"].lower(), params[0]["data"], params[1])
            if key not in self.calls:
                return {"jsonrpc": "2.0", "id": req["id"], "error": {"code": 3, "message": "execution reverted"}}
            result = self.calls[key]
        else:
            result = None
        return {"jsonrpc": "2.0", "id": req["id"], "result": result}


class Web:
    def __init__(self, live=False):
        self.live = live
        self.chains = {}     # url -> Chain
        self.pages = {}      # url prefix -> (status, doc)
        self.calls = []      # (url, [methods]) per HTTP request; ("GET", url) for pages

    def get(self, url, headers=None):
        self.calls.append(("GET", url))
        if self.live:
            return _curl(url, headers=headers)
        for prefix, (status, doc) in self.pages.items():
            if url.startswith(prefix):
                return _Res(status, json.dumps(doc).encode())
        return _Res(404, b'{"message":"not found"}')

    def post(self, url, body=b"", headers=None):
        doc = json.loads(body)
        reqs = doc if isinstance(doc, list) else [doc]
        self.calls.append((url, [r["method"] for r in reqs]))
        if self.live:
            return _curl(url, body=body, headers=headers)
        chain = self.chains.get(url)
        if chain is None or chain.down:
            raise IOError("unreachable")
        out = [chain.answer(r) for r in reqs]
        return _Res(200, json.dumps(out if isinstance(doc, list) else out[0]).encode())


class _VM:
    Return = _Return

    def run_nondet(self, lead, agree):
        leader = lead()
        if not agree(_Return(leader)):
            raise RoundFailed("validators did not agree")
        return leader


def load(live=False):
    gl = types.ModuleType("genlayer")
    gl.public = types.SimpleNamespace(write=lambda fn: fn, view=lambda fn: fn)
    gl.message = types.SimpleNamespace(sender_address=_Address("0x" + "1" * 40))
    gl.nondet = types.SimpleNamespace(web=Web(live))
    gl.vm = _VM()
    gl.storage = types.SimpleNamespace(TreeMap=_Store, DynArray=_Store)
    gl.contract = types.SimpleNamespace(Contract=object)
    gl.Address = _Address
    sys.modules["genlayer"] = gl
    module = types.ModuleType("spike_under_test")
    exec(compile(io.open(CONTRACT, encoding="utf-8").read(), CONTRACT, "exec"), module.__dict__)
    return module, gl


def fresh(module):
    c = module.Spike.__new__(module.Spike)
    for field, declared in module.Spike.__annotations__.items():
        if isinstance(declared, _Store):
            setattr(c, field, declared.make())
    c.__init__()
    return c
