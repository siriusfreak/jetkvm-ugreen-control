# Wiring

The remote is removed. A Pro Micro (ATmega32U4, 5 V / 16 MHz) connects to
the remote cable in its place. The Pro Micro operates as the chip of the
remote, AiP1617 (equivalent to TM1617). It answers the key poll (`42`) and
reads the LED data (`C0 d0 d1`). The commands come from the JetKVM over the
UART, through a BSS138 level shifter. Protocol: `panel-protocol.md`.

```
JetKVM RJ-12        BSS138            Pro Micro            Remote cable
4  3V3  ──────────> LV    HV  <────── VCC
3  TX   ──────────> LV1   HV1 ──────> RXI (D0)
2  RX   <────────── LV2   HV2 <────── TXO (D1)
1  GND  ─────────── GND   GND ─────── GND
5, 6    not connected                 RAW <─────────────── VCC (5 V)
                                      D3  <──[100 Ω]────── STB
                                      D2  <──[100 Ω]────── CLK
                                      D4  <──[100 Ω]─────> DIO
                                      GND ──────────────── GND

Pull-ups to the Pro Micro VCC: 2.2 kΩ from D3 and from D2, 1.5 kΩ from D4.
```

## Remote cable

The cable pads on the remote board (UGREEN CM798-6034 V1) have labels. The
wire colors were checked against the pads on 2026-12-06.

| Pad | Wire color | Connect to |
|---|---|---|
| GND | black | Pro Micro GND |
| DIO | white | 100 Ω → D4 |
| CLK | green | 100 Ω → D2 |
| STB | yellow | 100 Ω → D3 |
| VCC | red | Pro Micro RAW |

## Connections

| From | To | Note |
|---|---|---|
| JetKVM 4 (3V3) | BSS138 LV | 3.3 V reference, some mA |
| JetKVM 3 (UART_TX) | BSS138 LV1 | |
| JetKVM 2 (UART_RX) | BSS138 LV2 | |
| JetKVM 1 (GND) | BSS138 GND | |
| JetKVM 5, 6 | — | 6 = VSYS 5 V, do not connect |
| BSS138 HV | Pro Micro VCC | 5 V reference |
| BSS138 HV1 | Pro Micro RXI (D0) | Serial1 RX |
| BSS138 HV2 | Pro Micro TXO (D1) | Serial1 TX |
| BSS138 GND | Pro Micro GND | |
| Cable VCC (5 V) | Pro Micro RAW | Power for all the circuit |
| Cable GND | Pro Micro GND | |
| Cable STB | 100 Ω → Pro Micro D3 | PD0 / INT0 |
| Cable CLK | 100 Ω → Pro Micro D2 | PD1 / INT1 |
| Cable DIO | 100 Ω → Pro Micro D4 | PD4, open drain |
| D3, D2 | 2.2 kΩ → Pro Micro VCC | STB and CLK pull-ups |
| D4 | 1.5 kΩ → Pro Micro VCC | DIO pull-up |

Parts: 6P6C plug with cable, BSS138 module, Pro Micro 5 V, 3 × 100 Ω,
2 × 2.2 kΩ, 1 × 1.5 kΩ.

## Reasons

- **D3, D2, D4** are PD0, PD1, PD4. They are on one port, thus the firmware
  reads all three lines with one instruction. D3 and D2 have external
  interrupts.
- **RAW, not VCC.** RAW is after the USB diode. Thus you can connect USB
  (firmware load, diagnosis) and the KVM power at the same time. If the KVM
  is off and USB is connected, 5 V from USB goes through RAW and the VCC
  wire into the KVM. For this time, disconnect the VCC wire.
- **Pull-ups of 2.2 kΩ and 1.5 kΩ to VCC** are the same as on the remote
  board. On that board, the resistance between VCC and the lines is
  approximately 2 kΩ (STB, CLK) and 1.6 kΩ (DIO), see "Measured". The KVM
  MCU releases the lines to these pull-ups. During the key read, DIO is an
  open drain. Without the pull-ups, the bus does not go high. The value
  sets the rise speed: in the capture, the time constant is approximately
  0.5 us. With the 10 kΩ of the datasheet typical circuit, it would be five
  times longer, and a CLK low can be as short as 0.9 us. Use 2–2.2 kΩ on
  STB and CLK and 1.5–2.2 kΩ on DIO.
- **100 Ω in series.** These resistors limit the current if the KVM and the
  Pro Micro drive DIO to different levels, and they decrease ringing. Do
  not use more than 150 Ω. When the KVM pulls a line low, the pull-up
  current goes through this resistor. The voltage at the Pro Micro pin is
  then 5 V × R / (R + 2.2 kΩ): 0.2 V with 100 Ω, 0.65 V with 330 Ω.
- **No 100 pF capacitors.** The datasheet typical circuit has 100 pF to
  ground on DIO, CLK and STB, against noise. This circuit does not have
  them: each one would add approximately 0.2 us to the rise of its line.
  On a PCB, add footprints for three capacitors (D2, D3, D4 → GND). Install
  them only if the firmware sees false clocks.
- **Level shifter on the UART only.** Do not use it on the remote bus. The
  bus is already 5 V, and the pull-ups and delays of the shifter would
  make the edges worse.
- The Pro Micro sets DIO to one of two states only: "pulled low" or
  "released". It never drives the line high.

## Measured

- **Pull-ups on the remote board** (2026-11-10, board without power,
  resistors installed): VCC↔STB ≈ 2 kΩ, VCC↔CLK ≈ 2 kΩ, VCC↔DIO ≈ 1.6 kΩ.
  Parallel circuits on the board can make the readings lower. Thus the
  resistors are not smaller than these values.
- **Edges in the capture** `captures/c00_existing.npz` agree with this
  measurement: the released lines rise with a time constant of
  approximately 0.5 us. This is 2 kΩ and 250–350 pF (cable, board, probe).

## Checks before you apply power

1. **RJ-12 cable.** Measure on the plug in the JetKVM: between contacts 1
   and 4 you must get 3.3 V, between 1 and 6 you must get 5 V. If you get
   the opposite, the cable is reversed (1↔6, 2↔5, 3↔4).
2. **5 V on the VCC wire** without load: 4.5–5.5 V.
3. **KVM behavior without the remote** (before you connect the board): make
   sure that the KVM does not change ports by itself. The pull-ups were on
   the remote. If the KVM has no pull-ups of its own, DIO floats without
   the remote.

## Verified and not verified

Built on a breadboard. It operates correctly (2026-12-06): the polls get an
answer, the port is read, and ports 1–4 change. Firmware:
`firmware/kvm_remote`.

- There are no false clocks at the Pro Micro pins. The CLK dips that the
  scope shows at the KVM end do not get through the 100 Ω resistors with
  the 2.2 kΩ pull-ups. The alternative with 47–100 kΩ pull-ups was not
  necessary.
- Pull-ups on the KVM board: not measured.
- KVM behavior while the board does not answer (boot, firmware load): not
  tested. With our pull-up, the KVM reads all ones on DIO, which means
  "all buttons pressed".
- We think that the AiP1617 is equivalent to the TM1617 because of the
  part number and because the capture agrees. We did not read a datasheet
  for the AiP1617.
