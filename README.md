# OrbitInvoice — agent-ready Stellar invoicing with settlement proof

Built for **Stellar Hacks: Full Orbit** (DoraHacks, submissions 14–29 Dec 2026).

## The problem
Freelancers and AI agents paid on Stellar share a bare address, then eyeball
an explorer to guess whether they were paid, by whom, and for what. One
incoming payment can be claimed against several invoices, and an
underpayment looks exactly like a settled one at a glance.

## What OrbitInvoice does
1. **Memo-bound invoice** — the invoice ID *is* the Stellar text memo
   (validated to the 28-byte limit), bound to destination, asset
   (`XLM` or `CODE:ISSUER`) and amount (7-decimal Stellar precision).
2. **SEP-7 payment URI** — `web+stellar:pay?...` that any Stellar wallet,
   or another AI agent, can execute verbatim. No manual field copying,
   no wrong-memo payments.
3. **Settlement proof on Horizon** — an invoice settles only when Horizon
   shows a *successful* payment matching destination + asset + memo with
   amount ≥ invoiced (overpayment settles, underpayment does not).
4. **Anti-replay** — a `SettlementBook` guarantees one transaction hash
   settles at most one invoice, ever.

Core, tests, CLI and web UI are **Python stdlib only** — clone and run.
Only the optional testnet demo needs `stellar-sdk`.

## Run it (one command)
```bash
python3 app.py serve          # web UI at http://127.0.0.1:8765
python3 -m unittest -v        # 10 tests: validation, SEP-7, settlement, anti-replay
python3 app.py invoice INV-2026-001 G... 25 XLM "Logo work"
python3 app.py verify  INV-2026-001 G... 25            # Horizon testnet
python3 app.py verify  INV-2026-001 G... 25 --public   # Horizon mainnet
```

## Live testnet proof
`demo_testnet.py` generates throwaway testnet accounts, funds them via
Friendbot, pays a real invoice on Stellar testnet, and settles it through
the same `HorizonClient.verify()` path users hit. Latest run
(`demo-receipt.json`):

- Invoice `INV-ORBIT-001`, 25 XLM
- Destination `GAF5JCIBK3PPHOFIO3DLEATFWDPFWX5WD2AFXKVJSFXWKJAGFH56R3SL`
- Tx `8f6e7254756e98a8cd87771166cdcaee0a28c111bb619a7be6cbf2295f03f405`
- Ledger 6313557, settled 2026-12-18T10:57:20Z
- Explorer: https://stellar.expert/explorer/testnet/tx/8f6e7254756e98a8cd87771166cdcaee0a28c111bb619a7be6cbf2295f03f405

Reproduce: `python3 -m venv .venv && .venv/bin/pip install stellar-sdk && .venv/bin/python demo_testnet.py`

## Honest limitations
- Destination validation is shape-checking in the stdlib core; full
  StrKey checksum validation happens in wallets/stellar-sdk at pay time.
- Verification reads the 50 most recent payments for the destination.
- Testnet demo only so far; the verifier already supports mainnet
  (`--public`), but no mainnet payment has been made.

## Roadmap
Soroban escrow for milestone release, USDC trustline helper, webhook on
settlement, and an MCP tool so agents can invoice + verify autonomously.
