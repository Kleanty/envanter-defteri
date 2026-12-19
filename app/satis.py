"""Fiş (çok kalemli satış), müşteri bakiyesi ve tahsilat. İş kuralları burada; sayfalar app.py'dedir.

Bir fiş = `sales` satırı + her kalem için `sale_lines` + her kalem için stok defterinde bir 'satis' hareketi.
Hepsi tek işlemde yazılır: bir kalemde stok yetmezse fişin tamamı geri alınır.
Fiyatlar KDV dahil birim fiyattır (kuruş). Servis fişi (plakalı) parçayı araca çıkarır; para tahsilatı servis tarafında
tutulmaz, fiş yine satış olarak raporlanır.
"""
import re

import stok

TURLER = ('tezgah', 'servis')
ODEMELER = ('pesin', 'veresiye')
TAHSILAT_YONTEMLERI = ('nakit', 'kart', 'havale')

SATIS_SEMA = [
    "ALTER TABLE sales ADD COLUMN kind TEXT NOT NULL DEFAULT 'tezgah'",
    "ALTER TABLE sales ADD COLUMN plate TEXT",
    "ALTER TABLE sales ADD COLUMN km INTEGER",
    "ALTER TABLE sales ADD COLUMN payment TEXT NOT NULL DEFAULT 'pesin'",
    "ALTER TABLE sales ADD COLUMN note TEXT",
    "ALTER TABLE sales ADD COLUMN sd_status TEXT",
    "ALTER TABLE sales ADD COLUMN sd_message TEXT",
    "ALTER TABLE sales ADD COLUMN sd_at TEXT",
    "ALTER TABLE sales ADD COLUMN sd_version INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE sale_lines ADD COLUMN movement_id INTEGER",
    "ALTER TABLE products ADD COLUMN price_usta INTEGER",          # KDV dahil; boşsa perakende fiyat geçerli
    "ALTER TABLE products ADD COLUMN price_toptan INTEGER",
    "ALTER TABLE customers ADD COLUMN tier TEXT NOT NULL DEFAULT 'perakende'",
]
SEVIYELER = (('perakende', 'Perakende'), ('usta', 'Usta'), ('toptan', 'Toptan'))

ODEME_SEMA = """CREATE TABLE IF NOT EXISTS payments(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  customer_id INTEGER NOT NULL REFERENCES customers(id),
  amount INTEGER NOT NULL CHECK(amount > 0),               -- kuruş; tahsilat bakiyeyi düşürür
  method TEXT NOT NULL DEFAULT 'nakit',
  note TEXT,
  status TEXT NOT NULL DEFAULT 'tamam' CHECK(status IN ('tamam','iptal')),
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')));
CREATE INDEX IF NOT EXISTS ix_pay_cust ON payments(customer_id);
CREATE INDEX IF NOT EXISTS ix_sales_cust ON sales(customer_id);
CREATE INDEX IF NOT EXISTS ix_sales_plate ON sales(plate);
"""


def gecis(c):
    """Eski veritabanına fiş alanlarını ekler (yalnız ekler; veri silinmez)."""
    kol = {r['name'] for r in c.execute('PRAGMA table_info(sales)')}
    if not kol:
        return
    for sorgu in SATIS_SEMA:
        tablo, ad = re.match(r'ALTER TABLE (\w+) ADD COLUMN (\w+)', sorgu).groups()
        mevcut = {r['name'] for r in c.execute('PRAGMA table_info(%s)' % tablo)}
        if ad not in mevcut:
            c.execute(sorgu)
    c.executescript(ODEME_SEMA)


def liste_fiyati(c, urun_id, seviye):
    """Ürünün müşteri seviyesine göre satış fiyatı (KDV dahil, kuruş); seviyede fiyat yoksa perakende."""
    p = c.execute('SELECT sell_price, price_usta, price_toptan FROM products WHERE id=?', (urun_id,)).fetchone()
    if not p:
        raise stok.StokHatasi('Ürün bulunamadı.')
    ozel = {'usta': p['price_usta'], 'toptan': p['price_toptan']}.get(seviye)
    return ozel if ozel is not None else p['sell_price']


def seviye_bul(c, tur, musteri_id):
    """Fişin fiyat listesi: servis fişinde ayardaki 'servis_liste', tezgâhta müşterinin seviyesi."""
    gecerli = {k for k, _ in SEVIYELER}
    if tur == 'servis':
        r = c.execute("SELECT value FROM settings WHERE key='servis_liste'").fetchone()
        return r['value'] if r and r['value'] in gecerli else 'perakende'
    if musteri_id:
        r = c.execute('SELECT tier FROM customers WHERE id=?', (musteri_id,)).fetchone()
        if r and r['tier'] in gecerli:
            return r['tier']
    return 'perakende'


def maliyet_alti_mi(c, urun_id, fiyat_kdvli):
    """KDV hariç satış fiyatı ortalama maliyetin altındaysa True (zararına satış uyarısı için)."""
    p = c.execute('SELECT avg_cost, tax_bp FROM products WHERE id=?', (urun_id,)).fetchone()
    if not p or not p['avg_cost']:
        return False
    return fiyat_kdvli * 10000 / (10000 + p['tax_bp']) < p['avg_cost']


def plaka_temizle(s):
    return re.sub(r'[\s\-.]', '', str(s or '')).upper().replace('İ', 'I')


def plaka_gecerli(s):
    """Türkiye plakası: 2 hane il + 1-3 harf + 2-4 rakam (örn. 34ABC123, 06A1234)."""
    return bool(re.fullmatch(r'(0[1-9]|[1-7]\d|8[01])[A-Z]{1,3}\d{2,4}', s))


def konum_dagit(c, urun_id, miktar):
    """Miktarı, stoğu en çok olan konumdan başlayarak konumlara böler: [(konum_id, miktar)].
    Stok yetmezse ve eksi stok kapalıysa StokYetersiz; açıksa kalan miktar ilk konuma yazılır."""
    var = c.execute('SELECT s.location_id, s.qty_milli FROM stock s JOIN locations l ON l.id=s.location_id '
                    'WHERE s.product_id=? AND s.qty_milli>0 AND l.active=1 ORDER BY s.qty_milli DESC, l.code',
                    (urun_id,)).fetchall()
    kalan, plan = miktar, []
    for r in var:
        al = min(kalan, r['qty_milli'])
        plan.append((r['location_id'], al))
        kalan -= al
        if kalan == 0:
            return plan
    ayar = c.execute("SELECT value FROM settings WHERE key='negatif_stok'").fetchone()
    if ayar and ayar['value'] == '1':
        if plan:
            plan[0] = (plan[0][0], plan[0][1] + kalan)
            return plan
        yer = c.execute("SELECT id FROM locations WHERE active=1 AND NOT EXISTS "
                        "(SELECT 1 FROM locations x WHERE x.parent_id=locations.id AND x.active=1) ORDER BY code").fetchone()
        if yer:
            return [(yer['id'], miktar)]
    toplam = sum(r['qty_milli'] for r in var)
    ad = c.execute('SELECT name FROM products WHERE id=?', (urun_id,)).fetchone()
    raise stok.StokYetersiz('Stok yetersiz: %s için %s var, %s isteniyor.' % (
        ad['name'] if ad else urun_id, stok.miktar_yaz(toplam), stok.miktar_yaz(miktar)))


def olustur(c, kullanici_id, satirlar, tur='tezgah', musteri_id=None, plaka=None, km=None, odeme='pesin',
            aciklama=None, anahtar=None):
    """satirlar: [(urun_id, miktar_milli, birim_fiyat_kurus_kdv_dahil)]. Fiş id'sini döndürür.
    Aynı anahtar ikinci kez gelirse mevcut fişin id'si döner (çift tıklama koruması)."""
    if anahtar:
        var = c.execute('SELECT id FROM sales WHERE request_key=?', (anahtar,)).fetchone()
        if var:
            return var['id']
    if tur not in TURLER:
        raise stok.StokHatasi('Fiş türü anlaşılamadı.')
    if odeme not in ODEMELER:
        raise stok.StokHatasi('Ödeme türü anlaşılamadı.')
    if not satirlar:
        raise stok.StokHatasi('Fişte ürün yok.')
    plaka = plaka_temizle(plaka)
    if tur == 'servis':
        if not plaka:
            raise stok.StokHatasi('Servis fişi için plaka gerekli.')
        odeme, musteri_id = 'pesin', None          # servis parçasının parası servis tarafında; cari borç doğmaz
    else:
        plaka = ''
        if odeme == 'veresiye' and not musteri_id:
            raise stok.StokHatasi('Veresiye satış için müşteri seçin.')
    if km is not None and not (isinstance(km, int) and 0 <= km <= 5_000_000):
        raise stok.StokHatasi('Kilometre anlaşılamadı.')
    if musteri_id and not c.execute('SELECT 1 FROM customers WHERE id=? AND active=1', (musteri_id,)).fetchone():
        raise stok.StokHatasi('Müşteri bulunamadı.')
    with stok.islem(c):
        toplam = vergi = 0
        hazir = []
        for urun_id, miktar, fiyat in satirlar:
            u = c.execute('SELECT id, name, tax_bp FROM products WHERE id=? AND active=1', (urun_id,)).fetchone()
            if not u:
                raise stok.StokHatasi('Ürün bulunamadı veya pasif.')
            if not isinstance(miktar, int) or miktar <= 0:
                raise stok.StokHatasi('%s: miktar geçersiz.' % u['name'])
            if not isinstance(fiyat, int) or fiyat < 0:
                raise stok.StokHatasi('%s: fiyat geçersiz.' % u['name'])
            tutar = (miktar * fiyat + 500) // 1000
            toplam += tutar
            vergi += tutar - (tutar * 10000 + (10000 + u['tax_bp']) // 2) // (10000 + u['tax_bp'])
            hazir.append((u, miktar, fiyat))
        sid = c.execute(
            "INSERT INTO sales(no,customer_id,status,total,tax_total,discount_total,request_key,created_by,kind,plate,km,payment,note) "
            "VALUES(?,?,?,?,?,0,?,?,?,?,?,?,?)",
            ('GECICI-%s' % (anahtar or id(satirlar)), musteri_id, 'tamam', toplam, vergi, anahtar, kullanici_id,
             tur, plaka or None, km, odeme, (aciklama or None))).lastrowid
        no = 'F%06d' % sid
        c.execute('UPDATE sales SET no=? WHERE id=?', (no, sid))
        for u, miktar, fiyat in hazir:
            for konum, parca in konum_dagit(c, u['id'], miktar):
                hid = stok._post(c, u['id'], konum, -parca, 'satis', kullanici_id,
                                 ('Fiş %s' % no) + ((' · %s' % plaka) if plaka else ''), 'sale', sid, fiyat=fiyat)
                c.execute('INSERT INTO sale_lines(sale_id,product_id,location_id,qty_milli,price,tax_bp,movement_id) '
                          'VALUES(?,?,?,?,?,?,?)', (sid, u['id'], konum, parca, fiyat, u['tax_bp'], hid))
    return sid


def iptal(c, sale_id, kullanici_id=None):
    """Fişi ters kayıtla iptal eder: her kalemin stoğu geri döner. Daha önce iptal edilmişse etkisiz."""
    with stok.islem(c):
        f = c.execute('SELECT id, status FROM sales WHERE id=?', (sale_id,)).fetchone()
        if not f:
            raise stok.StokHatasi('Fiş bulunamadı.')
        if f['status'] == 'iptal':
            return False
        for s in c.execute('SELECT movement_id FROM sale_lines WHERE sale_id=? ORDER BY id', (sale_id,)).fetchall():
            if s['movement_id']:
                stok.iptal(c, s["movement_id"], kullanici_id, "Fiş iptali")
        c.execute("UPDATE sales SET status='iptal' WHERE id=?", (sale_id,))
    return True


def bakiye(c, musteri_id):
    """Müşterinin bize borcu (kuruş): veresiye fişler − tahsilatlar. Eksi = alacaklı (fazla ödeme)."""
    borc = c.execute("SELECT COALESCE(SUM(total),0) t FROM sales WHERE customer_id=? AND payment='veresiye' AND status='tamam'",
                     (musteri_id,)).fetchone()['t']
    odenen = c.execute("SELECT COALESCE(SUM(amount),0) t FROM payments WHERE customer_id=? AND status='tamam'",
                       (musteri_id,)).fetchone()['t']
    return borc - odenen


def tahsilat_ekle(c, musteri_id, tutar, yontem='nakit', aciklama=None, kullanici_id=None):
    if not isinstance(tutar, int) or tutar <= 0:
        raise stok.StokHatasi('Tahsilat tutarı sıfırdan büyük olmalı.')
    if yontem not in TAHSILAT_YONTEMLERI:
        raise stok.StokHatasi('Ödeme yöntemi anlaşılamadı.')
    if not c.execute('SELECT 1 FROM customers WHERE id=?', (musteri_id,)).fetchone():
        raise stok.StokHatasi('Müşteri bulunamadı.')
    with stok.islem(c):
        return c.execute('INSERT INTO payments(customer_id,amount,method,note,created_by) VALUES(?,?,?,?,?)',
                         (musteri_id, tutar, yontem, aciklama or None, kullanici_id)).lastrowid


def tahsilat_iptal(c, odeme_id):
    with stok.islem(c):
        c.execute("UPDATE payments SET status='iptal' WHERE id=?", (odeme_id,))
