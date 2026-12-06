# Remote protocol (KVM MCU ↔ AiP1617)

Captured on 2026-11-08 with a Rigol DS1104Z over USB (`scope/`). Scope
decoder settings: SPI, CLK = CH3, MOSI = CH1 (DIO), CS = CH2 (STB, active
low), LSB first, rising edge. Raw data: `captures/c00_existing.npz` and
`captures/keywatch1.jsonl` (180 s, buttons pushed in the sequence 1→2→3→4).

## Bus

| Line | Channel | Function |
|---|---|---|
| STB | CH2 | Frame strobe, active low. One command in each frame. |
| CLK | CH3 | Clock. The receiver latches the data on the rising edge. |
| DIO | CH1 | Data, LSB first. During the key read, the chip drives this line. |

The levels are 5 V. The KVM MCU uses bit-bang: approximately 3 us for each
bit (the bits come in pairs). One byte takes approximately 25 us in a write
and approximately 35 us in a read.

The chip on the remote board (UGREEN CM798-6034 V1) is an **AiP1617** in a
SOP16 package. It is equivalent to the Titan Micro TM1617. The commands, the
key-read format and the segment layout in the capture agree with the TM1617
datasheet (see "TM1617 datasheet"). Marking: `AiP1617 03DW345`. The cable
pads on the board have labels: GND, DIO, CLK, STB, VCC.

On the remote board, all three lines have pull-up resistors to VCC.
Measured on 2026-11-10 on the board without power, with the resistors
installed: VCC↔STB ≈ 2 kΩ, VCC↔CLK ≈ 2 kΩ, VCC↔DIO ≈ 1.6 kΩ. Parallel
circuits on the board can make the measured values lower than the
resistor values.

## Display update: every ~1 ms (median 994 us)

```
00          mode: 2 grids × 8 segments
  +82 us
8F          display ON, brightness 14/16 (maximum)
  +82 us
40          write to RAM, address auto-increment
  +38 us
C0 d0 d1    address 0x00, then d0 → 0x00, d1 → 0x01 (bytes 25 us apart)
```

The KVM writes only GRID1 (addresses 0x00–0x01). `d1` is always `00`.
The KVM does not write GRID2.

`d0` is the active port. One bit of four is set:

| d0 | Segment | Port |
|---|---|---|
| `10` | GRID1 SEG5 | 1 |
| `20` | GRID1 SEG6 | 2 |
| `40` | GRID1 SEG7 | 3 |
| `80` | GRID1 SEG8 | 4 |

## Key poll

```
42                 read key scan
  +81 us
k1 k2 k3 k4 k5     5 bytes from the chip, ~35 us apart
```

During the key phase, this sequence occurs every 356 us. Pushed buttons
(TM1617 6×1 matrix, line K1; only bytes k3–k5 have data):

| Button | KS | Byte | Mask | Example |
|---|---|---|---|---|
| 1 | KS5 | k3 | `01` | `42 00 00 01 00 00` |
| 2 | KS6 | k3 | `08` | `42 00 00 08 00 00` |
| 3 | KS7 | k4 | `01` | `42 00 00 00 01 00` |
| 4 | KS8 | k4 | `08` | `42 00 00 00 08 00` |

KS5–KS8 are the same pins as SEG5–SEG8. Each button connects to the same
line as its LED.

## Sequence and behavior

- The MCU changes between a "display" phase and a "keys" phase. Each phase
  is longer than 1.2 ms. In 155 random windows of 1.2 ms: 88 had display
  only, 55 had keys only, 12 had both. The exact phase length is not
  measured.
- The port changes **when you release** the button. While you hold the
  button, the old LED stays on.
- During a port change, `d0` can be `00` (all LEDs off). We saw this for
  approximately 0.5–1.5 s. This is not confirmed: we took a sample only
  every ~1 s, and the decoder makes errors (see below).

## Signal quality (at the KVM end of the cable)

The KVM MCU raises a line in three steps. First, it releases the line to
the pull-up of the remote. Then it pulls the line low for a short time.
Then it drives the line high. On the pull-up, the line rises with a time
constant of approximately 0.5 us (2 kΩ and 250–350 pF: cable, board,
probe). The low dip is 0.1–0.7 us on CLK and 0.5–1.1 us on DIO. Falls and
driven rises take nanoseconds. In a 1.2 ms window, a dip follows almost
each pull-up rise of CLK and DIO, and most rises of STB. There is also
ringing down to −1.5 V.

At the Pro Micro pins (after the 100 Ω resistors, with the pull-ups on the
Pro Micro side), these dips do not occur. See "Emulator on the Pro Micro".

The scope decoder loses one bit in 7–16% of the bytes: `8F→87`, `C0→40`,
`40→00`, `80→00`, sometimes `42→C2/02/82`. This has no effect on the KVM,
because the KVM writes all data again every millisecond. A sniffer must
compare more than one cycle.

The scope decoder operates correctly only at ≤ ~100–200 us/div. It decodes
the screen data, and at 0.5 ms/div its output is not correct. For long
windows, use `scope/rawdecode.py`. It decodes the raw memory. It agrees with
the scope on one 1.2 ms window. Its CLK dip filter (0.7 us) has a small
margin.

## TM1617 datasheet

- SOP16 package: 1 DIO, 2 CLK, 3 STB, 4 K1, 5 VDD, 6–11 SEG5/KS5–SEG10/KS10,
  12 SEG11, 13 SEG12/GRID7, 14 GND, 15 GRID2, 16 GRID1. Supply 5 V ± 10%.
- RAM byte 0x00: bits 4–7 = SEG5–SEG8. Byte 0x01: bits 0–3 = SEG9–SEG12.
- Key read: read 5 bytes maximum. Only bytes 3–5 have data. Bits 0 and 3 of
  byte 3 are KS5 and KS6. In byte 4, they are KS7 and KS8. In byte 5, they
  are KS9 and KS10. One key scan takes approximately 8 ms.
- The DIO output is an open drain (N-channel). It needs an external pull-up
  of 1–10 kΩ (10 kΩ recommended). The typical circuit has 10 kΩ pull-ups
  and 100 pF to ground on DIO, CLK and STB. The pull-ups on the remote board
  are stronger, approximately 2 kΩ (see "Bus").
- The chip changes DIO on the CLK fall: in 100 ns maximum to 0, and in
  300 ns maximum when it releases to 1 (15 pF, 10 kΩ). Read DIO on the rise.
  Between the read command and the first CLK fall, wait 1 us minimum. The
  CLK pulse is 400 ns minimum, the frequency is 1 MHz maximum. Input
  thresholds: 0.3 and 0.7 VDD.

Source: Titan Micro TM1617 datasheet (2012 edition). We did not read a
datasheet for the AiP1617. We think that it is equivalent because of the
part number and because the capture agrees with the TM1617 datasheet.

## How to control the KVM

Remove the remote. Connect a Pro Micro to the KVM in its place. The Pro
Micro operates as the AiP1617. Wiring: `wiring.md`.

- **Active port:** read the `C0 d0 d1` frames and use `d0`. Use `00` as
  "port change in progress or unknown".
- **Port change:** answer the `42` poll with five bytes that have the bit
  of the button, for 100–200 ms. Then answer with zeros. The port changes
  when the button is released.

## Emulator on the Pro Micro

Firmware: `firmware/kvm_remote/kvm_remote.ino`. Tested on 2026-12-06 on the
KVM: the firmware answers each poll with zeros (each poll has 40 clocks),
it reads the port correctly, and ports 1–4 change on command.

Timing at the Pro Micro pins (capture with command `x`, after the 100 Ω
resistors, pull-ups on the Pro Micro side): there are no dips on CLK.
Write: ~3 us for each bit (low 2.1 us, high 0.9 us). After the last clock,
STB rises after 49.7 us. Poll `42`: after the command, CLK stays high for
55.3 us. Then 40 clocks follow (low 2.4–3.0 us, high 1.3–2.1 us). A limit
of 52 us separates a poll from a write.

Push: release DIO for exactly one bit. If you also release the adjacent
bits (`k3 = 03` in place of `01`), the KVM ignores the push.

## Tools

```
uv run --with pyusb --with numpy python scope/watch.py          # one capture, decoder table
uv run --with pyusb --with numpy python scope/keywatch.py 180 captures/x.jsonl
uv run --with numpy python scope/rawdecode.py captures/c00_existing.npz
```

`scope/usbtmc.py` is a small USBTMC client on pyusb. pyvisa-py fails on the
binary replies of the Rigol. The script reads the decoder table with
`:ETAB1:DATA?`.
