"""
06 — Submit Production Claim

The miner submits a formal on-chain claim requesting LAXRES → LAXGOLD conversion.
This is a metadata-only transaction (label 2004) — no tokens move.

The claim anchors:
  - Amount of gold physically produced and refined
  - Assay certificate hash (third-party analysis of gold purity)
  - Chain-of-custody document hash (transport and handling records)
  - Physical vault/storage location

The verifier and admin then review these documents and, if satisfied,
run 07_approve_claim.py to complete the conversion.

Usage:
    python scripts/06_submit_claim.py \\
        --mine-id MINE-001 \\
        --amount 500 \\
        --assay-file docs/assay_cert.pdf \\
        --custody-file docs/custody_chain.pdf \\
        --location "Vault Mumbai, Unit A-3" \\
        --miner-wallet wallet/miner_mine_001
"""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from laxmint_core import *
import argparse

from pycardano import TransactionBuilder, TransactionOutput
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "shared"))
from vector_chain_context import VectorChainContext


def main():
    parser = argparse.ArgumentParser(description="Submit a gold production claim")
    parser.add_argument("--mine-id",       required=True,  help="Mine ID")
    parser.add_argument("--amount",        required=True,  type=int, help="Grams of gold to convert")
    parser.add_argument("--assay-file",    default=None,   help="Assay certificate PDF (will be hashed)")
    parser.add_argument("--custody-file",  default=None,   help="Chain of custody document PDF (will be hashed)")
    parser.add_argument("--location",      default="",     help="Physical vault/storage location")
    parser.add_argument("--miner-wallet",  default=None,   help="Miner wallet dir (default: mine operator wallet)")
    args = parser.parse_args()

    print_header(f"SUBMIT PRODUCTION CLAIM: {args.mine_id}")

    # ── Load config ──────────────────────────────────────────────────────
    cfg = load_config()
    if args.mine_id not in cfg["mines"]:
        print(f"ERROR: Mine {args.mine_id} not registered.")
        sys.exit(1)

    mine = cfg["mines"][args.mine_id]

    # ── Load miner wallet ────────────────────────────────────────────────
    miner_dir = args.miner_wallet or mine["operator_wallet"]
    miner_sk, miner_vk, miner_addr, miner_pkh = load_wallet(miner_dir)

    print(f"\n  Miner:    {miner_addr}")
    print(f"  Mine:     {mine['mine_name']} ({args.mine_id})")
    print(f"  Claiming: {args.amount:,} grams → {args.amount:,} LAXGOLD")

    # Verify miner has enough LAXRES
    laxres_pid_hex = cfg["policies"]["laxres"]["policy_id"]
    utxos_raw = query_utxos(miner_addr)
    laxres_balance = get_token_balance(utxos_raw, laxres_pid_hex, TOKEN_NAME_LAXRES)
    print(f"  LAXRES balance: {laxres_balance:,}")

    is_valid, reason = validate_conversion(
        laxres_balance, args.amount,
        cfg.get("oracle", {}).get("price_usd_cents_per_gram", 999999)
    )
    if not is_valid:
        print(f"\nERROR: {reason}")
        sys.exit(1)

    # ── Hash documents ────────────────────────────────────────────────────
    if args.assay_file and os.path.exists(args.assay_file):
        assay_hash = hash_file(args.assay_file)
        print(f"\n  Assay hash:   {assay_hash}")
    else:
        assay_hash = hash_string(f"{args.mine_id}:assay:{now_utc()}")
        print(f"\n  Assay file not provided — using placeholder hash.")
        print(f"  Assay hash:   {assay_hash}")

    if args.custody_file and os.path.exists(args.custody_file):
        custody_hash = hash_file(args.custody_file)
        print(f"  Custody hash: {custody_hash}")
    else:
        custody_hash = hash_string(f"{args.mine_id}:custody:{now_utc()}")
        print(f"  Custody file not provided — using placeholder hash.")
        print(f"  Custody hash: {custody_hash}")

    # ── Generate claim ID ────────────────────────────────────────────────
    claim_counter = len(cfg.get("claims", {})) + 1
    claim_id = generate_claim_id(args.mine_id, claim_counter)
    print(f"\n  Claim ID: {claim_id}")

    # ── Build metadata ────────────────────────────────────────────────────
    meta = meta_claim_submit(
        claim_id=claim_id,
        mine_id=args.mine_id,
        miner_pkh=miner_pkh,
        laxres_amount=args.amount,
        assay_hash=assay_hash,
        custody_hash=custody_hash,
        physical_location=args.location or "not specified",
    )

    # ── Build and submit transaction (miner pays fee) ─────────────────────
    print("\n  Building claim transaction...")
    fee_utxo_raw = best_pure_utxo(utxos_raw, min_val=MIN_UTXO + FEE)
    if not fee_utxo_raw:
        print("ERROR: Miner wallet has insufficient AP3X for fees (need ~2.4 AP3X).")
        sys.exit(1)

    ctx = VectorChainContext()
    builder = TransactionBuilder(ctx)
    builder.add_input(ogmios_to_utxo(fee_utxo_raw, miner_addr))
    builder.add_output(TransactionOutput(miner_addr, MIN_UTXO))
    builder.auxiliary_data = make_auxiliary_data(meta)

    signed_tx = builder.build_and_sign(
        signing_keys=[miner_sk],
        change_address=miner_addr,
    )

    print("  Submitting...")
    tx_hash = submit_transaction(signed_tx)

    # ── Update config ─────────────────────────────────────────────────────
    cfg.setdefault("claims", {})[claim_id] = {
        "mine_id":          args.mine_id,
        "miner_pkh":        miner_pkh,
        "miner_wallet":     miner_dir,
        "laxres_amount":    args.amount,
        "assay_hash":       assay_hash,
        "custody_hash":     custody_hash,
        "location":         args.location,
        "claim_tx":         tx_hash,
        "status":           "pending",
        "submitted_at_utc": now_utc(),
        "conversion_tx":    None,
        "completed_at_utc": None,
    }
    save_config(cfg)

    print()
    print("=" * 60)
    print(f"  CLAIM SUBMITTED: {claim_id}")
    print("=" * 60)
    print(f"  Tx hash:      {tx_hash}")
    print(f"  Claim ID:     {claim_id}")
    print(f"  LAXRES:       {args.amount:,} (to be burned)")
    print(f"  LAXGOLD:      {args.amount:,} (to be minted)")
    print(f"  Assay hash:   {assay_hash}")
    print(f"  Custody hash: {custody_hash}")
    print(f"  Status:       PENDING VERIFICATION")
    print()
    print("  The verifier and admin must now review the documents")
    print("  and approve the claim to complete the conversion.")
    print()
    print("  Next step (verifier + admin):")
    print(f"    python scripts/07_approve_claim.py --claim-id {claim_id}")


if __name__ == "__main__":
    main()
