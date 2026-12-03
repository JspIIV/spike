---
name: spike-manipulation-rulings
description: Get an Internet Court ruling on whether a transaction pushed a DEX pool's price and put it back inside itself (the shape of a flash loan oracle attack), and which party outside the trade paid out while the price stood pushed. GenLayer validators read the transaction, every Uniswap V2 and V3 style pool it touched, and where each pool stood just before it, from two RPCs that must agree, and rule MANIPULATED, PUSHED or CLEAN in integer arithmetic, with no model asked. Use when a cover pool, a DAO or a risk desk must act on "was this an oracle manipulation, and who lost" without trusting a post-mortem thread.
---

# Spike: Internet Court rulings on in-transaction price manipulation

## Deployed on GenLayer Bradbury Phase 3

| Contract | Address | Source |
|---|---|---|
| Spike (Intelligent Contract, the court) | `0x66a626D283c7333d6A3a17439b4E7faad5375E40` | `contracts/spike.py` |

RPC: `https://rpc.bradbury.genlayer.com` (genlayer-js 2.1.0; reads only, sends go to `https://rpc.testnet-chain.genlayer.com`). A ruling is final about half an hour after its round. Explorer: `https://scan.bradbury.genlayer.com`.

## What it can rule on

| Chain | RPCs read (both must agree) | Blocks a ruling waits for |
|---|---|---|
| Ethereum (1) | rpc.mevblocker.io, gateway.tenderly.co/public/mainnet | 12 |
| Polygon (137) | gateway.tenderly.co/public/polygon, polygon.drpc.org | 64 |
| Base (8453) | base.drpc.org, gateway.tenderly.co/public/base | 60 |

Any successful transaction on those chains that touched at least one pool the court reads: Uniswap V2 style pools
(any fork that emits `Sync`) and Uniswap V3 style pools (Uniswap and PancakeSwap V3 `Swap`), at most 24 pools and 200
events per pool. Larger transactions get no ruling rather than a partial one.

## How it rules

1. **The path.** For every pool, the price after each of its events in the transaction: `reserve1 / reserve0` from
   `Sync`, `sqrtPriceX96²` from `Swap`, kept as exact fractions.
2. **The start.** Where the pool stood just before the transaction: its last event earlier in the same block, or else
   `getReserves()` / `slot0()` read at the block before, all pools in one Multicall3 call (separate calls for blocks
   before Multicall3 existed).
3. **A spike** is a point of a path at least 20% above something before it and something after it in the same pool,
   or 20% below both. A one-way move of any size is not a spike.
4. **A payer** is an address that sent an ERC-20 while a pool stood at a spike (between that event and the pool's next
   one) and ended the transaction short of that token. Never a payer: any address that traded as a market (`Sync`,
   V2 or V3 `Swap`, Curve `TokenExchange`, Balancer `Swap`), the zero address, the sender, the contract it called or
   created.

| Verdict | When |
|---|---|
| `MANIPULATED` | a spike, and at least one payer (up to 8 are named) |
| `PUSHED` | a spike, and no payer: the trade itself took the value, or nobody lost |
| `CLEAN` | no pool the court reads spiked |

No ruling is stored when the answer is `PENDING` (unknown or not yet buried), `UNCHECKABLE` (failed, no pool read,
too large, chain not listed), `SPLIT` (the two RPCs disagree) or `UNREADABLE` (a source could not be read). `PENDING`,
`SPLIT` and `UNREADABLE` can be asked again.

## Workflow

1. **Anybody asks the court:**
   ```js
   const fee = await fees(client);   // see scripts/net.mjs
   await client.writeContract({ address: SPIKE, functionName: 'rule', args: [1, txHash], fees: fee });
   ```
2. **Gate on the ruling:**
   ```js
   const hit = await client.readContract({ address: SPIKE, functionName: 'manipulated', args: [1, txHash] });
   const ours = await client.readContract({ address: SPIKE, functionName: 'paid_out', args: [1, txHash, insuredVault] });
   const ruling = JSON.parse(await client.readContract({ address: SPIKE, functionName: 'verdict', args: [1, txHash] }));
   ```
   From another Intelligent Contract:
   ```python
   court = gl.contract.get_at(gl.Address(SPIKE)).view()
   if court.paid_out(1, tx_hash, insured_vault):
       ...  # pay the cover, pause the market
   ```

## Ruling payload (`verdict(chain, tx)`)

| Field | Meaning |
|---|---|
| `verdict` | `MANIPULATED`, `PUSHED` or `CLEAN`; `{"exists": false}` if never ruled |
| `pools` | each pool read: `pool`, `kind` (`v2` / `v3`), `start_from` (`block`, `state` or `none`), `moves_bps` (the path against the start), `spiked`, and for a spiked pool `peak_bps` and `back_bps` |
| `payers` | each payer: `payer`, `token`, `paid` (raw units sent during the spike), `net` (its net change over the transaction), `first_log`, `pool` |
| `block`, `from`, `to` | where the transaction sits, who sent it, the contract it called or created |
| `evidence` | sha256 over the verdict, block, pools and payers; anyone can recompute it from the chain |
| `sources`, `why`, `by`, `ruled_at` | the two RPCs read, a plain sentence, who asked, when |

## Where it stops

- It rules on prices inside one transaction. A manipulation spread over several transactions or blocks is not a spike.
- It reads V2 and V3 style pools only. A Curve, Balancer or Algebra pool's price is not read (their swaps still count
  as markets, never as payers).
- A payer is a fact about token flows: who sent a token while the price stood pushed and ended short of it. Whether
  that address is a victim is for the reader; `paid_out` lets an insurer check its own vault by address.
- Native coin payouts carry no ERC-20 Transfer, so they are not seen.
