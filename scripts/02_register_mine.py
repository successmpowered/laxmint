"""
02 — Register Mine

Records a new mine / mining team on-chain (label 2001 metadata tx).
Admin signs and pays the transaction fee.

The survey document hash is anchored permanently to this block.
Future scripts reference the mine_id to track all associated tokens.

Usage:
    python scripts/02_register_mine.py \\
        --mine-id MINE-001 \\
        --mine-name "Laxmi Gold Field A" \\
        --location "Karnataka, India" \\
        --reserve-grams 10000 \\
        --survey-file docs/survey.pdf \\
        --operator-wallet wallet/miner_laxmi
"""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from laxmint_core import *
import argparse

from pycardano import (
    TransactionBuilder, TransactionOutput,
)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "shared"))
from vector_chain_context import VectorChainContext


def main():
    parser = argparse.ArgumentParser(description="Register a mine on Vector testnet")
    parser.add_argument("--mine-id",         required=True, help="Unique mine ID (e.g. MINE-001)")
    parser.add_argument("--mine-name",       required=True, help="Mine / field name")
    parser.add_argument("--location",        required=True, help="Location (country/region)")
    parser.add_argument("--reserve-grams",   required=True, type=int, help="Estimated gold reserve in grams")
    parser.add_argument("--survey-file",     default=None,  help="Path to geological survey PDF (will be hashed)")
    parser.add_argument("--operator-wallet", default=None,  help="Path to mine operator wallet dir (generated if not exists)")
    parser.add_argument("--admin-wallet",    default="wallet/admin", help="Admin wallet dir")
    args = parser.parse_args()

    print_header(f"REGISTER MINE: {args.mine_id}")

    # ── Load config ──────────────────────────────────────────────────────
    cfg = load_config()
    if not cfg["admin_pkh"]:
        print("ERROR: Run 01_setup.py first.")
        sys.exit(1)

    if args.mine_id in cfg["mines"]:
        print(f"ERROR: Mine {args.mine_id} already registered.")
        sys.exit(1)

    # ── Load admin wallet ────────────────────────────────────────────────
    admin_sk, admin_vk, admin_addr, admin_pkh = load_wallet(args.admin_wallet)
    print(f"\n  Admin:    {admin_addr}")

    # ── Load / generate operator wallet ─────────────────────────────────
    op_dir = args.operator_wallet or f"wallet/miner_{args.mine_id.lower().replace('-','_')}"
    op_sk, op_vk, op_addr, op_pkh = load_wallet(op_dir)
    print(f"  Operator: {op_addr}")
    print(f"  Operator PKH: {op_pkh}")

    # ── Hash survey document ─────────────────────────────────────────────
    if args.survey_file and os.path.exists(args.survey_file):
        survey_hash = hash_file(args.survey_file)
        print(f"\n  Survey hash: {survey_hash}")
    else:
        survey_hash = hash_string(f"{args.mine_id}:survey:placeholder")
        print(f"\n  Survey file not provided — using placeholder hash.")
        print(f"  Survey hash: {survey_hash}")
        print("  (Replace with real survey PDF hash before production use)")

    # ── Build metadata ────────────────────────────────────────────────────
    meta = meta_mine_register(
        mine_id=args.mine_id,
        name=args.mine_name,
        location=args.location,
        operator_pkh=op_pkh,
        survey_hash=survey_hash,
        reserve_grams=args.reserve_grams,
        admin_pkh=admin_pkh,
    )

    # ── Build and submit transaction ─────────────────────────────────────
    print("\n  Building transaction...")
    utxos_raw = query_utxos(admin_addr)
    if not utxos_raw:
        print("ERROR: Admin wallet has no UTxOs. Fund it first:")
        print(f"  {admin_addr}")
        sys.exit(1)

    fee_utxo_raw = best_pure_utxo(utxos_raw, min_val=MIN_UTXO + FEE)
    if not fee_utxo_raw:
        print("ERROR: No suitable UTxO for fees. Need at least 2.4 AP3X.")
        sys.exit(1)

    ctx = VectorChainContext()
    builder = TransactionBuilder(ctx)
    builder.add_input(ogmios_to_utxo(fee_utxo_raw, admin_addr))
    builder.add_output(TransactionOutput(admin_addr, MIN_UTXO))
    builder.auxiliary_data = make_auxiliary_data(meta)

    signed_tx = builder.build_and_sign(
        signing_keys=[admin_sk],
        change_address=admin_addr,
    )

    print("  Submitting...")
    tx_hash = submit_transaction(signed_tx)

    # ── Update config ─────────────────────────────────────────────────────
    cfg["mines"][args.mine_id] = {
        "mine_name":       args.mine_name,
        "location":        args.location,
        "operator_pkh":    op_pkh,
        "operator_wallet": op_dir,
        "survey_hash":     survey_hash,
        "reserve_grams":   args.reserve_grams,
        "register_tx":     tx_hash,
        "registered_at_utc": now_utc(),
        "active":          True,
    }
    save_config(cfg)

    print()
    print("=" * 60)
    print(f"  MINE REGISTERED: {args.mine_id}")
    print("=" * 60)
    print(f"  Tx hash:         {tx_hash}")
    print(f"  Mine name:       {args.mine_name}")
    print(f"  Location:        {args.location}")
    print(f"  Reserve:         {args.reserve_grams:,} grams")
    print(f"  Survey hash:     {survey_hash}")
    print(f"  Operator wallet: {op_dir}")
    print()
    print("  Next: mint LAXRES for this mine:")
    print(f"    python scripts/05_mint_laxres.py --mine-id {args.mine_id} --amount <grams>")


if __name__ == "__main__":
    main()
