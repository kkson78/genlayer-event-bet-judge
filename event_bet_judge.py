# v0.2.16
# { "Depends": "py-genlayer:1jb45aa8ynh2a9c9xn3b7qqh8sm5q93hwfp7jqmwsfhh8jpz09h6" }

from genlayer import *
import json

class EventBetJudge(gl.Contract):
    topic: str
    player_a: str
    player_b: str
    verdict: str
    reason: str
    is_resolved: bool

    def __init__(self, topic: str, player_a: str, player_b: str):
        self.topic = topic
        self.player_a = player_a
        self.player_b = player_b
        self.verdict = "Pending"
        self.reason = "Waiting for AI Court judgment..."
        self.is_resolved = False

    @gl.public.write
    def judge_bet(self, reference_url: str) -> None:
        if self.is_resolved:
            raise Exception("This bet has already been resolved.")

        topic = self.topic
        player_a = self.player_a
        player_b = self.player_b

        def check_truth() -> str:
            web_data = gl.nondet.web.render(reference_url, mode="text")
            prompt = f"""
You are an impartial AI Judge in the GenLayer Internet Court.
Analyze the following webpage content and decide who won the bet.

Bet Topic: {topic}
Player A's Claim: {player_a}
Player B's Claim: {player_b}

Webpage Content:
{web_data[:4000]}

Respond ONLY with a valid JSON object in this exact format:
{{
    "winner": "Player A" or "Player B" or "Draw",
    "reason": "A clear, concise 1-2 sentence explanation based on the webpage facts."
}}
"""
            result = gl.nondet.exec_prompt(prompt)
            result = result.replace("```json", "").replace("```", "").strip()
            return result

        consensus_result = gl.eq_principle.strict_eq(check_truth)
        parsed = json.loads(consensus_result)

        self.verdict = parsed.get("winner", "Draw")
        self.reason = parsed.get("reason", "No explanation provided.")
        self.is_resolved = True

    @gl.public.view
    def get_result(self) -> dict:
        return {
            "topic": self.topic,
            "player_a": self.player_a,
            "player_b": self.player_b,
            "verdict": self.verdict,
            "reason": self.reason,
            "is_resolved": self.is_resolved
        }
