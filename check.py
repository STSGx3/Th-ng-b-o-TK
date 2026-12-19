import os, time, hmac, hashlib, json, requests

GATE_KEY = os.environ["GATE_KEY"]
GATE_SECRET = os.environ["GATE_SECRET"]
TG_TOKEN = os.environ["TG_TOKEN"]
CHAT_ID = int(os.environ["TG_CHAT_ID"])
MANUAL = os.environ.get("MANUAL") == "true"
ROI_STEP = float(os.environ.get("ROI_STEP", "5"))
HOST, PREFIX = "https://api.gateio.ws", "/api/v4"
STATE = "state.json"

def gate_get(path):
    ts = str(int(time.time()))
    body_hash = hashlib.sha512(b"").hexdigest()
    msg = f"GET\n{PREFIX}{path}\n\n{body_hash}\n{ts}"
    sign = hmac.new(GATE_SECRET.encode(), msg.encode(), hashlib.sha512).hexdigest()
    h = {"KEY": GATE_KEY, "Timestamp": ts, "SIGN": sign,
         "Accept": "application/json", "X-Gate-Size-Decimal": "1"}
    r = requests.get(HOST + PREFIX + path, headers=h, timeout=15)
    r.raise_for_status()
    return r.json()

def tg_call(method, **data):
    r = requests.post(f"https://api.telegram.org/bot{TG_TOKEN}/{method}", json=data, timeout=15)
    return r.json()

def tg_send(text):
    tg_call("sendMessage", chat_id=CHAT_ID, text=text)

def load_state():
    try:
        with open(STATE) as f:
            s = json.load(f)
        return s if isinstance(s, dict) else {}
    except Exception:
        return {}

def save_state(state):
    with open(STATE, "w") as f:
        json.dump(state, f)

def calc_roi(p, pnl):
    margin = float(p.get("margin") or 0)
    if margin <= 0:
        value = abs(float(p.get("value") or 0))
        lev = float(p.get("leverage") or 0) or float(p.get("cross_leverage_limit") or 0)
        margin = (value / lev) if lev > 0 else 0
    return (pnl / margin * 100) if margin > 0 else 0.0

def update_live(report, state):
    now = time.strftime("%H:%M:%S", time.gmtime(time.time() + 7 * 3600))
    text = f"{report}\n\n🕒 Cập nhật {now} (GMT+7)"
    mid = state.get("msg_id")
    if mid:
        r = tg_call("editMessageText", chat_id=CHAT_ID, message_id=mid, text=text)
        if r.get("ok"):
            return
    r = tg_call("sendMessage", chat_id=CHAT_ID, text=text)
    if r.get("ok"):
        state["msg_id"] = r["result"]["message_id"]

def run_once():
    pos = [p for p in gate_get("/futures/usdt/positions") if float(p["size"]) != 0]
    lines, total, cur = [], 0.0, {}
    for p in pos:
        size = float(p["size"])
        pnl = float(p["unrealised_pnl"])
        roi = calc_roi(p, pnl)
        total += pnl
        key = f"{p['contract']}_{'L' if size > 0 else 'S'}"
        sign = 1 if pnl > 0 else (-1 if pnl < 0 else 0)
        cur[key] = {"pnl": pnl, "roi": roi, "sign": sign}
        side = "LONG" if size > 0 else "SHORT"
        icon = "🟢 DƯƠNG" if pnl > 0 else "🔴 ÂM" if pnl < 0 else "⚪ HÒA"
        entry = f"{float(p['entry_price']):.6g}"
        lev = p.get("leverage")
        if not lev or float(lev) == 0:
            lev = f"{p.get('cross_leverage_limit', '?')} (cross)"
        lines.append(
            f"{p['contract']} {side} x{lev}\n"
            f"  Entry {entry} | Mark {p['mark_price']}\n"
            f"  PnL: {pnl:+.4f} USDT ({roi:+.2f}%) {icon}"
        )
    lines.append(f"\nTổng: {total:+.4f} USDT")
    report = "\n".join(lines) if pos else "Không có lệnh nào đang mở."

    state = load_state()
    first = "positions" not in state
    old = state.get("positions", {})
    next_positions = {}

    opened = [k for k in cur if k not in old]
    closed = [k for k in old if k not in cur]
    roi_moves = []
    sign_changed = []

    for k, info in cur.items():
        if k not in old:
            next_positions[k] = info
            continue
        prev = old[k]
        old_roi = float(prev.get("roi", 0.0))
        old_sign = int(prev.get("sign", 0))
        diff = info["roi"] - old_roi
        flipped = old_sign != 0 and info["sign"] != 0 and old_sign != info["sign"]
        moved = abs(diff) >= ROI_STEP

        if flipped:
            sign_changed.append(f"{k} ({old_roi:+.2f}% → {info['roi']:+.2f}%)")
        elif moved:
            arrow = "📈" if diff > 0 else "📉"
            roi_moves.append(f"{arrow} {k}: {old_roi:+.2f}% → {info['roi']:+.2f}% ({diff:+.2f}%)")

        # Chỉ cập nhật mốc ROI mới khi đã báo (hoặc lần chạy đầu), để biến động chậm vẫn tích lũy đủ ngưỡng
        if first or (not MANUAL and (flipped or moved)):
            next_positions[k] = info
        else:
            # Giữ nguyên mốc roi cũ; nếu trước đó hòa (0) thì cập nhật sign khi có dấu mới
            next_positions[k] = {
                "pnl": prev.get("pnl", info["pnl"]),
                "roi": old_roi,
                "sign": info["sign"] if old_sign == 0 else old_sign,
            }

    if not first and not MANUAL:
        msg = []
        if sign_changed:
            msg.append("⚠️ Đổi dấu PnL: " + ", ".join(sign_changed))
        if roi_moves:
            msg.append(f"🔔 Biến động ROI ≥ {ROI_STEP:g}%:\n" + "\n".join(roi_moves))
        if opened:
            msg.append("🆕 Lệnh mới: " + ", ".join(opened))
        if closed:
            msg.append("✅ Đã đóng: " + ", ".join(closed))
        if msg:
            tg_send("\n".join(msg) + "\n\n" + report)

    state["positions"] = next_positions
    update_live(report, state)
    save_state(state)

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
