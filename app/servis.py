"""Servis Defteri köprüsü: servis fişindeki parçaları, Servis Defteri'nin kendi dış sistem API'siyle (POST /api/v1/is-emirleri)
plakadaki açık iş emrine bildirir. Servis Defteri'ne kod eklemek gerekmez; Envanter onun için 'muhasebe programı' gibi davranır.

Kurallar (Servis Defteri belgesinden):
- Eşleşme güvenli değilse (plaka kayıtsız, açık iş emri yok, km uyuşmuyor) kayıt kaybolmaz; ustanın 'Karar bekleyen' listesine düşer (HTTP 202).
- Aynı kayit_no tekrar gelirse çift kayıt olmaz; içerik değişmişse bağlı iş emri güncellenir. Bu yüzden her gönderimde kalemlerin TAM listesi gider.
- Düz http ile anahtar kabul edilmez (HTTPS_REQUIRED) — yalnız yerel ağda kullanılacaksa Servis Defteri .env'inde
  ENTEGRASYON_HTTPS_ZORUNLU=0 yapılır.
- 'yapilan_islem' ve 'durum' GÖNDERİLMEZ: ustanın yazdığı işlem metni ve iş emri durumu Envanter tarafından ezilmez.
Ağ hatası fişi engellemez: satış kaydedilir, gönderim durumu fişte görünür ve sonra yeniden gönderilebilir.
"""
import json
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

import satis
import stok

TR = timezone(timedelta(hours=3))
ZAMAN_ASIMI = 5          # saniye: tezgâhta satış beklemesin
UA = 'EnvanterDefteri/1.0'


def ayarlar(c):
    d = {r['key']: r['value'] for r in c.execute("SELECT key,value FROM settings WHERE key IN ('sd_adres','sd_anahtar')")}
    return (d.get('sd_adres') or '').strip().rstrip('/'), (d.get('sd_anahtar') or '').strip()


def hazir_mi(c):
    adres, anahtar = ayarlar(c)
    return bool(adres and anahtar)


def _istek(adres, yol, anahtar=None, govde=None):
    """(http_kodu, json_veya_None, hata_metni). Ağ hatasında kod 0."""
    veri = json.dumps(govde).encode('utf-8') if govde is not None else None
    r = urllib.request.Request(adres + yol, data=veri, method='POST' if govde is not None else 'GET')
    r.add_header('User-Agent', UA)
    r.add_header('Accept', 'application/json')
    if veri is not None:
        r.add_header('Content-Type', 'application/json')
    if anahtar:
        r.add_header('Authorization', 'Bearer ' + anahtar)
    try:
        with urllib.request.urlopen(r, timeout=ZAMAN_ASIMI) as y:
            kod, ham = y.status, y.read()
    except urllib.error.HTTPError as e:
        kod, ham = e.code, e.read()
    except (urllib.error.URLError, OSError, ValueError) as e:
        return 0, None, str(getattr(e, 'reason', e))[:200]
    try:
        return kod, json.loads(ham.decode('utf-8')), ''
    except ValueError:
        return kod, None, ham[:200].decode('utf-8', 'replace')


def baglanti_dene(c):
    """(ok, mesaj). Önce anahtarsız sağlık kontrolü, sonra anahtarı ?dene=1 ile (hiçbir şey yazılmaz) sınar."""
    adres, anahtar = ayarlar(c)
    if not adres:
        return False, 'Servis Defteri adresi girilmemiş.'
    kod, j, hata = _istek(adres, '/api/v1/saglik')
    if kod == 0:
        return False, 'Servis Defteri\'ne ulaşılamadı (%s). Adres ve ağ bağlantısını kontrol edin.' % hata
    if kod == 404:
        return False, 'Adres Servis Defteri\'ne benziyor ama API kapalı: Servis Defteri .env içinde ENTEGRASYON_API_ANAHTARI dolu olmalı.'
    if kod != 200 or not j or j.get('hizmet') != 'servis-defteri':
        return False, 'Bu adreste Servis Defteri yanıt vermiyor (HTTP %s).' % kod
    if not anahtar:
        return False, 'Servis Defteri\'ne ulaşıldı; API anahtarı girilmemiş.'
    kod, j, hata = _istek(adres, '/api/v1/is-emirleri?dene=1', anahtar, {'plaka': '34TST000'})
    if kod == 400 and j and j.get('kod') == 'HTTPS_REQUIRED':
        return False, ('Servis Defteri düz http ile anahtar kabul etmiyor. Yalnız yerel ağda kullanılacaksa onun .env dosyasına '
                       'ENTEGRASYON_HTTPS_ZORUNLU=0 yazıp yeniden başlatın; ya da https adresi kullanın.')
    if kod == 401:
        return False, 'API anahtarı Servis Defteri\'ndekiyle uyuşmuyor.'
    if kod in (200, 202):
        return True, 'Bağlantı tamam: Servis Defteri yanıt veriyor, anahtar geçerli.'
    return False, 'Beklenmeyen yanıt (HTTP %s): %s' % (kod, (j or {}).get('hata') or hata)


def _tl(kurus):
    """Servis Defteri bu alanları metin olarak saklar ve gösterir: '1.250,50 ₺'."""
    return '{:,.2f}'.format(kurus / 100).replace(',', 'X').replace('.', ',').replace('X', '.') + ' ₺'


def govde_olustur(c, sale_id):
    f = c.execute('SELECT * FROM sales WHERE id=?', (sale_id,)).fetchone()
    satirlar = c.execute(
        'SELECT p.name, p.sku, u.name birim, SUM(l.qty_milli) qty, l.price FROM sale_lines l '
        'JOIN products p ON p.id=l.product_id JOIN units u ON u.id=p.unit_id WHERE l.sale_id=? '
        'GROUP BY l.product_id, l.price ORDER BY MIN(l.id)', (sale_id,)).fetchall()
    kalemler = []
    for s in satirlar:
        tutar = (s['qty'] * s['price'] + 500) // 1000
        kalemler.append({'aciklama': '%s (%s)' % (s['name'], s['sku']), 'miktar': stok.miktar_yaz(s['qty']),
                         'birim': s['birim'], 'birim_fiyat': _tl(s['price']), 'tutar': _tl(tutar)})
    plaka = f['plate']
    iptal = f['status'] == 'iptal'
    govde = {'kayit_no': 'ENV-' + f['no'], 'plaka': plaka,
             'kalemler': [] if iptal else kalemler[:100],
             'belge_turu': 'parca_fisi', 'belge_durumu': 'iptal' if iptal else 'aktif',
             'belge_tarihi': datetime.now(TR).strftime('%Y-%m-%d'),
             'belge_surumu': f['sd_version'] + 1,
             'not': 'Envanter fişi %s%s' % (f['no'], ' iptal edildi' if iptal else '')}
    if f['km']:
        govde['km'] = f['km']
    if not satis.plaka_gecerli(plaka):
        govde['ozel_plaka'] = True
    return govde


def gonder(c, sale_id):
    """Fişi Servis Defteri'ne gönderir; sonucu fişe yazar. (durum, mesaj) döner. Asla istisna fırlatmaz."""
    f = c.execute('SELECT kind, plate FROM sales WHERE id=?', (sale_id,)).fetchone()
    if not f or f['kind'] != 'servis':
        return 'yok', ''
    adres, anahtar = ayarlar(c)
    if not (adres and anahtar):
        return _yaz(c, sale_id, 'ayarsiz', 'Servis Defteri bağlantısı kurulmamış (Ayarlar → Servis Defteri). Stok düştü; iş emrine bildirilmedi.', False)
    govde = govde_olustur(c, sale_id)
    kod, j, hata = _istek(adres, '/api/v1/is-emirleri', anahtar, govde)
    j = j or {}
    if kod == 0:
        return _yaz(c, sale_id, 'ulasilamadi', 'Servis Defteri\'ne ulaşılamadı: %s' % hata, False)
    if kod == 400 and j.get('kod') == 'HTTPS_REQUIRED':
        return _yaz(c, sale_id, 'hata', 'Servis Defteri düz http kabul etmiyor (ENTEGRASYON_HTTPS_ZORUNLU=0 gerekir).', False)
    if kod == 401:
        return _yaz(c, sale_id, 'hata', 'API anahtarı reddedildi.', False)
    if kod == 200 and j.get('eslesti', True) is not False:
        return _yaz(c, sale_id, 'eslesti', 'İş emrine işlendi.' if not j.get('tekrar') else 'Zaten işlenmişti.', True)
    if kod == 202:
        return _yaz(c, sale_id, 'beklemede', (j.get('neden') or 'Eşleşme için ustanın onayı bekleniyor.') +
                    ' Servis Defteri → Dış sistem → Karar bekleyen listesinde.', True)
    return _yaz(c, sale_id, 'hata', 'HTTP %s: %s' % (kod, j.get('hata') or hata or 'bilinmeyen hata'), False)


def _yaz(c, sale_id, durum, mesaj, surum_artir):
    with stok.islem(c):
        c.execute("UPDATE sales SET sd_status=?, sd_message=?, sd_at=strftime('%Y-%m-%dT%H:%M:%S','now'), "
                  "sd_version=sd_version+? WHERE id=?", (durum, mesaj[:300], 1 if surum_artir else 0, sale_id))
    return durum, mesaj


def bekleyenleri_gonder(c, en_cok=20):
    """Ulaşılamayan / hatalı / ayarsız kalan servis fişlerini yeniden dener."""
    ids = [r['id'] for r in c.execute(
        "SELECT id FROM sales WHERE kind='servis' AND sd_status IN ('ulasilamadi','hata','ayarsiz') ORDER BY id LIMIT ?", (en_cok,))]
    sonuc = {}
    for i in ids:
        d, _ = gonder(c, i)
        sonuc[d] = sonuc.get(d, 0) + 1
    return sonuc
