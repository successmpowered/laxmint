"""
04 — Update Gold Price Oracle

Fetches the current gold spot price and posts it on-chain (label 2000 metadata).
Should be run daily before any minting activity.

The price is sourced from public APIs as a proxy for LBMA gold fixes.
For production: connect to the LBMA official data feed (lbma.org.uk).
LBMA publishes AM and PM fixes at:
  https://www.lbma.org.uk/prices-and-data/precious-metal-prices

Usage:
    python scripts/04_update_price.py                    # auto-fetch
    python scripts/04_update_price.py --price 3200.50    # manual override (USD/oz)
    python scripts/04_update_price.py --source lbma_am   # tag the source
"""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from laxmint_core import *
import argparse

from pycardano import TransactionBuilder, TransactionOutput
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "shared"))
from vector_chain_context import VectorChainContext


def main():
    parser = argparse.ArgumentParser(description="Post LBMA gold price to Vector testnet")
    parser.add_argument("--price",         type=float, default=None,     help="Manual gold price USD/oz (skips API fetch)")
    parser.add_argument("--source",        default=None,                  help="Price source label (e.g. lbma_am, lbma_pm)")
    parser.add_argument("--admin-wallet",  default="wallet/admin",        help="Admin wallet dir")
    args = parser.parse_args()

    print_header("UPDATE GOLD PRICE ORACLE")

    # ── Load config ──────────────────────────────────────────────────────
    cfg = load_config()
    if not cfg["admin_pkh"]:
        print("ERROR: Run 01_setup.py first.")
        sys.exit(1)

    admin_sk, admin_vk, admin_addr, admin_pkh = load_wallet(args.admin_wallet)
    print(f"\n  Admin: {admin_addr}")

    # ── Fetch or use manual price ────────────────────────────────────────
    if args.price:
        price_cents_per_oz = int(args.price * 100)
        source = args.source or "manual_override"
        print(f"\n  Manual price: ${args.price:.2f}/oz")
    else:
        print("\n  Fetching gold spot price...")
        try:
            price_cents_per_oz, source = fetch_gold_price_cents()
            if args.source:
                source = args.source
        except RuntimeError as e:
            print(f"\nERROR: {e}")
            sys.exit(1)

    per_gram = spot_per_gram_cents(price_cents_per_oz)

    print()
    print(f"  Gold spot:  ${price_cents_per_oz / 100:,.2f}/oz  (source: {source})")
    print(f"  Per gram:   ${per_gram / 100:,.4f}")
    print(f"  LAXRES:     ${laxres_price_cents(per_gram) / 100:,.4f}/gram (65% of spot)")
    print(f"  LAXGOLD:    ${laxgold_price_cents(per_gram) / 100:,.4f}/gram (100% of spot)")
    print(f"  Miner gain: ${miner_spread_cents(per_gram) / 100:,.4f}/gram (35% spread covers mining costs)")

    # Sanity check
    if price_cents_per_oz < 100_00:  # below $100/oz is clearly wrong
        print(f"\nERROR: Price ${price_cents_per_oz/100:.2f}/oz looks wrong. Aborting.")
        sys.exit(1)

    # ── Build metadata ────────────────────────────────────────────────────
    meta = meta_oracle(
        price_usd_cents_per_oz=price_cents_per_oz,
        source=source,
        admin_pkh_hex=admin_pkh,
    )

    # ── Build and submit transaction ─────────────────────────────────────
    print("\n  Building oracle transaction...")
    utxos_raw = query_utxos(admin_addr)
    if not utxos_raw:
        print("ERROR: Admin wallet empty.")
        sys.exit(1)

    fee_utxo_raw = best_pure_utxo(utxos_raw, min_val=MIN_UTXO + FEE)
    if not fee_utxo_raw:
        print("ERROR: No suitable UTxO for fees.")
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
    cfg["oracle"] = {
        "price_usd_cents_per_oz":   price_cents_per_oz,
        "price_usd_cents_per_gram": per_gram,
        "laxres_cents_per_gram":    laxres_price_cents(per_gram),
        "laxgold_cents_per_gram":   laxgold_price_cents(per_gram),
        "price_source":             source,
        "last_oracle_tx":           tx_hash,
        "last_updated_utc":         now_utc(),
    }
    save_config(cfg)

    print()
    print("=" * 60)
    print("  ORACLE PRICE POSTED ON-CHAIN")
    print("=" * 60)
    print(f"  Tx hash:    {tx_hash}")
    print(f"  Gold price: ${price_cents_per_oz/100:,.2f}/oz  |  ${per_gram/100:,.4f}/gram")
    print(f"  LAXRES:     ${laxres_price_cents(per_gram)/100:,.4f}/gram")
    print(f"  LAXGOLD:    ${laxgold_price_cents(per_gram)/100:,.4f}/gram")
    print()
    print("  Price is valid for 24 hours. Rerun this script daily.")
    print("  For production: connect to LBMA official API (lbma.org.uk)")


if __name__ == "__main__":
    main()
