# 📦 Envanter Defteri

**Küçük işletmeler için envanter ve yedek parça yönetimi: barkod/QR etiketi bas, telefonla okut, stoğu anında gör.**
Tezgâhtaki bir Windows bilgisayarda ya da Linux/Raspberry Pi'de çalışır; abonelik gerektirmez. İstenirse kendi sunucunda çok dükkânlı bulut olarak da çalıştırılır.

> ⚠️ **Lisans: yalnızca inceleme.** Bu depodaki kodu okuyabilirsin; çalıştırmak, kullanmak, kopyalamak veya dağıtmak için izin yoktur. Ayrıntı: [LICENSE](LICENSE).

> 🧪 **Durum: kullanıma hazır değil.** 188 otomatik test geçiyor ve akışlar tarayıcıda denendi; ancak gerçek etiket yazıcısı, Windows kurulum betikleri, Docker/Caddy ve gerçek telefonlarla deneme henüz yapılmadı (ayrıntı: [Neler denendi?](#neler-denendi)).

![Envanter Defteri – panel](docs/screenshots/02-panel.png)

---

## Ne işe yarar?

Yedek parça gibi çok kalemli stokta asıl dert **"şu parçadan kaç tane var, nerede?"** sorusudur. Envanter Defteri bunu az tıklamayla çözer:

- Ürüne **QR + barkodlu etiket** basılır (58×40 mm; Servis Defteri ile aynı rulo); etiket rafa/ürüne yapışır.
- Tezgâhta barkod okutucuyla, depoda **telefonun kamerasıyla** okutulur; giriş/çıkış birkaç dokunuşla yapılır.
- Her stok değişikliği silinmez bir **hareket defterine** yazılır; hata varsa işlem silinmez, **ters kayıtla iptal** edilir.
- Telefon **internet yokken de** çalışır; işlemler sıraya alınır, bağlantı gelince eşitlenir.

Tasarım ilkesi: **basit, hızlı, az tıklama.** Açık renkli, endüstriyel görünüm; gösterişli arayüz yok.

## Ekran görüntüleri

| | | |
|---|---|---|
| ![Panel](docs/screenshots/02-panel.png)<br>Panel: kritik stok ve son hareketler | ![Ürünler](docs/screenshots/03-urunler.png)<br>Ürün listesi ve arama | ![Ürün](docs/screenshots/04-urun.png)<br>Ürün kartı: konum, fiyat, kodlar |
| ![Stok çıkışı](docs/screenshots/05-stok-cikis.png)<br>Stok çıkışı (satış fiyatı KDV dahil) | ![Hareketler](docs/screenshots/06-hareketler.png)<br>Hareket defteri, ters kayıtla iptal | ![Rapor](docs/screenshots/07-rapor.png)<br>Rapor: ciro, kâr, stok değeri |
| ![Etiket](docs/screenshots/08-etiket.png)<br>Etiket önizleme | ![İçe aktar](docs/screenshots/09-ice-aktar.png)<br>CSV ile toplu ürün aktarma | ![Ayarlar](docs/screenshots/10-ayarlar.png)<br>Ayarlar: etiket, yazıcı, köprü |
| ![Telefon depo](docs/screenshots/11-telefon-depo.png)<br>Telefon: kamerayla okut, çevrimdışı sıra | ![Telefon ürünler](docs/screenshots/12-telefon-urunler.png)<br>Telefonda ürün listesi | ![Satış](docs/screenshots/13-satis-sepet.png)<br>Satış: barkodla sepet |
| ![Fişler](docs/screenshots/14-fisler.png)<br>Fişler ve Servis Defteri durumu | ![Servis fişi](docs/screenshots/15-servis-fisi.png)<br>Servise parça fişi (plaka) | ![Müşteri](docs/screenshots/16-musteri-cari.png)<br>Müşteri, bakiye, tahsilat |
| ![Araca göre](docs/screenshots/17-arac-uyumu.png)<br>Araca göre parça bul | ![Sipariş önerisi](docs/screenshots/18-siparis-oneri.png)<br>Kritik stoktan sipariş önerisi | |

Görüntüler örnek (uydurma) verilerle alındı.

## Özellikler

- **Ürün ve konum:** çoklu konum (depo/raf), ürün başına birden çok kod (sistem, üretici, OEM…), pasife alma.
- **Stok işlemleri:** giriş, satış, atölyede kullanım, fire, iade, tedarikçiye iade; **konumlar arası transfer**; **sayım** (fark onayıyla düzeltme).
- **Fiş (çok kalemli satış):** barkod okutarak sepet; tezgâh satışı (peşin/veresiye) veya **servise parça** (plakalı). Stok yetmezse **muadil** önerilir; usta/toptan **fiyat listeleri**; maliyetin altına satışta uyarı. Fiş tek işlemde yazılır, iptali stoğu geri getirir.
- **Müşteri ve veresiye (cari):** bakiye, tahsilat (nakit/kart/havale), müşteri başına fiyat listesi.
- **Muadil ve araç uyumu:** ürünler birbirinin muadili olarak bağlanır; marka/model/yıl ile **«araca göre parça bul»**.
- **Tedarikçi ve sipariş:** asgari stoğa inenlerden **sipariş önerisi** (yoldaki sipariş düşülür), tedarikçiye gönderilecek metin, **kısmi mal kabul** (alış fiyatı ortalama maliyete işler).
- **Servis Defteri köprüsü:** servise verilen parçalar plakadaki açık iş emrine otomatik bildirilir → [docs/SERVIS-DEFTERI.md](docs/SERVIS-DEFTERI.md).
- **Maliyet:** hareketli ağırlıklı ortalama; alış KDV hariç, satış KDV dahil. Eksiye düşme varsayılan kapalı.
- **Raporlar (yönetici):** ciro, maliyet, brüt kâr, ürün bazında özet, stok değeri, azalan/biten, 90 gündür satılmayanlar.
- **Etiket:** 58×40 mm (Servis Defteri ile ortak rulo; boyut Ayarlar'dan değişir), QR (kalıcı adres), Code128 barkod, Türkçe karakter; TSPL ile Xprinter XP-DT325B hedeflenir; yazıcı yoksa PNG/.prn indirilir.
- **Telefon (PWA, `/depo`):** uygulama içi kamera tarayıcı, çevrimdışı katalog ve işlem sırası. Kamera için https gerekir ([KURULUM](docs/KURULUM.md#telefondan-kullanım)).
- **CSV içe aktarma:** Türkçe başlıklar, UTF-8/Windows-1254, satır satır hata raporu.
- **Kullanıcılar:** yönetici/personel, zorunlu şifre değişimi, CSRF koruması, giriş denemesi sınırı.
- **Yedek:** günlük SQLite yedeği (bütünlük kontrollü), USB ve isteğe bağlı Google Drive; geri yükleme betiği.
- **Bulut sürümü:** tek sunucuda çok dükkân; her dükkân kendi alt alan adında (`firma.alanadin.com`) ve kendi veritabanında. Kayıt/ödeme/e-posta yok; yönetici dükkânı elle açar. Etiket, tezgâh bilgisayarındaki **köprü programı** ile yazdırılır. → [docs/KURULUM-BULUT.md](docs/KURULUM-BULUT.md)

## Üç sürüm, tek kod

| Sürüm | Nerede çalışır | Kurulum |
|---|---|---|
| Yerel – Windows | Tezgâh bilgisayarı (2–5 kullanıcı) | [docs/KURULUM.md](docs/KURULUM.md) — `ENVANTER.bat` menüsü, **9 = Kur** |
| Yerel – Linux | Raspberry Pi / Debian / Ubuntu | [docs/KURULUM.md](docs/KURULUM.md) — `bash install/kurulum.sh`, sonra `./envanter` |
| Bulut (çok dükkânlı) | Kendi sunucun (Docker + Caddy) | [docs/KURULUM-BULUT.md](docs/KURULUM-BULUT.md) |

## Hızlı başlangıç (geliştirme)

```bash
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
pip install -r requirements.txt -c constraints.txt
python scripts/calistir.py                              # http://127.0.0.1:8000
```

İlk açılışta yönetici hesabı oluşturulur. Ayarlar `.env` ile verilir ([`.env.example`](.env.example)).

```bash
pip install -r requirements-dev.txt
python -m unittest discover -s tests -v                 # 188 test
```

## Depo yapısı

```
app/            Flask uygulaması: app.py (çekirdek), stok.py, satis.py (fiş/cari), servis.py (Servis Defteri köprüsü),
                katalog.py (muadil/uyum), tedarik.py (sipariş), rotalar_*.py (sayfalar), etiket.py, yazici.py, bulut.py
  templates/    Yerel sürüm sayfaları      templates_bulut/  Bulut tanıtım/yönetim sayfaları
  static/       CSS, telefon uygulaması (depo.js, sw.js), zxing-wasm
scripts/        Çalıştırma, yedek, geri yükleme, etiket köprüsü, sertifika, dükkân yönetimi
install/        Windows (kur.ps1) ve Linux (kurulum.sh, systemd/udev örnekleri)
bulut/          Dockerfile, docker-compose.yml, Caddyfile
docs/           Kurulum kılavuzları ve ekran görüntüleri
tests/          188 birim/uçtan uca test
ENVANTER.bat    Windows menüsü        envanter   Linux menüsü
```

## Mimari kararlar

- **SQLite (WAL) + düz SQL**, ORM yok. Para kuruş, miktar binde bir, vergi baz puan olarak tamsayı tutulur; zamanlar UTC.
- **Hareket defteri yalnızca eklenir.** İptal, ters kayıttır; yinelenen istekler `request_key` ile engellenir.
- **QR kalıcı bir adres taşır** (`/P/<kod>`); etiket bir kez basılır, sunucu adresi değişmedikçe geçerli kalır.
- **Bulutta dükkân başına ayrı veritabanı**; Host başlığına göre yönlendirme. Veri karışması yapısal olarak zor.
- **Bulutta etiket köprüsü:** yazıcı dükkândadır; köprü programı buluttan iş kuyruğunu çeker (dışarıdan bağlantı açmak gerekmez).

## Neler denendi?

| Denendi | Denenmedi |
|---|---|
| Stok akışları, iptal, yedek/geri yükleme, etiket çıktısı (QR/barkod okunuyor), CSV aktarma, raporlar | **Gerçek yazıcıda baskı** (XP-DT325B, Bluetooth) |
| **Servis Defteri köprüsü gerçek SD 1.1.0 uygulamasına karşı** (eşleşme, bekleyen, iptal, yanlış anahtar) | **Aynı Windows PC'de iki programın birlikte kurulumu**, ağ üzerinden kullanım |
| Telefon çevrimdışı akışı (sahte kamerayla, Chromium) | **Gerçek telefonlarda** kamera ve QR |
| https (kendinden imzalı sertifika), dükkân yalıtımı, yönetim paneli, köprü (gerçek HTTP sunucusuyla), seri aktarım (sanal port) | **Windows betikleri** (`kur.ps1`, `ENVANTER.bat`, `KOPRU.bat`) |
| 20.000 üründe arama ≈ 55 ms | Docker/Caddy/Let's Encrypt, Cloudflare ile sertifika, Google Drive, systemd/udev |

## Teknoloji

Python 3.12–3.13 (Windows kurulumu 3.10+ kabul eder), Flask, waitress/cheroot, SQLite, segno, python-barcode, Pillow, zxing-wasm; bulutta Docker ve Caddy.

---

*Üçüncü taraf bileşenler (zxing-wasm, DejaVu yazı tipi) kendi lisansları altındadır.*
