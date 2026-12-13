import os, time, hmac, hashlib, json, requests

GATE_KEY = os.environ["GATE_KEY"]
GATE_SECRET = os.environ["GATE_SECRET"]
TG_TOKEN = os.environ["TG_TOKEN"]
CHAT_ID = int(os.environ["TG_CHAT_ID"])
MANUAL = os.environ.get("MANUAL") == "true"
HOST, PREFIX = "https://api.gateio.ws", "/api/v4"
STATE = "state.json"

def gate_get(path):
    ts = str(int(time.time()))
    body_hash = hashlib.sha512(b"").hexdigest()
    msg = f"GET\n{PREFIX}{path}\n\n{body_hash}\n{ts}"
    sign = hmac.new(GATE_SECRET.encode(), msg.encode(), hashlib.sha512).hexdigest()
    h = {"KEY": GATE_KEY, "Timestamp": ts, "SIGN": sign, "Accept": "application/json", "X-Gate-Size-Decimal": "1"}
    r = requests.get(HOST + PREFIX + path, headers=h, timeout=15)
    r.raise_for_status()
    return r.json()

def tg_send(text):
    requests.post(f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
                  json={"chat_id": CHAT_ID, "text": text}, timeout=15)

def run_once():
    pos = [p for p in gate_get("/futures/usdt/positions") if float(p["size"]) != 0]
    lines, total, signs = [], 0.0, {}
    for p in pos:
        pnl = float(p["unrealised_pnl"])
        total += pnl
        signs[p["contract"]] = 1 if pnl > 0 else -1
        side = "LONG" if float(p["size"]) > 0 else "SHORT"
        icon = "🟢 DƯƠNG" if pnl > 0 else "🔴 ÂM" if pnl < 0 else "⚪ HÒA"
        lines.append(f"{p['contract']} {side} x{p['leverage']}\n  Entry {p['entry_price']} | Mark {p['mark_price']}\n  PnL: {pnl:+.4f} USDT {icon}")
    lines.append(f"\nTổng: {total:+.4f} USDT")
    report = "\n".join(lines) if pos else "Không có lệnh nào đang mở."

    old = json.load(open(STATE)) if os.path.exists(STATE) else {}
    changed = [c for c, s in signs.items() if c in old and old[c] != s]
    opened = [c for c in signs if c not in old]
    closed = [c for c in old if c not in signs]
    json.dump(signs, open(STATE, "w"))

    if MANUAL:
        tg_send(report)
    elif changed or opened or closed:
        msg = []
        if changed: msg.append("⚠️ Đổi dấu PnL: " + ", ".join(changed))
        if opened and old: msg.append("🆕 Lệnh mới: " + ", ".join(opened))
        if closed: msg.append("✅ Đã đóng: " + ", ".join(closed))
        if msg:
            tg_send("\n".join(msg) + "\n\n" + report)

if MANUAL:
    run_once()
else:
    for i in range(5):
        try:
            run_once()
        except Exception as e:
            print("loi:", type(e).__name__)
        if i < 4:
            time.sleep(60)
