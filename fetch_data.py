#!/usr/bin/env python3
"""Lấy dữ liệu giá tài sản VN từ nguồn công khai, ghi JSON {rows, meta} cho dashboard.
Nguồn: api.fmarket.vn (DCDS, VESAF), trading.vietcap.com.vn (E1VFVN30, FUEVFVND), api.coingecko.com + api.exchange.coinbase.com (BTC),
24hmoney.vn (giá vàng DOJI, lãi suất tiền gửi, dự phòng cho ETF). Chạy: python3 -I fetch_data.py [out_dir]
"""
import json, re, sys, time, html, gzip, os, datetime as dt, http.client, urllib.request, urllib.error

OUT = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data')
HIST = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'history')
UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36'
VN = dt.timezone(dt.timedelta(hours=7))
NOW = dt.datetime.now(dt.timezone.utc)

def req(url, data=None, headers=None, raw=False):
    h = {'User-Agent': UA, 'Accept-Encoding': 'gzip'}
    h.update(headers or {})
    body = None
    if data is not None:
        body = json.dumps(data).encode() if isinstance(data, (dict, list)) else data.encode()
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=h), timeout=40) as r:
                b, enc = r.read(), r.headers.get('Content-Encoding')
            break
        except urllib.error.HTTPError as e:
            # 429: giới hạn tốc độ; 400/5xx: Vietcap đôi khi trả lỗi tạm thời
            if e.code not in (400, 429, 500, 502, 503, 504) or attempt == 3: raise
            time.sleep(20 * (attempt + 1) if e.code == 429 else 5 * (attempt + 1))
        except (OSError, http.client.HTTPException):  # mất kết nối, quá giờ, đứt giữa chừng
            if attempt == 3: raise
            time.sleep(5 * (attempt + 1))
    if enc == 'gzip' or b[:2] == b'\x1f\x8b':
        b = gzip.decompress(b)
    t = b.decode('utf8')
    return t if raw else json.loads(t)

def num(s):
    s = (s or '').replace(',', '').strip()
    try: return float(s)
    except ValueError: return None

def save(path, obj, **kw):
    """Ghi ra file tạm rồi đổi tên, để lỗi giữa chừng không làm hỏng file cũ."""
    with open(path + '.tmp', 'w', encoding='utf8') as f:
        json.dump(obj, f, ensure_ascii=False, **kw)
    os.replace(path + '.tmp', path)

def write(name, rows, source):
    """Ghi gọn: tên cột một lần, mỗi dòng là một mảng giá trị (nhẹ hơn ~2 lần)."""
    if not rows: raise RuntimeError(name + ': nguồn không trả dữ liệu, giữ file cũ')
    cols = list(rows[0].keys())
    out = {'src': source, 'at': NOW.isoformat(timespec='seconds'), 'cols': cols,
           'rows': [[r.get(c) for c in cols] for r in rows]}
    save(os.path.join(OUT, name + '.json'), out, separators=(',', ':'))
    print(name, len(rows))

WATCH_FUNDS = ['DCDS', 'VESAF']
WATCH_ETFS = {'E1VFVN30': 'Quỹ ETF DCVFMVN30', 'FUEVFVND': 'Quỹ ETF DCVFMVN Diamond'}
GOLD_BRAND = 'DOJI'

def summary(cs):
    """cs: list of (date, value) ascending -> dict of % changes."""
    last = cs[-1][1]
    ld = dt.date.fromisoformat(cs[-1][0])
    def since(days):
        target = (ld - dt.timedelta(days=days)).isoformat()
        older = [v for d_, v in cs if d_ <= target]
        if not older and cs and (dt.date.fromisoformat(cs[0][0]) - dt.date.fromisoformat(target)).days <= 3:
            older = [cs[0][1]]  # nguồn chỉ trả đúng 365 ngày: chấp nhận lệch tối đa 3 ngày
        return round((last / older[-1] - 1) * 100, 2) if older and older[-1] else None
    return {'chg_1d': round((last / cs[-2][1] - 1) * 100, 2) if len(cs) > 1 else None,
            'chg_1m': since(30), 'chg_3m': since(91), 'chg_6m': since(182), 'chg_12m': since(365)}

# 1. Quỹ mở (Fmarket): DCDS, VESAF
def funds():
    d = req('https://api.fmarket.vn/res/products/filter', {
        'types': ['NEW_FUND', 'TRADING_FUND'], 'issuerIds': [], 'sortOrder': 'DESC', 'sortField': 'navTo12Months',
        'page': 1, 'pageSize': 300, 'isIpo': False, 'fundAssetTypes': [], 'bondRemainPeriods': [], 'searchField': '',
        'isBuyByReward': False, 'thirdAppIds': []}, {'Content-Type': 'application/json'})
    rows, hist = [], []
    frm = (NOW - dt.timedelta(days=5 * 365 + 40)).strftime('%Y%m%d'); to = NOW.astimezone(VN).strftime('%Y%m%d')
    for x in d['data']['rows']:
        if x.get('shortName') not in WATCH_FUNDS: continue
        c = x.get('productNavChange') or {}
        h = req('https://api.fmarket.vn/res/product/get-nav-history',
                {'isAllData': 0, 'productId': x['id'], 'fromDate': frm, 'toDate': to}, {'Content-Type': 'application/json'})
        navs = sorted(h['data'], key=lambda r: r['navDate'])
        if not navs: raise RuntimeError(x['shortName'] + ': Fmarket trả lịch sử rỗng, giữ file cũ')
        # updateAt là lúc Fmarket cập nhật, không phải ngày của NAV: lấy giá và ngày từ phiên cuối trong lịch sử
        rows.append({'code': x['shortName'], 'name': x.get('name'),
                     'issuer': (x.get('owner') or {}).get('shortName') or (x.get('owner') or {}).get('name'),
                     'nav': navs[-1]['nav'], 'chg_1d': c.get('navToPrevious'), 'chg_1m': c.get('navTo1Months'),
                     'chg_3m': c.get('navTo3Months'), 'chg_6m': c.get('navTo6Months'), 'chg_12m': c.get('navTo12Months'),
                     'chg_36m': c.get('navTo36Months'), 'date': navs[-1]['navDate']})
        for p_ in navs:
            hist.append({'date': p_['navDate'], 'code': x['shortName'], 'nav': p_['nav']})
    missing = [c for c in WATCH_FUNDS if c not in [r['code'] for r in rows]]
    if missing: raise RuntimeError('Fmarket thiếu quỹ ' + ', '.join(missing) + ', giữ file cũ')
    rows.sort(key=lambda r: WATCH_FUNDS.index(r['code']))
    write('funds', rows, 'Fmarket (api.fmarket.vn), giá CCQ (NAV/đơn vị) theo VND, thay đổi theo %')
    write('fund_history', hist, 'Fmarket (api.fmarket.vn), NAV/đơn vị theo ngày, khoảng 13 tháng')

# 2. ETF E1VFVN30, FUEVFVND (Vietcap, dự phòng 24hmoney)
def etf_vietcap(symbol):
    vh = {'Referer': 'https://trading.vietcap.com.vn/', 'Origin': 'https://trading.vietcap.com.vn', 'Content-Type': 'application/json'}
    r = req('https://trading.vietcap.com.vn/api/chart/OHLCChart/gap-chart',
            {'timeFrame': 'ONE_DAY', 'symbols': [symbol], 'to': int(time.time()), 'countBack': 1400}, vh)
    s = r[0]
    dates = [dt.datetime.fromtimestamp(int(t), VN).strftime('%Y-%m-%d') for t in s['t']]
    return list(zip(dates, s['c'])), (s.get('v') or [None])[-1]

def etf_24hmoney(symbol):
    """Dự phòng khi Vietcap lỗi: trang mã chỉ có phiên gần nhất, nên ghép vào lịch sử đã lưu."""
    with open(os.path.join(OUT, 'etf_history.json'), encoding='utf8') as f: d = json.load(f)
    saved = [dict(zip(d['cols'], r)) for r in d['rows']]
    old = [(r['date'], r['close']) for r in saved if r.get('symbol') == symbol]
    if not old: raise RuntimeError('Chưa có lịch sử %s để ghép giá 24hmoney' % symbol)
    s = req('https://24hmoney.vn/stock/' + symbol, raw=True)
    s = re.sub(r'<(script|style)\b.*?</\1>', ' ', s, flags=re.S | re.I)
    s = re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', s)))
    m = re.search(symbol + r' \(HOSE\).{0,200}? ([\d.]+) [+-]?[\d.]+ ?\( ?[+-]?[\d.]+ ?% ?\).{0,100}?KL: ?([\d,]+) CP.{0,40}?Cập nhật lúc [\d:]+ (\d{1,2})/(\d{1,2})', s)
    if not m: raise RuntimeError('Không đọc được giá %s trên trang 24hmoney' % symbol)
    close = round(float(m.group(1)) * 1000)  # trang ghi nghìn đồng
    today = NOW.astimezone(VN).date()
    day = dt.date(today.year, int(m.group(4)), int(m.group(3)))
    if day > today: day = day.replace(year=today.year - 1)  # trang không ghi năm: đầu tháng 1 vẫn hiện phiên cuối tháng 12
    day = day.isoformat()
    if day < old[-1][0]: raise RuntimeError('24hmoney trả phiên cũ %s, giữ file cũ' % day)
    if not 0.7 < close / old[-1][1] < 1.3: raise RuntimeError('24hmoney trả giá bất thường %s, giữ file cũ' % close)
    return [r for r in old if r[0] != day] + [(day, close)], int(num(m.group(2)))

def etf():
    rows, hist, srcs = [], [], []
    for symbol, name in WATCH_ETFS.items():
        src = 'Vietcap (trading.vietcap.com.vn)'
        try: cs, vol = etf_vietcap(symbol)
        except Exception as e:
            print('vietcap fail %s, dùng 24hmoney cho phiên gần nhất:' % symbol, repr(e))
            cs, vol = etf_24hmoney(symbol)
            src = '24HMoney (24hmoney.vn), lịch sử từ Vietcap'
        srcs.append(symbol + ': ' + src)
        row = {'symbol': symbol, 'name': name, 'close': cs[-1][1], 'volume': vol, 'date': cs[-1][0]}
        row.update(summary(cs))
        rows.append(row)
        hist += [{'date': d_, 'symbol': symbol, 'close': c_} for d_, c_ in cs]
    src = '; '.join(srcs)
    write('etf', rows, src + '. Giá đóng cửa VND/CCQ; thay đổi % tính từ giá đóng cửa')
    write('etf_history', hist, src + '. Giá đóng cửa ngày, khoảng 5 năm')

# 3. BTC (CoinGecko)
def btc():
    p = req('https://api.coingecko.com/api/v3/simple/price?ids=bitcoin&vs_currencies=usd,vnd&include_24hr_change=true')['bitcoin']
    seen, src = {}, 'Coinbase Exchange (api.exchange.coinbase.com)'
    try:
        end = NOW
        start_limit = NOW - dt.timedelta(days=5 * 365 + 40)
        while end > start_limit:
            start = max(end - dt.timedelta(days=299), start_limit)
            rows_ = req('https://api.exchange.coinbase.com/products/BTC-USD/candles?granularity=86400&start=%s&end=%s'
                        % (start.strftime('%Y-%m-%dT%H:%M:%SZ'), end.strftime('%Y-%m-%dT%H:%M:%SZ')))
            for t_, lo, hi, op, cl, vol in rows_:
                seen[dt.datetime.fromtimestamp(t_, dt.timezone.utc).strftime('%Y-%m-%d')] = round(cl, 2)
            end = start - dt.timedelta(days=1)
            time.sleep(0.4)
    except Exception as e:
        print('coinbase fail, dùng CoinGecko cho 365 ngày gần nhất:', repr(e))
        seen, src = {}, 'CoinGecko (api.coingecko.com)'
        old = os.path.join(OUT, 'btc_history.json')
        if os.path.exists(old):  # giữ phần lịch sử cũ hơn 365 ngày
            with open(old, encoding='utf8') as f: seen = dict(json.load(f)['rows'])
            src = 'Coinbase Exchange + CoinGecko'
        time.sleep(2)
        h = req('https://api.coingecko.com/api/v3/coins/bitcoin/market_chart?vs_currency=usd&days=365&interval=daily')
        for ms, v in h['prices']:
            seen[dt.datetime.fromtimestamp(ms / 1000, dt.timezone.utc).strftime('%Y-%m-%d')] = round(v, 2)
    seen[NOW.strftime('%Y-%m-%d')] = p['usd']
    cs = sorted(seen.items())
    row = {'asset': 'Bitcoin', 'usd': p['usd'], 'vnd': p['vnd'], 'chg_24h': round(p['usd_24h_change'], 2)}
    s = summary(cs); s.pop('chg_1d')
    row.update(s)
    write('btc', [row], 'CoinGecko (api.coingecko.com), giá 1 BTC theo USD và VND; thay đổi % theo USD')
    write('btc_history', [{'date': k, 'usd': v} for k, v in cs], src + ', giá BTC/USD đóng cửa theo ngày (UTC), tối đa 5 năm')

def cells(row):
    return [re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', ' ', c))).strip() for c in re.findall(r'<t[hd][^>]*>.*?</t[hd]>', row, re.S)]

# 4. Vàng DOJI (24hmoney)
def gold():
    s = req('https://24hmoney.vn/gia-vang', raw=True)
    tb = re.findall(r'<table.*?</table>', s, re.S)[0]
    rows, brand = [], None
    def split(v):
        m = re.match(r'([\d,]+)\s*([▲▼])?\s*([\d,]+)?', v)
        if not m: return None, None
        ch = num(m.group(3)) if m.group(3) else 0
        return num(m.group(1)), (-ch if m.group(2) == '▼' else ch)
    for r in re.findall(r'<tr.*?</tr>', tb, re.S)[1:]:
        c = cells(r)
        if len(c) == 1: brand = c[0]; continue
        if len(c) < 3 or brand != GOLD_BRAND: continue
        buy, cb = split(c[1]); sell, cs_ = split(c[2])
        if sell is None: continue
        product = re.sub(r'\s+(vàng .*)$', '', c[0])
        rows.append({'product': product, 'buy': buy, 'sell': sell, 'chg_buy': cb, 'chg_sell': cs_, 'spread': (sell - buy) if buy else None})
    if not rows: raise RuntimeError('Không thấy dòng DOJI trên trang 24hmoney')
    upd = re.search(r'Cập nhật bởi 24HMoney\s*([\d:]+\s*-\s*[\d/]+)', s)
    write('gold', rows, '24HMoney (24hmoney.vn/gia-vang), giá vàng DOJI, VND/lượng' + (', trang cập nhật ' + upd.group(1) if upd else ''))
    path = os.path.join(HIST, 'gold_history.json')
    hist = json.load(open(path, encoding='utf8')) if os.path.exists(path) else []
    day = NOW.astimezone(VN).strftime('%Y-%m-%d')
    today = [r['product'] for r in rows]  # chỉ thay dòng hôm nay của sản phẩm vừa lấy được, không xóa lịch sử
    hist = [h for h in hist if h['date'] != day or h.get('product') not in today]
    hist += [{'date': day, 'product': r['product'], 'buy': r['buy'], 'sell': r['sell']} for r in rows]
    hist.sort(key=lambda h: (h['date'], h['product']))
    save(path, hist)
    write('gold_history', hist, '24HMoney, giá vàng DOJI ghi lại mỗi ngày kể từ 19/12/2026 (nguồn không có lịch sử)')

# 5. Lãi suất tiền gửi (24hmoney)
def deposit():
    s = req('https://24hmoney.vn/lai-suat-gui-ngan-hang', raw=True)
    tbs = re.findall(r'<table.*?</table>', s, re.S)
    terms = ['m1', 'm3', 'm6', 'm12', 'm18', 'm24', 'm36']
    rows = []
    for ch, tb in zip(['Tại quầy', 'Online'], tbs[:2]):
        for r in re.findall(r'<tr.*?</tr>', tb, re.S)[1:]:
            c = cells(r)
            if len(c) < 8: continue
            row = {'bank': c[0], 'channel': ch}
            for k, v in zip(terms, c[1:8]): row[k] = num(v)
            rows.append(row)
    if not rows: raise RuntimeError('Không đọc được bảng lãi suất 24hmoney')
    write('deposit', rows, '24HMoney (24hmoney.vn/lai-suat-gui-ngan-hang), %/năm, tiền gửi VND cá nhân')

if __name__ == '__main__':
    os.makedirs(OUT, exist_ok=True); os.makedirs(HIST, exist_ok=True)
    fails = []
    for f in (funds, etf, btc, gold, deposit):
        try: f()
        except Exception as e:
            fails.append(f.__name__); print('FAIL', f.__name__, repr(e))
    print('fails:', fails)
    if fails: sys.exit(1)  # để GitHub Actions báo lỗi
