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
