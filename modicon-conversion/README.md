# PET11210 - Modicon Quantum (ProWORX) to Studio 5000

## Status

The files received (`PET11210.CPF/.DCF/.DDF/.DPF/.SRC/.TSP`) are the ProWORX **documentation** for the project.
They don't contain the ladder logic: the `.CPF` is empty, and the other files hold descriptors, page titles and
search history. **The ladder program file is still needed** before rungs can be converted.

## What's here so far

| File | What it is |
|---|---|
| `PET11210_Address_Descriptors.csv` | Every documented address with its descriptor: 4,454 coils (0x), 285 discrete inputs (1x), 185 input registers (3x), 7,625 holding registers (4x). These become the tag descriptions in Studio 5000. |
| `tools/proworx_docs.py` | Decoder for the ProWORX `.DDF`/`.DPF` documentation files (format notes at the top of the file). |

## Project facts found in the files

- Processor: Modicon **Quantum**. Remote I/O via **S908** (named in the `.DCF`).
- Configured sizes: 30,000 coils, 960 inputs, 600 input registers, 32,000 holding registers.
- Communicates with other PLCs: MSTR blocks, Modbus Plus ("MBP#46", "MB+ 48"), and coils and registers read from other PLCs.
- 113 descriptor slots fall outside the four address sections. Most are blank, so they're left out.
