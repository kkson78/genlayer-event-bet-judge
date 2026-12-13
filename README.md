# EventBetJudge — Autonomous AI Referee for P2P Event Bets

An Intelligent Contract built on **GenLayer** that resolves peer-to-peer (P2P) real-world event bets without centralized human arbitrators or rigid price-feed oracles.

## Problem It Solves
Traditional smart contracts cannot natively verify nuanced real-world outcomes (e.g. news events, historical milestones, or custom disputes) without relying on centralized third-party judges. `EventBetJudge` uses GenLayer's `gl.nondet.web.render` and `gl.eq_principle.strict_eq` to fetch live web evidence and reach decentralized AI validator consensus.

## How It Works
1. **Escrow** — players deposit credits (`deposit_credits`) and lock a stake per bet.
2. **Create / accept** (`create_bet`, `accept_bet`) — Player A opens a bet with a claim pair and initial evidence; Player B accepts by locking the same stake and may attach counter-evidence.
3. **Evidence** (`submit_evidence`) — both players add sources while the bet is `OPEN` or `LOCKED`. Primary evidence is capped at 6 per bet, URLs are de-duplicated.
4. **Propose** (`propose_verdict`) — either player triggers AI adjudication over every source: the contract renders each URL, builds a dossier, asks the LLM for `PLAYER_A | PLAYER_B | DRAW | INCONCLUSIVE`, and enforces agreement with `gl.eq_principle.strict_eq`. The proposal also stores the proposer, the proposal time and a **challenge deadline**.
5. **Challenge** (`challenge_verdict`) — the counterparty may dispute the proposal during the challenge period by locking a bond (25% of the stake, min 10) and filing new counter-evidence. Rebuttal evidence has its **own reserved capacity (2 slots)**, so it can always be filed even when all 6 primary slots are full.
6. **Resolve / finalize** — `resolve_challenge` re-adjudicates all sources including the rebuttal; `accept_proposed_verdict` settles early with the counterparty's explicit consent; `finalize_uncontested` settles only after the challenge deadline has passed.
7. **Read** (`get_bet`, `get_bet_evidence`, `get_account_balances`, `get_my_balances`, `get_protocol_stats`).

State machine: `OPEN → LOCKED → PROPOSED → CHALLENGED → SETTLED / REFUNDED`, plus `CANCELLED` for an unaccepted bet.

## Revision: dispute-lifecycle fixes (review feedback)

This revision answers the Steward's "More information needed" review of the previous source.

### 1. Challenge evidence capacity is now reserved
Previously `MAX_EVIDENCE_PER_BET = 6` was a single shared cap, so once both players filled the six primary slots, `challenge_verdict` reverted when it tried to append the rebuttal source — the dispute lifecycle was unusable exactly when it was needed.

Now:
- `MAX_PRIMARY_EVIDENCE_PER_BET = 6` — `create_bet`, `accept_bet` and `submit_evidence` only consume primary slots, and the 7th primary submission is rejected with an explicit message.
- `MAX_CHALLENGE_EVIDENCE_PER_BET = 2` — rebuttal sources filed through `challenge_verdict` use separate, reserved slots and are never blocked by a full primary set.
- `get_bet` reports `evidence_count`, `primary_evidence_count`, `challenge_evidence_count`, `max_primary_evidence`, `max_challenge_evidence`, and each item from `get_bet_evidence` carries `is_challenge_evidence`.

### 2. Unilateral finalization needs a challenge period or counterparty consent
Previously any player could call `finalize_uncontested` immediately after `propose_verdict` and settle before the other side could challenge.

Now:
- `__init__(challenge_period_seconds)` — the period is set at deployment and enforced on-chain: `MIN_CHALLENGE_PERIOD_SECONDS = 300`, `MAX_CHALLENGE_PERIOD_SECONDS = 2_592_000` (30 days); the production deployment uses `3600` (1 hour).
- `propose_verdict` stores `bet_proposer`, `bet_proposed_at` and `bet_challenge_deadline`, all exposed by `get_bet`.
- `finalize_uncontested` reverts with a `gl.vm.UserError` while the deadline is open ("Challenge period is still open: N seconds remain … The counterparty must consent with accept_proposed_verdict, or finalize after the deadline.").
- `challenge_verdict` reverts after the deadline, and the proposer cannot challenge their own proposal.
- `accept_proposed_verdict` remains the early-settlement path, and still requires the losing side (or either side on a draw/inconclusive verdict) to consent.
- Time is read deterministically inside the VM (`datetime.now(timezone.utc)`), which every validator pins to the transaction timestamp, so the checks are consensus-safe.

## Deployed Contracts (GenLayer Studio, chain id 61999)

| Purpose | Address | Challenge period | Explorer |
| --- | --- | --- | --- |
| **Production source + deployment** | `0x6580d90507D937F05B85B710A0CfaeaEa6935dB8` | 3600 s | https://explorer-studio.genlayer.com/address/0x6580d90507D937F05B85B710A0CfaeaEa6935dB8 |
| Verification instance (min period, for the expiry test) | `0x081f7AC6D18D38E7a980980823826751d0F079D7` | 300 s | https://explorer-studio.genlayer.com/address/0x081f7AC6D18D38E7a980980823826751d0F079D7 |

Deployment transactions: `0x20e38984e46c4638178382c18673c67531222dd180e393fc725179171e2b7e74` (production, FINALIZED, `MAJORITY_AGREE`, result 1) and `0x1291cb65936fa6f5f84b90bb253e24a624e91b6fafdd339207c71b89f6766e89` (verification instance).

## On-chain verification

Two wallets were used (`0xE15e…C886` = Player A/proposer, `0xC0D6…d652` = Player B/challenger). All runs below are real Studio transactions against the deployed source.

### Scenario 1 — full-evidence challenge (production contract)

| Step | Transaction | Result |
| --- | --- | --- |
| `create_bet` #1 with evidence 1/6 | `0x9478d57b2ac4f03079b1b85b088c6a508dbb8c7e16df688a6e65b363084a094d` | bet #1 OPEN |
| `accept_bet` #1 with evidence 2/6 | `0xf99e5a8ce45ec679f50afafa55b647b556a3180cec9314f012b08ac9bc777058` | LOCKED |
| `submit_evidence` 3/6 … 6/6 | `0x60aabccf…d3ed5ef`, `0x1f948a84…26067b9`, `0x5875ff2d…e9919e1`, `0x83f41d70…8b00d2` | primary 6/6 |
| 7th primary evidence | `0x78e2b16fe46de78b4b4bebfcd56caca4a25cad2f57a3fe48d047d89792fa11a1` | **rejected**: "Primary evidence limit (6) reached for bet #1. Additional submissions must go through challenge_verdict." |
| `propose_verdict` | `0x398ed7a54e0ae1b3da28e908e634a49fd70a1b35e3169776a1a66202f41f3f44` | `PLAYER_A`, status PROPOSED, `challenge_deadline` = proposed_at + 3600 |
| `challenge_verdict` by Player B **with all 6 primary slots full** | `0xf611f756a6fc02268b8b11967155aa39fdeec836b227a8b494bb9b9f7001c67f` | **CHALLENGED** — rebuttal stored as evidence #7 with `is_challenge_evidence: true`, bond 25 locked |
| `resolve_challenge` | `0xb3e333e82374a4a04b4a28ea432caa9825468d428f196c9705754088eb66b278` | `SETTLED:PLAYER_A:overturned=False` |

After the challenge, `get_bet(1)` reported `evidence_count: 7`, `primary_evidence_count: 6`, `challenge_evidence_count: 1`, `challenger: 0xc0d6…d652`, `challenge_bond: 25`.

### Scenario 2 — attempted early finalization

**(a) Production contract (3600 s period).** Bet #2: `create_bet` `0x0f2501f7…4be78f`, `accept_bet` `0xc2ce5676…df4708`, `propose_verdict` `0x8fa69572…18fa0e`, then `finalize_uncontested` by the proposer `0x22ea84e55f16f321a3747c3a43eca75094aab1aaed7b376219430f56dcd56ac2` → **rejected**:

> "Challenge period is still open: 3585 seconds remain (deadline=1797177903, now=1797174318). The counterparty must consent with accept_proposed_verdict, or finalize after the deadline."

Counterparty consent path (still available inside the period): `accept_proposed_verdict` by Player B `0xe7e07f948a496c5871859e00d5d75a340aef8e6524c391ec53f49f809ac698c8` → `REFUNDED:INCONCLUSIVE`, stakes returned.

**(b) Verification instance (300 s = minimum period).** Bet #1: `create_bet` `0x5a4467a2…435de369`, `accept_bet` `0xc48aa2f4…1826d486`, `propose_verdict` `0x46a3bb5d…35fbcb81` (deadline 1797174691), then:
- `finalize_uncontested` before the deadline `0x79ae9044102d9657805a6641fd1bf5b399d59370b02070a738861ec4095b5e9f` → **rejected** ("286 seconds remain"); a second attempt 2 seconds before the deadline `0x359e2404ca02a6fa32a8d8439198dae077ab3dcf3dd8c06d1ea13e7bdc4313fd` → **rejected** ("18 seconds remain").
- `finalize_uncontested` after the deadline `0xa61d4d51df4273f69af2bcda228660a80495e3898cec1df486b22fb70fd6d57d` → **accepted**, `REFUNDED:INCONCLUSIVE` (INCONCLUSIVE verdict ⇒ both stakes returned).

## API

```python
# constructor
EventBetJudge(challenge_period_seconds: int)   # 300 .. 2592000

# writes
deposit_credits(amount) / withdraw_credits(amount)
create_bet(event_description, claim_a, claim_b, stake, initial_evidence_url, initial_evidence_note) -> bet_id
cancel_bet(bet_id)
accept_bet(bet_id, counter_evidence_url, counter_evidence_note)
submit_evidence(bet_id, url, note) -> total_evidence_count
propose_verdict(bet_id) -> verdict
challenge_verdict(bet_id, counter_evidence_url, rebuttal)
accept_proposed_verdict(bet_id)          # counterparty consent, allowed during the period
finalize_uncontested(bet_id)             # only after challenge_deadline
resolve_challenge(bet_id)

# views (JSON strings)
get_bet(bet_id) / get_bet_evidence(bet_id) / get_my_balances() / get_account_balances(account) / get_protocol_stats()
```

## Deploying from a script

Studio charges a small transaction fee (about 0.0000788 GEN per transaction at the time of writing), and Studio accounts need to hold GEN for it. A minimal `genlayer-py` deployment:

```python
from genlayer_py import create_account, create_client
from genlayer_py.chains import studionet

acct = create_account(os.environ["GENLAYER_AGENT_PRIVATE_KEY"])
client = create_client(chain=studionet, account=acct)

cfg = client.provider.make_request("sim_getFeeConfig", [])["result"]
fees = {"distribution": cfg["defaultFees"]["distribution"],
        "feeValue": int(cfg["defaultFees"]["feeValue"])}

tx = client.deploy_contract(code=open("event_bet_judge_v4.py").read(),
                            args=[3600], fees=fees)
```

The verification scripts and the recorded addresses/hashes live in `ops/`.
