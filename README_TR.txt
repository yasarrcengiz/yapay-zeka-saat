AI-WATCH | Gercek yapay zeka baglantili prototip
================================================

OZELLIKLER
- Iki neon gozde canli dijital saat.
- Otomatik goz kirpma ve konusurken hareket eden agiz.
- Mikrofonla Turkce soru sorma (Chrome/Edge gibi destekleyen tarayicilarda).
- OpenAI Responses API ile gercek yapay zeka yanitlari.
- Son mesajlari sohbet baglami olarak kullanma.
- Yaniti cihazdaki Turkce metin-okuma sesiyle seslendirme.
- Tam ekran ve PWA ana ekrana ekleme altyapisi.
- API anahtari tarayiciya gonderilmez; yalnizca yerel Python sunucusunda kullanilir.

WINDOWS'TA ILK KURULUM
1. ZIP dosyasini bir klasore cikart.
2. Klasordeki BASLAT.bat dosyasina cift tikla.
3. PowerShell'de API anahtari giris alani acilir. Anahtari bu alana yaz/yapistir.
   Giris gizlidir; yazdiklarin ekranda gorunmez. Enter'a bas.
4. AI-WATCH tarayicida http://127.0.0.1:8000 adresinde acilir.
5. Python sunucusunun acik oldugu pencereyi kapatma. Durdurmak icin o pencerede CTRL+C kullan.

ONEMLI: ANAHTAR GUVENLIGI
- API anahtarini index.html dosyasina, JavaScript koduna veya bu sohbete yazma.
- Anahtar BASLAT.bat ile acilan guvenli giris alaninda alinir ve yalnizca calisan
  sunucu isleminin belleginde tutulur. Windows'a kalici olarak kaydedilmez.
- AI-WATCH anahtari RoboMinik anahtarindan ayri olmalidir.
- Anahtari yanlislikla paylastiysan OpenAI Platform'dan iptal edip yenisini olustur.

ESKI SUNUCU ACIKSA
Daha once PowerShell'de "py -m http.server 8000" komutuyla sunucu actiysan once o
pencereye tiklayip CTRL+C yap. Sonra BASLAT.bat dosyasini calistir. Ayni 8000 portunda
iki sunucu ayni anda calisamaz.

MODEL VE UCRET
- Varsayilan model: gpt-6-luna (maliyet odakli metin sohbeti).
- API kullanimi OpenAI Platform uzerinden ucretlendirilebilir. API anahtari sahibi,
  Platform'daki kullanim ve faturalandirma limitlerini takip etmelidir.
- Model veya proje erisimi nedeniyle hata alirsaniz server.py icindeki DEFAULT_MODEL
  ayari degistirilebilir. Model erisimi proje/hesap yetkilerine baglidir.

GUVENLIK VE GIZLILIK
- Sunucu varsayilan olarak yalnizca bu bilgisayarin 127.0.0.1 adresinde dinler.
- API isteginde store=false kullanilir; yine de ses tanima metni ve sorular yanit
  uretilmesi icin OpenAI API'ye gonderilir. Hassas veya kisisel bilgi soylemeyin.
- Bu prototip okul geneline veya internete acik paylasim icin hazirlanmis degildir.
  Telefon/tabletlerden uzaktan kullanim icin HTTPS'li, kimlik dogrulamali sunucu
  dagitimi ayri olarak yapilmalidir. API anahtari istemciye yerlestirilmemelidir.

SORUN GIDERME
- 401: API anahtari gecersiz, iptal edilmis veya yanlis proje anahtari olabilir.
- 429: API kullanim limiti, kota veya faturalandirma ayarlarini kontrol et.
- 400: Secili modelin API projesinde erisilebilir oldugunu kontrol et.
- Mikrofon: Chrome/Edge'de site mikrofon izni verilmeli. localhost guvenli baglamdir.
- Port hatasi: Once eski sunucuyu CTRL+C ile kapat.

DOSYALAR
- index.html: Arayuz ve tarayici tarafindaki etkileşim.
- server.py: Yerel web sunucusu ve OpenAI API koprusu.
- AI_WATCH_BASLAT.ps1: Anahtari gizli alir ve sunucuyu baslatir.
- BASLAT.bat: Tek tikla baslatma dosyasi.
