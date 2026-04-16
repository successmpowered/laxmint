"""
01 — Setup Laxmint

One-time initialisation. Run this FIRST before any other script.

  - Generates (or loads) the admin wallet
  - Generates (or loads) the verifier wallet
  - Derives LAXRES policy  (ScriptPubkey: admin only)
  - Derives LAXGOLD policy (ScriptAll:  admin + verifier)
  - Writes config/laxmint_config.json

No on-chain transaction — policy IDs are deterministic from key hashes.

Usage:
    python scripts/01_setup.py
    python scripts/01_setup.py --admin-wallet wallet/admin --verifier-wallet wallet/verifier
"""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from laxmint_core import *
import argparse


def main():
    parser = argparse.ArgumentParser(description="Initialise Laxmint on Vector testnet")
    parser.add_argument("--admin-wallet",    default="wallet/admin",    help="Path to admin wallet dir")
    parser.add_argument("--verifier-wallet", default="wallet/verifier", help="Path to verifier wallet dir")
    args = parser.parse_args()

    print_header("LAXMINT SETUP")

    # ── Load / generate wallets ──────────────────────────────────────────
    print("\n[1/4] Admin wallet")
    admin_sk, admin_vk, admin_addr, admin_pkh = load_wallet(args.admin_wallet)
    print(f"  Address: {admin_addr}")
    print(f"  PKH:     {admin_pkh}")

    print("\n[2/4] Verifier wallet")
    ver_sk, ver_vk, ver_addr, ver_pkh = load_wallet(args.verifier_wallet)
    print(f"  Address: {ver_addr}")
    print(f"  PKH:     {ver_pkh}")

    # ── Derive policies ──────────────────────────────────────────────────
    print("\n[3/4] Deriving minting policies")

    laxres_script, laxres_pid  = build_laxres_policy(admin_vk.hash())
    laxgold_script, laxgold_pid = build_laxgold_policy(admin_vk.hash(), ver_vk.hash())

    print(f"  LAXRES  policy ID: {laxres_pid}")
    print(f"  LAXGOLD policy ID: {laxgold_pid}")
    print()
    print("  LAXRES  rule:  admin signature ONLY")
    print("  LAXGOLD rule:  admin AND verifier signatures (2-of-2)")
    print()
    print("  ⚠  WARNING: The LAXGOLD policy ID is IMMUTABLE.")
    print("     It embeds the verifier key hash directly.")
    print("     Changing the verifier key requires a NEW policy ID.")

    # ── Write config ─────────────────────────────────────────────────────
    print("\n[4/4] Writing config/laxmint_config.json")

    cfg = load_config()
    cfg["admin_pkh"] = admin_pkh
    cfg["policies"]["laxres"]["policy_id"]  = laxres_pid
    cfg["policies"]["laxgold"]["policy_id"] = laxgold_pid
    cfg["policies"]["laxgold"]["verifier_pkh"] = ver_pkh
    save_config(cfg)

    print(f"  Saved to {CONFIG_PATH}")

    # ── Summary ──────────────────────────────────────────────────────────
    print()
    print("=" * 60)
    print("  SETUP COMPLETE")
    print("=" * 60)
    print()
    print("  Next steps:")
    print()
    print("  1. Fund the admin wallet from the Vector faucet (Discord):")
    print(f"     {admin_addr}")
    print()
    print("  2. Fund the verifier wallet (needs AP3X for tx fees):")
    print(f"     {ver_addr}")
    print()
    print("  3. Post the current gold price on-chain:")
    print("     python scripts/04_update_price.py")
    print()
    print("  4. Register a mine:")
    print("     python scripts/02_register_mine.py --mine-id MINE-001 \\")
    print("       --mine-name 'Laxmi Gold Field A' --location 'Karnataka, India' \\")
    print("       --reserve-grams 10000 --survey-file docs/survey.pdf")
    print()
    print("  5. Register a verifier:")
    print("     python scripts/03_register_verifier.py --verifier-id VER-001 \\")
    print("       --verifier-name 'Gold Standards Bureau' \\")
    print("       --credential-file docs/credential.pdf")
    print()


if __name__ == "__main__":
    main()
