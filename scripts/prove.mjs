// Prove Spike on GenLayer Bradbury with real transactions. pchg, a stranger to every one of them, asks the court;
// nothing else is needed: each transaction, its pools and where they stood before it come from two RPCs of its chain.
// Resumable (results/state.json).
//   PCHG=<keystore password> node scripts/prove.mjs
import { Wallet } from 'ethers';
import fs from 'fs'; import os from 'os'; import path from 'path'; import url from 'url';
import { client, reader, fees } from './net.mjs';

const ROOT = path.join(path.dirname(url.fileURLToPath(import.meta.url)), '..');
const dep = JSON.parse(fs.readFileSync(path.join(ROOT, 'deployment.json'), 'utf8'));
const AT = dep.address;
if (!process.env.PCHG) { console.error('set PCHG to the keystore password'); process.exit(1); }
const w = await Wallet.fromEncryptedJson(fs.readFileSync(path.join(os.homedir(), '.genlayer', 'keystores', 'pchg.json'), 'utf8'), process.env.PCHG);
const gl = client(w.privateKey);
const anybody = reader();
const STATE = path.join(ROOT, 'results', 'state.json');
fs.mkdirSync(path.join(ROOT, 'results'), { recursive: true });
const st = fs.existsSync(STATE) ? JSON.parse(fs.readFileSync(STATE, 'utf8')) : {};
const save = () => fs.writeFileSync(STATE, JSON.stringify(st, null, 2));
const out = (st.transcript = []), checks = (st.checks = []), txs = st.txs || (st.txs = []);
const say = (l) => { console.log(l); out.push(l); save(); };
const check = (label, ok, detail = '') => { checks.push({ label, ok: !!ok, detail }); say(`  ${ok ? 'PASS' : 'FAIL'}  ${label}${detail ? ' | ' + detail : ''}`); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
// Bradbury's RPC answers with an error page now and then: a read is asked again, a send never is.
async function retry(fn, tries = 8) {
  for (let i = 1; ; i++) {
    try { return await fn(); } catch (e) { if (i >= tries) throw e; await sleep(4000 * i); }
  }
}
const read = (fn, args) => retry(() => anybody.readContract({ address: AT, functionName: fn, args }));

const ETH = 1, POLYGON = 137, BASE = 8453;
const WARP = '0x8bb8dc5c7c830bac85fa48acad2505e9300a91c3ff239c9517d0cae33b595090';
const CASES = [
  { key: 'WARP', chain: ETH, tx: WARP, want: 'MANIPULATED', label: 'Warp Finance, Ethereum, 2020-12-17' },
  { key: 'CHEESE', chain: ETH, tx: '0x600a869aa3a259158310a233b815ff67ca41eab8961a49918c2031297a02f1cc', want: 'MANIPULATED', label: 'Cheese Bank, Ethereum, 2020-11-06' },
  { key: 'ARRAKIS', chain: ETH, tx: '0x6ae3af4b2f25a56594de99cfb31369150dd9ac059c49efe04b9e3e0163dbc672', want: 'MANIPULATED', label: 'an Arrakis G-UNI vault, Ethereum, 2026-08-23 (Uniswap V3)' },
  { key: 'FLOAT', chain: ETH, tx: '0x3d7549db65344da2a41067e17791b17fac16ec6b8e5132e82e243f6541de5cff', want: 'MANIPULATED', label: 'Float Protocol, Ethereum, 2026-08-31 (Uniswap V3)' },
  { key: 'ELEVATE', chain: POLYGON, tx: '0x2bd7213a764dd93d18dedeca7f4e0cf5c3cdce1739d79b53e41b72ec9efed87e', want: 'PUSHED', label: 'ElevateFi, Polygon, 2026-05-19: the pool itself was drained' },
  { key: 'SWAP', chain: ETH, tx: '0xc7b1f5d89a723c5292db6188706a1477cc81b0488850dc44ab1ac93fa05730ee', want: 'CLEAN', label: 'an ordinary Uniswap V2 swap, Ethereum' },
  { key: 'ROUTED', chain: ETH, tx: '0x53a5583c5a99015777994e6915e43c14d95a984c55f92b8f0b8738ae6f9c9c35', want: 'CLEAN', label: 'a trade routed through 14 pools, Ethereum' },
  { key: 'BASE', chain: BASE, tx: '0xedbc46cf3c71c3a34508892525b9da1c0a38ad951f6a71073e2e0bccc7e25223', want: 'CLEAN', label: 'a swap on Base that moved a thin pool 51% one way: a move, not a spike' },
];
// No ruling may be stored for these.
const NONE = [
  { key: 'UNKNOWN', chain: ETH, tx: '0x' + '00'.repeat(31) + '01', label: 'a hash Ethereum never saw' },
  { key: 'NO_POOL', chain: ETH, tx: '0x5c504ed432cb51138bcf09aa5e8a410dd4a1e204ef84bfed1be16dfba1b22060', label: 'a plain ETH transfer, which touches no pool' },
  { key: 'OTHER_CHAIN', chain: 56, tx: WARP, label: 'a chain the court does not read' },
];

async function rule(c) {
  if (st[c.key]?.final) return st[c.key];
  let hash = st[c.key]?.hash;
  if (!hash) {
    const f = await retry(() => fees(gl));
    hash = await gl.writeContract({ address: AT, functionName: 'rule', args: [c.chain, c.tx], value: 0n, fees: f });
    txs.push({ label: `rule ${c.key}`, hash });
    st[c.key] = { hash }; save();
  }
  let t;
  for (let i = 0; i < 120; i++) {
    await sleep(10000);
    try { t = await anybody.getTransaction({ hash }); } catch { continue; }
    if (['FINALIZED', 'ACCEPTED', 'UNDETERMINED', 'CANCELED'].includes(t.statusName)) break;
  }
  const v = JSON.parse(await read('verdict', [c.chain, c.tx]));
  st[c.key] = { hash, status: t?.statusName, result: t?.txExecutionResultName, ruling: v, final: t?.statusName === 'FINALIZED' || t?.statusName === 'ACCEPTED' };
  save();
  return st[c.key];
}

say('Spike, proven on GenLayer Bradbury with real transactions');
say(`  court ${AT} | asked by pchg ${w.address.toLowerCase()} | every fact: two RPCs of the transaction's chain`);
say('\nrulings');
for (const c of CASES) {
  let r = await rule(c);
  for (let k = 0; k < 3 && r.ruling.exists === false; k++) { say(`    ${c.key}: no ruling stored yet (${r.status} ${r.result}); asking again`); delete st[c.key]; r = await rule(c); }
  const v = r.ruling;
  check(`${c.label}: ${v.verdict}, wanted ${c.want}`, v.verdict === c.want, String(v.why || '').slice(0, 240));
}
say('\nno ruling where there is nothing to rule on');
for (const c of NONE) {
  const r = await rule(c);
  check(`${c.label}: nothing stored`, r.ruling.exists === false, `round ${r.status} ${r.result}`);
}

say('\nreads other contracts gate on');
const warp = JSON.parse(await read('verdict', [ETH, WARP]));
const vault = warp.payers?.[0]?.payer;
check('manipulated() is true for Warp', (await read('manipulated', [ETH, WARP])) === true);
check('manipulated() is false for a PUSHED and a CLEAN ruling',
  (await read('manipulated', [POLYGON, CASES[4].tx])) === false && (await read('manipulated', [ETH, CASES[5].tx])) === false);
check('paid_out() names the Warp vault that paid while the price stood pushed', !!vault && (await read('paid_out', [ETH, WARP, vault])) === true,
  `${vault} paid ${warp.payers?.[0]?.paid} of ${warp.payers?.[0]?.token}`);
check('paid_out() is false for the attacker who sent the transaction', (await read('paid_out', [ETH, WARP, warp.from])) === false, warp.from);
check('every ruling carries the pools it read, their paths, and an evidence digest anyone can recompute',
  CASES.every((c) => Array.isArray(st[c.key].ruling.pools) && /^[0-9a-f]{64}$/.test(st[c.key].ruling.evidence)));

say('\na final ruling is never changed');
if (!st.again) {
  const f = await retry(() => fees(gl));
  st.again = await gl.writeContract({ address: AT, functionName: 'rule', args: [ETH, WARP], value: 0n, fees: f });
  txs.push({ label: 'rule WARP again', hash: st.again }); save();
}
for (let i = 0; i < 60; i++) { await sleep(8000); try { const t = await anybody.getTransaction({ hash: st.again }); if (['FINALIZED', 'ACCEPTED'].includes(t.statusName)) break; } catch {} }
const after = JSON.parse(await read('verdict', [ETH, WARP]));
check('asking again leaves the ruling as it was', after.evidence === warp.evidence && after.ruled_at === warp.ruled_at);
const pg = JSON.parse(await read('page', [0, 20]));
check('the court lists exactly the eight rulings', pg.total === CASES.length, pg.items.map((i) => i.verdict).join(', '));

const passed = checks.filter((c) => c.ok).length;
say(`\n${passed}/${checks.length} checks passed`);
fs.writeFileSync(path.join(ROOT, 'results', 'proof.json'), JSON.stringify({ court: AT, checks, rulings: Object.fromEntries(CASES.map((c) => [c.key, st[c.key]?.ruling])), txs, transcript: out }, null, 2));
process.exit(passed === checks.length ? 0 : 1);
