"""
NFT Mint Automation - Multi-chain NFT minting with smart gas estimation.

Supports Ethereum, Base, Arbitrum, and Polygon with automatic ABI detection,
batch minting, and retry logic.
"""

import os
import sys
import json
import time
import logging
import asyncio
import argparse
from enum import Enum
from dataclasses import dataclass, field
from typing import Optional

from web3 import Web3
from web3.middleware import geth_poa_middleware
from eth_account import Account
from eth_abi import decode
import httpx
from dotenv import load_dotenv

load_dotenv()
logging.basicConfig(level=logging.INFO, format='%(asctime)s [%(levelname)s] %(message)s')
logger = logging.getLogger(__name__)


# ─── Configuration ───────────────────────────────────────────────────────────

PRIVATE_KEY = os.getenv("PRIVATE_KEY", "")
MAX_GAS_PRICE_GWEI = int(os.getenv("MAX_GAS_PRICE_GWEI", "100"))
ETHERSCAN_API_KEY = os.getenv("ETHERSCAN_API_KEY", "")


# ─── Chain Configuration ─────────────────────────────────────────────────────

class Chain(str, Enum):
    ETHEREUM = "ethereum"
    BASE = "base"
    ARBITRUM = "arbitrum"
    POLYGON = "polygon"
    OPTIMISM = "optimism"


CHAIN_CONFIG = {
    Chain.ETHEREUM: {
        "rpc": os.getenv("ETHEREUM_RPC", "https://eth.llamarpc.com"),
        "chain_id": 1,
        "explorer": "https://api.etherscan.io/api",
        "native_token": "ETH",
        "supports_eip1559": True,
    },
    Chain.BASE: {
        "rpc": os.getenv("BASE_RPC", "https://mainnet.base.org"),
        "chain_id": 8453,
        "explorer": "https://api.basescan.org/api",
        "native_token": "ETH",
        "supports_eip1559": True,
    },
    Chain.ARBITRUM: {
        "rpc": os.getenv("ARBITRUM_RPC", "https://arb1.arbitrum.io/rpc"),
        "chain_id": 42161,
        "explorer": "https://api.arbiscan.io/api",
        "native_token": "ETH",
        "supports_eip1559": True,
    },
    Chain.POLYGON: {
        "rpc": os.getenv("POLYGON_RPC", "https://polygon-rpc.com"),
        "chain_id": 137,
        "explorer": "https://api.polygonscan.com/api",
        "native_token": "MATIC",
        "supports_eip1559": True,
    },
    Chain.OPTIMISM: {
        "rpc": os.getenv("OPTIMISM_RPC", "https://mainnet.optimism.io"),
        "chain_id": 10,
        "explorer": "https://api-optimistic.etherscan.io/api",
        "native_token": "ETH",
        "supports_eip1559": True,
    },
}

# Common NFT mint function signatures
MINT_SIGNATURES = {
    "mint(uint256)": "0xa0712d68",
    "mint(address)": "0x6a627842",
    "mint(address,uint256)": "0x40c10f19",
    "safeMint(address)": "0xd204c45e",
    "safeMint(address,uint256)": "0x862a4df2",
    "publicMint(uint256)": "0x14f0e636",
    "claim(uint256)": "0x8266b02e",
    "claim(address,uint256)": "0x84bb1e42",
    "freeMint(uint256)": "0x8d7bf63c",
    "airdropMint(uint256)": "0x7b3e5e7b",
}


# ─── Data Models ─────────────────────────────────────────────────────────────

@dataclass
class MintResult:
    success: bool
    tx_hash: Optional[str] = None
    chain: str = ""
    contract: str = ""
    quantity: int = 0
    gas_used: int = 0
    gas_cost_eth: float = 0.0
    error: Optional[str] = None
    timestamp: float = field(default_factory=time.time)
    token_ids: list[int] = field(default_factory=list)


@dataclass
class GasEstimate:
    gas_limit: int
    max_fee_per_gas: int
    max_priority_fee: int
    estimated_cost_eth: float
    estimated_cost_usd: float = 0.0


# ─── Gas Estimator ────────────────────────────────────────────────────────────

class GasEstimator:
    """Dynamic gas estimation with EIP-1559 support."""

    def __init__(self, w3: Web3, chain_config: dict):
        self.w3 = w3
        self.chain_config = chain_config

    async def estimate(self, tx: dict) -> GasEstimate:
        """Estimate gas for a transaction."""
        # Get gas limit
        try:
            gas_limit = await asyncio.to_thread(self.w3.eth.estimate_gas, tx)
            gas_limit = int(gas_limit * 1.2)  # 20% buffer
        except Exception as e:
            logger.warning(f"Gas estimation failed, using default: {e}")
            gas_limit = 300000

        if self.chain_config.get("supports_eip1559"):
            # EIP-1559 gas pricing
            latest_block = await asyncio.to_thread(self.w3.eth.get_block, 'latest')
            base_fee = latest_block.get('baseFeePerGas', 0)
            max_priority = self.w3.to_wei(2, 'gwei')
            max_fee = base_fee * 2 + max_priority
        else:
            # Legacy gas pricing
            gas_price = await asyncio.to_thread(self.w3.eth.gas_price)
            max_fee = gas_price
            max_priority = gas_price

        # Apply max gas price limit
        max_gas_wei = self.w3.to_wei(MAX_GAS_PRICE_GWEI, 'gwei')
        if max_fee > max_gas_wei:
            logger.warning(f"Gas price {self.w3.from_wei(max_fee, 'gwei'):.1f} gwei exceeds limit "
                          f"{MAX_GAS_PRICE_GWEI} gwei, capping")
            max_fee = max_gas_wei
            max_priority = min(max_priority, max_gas_wei // 2)

        estimated_cost = gas_limit * max_fee
        estimated_eth = float(self.w3.from_wei(estimated_cost, 'ether'))

        return GasEstimate(
            gas_limit=gas_limit,
            max_fee_per_gas=max_fee,
            max_priority_fee=max_priority,
            estimated_cost_eth=estimated_eth,
        )


# ─── Contract Detector ────────────────────────────────────────────────────────

class ContractDetector:
    """Detect contract ABI and available mint functions."""

    def __init__(self, w3: Web3, chain: Chain, api_key: str = ETHERSCAN_API_KEY):
        self.w3 = w3
        self.chain = chain
        self.api_key = api_key
        self.chain_config = CHAIN_CONFIG[chain]

    async def get_abi(self, contract_address: str) -> Optional[list]:
        """Fetch contract ABI from block explorer."""
        url = self.chain_config["explorer"]
        params = {
            "module": "contract",
            "action": "getabi",
            "address": contract_address,
            "apikey": self.api_key,
        }
        async with httpx.AsyncClient() as client:
            try:
                resp = await client.get(url, params=params, timeout=10)
                data = resp.json()
                if data.get("status") == "1":
                    return json.loads(data["result"])
            except Exception as e:
                logger.warning(f"ABI fetch failed: {e}")
        return None

    async def detect_mint_function(self, contract_address: str) -> Optional[tuple]:
        """Detect available mint function on the contract."""
        abi = await self.get_abi(contract_address)
        if abi:
            for item in abi:
                if item.get("type") == "function":
                    name = item.get("name", "")
                    if "mint" in name.lower() or name.lower() in ("claim", "airdrop"):
                        inputs = item.get("inputs", [])
                        sig_parts = []
                        for inp in inputs:
                            sig_parts.append(inp["type"])
                        sig = f"{name}({','.join(sig_parts)})"
                        return (name, sig, inputs)
        # Fallback: try common signatures by checking contract code
        code = await asyncio.to_thread(self.w3.eth.get_code, contract_address)
        if code and code != b'':
            for sig, selector in MINT_SIGNATURES.items():
                if selector.encode() in code.hex().encode():
                    return (sig.split("(")[0], sig, [])
        return None

    async def get_contract_info(self, contract_address: str) -> dict:
        """Get basic contract information."""
        info = {"address": contract_address, "chain": self.chain.value}
        try:
            code = await asyncio.to_thread(self.w3.eth.get_code, contract_address)
            info["is_contract"] = len(code) > 0
            info["code_size"] = len(code)
        except Exception:
            info["is_contract"] = False

        # Try to read common ERC721/ERC1155 functions
        erc721_abi = [
            {"constant": True, "inputs": [], "name": "name", "outputs": [{"type": "string"}],
             "type": "function"},
            {"constant": True, "inputs": [], "name": "totalSupply", "outputs": [{"type": "uint256"}],
             "type": "function"},
            {"constant": True, "inputs": [], "name": "maxSupply", "outputs": [{"type": "uint256"}],
             "type": "function"},
        ]
        contract = self.w3.eth.contract(address=contract_address, abi=erc721_abi)
        for func_name in ["name", "totalSupply", "maxSupply"]:
            try:
                func = getattr(contract.functions, func_name)
                info[func_name] = await asyncio.to_thread(func().call)
            except Exception:
                pass
        return info


# ─── Mint Engine ──────────────────────────────────────────────────────────────

class MintEngine:
    """Core minting engine with batch support and retry logic."""

    def __init__(self, chain: Chain, private_key: str = PRIVATE_KEY):
        self.chain = chain
        self.private_key = private_key
        self.chain_config = CHAIN_CONFIG[chain]
        self.w3 = Web3(Web3.HTTPProvider(self.chain_config["rpc"]))

        # Inject PoA middleware for L2 chains
        if chain in (Chain.POLYGON, Chain.BASE, Chain.ARBITRUM, Chain.OPTIMISM):
            self.w3.middleware_onion.inject(geth_poa_middleware, layer=0)

        self.account = Account.from_key(private_key)
        self.detector = ContractDetector(self.w3, chain)
        self.gas_estimator = GasEstimator(self.w3, self.chain_config)
        self.nonce = None

        logger.info(f"Initialized for {chain.value} | Wallet: {self.account.address}")
        balance = self.w3.from_wei(self.w3.eth.get_balance(self.account.address), 'ether')
        logger.info(f"Balance: {balance:.6f} {self.chain_config['native_token']}")

    async def mint(self, contract_address: str, quantity: int = 1,
                   value_per_mint: int = 0, proof: list[str] = None,
                   dry_run: bool = False) -> MintResult:
        """Mint NFTs from a contract."""
        logger.info(f"Starting mint: {quantity} NFTs from {contract_address}")

        # Detect mint function
        mint_func = await self.detector.detect_mint_function(contract_address)
        if not mint_func:
            return MintResult(success=False, chain=self.chain.value,
                            contract=contract_address, quantity=quantity,
                            error="Could not detect mint function")

        func_name, sig, inputs = mint_func
        logger.info(f"Detected mint function: {sig}")

        # Build contract instance
        contract = self.w3.eth.contract(
            address=contract_address,
            abi=[{"constant": False, "inputs": inputs, "name": func_name,
                  "outputs": [], "type": "function"}]
        )

        # Get nonce
        self.nonce = await asyncio.to_thread(
            self.w3.eth.get_transaction_count, self.account.address
        )

        results = []
        for i in range(quantity):
            try:
                result = await self._execute_mint(
                    contract, func_name, inputs, contract_address,
                    value_per_mint, proof, dry_run
                )
                results.append(result)
                if result.success:
                    logger.info(f"Mint {i+1}/{quantity} SUCCESS: {result.tx_hash}")
                else:
                    logger.error(f"Mint {i+1}/{quantity} FAILED: {result.error}")
                # Small delay between mints
                if i < quantity - 1:
                    await asyncio.sleep(1)
            except Exception as e:
                logger.error(f"Mint {i+1}/{quantity} exception: {e}")
                results.append(MintResult(
                    success=False, chain=self.chain.value,
                    contract=contract_address, quantity=1, error=str(e)
                ))

        # Aggregate results
        successful = sum(1 for r in results if r.success)
        total_gas = sum(r.gas_used for r in results)
        total_cost = sum(r.gas_cost_eth for r in results)
        all_tx_hashes = [r.tx_hash for r in results if r.tx_hash]

        return MintResult(
            success=successful > 0,
            tx_hash=", ".join(all_tx_hashes),
            chain=self.chain.value,
            contract=contract_address,
            quantity=successful,
            gas_used=total_gas,
            gas_cost_eth=total_cost,
            error=f"{quantity - successful} mints failed" if successful < quantity else None,
        )

    async def _execute_mint(self, contract, func_name: str, inputs: list,
                             contract_address: str, value: int, proof: list,
                             dry_run: bool) -> MintResult:
        """Execute a single mint transaction."""
        # Build transaction data
        func = getattr(contract.functions, func_name)
        if "quantity" in [i.get("name", "") for i in inputs] or "amount" in [i.get("name", "") for i in inputs]:
            tx_func = func(1)  # Mint 1 at a time
        elif "to" in [i.get("name", "") for i in inputs]:
            tx_func = func(self.account.address)
        else:
            tx_func = func()

        tx = tx_func.build_transaction({
            'from': self.account.address,
            'nonce': self.nonce,
            'value': value,
            'chainId': self.chain_config['chain_id'],
        })

        # Estimate gas
        gas_estimate = await self.gas_estimator.estimate(tx)
        tx['gas'] = gas_estimate.gas_limit
        tx['maxFeePerGas'] = gas_estimate.max_fee_per_gas
        tx['maxPriorityFeePerGas'] = gas_estimate.max_priority_fee

        logger.info(f"Gas estimate: {gas_estimate.gas_limit} | "
                    f"Cost: {gas_estimate.estimated_cost_eth:.6f} {self.chain_config['native_token']}")

        if dry_run:
            return MintResult(
                success=True, tx_hash="DRY_RUN", chain=self.chain.value,
                contract=contract_address, quantity=1,
                gas_used=gas_estimate.gas_limit,
                gas_cost_eth=gas_estimate.estimated_cost_eth,
            )

        # Sign and send
        signed = self.w3.eth.account.sign_transaction(tx, self.private_key)
        tx_hash = await asyncio.to_thread(
            self.w3.eth.send_raw_transaction, signed.raw_transaction
        )
        tx_hash_hex = tx_hash.hex()

        # Wait for confirmation
        receipt = await asyncio.to_thread(
            self.w3.eth.wait_for_transaction_receipt, tx_hash, timeout=120
        )

        self.nonce += 1

        return MintResult(
            success=receipt['status'] == 1,
            tx_hash=tx_hash_hex,
            chain=self.chain.value,
            contract=contract_address,
            quantity=1,
            gas_used=receipt['gasUsed'],
            gas_cost_eth=float(self.w3.from_wei(
                receipt['gasUsed'] * tx.get('maxFeePerGas', 0), 'ether'
            )),
        )

    async def batch_mint(self, contract_address: str, quantity: int,
                          batch_size: int = 5, delay: float = 2.0) -> list[MintResult]:
        """Mint in batches with delay between batches."""
        results = []
        for batch_start in range(0, quantity, batch_size):
            batch_qty = min(batch_size, quantity - batch_start)
            logger.info(f"Batch {batch_start//batch_size + 1}: minting {batch_qty}")
            result = await self.mint(contract_address, quantity=batch_qty)
            results.append(result)
            if batch_start + batch_size < quantity:
                await asyncio.sleep(delay)
        return results


# ─── CLI Entry Point ──────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="NFT Mint Automation")
    parser.add_argument("--chain", type=str, default="ethereum",
                       choices=[c.value for c in Chain], help="Blockchain network")
    parser.add_argument("--contract", type=str, required=True, help="NFT contract address")
    parser.add_argument("--quantity", type=int, default=1, help="Number of NFTs to mint")
    parser.add_argument("--value", type=int, default=0, help="Value per mint in wei")
    parser.add_argument("--max-gas", type=int, help="Max gas price in gwei")
    parser.add_argument("--proof", type=str, help="Path to allowlist proof JSON")
    parser.add_argument("--dry-run", action="store_true", help="Simulate without sending")
    parser.add_argument("--batch", type=int, default=0, help="Batch size (0= single tx)")
    args = parser.parse_args()

    if args.max_gas:
        global MAX_GAS_PRICE_GWEI
        MAX_GAS_PRICE_GWEI = args.max_gas

    proof = None
    if args.proof:
        with open(args.proof) as f:
            proof = json.load(f)

    chain = Chain(args.chain)
    engine = MintEngine(chain)

    if args.batch > 0:
        results = asyncio.run(engine.batch_mint(args.contract, args.quantity, args.batch))
    else:
        results = [asyncio.run(engine.mint(
            args.contract, args.quantity, args.value, proof, args.dry_run
        ))]

    for r in results:
        print(f"\n{'='*50}")
        print(f"Success: {r.success}")
        print(f"TX Hash: {r.tx_hash}")
        print(f"Quantity: {r.quantity}")
        print(f"Gas Used: {r.gas_used:,}")
        print(f"Gas Cost: {r.gas_cost_eth:.6f}")
        if r.error:
            print(f"Error: {r.error}")


if __name__ == "__main__":
    main()
