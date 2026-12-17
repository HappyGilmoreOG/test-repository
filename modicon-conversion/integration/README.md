# PXRF ControlLogix <-> Modicon link (ProSoft MVI56E-MNET, slot 16)

Source: `prosoftcardhtst.ppf` (card config) and `PET_PXRF.L5X` (1756-L63, v17).

The card is a Modbus TCP **client** at 10.100.56.223. It polls the Modicon at **10.100.56.220**, port 502, slave 1.

| Cmd | Function | Modicon addresses | Card database | ControlLogix | Poll |
|---|---|---|---|---|---|
| 0 | FC1 read coils | 005000-005319 (320) | bits 0-319 | `MNET.DATA.ReadData[0..19]` bits | 0.5 s |
| 1 | FC15 write coils | 008000-008319 (320) | bits 8000-8319 (= words 500-519) | `MNET.DATA.WriteData[0..19]` bits | 0.5 s |
| 2 | FC3 read registers | 409200-409299 (100) | words 100-199 | `MNET.DATA.ReadData[100..199]` | 10.7 s |
| 3 | FC16 write registers | 409300-409399 (100) | words 600-699 | `MNET.DATA.WriteData[100..199]` | 10.9 s |

Card layout: Read Register Start 0 (count 400), Write Register Start 500 (count 400). So `ReadData[n]` = database
word n, and `WriteData[n]` = database word 500+n.

Bit order: `ReadData[w].b` = coil 005000 + 16w + b, and `WriteData[w].b` = coil 008000 + 16w + b.

`PXRF_ProSoft_Modicon_Map.csv` lists all **287** points the PXRF logic uses (rebuilt by `tools/prosoft_map.py`; an
earlier version missed 88 of them), with the Modicon address each one reaches.

**Open issue:** none of these Modicon addresses appear in the PET11210 printout, either directly or inside a table
block. Either the PLC at 10.100.56.220 is not PET11210, or it is running a newer program than the printout.

## Merged project: `PET_PXRF_with_PET11210.L5X`

Rebuild it with `tools/build_merged.sh <PET_PXRF.L5X> <work dir>`, which runs these steps:

| Step | Tool | What it does |
|---|---|---|
| 1 | `prosoft_map.py` | lists every MNET.DATA point the PXRF logic uses -> `PXRF_ProSoft_Modicon_Map.csv` |
| 2 | `link.py` | matches each point to a PET11210 address by name, with a confidence -> `PXRF_Link_BestMatch.csv` |
| 3 | `merge.py` | adds `Mod_Coil/Mod_DI/Mod_IR/Mod_HR`, program `PET11210` in periodic task `Modicon_984` (50 ms) and routine `Modicon_Link`; disables the ProSoft AOI (MODICON_COMMS rung 0, `AFI()`) -> `Modicon_Link_Review.csv` |
| 4 | `prune.py safe` | removes converted rungs whose results nothing uses -> `PET11210_Removed_Unused_Rungs.csv` |
| 5 | `direct.py` | removes the MNET.DATA middle man -> `PXRF_Direct_Changes.csv` |

### Step 4: unused logic removed (329 of 9,756 converted rungs)

A rung is removed only if nothing reads what it writes. "Nothing" means no other converted rung, no PXRF rung, no
block still to be rebuilt (MSTR / PID2), and none of the following:

* coils: every coil is kept, because without the 984 I/O map any coil could be a field output
* registers that have a descriptor in the printout: kept, because an HMI or another PLC may read them

What went: 160 timer and counter accumulator copies into registers nothing reads, unused edge detectors and dead
math, plus 30 timer and counter tags left orphaned. A stricter cut (keep only what feeds the PXRF) would remove 35%,
but it would also delete logic that drives the Modicon's field outputs. Rerun `prune.py <file> link` to see that
number. Once the I/O map is known, more can go safely.

### Step 5: middle man removed

* **Modicon -> PXRF:** every PXRF rung or alias tag that read `MNET.DATA.ReadData` now reads the Modicon tag itself
  (e.g. `XIC(Mod_Coil[11303])OTE(HTST1_RAWTANKCLEANING[0].0)`). The old Modicon_Link fill rung is deleted. The only
  exception is the disabled `COP(MNET.DATA.ReadData[100],SUPPLYTKSETUPFILE[3,1],10)`: COP copies bytes, so it still
  goes through ReadData.
* **PXRF -> Modicon:** a PXRF rung or branch that wrote `MNET.DATA.WriteData` now writes the Modicon coil or register
  directly, e.g. `XIC(Past_Tank_201.Bit[2].1) OTL(Mod_Coil[21031])` in the tank program. This happens in place
  because the tank tags are program-scoped. Alias tags into WriteData (AV133, PP109 ...) are now plain BOOL tags, and
  `Modicon_Link` drives the Modicon from them. The copies to the old ProSoft addresses (0080xx / 4093xx) are gone,
  because nothing in PET11210 reads them.
* Points with no match keep their PXRF rung and carry a `CHECK - NOT FOUND` comment. A read of such a point uses the
  old ProSoft address, so it is always 0 / OFF.

Every changed rung has a comment that starts with its confidence. Search the project for **CHECK**.

| Comment | Reads (Modicon -> PXRF) | Writes (PXRF -> Modicon) |
|---|---|---|
| `HIGH` | - | active |
| `CHECK - MEDIUM` | active | disabled with `AFI()` |
| `CHECK - LOW` | old address (0 / OFF), guess named in the comment | disabled with `AFI()` |
| `CHECK - NOT FOUND` | old address (0 / OFF) | goes nowhere |
| `CHECK - PET11210 logic also writes ...` | - | disabled: decide which side wins |

Counts (287 points): HIGH 25, MEDIUM 144, LOW 21, NOT FOUND 97. Among the writes, the tank level bits (`Bit[2].1/.2/.4`)
map to Modicon "STxxx LOW / AGIT-REF / HIGH LEVEL". The cooling solenoids map to "STxxx COOLING REQD". Both are
MEDIUM: check the polarity (the PXRF low bit means "level below LoLevel").

About the OTL writes: when the Modicon logic also drives the coil with an OTE, the PXRF rung ORs its request in with
OTL. The PET11210 rung clears it again on its next scan once the request drops.

Before running:
1. Open with File > Open, then check Controller Properties > Memory (the L63 has 8 MB).
2. Map the Modicon field I/O in `PET11210 / IO_Map` (still a placeholder).
3. Rebuild the 31 MSTR blocks and the PID2 loops (NOPs, see `../studio5000/PET11210_Review_List.csv`).
4. Work through every `CHECK` comment.
