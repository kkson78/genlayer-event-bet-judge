# EventBetJudge — Autonomous AI Referee for P2P Event Bets

An Intelligent Contract built on **GenLayer** that resolves peer-to-peer (P2P) real-world event bets without centralized human arbitrators or rigid price-feed oracles.

## Problem It Solves
Traditional smart contracts cannot natively verify nuanced real-world outcomes (e.g., news events, historical milestones, or custom disputes) without relying on centralized third-party judges. `EventBetJudge` uses GenLayer's `gl.nondet.web.render` and `gl.eq_principle.strict_eq` to fetch live web evidence and reach decentralized AI validator consensus.

## How It Works
1. **Initialize (`__init__`)**: Deploy the contract with `topic`, `player_a` claim, and `player_b` claim.
2. **Judge (`judge_bet(reference_url)`)**: Fetches real-world web data from the provided URL, evaluates both claims via LLM prompt inside a non-deterministic block, enforces validator consensus via `strict_eq`, and records the final `verdict` and `reason`.
3. **Read Verdict (`get_result()`)**: Returns the structured judgment (`topic`, `player_a`, `player_b`, `verdict`, `reason`, `is_resolved`).

## Deployed Contract (GenLayer Studio)
- **Contract Address**: `0xDa...796B`
