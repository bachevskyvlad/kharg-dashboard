"""tg_kharg.py — one Telegram line when Kharg gets a new tank reading.

Reads site/data/data_daily.json (Kharg stock, million barrels) after the monitor export.
Sends only if the last date is newer than --prev (the last date before this run).
Same figures as the Kharg card on the dashboard Overview: last pass, 4 weeks, pace.

usage: python scripts/tg_kharg.py --prev 2026-11-29 [--send]
"""
import argparse
import datetime as dt
import json
import os
import sys
import urllib.parse
import urllib.request

MON = ['', 'янв', 'фев', 'мар', 'апр', 'мая', 'июн', 'июл', 'авг', 'сен', 'окт', 'ноя', 'дек']


def fd(s):
    d = dt.date.fromisoformat(s)
    return f'{d.day} {MON[d.month]}'


def sgn(x, nd):
    s = f'{abs(x):.{nd}f}'.replace('.', ',')
    return ('+' if x > 0 else '−' if x < 0 else '±') + s


def build(dates, vals):
    last_d, last_v = dates[-1], vals[-1]
    prev_d, prev_v = dates[-2], vals[-2]
    start = (dt.date.fromisoformat(last_d) - dt.timedelta(days=28)).isoformat()
    i = next(k for k, d in enumerate(dates) if d >= start)
    days = (dt.date.fromisoformat(last_d) - dt.date.fromisoformat(dates[i])).days
    ch4 = last_v - vals[i]
    pace = ch4 / days * 1000 if days else 0
    stock = f'{last_v:.1f}'.replace('.', ',')
    dp = last_v - prev_v
    pass_ch = 'почти без изменений' if abs(dp) < 0.05 else f'{sgn(dp, 1)} млн'
    return (f'Харг · снимок {fd(last_d)}: в резервуарах {stock} млн барр.'
            + f'\nС прошлого снимка ({fd(prev_d)}) {pass_ch}, за 4 недели {sgn(ch4, 1)} млн, '
              f'темп {sgn(pace, 0)} тыс. барр./сут.'
            + '\nhttps://app.oilradar.io/dashboard')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--prev', required=True, help='last Kharg date before this run (YYYY-MM-DD)')
    ap.add_argument('--send', action='store_true')
    a = ap.parse_args()

    d = json.load(open('site/data/data_daily.json'))
    dates, vals = d['dates'], d['values']
    if len(dates) < 2 or dates[-1] <= a.prev:
        print(f'no new Kharg reading (last {dates[-1] if dates else None}, prev {a.prev})')
        return
    text = build(dates, vals)
    print(text)
    if not a.send:
        return
    bot, chat = os.environ.get('TG_BOT', ''), os.environ.get('TG_CHAT', '')
    if not bot or not chat:
        sys.exit('TG_BOT / TG_CHAT not set')
    body = urllib.parse.urlencode({'chat_id': chat, 'text': text, 'disable_web_page_preview': 'true'}).encode()
    urllib.request.urlopen(urllib.request.Request(f'https://api.telegram.org/bot{bot}/sendMessage', data=body), timeout=15)
    print('sent')


if __name__ == '__main__':
    main()
