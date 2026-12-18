"""Live Stellar testnet demo: fund -> invoice -> pay -> verify on Horizon.

Generates two throwaway TESTNET keypairs, funds them with Friendbot,
pays an OrbitInvoice from payer to payee with the invoice memo, then
settles it through HorizonClient.verify() — the same code path a real
user hits. Writes demo-receipt.json (public data only). Secret keys go
to .secrets.json (gitignored, chmod 600) and are never printed.

Usage: .venv/bin/python demo_testnet.py
"""
import json
import os
import stat
import urllib.request

from stellar_sdk import Asset, Keypair, Network, Server, TransactionBuilder

from orbit_invoice import HORIZON_TESTNET, HorizonClient, Invoice

HERE = os.path.dirname(os.path.abspath(__file__))


def friendbot(public_key: str) -> None:
    url = f"https://friendbot.stellar.org/?addr={public_key}"
    req = urllib.request.Request(url, headers={"User-Agent": "curl/8.5.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        resp.read()


def main() -> None:
    payer, payee = Keypair.random(), Keypair.random()
    secrets = {"payer_secret": payer.secret, "payee_secret": payee.secret,
               "note": "throwaway testnet keys, no real funds"}
    path = os.path.join(HERE, ".secrets.json")
    with open(path, "w") as fh:
        json.dump(secrets, fh)
    os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)

    print("funding testnet accounts via Friendbot...")
    friendbot(payer.public_key)
    friendbot(payee.public_key)

    invoice = Invoice("INV-ORBIT-001", payee.public_key, "25",
                      description="OrbitInvoice demo settlement")
    print("invoice:", json.dumps(invoice.to_dict(), indent=2))

    server = Server(HORIZON_TESTNET)
    account = server.load_account(payer.public_key)
    tx = (
        TransactionBuilder(account, Network.TESTNET_NETWORK_PASSPHRASE,
                           base_fee=100)
        .append_payment_op(payee.public_key, Asset.native(), "25")
        .add_text_memo(invoice.invoice_id)
        .set_timeout(60)
        .build()
    )
    tx.sign(payer)
    result = server.submit_transaction(tx)
    print("payment submitted, hash:", result["hash"])

    receipt = HorizonClient(HORIZON_TESTNET).verify(invoice)
    assert receipt is not None, "Horizon verification failed to settle invoice"
    out = {"invoice": invoice.to_dict(), "receipt": receipt.to_dict(),
           "network": "stellar-testnet",
           "explorer": f"https://stellar.expert/explorer/testnet/tx/{receipt.tx_hash}"}
    with open(os.path.join(HERE, "demo-receipt.json"), "w") as fh:
        json.dump(out, fh, indent=2)
    print("SETTLED:", json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
