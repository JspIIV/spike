# Spike

**Internet Court rulings on whether a transaction pushed a pool's price and put it back inside itself, and who paid
out while the price stood there. Every pool the transaction touched, where each stood just before it, and every token
it moved come from two RPCs that must agree; the verdict is MANIPULATED, PUSHED or CLEAN, in integer arithmetic, and
no model is asked.**

An Intelligent Contract primitive for oracle manipulation. Internet Court · GenLayer · Uniswap V2 and V3 style pools.

A lending market that reads a pool's spot price can be emptied in one transaction: borrow a flash loan, push the pool,
borrow against the pushed price, push it back, repay. Afterwards the protocol, its users and its insurers have a block
explorer and a thread of screenshots, and no contract can act on either. Spike makes the transaction itself the
evidence and the ruling something other contracts gate on: a cover pool that pays the vault it insures when that vault
is named as a payer, a DAO that pauses a market, a risk desk that scores the integrations reading spot prices.

- **The court (GenLayer Bradbury Phase 3):** [`0x66a626D283c7333d6A3a17439b4E7faad5375E40`](https://scan.bradbury.genlayer.com/address/0x66a626D283c7333d6A3a17439b4E7faad5375E40)
- **Skill:** [`SKILL.md`](SKILL.md)

```text
anybody ──rule(chain, tx)──▶ Spike (GenLayer)
            ├─ the path:    the receipt's Sync and Swap events: every V2 and V3 style pool, its price after each one
            ├─ the start:   the pool's last event earlier in the same block (eth_getLogs for that block), or else
            │               getReserves / slot0 at the block before, all pools in one Multicall3 call
            ├─ the payouts: every ERC-20 Transfer in the receipt, and each address's net change per token
            └─ both RPCs:   read all of it; any difference is SPLIT, never a verdict
         every validator repeats every read and must reach the same ruling, field for field
other contracts ──verdict(…) / manipulated(…) / paid_out(…)──▶ the stored ruling
```

## How it rules

`rule(chain_id, tx_hash)` is open to anybody. Nothing else is supplied: no price, no pool, no victim.

A **spike** is a point of a pool's path at least 20% above something before it and something after it in the same
pool, or at least 20% below both. The price was pushed and put back inside the transaction. A one-way move of any
size is not a spike.

A **payer** is an address that sent an ERC-20 while a pool stood at a spike (between that event and the pool's next
one) and ended the transaction short of that token. Never a payer: an address that traded as a market (it emitted
`Sync`, a V2 or V3 `Swap`, Curve's `TokenExchange` or Balancer's `Swap`), the zero address, the sender, the contract
it called or the contract it created. A flash lender repaid with a fee, or a helper that passes on what it was sent,
ends level or ahead and is not a payer either.

| Verdict | When |
|---|---|
| `MANIPULATED` | a spike, and at least one payer (up to eight are named, each with the token, what it sent during the spike, and its net change) |
| `PUSHED` | a spike, and no payer: the trade took the value from the pool itself, or nobody lost |
| `CLEAN` | no pool the court reads spiked |

No ruling is stored, and the call can be made again where that makes sense, when:

| State | When |
|---|---|
| `PENDING` | neither RPC shows the transaction, or its block is not yet buried (12 blocks on Ethereum, 64 on Polygon, 60 on Base) |
| `UNCHECKABLE` | the transaction failed, touched no pool the court reads, touched more than 24 pools or one pool more than 200 times, or the chain is not listed |
| `SPLIT` | the two RPCs show a different receipt, or a pool standing somewhere else before it |
| `UNREADABLE` | a source could not be read |

**No model is asked anything.** Prices are kept as exact fractions (`reserve1 / reserve0` from `Sync`, `sqrtPriceX96²`
from `Swap`) and compared in integers, so every validator reaches exactly the same digits.

## Why it holds

- **Nobody supplies a fact.** Only the transaction is named. The pools, the prices, the start and the payouts all come
  from the chain.
- **The start is the chain's, not a guess.** A pool's last event earlier in the same block, or its own state at the
  end of the block before, read from both RPCs.
- **Two operators, one answer.** Both RPCs read the receipt, the block's pool events and every start; any difference
  is `SPLIT`.
- **No partial rulings.** A transaction too large to read in full gets no ruling, never a `CLEAN` built from part of
  it: hiding a spike behind 24 decoy pools gets nothing.
- **A contract that only pretends to be a pool** (its `getReserves` reverts) cannot keep a ruling away: its path
  starts at its first event.
- **The whole ruling is agreed.** Validators compare the entire result, so a leader cannot keep the right verdict and
  evidence while writing in a different payer. The unit tests try exactly that.
- **A ruling is final.** Asking again changes nothing. Each ruling stores the sources it read and an evidence digest.

## Proven on Bradbury, with real transactions

`scripts/prove.mjs`, with every transaction in `results/proof.json`. pchg, a stranger to every one of them, asks the
court.

| Case | Transaction | Court (Bradbury) | Verdict |
|---|---|---|---|
| Warp Finance, Ethereum, 2020-12-17 | [`0x8bb8dc5c`](https://etherscan.io/tx/0x8bb8dc5c7c830bac85fa48acad2505e9300a91c3ff239c9517d0cae33b595090) | [`0xdcfc02c5`](https://scan.bradbury.genlayer.com/tx/0xdcfc02c5e9f31c6476d5b67a4e4ae946dc6104a837e3bcd896dfdf7f173992c9) | **MANIPULATED**: DAI/WETH pushed +2,005.94% and back to -2.62%; `0xae465fd3` paid 3,917,983 USDC and `0x6046c3ab` paid 3,862,646 DAI while it stood there, and both ended short |
| Cheese Bank, Ethereum, 2020-11-06 | [`0x600a869a`](https://etherscan.io/tx/0x600a869aa3a259158310a233b815ff67ca41eab8961a49918c2031297a02f1cc) | [`0xb2c5f2f8`](https://scan.bradbury.genlayer.com/tx/0xb2c5f2f8bc9c697777a7ff5b2154dfbe34e56a3ba63096015d60d28a1926ce29) | **MANIPULATED**: CHEESE/WETH pushed +2,209,546% and back to +151.58%; three addresses paid 2,068,252 USDC, 1,237,995 USDT and 87,586 DAI |
| Arrakis G-UNI vault, Ethereum, 2026-08-23 (Uniswap V3) | [`0x6ae3af4b`](https://etherscan.io/tx/0x6ae3af4b2f25a56594de99cfb31369150dd9ac059c49efe04b9e3e0163dbc672) | [`0x7bec5ea5`](https://scan.bradbury.genlayer.com/tx/0x7bec5ea511670936c6c2344b71c37df1b4e13b1f1d6d009b260f0920c6be7a2e) | **MANIPULATED**: the pool pushed -99.99% and back to -12.26%; `0x7c687f77` paid 2,501.8 WETH during the spike and ended 5.49 WETH short |
| Float Protocol, Ethereum, 2026-08-31 (Uniswap V3) | [`0x3d7549db`](https://etherscan.io/tx/0x3d7549db65344da2a41067e17791b17fac16ec6b8e5132e82e243f6541de5cff) | [`0x0298e114`](https://scan.bradbury.genlayer.com/tx/0x0298e114b2268675598a1f98da72053eebb193d2650bcce71a30814f909f1079) | **MANIPULATED**: the pool pushed +5,561.38% and back to +0.00%; two addresses paid out FLOAT and WETH while it stood there |
| ElevateFi, Polygon, 2026-05-19 | [`0x2bd7213a`](https://polygonscan.com/tx/0x2bd7213a764dd93d18dedeca7f4e0cf5c3cdce1739d79b53e41b72ec9efed87e) | [`0x6f013538`](https://scan.bradbury.genlayer.com/tx/0x6f0135384e0eaeb97fdb45f4e8f5d115ce07bbd783d7f2365b5451c59b91c307) | **PUSHED**: the pool pushed -99.90% and back to -19.50%; no lender paid: the pool itself paid 1.35 million DAI, so its own liquidity providers lost |
| an ordinary Uniswap V2 swap, Ethereum | [`0xc7b1f5d8`](https://etherscan.io/tx/0xc7b1f5d89a723c5292db6188706a1477cc81b0488850dc44ab1ac93fa05730ee) | [`0xba6891c6`](https://scan.bradbury.genlayer.com/tx/0xba6891c68e7b7c7c13dd23e7408f151a6afd8ea145fa943e1c2a6ca93bb79bd7) | **CLEAN**: two pools, the widest move +0.19% |
| a trade routed through 14 pools, Ethereum | [`0x53a5583c`](https://etherscan.io/tx/0x53a5583c5a99015777994e6915e43c14d95a984c55f92b8f0b8738ae6f9c9c35) | [`0xb3f314f2`](https://scan.bradbury.genlayer.com/tx/0xb3f314f2ab90f7c156118d5f768574c27f0de6e8f345c81f10a6d4d99564ddbb) | **CLEAN**: fourteen pools, one moved -21.52% one way |
| a swap on Base that moved a thin pool | [`0xedbc46cf`](https://basescan.org/tx/0xedbc46cf3c71c3a34508892525b9da1c0a38ad951f6a71073e2e0bccc7e25223) | [`0x3fb8ed3b`](https://scan.bradbury.genlayer.com/tx/0x3fb8ed3b5f8e3322715557c7d3de2f1f23587c268bbdd5210208997f41a41e86) | **CLEAN**: +51.66% one way: a move, not a spike |
| a hash Ethereum never saw | | [`0x1cefb52d`](https://scan.bradbury.genlayer.com/tx/0x1cefb52d09ec8a076c091b3607b9c8a5e6210882bcc9e2f7e21780987285b2c4) | nothing stored |
| a plain ETH transfer, which touches no pool | | [`0x7cbf51b7`](https://scan.bradbury.genlayer.com/tx/0x7cbf51b749ceeda9cf8b91ab9ac3b85393ab83303ed3d36eda45e8b6aa8ca341) | nothing stored |
| a chain the court does not read | | [`0x84266605`](https://scan.bradbury.genlayer.com/tx/0x842666051af046a64a29ffe423197ee02c10183894a610ac00a25818f959cb72) | nothing stored |
| asking again about Warp | | [`0x820701c6`](https://scan.bradbury.genlayer.com/tx/0x820701c6cc374090709098620d4c963d44c309b608c8110036e86f3011c47761) | the ruling stays as it was |

Around them: `manipulated()` is true for Warp and false for the PUSHED and CLEAN rulings; `paid_out()` is true for
the first address Warp's ruling names and false for the attacker who sent the transaction; every ruling carries its pools, their paths and
an evidence digest; the court lists exactly the eight rulings. All 18 checks pass.

The payers are what the chain shows, not a list taken from a post-mortem: the two Warp payers sent about 7.8 million
dollars in USDC and DAI between the push and the push back.

`node scripts/verify.mjs` needs no keys: it compares the deployed source with `contracts/spike.py` byte for byte and
reads the status of every transaction above.

## Found while proving it

The first deployment (`0xbC30135C...`, kept in `deployment.json` under `previous`, its run in `results/first_deploy/`)
read each pool's start with separate `eth_call`s, three to a request. Seven of its eight rulings landed. The trade
through fourteen pools did not: four rounds ended `UNREADABLE` with nothing stored, as designed, because about seven
requests in a burst to Tenderly's public gateway come back `429 Too Many Requests` (a single batch of the fourteen
calls is refused the same way). The court now reads every pool's start in one `Multicall3.aggregate3` call at the
block before, each call allowed to fail, so a transaction costs three requests per RPC however many pools it touched.
Blocks from before Multicall3 existed (the 2020 attacks) fall back to calls of three, which those small transactions
can afford.

Arbitrum is not listed: drpc's public Arbitrum endpoint refuses `eth_call` at old blocks, and the court will not rule
from one source.

## Tests

`python tests/spike_rules.py`: 46 checks through the real contract code against a stub of the runtime that serves
receipts, block logs, old state and Multicall3. Every verdict and the 20% edge from both sides (19% is CLEAN, exactly
20% is a spike), a spike downward, a 2,209,546% spike measured exactly, a move left where it was; every address that
is never a payer (the sender, the contract called, a contract created by the transaction, the zero address, the pool,
a Curve pool trading, a helper passing tokens on, a flash lender repaid with a fee) and payouts before the spike or
after the price came back; the start from an earlier event in the block, ignoring later ones, from `slot0` for a V3
pool, from Multicall3 in one call, from calls of three before Multicall3, and a fake pool whose `getReserves` reverts;
every no-ruling state (shallow block, unknown hash, failed transaction, no pool, too many pools, RPCs that disagree on
the logs or on a start, an RPC down, an RPC refusing logs, an unread chain, a malformed hash); finality; and two lying
leaders, one claiming CLEAN and one writing in a different payer, both voted down. `--live` runs the same code on the
eight real transactions above.

## Use it from another contract

```python
court = gl.contract.get_at(gl.Address(SPIKE)).view()
if court.paid_out(1, attack_tx, INSURED_VAULT):
    ...  # pay the cover: the chain shows this vault paid out while the price stood pushed
```

`manipulated(chain, tx)` is true only for a final MANIPULATED ruling; `verdict(chain, tx)` returns the whole ruling.

## Reproduce

```bash
npm install
python tests/spike_rules.py
python tests/spike_rules.py --live
node scripts/verify.mjs
```

## Where it stops, plainly

- It rules on prices inside one transaction. A manipulation spread over several transactions or blocks is not a
  spike, and a sandwich is not one either.
- It reads Uniswap V2 style and V3 style pools (including PancakeSwap V3). A Curve, Balancer or Algebra pool's price is
  not read; their swaps still count as markets, never as payers.
- A payer is a fact about token flows: who sent a token while the price stood pushed and ended short of it. Whether
  that address is a victim is for the reader, which is why `paid_out` takes the address to check.
- Native coin payouts carry no ERC-20 Transfer, so they are not seen.
- Ethereum, Polygon and Base. Anything else is refused, never guessed.
- It rules; it moves no money.

## Licence

MIT.
