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

`PXRF_ProSoft_Modicon_Map.csv` lists all 200 points the PXRF logic uses, with the Modicon address each one reaches.

**Open issue:** none of these Modicon addresses appear in the PET11210 printout, either directly or inside a table
block. Either the PLC at 10.100.56.220 is not PET11210, or it is running a newer program than the printout.

## Merged project: `PET_PXRF_with_PET11210.L5X`

The newer Modicon program can't be uploaded, so the 200 ProSoft points were matched **by name**. The matcher
(`tools/link.py`) reads what each point does in the PXRF logic (the tag, tank or valve it feeds) and looks for that
name in the PET11210 descriptors. Then `tools/merge.py` builds one project:

* Everything in PET_PXRF is unchanged except **MODICON_COMMS rung 0**. That rung (the ProSoft AOI) is disabled with
  `AFI()` and carries a comment, so the card no longer overwrites `MNET.DATA.ReadData`.
* New controller tags hold the 984 memory: `Mod_Coil` (0x), `Mod_DI` (1x), `Mod_IR` (3x) and `Mod_HR` (4x).
* A new program `PET11210` holds every converted segment. It runs in a new **periodic task `Modicon_984`, 50 ms**.
* A new routine `PET11210 / Modicon_Link` runs after the segments and replaces the ProSoft card. It has one rung per
  point, and each comment starts with a tag you can search for:

| Rung comment starts with | Modicon -> PXRF (ReadData) | PXRF -> Modicon (WriteData) |
|---|---|---|
| `HIGH` | reads the matched address (active) | also drives the matched coil or register (active, "ADDED - VERIFY") |
| `CHECK - MEDIUM` | reads the matched address (active) | matched rung added but **disabled with AFI** |
| `CHECK - LOW` | guess shown in an AFI branch. Still reads the old address (0 / OFF) | matched rung disabled with AFI |
| `CHECK - NOT FOUND` | reads the old ProSoft address (always 0 / OFF) | only the old-address copy |
| `CHECK - PET11210 logic also writes ...` | - | disabled: the Modicon logic writes that register too, so decide which one wins |

Every WriteData point is also copied to the address the ProSoft card used (0080xx coils, 4093xx registers). If a
later program revision uses those addresses, the data is already there.

Counts: 19 HIGH, 65 MEDIUM, 21 LOW, 87 NOT FOUND, 7 conflicts (ST211-216 agitator speeds 400729-400736 and the OJ
water valve 400702 are computed by the Modicon logic). `Modicon_Link_Review.csv` is the checklist, one row per point.

Before running:
1. Open the file with File > Open (it is a whole project), then check Controller Properties > Memory: the L63 has 8 MB.
2. Map the Modicon field I/O in `PET11210 / IO_Map` (still a placeholder).
3. The 31 MSTR blocks (MB+ links to the other PLCs) and the PID2 blocks are NOPs: see `../studio5000/PET11210_Review_List.csv`.
4. Work through every `CHECK` rung in Modicon_Link.
