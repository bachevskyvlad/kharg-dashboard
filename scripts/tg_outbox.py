"""Send the Telegram messages that anchorage, berths and STS queued in TG_OUTBOX during one pipeline run, in the order they were
written (anchorage -> berths -> STS), so the three skills report at the same moment. Empty or missing outbox -> nothing to send.

usage: TG_OUTBOX=DIR TG_BOT=.. TG_CHAT=.. python scripts/tg_outbox.py"""
import os, sys, json
box = os.environ.pop('TG_OUTBOX', '').strip()
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'sts'))
import common as C

if not box or not os.path.isdir(box):
    print('telegram: очередь пуста'); sys.exit(0)
for f in sorted(x for x in os.listdir(box) if x.endswith('.json')):
    m = json.load(open(os.path.join(box, f)))
    print(f, C.tg_send(m['text'], os.path.join(box, m['photo']) if m.get('photo') else None))
