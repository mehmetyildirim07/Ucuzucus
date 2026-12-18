# Ucuz Uçuş Avcısı

Gitmek istediğin şehrin ve kalkış şehrinin çevresindeki havalimanlarını otomatik bulup, seçtiğin tarihin ±14 gün çevresinde Google Flights'ı tarar ve en ucuz uçuşları listeler.

## Sunucuda çalıştırma
Docker ile: `docker build -t ucuzucus . && docker run -p 7860:7860 ucuzucus` → http://localhost:7860

Render'da: depodaki `render.yaml` ücretsiz bir web servisi tanımlar (Dockerfile ile kurulur).

Uçuş verisi Google Flights'tan, resmi olmayan [fli](https://github.com/punitarani/fli) kütüphanesiyle alınır. Havalimanı verisi: OurAirports ve OpenFlights.
