"""
05 — Mint LAXRES

Mints LAXRES reserve tokens and sends them to a mine operator's wallet.
1 LAXRES = 1 gram of in-ground gold reserve (valued at 65% of LBMA spot).

LAXRES represent the capital assigned to a mining team.
They are a store of value backed by the gold still in the ground.
When the gold is mined and verified, they convert 1:1 to LAXGOLD.

Usage:
    python scripts/05_mint_laxres.py \\
        --mine-id MINE-001 \\
        --amount 1000 \\
        [--recipient-wallet wallet/miner_mine_001]
"""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from laxmint_core import *
import argparse

from pycardano import TransactionBuilder, TransactionOutput, ScriptHash, AssetName
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "shared"))
from vector_chain_context import VectorChainContext


def main():
    parser = argparse.ArgumentParser(description="Mint LAXRES tokens for a mine allocation")
    parser.add_argument("--mine-id",           required=True,  help="Registered mine ID")
    parser.add_argument("--amount",            required=True,  type=int, help="Grams to allocate (1 LAXRES = 1 gram)")
    parser.add_argument("--recipient-wallet",  default=None,   help="Override recipient wallet dir (default: mine operator wallet)")
    parser.add_argument("--admin-wallet",      default="wallet/admin", help="Admin wallet dir")
    args = parser.parse_args()

    print_header(f"MINT LAXRES: {args.amount} grams → {args.mine_id}")

    # ── Load config ──────────────────────────────────────────────────────
    cfg = load_config()
    if not cfg["policies"]["laxres"]["policy_id"]:
        print("ERROR: Run 01_setup.py first.")
        sys.exit(1)

    if args.mine_id not in cfg["mines"]:
        print(f"ERROR: Mine {args.mine_id} not registered. Run 02_register_mine.py first.")
        sys.exit(1)

    mine = cfg["mines"][args.mine_id]

    # ── Oracle freshness check ───────────────────────────────────────────
    ora = cfg.get("oracle", {})
    if not ora.get("last_updated_utc"):
        print("ERROR: No oracle price posted. Run 04_update_price.py first.")
        sys.exit(1)

    fresh, age = oracle_is_fresh(ora["last_updated_utc"])
    if not fresh:
        print(f"WARNING: Oracle price is {age // 3600}h old (> 24h).")
        print("  Run 04_update_price.py to refresh before minting.")
        answer = input("  Continue anyway? [y/N]: ").strip().lower()
        if answer != "y":
            sys.exit(0)

    per_gram = ora["price_usd_cents_per_gram"]
    laxres_val = laxres_price_cents(per_gram)

    # ── Load wallets ─────────────────────────────────────────────────────
    admin_sk, admin_vk, admin_addr, admin_pkh = load_wallet(args.admin_wallet)

    recipient_dir = args.recipient_wallet or mine["operator_wallet"]
    _, _, recipient_addr, recipient_pkh = load_wallet(recipient_dir)

    print(f"\n  Admin:     {admin_addr}")
    print(f"  Recipient: {recipient_addr}")
    print(f"  Mine:      {mine['mine_name']} ({args.mine_id})")
    print(f"  Amount:    {args.amount:,} LAXRES ({args.amount:,} grams)")
    print(f"  Gold spot: ${per_gram/100:,.4f}/gram")
    print(f"  LAXRES value: ${laxres_val/100:,.4f}/gram × {args.amount} = ${laxres_val * args.amount / 100:,.2f} total")

    # ── Build LAXRES mint ────────────────────────────────────────────────
    laxres_pid_hex = cfg["policies"]["laxres"]["policy_id"]
    laxres_pid     = ScriptHash(bytes.fromhex(laxres_pid_hex))
    laxres_script  = laxres_script_from_config(cfg)
    asset_name     = AssetName(TOKEN_NAME_LAXRES)

    from pycardano import MultiAsset, Asset, Value
    mint_asset = MultiAsset()
    asset_obj  = Asset()
    asset_obj[asset_name] = args.amount
    mint_asset[laxres_pid] = asset_obj

    # ── Get UTxOs ────────────────────────────────────────────────────────
    print("\n  Querying UTxOs...")
    utxos_raw = query_utxos(admin_addr)
    if not utxos_raw:
        print("ERROR: Admin wallet empty.")
        sys.exit(1)

    fee_utxo_raw = best_pure_utxo(utxos_raw, min_val=MIN_UTXO * 2 + FEE)
    if not fee_utxo_raw:
        print("ERROR: No suitable UTxO (need ~4.4 AP3X).")
        sys.exit(1)

    # ── Build and sign ────────────────────────────────────────────────────
    oracle_tx = ora.get("last_oracle_tx", "none")
    meta = meta_laxres_mint(
        mine_id=args.mine_id,
        amount_grams=args.amount,
        recipient_pkh=recipient_pkh,
        price_gram_cents=per_gram,
        oracle_tx=oracle_tx,
        survey_hash=mine["survey_hash"],
        admin_pkh=admin_pkh,
    )

    ctx = VectorChainContext()
    builder = TransactionBuilder(ctx)
    builder.add_input(ogmios_to_utxo(fee_utxo_raw, admin_addr))

    builder.mint = mint_asset
    builder.native_scripts = [laxres_script]

    # Token output to recipient — must include MIN_UTXO ADA alongside tokens
    builder.add_output(TransactionOutput(
        recipient_addr,
        Value(MIN_UTXO, mint_asset),
    ))
    builder.auxiliary_data = make_auxiliary_data(meta)

    print("  Building transaction...")
    signed_tx = builder.build_and_sign(
        signing_keys=[admin_sk],
        change_address=admin_addr,
    )

    print("  Submitting...")
    tx_hash = submit_transaction(signed_tx)

    # ── Update config ─────────────────────────────────────────────────────
    cfg["token_supply"]["laxres_minted_total"] += args.amount
    save_config(cfg)

    print()
    print("=" * 60)
    print("  LAXRES MINTED")
    print("=" * 60)
    print(f"  Tx hash:      {tx_hash}")
    print(f"  Minted:       {args.amount:,} LAXRES")
    print(f"  Policy ID:    {laxres_pid_hex}")
    print(f"  Recipient:    {recipient_addr}")
    print(f"  Mine:         {args.mine_id} — {mine['mine_name']}")
    print(f"  Total minted: {cfg['token_supply']['laxres_minted_total']:,} LAXRES")
    print()
    print("  The mining team now holds LAXRES as their store of value.")
    print("  When gold is mined and verified, they convert LAXRES → LAXGOLD.")
    print()
    print("  Next steps:")
    print("  1. Miner submits a production claim:")
    print(f"     python scripts/06_submit_claim.py --mine-id {args.mine_id} --amount <grams>")


if __name__ == "__main__":
    main()
