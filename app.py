"""OrbitInvoice web UI + CLI (stdlib only).

  python3 app.py serve [port]     # web UI on http://127.0.0.1:8765
  python3 app.py invoice INV-1 G... 25 XLM "description"
  python3 app.py verify  INV-1 G... 25          # checks Horizon testnet
  python3 app.py verify  INV-1 G... 25 --public # checks Horizon mainnet
"""
import html
import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

from orbit_invoice import (HORIZON_PUBLIC, HORIZON_TESTNET, HorizonClient,
                           Invoice, InvoiceError)

PAGE = """<!doctype html><meta charset=utf-8><title>OrbitInvoice</title>
<style>body{{font-family:system-ui;max-width:720px;margin:40px auto;padding:0 16px}}
input{{width:100%;padding:8px;margin:4px 0 12px}}button{{padding:10px 18px}}
code{{word-break:break-all;background:#f2f2f2;padding:8px;display:block}}</style>
<h1>OrbitInvoice</h1>
<p>Agent-ready Stellar invoicing: memo-bound invoice, SEP-7 payment URI,
settlement proven on Horizon — not eyeballed on an explorer.</p>
<form method=get action=/invoice>
<label>Invoice ID (becomes the Stellar memo, max 28 bytes)</label>
<input name=id value="INV-2026-001" required>
<label>Destination (G... account)</label><input name=dest required>
<label>Amount</label><input name=amount value="25" required>
<label>Asset (XLM or CODE:ISSUER)</label><input name=asset value="XLM">
<label>Description</label><input name=desc value="Freelance work">
<button>Create invoice</button></form>{extra}"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urlparse(self.path)
        extra = ""
        if parsed.path == "/invoice":
            q = {k: v[0] for k, v in parse_qs(parsed.query).items()}
            try:
                inv = Invoice(q["id"], q["dest"], q["amount"],
                              q.get("asset", "XLM"), q.get("desc", ""))
                receipt = HorizonClient(HORIZON_TESTNET).verify(inv)
                status = (f"<p><b>SETTLED on testnet</b> — tx "
                          f"<code>{html.escape(receipt.tx_hash)}</code></p>"
                          if receipt else
                          "<p>Not settled yet on testnet (no matching "
                          "destination + asset + amount + memo payment).</p>")
                extra = (f"<h2>Pay this invoice</h2><code>"
                         f"{html.escape(inv.sep7_uri())}</code>{status}")
            except (InvoiceError, KeyError) as exc:
                extra = f"<p><b>Error:</b> {html.escape(str(exc))}</p>"
        body = PAGE.format(extra=extra).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def main(argv):
    if not argv or argv[0] == "serve":
        port = int(argv[1]) if len(argv) > 1 else 8765
        print(f"OrbitInvoice on http://127.0.0.1:{port}")
        HTTPServer(("127.0.0.1", port), Handler).serve_forever()
    elif argv[0] == "invoice":
        inv = Invoice(argv[1], argv[2], argv[3],
                      argv[4] if len(argv) > 4 else "XLM",
                      argv[5] if len(argv) > 5 else "")
        print(json.dumps(inv.to_dict(), indent=2))
    elif argv[0] == "verify":
        inv = Invoice(argv[1], argv[2], argv[3],
                      argv[4] if len(argv) > 4 and not argv[4].startswith("-") else "XLM")
        base = HORIZON_PUBLIC if "--public" in argv else HORIZON_TESTNET
        receipt = HorizonClient(base).verify(inv)
        print(json.dumps(receipt.to_dict(), indent=2) if receipt
              else "NOT SETTLED: no matching payment on Horizon")
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
