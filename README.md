# 🎨 NFT Mint Automation

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Web3](https://img.shields.io/badge/Web3-Ethereum-3c3c3d.svg)](https://ethereum.org)

Automated NFT minting tool with multi-chain support for Ethereum, Base, Arbitrum, and Polygon. Features contract ABI detection, dynamic gas estimation, batch minting, and comprehensive error handling.

## ✨ Features

- 🔗 **Multi-Chain** — Ethereum, Base, Arbitrum, Polygon, Optimism support
- ⛽ **Smart Gas** — Dynamic gas estimation with priority fee optimization
- 📦 **Batch Minting** — Mint multiple NFTs in single or multi-transaction batches
- 🔍 **ABI Detection** — Automatic contract ABI detection and method resolution
- 🛡️ **Safety Checks** — Balance verification, allowance checks, mint limits
- 📊 **Analytics** — Mint success tracking, gas cost analysis, ROI calculator
- 🔄 **Retry Logic** — Automatic retry with exponential backoff on failures
- 📱 **Notifications** — Telegram/Discord alerts on mint success/failure

## 🏗️ Architecture

```
┌──────────────────────────────────────────────┐
│              NFT Mint Automation              │
├──────────────────────────────────────────────┤
│  ┌──────────┐  ┌──────────┐  ┌───────────┐ │
│  │ Config   │  │ Chain    │  │ Contract  │ │
│  │ Manager  │  │ Selector │  │ Detector  │ │
│  └────┬─────┘  └────┬─────┘  └─────┬─────┘ │
│       │              │              │        │
│       ▼              ▼              ▼        │
│  ┌─────────────────────────────────────┐    │
│  │         Gas Estimator               │    │
│  │  (EIP-1559, Legacy, L2-specific)    │    │
│  └──────────────────┬──────────────────┘    │
│                     │                        │
│  ┌──────────────────▼──────────────────┐    │
│  │         Mint Engine                 │    │
│  │  (Single, Batch, Allowlist)         │    │
│  └──────────────────┬──────────────────┘    │
│                     │                        │
│  ┌──────────────────▼──────────────────┐    │
│  │      Transaction Manager            │    │
│  │  (Submit, Monitor, Retry)           │    │
│  └─────────────────────────────────────┘    │
└──────────────────────────────────────────────┘
```

## 📦 Installation

```bash
git clone https://github.com/pebri5/nft-mint-automation.git
cd nft-mint-automation

python -m venv venv
source venv/bin/activate

pip install -r requirements.txt
cp .env.example .env
nano .env

# Run the minter
python minter.py --chain ethereum --contract 0x... --quantity 5
```

## ⚙️ Configuration

| Variable | Description | Required |
|----------|-------------|----------|
| `PRIVATE_KEY` | Wallet private key | ✅ |
| `ETHEREUM_RPC` | Ethereum mainnet RPC URL | Optional |
| `BASE_RPC` | Base L2 RPC URL | Optional |
| `ARBITRUM_RPC` | Arbitrum RPC URL | Optional |
| `POLYGON_RPC` | Polygon RPC URL | Optional |
| `ETHERSCAN_API_KEY` | Etherscan API key for ABI lookup | Optional |
| `MAX_GAS_PRICE_GWEI` | Max gas price limit (default: 100) | Optional |
| `TELEGRAM_BOT_TOKEN` | Telegram bot token for notifications | Optional |
| `TELEGRAM_CHAT_ID` | Telegram chat ID for notifications | Optional |

## 🚀 Usage

```bash
# Single mint
python minter.py --chain ethereum --contract 0xABC... --quantity 1

# Batch mint with gas limit
python minter.py --chain base --contract 0xDEF... --quantity 10 --max-gas 50

# Allowlist mint with proof
python minter.py --chain ethereum --contract 0x123... --quantity 3 --proof proof.json

# Dry run (simulate without sending)
python minter.py --chain polygon --contract 0x456... --quantity 1 --dry-run
```

## 📖 API Reference

### MintEngine
```python
engine = MintEngine(chain="ethereum", private_key="0x...")
result = await engine.mint(contract_address="0x...", quantity=5)
```

### GasEstimator
```python
estimator = GasEstimator(chain="ethereum", rpc_url="...")
gas = await estimator.estimate_mint_gas(contract, quantity=1)
```

## 🤝 Contributing

Pull requests are welcome. For major changes, please open an issue first.

## 📄 License

MIT License - see [LICENSE](LICENSE) file.
