"""
03 — Register Verifier

Records a third-party verifier on-chain (label 2002 metadata tx).
The verifier's credential document hash is anchored to this block.

The verifier must be the SAME wallet used in 01_setup.py (wallet/verifier).
Their key hash is baked into the LAXGOLD minting policy — they must co-sign
every LAXGOLD minting transaction.

For registering additional verifiers in future, you would need to:
  - Generate a new LAXGOLD policy with the new verifier's key
  - Migrate (the policy ID changes, but old LAXGOLD remains valid)

Usage:
    python scripts/03_register_verifier.py \\
        --verifier-id VER-001 \\
        --verifier-name "Gold Standards Bureau" \\
        --credential-file docs/credential.pdf
"""

import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from laxmint_core import *
import argparse

from pycardano import TransactionBuilder, TransactionOutput
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "shared"))
from vector_chain_context import VectorChainContext


def main():
    parser = argparse.ArgumentParser(description="Register a verifier on Vector testnet")
    parser.add_argument("--verifier-id",       required=True, help="Unique verifier ID (e.g. VER-001)")
    parser.add_argument("--verifier-name",      required=True, help="Organisation name")
    parser.add_argument("--credential-file",    default=None,  help="Path to credential/certification PDF (will be hashed)")
    parser.add_argument("--admin-wallet",       default="wallet/admin",    help="Admin wallet dir")
    parser.add_argument("--verifier-wallet",    default="wallet/verifier", help="Verifier wallet dir (must match setup)")
    args = parser.parse_args()

    print_header(f"REGISTER VERIFIER: {args.verifier_id}")

    # ── Load config ──────────────────────────────────────────────────────
    cfg = load_config()
    if not cfg["admin_pkh"]:
        print("ERROR: Run 01_setup.py first.")
        sys.exit(1)

    if args.verifier_id in cfg["verifiers"]:
        print(f"ERROR: Verifier {args.verifier_id} already registered.")
        sys.exit(1)

    # ── Load wallets ─────────────────────────────────────────────────────
    admin_sk, admin_vk, admin_addr, admin_pkh = load_wallet(args.admin_wallet)
    _, ver_vk, ver_addr, ver_pkh = load_wallet(args.verifier_wallet)

    # Verify verifier PKH matches the one in the LAXGOLD policy
    policy_ver_pkh = cfg["policies"]["laxgold"].get("verifier_pkh")
    if policy_ver_pkh and ver_pkh != policy_ver_pkh:
        print("ERROR: Verifier wallet PKH does not match the LAXGOLD policy verifier.")
        print(f"  Policy expects: {policy_ver_pkh}")
        print(f"  Provided:       {ver_pkh}")
        print("  Use the same verifier wallet as in 01_setup.py")
        sys.exit(1)

    print(f"\n  Admin:    {admin_addr}")
    print(f"  Verifier: {ver_addr}")
    print(f"  Ver PKH:  {ver_pkh}")

    # ── Hash credential document ─────────────────────────────────────────
    if args.credential_file and os.path.exists(args.credential_file):
        cred_hash = hash_file(args.credential_file)
        print(f"\n  Credential hash: {cred_hash}")
    else:
        cred_hash = hash_string(f"{args.verifier_id}:credential:placeholder")
        print(f"\n  Credential file not provided — using placeholder hash.")
        print(f"  Credential hash: {cred_hash}")
        print("  (Replace with real credential PDF hash before production use)")

    # ── Build metadata ────────────────────────────────────────────────────
    meta = meta_verifier_register(
        verifier_id=args.verifier_id,
        name=args.verifier_name,
        verifier_pkh=ver_pkh,
        credential_hash=cred_hash,
        admin_pkh=admin_pkh,
    )

    # ── Build and submit transaction ─────────────────────────────────────
    print("\n  Building transaction...")
    utxos_raw = query_utxos(admin_addr)
    if not utxos_raw:
        print("ERROR: Admin wallet empty. Fund it first.")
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
    cfg["verifiers"][args.verifier_id] = {
        "verifier_name":      args.verifier_name,
        "verifier_pkh":       ver_pkh,
        "verifier_wallet":    args.verifier_wallet,
        "credential_hash":    cred_hash,
        "register_tx":        tx_hash,
        "registered_at_utc":  now_utc(),
        "active":             True,
    }
    save_config(cfg)

    print()
    print("=" * 60)
    print(f"  VERIFIER REGISTERED: {args.verifier_id}")
    print("=" * 60)
    print(f"  Tx hash:         {tx_hash}")
    print(f"  Name:            {args.verifier_name}")
    print(f"  Verifier PKH:    {ver_pkh}")
    print(f"  Credential hash: {cred_hash}")
    print()
    print("  This verifier will co-sign all LAXGOLD minting transactions.")
    print("  Their signature + admin signature = LAXGOLD minted.")


if __name__ == "__main__":
    main()
