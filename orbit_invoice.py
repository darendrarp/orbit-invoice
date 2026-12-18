"""OrbitInvoice — agent-ready Stellar invoicing with on-chain settlement proof.

Core logic is dependency-free (stdlib only) so judges can run the tests and
the verifier without installing anything. The optional testnet demo uses
stellar-sdk (see demo_testnet.py).

Why this exists: freelancers and AI agents that get paid on Stellar today
share a bare address and then eyeball an explorer to decide whether they
were paid. OrbitInvoice binds every invoice to a memo, emits a SEP-7
payment URI a wallet (or another agent) can execute verbatim, and then
settles the invoice only when Horizon shows a successful payment matching
destination + asset + amount + memo — with anti-replay so one transaction
can never settle two invoices.
"""
from __future__ import annotations

import json
import http.client
import re
import time
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field
from decimal import Decimal, InvalidOperation

HORIZON_TESTNET = "https://horizon-testnet.stellar.org"
HORIZON_PUBLIC = "https://horizon.stellar.org"
# Stellar account ids: 'G' + 55 base32 chars. Full checksum validation is
# done by stellar-sdk/wallets at payment time; shape-checking here keeps
# the core dependency-free while rejecting obvious typos early.
_ACCOUNT_RE = re.compile(r"^G[A-Z2-7]{55}$")
_ASSET_CODE_RE = re.compile(r"^[A-Za-z0-9]{1,12}$")
MAX_MEMO_BYTES = 28  # Stellar text memo limit


class InvoiceError(ValueError):
    pass


@dataclass(frozen=True)
class Invoice:
    invoice_id: str          # doubles as the Stellar text memo (<=28 bytes)
    destination: str         # G... account that must receive the payment
    amount: str              # decimal string, max 7 dp (Stellar precision)
    asset: str = "XLM"       # "XLM" or "CODE:ISSUER"
    description: str = ""
    due: str = ""            # ISO date, informational

    def __post_init__(self):
        if not self.invoice_id or len(self.invoice_id.encode()) > MAX_MEMO_BYTES:
            raise InvoiceError("invoice_id must be 1-28 bytes (Stellar text memo limit)")
        if not _ACCOUNT_RE.match(self.destination):
            raise InvoiceError(f"invalid Stellar destination: {self.destination!r}")
        try:
            amt = Decimal(self.amount)
        except InvalidOperation:
            raise InvoiceError(f"invalid amount: {self.amount!r}") from None
        if amt <= 0:
            raise InvoiceError("amount must be positive")
        if -amt.as_tuple().exponent > 7:
            raise InvoiceError("amount has more than 7 decimal places (Stellar precision)")
        if self.asset != "XLM":
            code, sep, issuer = self.asset.partition(":")
            if not sep or not _ASSET_CODE_RE.match(code) or not _ACCOUNT_RE.match(issuer):
                raise InvoiceError("asset must be 'XLM' or 'CODE:ISSUER'")

    @property
    def amount_decimal(self) -> Decimal:
        return Decimal(self.amount)

    def sep7_uri(self) -> str:
        """SEP-7 pay URI any Stellar wallet / agent can execute verbatim."""
        params = {
            "destination": self.destination,
            "amount": format(self.amount_decimal.normalize(), "f"),
            "memo": self.invoice_id,
            "memo_type": "MEMO_TEXT",
        }
        if self.asset != "XLM":
            code, _, issuer = self.asset.partition(":")
            params["asset_code"] = code
            params["asset_issuer"] = issuer
        if self.description:
            params["msg"] = self.description[:300]
        return "web+stellar:pay?" + urllib.parse.urlencode(params)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["sep7_uri"] = self.sep7_uri()
        return d


@dataclass
class Receipt:
    invoice_id: str
    tx_hash: str
    ledger: int
    payer: str
    destination: str
    amount: str
    asset: str
    memo: str
    created_at: str

    def to_dict(self) -> dict:
        return asdict(self)


def _asset_of(record: dict) -> str:
    if record.get("asset_type") == "native":
        return "XLM"
    return f"{record.get('asset_code')}:{record.get('asset_issuer')}"


def match_payment(invoice: Invoice, payments: list[dict],
                  memos_by_hash: dict[str, str]) -> Receipt | None:
    """Return a Receipt iff a Horizon payment record settles `invoice`.

    `payments` are Horizon payment-operation records; `memos_by_hash` maps
    transaction hash -> text memo. A payment settles the invoice only when
    destination, asset, memo all match exactly and amount >= invoiced
    (overpayment settles; underpayment does not).
    """
    for rec in payments:
        if rec.get("type") != "payment":
            continue
        if not rec.get("transaction_successful", True):
            continue
        if rec.get("to") != invoice.destination:
            continue
        if _asset_of(rec) != invoice.asset:
            continue
        tx_hash = rec.get("transaction_hash", "")
        if memos_by_hash.get(tx_hash) != invoice.invoice_id:
            continue
        try:
            paid = Decimal(str(rec.get("amount", "0")))
        except InvalidOperation:
            continue
        if paid < invoice.amount_decimal:
            continue
        return Receipt(
            invoice_id=invoice.invoice_id,
            tx_hash=tx_hash,
            ledger=int(rec.get("ledger") or 0) if str(rec.get("ledger", "")).isdigit() else 0,
            payer=rec.get("from", ""),
            destination=rec["to"],
            amount=str(rec["amount"]),
            asset=invoice.asset,
            memo=invoice.invoice_id,
            created_at=rec.get("created_at", ""),
        )
    return None


@dataclass
class SettlementBook:
    """Anti-replay ledger: one tx hash settles at most one invoice, ever."""
    settled: dict[str, str] = field(default_factory=dict)  # tx_hash -> invoice_id

    def settle(self, invoice: Invoice, payments: list[dict],
               memos_by_hash: dict[str, str]) -> Receipt | None:
        receipt = match_payment(invoice, payments, memos_by_hash)
        if receipt is None:
            return None
        prior = self.settled.get(receipt.tx_hash)
        if prior is not None and prior != invoice.invoice_id:
            raise InvoiceError(
                f"replay rejected: tx {receipt.tx_hash} already settled {prior}")
        self.settled[receipt.tx_hash] = invoice.invoice_id
        return receipt


class HorizonClient:
    """Minimal read-only Horizon client (stdlib urllib, no secrets)."""

    def __init__(self, base_url: str = HORIZON_TESTNET, timeout: int = 20):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def _get(self, path: str) -> dict:
        # Retry transient truncation (some proxies cut chunked bodies).
        last = None
        for attempt in range(4):
            req = urllib.request.Request(
                self.base_url + path,
                headers={"Accept": "application/json", "User-Agent": "curl/8.5.0"})
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    return json.loads(resp.read().decode())
            except (http.client.IncompleteRead, ConnectionError, TimeoutError) as exc:
                last = exc
                time.sleep(0.5 * (attempt + 1))
        raise last

    def payments_for(self, account: str, limit: int = 50) -> list[dict]:
        data = self._get(
            f"/accounts/{account}/payments?limit={limit}&order=desc")
        return data.get("_embedded", {}).get("records", [])

    def memo_of(self, tx_hash: str) -> str:
        tx = self._get(f"/transactions/{tx_hash}")
        return tx.get("memo", "") if tx.get("memo_type") == "text" else ""

    def ledger_of(self, tx_hash: str) -> int:
        return int(self._get(f"/transactions/{tx_hash}").get("ledger", 0))

    def verify(self, invoice: Invoice, book: SettlementBook | None = None) -> Receipt | None:
        payments = self.payments_for(invoice.destination)
        # Only fetch memos for plausible candidates (right destination/asset).
        memos = {}
        for rec in payments:
            if (rec.get("type") == "payment" and rec.get("to") == invoice.destination
                    and _asset_of(rec) == invoice.asset):
                memos[rec["transaction_hash"]] = self.memo_of(rec["transaction_hash"])
        receipt = (book or SettlementBook()).settle(invoice, payments, memos)
        if receipt is not None and receipt.ledger == 0:
            receipt.ledger = self.ledger_of(receipt.tx_hash)
        return receipt
