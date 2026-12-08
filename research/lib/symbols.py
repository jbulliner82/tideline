"""C1: Kraken archive pair names -> (base asset, quote). USD-quoted spot pairs are what Tideline trades.

Source of truth, in order:
1. Kraken's AssetPairs (captured 2026-12-06, data/research/kraken/raw/AssetPairs_2026-12-06.json): its `wsname`
   ("XBT/USD", "A/USD", "XBT/AUSD") splits the pair exactly. Only pairs still listed on that date are in it.
2. Pairs not in it (mostly delisted): split off a known quote. When a name ends in a stablecoin that ends in "USD"
   (AUSD, PYUSD, RLUSD, TUSD), the longer quote is used only if the base that leaves is a known base (seen in AssetPairs
   or with an unambiguous quote in the archive); otherwise the quote is USD. Every pair records which rule decided it.

Bases starting with "Z" are ordinary coins (ZEC, ZRX, ZBT...) and are never dropped (the old script did, R-01).
Renamed coins stay separate assets (their histories are separate pairs on Kraken); RENAMES lists the known ones."""
import json, os

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ASSETPAIRS = os.path.join(ROOT, "data", "research", "kraken", "raw", "AssetPairs_2026-12-06.json")

ALIASES = {"XBT": "BTC", "XXBT": "BTC", "XDG": "DOGE", "XXDG": "DOGE", "XETH": "ETH", "XXRP": "XRP", "XLTC": "LTC",
           "XXLM": "XLM", "XZEC": "ZEC", "XETC": "ETC", "XMLN": "MLN", "XREP": "REP", "XXMR": "XMR", "ZUSD": "USD",
           "ZEUR": "EUR", "ZGBP": "GBP", "ZCAD": "CAD", "ZJPY": "JPY", "ZAUD": "AUD", "ZCHF": "CHF"}
# Longest first. Fiat and stablecoins Kraken quotes in, plus the crypto quotes it uses.
QUOTES = ["PYUSD", "RLUSD", "EUROP", "AUSD", "TUSD", "USDQ", "USDT", "USDC", "USDG", "USD1", "EURQ", "EURR", "EURC",
          "FIDD", "USD", "EUR", "GBP", "AUD", "CAD", "CHF", "JPY", "AED", "DAI",
          "XBT", "ETH", "DOT", "POL", "SOL"]
AMBIGUOUS_USD = {"PYUSD", "RLUSD", "AUSD", "TUSD"}          # stablecoin quotes that themselves end in USD
# Known renames on Kraken (old -> new), from public announcements; kept as separate assets.
RENAMES = {"MATIC": "POL", "RNDR": "RENDER", "EOS": "A", "FTM": "S", "MKR": "SKY", "LUNA": "LUNC (Terra Classic; LUNA2 is the new chain)"}


def normalize(asset):
    return ALIASES.get(asset, asset)


def load_assetpairs(path=ASSETPAIRS):
    """altname -> (base, quote) from Kraken's wsname. Fails loudly if the file is missing."""
    with open(path, encoding="utf-8") as f:
        res = json.load(f)["result"]
    out = {}
    for v in res.values():
        ws = v.get("wsname")
        if ws and "/" in ws:
            b, q = ws.split("/", 1)
            out[v["altname"]] = (normalize(b), normalize(q))
    return out


class Mapper:
    def __init__(self, archive_pairs, assetpairs=None):
        self.ap = load_assetpairs() if assetpairs is None else assetpairs
        self.known = {b for b, _ in self.ap.values()}
        for p in archive_pairs:                                  # bases seen with a quote that can't be confused
            for q in ("EUR", "GBP", "CAD", "CHF", "JPY", "AUD", "XBT", "USDT", "USDC"):
                if p.endswith(q) and len(p) > len(q) and p not in self.ap:
                    self.known.add(normalize(p[:-len(q)]))

    def split(self, pair):
        """(base, quote, rule). rule is 'assetpairs', 'suffix' or 'suffix-ambiguous' (no known base either way)."""
        if pair in self.ap:
            b, q = self.ap[pair]
            return b, q, "assetpairs"
        cands = [(normalize(pair[:-len(q)]), normalize(q)) for q in QUOTES if pair.endswith(q) and len(pair) > len(q)]
        if not cands:
            return pair, None, "unknown-quote"
        for b, q in cands:                                       # longest quote first
            if q in AMBIGUOUS_USD and b not in self.known:
                continue                                         # e.g. MINAUSD: "MIN" is not a coin -> MINA/USD
            if b in self.known or q not in AMBIGUOUS_USD:
                return b, q, "suffix" if b in self.known else "suffix-ambiguous"
        b, q = cands[-1]
        return b, q, "suffix-ambiguous"

    def usd_spot(self, pair):
        return self.split(pair)[1] == "USD"
