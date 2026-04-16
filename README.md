# Laxmint — Gold Supply Chain on Vector Testnet

Gold supply chain tracking using two native tokens on the Vector testnet (Apex Fusion).

## Token Model

| Token | Backing | Value | Who can mint |
|---|---|---|---|
| **LAXRES** | In-ground gold reserve | 65% of LBMA spot/gram | Admin only |
| **LAXGOLD** | Verified physical gold | 100% of LBMA spot/gram | Admin + Verifier (2-of-2) |

**1 token = 1 gram of gold** (both tokens).

The 35% spread between LAXRES and LAXGOLD represents the miner's margin — covering extraction, processing and refining costs. Holders of LAXRES have a store of value in-ground; holders of LAXGOLD have verified, refined gold.

## Supply Chain Flow

```
Admin                Miner                  Verifier           Gold Holder
  |                    |                       |                    |
  |-- Register Mine -> |                       |                    |
  |-- Mint LAXRES ---→ | (65% spot, in-ground) |                    |
  |                    |-- Submit Claim -----→ |                    |
  |                    |   (assay + custody)   |-- Review docs      |
  |                    |                       |-- Sign approval    |
  |                    |←-- Burn LAXRES --------+                   |
  |                    |←-- Mint LAXGOLD -------+                   |
  |                    |                                            |
  |                    |-- Transfer LAXGOLD ----------------------→ |
```

## Scripts

| Script | Role | Description |
|---|---|---|
| `01_setup.py` | Admin | One-time init: generate wallets, derive policy IDs |
| `02_register_mine.py` | Admin | Register a mine on-chain (label 2001) |
| `03_register_verifier.py` | Admin | Register a verifier on-chain (label 2002) |
| `04_update_price.py` | Admin | Post LBMA gold price on-chain (label 2000) |
| `05_mint_laxres.py` | Admin | Mint LAXRES to a mining team (label 2003) |
| `06_submit_claim.py` | Miner | Submit production claim (label 2004) |
| `07_approve_claim.py` | Admin+Verifier | Burn LAXRES, mint LAXGOLD (label 2005) |
| `08_query.py` | Anyone | Read-only supply chain dashboard |

## Metadata Labels

| Label | Event |
|---|---|
| 2000 | LBMA price oracle update |
| 2001 | Mine registration |
| 2002 | Verifier registration |
| 2003 | LAXRES minted |
| 2004 | Production claim submitted |
| 2005 | LAXGOLD minted (conversion complete) |

## Setup

```bash
pip install -r requirements.txt

# 1. Initialise (generates wallets, derives policy IDs)
python scripts/01_setup.py

# 2. Fund admin wallet from Vector faucet (Discord)

# 3. Post gold price
python scripts/04_update_price.py

# 4. Register a mine
python scripts/02_register_mine.py \
  --mine-id MINE-001 \
  --mine-name "Laxmi Gold Field A" \
  --location "Karnataka, India" \
  --reserve-grams 10000

# 5. Register verifier
python scripts/03_register_verifier.py \
  --verifier-id VER-001 \
  --verifier-name "Gold Standards Bureau"

# 6. Mint LAXRES to mining team
python scripts/05_mint_laxres.py --mine-id MINE-001 --amount 1000

# 7. Miner submits claim
python scripts/06_submit_claim.py --mine-id MINE-001 --amount 500

# 8. Approve: burn LAXRES, mint LAXGOLD
python scripts/07_approve_claim.py --claim-id CLM-20260416-001
```

## Network

- **Chain**: Vector Testnet (Cardano-compatible, Conway era, PlutusV3)
- **Koios**: https://koios.vector.testnet.apexfusion.org/api/v1
- **Ogmios**: https://ogmios.vector.testnet.apexfusion.org
- **Submit**: https://submit.vector.testnet.apexfusion.org
- No local node required — all public endpoints.

## Key Design Decisions

1. **Native scripts, not Plutus** — simpler, no compiler needed, sufficient for multisig rules
2. **LAXGOLD policy is immutable** — the verifier key hash is baked in at setup; changing verifiers requires a new policy ID
3. **Oracle is off-chain fetched, on-chain posted** — admin posts LBMA price daily as metadata; circuit breaker rejects prices below $100/gram
4. **Document hashes on-chain** — SHA-256 of survey PDFs, assay certs, custody docs anchored permanently; anyone can verify authenticity
5. **1:1 gram ratio** — LAXRES and LAXGOLD are both 1 token per gram; the economic difference is in the market price, not the count
