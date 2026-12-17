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
6. **Resolve / finalize** — `resolve_challenge` re-adjudicates all sources including the rebuttal; `accept_proposed_verdict` settles early, and it can only ever be called by the **counterparty** of the proposal (for `PLAYER_A`/`PLAYER_B` the losing side, for `DRAW`/`INCONCLUSIVE` the participant who did not propose it — the proposer is rejected with a `gl.vm.UserError`); `finalize_uncontested` settles only after the challenge deadline has passed, and only when its finality audit confirms the proposed verdict — a different audit verdict becomes a new proposal with a fresh challenge period (revision 4).
7. **Read** (`get_bet`, `get_bet_evidence`, `get_account_balances`, `get_my_balances`, `get_protocol_stats`).

State machine: `OPEN → LOCKED → PROPOSED → CHALLENGED → SETTLED / REFUNDED`, plus `CANCELLED` for an unaccepted bet. A changed finality audit does not leave `PROPOSED`: it restarts the phase with a new proposal and a new deadline.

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
- The proposer's legitimate path to the same outcome is unchanged: wait for the challenge deadline and call `finalize_uncontested` (which re-runs the adjudication as a finality audit; revision 4 reopens the challenge period instead of settling when that audit changes the verdict).
- `PLAYER_A` / `PLAYER_B` proposals already required the other side; a proposer whose proposal goes *against* them may still accept it, which only ever costs them their own stake.
- Nothing else about the state machine changes: `challenge_verdict`, `resolve_challenge`, bonds and the reserved rebuttal slots behave exactly as in revision 2.

## Revision 4: a changed finality-audit verdict reopens the challenge period (2026-12-17 review)

The Steward's review of the revision-3 source reported one remaining hole:

> "When Player A's proposal passes the deadline, all evidence collection fails afterwards and a participant makes the final decision. The audit then refunds both sides' stakes on the new 'no conclusion' verdict without giving A the chance to raise an objection. When the audit result changes the verdict, it should open a new objection period instead of settling immediately."

**Cause.** `finalize_uncontested` ran the second-round audit and then called `_settle_bet(key, final_verdict, overturned=False)` unconditionally. So with `PLAYER_A` proposed, the challenge deadline elapsed, and the finality audit coming back `INCONCLUSIVE` (every evidence fetch failed), the contract refunded both stakes and closed the bet as `REFUNDED` on the spot. The side whose proposal had just been replaced — typically Player A, whose verdict the proposal carried — lost the bet without ever having a window in which to contest the new `INCONCLUSIVE` outcome.

**Fix.** The audit verdict is now settled on-chain only when it confirms the proposal:

```python
final_verdict = confirm_result["verdict"]
if final_verdict == proposed:
    final_status = self._settle_bet(key, final_verdict, overturned=False)
    return f"{final_status}:{final_verdict}"

now_after = self._now()
self.bet_proposed_verdict[key] = final_verdict
self.bet_evidence_sufficient[key] = bool(confirm_result["sufficient"])
self.bet_proposer[key] = sender
self.bet_proposed_at[key] = u256(now_after)
self.bet_challenge_deadline[key] = u256(now_after + int(self.challenge_period_seconds))
self.bet_status[key] = STATUS_PROPOSED
return f"{STATUS_PROPOSED}:{final_verdict}"
```

Consequences, all on-chain:

- **Changed verdict ⇒ no settlement.** No balance, escrow, payout or bond value is touched, the status stays `PROPOSED`, and the call returns `PROPOSED:<new verdict>` instead of `SETTLED:`/`REFUNDED:`. The stakes stay locked.
- **A fresh objection window.** The new verdict is stored as the current proposal, attributed to the participant who called `finalize_uncontested`, with `proposed_at` and `challenge_deadline` reset to a **full new challenge period**. The player who did not call finalize is therefore no longer the proposer and can `challenge_verdict` inside that window (or consent early with `accept_proposed_verdict`); the caller must wait out the new deadline before finalizing again, exactly as with any first-round proposal.
- **Confirmed verdict ⇒ settled as before.** When the audit returns the proposed verdict, settlement, payout and bond handling are unchanged from revision 3.
- **No verdict can be finalized while it is being replaced.** Every finalize call that changes the verdict restarts the period, so a bet only leaves `PROPOSED` once an audit actually confirms the current proposal.

## Deployed Contracts (GenLayer Studio, chain id 61999)

| Purpose | Address | Challenge period | Explorer |
| --- | --- | --- | --- |
| **Current production source + deployment (revision 4, 2026-12-17)** | `0x8c372cd1330c3282A3FA65519d5AaFA9883F18bD` | 3600 s | https://explorer-studio.genlayer.com/address/0x8c372cd1330c3282A3FA65519d5AaFA9883F18bD |
| Revision 4 verification instance (min period, for the finality-audit test) | `0x57E48925C8915A8746C8991F403197167E4C19D0` | 300 s | https://explorer-studio.genlayer.com/address/0x57E48925C8915A8746C8991F403197167E4C19D0 |
| Revision 3 deployment (2026-12-17, superseded) | `0x9f09B4D22d7eb6a31cfF4014d5616599Ba3F9D2d` | 3600 s | https://explorer-studio.genlayer.com/address/0x9f09B4D22d7eb6a31cfF4014d5616599Ba3F9D2d |
| Revision 2 deployment (2026-12-14, superseded) | `0x6580d90507D937F05B85B710A0CfaeaEa6935dB8` | 3600 s | https://explorer-studio.genlayer.com/address/0x6580d90507D937F05B85B710A0CfaeaEa6935dB8 |
| Revision 2 verification instance (min period, for the expiry test) | `0x081f7AC6D18D38E7a980980823826751d0F079D7` | 300 s | https://explorer-studio.genlayer.com/address/0x081f7AC6D18D38E7a980980823826751d0F079D7 |

Deployment transactions: `0xdbb295412fcc7545a56de7c5aac94e5ce688ce95ee7f12e864054d2fe3efd086` (revision 4, production, ACCEPTED, result 1), `0xb4daadf560c886803433d6fa516ebf6c5c539c585c57a0d7009e5265e030eb18` (revision 4, verification instance, ACCEPTED, result 1), `0xb710c24e39724f0cd3f1a3be7b7cfb766d710ceba6750fc4a306d1b044e72fea` (revision 3, FINALIZED, `MAJORITY_AGREE`, result 1), `0x20e38984e46c4638178382c18673c67531222dd180e393fc725179171e2b7e74` (revision 2, production) and `0x1291cb65936fa6f5f84b90bb253e24a624e91b6fafdd339207c71b89f6766e89` (revision 2 verification instance).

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

### Scenario 4 — a changed finality-audit verdict reopens the challenge period (revision 4 contract)

Verification instance `0x57E48925C8915A8746C8991F403197167E4C19D0`, `challenge_period_seconds = 300` (minimum), deployed from the same source as the production contract above. Wallets: `0xE15e…C886` = Player A, `0xC0D6…d652` = Player B. Balances start from `deposit_credits 500` each (`0x6a2543633693153b2cccc992566df908e91d9a1a8f2455851ab09f6d4daf8eb2` / `0x6d178bd7cfda59904e26c13f25942674c2db38233bbecdd7de5d7e18b7b475da`).

Each bet below starts from a real, fetchable evidence page that states Player A's claim, so the first-round proposal is `PLAYER_A`. The page is then removed (its host answers 404) before the deadline, so the second-round audit inside `finalize_uncontested` retrieves nothing and returns `INCONCLUSIVE` — the exact situation the review describes.

**Bet #1 — `PLAYER_A` proposed, audit returns `INCONCLUSIVE`**

| Step | Transaction | Result |
| --- | --- | --- |
| `create_bet` #1 (stake 100, source = result sheet on a temporary repo branch) | `0x89265011c4cd1a2b12110393a693ff339a46ad26e29257ae6b65634d39b42dfe` | `OPEN` |
| `accept_bet` #1 | `0xfa7eaf10f513d6e5f8e48dc8325aa4606742ee1744d381a1a4920a8b0c5610ed` | `LOCKED` |
| `propose_verdict` by Player A | `0x4a74167e80bbd6e1976c446c2da0187f40f71bc8b092f2e3b15ca58f0bb19382` | `PROPOSED`, verdict `PLAYER_A`, `evidence_sufficient true`, `proposed_at 1797505988`, `challenge_deadline 1797506288` |
| source removed — the branch is deleted and the URL then returns 404 | — | second-round fetches fail |
| **`finalize_uncontested` by Player B after the deadline** | `0xd900715fb84f4b16b93fed0bbcab44fe84953854268c2ea892574bf9240081ed` | **`PROPOSED:INCONCLUSIVE`** — not `REFUNDED:` |
| `get_bet(1)` immediately after | — | `status PROPOSED`, `proposed_verdict INCONCLUSIVE`, `evidence_sufficient false`, `proposer 0xc0d6…d652`, `proposed_at 1797506339`, `challenge_deadline 1797506639` (= +300 s), `challenge_bond 0`, `payout_amount 0`, `slashed_bond_amount 0` |
| `get_account_balances` (A / B) right after | — | `available 100 / locked 400` on both sides — all four stakes still locked, nothing refunded |
| `challenge_verdict` by Player A inside the new window | `0x97b921d8f62c2b29977b11198995398f4b0d6cd676cce21600f546c7dc0bb070` | `CHALLENGED`, bond 25 locked, rebuttal stored as challenge evidence (2nd source) |
| `resolve_challenge` | `0x6ccd45796709b1e81430796b531012b744bddc8ef7a3df084cf844be603ea2fb` | `REFUNDED:INCONCLUSIVE:overturned=False` |

**Bet #4 — the same scenario with the source deleted outright (paste host)**

| Step | Transaction | Result |
| --- | --- | --- |
| `create_bet` #4 | `0x8c7f23d74d0ad57f3e19d4effa387c6e3eae214e00bf816600d5ca7aa32a7f94` | `OPEN` |
| `accept_bet` #4 | `0xa056449c0aa1f5a2d8cadbe61252fb69f45d478173fbfe03d414b02c139003ed` | `LOCKED` |
| `propose_verdict` by Player A | `0x389ac05a506baeac55ae4ccdc3b47191411f562e362ca82765a91794c3c936ab` | `PROPOSED`, `PLAYER_A`, `proposed_at 1797506309`, deadline `1797506609` |
| evidence paste deleted — URL returns 404 | — | second-round fetches fail |
| `finalize_uncontested` by Player B after the deadline | `0x88470289bf66595edc05765dd83a7215e7928945cf8a9bbcdc0dfeafcb0e6a7b` | `PROPOSED:INCONCLUSIVE`; `get_bet(4)`: `status PROPOSED`, `proposed_verdict INCONCLUSIVE`, `proposer 0xc0d6…d652`, `challenge_deadline 1797506927` (= `proposed_at 1797506627` + 300 s), `payout_amount 0` |
| `challenge_verdict` by Player A inside the new window | `0x66ca7d82e2644d38d2428ae1ea437e2f6d6ba64d029e0025639e4ab1d81fe349` | `CHALLENGED`, bond 25 |
| `resolve_challenge` | `0x491a3cf0748b0163a5a4ed93d4a878d1a91897fec784a259ff007977f6a95328` | `REFUNDED:INCONCLUSIVE:overturned=False` |

**Bet #2 — a confirmed verdict still settles (no regression)**

| Step | Transaction | Result |
| --- | --- | --- |
| `create_bet` #2 / `accept_bet` #2 (unreachable source in both rounds) | `0xfec3c948c573db2f1b2386fe00e1112505a570f537d3c4457bb686ee37b43397` / `0x7f16be0c90713472890554e1d0b3056f5333e55b7e27701def75d5f13a0c39ce` | `LOCKED` |
| `propose_verdict` by Player A | `0x224197a773c1f29403781994a3db4ccfc890d1dc64fce5525973dfc1b193cf6a` | `PROPOSED:INCONCLUSIVE` |
| `finalize_uncontested` by Player B after the deadline | `0x158d8ee4d31cc2f4269527c7558d49ea2501eaf5ae1332a640ce486ae4d1d4a7` | **`REFUNDED:INCONCLUSIVE`** — the audited verdict equals the proposal, so it settles exactly as before (`payout_amount 200`) |

(Bet #3 on this instance was created with claims that did not match its source and was left `LOCKED` and unused.)

`get_protocol_stats()` after these runs: `bet_count 4`, `total_challenges 2`, `total_overturned 0`, `challenge_period_seconds 300`, `max_primary_evidence 6`, `max_challenge_evidence 2`; Player A `available 350 / locked 100`, Player B `available 450 / locked 100` (the 100 still locked on each side is bet #3).

**Production deployment — the same scenario with the 3600 s period**

| Step | Transaction | Result |
| --- | --- | --- |
| `deposit_credits` 500 (A / B) | `0xd9dc343d5e07378561b3a4f2a483d39b905744aa3133ea2f509a18e5cb947322` / `0x21574033a90e84f84b21b303031a9f2f310591e47a835b635357420032fe5139` | balances 500 / 500 |
| `create_bet` #1 / `accept_bet` #1 | `0xe30d010811be8bc37bc1038aa4bce4e4518a79a32c98d4a01ec1fcc6f19e0769` / `0x647bd4893f42f3df1c1b19a286c8e5c746b72e517837b5a0e4996d53a5a42a92` | `LOCKED` |
| `propose_verdict` by Player A | `0xe5af4df680293676e4775d8025d8df42e44dbbb2efb24128f776f0ac5af67be7` | `PROPOSED:PLAYER_A`, `challenge_deadline = proposed_at + 3600` |
| `finalize_uncontested` by Player B inside the period | `0x266e084f74a0a68c43bca8949f57a9a66e05880087f455ff844d55a4226d8113` | rejected: "Challenge period is still open: 3572 seconds remain (deadline=1797509647, now=1797506075). The counterparty must consent with accept_proposed_verdict, or finalize after the deadline." |
| source removed (the branch is deleted, URL returns 404) | — | second-round fetches fail |
| **`finalize_uncontested` by Player B after the deadline** | `0x6c21cff01ceaca66b8289f7f245499397150825b63b0b74a018f2c372cd1c517` | **`PROPOSED:INCONCLUSIVE`**; `get_bet(1)`: `status PROPOSED`, `proposed_verdict INCONCLUSIVE`, `proposer 0xc0d6…d652`, `proposed_at 1797509689`, `challenge_deadline` reset from `1797509647` to `1797513289` (a fresh 3600 s), `payout_amount 0`; balances still `locked 100` on both sides |
| `challenge_verdict` by Player A inside the new window | `0x9b09af704f45c7f897e6b5f037b1d39839a52e6463ad798ba33376450147f728` | `CHALLENGED`, bond 25 locked (`available 375 / locked 125` for A) |
| `resolve_challenge` | `0xb854e43170ad4e4c4cd8ec7d31f9cd399a82a1202d9e3748e6c72f49292ca8dd` | `REFUNDED:INCONCLUSIVE:overturned=False`; final balances A `475 / locked 0`, B `525 / locked 0`, `get_protocol_stats()`: `bet_count 1`, `total_challenges 1`, `challenge_period_seconds 3600` |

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
finalize_uncontested(bet_id)             # only after challenge_deadline; a changed audit verdict re-proposes it with a new period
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
