"""Shared GenLayer Studio helpers (raw-RPC based, small outputs only).

Keys come only from the environment (supplied by the vault).
"""
import json
import os
import time
from pathlib import Path

from genlayer_py import create_account, create_client
from genlayer_py.chains import studionet

ROOT = Path(__file__).resolve().parent
STATE = ROOT / "state.json"
CODE = ROOT.parent / "event_bet_judge_v4.py"

DONE = ("ACCEPTED", "FINALIZED", "UNDETERMINED", "CANCELED", "TIMEOUT", "ERROR")


def account(name="GENLAYER_AGENT_PRIVATE_KEY"):
    return create_account(os.environ[name])


def client(acct):
    return create_client(chain=studionet, account=acct)


def load_state():
    if STATE.exists():
        return json.loads(STATE.read_text())
    return {}


def save_state(state):
    STATE.write_text(json.dumps(state, indent=2, sort_keys=True))


def code_text():
    return CODE.read_text()


def studio_fees(client_obj):
    """Studio's own default fee envelope (sim_getFeeConfig -> defaultFees)."""
    cfg = client_obj.provider.make_request("sim_getFeeConfig", [])["result"]
    d = cfg["defaultFees"]["distribution"]
    dist = {k: (int(v) if isinstance(v, str) else v) for k, v in d.items()}
    dist["rotations"] = [int(r) for r in d.get("rotations", [0])]
    return {"distribution": dist, "feeValue": int(cfg["defaultFees"]["feeValue"])}


def raw_tx(client_obj, tx_hash):
    return client_obj.provider.make_request("eth_getTransactionByHash", [tx_hash])["result"]


def status_of(client_obj, tx_hash):
    r = raw_tx(client_obj, tx_hash)
    return r.get("status"), r


def wait(client_obj, tx_hash, timeout_s=600, interval=4):
    deadline = time.time() + timeout_s
    last = None
    while time.time() < deadline:
        try:
            st, r = status_of(client_obj, tx_hash)
        except Exception as e:
            last = f"RPC_ERROR {type(e).__name__}"
            time.sleep(interval)
            continue
        last = st
        if st in DONE:
            return st, r
        time.sleep(interval)
    return f"WAIT_TIMEOUT({last})", None


def brief(r):
    """Small summary of the consensus outcome fields that matter."""
    if not r:
        return {}
    out = {
        "status": r.get("status"),
        "result": r.get("result"),
        "result_name": r.get("txExecutionResultName") or r.get("result_name"),
        "votes": None,
        "leader_error": None,
        "leader_result": None,
    }
    cd = r.get("consensus_data")
    if isinstance(cd, str):
        try:
            cd = json.loads(cd)
        except Exception:
            cd = None
    if isinstance(cd, dict):
        votes = cd.get("votes")
        if isinstance(votes, dict):
            tally = {}
            for v in votes.values():
                key = v if isinstance(v, str) else json.dumps(v)
                tally[key] = tally.get(key, 0) + 1
            out["votes"] = tally
        receipts = cd.get("leader_receipt") or []
        if isinstance(receipts, list) and receipts:
            lr = receipts[0] if isinstance(receipts[0], dict) else {}
            out["leader_error"] = lr.get("error")
            res = lr.get("result")
            out["leader_result"] = res if isinstance(res, (str, int, bool, type(None))) else str(res)[:300]
    return out
