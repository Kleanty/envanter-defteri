# Bulut (çok dükkânlı) kurulum

Tek sunucu, tek alan adı (örn. `envanterdefterim.com`). Her dükkân kendi adresinde (`firma.envanterdefterim.com`) ve **kendi ayrı veritabanında** çalışır.
Kayıt/ödeme/e-posta yoktur: dükkânları **sen** açarsın, geçici şifreyi dükkâna sen iletirsin.

> Durum: kod ve testler çalışıyor (dükkân yalıtımı, yönetim paneli, etiket köprüsü, yedek). **Docker/Caddy dosyaları bu ortamda çalıştırılamadı**
> (yalnız `docker compose config` sözdizimi denendi); gerçek sunucuda ilk kurulum denemesi gerekir. Let's Encrypt sertifikası, Bluetooth yazıcı ve
> gerçek telefonlar henüz denenmedi.

## 1. Gerekenler
- Bir sunucu (VPS): Ubuntu 22.04+, 1 GB RAM yeter, Docker + Docker Compose kurulu, 80 ve 443 portları açık.
- Alan adı. DNS'te iki kayıt, ikisi de sunucunun IP'sine: **`@`** (A) ve **`*`** (A, joker). Alt adresler için ayrıca alan adı alınmaz.

## 2. Kurulum
```
git clone/zip aç → cd envanter/bulut
cp .env.example .env        # BULUT_ALANADI ve ACME_EPOSTA'yı yaz
docker compose up -d --build
docker compose exec envanter python scripts/isletmeler.py yonetici      # yönetim paneli hesabın (şifre en az 8 karakter)
```
Panel: `https://envanterdefterim.com/yonetim/giris` (giriş yapmayana sayfa 404 görünür).
Sertifikaları Caddy kendisi alır/yeniler. Her yeni dükkânın ilk açılışı birkaç saniye sürebilir (sertifika alınır).
Let's Encrypt'in haftalık yeni sertifika sınırı vardır; çok sayıda dükkân açacaksan joker (wildcard) sertifikaya geçmek gerekir.

## 3. Dükkân açmak
Yönetim panelinde «Yeni dükkân aç» → ad (adres addan üretilir) → ekranda **geçici şifre** çıkar (bir kez gösterilir). Dükkâna adresi ve şifreyi sen iletirsin.
Dükkân ilk girişte kendi şifresini belirlemek zorundadır. Panelden: şifre sıfırla, dükkânı kapat/aç, köprü anahtarı üret.
Komut satırı karşılığı: `docker compose exec envanter python scripts/isletmeler.py liste | ac-yeni | sifre | kapat | ac | belirtec | sil`.
Not: adres (alt alan adı) QR etiketlerine yazılır; sonradan değiştirilirse eski etiketler çalışmaz.

## 4. Etiket yazdırma (köprü)
Yazıcı sunucuya takılamaz; tezgâhtaki bilgisayara bağlıdır. O bilgisayarda küçük bir program (köprü) buluta bağlanıp sıradaki etiketi alır, yazıcıya gönderir.
Bağlantıyı köprü başlatır; modemde port açmak gerekmez.
1. Dükkânın Ayarlar sayfasında yazıcı bağlantısı = «köprü», «Belirteç üret» (belirteç bir kez gösterilir; yönetim panelinden de üretilebilir).
2. Tezgâh bilgisayarına Envanter paketini kur (yerel kurulumla aynı paket), `ENVANTER.bat` → **16) Bulut etiket köprüsü kur**: adres + belirteç + yazıcı seçilir; bilgisayar açılınca köprü kendiliğinden başlar.
3. Etiket sayfasında «Yazdır» → kuyruğa girer, köprü bağlıysa birkaç saniyede basılır. Ayarlar'da köprünün bağlı olup olmadığı ve son hata görünür.
- Yazıcı türleri: Windows kuyruğu, USB (kimlik), **Bluetooth** (eşleştirince oluşan COM portu: `COM5` ya da `COM5@9600`), Linux aygıtı.
- Bluetooth notu: yazıcı klasik Bluetooth (SPP/seri) olmalıdır; yalnız BLE destekleyen modeller COM portu oluşturmaz. Seri port yazma yolu sahte portla denendi, gerçek Bluetooth yazıcıyla denenmedi.
- Köprü bilgisayarı kapalıysa etiketler kuyrukta bekler (7 gün saklanır).

## 5. Yedek
`yedek` servisi her gün tüm dükkânların ayrı yedeğini `bulut/veri/yedek/<adres>/` altına alır (30 gün saklanır, bütünlük denetimli).
**Aynı sunucuda yedek yetmez**: bu klasörü başka yere kopyala (rclone, rsync, sunucu sağlayıcısının anlık görüntüsü).
Geri yükleme (dükkân kapalıyken): yedek dosyasını `veri/isletmeler/<adres>/envanter.db` olarak kopyala.

## 6. Güncelleme
Yeni paketi aç, `docker compose up -d --build`. Eski veritabanları açılışta otomatik güncellenir (veri silinmez).

## 7. Güvenlik notları
- `envanter` konteyneri dışarı açılmaz; yalnız Caddy erişir (uygulama onun `X-Forwarded-*` başlıklarına güvenir). Portu `ports:` ile yayımlama.
- Giriş denemeleri sınırlıdır (5 hata/10 dk). Yönetim girişi de öyle.
- Platform yönetici şifresi `veri/yonetici.json` içinde özetlenmiş (hash) durur; dosyayı yedeklerken korunaklı tut.
- Bu bir ödeme/fatura sistemi değildir; kayıt kapalıdır (`BULUT_KAYIT_ACIK=0`).
