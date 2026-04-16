"""
08 — Query Supply Chain State

Read-only dashboard. Shows:
  - Current oracle price and freshness
  - All registered mines and their LAXRES balances
  - All registered verifiers
  - All claims (pending and completed)
  - Total LAXRES and LAXGOLD in circulation
  - On-chain metadata for any claim or tx

Usage:
    python scripts/08_query.py              # full dashboard
    python scripts/08_query.py --claim CLM-20260416-001
    python scripts/08_query.py --balances   # wallet balances only
"""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from laxmint_core import *
import argparse
import requests


def check_wallet_balance(label: str, wallet_dir: str, laxres_pid: str, laxgold_pid: str):
    """Print token + AP3X balance for a wallet."""
    try:
        sk, vk, addr, pkh = load_wallet(wallet_dir)
        utxos = query_utxos(addr)
        ap3x  = sum(u["value"]["ada"]["lovelace"] for u in utxos) / 1_000_000
        laxres  = get_token_balance(utxos, laxres_pid,  TOKEN_NAME_LAXRES)
        laxgold = get_token_balance(utxos, laxgold_pid, TOKEN_NAME_LAXGOLD)
        print(f"  {label:<20} {str(addr)[:40]}...")
        print(f"    AP3X:    {ap3x:,.2f}")
        if laxres:  print(f"    LAXRES:  {laxres:,}")
        if laxgold: print(f"    LAXGOLD: {laxgold:,}")
    except Exception as e:
        print(f"  {label}: [error: {e}]")


def main():
    parser = argparse.ArgumentParser(description="Query Laxmint supply chain state")
    parser.add_argument("--claim",    default=None, help="Show details for a specific claim ID")
    parser.add_argument("--balances", action="store_true", help="Show wallet balances only")
    args = parser.parse_args()

    cfg = load_config()
    if not cfg["admin_pkh"]:
        print("No config found. Run 01_setup.py first.")
        sys.exit(1)

    laxres_pid  = cfg["policies"]["laxres"]["policy_id"]  or ""
    laxgold_pid = cfg["policies"]["laxgold"]["policy_id"] or ""

    # ── Single claim detail ──────────────────────────────────────────────
    if args.claim:
        claim = cfg.get("claims", {}).get(args.claim)
        if not claim:
            print(f"Claim {args.claim} not found.")
            sys.exit(1)
        print_header(f"CLAIM DETAIL: {args.claim}")
        for k, v in claim.items():
            print(f"  {k:<22}: {v}")
        return

    # ── Balances only ────────────────────────────────────────────────────
    if args.balances:
        print_header("WALLET BALANCES")
        check_wallet_balance("Admin", "wallet/admin", laxres_pid, laxgold_pid)
        for mine_id, mine in cfg.get("mines", {}).items():
            check_wallet_balance(
                f"Miner ({mine_id})", mine["operator_wallet"],
                laxres_pid, laxgold_pid
            )
        return

    # ── Full dashboard ────────────────────────────────────────────────────
    print_header("LAXMINT SUPPLY CHAIN DASHBOARD")

    # Oracle
    print("\n── GOLD PRICE ORACLE ──")
    print_oracle_summary(cfg)

    # Policies
    print("\n── TOKEN POLICIES ──")
    print(f"  LAXRES  policy ID: {laxres_pid or 'not set'}")
    print(f"  LAXGOLD policy ID: {laxgold_pid or 'not set'}")
    print(f"  Admin PKH:         {cfg['admin_pkh'] or 'not set'}")

    # Supply
    supply = cfg.get("token_supply", {})
    in_circ = supply.get("laxres_minted_total", 0) - supply.get("laxres_burned_total", 0)
    print("\n── TOKEN SUPPLY ──")
    print(f"  LAXRES minted (total):  {supply.get('laxres_minted_total', 0):>10,}")
    print(f"  LAXRES burned (total):  {supply.get('laxres_burned_total', 0):>10,}")
    print(f"  LAXRES in circulation:  {in_circ:>10,}")
    print(f"  LAXGOLD minted (total): {supply.get('laxgold_minted_total', 0):>10,}")

    # Mines
    mines = cfg.get("mines", {})
    print(f"\n── MINES ({len(mines)}) ──")
    for mid, m in mines.items():
        print(f"  {mid}: {m['mine_name']}")
        print(f"    Location:  {m['location']}")
        print(f"    Reserve:   {m['reserve_grams']:,} grams")
        print(f"    Survey:    {m['survey_hash'][:20]}...")
        print(f"    Reg Tx:    {m.get('register_tx','?')[:20]}...")

    # Verifiers
    verifiers = cfg.get("verifiers", {})
    print(f"\n── VERIFIERS ({len(verifiers)}) ──")
    for vid, v in verifiers.items():
        print(f"  {vid}: {v['verifier_name']}")
        print(f"    PKH:       {v['verifier_pkh'][:20]}...")
        print(f"    Cred hash: {v['credential_hash'][:20]}...")
        print(f"    Reg Tx:    {v.get('register_tx','?')[:20]}...")

    # Claims
    claims = cfg.get("claims", {})
    pending   = {k: v for k, v in claims.items() if v["status"] == "pending"}
    completed = {k: v for k, v in claims.items() if v["status"] == "completed"}
    print(f"\n── CLAIMS ({len(claims)} total: {len(pending)} pending, {len(completed)} completed) ──")

    if pending:
        print("\n  PENDING:")
        for cid, c in pending.items():
            print(f"  {cid}  |  {c['mine_id']}  |  {c['laxres_amount']:,}g  |  {c['submitted_at_utc']}")

    if completed:
        print("\n  COMPLETED:")
        for cid, c in completed.items():
            print(f"  {cid}  |  {c['mine_id']}  |  {c['laxres_amount']:,}g  |  {c['completed_at_utc']}")
            print(f"    Conversion Tx: {c.get('conversion_tx','?')[:40]}...")

    # Live balance check
    print("\n── LIVE WALLET BALANCES ──")
    check_wallet_balance("Admin", "wallet/admin", laxres_pid, laxgold_pid)
    for mine_id, mine in mines.items():
        check_wallet_balance(
            f"Miner ({mine_id})", mine.get("operator_wallet", ""),
            laxres_pid, laxgold_pid
        )

    print()
    print("  Tip: run 'python scripts/08_query.py --claim <id>' for full claim detail.")
    print(f"  Dashboard: https://successmpowered.github.io/laxmint/")
    print()


if __name__ == "__main__":
    main()
