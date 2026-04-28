#!/usr/bin/env python3
"""
ACE 台股大盤籌碼 — 每日自動抓取 TWSE 資料
由 GitHub Actions 每週一~五 4:35 PM 台灣時間自動執行
"""

import requests
import json
import os
import re
import time
from datetime import datetime, timezone, timedelta

# ── 時間設定 ─────────────────────────────────────
TW_TZ = timezone(timedelta(hours=8))
now = datetime.now(TW_TZ)
today = now.strftime('%Y%m%d')

print(f"台灣時間: {now.strftime('%Y-%m-%d %H:%M:%S')}")
print(f"抓取日期: {today}")

# 週末不執行（GitHub Actions cron 設定為週一~五，但以防萬一）
if now.weekday() >= 5:
    print("今日為週末，不抓取資料。")
    exit(0)

# ── 載入現有資料 ─────────────────────────────────
DATA_FILE = 'data.json'
if os.path.exists(DATA_FILE):
    with open(DATA_FILE, 'r', encoding='utf-8') as f:
        data = json.load(f)
    print(f"現有資料: {len(data)} 筆")
else:
    data = {}
    print("新建 data.json")

# ── 工具函數 ─────────────────────────────────────
def pn(s):
    try:
        return int(str(s).replace(',', '').strip())
    except:
        return 0

def pf(s):
    try:
        return float(str(s).replace(',', '').strip())
    except:
        return 0.0

def pf2(n):
    return round(float(n) * 100) / 100

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36',
    'Accept': 'application/json, text/plain, */*',
    'Accept-Language': 'zh-TW,zh;q=0.9,en-US;q=0.8,en;q=0.7',
    'Referer': 'https://www.twse.com.tw/zh/index.html',
}

def twse_get(path, retries=3):
    url = 'https://www.twse.com.tw' + path
    for i in range(retries):
        try:
            r = requests.get(url, headers=HEADERS, timeout=30)
            text = r.text.strip()
            if r.status_code == 200 and text.startswith('{'):
                return r.json()
            print(f"  非JSON回應 (HTTP {r.status_code}): {text[:80]}")
        except Exception as e:
            print(f"  請求失敗 (嘗試 {i+1}/{retries}): {e}")
        if i < retries - 1:
            time.sleep(3)
    return None

# ── 1. 抓 OHLC (MI_5MINS_INDEX) ─────────────────
print("\n[1/6] 抓取 OHLC（開高低收）...")
ohlc = {}
j = twse_get(f'/rwd/zh/afterTrading/MI_5MINS_INDEX?date={today}&response=json')
if j and j.get('stat') == 'OK' and j.get('data'):
    vals = [pf(r[1]) for r in j['data'] if r[0] > '09:00:00' and pf(r[1]) > 0]
    if vals:
        ohlc = {
            'open':  pf2(vals[0]),
            'high':  pf2(max(vals)),
            'low':   pf2(min(vals)),
            'close': pf2(vals[-1]),
        }
        print(f"  開:{ohlc['open']}  高:{ohlc['high']}  低:{ohlc['low']}  收:{ohlc['close']}")
    else:
        print("  今日無交易資料（可能為假日），結束。")
        exit(0)
else:
    print("  OHLC 抓取失敗，結束。")
    exit(1)

time.sleep(2)

# ── 2. 抓 漲跌點數 (MI_INDEX IND) ───────────────
print("[2/6] 抓取漲跌點數...")
change_data = {}
j = twse_get(f'/rwd/zh/afterTrading/MI_INDEX?date={today}&type=IND&response=json')
if j:
    for t in j.get('tables', []):
        for row in t.get('data', []):
            if '加權股價指數' in str(row[0] or ''):
                sign = -1 if 'green' in str(row[2] or '') else 1
                change_data['change']    = pf2(sign * pf(row[3]))
                change_data['changePct'] = pf2(sign * pf(row[4]))
                print(f"  漲跌:{change_data['change']:+}  ({change_data['changePct']:+}%)")
                break
        if change_data:
            break

time.sleep(2)

# ── 3. 抓 成交量 + 委買委賣 (MI_5MINS) ──────────
print("[3/6] 抓取成交量 / 委買委賣...")
vol_bid = {}
j = twse_get(f'/rwd/zh/afterTrading/MI_5MINS?date={today}&response=json')
if j and j.get('data'):
    rows = j['data']
    lr = next((r for r in rows if r[0] == '13:30:00'), rows[-1])
    vol      = pf2(pf(lr[7]) / 100)         # 百萬→億
    bid_buy  = pf2(pn(lr[2]) / 10000)       # 張→萬張
    bid_sell = pf2(pn(lr[4]) / 10000)
    vol_bid  = {
        'volume':  vol,
        'bidBuy':  bid_buy,
        'bidSell': bid_sell,
        'bidDiff': pf2(bid_buy - bid_sell),
    }
    print(f"  成交量:{vol}億  委買:{bid_buy}萬張  委賣:{bid_sell}萬張")

time.sleep(2)

# ── 4. 抓 漲跌家數 (MI_INDEX MS) ────────────────
print("[4/6] 抓取漲跌家數...")
breadth = {}
j = twse_get(f'/rwd/zh/afterTrading/MI_INDEX?date={today}&type=MS&response=json')
if j:
    t = next((t for t in j.get('tables', []) if '漲跌' in str(t.get('title', ''))), None)
    if t and t.get('data'):
        def parse_cell(s):
            m = re.match(r'(\d[\d,]*)\((\d+)\)', str(s).replace(',', ''))
            return (int(m.group(1)), int(m.group(2))) if m else (pn(s), 0)

        rows = t['data']
        up_row = next((r for r in rows if '上漲' in str(r[0] or '')), None)
        dn_row = next((r for r in rows if '下跌' in str(r[0] or '')), None)
        fl_row = next((r for r in rows if '持平' in str(r[0] or '')), None)

        if up_row:
            up, lu = parse_cell(up_row[2])
            dn, ld = parse_cell(dn_row[2]) if dn_row else (0, 0)
            fl     = pn(fl_row[2]) if fl_row else 0
            breadth = {
                'upStocks':   up,  'limitUp':   lu,
                'downStocks': dn,  'limitDown': ld,
                'flatStocks': fl,
            }
            print(f"  上漲:{up}（漲停:{lu}）  下跌:{dn}（跌停:{ld}）  平盤:{fl}")

time.sleep(2)

# ── 5. 抓 融資融券 (MI_MARGN) ───────────────────
print("[5/6] 抓取融資融券...")
margin = {}
j = twse_get(f'/rwd/zh/marginTrading/MI_MARGN?date={today}&selectType=ALL&response=json')
if j:
    tables = j.get('tables') or []
    t0 = tables[0] if tables else None
    if t0 and t0.get('data') and len(t0['data']) >= 2:
        mRow = t0['data'][0]   # 融資
        sRow = t0['data'][1]   # 融券
        m_prev, m_curr = pn(mRow[4]), pn(mRow[5])
        s_prev, s_curr = pn(sRow[4]), pn(sRow[5])
        margin = {
            'marginChg':  m_curr - m_prev,
            'marginCurr': m_curr,
            'shortChg':   s_curr - s_prev,
            'shortCurr':  s_curr,
            'total':      m_curr + s_curr,
        }
        print(f"  融資:{m_curr:,}（增減:{m_curr-m_prev:+,}）  融券:{s_curr:,}")

time.sleep(2)

# ── 6. 抓 紅K黑K + 成交比重 (STOCK_DAY_ALL) ─────
print("[6/6] 抓取紅K/黑K + 成交比重...")
kbar = {}
j = twse_get(f'/exchangeReport/STOCK_DAY_ALL?response=json&date={today}')
if j and j.get('data'):
    red_k = black_k = 0
    elec_amt = fin_amt = total_amt = 0
    for r in j['data']:
        code = str(r[0]).strip()
        try:
            op  = pf(r[5])
            cl  = pf(r[8])
            amt = pn(r[4])
        except:
            continue
        if op > 0 and cl > op:  red_k += 1
        elif op > 0 and cl < op: black_k += 1
        try:
            n = int(code)
        except:
            continue
        total_amt += amt
        if (2300 <= n <= 2499) or (3000 <= n <= 4999) or (6000 <= n <= 6999):
            elec_amt += amt
        elif (2800 <= n <= 2899) or (5000 <= n <= 5999):
            fin_amt += amt

    elec_pct = pf2(elec_amt / total_amt * 100) if total_amt else ''
    fin_pct  = pf2(fin_amt  / total_amt * 100) if total_amt else ''
    trad_pct = pf2(100 - float(elec_pct or 0) - float(fin_pct or 0)) if elec_pct and fin_pct else ''
    kbar = {
        'redK': red_k, 'blackK': black_k,
        'elecPct': elec_pct, 'finPct': fin_pct, 'tradPct': trad_pct,
    }
    print(f"  紅K:{red_k}  黑K:{black_k}  電子:{elec_pct}%  金融:{fin_pct}%")

# ── 計算衍生值 ───────────────────────────────────
print("\n計算衍生值...")
high = ohlc.get('high', 0)
low  = ohlc.get('low',  0)
prev_dates = sorted(k for k in data.keys() if k < today)
prev_close = data[prev_dates[-1]]['close'] if prev_dates else 0

mid_point   = pf2((high + low) / 2)               if high and low else ''
upper_point = pf2(low  + (high - low) * 1.382)    if high and low else ''
lower_point = pf2(high - (high - low) * 1.382)    if high and low else ''
amplitude   = pf2((high - low) / prev_close * 100) if high and low and prev_close else ''

print(f"  中關:{mid_point}  上關:{upper_point}  下關:{lower_point}  振幅:{amplitude}%")

# ── 合併並儲存 ───────────────────────────────────
print("\n合併並儲存...")
new_rec = {
    'date': today,
    **ohlc,
    'midPoint':   mid_point,
    'amplitude':  amplitude,
    'upperPoint': upper_point,
    'lowerPoint': lower_point,
    **change_data,
    **vol_bid,
    **margin,
    **breadth,
    **kbar,
    'dayTrading': '',
    'nextDayNet': '',
    'avgDiff':    '',
}

# 智慧合併：新值覆蓋空值；現有非空值不被空值覆蓋
existing = data.get(today, {})
merged = {**existing, 'date': today}
for k, v in new_rec.items():
    is_empty = (v == '' or v is None)
    if not is_empty:
        merged[k] = v
    elif k not in existing or existing.get(k) in ('', None):
        merged[k] = v

data[today] = merged

with open(DATA_FILE, 'w', encoding='utf-8') as f:
    json.dump(data, f, ensure_ascii=False, indent=2)

print(f"\n✅ 完成！{today} 資料已更新。總筆數：{len(data)} 筆")
