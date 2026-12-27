"""Offline control experiment. No browser. The read model is unrelated to the rule file."""

from struct import pack
from zlib import compress, crc32

from .ledger import matches


def placeholder(n):
    # Distinct one-pixel PNG test vectors. Never used in browser mode.
    def chunk(tag, data):
        return pack('>I', len(data)) + tag + data + pack('>I', crc32(tag + data))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', pack('>IIBBBBB', 1, 1, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', compress(bytes((0, 0, 0, n)))) + chunk(b'IEND', b''))


def simulate(recorder, plan, visits):
    for n, step in enumerate(visits, 1):
        path = step['path']
        target = plan['origin'] + path
        visit = (step['tab'], str(n))
        recorder.record('nav', *visit, target=target)
        visible = [p['anchor'] for p in plan['pages'] if matches(p['route'], path)]
        recorder.record('view', *visit, url=target, load='ready' if visible else 'not_found',
                        visible=visible, blockers=[], png=placeholder(n))
        if not visible:
            continue
        for key in step['actions']:
            if key == 'lookup':
                obj = path.split('/')[-1] if path.startswith('/#/order/') else 'P7'
                endpoint, field = '/lookup/', 'status'
                value = {'P7': 'OPEN', 'P8': 'CLOSED'}.get(obj, 'UNKNOWN')
            else:
                obj = path.split('/')[-1]
                endpoint, field = '/inspect/', key
                catalogue = {'B4': {'availability': 'READY', 'location': 'A-12',
                                    'condition': 'GOOD', 'deposit': '35'},
                             'B5': {'availability': 'ON_LOAN', 'location': 'B-01'}}
                value = catalogue.get(obj, {}).get(field, 'UNKNOWN')
            action = recorder.record('action', *visit, event='click', selector=key)
            q = recorder.record('request', *visit, method='GET', url=plan['origin']+endpoint+obj,
                                action_seq=action, action_key=key, object_ref=obj, link='observed')
            recorder.record('response', *visit, request_seq=q, status=200)
            fields = dict(request_seq=q, object_ref=obj, field=field, via='ui', value=value)
            recorder.record('observe', *visit, **fields, fresh=True,
                            projection=dict(fields, run_id=plan['run_id']))
