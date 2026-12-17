# Resubmission note (English text for the Portal `다시 제출` form)

Revision 4 answers the remaining review point: when the finality audit inside
`finalize_uncontested` reached a verdict different from the proposal, the contract settled
immediately and refunded both stakes, so the side whose proposal had just been replaced
(typically Player A) never got a chance to object.

## What changed

- `finalize_uncontested` now settles only when the second-round audit confirms the proposed
  verdict.
- If the audit returns a different verdict (e.g. `PLAYER_A` was proposed, the challenge
  deadline elapsed and the audit returns `INCONCLUSIVE` because every evidence fetch failed),
  **no funds move**: the bet stays `PROPOSED`, the new verdict becomes the current proposal
  with the calling participant as proposer, `proposed_at` and `challenge_deadline` are reset
  to a full new challenge period, and the call returns `PROPOSED:<verdict>` instead of
  `SETTLED:` / `REFUNDED:`.
- The player who did not call `finalize_uncontested` therefore has a fresh window to call
  `challenge_verdict` (or to consent early with `accept_proposed_verdict`); the caller must
  wait out the new deadline before finalizing again. A verdict can only be finalized once an
  audit actually confirms the current proposal.

## Deployment (GenLayer Studio, chain id 61999)

- Production contract, `challenge_period_seconds = 3600`:
  `0x8c372cd1330c3282A3FA65519d5AaFA9883F18bD`
- Production deployment tx:
  `0xdbb295412fcc7545a56de7c5aac94e5ce688ce95ee7f12e864054d2fe3efd086`
  (ACCEPTED, `MAJORITY_AGREE`, result 1)
- Verification instance, identical source, `challenge_period_seconds = 300`:
  `0x57E48925C8915A8746C8991F403197167E4C19D0`,
  deployment tx `0xb4daadf560c886803433d6fa516ebf6c5c539c585c57a0d7009e5265e030eb18`

## The reported scenario, verified on-chain (300 s instance)

1. Player A proposes `PLAYER_A` while the evidence page is fetchable; the page is then
   removed so its URL returns 404. `propose_verdict` tx
   `0x4a74167e80bbd6e1976c446c2da0187f40f71bc8b092f2e3b15ca58f0bb19382` →
   `PROPOSED:PLAYER_A`, `challenge_deadline = proposed_at + 300`.
2. After the deadline Player B calls `finalize_uncontested` (tx
   `0xd900715fb84f4b16b93fed0bbcab44fe84953854268c2ea892574bf9240081ed`). The audit
   retrieves no source and returns `INCONCLUSIVE`.
3. Result: **`PROPOSED:INCONCLUSIVE`** — not `REFUNDED:`. `get_bet` immediately after:
   `status PROPOSED`, `proposed_verdict INCONCLUSIVE`, `proposer 0xc0d6…d652`,
   `challenge_deadline` reset to a fresh `now + 300`, `payout_amount 0`. Both players'
   balances unchanged at `locked 400 / available 100` — the stakes were not refunded.
4. Player A then calls `challenge_verdict` inside the new window (tx
   `0x97b921d8f62c2b29977b11198995398f4b0d6cd676cce21600f546c7dc0bb070`) →
   `CHALLENGED`, bond 25. The objection the review said was lost is now filed normally.
5. Repeated with a source deleted outright on a paste host: `finalize_uncontested` tx
   `0x88470289bf66595edc05765dd83a7215e7928945cf8a9bbcdc0dfeafcb0e6a7b` →
   `PROPOSED:INCONCLUSIVE`, `challenge_deadline` reset from `proposed_at 1797506627` to
   `1797506927`; the counterparty's `challenge_verdict` tx
   `0x66ca7d82e2644d38d2428ae1ea437e2f6d6ba64d029e0025639e4ab1d81fe349` → `CHALLENGED`.
6. Regression — an audit that confirms the proposal still settles: `finalize_uncontested`
   tx `0x158d8ee4d31cc2f4269527c7558d49ea2501eaf5ae1332a640ce486ae4d1d4a7` →
   `REFUNDED:INCONCLUSIVE`, `payout_amount 200`.

## The same source on the production contract (3600 s)

- `propose_verdict` tx `0xe5af4df680293676e4775d8025d8df42e44dbbb2efb24128f776f0ac5af67be7`
  → `PROPOSED:PLAYER_A`, `challenge_deadline = proposed_at + 3600`.
- After the source was removed, `finalize_uncontested` by the counterparty after its deadline (tx
  `0x6c21cff01ceaca66b8289f7f245499397150825b63b0b74a018f2c372cd1c517`) →
  **`PROPOSED:INCONCLUSIVE`**; `get_bet` shows `status PROPOSED`, `proposed_verdict INCONCLUSIVE`,
  `challenge_deadline` reset from `1797509647` to `1797513289` (a fresh one-hour window),
  `payout_amount 0`, and both players still `locked 100` — nothing was refunded.
- The counterparty then filed its objection inside the new window (`challenge_verdict` tx
  `0x9b09af704f45c7f897e6b5f037b1d39839a52e6463ad798ba33376450147f728` → `CHALLENGED`, bond 25),
  and `resolve_challenge` (tx `0xb854e43170ad4e4c4cd8ec7d31f9cd399a82a1202d9e3748e6c72f49292ca8dd`)
  closed it as `REFUNDED:INCONCLUSIVE:overturned=False`.
- `finalize_uncontested` called inside the original one-hour period had already been rejected
  (tx `0x266e084f74a0a68c43bca8949f57a9a66e05880087f455ff844d55a4226d8113`):
  "Challenge period is still open: 3572 seconds remain (deadline=1797509647, now=1797506075)".

Source code:
https://github.com/kkson78/genlayer-event-bet-judge/blob/main/event_bet_judge_v4.py
(fix commit `1e2877a`; this note and the full verification log live in the same repository). README section "Revision 4".