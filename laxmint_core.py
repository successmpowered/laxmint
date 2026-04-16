"""
Laxmint Core — Shared logic for all Laxmint scripts.

Handles:
  - Economic calculations (LAXRES / LAXGOLD pricing from LBMA gold spot)
  - Native script policy construction
  - On-chain metadata builders (labels 2000-2005)
  - Config file I/O (config/laxmint_config.json)
  - Document hashing helpers
  - UTxO helpers for token-bearing inputs

Import in any script:
    import sys, os
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from laxmint_core import *
"""

import os
import sys
import json
import hashlib
import requests
from datetime import datetime, timezone
from pathlib import Path

# ── PyCardano imports ──────────────────────────────────────────────────────
from pycardano import (
    PaymentSigningKey, PaymentVerificationKey,
    Address, Network,
    TransactionInput, TransactionId, TransactionOutput,
    Value, MultiAsset, Asset, AssetName, ScriptHash,
    UTxO,
    NativeScript, ScriptPubkey, ScriptAll,
    AuxiliaryData, AlonzoMetadata, Metadata,
    VerificationKeyHash,
)

# ── Network / Endpoint Constants ───────────────────────────────────────────
NETWORK       = Network.MAINNET   # Vector uses addr1 prefix
OGMIOS_URL    = "https://ogmios.vector.testnet.apexfusion.org"
SUBMIT_URL    = "https://submit.vector.testnet.apexfusion.org"
KOIOS_URL     = "https://koios.vector.testnet.apexfusion.org/api/v1"

LOVELACE_PER_AP3X = 1_000_000
MIN_UTXO          = 2_000_000   # 2 AP3X minimum per UTxO
FEE               = 400_000     # 0.4 AP3X conservative fee for metadata txs

# ── Gold / Token Economics ──────────────────────────────────────────────────
TROY_OZ_TO_GRAM      = 31.1035
LAXRES_BACKING_BPS   = 6500    # 65.00% of spot
LAXGOLD_BACKING_BPS  = 10000   # 100.00% of spot (1:1 physical gold)
PRICE_FLOOR_USD_CENTS = 10_000  # $100/gram circuit breaker

TOKEN_NAME_LAXRES  = b"LAXRES"
TOKEN_NAME_LAXGOLD = b"LAXGOLD"

# ── Metadata Labels ─────────────────────────────────────────────────────────
LABEL_ORACLE   = 2000  # LBMA price update
LABEL_MINE     = 2001  # Mine registration
LABEL_VERIFIER = 2002  # Verifier registration
LABEL_LAXRES   = 2003  # LAXRES minted
LABEL_CLAIM    = 2004  # Production claim submitted
LABEL_LAXGOLD  = 2005  # LAXGOLD minted (conversion complete)

# ── Config Path ─────────────────────────────────────────────────────────────
REPO_ROOT   = Path(__file__).parent
CONFIG_PATH = REPO_ROOT / "config" / "laxmint_config.json"


# ═══════════════════════════════════════════════════════════════════════════
#  ECONOMICS
# ═══════════════════════════════════════════════════════════════════════════

def spot_per_gram_cents(spot_usd_per_oz_cents: int) -> int:
    """Convert troy-oz price (integer cents) to per-gram price (integer cents)."""
    return int(spot_usd_per_oz_cents / TROY_OZ_TO_GRAM)

def laxres_price_cents(spot_per_gram_cents_val: int) -> int:
    """LAXRES = 65% of gold spot per gram (integer USD cents)."""
    return (spot_per_gram_cents_val * LAXRES_BACKING_BPS) // 10000

def laxgold_price_cents(spot_per_gram_cents_val: int) -> int:
    """LAXGOLD = 100% of gold spot per gram (integer USD cents)."""
    return spot_per_gram_cents_val

def miner_spread_cents(spot_per_gram_cents_val: int) -> int:
    """
    The 35% spread that covers the miner's production, mining and refining costs.
    When a miner converts 1 LAXRES → 1 LAXGOLD:
      - They paid ~65% of spot value when they received LAXRES
      - The minted LAXGOLD is worth 100% of spot
      - Difference = 35% = this function's return value (per gram)
    """
    return spot_per_gram_cents_val - laxres_price_cents(spot_per_gram_cents_val)

def validate_conversion(laxres_balance: int, claim_amount: int, price_cents: int) -> tuple:
    """
    Check if a LAXRES → LAXGOLD conversion is valid.
    Returns (is_valid: bool, reason: str).
    """
    if claim_amount <= 0:
        return False, "Amount must be positive"
    if claim_amount > laxres_balance:
        return False, f"Insufficient LAXRES: have {laxres_balance}, requesting {claim_amount}"
    if price_cents < PRICE_FLOOR_USD_CENTS:
        return False, (
            f"Price circuit breaker triggered: "
            f"${price_cents/100:.2f}/gram is below floor ${PRICE_FLOOR_USD_CENTS/100:.2f}/gram"
        )
    return True, "ok"

def oracle_is_fresh(last_updated_utc: str, max_age_seconds: int = 86400) -> tuple:
    """
    Check oracle price is not stale.
    Returns (is_fresh: bool, age_seconds: int).
    Default max age: 24 hours.
    """
    try:
        last = datetime.fromisoformat(last_updated_utc.replace("Z", "+00:00"))
        now  = datetime.now(timezone.utc)
        age  = int((now - last).total_seconds())
        return age <= max_age_seconds, age
    except Exception:
        return False, -1

def fmt_usd(cents: int) -> str:
    """Format integer cents as USD string for display."""
    return f"${cents / 100:,.2f}"


# ═══════════════════════════════════════════════════════════════════════════
#  DOCUMENT HASHING
# ═══════════════════════════════════════════════════════════════════════════

def hash_file(file_path: str) -> str:
    """SHA-256 hash a file. Returns 64-char hex string (exactly at metadata limit)."""
    h = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()

def hash_string(s: str) -> str:
    """SHA-256 hash a string. Returns 64-char hex string."""
    return hashlib.sha256(s.encode("utf-8")).hexdigest()

def trunc64(s: str) -> str:
    """Truncate string to 64 bytes (Cardano metadata string limit)."""
    encoded = s.encode("utf-8")
    if len(encoded) <= 64:
        return s
    # Truncate at byte boundary
    return encoded[:64].decode("utf-8", errors="ignore")

def now_utc() -> str:
    """Current UTC time as ISO-8601 string (always ≤ 25 chars)."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

def generate_claim_id(mine_id: str, counter: int) -> str:
    """Deterministic claim ID. Format: CLM-YYYYMMDD-NNN"""
    date_str = datetime.now(timezone.utc).strftime("%Y%m%d")
    return f"CLM-{date_str}-{counter:03d}"


# ═══════════════════════════════════════════════════════════════════════════
#  CONFIG I/O
# ═══════════════════════════════════════════════════════════════════════════

def load_config() -> dict:
    """Load laxmint_config.json. Returns empty template if not found."""
    if not CONFIG_PATH.exists():
        return _empty_config()
    with open(CONFIG_PATH) as f:
        return json.load(f)

def save_config(cfg: dict):
    """Save laxmint_config.json."""
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(CONFIG_PATH, "w") as f:
        json.dump(cfg, f, indent=2)

def _empty_config() -> dict:
    return {
        "version": 1,
        "network": "vector_testnet",
        "admin_pkh": None,
        "policies": {
            "laxres": {
                "policy_id": None,
                "token_name_hex": TOKEN_NAME_LAXRES.hex(),
                "token_name_ascii": "LAXRES",
            },
            "laxgold": {
                "policy_id": None,
                "token_name_hex": TOKEN_NAME_LAXGOLD.hex(),
                "token_name_ascii": "LAXGOLD",
                "verifier_pkh": None,
            }
        },
        "mines": {},
        "verifiers": {},
        "oracle": {
            "price_usd_cents_per_oz": None,
            "price_usd_cents_per_gram": None,
            "price_source": None,
            "last_oracle_tx": None,
            "last_updated_utc": None,
        },
        "claims": {},
        "token_supply": {
            "laxres_minted_total": 0,
            "laxres_burned_total": 0,
            "laxgold_minted_total": 0,
        }
    }


# ═══════════════════════════════════════════════════════════════════════════
#  NATIVE SCRIPT POLICIES
# ═══════════════════════════════════════════════════════════════════════════

def build_laxres_policy(admin_pkh: VerificationKeyHash):
    """
    LAXRES minting policy: single admin signature required.
    ScriptPubkey(admin_pkh)
    Returns (native_script, policy_id_hex: str)
    """
    script = NativeScript(ScriptPubkey(admin_pkh))
    policy_id_hex = script.hash().payload.hex()
    return script, policy_id_hex

def build_laxgold_policy(admin_pkh: VerificationKeyHash, verifier_pkh: VerificationKeyHash):
    """
    LAXGOLD minting policy: BOTH admin AND verifier must sign.
    ScriptAll([ScriptPubkey(admin), ScriptPubkey(verifier)])

    IMPORTANT: This policy ID is immutable — it embeds both key hashes.
    Changing the verifier key requires migrating to a new policy.
    Returns (native_script, policy_id_hex: str)
    """
    script = NativeScript(ScriptAll([
        NativeScript(ScriptPubkey(admin_pkh)),
        NativeScript(ScriptPubkey(verifier_pkh)),
    ]))
    policy_id_hex = script.hash().payload.hex()
    return script, policy_id_hex

def laxres_script_from_config(cfg: dict) -> NativeScript:
    """Reconstruct the LAXRES native script from config (admin PKH)."""
    admin_pkh = VerificationKeyHash(bytes.fromhex(cfg["admin_pkh"]))
    script, _ = build_laxres_policy(admin_pkh)
    return script

def laxgold_script_from_config(cfg: dict) -> NativeScript:
    """Reconstruct the LAXGOLD native script from config (admin + verifier PKH)."""
    admin_pkh    = VerificationKeyHash(bytes.fromhex(cfg["admin_pkh"]))
    verifier_pkh = VerificationKeyHash(bytes.fromhex(cfg["policies"]["laxgold"]["verifier_pkh"]))
    script, _ = build_laxgold_policy(admin_pkh, verifier_pkh)
    return script

def policy_id_bytes(cfg: dict, token: str) -> bytes:
    """Get policy ID as bytes. token = 'laxres' or 'laxgold'."""
    return bytes.fromhex(cfg["policies"][token]["policy_id"])


# ═══════════════════════════════════════════════════════════════════════════
#  METADATA BUILDERS (labels 2000–2005)
# ═══════════════════════════════════════════════════════════════════════════

def meta_oracle(price_usd_cents_per_oz: int, source: str, admin_pkh_hex: str) -> dict:
    """Label 2000 — LBMA price oracle update."""
    per_gram = spot_per_gram_cents(price_usd_cents_per_oz)
    return {
        LABEL_ORACLE: {
            "event":              "LBMA_PRICE_ORACLE",
            "version":            1,
            "price_oz_cents":     price_usd_cents_per_oz,
            "price_gram_cents":   per_gram,
            "laxres_gram_cents":  laxres_price_cents(per_gram),
            "laxgold_gram_cents": laxgold_price_cents(per_gram),
            "source":             trunc64(source),
            "timestamp_utc":      now_utc(),
            "admin_pkh":          admin_pkh_hex,
        }
    }

def meta_mine_register(mine_id: str, name: str, location: str,
                        operator_pkh: str, survey_hash: str,
                        reserve_grams: int, admin_pkh: str) -> dict:
    """Label 2001 — Mine registration."""
    return {
        LABEL_MINE: {
            "event":           "MINE_REGISTERED",
            "version":         1,
            "mine_id":         trunc64(mine_id),
            "mine_name":       trunc64(name),
            "location":        trunc64(location),
            "operator_pkh":    operator_pkh,
            "survey_hash":     survey_hash,        # 64-char SHA-256 hex
            "reserve_grams":   reserve_grams,
            "timestamp_utc":   now_utc(),
            "admin_pkh":       admin_pkh,
        }
    }

def meta_verifier_register(verifier_id: str, name: str, verifier_pkh: str,
                             credential_hash: str, admin_pkh: str) -> dict:
    """Label 2002 — Verifier registration."""
    return {
        LABEL_VERIFIER: {
            "event":            "VERIFIER_REGISTERED",
            "version":          1,
            "verifier_id":      trunc64(verifier_id),
            "verifier_name":    trunc64(name),
            "verifier_pkh":     verifier_pkh,
            "credential_hash":  credential_hash,   # 64-char SHA-256 hex
            "timestamp_utc":    now_utc(),
            "admin_pkh":        admin_pkh,
        }
    }

def meta_laxres_mint(mine_id: str, amount_grams: int, recipient_pkh: str,
                      price_gram_cents: int, oracle_tx: str,
                      survey_hash: str, admin_pkh: str) -> dict:
    """Label 2003 — LAXRES minted and allocated to mining team."""
    return {
        LABEL_LAXRES: {
            "event":           "LAXRES_MINTED",
            "version":         1,
            "mine_id":         trunc64(mine_id),
            "amount_grams":    amount_grams,
            "recipient_pkh":   recipient_pkh,
            "price_gram_cents": price_gram_cents,
            "laxres_cents":    laxres_price_cents(price_gram_cents),
            "oracle_tx":       oracle_tx[:64] if oracle_tx else "none",
            "survey_hash":     survey_hash,
            "timestamp_utc":   now_utc(),
            "admin_pkh":       admin_pkh,
        }
    }

def meta_claim_submit(claim_id: str, mine_id: str, miner_pkh: str,
                       laxres_amount: int, assay_hash: str,
                       custody_hash: str, physical_location: str) -> dict:
    """Label 2004 — Miner submits a production claim requesting conversion."""
    return {
        LABEL_CLAIM: {
            "event":            "CLAIM_SUBMITTED",
            "version":          1,
            "claim_id":         trunc64(claim_id),
            "mine_id":          trunc64(mine_id),
            "miner_pkh":        miner_pkh,
            "laxres_amount":    laxres_amount,
            "laxgold_requested": laxres_amount,   # 1:1 gram ratio
            "assay_hash":       assay_hash,
            "custody_hash":     custody_hash,
            "location":         trunc64(physical_location),
            "timestamp_utc":    now_utc(),
        }
    }

def meta_laxgold_mint(claim_id: str, mine_id: str, laxres_burned: int,
                       laxgold_minted: int, recipient_pkh: str,
                       price_gram_cents: int, oracle_tx: str,
                       verifier_id: str, verifier_pkh: str,
                       report_hash: str, admin_pkh: str) -> dict:
    """Label 2005 — LAXGOLD minted: LAXRES burned, conversion complete."""
    return {
        LABEL_LAXGOLD: {
            "event":           "LAXGOLD_MINTED",
            "version":         1,
            "claim_id":        trunc64(claim_id),
            "mine_id":         trunc64(mine_id),
            "laxres_burned":   laxres_burned,
            "laxgold_minted":  laxgold_minted,
            "recipient_pkh":   recipient_pkh,
            "price_gram_cents": price_gram_cents,
            "oracle_tx":       oracle_tx[:64] if oracle_tx else "none",
            "verifier_id":     trunc64(verifier_id),
            "verifier_pkh":    verifier_pkh,
            "report_hash":     report_hash,
            "timestamp_utc":   now_utc(),
            "admin_pkh":       admin_pkh,
        }
    }

def make_auxiliary_data(metadata_dict: dict) -> AuxiliaryData:
    """Wrap a metadata dict in PyCardano AuxiliaryData."""
    return AuxiliaryData(AlonzoMetadata(metadata=Metadata(metadata_dict)))


# ═══════════════════════════════════════════════════════════════════════════
#  UTxO HELPERS
# ═══════════════════════════════════════════════════════════════════════════

def query_utxos(address, ogmios_url: str = OGMIOS_URL) -> list:
    """Query UTxOs via public Ogmios endpoint."""
    r = requests.post(
        ogmios_url,
        json={
            "jsonrpc": "2.0",
            "method":  "queryLedgerState/utxo",
            "params":  {"addresses": [str(address)]},
            "id": 1,
        },
        timeout=30,
    )
    return r.json().get("result", [])

def get_tip_slot(ogmios_url: str = OGMIOS_URL) -> int:
    """Get current chain tip slot."""
    r = requests.post(
        ogmios_url,
        json={"jsonrpc": "2.0", "method": "queryNetwork/tip", "params": {}, "id": 1},
        timeout=30,
    )
    return r.json()["result"]["slot"]

def best_pure_utxo(utxos_raw: list, min_val: int = MIN_UTXO):
    """Select the largest pure-lovelace UTxO (no tokens, no datum)."""
    candidates = [
        u for u in utxos_raw
        if u["value"]["ada"]["lovelace"] >= min_val
        and not any(k != "ada" for k in u["value"])
        and "datum" not in u
        and "datumHash" not in u
    ]
    candidates.sort(key=lambda u: u["value"]["ada"]["lovelace"], reverse=True)
    return candidates[0] if candidates else None

def find_token_utxo(utxos_raw: list, policy_id_hex: str,
                    token_name: bytes, min_qty: int = 1):
    """
    Find a UTxO holding at least min_qty of a specific native token.
    policy_id_hex: 56-char hex policy ID
    token_name: bytes of token name (e.g. b'LAXRES')
    Returns the raw Ogmios UTxO dict, or None.
    """
    name_hex = token_name.hex()
    for u in utxos_raw:
        for pid, assets in u["value"].items():
            if pid == "ada":
                continue
            if pid == policy_id_hex:
                qty = assets.get(name_hex, 0)
                if qty >= min_qty:
                    return u
    return None

def ogmios_to_utxo(raw: dict, address) -> UTxO:
    """Convert Ogmios UTxO to PyCardano UTxO, preserving multi-asset value."""
    tx_id  = TransactionId(bytes.fromhex(raw["transaction"]["id"]))
    tx_in  = TransactionInput(tx_id, raw["index"])
    lovelace = raw["value"]["ada"]["lovelace"]

    multi_asset = None
    for key, assets in raw["value"].items():
        if key == "ada":
            continue
        if multi_asset is None:
            multi_asset = MultiAsset()
        policy = ScriptHash(bytes.fromhex(key))
        asset_obj = Asset()
        for name_hex, qty in assets.items():
            asset_obj[AssetName(bytes.fromhex(name_hex) if name_hex else b"")] = qty
        multi_asset[policy] = asset_obj

    value  = Value(lovelace, multi_asset) if multi_asset else lovelace
    tx_out = TransactionOutput(Address.from_primitive(str(address)), value)
    return UTxO(tx_in, tx_out)

def get_token_balance(utxos_raw: list, policy_id_hex: str, token_name: bytes) -> int:
    """Sum total token quantity across all UTxOs for a given policy + name."""
    name_hex = token_name.hex()
    total = 0
    for u in utxos_raw:
        for pid, assets in u["value"].items():
            if pid == policy_id_hex:
                total += assets.get(name_hex, 0)
    return total


# ═══════════════════════════════════════════════════════════════════════════
#  ORACLE — GOLD PRICE FETCH
# ═══════════════════════════════════════════════════════════════════════════

def fetch_gold_price_cents() -> tuple:
    """
    Fetch current gold spot price from public APIs.
    Returns (price_usd_cents_per_oz: int, source: str).

    Primary:  metals.live (no API key, free)
    Fallback: GoldAPI.io (set GOLDAPI_KEY env var for access)

    For production: connect directly to LBMA AM/PM fix data.
    LBMA publishes at: https://www.lbma.org.uk/prices-and-data/precious-metal-prices
    LBMA API requires registration: https://www.lbma.org.uk/market-data-statistics
    """
    # Try metals.live first (no key required)
    try:
        r = requests.get("https://api.metals.live/v1/spot/gold", timeout=10)
        if r.status_code == 200:
            data = r.json()
            # Returns [{"gold": 3200.50, ...}] or {"gold": 3200.50}
            if isinstance(data, list):
                price_usd = float(data[0].get("gold", 0))
            else:
                price_usd = float(data.get("gold", data.get("price", 0)))
            if price_usd > 100:
                return int(price_usd * 100), "metals_live"
    except Exception:
        pass

    # Try GoldAPI.io (requires free API key)
    api_key = os.environ.get("GOLDAPI_KEY", "")
    if api_key:
        try:
            r = requests.get(
                "https://www.goldapi.io/api/XAU/USD",
                headers={"x-access-token": api_key},
                timeout=10,
            )
            if r.status_code == 200:
                data = r.json()
                price_usd = float(data.get("price", 0))
                if price_usd > 100:
                    return int(price_usd * 100), "goldapi_io"
        except Exception:
            pass

    raise RuntimeError(
        "Could not fetch gold price from any source.\n"
        "  Option 1: Set GOLDAPI_KEY env var (free at goldapi.io)\n"
        "  Option 2: Use --price flag to set manually (e.g. --price 3200.50)\n"
        "  For production: integrate LBMA official API (lbma.org.uk)"
    )


# ═══════════════════════════════════════════════════════════════════════════
#  WALLET HELPERS
# ═══════════════════════════════════════════════════════════════════════════

def load_wallet(keys_dir: str) -> tuple:
    """Load wallet from keys directory. Returns (sk, vk, address, pkh_hex)."""
    sk_path = Path(keys_dir) / "payment.skey"
    vk_path = Path(keys_dir) / "payment.vkey"

    if not sk_path.exists():
        # Generate new wallet
        Path(keys_dir).mkdir(parents=True, exist_ok=True)
        sk = PaymentSigningKey.generate()
        vk = PaymentVerificationKey.from_signing_key(sk)
        sk.save(str(sk_path))
        vk.save(str(vk_path))
        print(f"  [new wallet generated at {keys_dir}]")
    else:
        sk = PaymentSigningKey.load(str(sk_path))
        vk = PaymentVerificationKey.from_signing_key(sk)

    address = Address(vk.hash(), network=NETWORK)
    pkh_hex = vk.hash().payload.hex()
    return sk, vk, address, pkh_hex


# ═══════════════════════════════════════════════════════════════════════════
#  TRANSACTION SUBMISSION
# ═══════════════════════════════════════════════════════════════════════════

def submit_transaction(signed_tx, submit_url: str = SUBMIT_URL) -> str:
    """
    Submit a signed transaction via the Vector REST submit endpoint.
    Returns tx hash string on success, raises on failure.
    """
    cbor_bytes = signed_tx.to_cbor()
    r = requests.post(
        f"{submit_url}/api/submit/tx",
        data=cbor_bytes,
        headers={"Content-Type": "application/cbor"},
        timeout=30,
    )
    if r.status_code not in (200, 202):
        raise RuntimeError(f"Submission failed ({r.status_code}): {r.text}")
    return signed_tx.id.payload.hex()


# ═══════════════════════════════════════════════════════════════════════════
#  DISPLAY HELPERS
# ═══════════════════════════════════════════════════════════════════════════

def print_header(title: str):
    print()
    print("=" * 60)
    print(f"  {title}")
    print("=" * 60)

def print_oracle_summary(cfg: dict):
    ora = cfg.get("oracle", {})
    if not ora.get("price_usd_cents_per_gram"):
        print("  Oracle: not yet posted")
        return
    per_gram = ora["price_usd_cents_per_gram"]
    print(f"  Gold spot:  {fmt_usd(ora['price_usd_cents_per_oz'])}/oz  "
          f"({fmt_usd(per_gram)}/gram)")
    print(f"  LAXRES:     {fmt_usd(laxres_price_cents(per_gram))}/gram  (65% of spot)")
    print(f"  LAXGOLD:    {fmt_usd(laxgold_price_cents(per_gram))}/gram  (100% of spot)")
    print(f"  Miner gain: {fmt_usd(miner_spread_cents(per_gram))}/gram  (35% spread)")
    fresh, age = oracle_is_fresh(ora.get("last_updated_utc", "1970-01-01T00:00:00Z"))
    status = "FRESH" if fresh else "STALE — run 04_update_price.py"
    print(f"  Status:     {status} (age: {age//3600}h {(age%3600)//60}m)")
