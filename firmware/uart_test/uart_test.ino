// uart_test: link test for the JetKVM <-> Pro Micro UART.
//
// Use this sketch before you connect the KVM. It does not touch the bus
// pins D2, D3 and D4. They stay inputs.
//
// Phase 1, "listen": D0 (RXI) and D1 (TXO) are inputs. The firmware does
// not drive them. Type text in the JetKVM serial console. The firmware
// counts the level changes on each pin and sends the counts to USB serial
// two times each second:
//   - Changes on D0: the wiring is correct.
//   - Changes on D1: RX and TX are swapped. Swap them with the power off.
// The firmware does not drive D1 in this phase. Thus swapped wires do not
// cause two outputs to operate against each other.
// A disconnected D0 also changes level (50 Hz mains noise). Thus the
// counts alone do not prove that the wiring is correct.
//
// Phase 2, "link": send 'L' over USB serial to start it. Serial1 runs at
// 9600 8N1. The firmware sends "pm <n>" each second and sends back each
// byte that it receives. It also shows the received bytes on USB serial.

static const unsigned long UART_BAUD = 9600;

static bool linkMode = false;
static uint8_t last0, last1;
static unsigned long edges0 = 0, edges1 = 0;
static unsigned long nextReport = 0, nextBeacon = 0, beaconCount = 0;

static void startLink() {
  linkMode = true;
  Serial.println(F("== link mode: Serial1 9600 8N1, beacon + echo"));
  Serial1.begin(UART_BAUD);
}

void setup() {
  pinMode(0, INPUT);
  pinMode(1, INPUT);
  last0 = digitalRead(0);
  last1 = digitalRead(1);
  Serial.begin(115200);  // USB CDC ignores the baud rate.
}

static void listen() {
  // Read the pins in a tight loop for 2 ms. A UART bit at 9600 baud is 104 us.
  unsigned long until = micros() + 2000;
  while ((long)(micros() - until) < 0) {
    uint8_t p = PIND;  // On the ATmega32U4, D0 = PD2 and D1 = PD3.
    uint8_t v0 = (p >> 2) & 1, v1 = (p >> 3) & 1;
    if (v0 != last0) { edges0++; last0 = v0; }
    if (v1 != last1) { edges1++; last1 = v1; }
  }
  unsigned long now = millis();
  if ((long)(now - nextReport) < 0) return;
  nextReport = now + 500;
  Serial.print(F("listen  D0(RXI)="));
  Serial.print(last0);
  Serial.print(F(" edges "));
  Serial.print(edges0);
  Serial.print(F("   D1(TXO)="));
  Serial.print(last1);
  Serial.print(F(" edges "));
  Serial.print(edges1);
  if (edges1 > 0) Serial.print(F("   << JetKVM TX is on D1: RX/TX SWAPPED"));
  Serial.println();
}

static void link() {
  unsigned long now = millis();
  if ((long)(now - nextBeacon) >= 0) {
    nextBeacon = now + 1000;
    Serial1.print(F("pm "));
    Serial1.print(beaconCount);
    Serial1.print(F("\r\n"));
    Serial.print(F("tx pm "));
    Serial.println(beaconCount);
    beaconCount++;
  }
  while (Serial1.available()) {
    uint8_t c = (uint8_t)Serial1.read();
    Serial1.write(c);
    if (c == '\r') Serial1.write('\n');
    Serial.print(F("rx "));
    if (c < 0x10) Serial.print('0');
    Serial.print(c, HEX);
    if (c >= 0x20 && c < 0x7f) { Serial.print(' '); Serial.print((char)c); }
    Serial.println();
  }
}

void loop() {
  while (Serial.available()) {
    int c = Serial.read();
    if (!linkMode && c == 'L') startLink();
    else if (linkMode) Serial1.write((uint8_t)c);
  }
  if (linkMode) link(); else listen();
}
