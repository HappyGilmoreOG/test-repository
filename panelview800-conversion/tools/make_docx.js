// Build the Word version of the conversion package from README.md + REBUILD_GUIDE.md.
// Usage: node make_docx.js <package_dir> <output.docx>
const fs = require('fs');
const path = require('path');
const {
  Document, Packer, Paragraph, TextRun, ImageRun, Table, TableRow, TableCell, HeadingLevel,
  AlignmentType, WidthType, ShadingType, BorderStyle, PageOrientation, LevelFormat, PageBreak,
  Header, Footer, PageNumber,
} = require('docx');

const dir = process.argv[2];
const out = process.argv[3];
const FONT = 'Arial';
const PAGE_W = 12240, PAGE_H = 15840, MARGIN = 1080;          // US Letter, 0.75" margins
const CONTENT_W = PAGE_H - 2 * MARGIN;                         // landscape usable width (DXA)
const BLUE = '1F4E79';

// ---------- inline markdown -> runs ----------
function clean(s) {
  return s.replace(/\\\|/g, '|').replace(/&gt;/g, '>').replace(/&lt;/g, '<').replace(/&amp;/g, '&');
}
function runs(text, base = {}) {
  const outRuns = [];
  const re = /(\*\*[^*]+\*\*|`[^`]+`|\*[^*\s][^*]*\*)/g;
  let last = 0, m;
  text = clean(text);
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) outRuns.push(new TextRun({ text: text.slice(last, m.index), ...base }));
    const t = m[0];
    if (t.startsWith('**')) outRuns.push(new TextRun({ text: t.slice(2, -2), bold: true, ...base }));
    else if (t.startsWith('`')) outRuns.push(new TextRun({ text: t.slice(1, -1), font: 'Consolas', ...base }));
    else outRuns.push(new TextRun({ text: t.slice(1, -1), italics: true, ...base }));
    last = m.index + t.length;
  }
  if (last < text.length) outRuns.push(new TextRun({ text: text.slice(last), ...base }));
  return outRuns;
}

// ---------- tables ----------
function splitRow(line) {
  const cells = [];
  let cur = '';
  const s = line.trim().replace(/^\|/, '').replace(/\|$/, '');
  for (let i = 0; i < s.length; i++) {
    if (s[i] === '\\' && s[i + 1] === '|') { cur += '\\|'; i++; continue; }
    if (s[i] === '|') { cells.push(cur.trim()); cur = ''; continue; }
    cur += s[i];
  }
  cells.push(cur.trim());
  return cells;
}
const border = { style: BorderStyle.SINGLE, size: 4, color: 'A6A6A6' };
const borders = { top: border, bottom: border, left: border, right: border };

function table(lines, indent = 0) {
  const rows = lines.filter((l, i) => i !== 1).map(splitRow);
  const ncol = rows[0].length;
  const width = CONTENT_W - indent;
  // column widths from content length (sqrt-damped), with a floor
  const len = Array(ncol).fill(0);
  rows.forEach(r => r.forEach((c, i) => {
    const longest = Math.max(...clean(c).replace(/\*\*|`/g, '').split('<br>').map(x => x.length));
    len[i] = Math.max(len[i], longest);
  }));
  const weights = len.map(l => Math.max(3, Math.sqrt(l + 1) * 3 + Math.min(l, 40) * 0.25));
  const sum = weights.reduce((a, b) => a + b, 0);
  const cols = weights.map(w => Math.floor(width * w / sum));
  cols[ncol - 1] += width - cols.reduce((a, b) => a + b, 0);
  const small = ncol >= 5;
  const size = small ? 16 : 19;
  return new Table({
    width: { size: width, type: WidthType.DXA },
    columnWidths: cols,
    indent: indent ? { size: indent, type: WidthType.DXA } : undefined,
    rows: rows.map((r, ri) => new TableRow({
      tableHeader: ri === 0,
      cantSplit: true,
      children: r.map((c, ci) => new TableCell({
        borders,
        width: { size: cols[ci], type: WidthType.DXA },
        shading: ri === 0 ? { fill: 'DCE6F1', type: ShadingType.CLEAR, color: 'auto' }
          : (ri % 2 === 0 ? { fill: 'F7F9FC', type: ShadingType.CLEAR, color: 'auto' } : undefined),
        margins: { top: 50, bottom: 50, left: 90, right: 90 },
        children: c.split('<br>').map(part => new Paragraph({
          spacing: { before: 0, after: 0 },
          children: runs(part, { size, bold: ri === 0 ? true : undefined, font: FONT }),
        })),
      })),
    })),
  });
}

// ---------- block parser ----------
let numInstance = 0;
function convert(md, opts) {
  const lines = md.split('\n');
  const blocks = [];
  let i = 0;
  let listNum = null;           // current numbered-list instance
  let lastList = null;          // last list paragraph's text holder for continuation lines
  const flushPara = [];
  const pushPara = () => {
    if (flushPara.length) {
      const txt = flushPara.join(' ');
      // a lone bold line ("**Notes**") or a line ending in ':' introduces what follows - keep them together
      const lead = /^\*\*[^*]+\*\*$/.test(txt) || /:$/.test(txt);
      blocks.push(new Paragraph({ children: runs(txt), spacing: { after: lead ? 60 : 120 }, keepNext: lead }));
      flushPara.length = 0;
    }
  };
  function listItem(text, level, numbered, checkbox) {
    lastList = { text, level, numbered, checkbox, inst: listNum };
    blocks.push(lastList);
  }
  while (i < lines.length) {
    const raw = lines[i];
    const line = raw.trimEnd();
    const t = line.trim();
    const ind = line.length - line.trimStart().length;
    if (t === '') { pushPara(); lastList = lastList ? { ...lastList, closed: true } && null : null; i++; continue; }
    if (t === '---') { pushPara(); blocks.push(new Paragraph({ children: [new PageBreak()] })); i++; continue; }
    let m;
    if ((m = t.match(/^(#{1,3}) (.*)$/))) {
      pushPara(); listNum = null;
      const lvl = m[1].length + (opts.shift || 0);
      if (lvl <= 0) { i++; continue; }  // skip document title
      const H = [HeadingLevel.HEADING_1, HeadingLevel.HEADING_2, HeadingLevel.HEADING_3][Math.min(lvl, 3) - 1];
      blocks.push(new Paragraph({ heading: H, children: runs(m[2]) }));
      i++; continue;
    }
    if ((m = t.match(/^!\[[^\]]*\]\(([^)]+)\)$/))) {
      pushPara();
      const p = path.join(dir, m[1]);
      const wpx = 595, hpx = 357;  // 6.2" x 3.72" at 96 dpi
      blocks.push(new Paragraph({
        alignment: AlignmentType.CENTER, spacing: { after: 160 }, keepNext: true,
        children: [new ImageRun({ type: 'png', data: fs.readFileSync(p), transformation: { width: wpx, height: hpx },
          altText: { title: path.basename(p), description: 'Screen mockup', name: path.basename(p) } })],
      }));
      i++; continue;
    }
    if (t.startsWith('|')) {
      pushPara();
      const tl = [];
      while (i < lines.length && lines[i].trim().startsWith('|')) { tl.push(lines[i]); i++; }
      blocks.push(table(tl, ind ? 360 : 0));
      blocks.push(new Paragraph({ spacing: { after: 60 }, children: [] }));
      continue;
    }
    if ((m = t.match(/^[-*] \[ \] (.*)$/))) { pushPara(); listItem(m[1], 0, false, true); i++; continue; }
    if ((m = t.match(/^[-*] (.*)$/))) { pushPara(); listItem(m[1], ind >= 2 ? 1 : 0, false, false); i++; continue; }
    if ((m = t.match(/^(\d+)\. (.*)$/))) {
      pushPara();
      if (m[1] === '1' || listNum === null) listNum = ++numInstance;
      listItem(m[2], ind >= 2 ? 1 : 0, true, false); i++; continue;
    }
    // continuation of the previous list item (indented, no blank line in between)
    const prev = blocks[blocks.length - 1];
    if (ind > 0 && prev && prev.text !== undefined && lines[i - 1].trim() !== '') {
      prev.text += ' ' + t; i++; continue;
    }
    if (ind > 0) {  // indented paragraph belonging to a list item
      pushPara();
      blocks.push(new Paragraph({ children: runs(t), indent: { left: 360 }, spacing: { after: 120 } }));
      i++; continue;
    }
    flushPara.push(t); i++;
  }
  pushPara();
  return blocks.map(b => {
    if (b.text === undefined) return b;
    const text = b.checkbox ? '☐  ' + b.text : b.text;
    return new Paragraph({
      numbering: b.numbered ? { reference: 'nums', level: b.level, instance: b.inst }
        : { reference: 'bullets', level: b.level },
      spacing: { after: 60 },
      children: runs(text),
    });
  });
}

// ---------- assemble ----------
let readme = fs.readFileSync(path.join(dir, 'README.md'), 'utf8');
let guide = fs.readFileSync(path.join(dir, 'REBUILD_GUIDE.md'), 'utf8');
function contents() {
  const items = [];
  const add = (t, lvl) => items.push(new Paragraph({ indent: { left: lvl * 400 }, spacing: { after: lvl ? 20 : 80, before: lvl ? 0 : 120 },
    children: [new TextRun({ text: clean(t), bold: !lvl, size: lvl ? 20 : 22 })] }));
  readme.split('\n').forEach(l => { const m = l.match(/^## (.*)/); if (m) add(m[1], 0); });
  guide.split('\n').forEach(l => {
    let m = l.match(/^# (.*)/); if (m) return add(m[1], 0);
    m = l.match(/^## (.*)/); if (m) add(m[1], 1);
  });
  return items;
}

// The README's file table points at files in the package; in the Word version the guide is included below.
readme = readme.replace(/\| `tools\/`[^\n]*\n/, '')
  .replace(/\| `JN70353[^\n]*\n/, '')
  .replace(/following `REBUILD_GUIDE.md`/g, 'following the Screen-by-Screen Rebuild Guide (later in this document)');

const title = 'JN70353 Hiland Dairy';
const subtitle = 'HMI conversion: Eaton HMi04BU (HMiSoft) to Allen-Bradley PanelView 800, 7"';

const children = [
  new Paragraph({ spacing: { before: 2400, after: 120 }, alignment: AlignmentType.LEFT,
    children: [new TextRun({ text: title, font: FONT, size: 56, bold: true, color: BLUE })] }),
  new Paragraph({ spacing: { after: 240 },
    children: [new TextRun({ text: subtitle, font: FONT, size: 32, color: '404040' })] }),
  new Paragraph({ border: { bottom: { style: BorderStyle.SINGLE, size: 12, color: BLUE, space: 4 } }, children: [] }),
  new Paragraph({ spacing: { before: 240 }, children: runs('Tag import file, alarm list, screen mockups and a screen-by-screen rebuild guide, generated from the original project file `JN70353_Hiland_Dairy.dop`.') }),
  new Paragraph({ children: [new PageBreak()] }),
  new Paragraph({ heading: HeadingLevel.HEADING_1, children: [new TextRun('Contents')] }),
  ...contents(),
  new Paragraph({ children: [new PageBreak()] }),
  ...convert(readme, { shift: -1 }),
  new Paragraph({ children: [new PageBreak()] }),
  ...convert(guide, { shift: 0 }),
];

const heading = (size, before) => ({
  run: { font: FONT, size, bold: true, color: BLUE },
  paragraph: { spacing: { before, after: 120 }, keepNext: true, keepLines: true },
});

const doc = new Document({
  creator: 'Conversion package',
  title: title + ' - PanelView 800 conversion',
  styles: {
    default: { document: { run: { font: FONT, size: 21 } } },
    paragraphStyles: [
      { id: 'Heading1', name: 'Heading 1', basedOn: 'Normal', next: 'Normal', quickFormat: true, ...heading(32, 240), paragraph: { ...heading(32, 240).paragraph, outlineLevel: 0 } },
      { id: 'Heading2', name: 'Heading 2', basedOn: 'Normal', next: 'Normal', quickFormat: true, ...heading(26, 200), paragraph: { ...heading(26, 200).paragraph, outlineLevel: 1 } },
      { id: 'Heading3', name: 'Heading 3', basedOn: 'Normal', next: 'Normal', quickFormat: true, ...heading(22, 160), paragraph: { ...heading(22, 160).paragraph, outlineLevel: 2 } },
    ],
  },
  numbering: {
    config: [
      { reference: 'bullets', levels: [
        { level: 0, format: LevelFormat.BULLET, text: '•', alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 360, hanging: 240 } } } },
        { level: 1, format: LevelFormat.BULLET, text: '–', alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 720, hanging: 240 } } } },
      ] },
      { reference: 'nums', levels: [
        { level: 0, format: LevelFormat.DECIMAL, text: '%1.', alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 360, hanging: 300 } } } },
        { level: 1, format: LevelFormat.DECIMAL, text: '%2.', alignment: AlignmentType.LEFT, style: { paragraph: { indent: { left: 720, hanging: 300 } } } },
      ] },
    ],
  },
  sections: [{
    properties: {
      page: { size: { width: PAGE_W, height: PAGE_H, orientation: PageOrientation.LANDSCAPE },
        margin: { top: MARGIN, bottom: MARGIN, left: MARGIN, right: MARGIN } },
      titlePage: true,
    },
    headers: { default: new Header({ children: [new Paragraph({ alignment: AlignmentType.RIGHT,
      children: [new TextRun({ text: title + ' - PanelView 800 (7") conversion', size: 16, color: '808080', font: FONT })] })] }) },
    footers: { default: new Footer({ children: [new Paragraph({ alignment: AlignmentType.CENTER,
      children: [new TextRun({ children: ['Page ', PageNumber.CURRENT, ' of ', PageNumber.TOTAL_PAGES], size: 16, color: '808080', font: FONT })] })] }) },
    children,
  }],
});

Packer.toBuffer(doc).then(buf => { fs.writeFileSync(out, buf); console.log('wrote', out); });
