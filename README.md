# jetkvm-ugreen-control

Switch the ports of a UGREEN KVM switch from a [JetKVM](https://jetkvm.com).

The UGREEN KVM has a wired remote with four buttons and four LEDs
(remote board `UGREEN CM798-6034 V1`). This project removes the remote.
A 5 V Pro Micro (ATmega32U4) connects to the remote cable and operates as
the chip of the remote. The JetKVM sends commands to the Pro Micro through
its RJ-12 serial port.

You can then:

- select port 1, 2, 3 or 4 from the JetKVM serial console,
- read the active port (the Pro Micro reads the LED data from the KVM).

Tested KVM: UGREEN HDMI KVM Switch 4 in 1 Out, model 55397
([Amazon.de, ASIN B0GTPLMZBC](https://www.amazon.de/dp/B0GTPLMZBC)).
It has 4 HDMI inputs, 1 HDMI output, 4 USB 3.0 ports and a wired desktop
controller.

Status: operates on one KVM (December 2026). All key polls get an answer,
the active port is correct, and ports 1 to 4 change on command.

![Breadboard build: Pro Micro, level shifter and the remote cable](docs/img/breadboard.jpg)

## How it operates

The KVM and the remote use a 3-wire bus: STB, CLK and DIO (5 V). The chip on
the remote is an AiP1617, which is equivalent to the Titan Micro TM1617.

- About each millisecond, the KVM writes the LED data: `C0 d0 d1`.
  `d0` = `10`, `20`, `40` or `80` for port 1, 2, 3 or 4.
- In other intervals, the KVM sends the key poll `42`. Then it reads 5 bytes
  from the chip. A pushed button sets one bit:

  | Button | Bytes after `42` |
  |---|---|
  | 1 | `00 00 01 00 00` |
  | 2 | `00 00 08 00 00` |
  | 3 | `00 00 00 01 00` |
  | 4 | `00 00 00 08 00` |

  The KVM changes the port when you release the button.

The firmware answers each key poll with zeros. To push a button, it sends the
bit of that button for 150 ms. It sends only that bit: if the adjacent bits
are also 1, the KVM ignores the push.

More data: [docs/panel-protocol.md](docs/panel-protocol.md)
(protocol, timing, datasheet notes), [docs/wiring.md](docs/wiring.md)
(wiring and the reasons for each part).

## Parts

- Pro Micro, 5 V / 16 MHz (ATmega32U4). The Arduino IDE shows it as
  "Arduino Leonardo".
- BSS138 level shifter module (3.3 V ↔ 5 V), 2 channels or more.
- RJ-12 (6P6C) plug with cable, for the JetKVM serial port.
- Resistors: 3 × 100 Ω, 2 × 2.2 kΩ, 1 × 1.5 kΩ.

## Wiring

```
JetKVM RJ-12        BSS138            Pro Micro            Remote cable
4  3V3  ──────────> LV    HV  <────── VCC
3  TX   ──────────> LV1   HV1 ──────> RXI (D0)
2  RX   <────────── LV2   HV2 <────── TXO (D1)
1  GND  ─────────── GND   GND ─────── GND
5, 6    not connected                 RAW <─────────────── VCC (red)
                                      D3  <──[100 Ω]────── STB (yellow)
                                      D2  <──[100 Ω]────── CLK (green)
                                      D4  <──[100 Ω]─────> DIO (white)
                                      GND ──────────────── GND (black)

Pull-up resistors to the Pro Micro VCC pin (not RAW), on the Pro Micro side
of the 100 Ω resistors:
  D3 ──[2.2 kΩ]── VCC
  D2 ──[2.2 kΩ]── VCC
  D4 ──[1.5 kΩ]── VCC
```

- The wire colors are the colors of one remote cable. Before you solder,
  make sure that each wire goes to the correct pad. The pads on the remote
  board have labels: GND, DIO, CLK, STB, VCC.
- The KVM supplies the 5 V for the Pro Micro (cable VCC to RAW).
- The pull-up resistors replace the pull-up resistors of the remote board.
  The measured values on that board are approximately 2 kΩ (STB, CLK) and
  1.6 kΩ (DIO).
- Do not use series resistors larger than 150 Ω. When the KVM pulls a line
  low, the pull-up current goes through the series resistor.
- JetKVM pin 6 is VSYS (5 V). Do not connect it.

### Cautions

- **USB and a KVM that is off.** If USB is connected to the Pro Micro and the
  KVM is off, 5 V from USB goes to the KVM through RAW. Disconnect the red
  wire, or turn on the KVM, before you connect USB.
- **KVM with a Pro Micro that has no firmware.** Without an answer, DIO stays
  high. Then the KVM reads "all buttons pressed". Load the firmware before
  you connect the remote cable.
- **RX and TX.** Make sure that JetKVM TX goes to RXI. Use the
  `uart_test` sketch to do a check (see below).

## Load the firmware

With [arduino-cli](https://arduino.github.io/arduino-cli/):

```bash
arduino-cli core install arduino:avr
```

```bash
arduino-cli compile -b arduino:avr:leonardo firmware/kvm_remote
```

```bash
arduino-cli upload -b arduino:avr:leonardo -p /dev/cu.usbmodem1101 firmware/kvm_remote
```

Use your serial port in place of `/dev/cu.usbmodem1101`
(`arduino-cli board list` shows it). The release page also has a built
`kvm_remote.hex`.

## Use

In the JetKVM web interface, open the Serial Console extension and set
**9600 baud, 8 data bits, 1 stop bit, no parity**. Send one command on each
line:

| Command | Function | Reply |
|---|---|---|
| `1` … `4` | Push the button for that port | `press N`, then after 1.5 s `ok N` or `fail N port M` |
| `p` | Show the active port | `port N` (0 = all LEDs off, -1 = unknown) |
| `s` | Show the counters for diagnosis | `status port=… polls=… polls40=…` |
| `v` | Show the firmware version | `version 1.0.0` |
| `h<ms>` | Set the push time (30–2000 ms, default 150) | `status …` |
| `x<us>` | Capture one bus frame (diagnosis only) | sample list |

The firmware also sends `port N` each time the port changes, for example
when you push a button on the KVM.

The same commands operate on the USB serial port of the Pro Micro.

You can add a button for each port in the Serial Console settings. Use
**Add Button** and set the command of the button to `1`, `2`, `3` or `4`:

![JetKVM Serial Console settings with buttons for ports 1 to 4](docs/img/jetkvm-serial-console.png)

`x` stops the answers to the key polls for some milliseconds. Do not use it
many times in sequence on a KVM that operates.

### Diagnosis

In the `s` line:

- `polls` and `polls40` must be equal. Each key poll must have 40 clocks.
- `timeouts` must stay at 0.
- `led_ok` must increase. `led_bad` must stay at 0 or almost 0.

## Test the UART link first

`firmware/uart_test` tests the JetKVM ↔ Pro Micro link before you connect
the KVM. It does not touch the bus pins.

1. Load `uart_test`. Open the USB serial port of the Pro Micro.
2. Type text in the JetKVM serial console. The USB output shows which pin
   changes level: D0 is correct, D1 means that RX and TX are swapped.
3. Send `L` over USB. The Pro Micro sends `pm 0`, `pm 1`, … to the JetKVM
   and sends back each byte that it receives.

## Repository

| Path | Contents |
|---|---|
| `firmware/kvm_remote/` | Emulator firmware (Arduino sketch) |
| `firmware/uart_test/` | UART link test |
| `docs/` | Protocol and wiring notes |
| `scope/` | Python tools for a Rigol DS1000Z oscilloscope (USBTMC): capture and decode the bus |
| `captures/` | Raw bus captures used for the protocol analysis |

The scope tools run with [uv](https://docs.astral.sh/uv/):

```bash
uv run --with numpy python scope/rawdecode.py captures/c00_existing.npz
```

## License

MIT. See [LICENSE](LICENSE).
