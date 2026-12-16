"""Add-On Instructions that emulate Modicon 984 function blocks (Structured Text logic).

Every block AOI has the same interface so the generator can call them uniformly:
    MOD_xxx(Instance, Mem, K1, I1, K2, I2, K3, I3)
  Mem      InOut  Modicon_Memory (Coil / DI / IR / HR arrays, indexed by the Modicon address number)
  Kn, In   Input  node n (top, middle, bottom): kind 0 = constant (value in In), 1 = 0x, 2 = 1x,
                  3 = 3x, 4 = 4x; In = address number (e.g. 407266 -> K=4, I=7266)
  In1..3   Input  power into the top / middle / bottom input of the block (set by the rung before)
  Q1..3    Output power out of the top / middle / bottom output
The AOI is called unconditionally; In1 plays the role of the 984 top input, so a block that is
not enabled never writes to Modicon memory (an AOI output parameter would be copied every scan).

Register words are 0..65535 (16-bit, unsigned) stored in DINTs. Bit tables (0x/1x) used as words
follow the 984 convention: 16 consecutive bits per word, first bit = most significant bit.
Double-precision values for MU16/DV16 use low word first; for MULT/DIV (decimal) high part first.
"""

SIZES = {}   # filled in by the generator: NC, ND, NI, NH (array sizes)


def rd(k, i, n, out, t='x'):
    """ST: read word n of the table that starts at node (k, i) into out."""
    return f"""CASE {k} OF
  0: {out} := {i};
  1: {out} := 0; FOR b := 0 TO 15 DO {out} := {out} * 2; {t} := {i} + ({n}) * 16 + b;
       IF {t} > 0 AND {t} < {SIZES['NC']} THEN IF Mem.Coil[{t}] THEN {out} := {out} + 1; END_IF; ELSE Err := 1; END_IF; END_FOR;
  2: {out} := 0; FOR b := 0 TO 15 DO {out} := {out} * 2; {t} := {i} + ({n}) * 16 + b;
       IF {t} > 0 AND {t} < {SIZES['ND']} THEN IF Mem.DI[{t}] THEN {out} := {out} + 1; END_IF; ELSE Err := 1; END_IF; END_FOR;
  3: {t} := {i} + ({n}); IF {t} > 0 AND {t} < {SIZES['NI']} THEN {out} := Mem.IR[{t}]; ELSE {out} := 0; Err := 1; END_IF;
  4: {t} := {i} + ({n}); IF {t} > 0 AND {t} < {SIZES['NH']} THEN {out} := Mem.HR[{t}]; ELSE {out} := 0; Err := 1; END_IF;
END_CASE;
"""


def wr(k, i, n, val, t='x'):
    """ST: write val (wrapped to 16 bits) to word n of the table that starts at node (k, i)."""
    return f"""W := ({val}) MOD 65536; IF W < 0 THEN W := W + 65536; END_IF;
CASE {k} OF
  1: FOR b := 15 TO 0 BY -1 DO {t} := {i} + ({n}) * 16 + b;
       IF {t} > 0 AND {t} < {SIZES['NC']} THEN Mem.Coil[{t}] := (W MOD 2) = 1; ELSE Err := 1; END_IF; W := (W - (W MOD 2)) / 2; END_FOR;
  2: FOR b := 15 TO 0 BY -1 DO {t} := {i} + ({n}) * 16 + b;
       IF {t} > 0 AND {t} < {SIZES['ND']} THEN Mem.DI[{t}] := (W MOD 2) = 1; ELSE Err := 1; END_IF; W := (W - (W MOD 2)) / 2; END_FOR;
  3: {t} := {i} + ({n}); IF {t} > 0 AND {t} < {SIZES['NI']} THEN Mem.IR[{t}] := W; ELSE Err := 1; END_IF;
  4: {t} := {i} + ({n}); IF {t} > 0 AND {t} < {SIZES['NH']} THEN Mem.HR[{t}] := W; ELSE Err := 1; END_IF;
END_CASE;
"""


def idiv(a, b):
    """exact integer quotient for non-negative a, positive b (ST '/' rounding never involved)"""
    return f"(({a}) - (({a}) MOD ({b}))) / ({b})"


def S(*parts):
    return ''.join(parts)


def logic():
    """name -> (description, ST code, extra local tags {name: type}, review flag)"""
    A = {}
    A['ADD'] = ("984 ADD (decimal 0-9999): bottom := top + middle. Q1 = overflow (>9999).", S(
        "Q1 := 0; Q2 := 0; Q3 := 0;\nIF In1 THEN\n", rd('K1', 'I1', 0, 'VA'), rd('K2', 'I2', 0, 'VB'),
        "R := VA + VB; IF R > 9999 THEN Q1 := 1; R := R - 10000; END_IF;\n", wr('K3', 'I3', 0, 'R'), "END_IF;\n"), {}, '')
    A['SUB'] = ("984 SUB (decimal): bottom := |top - middle|. Q1 = top>middle, Q2 = equal, Q3 = top<middle.", S(
        "Q1 := 0; Q2 := 0; Q3 := 0;\nIF In1 THEN\n", rd('K1', 'I1', 0, 'VA'), rd('K2', 'I2', 0, 'VB'),
        "IF VA > VB THEN Q1 := 1; ELSIF VA = VB THEN Q2 := 1; ELSE Q3 := 1; END_IF;\nR := ABS(VA - VB);\n",
        wr('K3', 'I3', 0, 'R'), "END_IF;\n"), {}, '')
    A['MULT'] = ("984 MULT (decimal): bottom,bottom+1 := top * middle (high 4 digits, low 4 digits). Q1 = echo.", S(
        "Q1 := In1; Q2 := 0; Q3 := 0;\nIF In1 THEN\n", rd('K1', 'I1', 0, 'VA'), rd('K2', 'I2', 0, 'VB'),
        "R := VA * VB;\n", wr('K3', 'I3', 0, idiv('R', 10000)), wr('K3', 'I3', 1, 'R MOD 10000'), "END_IF;\n"), {}, '')
    A['DIV'] = ("984 DIV (decimal): top (register: 8 digits in top,top+1, high first) / middle -> bottom = quotient, "
                "bottom+1 = remainder. In2 ON = remainder as integer, OFF = as 4-digit fraction. Q1 = ok, Q2 = overflow (>9999), Q3 = divide by 0.", S(
        "Q1 := 0; Q2 := 0; Q3 := 0;\nIF In1 THEN\n",
        "IF K1 = 0 THEN VA := I1; ELSE\n", rd('K1', 'I1', 0, 'VH'), rd('K1', 'I1', 1, 'VL'), "VA := VH * 10000 + VL; END_IF;\n",
        rd('K2', 'I2', 0, 'VB'),
        "IF VB = 0 THEN Q3 := 1; ELSE\n  QT := ", idiv('VA', 'VB'), "; RM := VA MOD VB;\n",
        "  IF NOT In2 THEN RM := ", idiv('RM * 10000', 'VB'), "; END_IF;\n",
        "  IF QT > 9999 THEN Q2 := 1; ELSE Q1 := 1;\n", wr('K3', 'I3', 0, 'QT'), wr('K3', 'I3', 1, 'RM'),
        "  END_IF;\nEND_IF;\nEND_IF;\n"), {'VH': 'DINT', 'VL': 'DINT', 'QT': 'DINT', 'RM': 'DINT'}, 'remainder mode of middle input')
    A['AD16'] = ("984 AD16: bottom := top + middle (16-bit). Q1 = overflow (>65535).", S(
        "Q1 := 0; Q2 := 0; Q3 := 0;\nIF In1 THEN\n", rd('K1', 'I1', 0, 'VA'), rd('K2', 'I2', 0, 'VB'),
        "R := VA + VB; IF R > 65535 THEN Q1 := 1; END_IF;\n", wr('K3', 'I3', 0, 'R'), "END_IF;\n"), {}, '')
    A['SU16'] = ("984 SU16: bottom := top - middle (16-bit, wraps). Q1 = top>middle, Q2 = equal, Q3 = top<middle.", S(
        "Q1 := 0; Q2 := 0; Q3 := 0;\nIF In1 THEN\n", rd('K1', 'I1', 0, 'VA'), rd('K2', 'I2', 0, 'VB'),
        "IF VA > VB THEN Q1 := 1; ELSIF VA = VB THEN Q2 := 1; ELSE Q3 := 1; END_IF;\nR := VA - VB;\n",
        wr('K3', 'I3', 0, 'R'), "END_IF;\n"), {}, 'outputs/sign handling')
    A['MU16'] = ("984 MU16: bottom (low word), bottom+1 (high word) := top * middle (32-bit). Q1 = echo.", S(
        "Q1 := In1; Q2 := 0; Q3 := 0;\nIF In1 THEN\n", rd('K1', 'I1', 0, 'VA'), rd('K2', 'I2', 0, 'VB'),
        "PH := ", idiv('VA', 256), " * VB; PL := (VA MOD 256) * VB + (PH MOD 256) * 256;\n",
        wr('K3', 'I3', 0, 'PL MOD 65536'), wr('K3', 'I3', 1, f"{idiv('PH', 256)} + {idiv('PL', 65536)}"), "END_IF;\n"),
        {'PH': 'DINT', 'PL': 'DINT'}, 'word order of the 32-bit result')
    A['DV16'] = ("984 DV16: top (register: 32-bit in top (low), top+1 (high)) / middle -> bottom = quotient, bottom+1 = remainder. "
                 "In2 ON = remainder as integer, OFF = as fraction. Q1 = ok, Q2 = overflow, Q3 = divide by 0.", S(
        "Q1 := 0; Q2 := 0; Q3 := 0;\nIF In1 THEN\n",
        "IF K1 = 0 THEN VL := I1; VH := 0; ELSE\n", rd('K1', 'I1', 0, 'VL'), rd('K1', 'I1', 1, 'VH'), "END_IF;\n",
        rd('K2', 'I2', 0, 'VB'),
        "IF VB = 0 THEN Q3 := 1; ELSIF VH >= VB THEN Q2 := 1; ELSE\n",
        "  T1 := VH * 256 + ", idiv('VL', 256), "; QH := ", idiv('T1', 'VB'), "; T1 := (T1 MOD VB) * 256 + (VL MOD 256);\n",
        "  QT := QH * 256 + ", idiv('T1', 'VB'), "; RM := T1 MOD VB;\n",
        "  IF NOT In2 THEN RM := ", idiv('RM * 10000', 'VB'), "; END_IF;\n  Q1 := 1;\n",
        wr('K3', 'I3', 0, 'QT'), wr('K3', 'I3', 1, 'RM'), "END_IF;\nEND_IF;\n"),
        {'VH': 'DINT', 'VL': 'DINT', 'QT': 'DINT', 'QH': 'DINT', 'RM': 'DINT', 'T1': 'DINT'},
        'word order of the 32-bit dividend, remainder mode')

    def timer(unit):
        return (f"984 timer, {unit} ms per count. Top node = preset, bottom node = accumulator register. "
                "In1 = run, In2 = control (OFF resets the accumulator). Q1 = done (acc >= preset), Q2 = not done.", S(
            "RT.PRE := 2000000000; RT.TimerEnable := 1; RT.Reset := 0; TONR(RT);\n",
            "Dms := RT.ACC - LastAcc; LastAcc := RT.ACC;\n",
            "IF RT.ACC > 1000000000 THEN RT.Reset := 1; TONR(RT); RT.Reset := 0; LastAcc := 0; END_IF;\n",
            "IF Dms < 0 OR Dms > 60000 THEN Dms := 0; END_IF;\n",
            rd('K1', 'I1', 0, 'VA'), rd('K2', 'I2', 0, 'R'),
            "IF NOT In2 THEN R := 0; Frac := 0;\n",
            f"ELSIF In1 AND R < VA THEN Frac := Frac + Dms;\n  WHILE Frac >= {unit} AND R < VA DO R := R + 1; Frac := Frac - {unit}; END_WHILE;\n",
            "ELSE Frac := 0;\nEND_IF;\n",
            wr('K2', 'I2', 0, 'R'),
            "Q1 := R >= VA; Q2 := R < VA; Q3 := 0;\n"),
            {'RT': 'FBD_TIMER', 'Dms': 'DINT', 'LastAcc': 'DINT', 'Frac': 'DINT'}, '')
    A['T1.0'] = timer(1000)
    A['T0.1'] = timer(100)
    A['T.01'] = timer(10)
    A['UCTR'] = ("984 UCTR: top node = preset, bottom node = count register. In1 = count (OFF->ON), "
                 "In2 = control (OFF resets to 0). Q1 = count >= preset, Q2 = count < preset.", S(
        rd('K1', 'I1', 0, 'VA'), rd('K2', 'I2', 0, 'R'),
        "IF NOT In2 THEN R := 0; ELSIF In1 AND NOT LastIn AND R < 65535 THEN R := R + 1; END_IF;\nLastIn := In1;\n",
        wr('K2', 'I2', 0, 'R'), "Q1 := R >= VA; Q2 := R < VA; Q3 := 0;\n"), {'LastIn': 'BOOL'}, '')
    A['DCTR'] = ("984 DCTR: top node = preset, bottom node = count register. In1 = count down (OFF->ON), "
                 "In2 = control (OFF reloads the preset). Q1 = count reached 0, Q2 = count > 0.", S(
        rd('K1', 'I1', 0, 'VA'), rd('K2', 'I2', 0, 'R'),
        "IF NOT In2 THEN R := VA; ELSIF In1 AND NOT LastIn AND R > 0 THEN R := R - 1; END_IF;\nLastIn := In1;\n",
        wr('K2', 'I2', 0, 'R'), "Q1 := R <= 0; Q2 := R > 0; Q3 := 0;\n"), {'LastIn': 'BOOL'}, 'reset/preset behaviour')
    A['BLKM'] = ("984 BLKM: copy <bottom> words from the table at top to the table at middle. Q1 = echo.", S(
        "Q1 := In1; Q2 := 0; Q3 := 0;\nIF In1 THEN FOR N := 0 TO I3 - 1 DO\n", rd('K1', 'I1', 'N', 'R'), wr('K2', 'I2', 'N', 'R'),
        "END_FOR; END_IF;\n"), {'N': 'DINT'}, '')
    A['XOR'] = ("984 XOR: middle table := middle table XOR top table, <bottom> words. Q1 = echo.", S(
        "Q1 := In1; Q2 := 0; Q3 := 0;\nIF In1 THEN FOR N := 0 TO I3 - 1 DO\n", rd('K1', 'I1', 'N', 'VA'), rd('K2', 'I2', 'N', 'VB'),
        wr('K2', 'I2', 'N', 'VA XOR VB'), "END_FOR; END_IF;\n"), {'N': 'DINT'}, '')
    A['BLKT'] = ("984 BLKT: copy the <bottom>-word block at top into the table starting at middle+1, at offset "
                 "(pointer in middle) x length. In3 resets the pointer. Q1 = echo.", S(
        "Q1 := In1; Q2 := 0; Q3 := 0;\n", rd('K2', 'I2', 0, 'P'),
        "IF In3 THEN P := 0; ", wr('K2', 'I2', 0, 'P'), "END_IF;\n",
        "IF In1 THEN FOR N := 0 TO I3 - 1 DO\n", rd('K1', 'I1', 'N', 'R'), wr('K2', 'I2', '1 + P * I3 + N', 'R'),
        "END_FOR; END_IF;\n"), {'N': 'DINT', 'P': 'DINT'}, 'pointer handling')
    A['TBLK'] = ("984 TBLK: copy <bottom> words from the table at top, offset (pointer in middle) x length, into the block "
                 "starting at middle+1. In3 resets the pointer. Q1 = echo.", S(
        "Q1 := In1; Q2 := 0; Q3 := 0;\n", rd('K2', 'I2', 0, 'P'),
        "IF In3 THEN P := 0; ", wr('K2', 'I2', 0, 'P'), "END_IF;\n",
        "IF In1 THEN FOR N := 0 TO I3 - 1 DO\n", rd('K1', 'I1', 'P * I3 + N', 'R'), wr('K2', 'I2', '1 + N', 'R'),
        "END_FOR; END_IF;\n"), {'N': 'DINT', 'P': 'DINT'}, 'pointer handling')
    A['T->R'] = ("984 T->R: middle+1 := table(top)[pointer in middle]; pointer increments unless In2 (freeze); "
                 "In3 resets the pointer. Q1 = echo, Q2 = pointer = length, Q3 = error.", S(
        "Q1 := In1; Q2 := 0; Q3 := 0;\n", rd('K2', 'I2', 0, 'P'), "IF In3 THEN P := 0; END_IF;\n",
        "IF In1 THEN IF P < 0 OR P >= I3 THEN Q3 := 1; ELSE\n", rd('K1', 'I1', 'P', 'R'), wr('K2', 'I2', 1, 'R'),
        "  IF NOT In2 THEN P := P + 1; END_IF;\nEND_IF; END_IF;\n",
        "IF P >= I3 THEN Q2 := 1; END_IF;\n", wr('K2', 'I2', 0, 'P')), {'P': 'DINT'}, '')
    A['SRCH'] = ("984 SRCH: look for the value in middle+1 in the <bottom>-word table at top; pointer (middle) := "
                 "position found (1-based). In2 ON = continue after the last match. Q1 = echo, Q2 = found.", S(
        "Q1 := In1; Q2 := 0; Q3 := 0;\nIF In1 THEN\n", rd('K2', 'I2', 0, 'P'), rd('K2', 'I2', 1, 'VB'),
        "IF NOT In2 OR P < 0 OR P >= I3 THEN P := 0; END_IF;\nF := 0;\n",
        "FOR N := P TO I3 - 1 DO IF F = 0 THEN\n", rd('K1', 'I1', 'N', 'VA'), "IF VA = VB THEN F := N + 1; END_IF; END_IF; END_FOR;\n",
        "IF F > 0 THEN Q2 := 1; END_IF;\n", wr('K2', 'I2', 0, 'F'), "END_IF;\n"), {'N': 'DINT', 'P': 'DINT', 'F': 'DINT'}, '')
    bit = S("IF P < 1 OR P > I3 * 16 THEN Q3 := 1; ELSE\n  WN := ", idiv('P - 1', 16), "; BP := (P - 1) MOD 16;\n",
            "  M := 1; FOR N := 1 TO 15 - BP DO M := M * 2; END_FOR;\n", rd('K2', 'I2', 'WN', 'R'))
    A['MBIT'] = ("984 MBIT: bit (pointer in top, 1 = MSB of first word) of the matrix at middle: In2 ON sets, OFF clears; "
                 "In3 increments the pointer afterwards. Q1 = echo, Q2 = In2 echo, Q3 = error.", S(
        "Q1 := In1; Q2 := In2; Q3 := 0;\nIF In1 THEN\n", rd('K1', 'I1', 0, 'P'), bit,
        "  IF In2 THEN R := R OR M; ELSE R := R AND NOT M; END_IF;\n", wr('K2', 'I2', 'WN', 'R'),
        "  IF In3 AND K1 <> 0 THEN ", wr('K1', 'I1', 0, 'P + 1'), "END_IF;\nEND_IF;\nEND_IF;\n"),
        {'N': 'DINT', 'P': 'DINT', 'WN': 'DINT', 'BP': 'DINT', 'M': 'DINT'}, '')
    A['SENS'] = ("984 SENS: sense bit (pointer in top, 1 = MSB of first word) of the matrix at middle. "
                 "In2 increments the pointer, In3 resets it to 1. Q1 = bit state, Q2 = In2 echo, Q3 = error.", S(
        "Q1 := 0; Q2 := In2; Q3 := 0;\nIF In1 THEN\n", rd('K1', 'I1', 0, 'P'),
        "IF In3 AND K1 <> 0 THEN P := 1; ", wr('K1', 'I1', 0, 'P'), "END_IF;\n", bit,
        "  Q1 := (R AND M) <> 0;\n",
        "  IF In2 AND K1 <> 0 THEN ", wr('K1', 'I1', 0, 'P + 1'), "END_IF;\nEND_IF;\nEND_IF;\n"),
        {'N': 'DINT', 'P': 'DINT', 'WN': 'DINT', 'BP': 'DINT', 'M': 'DINT'}, '')
    A['NCBT'] = ("984 NCBT: Q1 = In1 AND bit (bottom node, 1 = MSB .. 16 = LSB) of the register at top is OFF.", S(
        "Q1 := 0; Q2 := 0; Q3 := 0;\nIF In1 THEN\n", rd('K1', 'I1', 0, 'R'), rd('K2', 'I2', 0, 'P'),
        "IF P < 1 OR P > 16 THEN Err := 1; ELSE M := 1; FOR N := 1 TO 16 - P DO M := M * 2; END_FOR;\n",
        "  Q1 := (R AND M) = 0; END_IF;\nEND_IF;\n"), {'N': 'DINT', 'P': 'DINT', 'M': 'DINT'}, '')
    A['NOBT'] = ("984 NOBT: Q1 = In1 AND bit (bottom node, 1 = MSB .. 16 = LSB) of the register at top is ON.",
                 A['NCBT'][1].replace('(R AND M) = 0', '(R AND M) <> 0'), A['NCBT'][2], '')
    for nm, what in (('CMPR', 'compare register tables'), ('EMTH', 'extended math'), ('FTOI', 'floating point to integer'),
                     ('PID2', 'PID loop'), ('MSTR', 'network communication (Modbus Plus / Ethernet)')):
        A[nm] = (f"984 {nm} ({what}) - NOT EMULATED. Placeholder: does nothing, Q1 = In1. "
                 "Rebuild with native Logix instructions; see the review list.",
                 "Q1 := In1; Q2 := 0; Q3 := 0;\n", {}, 'not emulated - manual rebuild')
    return A


def aoi_name(block):
    return 'MOD_' + {'T1.0': 'T1_0', 'T0.1': 'T0_1', 'T.01': 'T_01', 'T->R': 'TtoR'}.get(block, block)
