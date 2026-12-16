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
6. **Resolve / finalize** — `resolve_challenge` re-adjudicates all sources including the rebuttal; `accept_proposed_verdict` settles early, and it can only ever be called by the **counterparty** of the proposal (for `PLAYER_A`/`PLAYER_B` the losing side, for `DRAW`/`INCONCLUSIVE` the participant who did not propose it — the proposer is rejected with a `gl.vm.UserError`); `finalize_uncontested` settles only after the challenge deadline has passed.
7. **Read** (`get_bet`, `get_bet_evidence`, `get_account_balances`, `get_my_balances`, `get_protocol_stats`).

State machine: `OPEN → LOCKED → PROPOSED → CHALLENGED → SETTLED / REFUNDED`, plus `CANCELLED` for an unaccepted bet.

## Revision 2: dispute-lifecycle fixes (review feedback, 2026-12-14)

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
- `accept_proposed_verdict` remains the early-settlement path and requires the losing side to consent (revision 3 below tightens the draw/inconclusive case so that only the counterparty — never the proposer — may consent).
- Time is read deterministically inside the VM (`datetime.now(timezone.utc)`), which every validator pins to the transaction timestamp, so the checks are consensus-safe.

## Revision 3: the proposer can no longer settle a DRAW / INCONCLUSIVE proposal alone (2026-12-17 review)

The Steward's review of the revision-2 source reported one remaining hole:

> "If the proposer calls `accept_proposed_verdict` on a DRAW or inconclusive proposal before the deadline, both stakes are refunded and the bet ends without the counterparty's consent, so the counterparty can no longer raise a timely objection."

**Cause.** In `accept_proposed_verdict` the `PROPOSED` branch for `PLAYER_A` / `PLAYER_B` already forces the *other* side to confirm, but the `else` branch (`DRAW` / `INCONCLUSIVE`) only checked that the caller was one of the two players. Because `propose_verdict` can be called by either player, the proposer could accept their own `DRAW` / `INCONCLUSIVE` proposal immediately and refund both stakes inside the challenge period — ending the bet before the counterparty could challenge it.

**Fix.** The `DRAW` / `INCONCLUSIVE` branch now rejects the proposer:

```python
if sender == str(self.bet_proposer[key]):
    raise gl.vm.UserError(
        "Proposer cannot unilaterally accept a DRAW/INCONCLUSIVE proposal; "
        "the counterparty must consent with accept_proposed_verdict, or "
        "finalize after the challenge deadline."
    )
```

Consequences, all on-chain:

- Early settlement of a `DRAW` / `INCONCLUSIVE` proposal now requires the **counterparty's** consent; the proposer's own call reverts and the bet stays `PROPOSED`, so the counterparty keeps its full challenge window.
- The proposer's legitimate path to the same outcome is unchanged: wait for the challenge deadline and call `finalize_uncontested` (which re-runs the adjudication as a finality audit).
- `PLAYER_A` / `PLAYER_B` proposals already required the other side; a proposer whose proposal goes *against* them may still accept it, which only ever costs them their own stake.
- Nothing else about the state machine changes: `challenge_verdict`, `resolve_challenge`, bonds and the reserved rebuttal slots behave exactly as in revision 2.

## Deployed Contracts (GenLayer Studio, chain id 61999)

| Purpose | Address | Challenge period | Explorer |
| --- | --- | --- | --- |
| **Current production source + deployment (revision 3, 2026-12-17)** | `0x9f09B4D22d7eb6a31cfF4014d5616599Ba3F9D2d` | 3600 s | https://explorer-studio.genlayer.com/address/0x9f09B4D22d7eb6a31cfF4014d5616599Ba3F9D2d |
| Revision 2 deployment (2026-12-14) | `0x6580d90507D937F05B85B710A0CfaeaEa6935dB8` | 3600 s | https://explorer-studio.genlayer.com/address/0x6580d90507D937F05B85B710A0CfaeaEa6935dB8 |
| Revision 2 verification instance (min period, for the expiry test) | `0x081f7AC6D18D38E7a980980823826751d0F079D7` | 300 s | https://explorer-studio.genlayer.com/address/0x081f7AC6D18D38E7a980980823826751d0F079D7 |

Deployment transactions: `0xb710c24e39724f0cd3f1a3be7b7cfb766d710ceba6750fc4a306d1b044e72fea` (revision 3, FINALIZED, `MAJORITY_AGREE`, result 1), `0x20e38984e46c4638178382c18673c67531222dd180e393fc725179171e2b7e74` (revision 2, production) and `0x1291cb65936fa6f5f84b90bb253e24a624e91b6fafdd339207c71b89f6766e89` (revision 2 verification instance).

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

### Scenario 3 — proposer cannot unilaterally accept a DRAW / INCONCLUSIVE proposal (revision 3 contract)

Deployment `0x9f09B4D22d7eb6a31cfF4014d5616599Ba3F9D2d`, `challenge_period_seconds = 3600`. Both wallets are reused: `0xE15e…C886` = Player A and proposer, `0xC0D6…d652` = Player B and counterparty. Every evidence URL in these runs is a `.invalid` host (RFC 2606: reserved, never resolves), so each adjudication deterministically returns `INCONCLUSIVE` with `sufficient = false` on every validator — the `DRAW` / `INCONCLUSIVE` branch of the reported exploit, reached without depending on model output. All transactions below are `FINALIZED` / `MAJORITY_AGREE`.

**Bet #1 — the reported exploit, then counterparty consent**

| Step | Transaction | Result |
| --- | --- | --- |
| `create_bet` #1 (stake 100, evidence 1) | `0x4b31bbeec01cf058716e9b1919c2611182f025ca13c59ebe6e093e5b487babe0` | bet #1 `OPEN` |
| `accept_bet` #1 (evidence 2) | `0x6d12d49dea55d811997d7b63868b48c99969662d817b07bc82e2016d37327007` | `LOCKED` |
| `propose_verdict` by Player A | `0x11db47e3a8f6335649ee1b4f1385959687ed146b034584a165a1acc81841678a` | `PROPOSED`, verdict `INCONCLUSIVE`, `challenge_deadline` = `proposed_at` + 3600 |
| **`accept_proposed_verdict` by the proposer (the exploit)** | `0x8b7003124052a705f68c4de26a19da0d4bde3daa7bebb56023f63ba522ca0804` | **rejected**: "Proposer cannot unilaterally accept a DRAW/INCONCLUSIVE proposal; the counterparty must consent with accept_proposed_verdict, or finalize after the challenge deadline." — bet stays `PROPOSED` |
| `accept_proposed_verdict` by the counterparty | `0xac95456ce634aba25f16170ac510d22f31100075c7ec83f72d5854933a7d61bb` | **`REFUNDED:INCONCLUSIVE`**, both stakes returned (`get_bet(1)`: `status REFUNDED`, `payout_amount 200`) |

Balances after settlement: Player A `available 1000 / locked 0`, Player B `available 1000 / locked 0`.

**Bet #2 — the challenge lifecycle is unchanged**

| Step | Transaction | Result |
| --- | --- | --- |
| `create_bet` #2 / `accept_bet` #2 | `0x2ecbd52d…fcd0b59f8` / `0x02808005…7ac45db4` | `LOCKED` |
| `propose_verdict` by Player A | `0x069a82f521ad3f7167980b5702685c4427862941cf351035dccee931eff06c01` | `PROPOSED:INCONCLUSIVE` |
| `finalize_uncontested` inside the period | `0x7489d2245ed486888eb0aeefa6f7d9d7bd5dc618beb5c35f683adcfca55ffea8` | **rejected**: "Challenge period is still open: 3589 seconds remain (deadline=1797439784, now=1797436195)…" |
| `challenge_verdict` by the proposer | `0xae29f25678568bf80c4e6c5dd1bd69bee3e1529a236c791affba0b427501384b` | **rejected**: "The proposer cannot challenge their own proposed verdict." |
| `challenge_verdict` by the counterparty | `0xfd0893e895bb8743b66e4c5c679ab6b378ab7060a6d2e63e165b9e23dc28f719` | `CHALLENGED`, bond 25 locked, rebuttal stored as evidence #3 (`is_challenge_evidence: true`) |
| `resolve_challenge` | `0xe47eefc07f2ec2bfd138f360d820a8c858f1ffcae39b91c818b8f6d23d52271d` | `REFUNDED:INCONCLUSIVE:overturned=False`, bond slashed to the counterparty |

**Bet #3 — the exploit attempt followed immediately by the counterparty's objection**

| Step | Transaction | Result |
| --- | --- | --- |
| `create_bet` #3 / `accept_bet` #3 | `0x75856199…768b0a92` / `0x308794ed9e4c90970a42f9660ff89b7994cd6bdb55a0f54402647622091a7a24` | `LOCKED` |
| `propose_verdict` by Player A | `0x5b770609848c79838d258917f64dda684314cf924d5324fc352e7fa38fe23af2` | `PROPOSED:INCONCLUSIVE` |
| `accept_proposed_verdict` by the proposer | `0xf4687c3de71551edc535f9dca7e7a98cc475e63a6f3f46b7ba0608164260eea2` | **rejected** with the same `UserError` |
| `challenge_verdict` by the counterparty right after the blocked call | `0x7a42e4b789400db8c958c3e40962365e359b50c3ad5f0dd83f5f459d0a9150dc` | **`CHALLENGED`** — the objection window was still fully open, which is exactly what the review said was lost |
| `accept_proposed_verdict` by the proposer, now `CHALLENGED` | `0x33ca9907920cd8a969b32c10e9f6d5d5f58e35729fe5d3dec70b866fb58c3398` | **rejected**: "Bet must be in PROPOSED state." |
| `resolve_challenge` | `0xbdafd7b3ca719e37cc1b366d76684ab5a2cd051bc94e4b586044e828322ba02c` | `REFUNDED:INCONCLUSIVE:overturned=False`, bond slashed to the counterparty |

After all three bets, `get_protocol_stats()`: `bet_count 3`, `total_challenges 2`, `total_overturned 0`, `challenge_period_seconds 3600`, `max_primary_evidence 6`, `max_challenge_evidence 2`; Player A `available 1050 / locked 0` (two slashed bonds won), Player B `available 950 / locked 0`.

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
accept_proposed_verdict(bet_id)          # counterparty consent only; the proposer is rejected on DRAW/INCONCLUSIVE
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
