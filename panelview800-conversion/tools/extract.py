import sys, json; sys.path.insert(0, '.')
import dopparse as P
TYPES = {('1','3'):'Momentary Button',('1','4'):'Maintained Button',('1','5'):'Multistate Button',
 ('1','8'):'Increment Button',('1','9'):'Decrement Button',('1','10'):'Goto Screen Button',
 ('2','1'):'Indicator Lamp',('5','1'):'Numeric Display',('5','2'):'String Display',
 ('6','1'):'Numeric Entry',('6','2'):'String Entry',('10','2'):'Rectangle',('10','6'):'Static Text',
 ('11','1'):'Alarm History List',('11','2'):'Active Alarm List',
 ('12','2'):'Password Table Button',('12','3'):'Enter Password Button'}
def build(path):
    h, b = P.load(path)
    tagblk = b[b.find(b'[Tag]'):]
    b = b[:b.find(b'[Tag]')]
    secs, _ = P.parse(b)
    out = {'app': {}, 'screens': [], 'alarms': [], 'tags': []}
    scr = None; el = None
    for s in secs:
        kv = s['_kv']; d = dict(kv)
        t = s['_type']
        if t == 'Application': out['app'] = d
        elif t == 'Alarm':
            out['alarm_cfg'] = {k: d[k] for k in ('ReadAlarmVar','SampleCycle','RecordNumber','AlarmCount')}
            for i in range(1, int(d['AlarmCount']) + 1):
                k = '%03d' % i
                if d.get('AlarmEnable' + k) == '1':
                    out['alarms'].append({'n': i, 'msg': d.get('wMessageLen%s-000' % k, ''), 'on': d.get('AlarmOn' + k)})
        elif t == 'Screen':
            scr = {'id': int(d['ID']), 'name': d['wTextLen'], 'bg': int(d['BgColor']), 'base': d.get('BaseScreenID'),
                   'sub': d.get('IsSubScreen'), 'macros': {k: v for k, v in kv if isinstance(v, list) and v},
                   'elements': []}
            out['screens'].append(scr); el = None
        elif t == 'AuxKeyElement' and scr is not None:
            scr['fkeys'] = []; cur = None
            for k, v in kv:
                if k == 'Type': cur = {}; scr['fkeys'].append(cur)
                if cur is not None and not isinstance(v, list): cur[k] = v
        elif t == 'Element':
            el = dict(d); el['kind'] = TYPES.get((d['Type'], d['SubType']), 'Type %s/%s' % (d['Type'], d['SubType']))
            el['macros'] = {k: v for k, v in kv if isinstance(v, list) and v}
            for k in list(el):
                if isinstance(el[k], list): del el[k]
            el['states'] = []
            scr['elements'].append(el)
        elif t == 'State' and el is not None:
            el['states'].append({'v': d.get('Value'), 'text': d.get('wTextLen0', ''), 'bg': d.get('BgColor'),
                                 'fg': d.get('FgColor'), 'font': d.get('FontColor'), 'size': d.get('FontSize0'),
                                 'blink': d.get('Twinkles'), 'picture': d.get('Picture Name'), 'align': d.get('FontAlign')})
    import re
    for r in tagblk.split(b'\r\n'):
        if len(r) >= 300:
            name = r[:257].split(b'\0')[0].decode('latin-1').strip()
            addr = r[257:].split(b'\0')[0].decode('latin-1').strip()
            out['tags'].append({'name': name, 'addr': addr})
    return out
if __name__ == '__main__':
    o = build(sys.argv[1]); json.dump(o, open(sys.argv[2], 'w'), indent=1)
    for s in []:
        print('\n=== SCREEN', s['id'], s['name'], 'bg', s['bg'], 'base', s['base'], 'macros:', list(s['macros']))
        for e in s['elements']:
            st = ' / '.join(repr(x['text']) for x in e['states'])
            extra = ' '.join('%s=%s' % (k, e[k]) for k in ('ReadVar','WriteVar','GoToScreenName','MinValue','MaxValue','IntNum','DotNum','VisibleVar','InterLockVar','Level','StepValue','LimitValue','GainValue','OffsetValue','StringLen') if k in e and e[k] not in ('None','0',None) )
            print(' %-24s @%s,%s %sx%s | %s | %s %s' % (e['kind'], e['X'], e['Y'], e['Width'], e['Height'], extra, st[:90], ('MACROS:' + ','.join(e['macros'])) if e['macros'] else ''))
