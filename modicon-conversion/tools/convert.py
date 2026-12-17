"""Convert OCR'd ProWORX 984 ladder pages into a Studio 5000 project (.L5X).

Usage: python3 convert.py <ocr dir> <output dir>

Writes:
  PET11210.L5X                  full controller project (placeholder controller, change it after import)
  PET11210_Review_List.csv      blocks that need engineering review (not emulated / uncertain semantics)
  PET11210_Address_Descriptors_From_Printout.csv   descriptor text harvested from the printout
  conversion_report.txt         statistics
"""
import collections, csv, glob, os, re, sys, datetime
from xml.sax.saxutils import escape, quoteattr

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ladder as L
import aoi as AOI

NAME = 'PET11210'
ocr_dir, out_dir = sys.argv[1], sys.argv[2]
# optional: controller catalog number and firmware major revision, e.g. 1756-L84E 33
CPU = sys.argv[3] if len(sys.argv) > 3 else '1756-L83E'
REV = int(sys.argv[4]) if len(sys.argv) > 4 else 32
os.makedirs(out_dir, exist_ok=True)

# ---------------------------------------------------------------- load networks
nets = []
short = {}            # 'N0004' / '010469' -> short comment text (from the 'Short Comments' pages)
bodies = {}
dupes = 0
for f in sorted(glob.glob(os.path.join(ocr_dir, 'page_*.txt'))):
    page = int(re.search(r'(\d+)\.txt$', f).group(1))
    lines = open(f, encoding='utf-8').read().split('\n')
    if any('Reference Short Comment' in l for l in lines[:6]):
        for half in (slice(0, 60), slice(60, None)):
            cur = None
            for l in lines[5:]:
                l = l[half]
                m = re.match(r'^ (N\d{4}|[0134]\d{5})\s+(.*)$', l)
                if m:
                    cur = m.group(1)
                    short[cur] = [m.group(2).strip()]
                elif cur and l.strip():
                    short[cur].append(l.strip())
                elif cur:
                    cur = None
        continue
    n = L.parse_page(lines, page)
    if n:
        body = '\n'.join(lines[2:])
        if bodies.get((n.segment, n.number)) == body:
            dupes += 1                  # the printout repeats the last network after each comment section
            continue
        bodies[(n.segment, n.number)] = body
        nets.append(n)
short = {k: ' '.join(v) for k, v in short.items()}

KIND = {'0': 1, '1': 2, '3': 3, '4': 4}
MEMNAME = {1: 'Coil', 2: 'DI', 3: 'IR', 4: 'HR'}


def node(v):
    """node text -> (kind, index) ; '#00500' -> (0, 500) ; '407266' -> (4, 7266)"""
    v = (v or '').strip()
    m = re.fullmatch(r'#(\d{1,5})', v)
    if m:
        return 0, int(m.group(1))
    m = re.fullmatch(r'([0134])(\d{5})', v)
    if m:
        return KIND[m.group(1)], int(m.group(2))
    return None


def mem(addr):
    k, i = node(addr)
    return 'Mem.%s[%d]' % (MEMNAME[k], i)


# ---------------------------------------------------------------- descriptors from the printout
desc = collections.defaultdict(collections.Counter)
maxidx = collections.Counter()
for n in nets:
    for e in set(map(id, n.cells.values())):
        pass
    seen = set()
    for e in n.cells.values():
        if id(e) in seen:
            continue
        seen.add(id(e))
        if e.kind in ('contact', 'coil') and e.addr:
            t = ' '.join(x for x in e.desc if x)
            if t:
                desc[e.addr][t] += 1
        elif e.kind == 'block':
            for v, d in zip(e.nodes, e.descs):
                t = ' '.join(x for x in d if x)
                if t and node(v) and node(v)[0]:
                    desc[v][t] += 1
    # highest address used, to size the memory arrays
    for e in n.cells.values():
        vals = [e.addr] if e.kind in ('contact', 'coil') else (e.nodes if e.kind == 'block' else [])
        for v in vals:
            nd = node(v)
            if nd and nd[0]:
                maxidx[nd[0]] = max(maxidx[nd[0]], nd[1])


def rup(x, m=32):
    return (x + m) // m * m


# memory sizes: the 984 configuration (30000 / 960 / 600 / 32000) or more if used, plus room for tables
SIZE = {1: rup(max(30000, maxidx[1] + 512)), 2: rup(max(960, maxidx[2] + 64)),
        3: max(600, maxidx[3] + 64) + 1, 4: max(32000, maxidx[4] + 256) + 1}
AOI.SIZES.update(NC=SIZE[1], ND=SIZE[2], NI=SIZE[3], NH=SIZE[4])

# ---------------------------------------------------------------- expressions
TRUE, FALSE = ('T',), ('F',)


def AND(*xs):
    out = []
    for x in xs:
        if x == FALSE:
            return FALSE
        if x == TRUE:
            continue
        out.extend(x[1] if x[0] == 'and' else [x])
    return TRUE if not out else out[0] if len(out) == 1 else ('and', out)


def OR(*xs):
    out = []
    for x in xs:
        if x == TRUE:
            return TRUE
        if x == FALSE:
            continue
        for y in (x[1] if x[0] == 'or' else [x]):
            if y not in out:
                out.append(y)
    return FALSE if not out else out[0] if len(out) == 1 else ('or', out)


def size(x):
    return 1 if x[0] in ('lit', 'T', 'F') else sum(size(y) for y in x[1])


def rll(x):
    if x == TRUE:
        return ''
    if x == FALSE:
        return 'AFI()'
    if x[0] == 'lit':
        return x[1]
    if x[0] == 'and':
        return ''.join(rll(y) for y in x[1])
    return '[' + ','.join(rll(y) for y in x[1]) + ']'


def lit(s):
    return ('lit', s)


review = []
stats = collections.Counter()
edge_count = [0]
pwr_count = [0]
instances = []          # (tag name, aoi name, description)


def tagsafe(s):
    return re.sub(r'[^A-Za-z0-9_]', '_', s)


def convert(net):
    """return list of (comment, text) rungs for one network"""
    rungs = []
    rows = sorted({r for (r, c) in net.cells} | set(range(1, 8)))
    parent = {}

    def find(a):
        while parent.get(a, a) != a:
            a = parent[a]
        return a
    for (r, j) in net.vlinks:
        a, b = find((r, j)), find((r + 1, j))
        if a != b:
            parent[a] = b
    members = collections.defaultdict(list)
    for r in range(1, 8):
        for j in range(0, 12):
            members[find((r, j))].append((r, j))
    memo = {}
    blocks = {}
    for b in net.blocks:
        if id(b) not in blocks:
            blocks[id(b)] = b
    inst_of = {}
    for b in blocks.values():
        inst_of[id(b)] = '%s_P%04d_C%02dR%d' % (tagsafe(AOI.aoi_name(b.name))[4:], net.page, b.col, b.rows[0])
    edge_pre = []

    def contact_lit(e):
        if e.type == 'NO':
            return lit('XIC(%s)' % mem(e.addr))
        if e.type == 'NC':
            return lit('XIO(%s)' % mem(e.addr))
        k = edge_count[0]
        edge_count[0] += 1
        ins = 'XIC' if e.type == 'POS' else 'XIO'
        edge_pre.append(('Transitional contact %s %s (one-scan pulse)' % ('-]P[-' if e.type == 'POS' else '-]N[-', e.addr),
                         '%s(%s)ONS(EdgeMem[%d])OTE(Edge[%d]);' % (ins, mem(e.addr), k, k)))
        return lit('XIC(Edge[%d])' % k)

    def power(r, j):
        """boolean expression for the node at the right side of column j, row r"""
        if j == 0:
            return TRUE
        key = find((r, j))
        if key in memo:
            return memo[key]
        memo[key] = FALSE            # guard against cycles
        terms = []
        for (rr, jj) in members[key]:
            e = net.cells.get((rr, jj))
            if e is None:
                continue
            if e.kind == 'contact':
                terms.append(AND(power(rr, jj - 1), contact_lit(e)))
            elif e.kind == 'short':
                terms.append(power(rr, jj - 1))
            elif e.kind == 'block':
                k = e.rows.index(rr)
                if e.outputs[k] and k < 3:
                    terms.append(lit('XIC(%s.Q%d)' % (inst_of[id(e)], k + 1)))
        x = OR(*terms)
        if size(x) > 24:
            k = pwr_count[0]
            pwr_count[0] += 1
            pending.append(('Power node, row %d column %d' % (r, j), '%sOTE(Pwr[%d]);' % (rll(x), k)))
            x = lit('XIC(Pwr[%d])' % k)
            stats['intermediate power bits'] += 1
        memo[key] = x
        return x

    pending = []
    body = []
    for j in range(1, 12):
        for r in range(1, 8):
            e = net.cells.get((r, j))
            if e is None:
                continue
            if e.kind == 'block' and e.rows[0] == r:
                inst = inst_of[id(e)]
                ins = [power(x, j - 1) for x in e.rows]
                # unconnected inputs (always FALSE) are left at their default of 0
                legs = ['%sOTE(%s.In%d)' % (rll(p), inst, k + 1) for k, p in enumerate(ins[:3]) if p != FALSE]
                body.extend(pending)
                pending.clear()
                if legs:
                    body.append(('', legs[0] + ';' if len(legs) == 1 else '[' + ','.join(legs) + '];'))
                nodes = [node(v) for v in e.nodes]
                if None in nodes:
                    review.append((net.page, net.segment, net.number, e.name, inst, 'unreadable node value %r' % e.nodes))
                    nodes = [x or (0, 0) for x in nodes]
                while len(nodes) < 3:
                    nodes.append((0, 0))
                args = ','.join('%d,%d' % kv for kv in nodes[:3])
                aname = AOI.aoi_name(e.name)
                if aname not in AOIS:
                    review.append((net.page, net.segment, net.number, e.name, inst, 'unknown block type'))
                    body.append(('984 block %s not converted: %s' % (e.name, ' / '.join(e.nodes)), 'AFI()NOP();'))
                    continue
                instances.append((inst, aname, '984 %s %s (seg %d net %d, printout page %d)' %
                                  (e.name, ' / '.join(e.nodes), net.segment, net.number, net.page)))
                body.append(('984 %s   top %s   %s   bottom %s' % (e.name, e.nodes[0],
                             ('middle %s' % e.nodes[1]) if len(e.nodes) > 2 else '', e.nodes[-1]),
                             '%s(%s,Mem,%s);' % (aname, inst, args)))
                stats['block ' + e.name] += 1
                if AOIS[aname][3]:
                    review.append((net.page, net.segment, net.number, e.name, inst, AOIS[aname][3]))
            elif e.kind == 'coil':
                p = power(r, j - 1)
                body.extend(pending)
                pending.clear()
                out = 'OTE(%s)' % mem(e.addr) if e.addr else 'NOP()'
                if not e.addr:
                    review.append((net.page, net.segment, net.number, 'coil', '', 'coil address unreadable'))
                if e.type not in (' ',):
                    review.append((net.page, net.segment, net.number, 'coil (%s)' % e.type, e.addr, 'special coil type'))
                body.append(('', rll(p) + out + ';'))
                stats['coils'] += 1
    rungs = edge_pre + body
    for c, t in rungs:
        stats['rungs'] += 1
        for m in re.finditer(r'\b(XIC|XIO)\(', t):
            stats['contacts (incl. internal)'] += 1
    return rungs


AOIS = {AOI.aoi_name(k): v for k, v in AOI.logic().items()}
by_seg = collections.defaultdict(list)
seen_nets = set()
for n in nets:
    key = (n.segment, n.number)
    if key in seen_nets:
        review.append((n.page, n.segment, n.number, 'network', '', 'network number printed twice - check'))
    seen_nets.add(key)
    by_seg[n.segment].append((n, convert(n)))
    stats['networks'] += 1

# ---------------------------------------------------------------- L5X writer
now = datetime.datetime(2026, 12, 16, 12, 0, 0)
X = []
w = X.append


def cdata(s):
    return '<![CDATA[%s]]>' % s.replace(']]>', ']]]]><![CDATA[>')


def best_desc(addr):
    c = desc.get(addr)
    return c.most_common(1)[0][0] if c else None


w('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>')
w('<RSLogix5000Content SchemaRevision="1.0" SoftwareRevision="%d.00" TargetName="%s" TargetType="Controller" '
  'ContainsContext="false" ExportDate="%s" ExportOptions="NoRawData L5KData DecoratedData ForceProtectedEncoding AllProjDocTrans">'
  % (REV, NAME, now.strftime('%a %b %d %H:%M:%S %Y')))
w('<Controller Use="Target" Name="%s" ProcessorType="%s" MajorRev="%d" MinorRev="11" '
  'ProjectCreationDate="%s" LastModifiedDate="%s" SFCExecutionControl="CurrentActive" SFCRestartPosition="MostRecent" '
  'SFCLastScan="DontScan" ProjectSN="16#0000_0000" MatchProjectToController="false" CanUseRPIFromProducer="false" '
  'InhibitAutomaticFirmwareUpdate="0" PassThroughConfiguration="EnabledWithAppend" '
  'DownloadProjectDocumentationAndExtendedProperties="true" DownloadProjectCustomProperties="true" ReportMinorOverflow="false">'
  % (NAME, CPU, REV, now.strftime('%a %b %d %H:%M:%S %Y'), now.strftime('%a %b %d %H:%M:%S %Y')))
w('<Description>%s</Description>' % cdata('Converted from Modicon 984 program %s (ProWORX printout)' % NAME))
w('<RedundancyInfo Enabled="false" KeepTestEditsOnSwitchOver="false" IOMemoryPadPercentage="90" DataTablePadPercentage="50"/>')
w('<Security Code="0" ChangesToDetect="16#ffff_ffff_ffff_ffff"/>')
w('<SafetyInfo/>')
# data type
w('<DataTypes>')
w('<DataType Name="Modicon_Memory" Family="NoFamily" Class="User">')
w('<Description>%s</Description>' % cdata('984 memory by address number: Coil=0x DI=1x IR=3x HR=4x'))
w('<Members>')
for k, dt in ((1, 'BOOL'), (2, 'BOOL'), (3, 'DINT'), (4, 'DINT')):
    w('<Member Name="%s" DataType="%s" Dimension="%d" Radix="%s" Hidden="false" ExternalAccess="Read/Write"/>'
      % (MEMNAME[k], dt, SIZE[k], 'Decimal'))
w('</Members>')
w('</DataType>')
w('</DataTypes>')
w('<Modules>')
w('<Module Name="Local" CatalogNumber="%s" Vendor="1" ProductType="14" ProductCode="166" Major="%d" Minor="11" '
  'ParentModule="Local" ParentModPortId="1" Inhibited="false" MajorFault="true">' % (CPU, REV))
w('<EKey State="ExactMatch"/>')
w('<Ports><Port Id="1" Address="0" Type="ICP" Upstream="false"><Bus Size="10"/></Port>'
  '<Port Id="2" Type="Ethernet" Upstream="false"><Bus/></Port></Ports>')
w('</Module>')
w('</Modules>')
# AOIs
w('<AddOnInstructionDefinitions>')
used_aoi = sorted({a for _, a, _ in instances})
STD = [('EnableIn', 'BOOL', 'Input', 'false', 'false', 'Enable Input - System Defined Parameter'),
       ('EnableOut', 'BOOL', 'Output', 'false', 'false', 'Enable Output - System Defined Parameter')]
for a in used_aoi:
    d, code, extra, flag = AOIS[a]
    w('<AddOnInstructionDefinition Name="%s" Revision="1.0" ExecutePrescan="false" ExecutePostscan="false" '
      'ExecuteEnableInFalse="false" CreatedDate="2026-12-16T12:00:00.000Z" CreatedBy="Modicon conversion" '
      'EditedDate="2026-12-16T12:00:00.000Z" EditedBy="Modicon conversion" SoftwareRevision="v%d.00">' % (a, REV))
    w('<Description>%s</Description>' % cdata(d.split(':')[0][:100]))
    w('<Parameters>')
    code = ''.join('// %s\n' % d[k:k + 100] for k in range(0, len(d), 100)) + code
    for nm, dt, use, req, vis, ds in STD:
        w('<Parameter Name="%s" TagType="Base" DataType="%s" Usage="%s" Radix="Decimal" Required="%s" Visible="%s" '
          'ExternalAccess="Read Only"><Description>%s</Description></Parameter>' % (nm, dt, use, req, vis, cdata(ds)))
    w('<Parameter Name="Mem" TagType="Base" DataType="Modicon_Memory" Usage="InOut" Required="true" Visible="true" Constant="false">'
      '<Description>%s</Description></Parameter>' % cdata('Modicon memory (pass Mem)'))
    for i, pos in ((1, 'top'), (2, 'middle'), (3, 'bottom')):
        w('<Parameter Name="K%d" TagType="Base" DataType="DINT" Usage="Input" Radix="Decimal" Required="true" Visible="true" '
          'ExternalAccess="Read/Write"><Description>%s</Description></Parameter>'
          % (i, cdata('%s node kind: 0 = constant, 1 = 0x, 2 = 1x, 3 = 3x, 4 = 4x' % pos)))
        w('<Parameter Name="I%d" TagType="Base" DataType="DINT" Usage="Input" Radix="Decimal" Required="true" Visible="true" '
          'ExternalAccess="Read/Write"><Description>%s</Description></Parameter>'
          % (i, cdata('%s node: address number or constant value' % pos)))
    for i, pos in ((1, 'top'), (2, 'middle'), (3, 'bottom')):
        w('<Parameter Name="In%d" TagType="Base" DataType="BOOL" Usage="Input" Radix="Decimal" Required="false" Visible="true" '
          'ExternalAccess="Read/Write"><Description>%s</Description></Parameter>' % (i, cdata('power into the %s input' % pos)))
    for i, pos in ((1, 'top'), (2, 'middle'), (3, 'bottom')):
        w('<Parameter Name="Q%d" TagType="Base" DataType="BOOL" Usage="Output" Radix="Decimal" Required="false" Visible="true" '
          'ExternalAccess="Read Only"><Description>%s</Description></Parameter>' % (i, cdata('power out of the %s output' % pos)))
    w('</Parameters>')
    w('<LocalTags>')
    locs = dict(VA='DINT', VB='DINT', R='DINT', W='DINT', b='DINT', x='DINT', Err='BOOL')
    locs.update(extra)
    for nm, dt in locs.items():
        if dt == 'FBD_TIMER':
            w('<LocalTag Name="%s" DataType="%s" ExternalAccess="None"/>' % (nm, dt))
        else:
            w('<LocalTag Name="%s" DataType="%s" Radix="Decimal" ExternalAccess="None"/>' % (nm, dt))
    w('</LocalTags>')
    w('<Routines><Routine Name="Logic" Type="ST"><STContent>')
    for i, line in enumerate(code.rstrip('\n').split('\n')):
        w('<Line Number="%d">%s</Line>' % (i, cdata(line)))
    w('</STContent></Routine></Routines>')
    w('</AddOnInstructionDefinition>')
w('</AddOnInstructionDefinitions>')
# controller tags
w('<Tags>')
w('<Tag Name="Mem" TagType="Base" DataType="Modicon_Memory" Constant="false" ExternalAccess="Read/Write">')
w('<Description>%s</Description>' % cdata('Modicon 984 memory image of %s' % NAME))
w('<Comments>')
desc_rows = []
for addr in [a for a in short if not a.startswith('N')]:
    if addr not in desc:
        desc[addr]['']  # make sure commented addresses get a tag comment
for addr in sorted(desc, key=lambda a: (node(a)[0], node(a)[1])):
    t = best_desc(addr) or ''
    if addr in short:
        t = (t + ' - ' if t else '') + short[addr]
    if not t:
        continue
    k, i = node(addr)
    desc_rows.append((addr, t, sum(desc[addr].values()), len(desc[addr])))
    w('<Comment Operand=".%s[%d]">%s</Comment>' % (MEMNAME[k].upper(), i, cdata(t)))
w('</Comments>')
w('</Tag>')
w('</Tags>')
# program
w('<Programs>')
w('<Program Name="%s" TestEdits="false" MainRoutineName="MainRoutine" Disabled="false" UseAsFolder="false">' % NAME)
w('<Description>%s</Description>' % cdata('Modicon 984 logic, one routine per 984 segment'))
w('<Tags>')
for nm, dt, d in (('Edge', 'BOOL', 'one-scan pulses for transitional contacts'),
                  ('EdgeMem', 'BOOL', 'ONS storage for transitional contacts'),
                  ('Pwr', 'BOOL', 'intermediate power-flow nodes of large networks')):
    cnt = {'Edge': edge_count[0], 'EdgeMem': edge_count[0], 'Pwr': pwr_count[0]}[nm]
    w('<Tag Name="%s" TagType="Base" DataType="%s" Dimension="%d" Radix="Decimal" Constant="false" ExternalAccess="Read/Write">'
      '<Description>%s</Description></Tag>' % (nm, dt, rup(max(cnt, 1) - 1), cdata(d)))
for inst, a, d in instances:
    w('<Tag Name="%s" TagType="Base" DataType="%s" Constant="false" ExternalAccess="Read/Write"><Description>%s</Description></Tag>'
      % (inst, a, cdata(d)))
w('</Tags>')
w('<Routines>')
w('<Routine Name="MainRoutine" Type="RLL"><RLLContent>')
w('<Rung Number="0" Type="N"><Comment>%s</Comment><Text>%s</Text></Rung>'
  % (cdata('Map real I/O into Mem (DI / IR) before the logic - fill in IO_Map once the new I/O is chosen.'),
     cdata('JSR(IO_Map,0);')))
for i, seg in enumerate(sorted(by_seg)):
    w('<Rung Number="%d" Type="N"><Text>%s</Text></Rung>' % (i + 1, cdata('JSR(Seg%02d,0);' % seg)))
w('</RLLContent></Routine>')
w('<Routine Name="IO_Map" Type="RLL"><RLLContent>')
w('<Rung Number="0" Type="N"><Comment>%s</Comment><Text>%s</Text></Rung>'
  % (cdata('PLACEHOLDER. Copy the new input cards into Mem.DI[] / Mem.IR[] here and Mem.Coil[] / Mem.HR[] to the '
           'output cards (or alias them). The 984 I/O map (traffic cop) is not in the printout.'), cdata('NOP();')))
w('</RLLContent></Routine>')
for seg in sorted(by_seg):
    w('<Routine Name="Seg%02d" Type="RLL">' % seg)
    w('<Description>%s</Description>' % cdata('984 segment %d' % seg))
    w('<RLLContent>')
    k = 0
    for n, rungs in by_seg[seg]:
        for idx, (c, t) in enumerate(rungs):
            cm = c
            if idx == 0:
                head = 'NETWORK %04d (segment %d, printout page %d)%s' % (n.number, n.segment, n.page,
                                                                        (' - ' + n.title) if n.title else '')
                if 'N%04d' % n.number in short:
                    head += '\n' + short['N%04d' % n.number]
                cm = head + ('\n' + c if c else '')
            w('<Rung Number="%d" Type="N">%s<Text>%s</Text></Rung>'
              % (k, ('<Comment>%s</Comment>' % cdata(cm)) if cm else '', cdata(t)))
            k += 1
        if not rungs:
            w('<Rung Number="%d" Type="N"><Comment>%s</Comment><Text>%s</Text></Rung>'
              % (k, cdata('NETWORK %04d (page %d) is empty' % (n.number, n.page)), cdata('NOP();')))
            k += 1
    w('</RLLContent>')
    w('</Routine>')
w('</Routines>')
w('</Program>')
w('</Programs>')
w('<Tasks>')
w('<Task Name="MainTask" Type="CONTINUOUS" Priority="10" Watchdog="500" DisableUpdateOutputs="false" InhibitTask="false">')
w('<ScheduledPrograms><ScheduledProgram Name="%s"/></ScheduledPrograms>' % NAME)
w('</Task>')
w('</Tasks>')
w('</Controller>')
w('</RSLogix5000Content>')
LIMIT = 120
truncated = [0]


def clip(m):
    t = m.group(2)
    if len(t) > LIMIT:
        truncated[0] += 1
        t = t[:LIMIT - 3].rstrip() + '...'
    return m.group(1) + t + m.group(3)


X = [re.sub(r'(<(?:Description|Comment Operand="[^"]*")><!\[CDATA\[)(.*?)(\]\]></(?:Description|Comment)>)', clip, x) for x in X]
stats['descriptions shortened to %d characters' % LIMIT] = truncated[0]
open(os.path.join(out_dir, NAME + '.L5X'), 'w', encoding='utf-8').write('\n'.join(X) + '\n')

with open(os.path.join(out_dir, NAME + '_Review_List.csv'), 'w', newline='') as f:
    cw = csv.writer(f)
    cw.writerow(['Printout page', 'Segment', 'Network', 'Block', 'Logix tag', 'Why review'])
    cw.writerows(review)
with open(os.path.join(out_dir, NAME + '_Address_Descriptors_From_Printout.csv'), 'w', newline='') as f:
    cw = csv.writer(f)
    cw.writerow(['Modicon address', 'Logix operand', 'Descriptor (as printed)', 'Times printed', 'Distinct texts'])
    for addr, t, cnt, dist in desc_rows:
        cw.writerow([addr, mem(addr), t, cnt, dist])
rep = ['networks per segment: ' + ', '.join('%d: %d' % (s, len(v)) for s, v in sorted(by_seg.items()))]
rep += ['%s: %d' % kv for kv in sorted(stats.items())]
rep += ['repeated network pages skipped: %d' % dupes, 'short comments: %d' % len(short),
        'transitional contacts: %d' % edge_count[0], 'review items: %d' % len(review),
        'memory sizes: Coil %d, DI %d, IR %d, HR %d' % (SIZE[1], SIZE[2], SIZE[3], SIZE[4]),
        'addresses with printed descriptors: %d' % len(desc)]
open(os.path.join(out_dir, 'conversion_report.txt'), 'w').write('\n'.join(rep) + '\n')
print('\n'.join(rep))
