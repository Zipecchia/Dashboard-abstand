// Muting Institute - sketch Arduino SOLO conduttanza cutanea (GSR)
// Arduino Uno / Elegoo Uno R3
//
// Collegamenti (partitore di tensione):
//   D2  ---- striscia di alluminio 1
//   A1  ---- striscia di alluminio 2
//   A1  ---- resistenza 100k ---- resistenza 100k ---- GND     (in totale 200 kOhm)
//   (facoltativo) condensatore 100 nF tra A1 e GND per stabilizzare la lettura
//
// La pelle tra le due strisce fa da "seconda resistenza" del partitore:
// piu' la pelle suda, piu' conduce, piu' sale il valore letto su A1.
//
// Uscita seriale a 115200 baud, 20 righe al secondo:
//     G,<millisecondi>,<somma di 16 letture ADC>
// (il programma Python divide per 16 e calcola i microSiemens)
//
// TEST_PLOTTER = 1  -> stampa "GSR:<valore>" per Strumenti > Plotter seriale
// TEST_PLOTTER = 0  -> formato per muting.py (da usare nella sessione vera)

#define TEST_PLOTTER 0

const uint8_t  PIN_DRIVE = 2;     // alimenta la striscia 1
const uint8_t  PIN_READ  = A1;    // legge la striscia 2
const uint8_t  N_AVG     = 16;    // letture mediate per ogni campione
const uint16_t PERIOD_MS = 50;    // 20 campioni al secondo

unsigned long lastMs = 0;

void setup() {
  Serial.begin(115200);
  pinMode(PIN_DRIVE, OUTPUT);
  digitalWrite(PIN_DRIVE, HIGH);   // 5 V sulla striscia 1
}

void loop() {
  unsigned long now = millis();
  if (now - lastMs < PERIOD_MS) return;
  lastMs = now;

  analogRead(PIN_READ);            // lettura a vuoto: stabilizza il multiplexer
  unsigned long sum = 0;
  for (uint8_t i = 0; i < N_AVG; i++) sum += analogRead(PIN_READ);

#if TEST_PLOTTER
  Serial.print("GSR:");
  Serial.println(sum / (float)N_AVG);
#else
  Serial.print("G,");
  Serial.print(now);
  Serial.print(',');
  Serial.println(sum);
#endif
}
