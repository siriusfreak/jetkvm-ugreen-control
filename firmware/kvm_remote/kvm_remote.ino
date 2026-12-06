// kvm_remote: UGREEN KVM wired-remote emulator for a 5 V Pro Micro.
//
// The board is an ATmega32U4 at 16 MHz. It replaces the chip of the wired
// remote (AiP1617, equivalent to TM1617). The KVM and the board use the
// STB/CLK/DIO bus. The board does these tasks:
//   - It answers each key poll (command 42) with zeros. Thus the KVM does
//     not read a released DIO line as "all buttons pressed".
//   - It "presses" a button on request. During the key poll, it releases
//     DIO for the key bit of that button.
//   - It reads the active port from the LED data (C0 d0 d1).
//
// Commands come from the JetKVM serial console (Serial1, 9600 8N1) or from
// USB serial. Send one command on each line:
//   1..4   Push the button for that port. The firmware holds it for 150 ms.
//   p      Send the active port.
//   s      Send the status line (counters for diagnosis).
//   v      Send the firmware version.
//   h<ms>  Set the hold time of a push (30..2000 ms, default 150).
//   x<us>  Capture one bus frame <us> after STB falls (diagnosis only).
// Replies, one on each line:
//   port N        The active port. 0 = all LEDs are off, -1 = unknown.
//                 The firmware also sends this line when the port changes.
//   press N       The push starts.
//   ok N          1.5 s after the push, the active port is N.
//   fail N port M 1.5 s after the push, the active port is M, not N.
//   err ...       The command is not correct or the firmware is busy.
//
// Wiring: see README.md. STB = D3 = PD0 (INT0), CLK = D2 = PD1,
// DIO = D4 = PD4. Each line has a 100 ohm series resistor and a pull-up
// resistor on the Pro Micro side.
// The firmware pulls DIO low or releases it. It never drives DIO high.

#include <avr/io.h>
#include <avr/interrupt.h>

#define FW_VERSION "1.0.0"

#define STB_B 0
#define CLK_B 1
#define DIO_B 4
#define US(x) ((uint16_t)((x) * 16))  // Timer1 counts at 16 MHz.

// Bus timing at the Pro Micro pins (measured 2026-12-06 with command x):
//   - Write frames: about 3 us for each bit (CLK low 2.1 us, high 0.9 us).
//     After the last clock, CLK stays high for 49.7 us. Then STB goes high.
//   - Key poll (42): after the command byte, CLK stays high for 55.3 us.
//     Then 40 read clocks follow (CLK low 2.4-3.0 us, high 1.3-2.1 us).
// Thus a CLK-high time of 52 us with STB low starts the read phase.
static const uint16_t GAP_READ = US(52);
static const uint16_t READ_TIMEOUT = US(300);

// Key bit (0..39) of each button. Buttons 1 and 2 are KS5 and KS6
// (byte 3, bits 0 and 3). Buttons 3 and 4 are KS7 and KS8 (byte 4).
// Release DIO for one bit only. The KVM ignores a push when
// adjacent bits are also 1 (for example, byte 3 = 03 instead of 01).
static const uint8_t KEY_BIT[4] = {16, 19, 24, 27};

static uint16_t holdMs = 150;

// ---- Data shared with the interrupt routine ----
static volatile uint8_t pressBit = 255;  // Key bit to send as 1. 255 = none.
static volatile uint32_t nFrames, nPolls, nPolls40, nTimeouts;
static volatile uint8_t wrReady, wrBits;  // Last long write frame for loop().
static volatile uint32_t wrAcc;

#define CLK_HI (PIND & _BV(CLK_B))
#define STB_HI (PIND & _BV(STB_B))
#define TIMER_HIT (TIFR1 & _BV(OCF1A))

// One bus frame. STB falls, and this routine runs until STB goes high.
// The loops are short because a CLK high time can be 0.9 us only.
ISR(INT0_vect) {
  uint32_t acc = 0;
  uint8_t bits = 0, falls = 0, p;
  const uint8_t pb = pressBit;

  OCR1A = TCNT1 + GAP_READ;
  TIFR1 = _BV(OCF1A);

  // Write phase: on each CLK rise, shift in DIO (LSB first).
  for (;;) {
    while (CLK_HI) {
      if (STB_HI) goto done;
      if (TIMER_HIT) goto readPhase;
    }
    while (!((p = PIND) & _BV(CLK_B))) {
      if (p & _BV(STB_B)) goto done;
    }
    acc >>= 1;
    if (p & _BV(DIO_B)) acc |= 0x80000000UL;
    if (bits < 32) bits++;
    OCR1A = TCNT1 + GAP_READ;
    TIFR1 = _BV(OCF1A);
  }

readPhase:
  // Read phase: the chip sets DIO on each CLK fall, and the KVM reads it.
  OCR1A = TCNT1 + READ_TIMEOUT;
  TIFR1 = _BV(OCF1A);
  while (falls < 48) {
    while (CLK_HI) {
      if (STB_HI || TIMER_HIT) goto readDone;
    }
    if (falls++ == pb)
      DDRD &= ~_BV(DIO_B);  // Release DIO: the KVM reads 1.
    else
      DDRD |= _BV(DIO_B);   // Pull DIO low: the KVM reads 0.
    while (!CLK_HI) {
      if (STB_HI || TIMER_HIT) goto readDone;
    }
  }
  while (!STB_HI && !TIMER_HIT) {}
readDone:
  DDRD &= ~_BV(DIO_B);
  nPolls++;
  if (falls == 40) nPolls40++;
  if (TIMER_HIT) nTimeouts++;
done:
  nFrames++;
  if (!wrReady && bits >= 16) {
    wrAcc = acc >> (32 - bits);
    wrBits = bits;
    wrReady = 1;
  }
}

// ---- Active port ----
static int8_t port = -1;  // -1 = unknown, 0 = all LEDs off, 1..4 = port.
static int8_t candidate = -2;
static uint8_t candCount;
static uint32_t ledOk, ledBad;

static int8_t portFromD0(uint8_t d0) {
  switch (d0) {
    case 0x00: return 0;
    case 0x10: return 1;
    case 0x20: return 2;
    case 0x40: return 3;
    case 0x80: return 4;
  }
  return -1;
}

static void sayPort(Print &o) {
  o.print(F("port ")); o.print(port); o.print(F("\r\n"));
}

// Examine the last long write frame. The LED frame is C0 d0 d1 (24 bits).
// The port changes only after 5 frames in sequence show the same value.
static void checkLedFrame() {
  if (!wrReady) return;
  uint8_t n = wrBits;
  uint32_t v = wrAcc;
  wrReady = 0;
  // The interrupt routine can start late and miss the first bits.
  // C0 starts with six zero bits, so add these zeros again.
  if (n >= 18 && n < 24) { v <<= 24 - n; n = 24; }
  if (n != 24 || (v & 0xFF) != 0xC0) { ledBad++; return; }
  uint8_t d0 = v >> 8, d1 = v >> 16;
  int8_t pp = d1 == 0 ? portFromD0(d0) : -1;
  if (pp < 0) { ledBad++; return; }
  ledOk++;
  if (pp == candidate) {
    if (candCount < 255) candCount++;
  } else {
    candidate = pp;
    candCount = 1;
  }
  if (candCount >= 5 && port != candidate) {
    port = candidate;
    sayPort(Serial1);
    sayPort(Serial);
  }
}

// ---- Commands ----
static char bufUsb[16], bufUart[16];
static uint8_t nUsb, nUart;
static uint8_t pressBtn;
static unsigned long pressUntil, checkAt;
static Print *pressFrom = nullptr;

static void status(Print &o) {
  o.print(F("status port=")); o.print(port);
  o.print(F(" frames=")); o.print(nFrames);
  o.print(F(" polls=")); o.print(nPolls);
  o.print(F(" polls40=")); o.print(nPolls40);
  o.print(F(" timeouts=")); o.print(nTimeouts);
  o.print(F(" led_ok=")); o.print(ledOk);
  o.print(F(" led_bad=")); o.print(ledBad);
  o.print(F(" hold=")); o.print(holdMs);
  o.print(F("\r\n"));
}

static void capture(Print &o, uint16_t delayUs);

static void command(char *s, Print &o) {
  while (*s == ' ') s++;
  if (!*s) return;
  char c = s[0];
  long v = atol(s + 1);
  if (c >= '1' && c <= '4' && !s[1]) {
    if (pressBit != 255 || checkAt) { o.print(F("err busy\r\n")); return; }
    pressBtn = c - '0';
    pressFrom = &o;
    pressUntil = millis() + holdMs;
    pressBit = KEY_BIT[pressBtn - 1];
    o.print(F("press ")); o.print(pressBtn); o.print(F("\r\n"));
  } else if (c == 'p' && !s[1]) {
    sayPort(o);
  } else if (c == 's' && !s[1]) {
    status(o);
  } else if (c == 'v' && !s[1]) {
    o.print(F("version " FW_VERSION "\r\n"));
  } else if (c == 'h' && v >= 30 && v <= 2000) {
    holdMs = v;
    status(o);
  } else if (c == 'x') {
    capture(o, s[1] ? (uint16_t)v : 0);
  } else {
    o.print(F("err commands: 1-4 p s v h<ms> x<us>\r\n"));
  }
}

// Command x<us>: capture one bus frame, for diagnosis only.
// The routine waits for STB to fall, then waits <us> more. Then it reads
// PIND every 3 clock cycles (each 16th interval is 6 cycles). Sample i is at
// 0.1875 us * (i + i/16). The output shows each change: "sample S C D".
// CAUTION: The key polls get no answer during the capture (up to some ms).
// Do not use this command many times in sequence on a KVM that operates.
#define NCAP 1088
static uint8_t cap[NCAP];

static void capture(Print &o, uint16_t delayUs) {
  EIMSK &= ~_BV(INT0);
  noInterrupts();
  uint32_t guard = 0;
  uint8_t ok = 1;
  while (!(PIND & _BV(STB_B))) if (++guard > 3000000UL) { ok = 0; break; }
  while (ok && (PIND & _BV(STB_B))) if (++guard > 6000000UL) { ok = 0; break; }
  if (ok) {
    uint16_t t0 = TCNT1, d = delayUs * 16;
    while ((uint16_t)(TCNT1 - t0) < d) {}
    uint8_t *ptr = cap;
    uint8_t cnt = NCAP / 16;
    asm volatile(
        "1:\n"
        ".rept 16\n"
        "in __tmp_reg__, %[pin]\n"
        "st %a[p]+, __tmp_reg__\n"
        ".endr\n"
        "dec %[c]\n"
        "brne 1b\n"
        : [p] "+e"(ptr), [c] "+r"(cnt)
        : [pin] "I"(_SFR_IO_ADDR(PIND))
        : "memory");
  }
  interrupts();
  EIFR = _BV(INTF0);
  EIMSK |= _BV(INT0);
  if (!ok) { o.print(F("err capture timeout\r\n")); return; }
  o.print(F("capture delay=")); o.print(delayUs); o.print(F(" (sample S C D)\r\n"));
  uint8_t prev = 0xFF;
  for (uint16_t i = 0; i < NCAP; i++) {
    uint8_t v = cap[i] & (_BV(STB_B) | _BV(CLK_B) | _BV(DIO_B));
    if (v != prev) {
      o.print(i); o.print(' ');
      o.print((v >> STB_B) & 1); o.print((v >> CLK_B) & 1); o.print((v >> DIO_B) & 1);
      o.print(F("\r\n"));
      prev = v;
    }
  }
  o.print(F("capture end\r\n"));
}

static void feed(Stream &in, char *buf, uint8_t &n) {
  while (in.available()) {
    char c = in.read();
    if (c == '\r' || c == '\n') {
      buf[n] = 0;
      command(buf, in);
      n = 0;
    } else if (n < 15) {
      buf[n++] = c;
    }
  }
}

void setup() {
  // Bus pins are inputs without internal pull-ups. The DIO output latch is 0.
  DDRD &= ~(_BV(STB_B) | _BV(CLK_B) | _BV(DIO_B));
  PORTD &= ~(_BV(STB_B) | _BV(CLK_B) | _BV(DIO_B));

  Serial.begin(115200);
  Serial1.begin(9600);

  TCCR1A = 0;
  TCCR1B = _BV(CS10);  // Timer1 counts at 16 MHz, no interrupts.
  TIMSK1 = 0;

  EICRA = (EICRA & ~(_BV(ISC01) | _BV(ISC00))) | _BV(ISC01);  // INT0 on STB fall.
  EIFR = _BV(INTF0);
  EIMSK |= _BV(INT0);
}

void loop() {
  feed(Serial, bufUsb, nUsb);
  feed(Serial1, bufUart, nUart);
  checkLedFrame();

  unsigned long now = millis();
  if (pressBit != 255 && (long)(now - pressUntil) >= 0) {
    pressBit = 255;  // The KVM changes the port when the button is released.
    checkAt = now + 1500;
  }
  if (checkAt && (long)(now - checkAt) >= 0) {
    checkAt = 0;
    Print &o = pressFrom ? *pressFrom : (Print &)Serial1;
    if (port == pressBtn) {
      o.print(F("ok ")); o.print(pressBtn);
    } else {
      o.print(F("fail ")); o.print(pressBtn); o.print(F(" port ")); o.print(port);
    }
    o.print(F("\r\n"));
  }
}
