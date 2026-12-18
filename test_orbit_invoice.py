import unittest
from orbit_invoice import Invoice, InvoiceError, SettlementBook, match_payment

DEST = "G" + "A" * 55
PAYER = "G" + "B" * 55
ISSUER = "G" + "C" * 55


def pay(amount="25", to=DEST, asset_type="native", tx="hash1", **kw):
    rec = {"type": "payment", "to": to, "from": PAYER, "amount": amount,
           "asset_type": asset_type, "transaction_hash": tx,
           "transaction_successful": True, "created_at": "2026-12-18T11:00:00Z"}
    rec.update(kw)
    return rec


class InvoiceValidation(unittest.TestCase):
    def test_sep7_uri_binds_memo_and_amount(self):
        inv = Invoice("INV-2026-001", DEST, "25.5000000", description="Logo work")
        uri = inv.sep7_uri()
        self.assertTrue(uri.startswith("web+stellar:pay?"))
        self.assertIn("memo=INV-2026-001", uri)
        self.assertIn("amount=25.5", uri)
        self.assertIn(f"destination={DEST}", uri)

    def test_sep7_uri_for_issued_asset(self):
        inv = Invoice("INV-2", DEST, "10", asset=f"USDC:{ISSUER}")
        self.assertIn("asset_code=USDC", inv.sep7_uri())
        self.assertIn(f"asset_issuer={ISSUER}", inv.sep7_uri())

    def test_memo_over_28_bytes_rejected(self):
        with self.assertRaises(InvoiceError):
            Invoice("X" * 29, DEST, "1")

    def test_bad_destination_rejected(self):
        with self.assertRaises(InvoiceError):
            Invoice("INV-3", "not-an-account", "1")

    def test_amount_precision_and_sign(self):
        with self.assertRaises(InvoiceError):
            Invoice("INV-4", DEST, "0.00000001")  # 8 dp > Stellar precision
        with self.assertRaises(InvoiceError):
            Invoice("INV-4", DEST, "-5")
        with self.assertRaises(InvoiceError):
            Invoice("INV-4", DEST, "0")


class Settlement(unittest.TestCase):
    def setUp(self):
        self.inv = Invoice("INV-2026-001", DEST, "25")

    def test_exact_payment_settles(self):
        r = match_payment(self.inv, [pay()], {"hash1": "INV-2026-001"})
        self.assertIsNotNone(r)
        self.assertEqual(r.tx_hash, "hash1")
        self.assertEqual(r.payer, PAYER)

    def test_overpayment_settles_underpayment_does_not(self):
        self.assertIsNotNone(match_payment(
            self.inv, [pay("30")], {"hash1": "INV-2026-001"}))
        self.assertIsNone(match_payment(
            self.inv, [pay("24.9999999")], {"hash1": "INV-2026-001"}))

    def test_wrong_memo_destination_asset_or_failed_tx_do_not_settle(self):
        self.assertIsNone(match_payment(self.inv, [pay()], {"hash1": "OTHER"}))
        self.assertIsNone(match_payment(
            self.inv, [pay(to=PAYER)], {"hash1": "INV-2026-001"}))
        self.assertIsNone(match_payment(
            self.inv, [pay(asset_type="credit_alphanum4", asset_code="USDC",
                           asset_issuer=ISSUER)], {"hash1": "INV-2026-001"}))
        self.assertIsNone(match_payment(
            self.inv, [pay(transaction_successful=False)],
            {"hash1": "INV-2026-001"}))

    def test_non_payment_operations_ignored(self):
        rec = pay()
        rec["type"] = "create_account"
        self.assertIsNone(match_payment(self.inv, [rec], {"hash1": "INV-2026-001"}))

    def test_anti_replay_one_tx_one_invoice(self):
        book = SettlementBook()
        payments, memos = [pay()], {"hash1": "INV-2026-001"}
        self.assertIsNotNone(book.settle(self.inv, payments, memos))
        # Same invoice again is idempotent; a second invoice reusing the
        # same memo+tx is rejected as replay.
        self.assertIsNotNone(book.settle(self.inv, payments, memos))
        other = Invoice("INV-2026-001", DEST, "10")  # same memo, diff amount
        other = Invoice("INV-2026-002", DEST, "25")
        memos2 = {"hash1": "INV-2026-002"}
        with self.assertRaises(InvoiceError):
            book.settle(other, payments, memos2)


if __name__ == "__main__":
    unittest.main()
