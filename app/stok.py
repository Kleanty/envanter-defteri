"""Stok hareket hizmeti (Aşama 2 prototipi).

Stok miktarı yalnızca bu modüldeki fonksiyonlarla değişir. Her fonksiyon tek bir
BEGIN IMMEDIATE işleminde çalışır: hata olursa hiçbir şey yazılmaz.
Miktarlar binde bir birimdir (1 adet = 1000), paralar kuruştur.
"""
import os
import re
import sqlite3
import uuid
from contextlib import contextmanager

SEMA = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'schema.sql')
BARKOD_TURLERI = ('sistem', 'ean13', 'upc', 'barkod')

# Hareket türünün işareti: +1 artırır, -1 azaltır, 0 her iki yön.
ISARET = {'ilk_stok': 1, 'giris': 1, 'iade': 1, 'transfer_giris': 1,
          'satis': -1, 'alis_iadesi': -1, 'fire': -1, 'ic_kullanim': -1, 'transfer_cikis': -1,
          'sayim_farki': 0, 'duzeltme': 0, 'iptal': 0}


class StokHatasi(Exception):
    """Kullanıcıya olduğu gibi gösterilebilecek anlaşılır hata."""


class StokYetersiz(StokHatasi):
    pass


_TR = str.maketrans({'İ': 'i', 'I': 'i', 'ı': 'i', 'ç': 'c', 'Ç': 'c', 'ş': 's', 'Ş': 's',
                     'ğ': 'g', 'Ğ': 'g', 'ö': 'o', 'Ö': 'o', 'ü': 'u', 'Ü': 'u'})


def arama_norm(s):
    """Arama için: büyük/küçük harf ve Türkçe karakter farkı yok (ç=c, ı=i=İ ...)."""
    return str(s or '').translate(_TR).lower()


def baglan(yol):
    c = sqlite3.connect(yol, timeout=30, isolation_level=None)  # işlemi biz yönetiriz
    c.row_factory = sqlite3.Row
    c.create_function('arama_norm', 1, arama_norm, deterministic=True)
    c.execute('PRAGMA foreign_keys=ON')
    c.execute('PRAGMA journal_mode=WAL')
    return c


def kur(c):
    with open(SEMA, encoding='utf-8') as f:
        c.executescript(f.read())


YAZDIRMA_KUYRUGU = """CREATE TABLE IF NOT EXISTS print_jobs(
  id INTEGER PRIMARY KEY,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S','now')),
  title TEXT NOT NULL, payload BLOB NOT NULL,
  status TEXT NOT NULL DEFAULT 'bekliyor' CHECK(status IN ('bekliyor','alindi','basildi','hata')),
  claimed_at TEXT, done_at TEXT, message TEXT, user_id INTEGER REFERENCES users(id));"""


def gecis(c):
    """Eski veritabanlarını yeni şemaya getirir (yalnız sütun ekler; veri silinmez)."""
    c.executescript(YAZDIRMA_KUYRUGU)
    import katalog
    import satis
    satis.gecis(c)
    katalog.gecis(c)
    kolonlar = [r['name'] for r in c.execute('PRAGMA table_info(stock_movements)')]
    kul = [r['name'] for r in c.execute('PRAGMA table_info(users)')]
    if kul and 'must_change' not in kul:
        c.execute('ALTER TABLE users ADD COLUMN must_change INTEGER NOT NULL DEFAULT 0')
    if kolonlar and 'unit_price' not in kolonlar:
        c.execute('ALTER TABLE stock_movements ADD COLUMN unit_price INTEGER')


@contextmanager
def islem(c):
    """Tek işlem: dışarıda açık işlem varsa ona katılır, yoksa BEGIN IMMEDIATE açar."""
    if c.in_transaction:
        yield
        return
    c.execute('BEGIN IMMEDIATE')
    try:
        yield
    except BaseException:
        c.execute('ROLLBACK')
        raise
    c.execute('COMMIT')


# ------------------------------------------------------------------ kodlar
def norm(kod):
    """Taranan/yazılan kodu karşılaştırma biçimine çevirir (büyük harf, İ/ı → I, boşluk ve tire yok)."""
    s = str(kod or '').replace('İ', 'I').replace('ı', 'I').upper()
    return re.sub(r'[\s\-]', '', s)


def ean13_gecerli(kod):
    k = str(kod)
    if not re.fullmatch(r'\d{13}', k):
        return False
    toplam = sum(int(h) * (3 if i % 2 else 1) for i, h in enumerate(k[:12]))
    return (10 - toplam % 10) % 10 == int(k[12])


def miktar_yaz(m):
    if m % 1000 == 0:
        return str(m // 1000)
    return ('%.3f' % (m / 1000)).rstrip('0').replace('.', ',')


def urun_ekle(c, ad, sku=None, marka=None, alis=0, satis=0, min_milli=None, birim_id=1):
    """Ürünü açar; sistem kodunu (P + 7 hane, ürün kimliğinden) ve varsayılan SKU'yu üretir."""
    if not str(ad or '').strip():
        raise StokHatasi('Ürün adı boş olamaz.')
    with islem(c):
        gecici = '_' + uuid.uuid4().hex
        cur = c.execute('INSERT INTO products(sku,name,brand,buy_price,sell_price,min_milli,unit_id) '
                        'VALUES(?,?,?,?,?,?,?)', (gecici, ad.strip(), marka, alis, satis, min_milli, birim_id))
        pid = cur.lastrowid
        sistem = 'P%07d' % pid
        try:
            c.execute('UPDATE products SET sku=? WHERE id=?', (sku or sistem, pid))
        except sqlite3.IntegrityError:
            raise StokHatasi("Bu SKU zaten kullanılıyor: %s" % sku)
        c.execute("INSERT INTO product_codes(product_id,kind,code,code_norm) VALUES(?,?,?,?)",
                  (pid, 'sistem', sistem, norm(sistem)))
    return pid


def kod_ekle(c, urun_id, tur, kod):
    n = norm(kod)
    if not n:
        raise StokHatasi('Kod boş olamaz.')
    try:
        with islem(c):
            c.execute('INSERT INTO product_codes(product_id,kind,code,code_norm) VALUES(?,?,?,?)',
                      (urun_id, tur, str(kod).strip(), n))
    except sqlite3.IntegrityError:
        if tur in BARKOD_TURLERI:
            r = c.execute("SELECT p.name FROM product_codes k JOIN products p ON p.id=k.product_id "
                          "WHERE k.code_norm=? AND k.kind IN ('sistem','ean13','upc','barkod')", (n,)).fetchone()
            if r:
                raise StokHatasi("Bu barkod zaten '%s' ürününde kayıtlı." % r['name'])
        raise StokHatasi('Bu kod bu üründe zaten var.')


def konum_ekle(c, kod, tur, ust_id=None, ad=None):
    if ust_id is not None and c.execute('SELECT 1 FROM stock WHERE location_id=? AND qty_milli<>0',
                                        (ust_id,)).fetchone():
        raise StokHatasi('Bu konumda stok var; alt bölüm eklemeden önce stoğu başka konuma taşıyın.')
    try:
        with islem(c):
            return c.execute('INSERT INTO locations(parent_id,kind,code,name) VALUES(?,?,?,?)',
                             (ust_id, tur, kod, ad)).lastrowid
    except sqlite3.IntegrityError:
        raise StokHatasi('Bu konum kodu zaten var: %s' % kod)


def kod_coz(c, metin):
    """Okutulan/yazılan metni çözer: {'tur': 'urun'|'konum'|'yok', 'ids': [...]}.
    Sıra: sistem kodu (adres içinde olabilir), barkodlar, SKU, MPN/OEM/muadil."""
    m = str(metin or '').strip()
    # QR adresi: .../P/P0000001 → son parça
    if '/' in m:
        m = m.rstrip('/').rsplit('/', 1)[-1]
    n = norm(m)
    if not n:
        return {'tur': 'yok', 'ids': []}
    if re.fullmatch(r'L\d{7}', n):
        r = c.execute('SELECT id FROM locations WHERE id=?', (int(n[1:]),)).fetchone()
        return {'tur': 'konum', 'ids': [r['id']]} if r else {'tur': 'yok', 'ids': []}
    r = c.execute("SELECT product_id FROM product_codes WHERE code_norm=? "
                  "AND kind IN ('sistem','ean13','upc','barkod')", (n,)).fetchone()
    if r:
        return {'tur': 'urun', 'ids': [r['product_id']]}
    r = c.execute('SELECT id FROM products WHERE active=1 AND upper(replace(replace(sku,\' \',\'\'),\'-\',\'\'))=?',
                  (n,)).fetchone()
    if r:
        return {'tur': 'urun', 'ids': [r['id']]}
    rows = c.execute("SELECT DISTINCT product_id FROM product_codes WHERE code_norm=? "
                     "AND kind IN ('mpn','oem','muadil')", (n,)).fetchall()
    if rows:
        return {'tur': 'urun', 'ids': [x['product_id'] for x in rows]}
    return {'tur': 'yok', 'ids': []}


# ------------------------------------------------------------------ stok
def stok(c, urun_id, konum_id):
    r = c.execute('SELECT qty_milli FROM stock WHERE product_id=? AND location_id=?',
                  (urun_id, konum_id)).fetchone()
    return r['qty_milli'] if r else 0


def _post(c, urun, konum, delta, tur, kullanici, aciklama=None, belge_tur=None, belge_id=None,
          anahtar=None, maliyet=None, negatif_izin=False, iptal_edilen=None, grup=None, fiyat=None):
    """Tek hareket. Çağıran işlem açmış olmalı."""
    if anahtar:
        var = c.execute('SELECT id FROM stock_movements WHERE request_key=?', (anahtar,)).fetchone()
        if var:
            return var['id']          # aynı gönderim ikinci kez geldi: etkisiz
    if tur not in ISARET:
        raise StokHatasi('Bilinmeyen hareket türü: %s' % tur)
    if not isinstance(delta, int) or delta == 0:
        raise StokHatasi('Miktar sıfırdan farklı bir tam sayı olmalı.')
    isaret = ISARET[tur]
    if isaret and (delta > 0) != (isaret > 0):
        raise StokHatasi('%s hareketinde miktar %s olmalı.' % (tur, 'pozitif' if isaret > 0 else 'negatif'))
    k = c.execute('SELECT code, active FROM locations WHERE id=?', (konum,)).fetchone()
    if not k or not k['active']:
        raise StokHatasi('Konum bulunamadı.')
    if c.execute('SELECT 1 FROM locations WHERE parent_id=? LIMIT 1', (konum,)).fetchone():
        raise StokHatasi("%s alt bölmeleri olan bir konum; stok bir bölmeye girilmeli." % k['code'])
    if not c.execute('SELECT 1 FROM products WHERE id=?', (urun,)).fetchone():
        raise StokHatasi('Ürün bulunamadı.')
    onceki = stok(c, urun, konum)
    sonraki = onceki + delta
    if sonraki < 0 and not negatif_izin:
        ayar = c.execute("SELECT value FROM settings WHERE key='negatif_stok'").fetchone()
        if not ayar or ayar['value'] != '1':
            raise StokYetersiz("Stok yetersiz: %s'de %s adet var." % (k['code'], miktar_yaz(max(onceki, 0))))
    if maliyet is not None and delta > 0 and tur in ('giris', 'ilk_stok'):
        toplam = c.execute('SELECT COALESCE(SUM(qty_milli),0) t FROM stock WHERE product_id=?', (urun,)).fetchone()['t']
        ort = c.execute('SELECT avg_cost FROM products WHERE id=?', (urun,)).fetchone()['avg_cost']
        yeni = maliyet if toplam <= 0 else (toplam * ort + delta * maliyet + (toplam + delta) // 2) // (toplam + delta)
        c.execute('UPDATE products SET avg_cost=? WHERE id=?', (yeni, urun))
    if tur in ('satis', 'iade'):
        # satış fiyatı verilmediyse ürünün güncel satış fiyatı; maliyet = o andaki ortalama (kâr hesabı için)
        p = c.execute('SELECT sell_price, avg_cost FROM products WHERE id=?', (urun,)).fetchone()
        if fiyat is None:
            fiyat = p['sell_price']
        if not isinstance(fiyat, int) or fiyat < 0:
            raise StokHatasi('Satış fiyatı geçersiz.')
        maliyet = p['avg_cost']
    else:
        fiyat = None
    hid = c.execute(
        'INSERT INTO stock_movements(product_id,location_id,type,delta_milli,before_milli,after_milli,user_id,note,'
        'doc_type,doc_id,reverses_id,transfer_group,request_key,unit_cost,unit_price) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
        (urun, konum, tur, delta, onceki, sonraki, kullanici, aciklama, belge_tur, belge_id,
         iptal_edilen, grup, anahtar, maliyet, fiyat)).lastrowid
    c.execute('INSERT INTO stock(product_id,location_id,qty_milli) VALUES(?,?,?) '
              'ON CONFLICT(product_id,location_id) DO UPDATE SET qty_milli=excluded.qty_milli',
              (urun, konum, sonraki))
    return hid


def hareket(c, urun_id, konum_id, delta_milli, tur, kullanici_id=None, aciklama=None,
            belge_tur=None, belge_id=None, anahtar=None, maliyet=None, fiyat=None):
    with islem(c):
        return _post(c, urun_id, konum_id, delta_milli, tur, kullanici_id, aciklama,
                     belge_tur, belge_id, anahtar, maliyet, fiyat=fiyat)


def transfer(c, urun_id, kaynak_id, hedef_id, miktar_milli, kullanici_id=None, aciklama=None, anahtar=None):
    if kaynak_id == hedef_id:
        raise StokHatasi('Kaynak ve hedef konum aynı olamaz.')
    if not isinstance(miktar_milli, int) or miktar_milli <= 0:
        raise StokHatasi('Transfer miktarı pozitif olmalı.')
    grup = uuid.uuid4().hex
    with islem(c):
        _post(c, urun_id, kaynak_id, -miktar_milli, 'transfer_cikis', kullanici_id, aciklama,
              anahtar=anahtar and anahtar + ':c', grup=grup)
        _post(c, urun_id, hedef_id, miktar_milli, 'transfer_giris', kullanici_id, aciklama,
              anahtar=anahtar and anahtar + ':g', grup=grup)
    return grup


def iptal(c, hareket_id, kullanici_id=None, aciklama=None):
    """Hareketi silmez; ters işaretli yeni hareket yazar."""
    with islem(c):
        m = c.execute('SELECT * FROM stock_movements WHERE id=?', (hareket_id,)).fetchone()
        if not m:
            raise StokHatasi('Hareket bulunamadı.')
        if m['reverses_id'] is not None:
            raise StokHatasi('İptal hareketi tekrar iptal edilemez.')
        if c.execute('SELECT 1 FROM stock_movements WHERE reverses_id=?', (hareket_id,)).fetchone():
            raise StokHatasi('Bu hareket zaten iptal edilmiş.')
        return _post(c, m['product_id'], m['location_id'], -m['delta_milli'], 'iptal', kullanici_id,
                     aciklama or ('Hareket %d iptali' % hareket_id), m['doc_type'], m['doc_id'],
                     iptal_edilen=hareket_id)


# ------------------------------------------------------------------ sayım
def sayim_ac(c, ad, kullanici_id=None):
    with islem(c):
        return c.execute('INSERT INTO count_sessions(name,created_by) VALUES(?,?)', (ad, kullanici_id)).lastrowid


def sayim_say(c, oturum_id, urun_id, konum_id, sayilan_milli, kullanici_id=None):
    """Satırı kaydeder; o andaki defter stoğunu da saklar. Stok değişmez."""
    if not isinstance(sayilan_milli, int) or sayilan_milli < 0:
        raise StokHatasi('Sayılan miktar sıfır veya pozitif olmalı.')
    with islem(c):
        o = c.execute('SELECT status FROM count_sessions WHERE id=?', (oturum_id,)).fetchone()
        if not o or o['status'] != 'acik':
            raise StokHatasi('Sayım oturumu açık değil.')
        c.execute('INSERT INTO count_lines(session_id,product_id,location_id,expected_milli,counted_milli,counted_by) '
                  'VALUES(?,?,?,?,?,?) ON CONFLICT(session_id,product_id,location_id) DO UPDATE SET '
                  'expected_milli=excluded.expected_milli, counted_milli=excluded.counted_milli, '
                  "counted_by=excluded.counted_by, counted_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')",
                  (oturum_id, urun_id, konum_id, stok(c, urun_id, konum_id), sayilan_milli, kullanici_id))


def sayim_onayla(c, oturum_id, kullanici_id=None):
    """Fark = sayılan − sayım anındaki defter stoku. Sayımdan sonraki satışlar farkı bozmaz."""
    with islem(c):
        o = c.execute('SELECT status FROM count_sessions WHERE id=?', (oturum_id,)).fetchone()
        if not o or o['status'] != 'acik':
            raise StokHatasi('Sayım oturumu açık değil.')
        farklar = []
        for s in c.execute('SELECT * FROM count_lines WHERE session_id=? ORDER BY product_id, location_id',
                           (oturum_id,)).fetchall():
            fark = s['counted_milli'] - s['expected_milli']
            if fark:
                # düzeltme hareketi: stok eksiye düşse bile yazılır (gerçek durum budur)
                _post(c, s['product_id'], s['location_id'], fark, 'sayim_farki', kullanici_id,
                      'Sayım #%d' % oturum_id, 'sayim', oturum_id,
                      anahtar='sayim:%d:%d:%d' % (oturum_id, s['product_id'], s['location_id']),
                      negatif_izin=True)
                farklar.append((s['product_id'], s['location_id'], fark))
        c.execute("UPDATE count_sessions SET status='onaylandi', approved_by=?, "
                  "approved_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?", (kullanici_id, oturum_id))
        return farklar
