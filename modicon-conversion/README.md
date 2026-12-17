# PET11210: Modicon 984 / Quantum (ProWORX) to Studio 5000

## Status: first-pass conversion done, needs engineering review before use

The ladder logic was taken from the ProWORX printout `PET11210.pdf` (1,643 scanned pages). The pages were
read with a purpose-built OCR that knows the printout's fixed character grid. The networks were rebuilt and written as
a Studio 5000 project.

| | |
|---|---|
| Networks converted | 1,619 across 9 segments, with no unread cells |
| Logix rungs | 13,060 |
| Coils / contacts | 2,757 coils, 711 transitional contacts |
| Function blocks | 4,773 (27 block types) |
| Items flagged for review | 551 (see `studio5000/PET11210_Review_List.csv`) |

**Not tested in Studio 5000.** No Studio 5000 is available here. The L5X is well-formed XML written to the
v32 schema, but the first import may raise errors that need a small fix to the generator.

## Files

| File | What it is |
|---|---|
| `studio5000/PET11210.L5X` | The project. Open it in Studio 5000 (File > Open, pick the .L5X). |
| `studio5000/PET11210_Review_List.csv` | Every block that is not emulated or whose 984 behaviour should be confirmed, with printout page and Logix tag. |
| `studio5000/PET11210_Address_Descriptors_From_Printout.csv` | 7,049 addresses with the descriptor printed next to them, and the Logix operand each became. |
| `studio5000/conversion_report.txt` | Counts. |
| `printout_text/page_NNNN.txt` | The OCR text of every printout page. Search it to trace any rung back to the original. |
| `tools/` | OCR (`gridocr.py`, `run_ocr.py`, `glyphs.pkl`), network parser (`ladder.py`), block emulation (`aoi.py`), generator (`convert.py`), and the old documentation-file decoder (`proworx_docs.py`). |

Re-generate: `python3 tools/convert.py printout_text studio5000 [controller] [firmware major]`, e.g. `... studio5000 1756-L84E 33`

## How the project is laid out

- **Controller:** placeholder **1756-L83E, v32**. Change it under Controller Properties > Change Controller.
  Alternatively, send an empty project exported as L5X with the real controller, and the logic can be put into it.
- **Data:** one controller tag `Mem`, of type `Modicon_Memory`. It holds the 984 memory, indexed by the Modicon
  address number:
  - `Mem.Coil[n]` = 0n (0x)
  - `Mem.DI[n]` = 1n (1x)
  - `Mem.IR[n]` = 3n (3x)
  - `Mem.HR[n]` = 4n (4x), stored as DINT holding 0..65535

  Examples: 010432 is `Mem.Coil[10432]`, 407266 is `Mem.HR[7266]`. Each element that has a descriptor in the
  printout carries it as its tag comment. Short Comments from the printout are appended.
- **Program `PET11210`:**
  - `MainRoutine` calls `IO_Map`, then `Seg01` to `Seg09`, one routine per 984 segment.
  - Every network starts with a rung comment: network number, segment, printout page, page title, and the network's
    short comment.
- **Contacts and coils** become native `XIC` / `XIO` / `OTE`. Each 984 network is solved as power flow:
  vertical shorts are OR, series contacts are AND. The result becomes normal Logix branches, one rung per coil, in
  the 984's column-by-column order. A transitional contact (`]P[` / `]N[`) becomes an `ONS` pulse rung (`Edge[]`).
- **Function blocks** become Add-On Instructions named `MOD_xxx`, written in Structured Text. They emulate the 984
  block (16-bit words, MSB-first bit numbering, 984 table rules). Each block takes two rungs:
  1. the rung that powers its inputs (`inst.In1`, `In2`, `In3`)
  2. the AOI call: `MOD_SUB(SUB_P0300_C02R1, Mem, 4,8022, 4,7226, 4,7266)`. The arguments are kind and address
     for the top, middle and bottom node, where kind is 0 = constant, 1 = 0x, 2 = 1x, 3 = 3x, 4 = 4x.

  Block outputs are used as `XIC(inst.Q1)`, `Q2`, `Q3`.

  The AOIs use Structured Text, so Studio 5000 Standard edition or higher is needed. To make this native Logix
  later, swap the AOI rungs for `SUB`, `CPT`, `COP`, `TON`/`RTO`, `CTU`, and so on, one block type at a time.

## Must be done before this runs a plant

1. **I/O.** The 984 I/O map (the traffic cop) is not in the printout. `IO_Map` is an empty placeholder. Map the new
   input cards into `Mem.DI[]` and `Mem.IR[]`, and `Mem.Coil[]` and `Mem.HR[]` to the output cards, or alias them.
2. **Not emulated; rebuild by hand** (placeholders that only pass power):
   - MSTR (31): Modbus Plus / peer reads and writes. Rebuild as `MSG` instructions, or produced/consumed tags, for
     whatever network replaces MB+.
   - PID2 (42): use `PIDE` or `PID`. Retune.
   - EMTH (8), FTOI (8), CMPR (1)
3. **Confirm 984 details** where the emulation used the best available reading of the 984 manual:
   - DIV: the meaning of the middle input (decimal remainder or fraction)
   - SU16: outputs
   - MU16 / DV16: the 32-bit word order, taken as low word first because of how this program uses them
   - BLKT / TBLK: pointer handling
   - DCTR: preset reload
4. **Scan behaviour.** The 984 solved segments in order and used segment scheduling. The Logix version runs all
   segments every scan in one continuous task. Timers use the controller clock (`TONR`), so the accumulator
   registers stay usable by the rest of the logic.

## Notes on the source files

- The original ProWORX documentation files (`.DDF`/`.DPF`) hold the descriptors. However, their address index uses
  overflow slots that `proworx_docs.py` does not decode. Checked against the printout, about 27% of its address
  assignments were wrong, so that CSV was withdrawn. Descriptors now come from the printout itself.
- The printout repeats the last network after each Short Comment section. Those 4 repeated pages are skipped.
- Processor: Modicon 984-family logic on a Quantum, S908 remote I/O, Modbus Plus to other PLCs.
