# Envanter kurulumu

## Windows (tezgâh bilgisayarı)
1. Zip'i boşluksuz bir klasöre çıkar (örn. `C:\Temp\envanter`).
2. XP-DT325B'nin sürücüsünü kur, USB ile tak, aç.
3. `ENVANTER.bat` dosyasına çift tıkla → **9) Kur / güncelle**. Sorular: yönetici adı/şifresi, etiket yazıcısının numarası.
   Kurulum `C:\Envanter` klasörüne kopyalar, Python'u (yoksa winget ile) kurar, açılışta otomatik başlatmayı, gece 02:00 yedeğini ve güvenlik duvarı iznini ayarlar, uykuyu kapatır.
4. Tarayıcıda `http://127.0.0.1:8000`. Telefondan: menü **11) Adres**'in gösterdiği adres. Aynı adresi uygulamada Ayarlar → «Sunucu adresi»ne yaz (QR bu adresi taşır).
5. Menü **8) Deneme etiketi bas** ile yazıcıyı dene. Kayıksa Ayarlar'dan «Sağa/Aşağı kaydır» değerlerini değiştir (8 nokta = 1 mm).

## Linux (Raspberry Pi / Ubuntu)
```bash
cd ~/Envanter           # zip'i buraya çıkar
bash install/kurulum.sh # sudo ile değil; sudo şifresi gerektiğinde sorulur
./envanter              # günlük menü
```
Yazıcı kimliği (USB `xxxx:yyyy`) kurulumda listeden seçilir ve `.env` içine `ETIKET_USB_ID` olarak yazılır; yalnız o cihaza izin veren udev kuralı kurulur.

## Günlük
| Ne | Windows | Linux |
|---|---|---|
| Menü | `ENVANTER.bat` | `./envanter` |
| Yedek | menü 4 | `./envanter yedek` |
| Geri yükle | menü 5 | `./envanter geri-yukle` |
| Yazıcı değiştir | menü 7 | `./envanter yazici` |

Yedekler `data/yedekler/` altındadır (30 gün + en az 10 adet). Birim adı `envanteryedek` olan USB bellek takılırsa yedek oraya da kopyalanır; `.env` içinde `YEDEK_KLASORU` ile ikinci bir klasör verilebilir.

## Telefondan kullanım
- Telefonda `/depo` sayfasını aç (ana ekrana ekle). Kamerayla QR/barkod okutulur, işlem yapılır.
- Kamera ve çevrimdışı çalışma yalnız **https** adreste açılır (düz `http://192.168...` adreste açılmaz; elle arama ve USB okuyucu yine çalışır).
- Depoda internet yoksa: telefon sayfayı ve ürün listesini bir kez internetliyken açmış olmalı. İşlemler telefonda bekler, ağ gelince kendiliğinden gönderilir.
- Telefon satışlarında fiyat sorulmaz; ürünün satış fiyatı yazılır.

## https (alan adı alındıktan sonra)
1. Alan adını Cloudflare'e ekle (DNS'i Cloudflare yönetsin). Cloudflare'de «Zone:DNS:Edit» + «Zone:Zone:Read» izinli bir API anahtarı oluştur.
2. Menüden «https sertifikası al» → alan adı ve anahtarı yaz. Sertifika alınır, `.env` yazılır, uygulama yeniden başlar.
3. Alan adının bu bilgisayarın yerel IP'sini göstermesi için Cloudflare DNS'te bir A kaydı ekle (bulut turuncu → gri/«yalnız DNS»). Bilgisayara router'dan sabit IP ver.
4. Yenileme otomatiktir (günde bir kontrol, 30 günden az kaldıysa yeniler, sunucu kendini yeniden açar).
Not: bu adımlar gerçek alan adıyla henüz denenmedi; ilk denemede hata çıkarsa `scripts/hata_raporu.py` çıktısını gönder.

## Raporlar, aktarma, sayım
- Daha fazla → Raporlar (yönetici): ciro, kâr, stok değeri, azalanlar, satılmayanlar.
- Daha fazla → Ürünleri dosyadan aktar (yönetici): Excel'den CSV. Önce kontrol edilir, onaylayınca yazılır.
- İşlem → Sayım yap: sayarken stok değişmez; yönetici onaylayınca fark düzeltilir.
- İşlem → Konum değiştir: ürünü bir konumdan diğerine taşır.
