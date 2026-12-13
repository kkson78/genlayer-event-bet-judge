"""CLI steps for deploying and exercising EventBetJudge on GenLayer Studio.

usage: python steps.py <command> [args...]
State (addresses, ids, hashes) is written under ops/. Keys come from the env.
"""
import json
import sys

from gl_common import (account, brief, client, code_text, load_state, raw_tx,
                       save_state, studio_fees, wait)

W2 = "GENLAYER_TEST_WALLET_KEY"


def ctx(name="GENLAYER_AGENT_PRIVATE_KEY"):
    acct = account(name)
    return acct, client(acct)


def show(label, value):
    print(f"== {label}: {json.dumps(value, default=str, ensure_ascii=False)[:2000]}")


def record_tx(fn, args, tx, status, summary, sender):
    st = load_state()
    st.setdefault("txs", []).append(
        {"fn": fn, "args": args, "tx": str(tx), "status": status,
         "sender": sender, "summary": summary}
    )
    save_state(st)


def do_write(address, fn, args, wallet="GENLAYER_AGENT_PRIVATE_KEY"):
    acct, c = ctx(wallet)
    print(f"write {fn} {args} from {acct.address}")
    tx = c.write_contract(address=address, function_name=fn, args=args, fees=studio_fees(c))
    print("tx", tx)
    status, r = wait(c, tx, timeout_s=240)
    summary = brief(r)
    show("status", status)
    show("outcome", summary)
    if summary.get("result") != 1 or summary.get("leader_error"):
        try:
            tr = c.debug_trace_transaction(tx)
            show("trace_tail", json.dumps(tr, default=str)[-1500:])
        except Exception as e:
            print("trace unavailable:", type(e).__name__, str(e)[:200])
    record_tx(fn, args, tx, status, summary, acct.address)
    return tx, status, summary


def do_view(address, fn, args, wallet="GENLAYER_AGENT_PRIVATE_KEY"):
    acct, c = ctx(wallet)
    res = c.read_contract(address=address, function_name=fn, args=args, account=acct)
    show(fn, res)
    return res


def cmd_deploy(period):
    acct, c = ctx()
    st = load_state()
    print("deployer", acct.address, "period", period)
    tx = c.deploy_contract(code=code_text(), args=[int(period)], fees=studio_fees(c))
    print("deploy tx", tx)
    st["pending_deploy"] = {"tx": str(tx), "period": int(period), "deployer": acct.address}
    save_state(st)
    status, r = wait(c, tx, timeout_s=240)
    summary = brief(r)
    show("status", status)
    show("outcome", summary)
    addr = str(r.get("to_address", "")) if r else ""
    print("ADDRESS", addr)
    if addr:
        st.setdefault("deployments", []).append(
            {"address": addr, "challenge_period_seconds": int(period),
             "deploy_tx": str(tx), "deployer": acct.address, "status": status,
             "result": summary.get("result")}
        )
        st.setdefault("address", addr)
        save_state(st)


def parse(args):
    out = []
    for a in args:
        try:
            out.append(json.loads(a))
        except Exception:
            out.append(a)
    return out


if __name__ == "__main__":
    cmd, rest = sys.argv[1], sys.argv[2:]
    if cmd == "deploy":
        cmd_deploy(int(rest[0]))
    elif cmd == "view":
        do_view(rest[0], rest[1], parse(rest[2:]))
    elif cmd == "view2":
        do_view(rest[0], rest[1], parse(rest[2:]), W2)
    elif cmd == "write":
        do_write(rest[0], rest[1], parse(rest[2:]))
    elif cmd == "write2":
        do_write(rest[0], rest[1], parse(rest[2:]), W2)
    elif cmd == "addr2":
        print("wallet2", account(W2).address)
    elif cmd == "balance":
        acct, c = ctx(rest[0] if rest else "GENLAYER_AGENT_PRIVATE_KEY")
        print(acct.address, c.get_balance(acct.address))
    else:
        raise SystemExit(f"unknown command {cmd}")
