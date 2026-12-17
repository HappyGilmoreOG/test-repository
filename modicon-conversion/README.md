# PET11210: Modicon 984 / Quantum (ProWORX) to Studio 5000

## Status: first-pass conversion done, needs engineering review before use

The ladder logic was taken from the ProWORX printout `PET11210.pdf` (1,643 scanned pages). The pages were
read with a purpose-built OCR that knows the printout's fixed character grid. The networks were rebuilt and written as
a Studio 5000 project.

| | |
|---|---|
| Networks converted | 1,619 across 9 segments, with no unread cells |
| Logix rungs | 9,756 |
| Coils / contacts | 2,757 coils, 711 transitional contacts |
| Function blocks | 4,773 (27 block types) |
| Items flagged for review | 457 (see `studio5000/PET11210_Review_List.csv`) |

**Not tested in Studio 5000.** No Studio 5000 is available here. The L5X is well-formed XML written to the
v32 schema, but the first import may raise errors that need a small fix to the generator.

## Files

| File | What it is |
|---|---|
| `studio5000/PET11210.L5X` | The project. Open it in Studio 5000 (File > Open, pick the .L5X). |
| `studio5000/PET11210_Review_List.csv` | Every block that is not converted or whose 984 behaviour should be confirmed, with printout page. |
| `studio5000/PET11210_Address_Descriptors_From_Printout.csv` | 7,049 addresses with the descriptor printed next to them, and the Logix operand each became. |
| `studio5000/conversion_report.txt` | Counts. |
| `printout_text/page_NNNN.txt` | The OCR text of every printout page. Search it to trace any rung back to the original. |
| `tools/` | OCR (`gridocr.py`, `run_ocr.py`, `glyphs.pkl`), network parser (`ladder.py`), generator (`convert.py`), and the old documentation-file decoder (`proworx_docs.py`). |

Re-generate: `python3 tools/convert.py printout_text studio5000 [controller] [firmware major]`, e.g. `... studio5000 1756-L84E 33`

## How the project is laid out

Only built-in Studio 5000 instructions are used: no Add-On Instructions and no user-defined data types.

- **Controller:** placeholder **1756-L83E, v32**. Change it under Controller Properties > Change Controller.
  To re-generate for another CPU or firmware, run `tools/convert.py ... 1756-L84E 33`.
- **Data:** four controller-scope arrays, indexed by the Modicon address number. Each element that has a descriptor
  in the printout carries it as its comment, with Short Comments appended.

  | Array | Modicon | Example |
  |---|---|---|
  | `Coil[n]` (BOOL) | 0x | 010432 is `Coil[10432]` |
  | `DI[n]` (BOOL) | 1x | 100024 is `DI[24]` |
  | `IR[n]` (DINT) | 3x | 300213 is `IR[213]` |
  | `HR[n]` (DINT, 0..65535) | 4x | 407266 is `HR[7266]` |

- **Program `PET11210`:**
  - `MainRoutine` calls `IO_Map`, then `Seg01` to `Seg09`, one routine per 984 segment.
  - Every network starts with a rung comment: network number, segment, printout page, page title, and the network's
    short comment.
- **Contacts and coils** become `XIC` / `XIO` / `OTE`. Each network is solved as power flow (vertical shorts = OR,
  series = AND) and written as normal Logix branches, in the 984's column-by-column order. A transitional contact
  becomes an `ONS` pulse (`Edge[]`).
- **Function blocks**, one rung each, with the original block and its registers in the rung comment:

  | 984 | Studio 5000 |
  |---|---|
  | T1.0 / T0.1 / T.01 | `TON` when the top and middle inputs are tied together, otherwise `RTO` + `RES`. The timer tag is named after the accumulator register (`T400082`). The accumulator is copied back to the 4x register with `CPT`. |
  | UCTR / DCTR | `CTU` + `RES` (`C400390`). The count is copied back to the 4x register. |
  | ADD / SUB / MULT / DIV, AD16 / SU16 / MU16 / DV16 | `ADD`, `SUB`, `MUL`, `CPT`, `MOD`, `AND`, with the 984 limits (9999 or 65535) and two-register results |
  | SUB / SU16 outputs (>, =, <) | `GRT` / `EQU` / `LES` driving bits in `Q[]`. A block output is only made a bit when something uses it. |
  | BLKM register to register | `COP` |
  | BLKM between coils and registers | `FOR` loop over a small routine (`Words_To_Coils` / `Coils_To_Words` / `Inputs_To_Words`), 16 bits per register, MSB first |
  | XOR | `XOR` per register |
  | T->R / BLKT / TBLK | `MOV` / `COP` with an indexed address (`HR[Idx+16121]`) |
  | SRCH | `FSC` |
  | MBIT | indirect bit `OTL` / `OTU` (`HR[Idx].[MathT2]`) |
  | SENS / NCBT | a plain `XIC` / `XIO` on the register bit |
  | MSTR, PID2, EMTH, FTOI, CMPR | not converted: a `NOP` rung with the block details in the comment |

  Scratch tags: `MathT1`-`MathT3`, `Idx`, `BM_*`. Power-flow helper bits: `Pwr[]`.

## Must be done before this runs a plant

1. **I/O.** The 984 I/O map (the traffic cop) is not in the printout. `IO_Map` is an empty placeholder. Map the new
   input cards into `DI[]` and `IR[]`, and `Coil[]` and `HR[]` to the output cards, or alias them.
2. **Not converted; rebuild by hand** (a `NOP` rung marks each one):
   - MSTR (31): Modbus Plus / peer reads and writes. Rebuild as `MSG` instructions, or produced/consumed tags, for
     whatever network replaces MB+.
   - PID2 (42): use `PIDE` or `PID`. Retune.
   - EMTH (8), FTOI (8), CMPR (1)
3. **Confirm 984 details** where the conversion used the best available reading of the 984 manual:
   - DIV: the meaning of the middle input (decimal remainder or fraction)
   - SU16: outputs
   - MU16 / DV16: the 32-bit word order, taken as low word first because of how this program uses them
   - BLKT / TBLK: pointer handling
   - DCTR: preset reload
4. **Scan behaviour.** The 984 solved segments in order and used segment scheduling. The Logix version runs all
   segments every scan in one continuous task.
5. **Timer and counter registers are one-way copies.** The 984 kept a timer's accumulator in a 4x register. Here
   `TON`/`RTO`/`CTU` keep it, and the value is copied out to the register each scan. Any logic or HMI that *writes*
   to one of those registers (to preset or clear a timer) must be changed to write the timer tag instead.

## Notes on the source files

- The original ProWORX documentation files (`.DDF`/`.DPF`) hold the descriptors. However, their address index uses
  overflow slots that `proworx_docs.py` does not decode. Checked against the printout, about 27% of its address
  assignments were wrong, so that CSV was withdrawn. Descriptors now come from the printout itself.
- The printout repeats the last network after each Short Comment section. Those 4 repeated pages are skipped.
- Processor: Modicon 984-family logic on a Quantum, S908 remote I/O, Modbus Plus to other PLCs.
