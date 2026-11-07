AI-WATCH | TELEFONA KURULABILEN UYGULAMA
========================================

BU PAKET NE SUNAR?
- Android ve iPhone'da ana ekrana eklenebilen PWA uygulamasi.
- Uygulama acilisinda tam ekran, siyah/neon AI-WATCH arayuzu.
- Iki gozde canli saat; goz kirpma ve konusma animasyonu.
- Mikrofon ile soru sorma ve Turkce sesli yanit.
- Gercek OpenAI Responses API baglantisi.
- Sunucu tarafinda parola korumasi; API anahtari tarayiciya gonderilmez.
- Sohbet API'si servis worker tarafindan onbellege alinmaz.

ONEMLI: TELEFONDA CALISMASI ICIN HTTPS GEREKIR
Bilgisayardaki http://localhost:8000 adresi telefonda calismaz; telefondaki
localhost telefonun kendisidir. PWA kurulumu, service worker ve mikrofon icin
uygulama HTTPS adresinde yayinlanmalidir. Bu paket Render icin hazirlanmistir.

YAYINLAMA (Render + GitHub)
1. ZIP'i bilgisayara indirip klasore cikar.
2. GitHub'da yeni bir depo (repository) olustur. Tercihen Private sec.
3. Bu klasordeki DOSYALARI (klasorun kendisini degil, icindeki dosyalari) depoya yukle.
   render.yaml dosyasi depo ana dizininde bulunmalidir.
4. https://dashboard.render.com adresine gir.
5. New > Blueprint secenegine tikla ve GitHub deposunu bagla.
6. Render render.yaml dosyasini buldugunda ayarlari okuyacaktir.
7. Ilk kurulumda su iki gizli degiskenin degerini isteyecek:
   OPENAI_API_KEY           = AI-WATCH icin olusturdugun yeni OpenAI API anahtari
   AI_WATCH_ACCESS_PASSWORD = Telefonda uygulamaya girerken kullanacagin yeni parola
   Bu uygulama parolasini kendin belirle. RoboMinik parolasi/API anahtariyla ayni olmak zorunda degil.
8. AI_WATCH_SESSION_SECRET Render tarafindan rastgele uretilir. Buna dokunma.
9. Create/Apply/Deploy ile yayinlamayi baslat.
10. Deploy tamamlaninca Render'in verdigi https://...onrender.com adresini telefonda ac.
11. AI-WATCH uygulama parolasini gir. OpenAI anahtari telefonda sorulmaz.

ANDROID'E KURULUM
1. Telefonda Chrome ile Render HTTPS adresini ac.
2. Sayfa acildiktan sonra Chrome'un uc nokta menusu > Uygulamayi yukle
   (veya Ana ekrana ekle) secenegini sec.
3. AI-WATCH simgesi ana ekrana eklenir. Simgeye dokunarak bagimsiz uygulama
   penceresinde acabilirsin.

IPHONE / IPAD'E KURULUM
1. Safari ile Render HTTPS adresini ac.
2. Paylas simgesine dokun.
3. Ana Ekrana Ekle secenegini sec ve Ekle'ye bas.
4. Ana ekrandaki AI-WATCH simgesinden ac.

MIKROFON
- Ilk kullanimda mikrofon iznini ver.
- Android Chrome'da tarayici konusma tanima servisi destekleniyorsa dogrudan konus.
- Tarayici konusma tanima desteklemiyorsa soru yazma penceresi acilir.
- Sesli yanit, cihaz/tarayici Turkce metin-okuma sesini kullanir.

YEREL WINDOWS TESTI
- Mevcut BASLAT.bat dosyasi korunmustur. Yerel kullanimda API anahtari guvenli
  PowerShell girisinden alinir. Yerel modda uygulama parolasi zorunlu degildir.
- Eski sunucu aciksa once Ctrl+C ile durdur.
- BASLAT.bat dosyasina cift tikla.

GUVENLIK
- OPENAI_API_KEY hicbir HTML/JS dosyasina konmaz; Render Environment tarafinda tutulur.
- AI_WATCH_ACCESS_PASSWORD uygulama giris parolasidir. Uzun ve baska yerde kullanilmayan
  bir parola sec (en az 16 karakter tavsiye edilir).
- API anahtarini GitHub'a, kaynak koduna veya bu sohbete koyma.
- Kullanici/parola bilgilerini paylasma. Uygulamayi okul geneline acmadan once
  veri gizliligi, cocuklarin kullanimi ve kullanim kotasi icin ek politika belirle.

RENDER UCRETSIZ PLAN NOTU
Ucretsiz Render web servisleri 15 dakika gelen trafik olmazsa uykuya gecebilir;
sonraki acilista yeniden baslamasi yaklasik bir dakika surebilir. Deneme/kisisel
kullanim icin uygundur; kesintisiz kullanim garantisi vermez.

MODEL
Varsayilan model gpt-6-luna olarak ayarlanmistir. Projende erisim yoksa Render
Environment bolumundeki AI_WATCH_MODEL degerini erisimin olan bir modelle degistirip
servisi yeniden deploy et.
