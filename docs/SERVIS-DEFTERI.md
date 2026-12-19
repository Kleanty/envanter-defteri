# Servis Defteri ile birlikte kullanım

Oto servis ve yedek parça tezgâhı aynı işyerindeyse iki program **ayrı ayrı çalışır, tek noktada konuşur**: Envanter'den *servise verilen parça*, Servis Defteri'ndeki ilgili **iş emrinin «Muhasebe belgeleri» bölümüne** düşer. Servis Defteri'nde hiçbir kod değişikliği gerekmez; Envanter, Servis Defteri'nin zaten var olan dış sistem API'sini (`POST /api/v1/is-emirleri`) kullanır.

| | Servis Defteri | Envanter Defteri |
|---|---|---|
| Ne tutar | Araç, müşteri, iş emri (para yok, bilinçli) | Ürün, stok, fiş, cari, sipariş |
| Varsayılan klasör / port | `C:\ServisDefteri` · 5000 | `C:\Envanter` · 8000 |
| Veritabanı, yedek, kullanıcı | ayrı | ayrı |

Aynı bilgisayarda yan yana kurulabilirler (klasör, port, zamanlanmış görev ve güvenlik duvarı kuralı adları farklıdır). Ayrı bilgisayarlarda da çalışır: tek şart Envanter'in Servis Defteri'nin adresine erişebilmesi.

## Akış

1. Tezgâhta **Satış → «Servise (araca)»** seçilir, parçalar barkodla okutulur, **plaka** (ve istenirse km) yazılır, «Parçaları ver».
2. Stok düşer, fiş kaydedilir. Hemen ardından Envanter, fişteki tüm kalemleri Servis Defteri'ne gönderir.
3. Servis Defteri plakadaki **açık iş emrini** bulur ve belgeyi oraya bağlar. Usta iş emrinde parçaları görür.
4. Fiş iptal edilirse stok geri döner ve Servis Defteri'ne **iptal belgesi** gider.

Servis Defteri'ndeki ustanın yazdığı «yapılan işlem» metni ve iş emri durumu Envanter tarafından **değiştirilmez**; yalnız belge bilgisi eklenir.

### Eşleşme olmazsa
Plaka Servis Defteri'nde kayıtlı değilse, açık iş emri yoksa ya da km uyuşmuyorsa kayıt kaybolmaz: Servis Defteri'nde **Karar bekleyen** listesine düşer, Envanter fişte «onay bekliyor» gösterir. Satış her durumda kaydedilir.

### Servis Defteri'ne ulaşılamazsa
Satış engellenmez. Fiş «bildirilemedi» işaretlenir; **Fişler → Yeniden dene** ile (veya fiş sayfasından) tekrar gönderilir. Aynı fiş iki kez gitse bile çift kayıt olmaz.

## Kurulum (bir kerelik)

1. **Servis Defteri** `.env` dosyasında `ENTEGRASYON_API_ANAHTARI` doldurulur (uzun rastgele bir metin) ve uygulama yeniden başlatılır.
2. Servis Defteri düz `http` ile anahtar **kabul etmez**. Yalnızca yerel ağda kullanacaksanız aynı dosyaya `ENTEGRASYON_HTTPS_ZORUNLU=0` yazın; internet üzerinden erişiyorsanız `https` adresi kullanın.
3. **Envanter → Daha fazla → Ayarlar → Servis Defteri bağlantısı**: adres (`http://127.0.0.1:5000` aynı bilgisayarda, ağda `http://192.168.1.20:5000`) ve anahtar yazılır, «Kaydet ve dene». Hata varsa ekran nedenini söyler.
4. Aynı yerde, servise verilen parçalar için hangi **fiyat listesinin** (perakende/usta/toptan) kullanılacağı seçilir.

## Yazıcı
İki program da **58×40 mm, 3 mm aralıklı** etiket kullanır (Envanter'in varsayılanı Servis Defteri'ne uyarlandı), yani **tek yazıcıya aynı rulo** ile ikisi de basabilir. Envanter'i daha önce 50×30 ile kurduysanız Ayarlar'dan etiket boyunu 58×40, aralığı 3 yapın ve yazıcıyı bir kez rulo ölçümüne (kalibrasyon) alın. Etiket tasarımı yüksekliğe göre QR ve barkodu büyütür; QR ve Code128 okunurluğu görüntü üzerinde doğrulandı, **gerçek yazıcıda baskı henüz denenmedi.**

## Denendi mi?
Envanter'den gerçek bir Servis Defteri uygulamasına (yüklenen 1.1.0 sürümü) karşı uçtan uca denendi: bağlantı testi, plakaya bağlanma ve kalemlerin iş emrinde görünmesi, kayıtsız plakada «Karar bekleyen», iptal belgesi, yanlış anahtar. **Henüz denenmedi:** iki programın aynı Windows bilgisayarda birlikte kurulumu ve ağ üzerindeki gerçek kullanım.
