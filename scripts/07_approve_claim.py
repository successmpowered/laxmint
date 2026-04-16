"""
07 — Approve Claim: Burn LAXRES → Mint LAXGOLD

The critical conversion step. Requires TWO signatures:
  1. Admin signature  (required by LAXRES burn + LAXGOLD mint policy)
  2. Verifier signature (required by LAXGOLD ScriptAll policy)

In one atomic transaction:
  - Burns the miner's LAXRES tokens
  - Mints an equal number of LAXGOLD tokens
  - Sends LAXGOLD to the recipient (miner or designated gold holder)
  - Posts a permanent audit record on-chain (label 2005)

This enforces that no LAXGOLD can ever be created without a registered
verifier physically signing off on the gold production.

Usage:
    python scripts/07_approve_claim.py \\
        --claim-id CLM-20260416-001 \\
        [--report-file docs/verification_report.pdf] \\
        [--recipient-wallet wallet/holder] \\
        [--admin-wallet wallet/admin] \\
        [--verifier-wallet wallet/verifier]
"""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from laxmint_core import *
import argparse

from pycardano import (
    TransactionBuilder, TransactionOutput,
    MultiAsset, Asset, AssetName, ScriptHash, Value,
)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "shared"))
from vector_chain_context import VectorChainContext


def main():
    parser = argparse.ArgumentParser(description="Approve a production claim: burn LAXRES, mint LAXGOLD")
    parser.add_argument("--claim-id",          required=True,  help="Claim ID (e.g. CLM-20260416-001)")
    parser.add_argument("--report-file",        default=None,   help="Verification report PDF (will be hashed)")
    parser.add_argument("--recipient-wallet",   default=None,   help="LAXGOLD recipient wallet (default: miner wallet)")
    parser.add_argument("--admin-wallet",       default="wallet/admin",    help="Admin wallet dir")
    parser.add_argument("--verifier-wallet",    default="wallet/verifier", help="Verifier wallet dir")
    parser.add_argument("--verifier-id",        default=None,   help="Verifier ID from registry (e.g. VER-001)")
    args = parser.parse_args()

    print_header(f"APPROVE CLAIM: {args.claim_id}")

    # ── Load config ──────────────────────────────────────────────────────
    cfg = load_config()
    if args.claim_id not in cfg.get("claims", {}):
        print(f"ERROR: Claim {args.claim_id} not found. Run 06_submit_claim.py first.")
        sys.exit(1)

    claim = cfg["claims"][args.claim_id]
    if claim["status"] != "pending":
        print(f"ERROR: Claim {args.claim_id} is already {claim['status']}.")
        sys.exit(1)

    mine_id = claim["mine_id"]
    mine    = cfg["mines"][mine_id]
    laxres_amount = claim["laxres_amount"]

    print(f"\n  Claim:    {args.claim_id}")
    print(f"  Mine:     {mine['mine_name']} ({mine_id})")
    print(f"  Burn:     {laxres_amount:,} LAXRES")
    print(f"  Mint:     {laxres_amount:,} LAXGOLD")

    # ── Find registered verifier ─────────────────────────────────────────
    verifier_id = args.verifier_id
    if not verifier_id and cfg.get("verifiers"):
        verifier_id = next(
            (vid for vid, v in cfg["verifiers"].items() if v.get("active")),
            None
        )
    if not verifier_id or verifier_id not in cfg.get("verifiers", {}):
        print("ERROR: No registered active verifier found. Run 03_register_verifier.py first.")
        sys.exit(1)

    verifier_info = cfg["verifiers"][verifier_id]
    print(f"\n  Verifier: {verifier_info['verifier_name']} ({verifier_id})")

    # ── Load wallets ─────────────────────────────────────────────────────
    admin_sk,   admin_vk,   admin_addr,   admin_pkh   = load_wallet(args.admin_wallet)
    verifier_sk, verifier_vk, verifier_addr, verifier_pkh = load_wallet(args.verifier_wallet)

    # Verify verifier PKH matches policy
    policy_ver_pkh = cfg["policies"]["laxgold"]["verifier_pkh"]
    if verifier_pkh != policy_ver_pkh:
        print("ERROR: Verifier wallet does not match LAXGOLD policy.")
        print(f"  Policy verifier PKH: {policy_ver_pkh}")
        print(f"  Provided PKH:        {verifier_pkh}")
        sys.exit(1)

    # Recipient of LAXGOLD
    recipient_dir = args.recipient_wallet or claim["miner_wallet"]
    _, _, recipient_addr, recipient_pkh = load_wallet(recipient_dir)

    print(f"  Admin:     {admin_addr}")
    print(f"  Recipient: {recipient_addr}")

    # ── Hash verification report ─────────────────────────────────────────
    if args.report_file and os.path.exists(args.report_file):
        report_hash = hash_file(args.report_file)
        print(f"\n  Report hash: {report_hash}")
    else:
        report_hash = hash_string(f"{args.claim_id}:report:{now_utc()}")
        print(f"\n  No report file — placeholder hash used.")
        print(f"  Report hash: {report_hash}")

    # ── Build mint/burn assets ────────────────────────────────────────────
    laxres_pid_hex  = cfg["policies"]["laxres"]["policy_id"]
    laxgold_pid_hex = cfg["policies"]["laxgold"]["policy_id"]
    laxres_pid      = ScriptHash(bytes.fromhex(laxres_pid_hex))
    laxgold_pid     = ScriptHash(bytes.fromhex(laxgold_pid_hex))

    laxres_name  = AssetName(TOKEN_NAME_LAXRES)
    laxgold_name = AssetName(TOKEN_NAME_LAXGOLD)

    # BURN = negative quantity in mint field
    burn_asset = MultiAsset()
    burn_obj   = Asset()
    burn_obj[laxres_name] = -laxres_amount
    burn_asset[laxres_pid] = burn_obj

    # MINT = positive quantity
    mint_asset = MultiAsset()
    mint_obj   = Asset()
    mint_obj[laxgold_name] = laxres_amount
    mint_asset[laxgold_pid] = mint_obj

    # Combined mint field (both burn and mint in one tx)
    combined_mint = MultiAsset()
    combined_mint[laxres_pid]  = burn_obj
    combined_mint[laxgold_pid] = mint_obj

    # ── Get UTxOs ────────────────────────────────────────────────────────
    print("\n  Querying UTxOs...")
    admin_utxos_raw = query_utxos(admin_addr)
    miner_utxos_raw = query_utxos(Address.from_primitive(str(
        # miner address from their wallet
        load_wallet(claim["miner_wallet"])[2]
    )))

    # Admin provides fee UTxO
    fee_utxo_raw = best_pure_utxo(admin_utxos_raw, min_val=MIN_UTXO * 2 + FEE)
    if not fee_utxo_raw:
        print("ERROR: Admin needs ~4.4 AP3X for the conversion transaction.")
        sys.exit(1)

    # Miner's LAXRES-bearing UTxO
    laxres_utxo_raw = find_token_utxo(miner_utxos_raw, laxres_pid_hex, TOKEN_NAME_LAXRES, laxres_amount)
    if not laxres_utxo_raw:
        miner_balance = get_token_balance(miner_utxos_raw, laxres_pid_hex, TOKEN_NAME_LAXRES)
        print(f"ERROR: Miner wallet has only {miner_balance} LAXRES (need {laxres_amount}).")
        sys.exit(1)

    miner_addr_obj = load_wallet(claim["miner_wallet"])[2]
    laxres_utxo = ogmios_to_utxo(laxres_utxo_raw, miner_addr_obj)

    # ── Build conversion transaction ──────────────────────────────────────
    laxres_script  = laxres_script_from_config(cfg)
    laxgold_script = laxgold_script_from_config(cfg)

    ora          = cfg.get("oracle", {})
    per_gram     = ora.get("price_usd_cents_per_gram", 0)
    oracle_tx    = ora.get("last_oracle_tx", "none")

    meta = meta_laxgold_mint(
        claim_id=args.claim_id,
        mine_id=mine_id,
        laxres_burned=laxres_amount,
        laxgold_minted=laxres_amount,
        recipient_pkh=recipient_pkh,
        price_gram_cents=per_gram,
        oracle_tx=oracle_tx,
        verifier_id=verifier_id,
        verifier_pkh=verifier_pkh,
        report_hash=report_hash,
        admin_pkh=admin_pkh,
    )

    ctx     = VectorChainContext()
    builder = TransactionBuilder(ctx)

    # Manual add_input for both UTxOs
    builder.add_input(ogmios_to_utxo(fee_utxo_raw, admin_addr))
    builder.add_input(laxres_utxo)

    # Combined mint directive: burns LAXRES + mints LAXGOLD atomically
    builder.mint          = combined_mint
    builder.native_scripts = [laxres_script, laxgold_script]

    # Required signers (for ScriptAll validation)
    builder.required_signers = [admin_vk.hash(), verifier_vk.hash()]

    # LAXGOLD output to recipient
    builder.add_output(TransactionOutput(
        recipient_addr,
        Value(MIN_UTXO, mint_asset),
    ))
    builder.auxiliary_data = make_auxiliary_data(meta)

    print("  Building conversion transaction...")
    print("  (Requires signatures from BOTH admin and verifier)")

    # Both signing keys provided — PyCardano adds both as vkey witnesses
    miner_sk = load_wallet(claim["miner_wallet"])[0]
    signed_tx = builder.build_and_sign(
        signing_keys=[admin_sk, verifier_sk, miner_sk],
        change_address=admin_addr,
    )

    print("  Submitting...")
    tx_hash = submit_transaction(signed_tx)

    # ── Update config ─────────────────────────────────────────────────────
    cfg["claims"][args.claim_id]["status"]           = "completed"
    cfg["claims"][args.claim_id]["conversion_tx"]    = tx_hash
    cfg["claims"][args.claim_id]["completed_at_utc"] = now_utc()
    cfg["token_supply"]["laxres_burned_total"]   += laxres_amount
    cfg["token_supply"]["laxgold_minted_total"]  += laxres_amount
    save_config(cfg)

    supply = cfg["token_supply"]

    print()
    print("=" * 60)
    print("  CONVERSION COMPLETE ✓")
    print("=" * 60)
    print(f"  Tx hash:          {tx_hash}")
    print(f"  Claim ID:         {args.claim_id}")
    print(f"  LAXRES burned:    {laxres_amount:,}")
    print(f"  LAXGOLD minted:   {laxres_amount:,}")
    print(f"  LAXGOLD sent to:  {recipient_addr}")
    print()
    print(f"  Total LAXRES minted:  {supply['laxres_minted_total']:,}")
    print(f"  Total LAXRES burned:  {supply['laxres_burned_total']:,}")
    print(f"  Total LAXRES in circ: {supply['laxres_minted_total'] - supply['laxres_burned_total']:,}")
    print(f"  Total LAXGOLD minted: {supply['laxgold_minted_total']:,}")
    print()
    print("  The gold holder now owns LAXGOLD tokens.")
    print("  Each token represents 1 gram of verified, refined gold.")
    print(f"  Current value: ${laxgold_price_cents(per_gram)/100:,.4f}/gram")
    print()
    print("  Run 08_query.py to see the full supply chain audit trail.")


if __name__ == "__main__":
    main()
