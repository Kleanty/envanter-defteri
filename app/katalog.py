"""Muadil (birbirinin yerine kullanılabilen ürünler) ve araç uyumu. Barkod okutulan parça yoksa ustaya 'şunun muadili var' denir.

Muadil = aynı gruptaki ürünler. Grup, ürünlerin `equiv_group` sütunundaki ortak sayıdır; iki ürün birleştirilirken
gruplar da birleşir (A–B ve B–C muadilse A–C de muadildir).
Araç uyumu: `vehicles` (marka, model, yıl aralığı, motor) + `product_fitments`.
"""
import re

import stok


def gecis(c):
    kol = [r['name'] for r in c.execute('PRAGMA table_info(products)')]
    if kol and 'equiv_group' not in kol:
        c.execute('ALTER TABLE products ADD COLUMN equiv_group INTEGER')
    if kol:
        c.execute('CREATE INDEX IF NOT EXISTS ix_prod_equiv ON products(equiv_group)')


def muadilleri(c, urun_id):
    """Ürünün muadilleri (kendisi hariç), stoğuyla birlikte."""
    return c.execute(
        "SELECT p.id, p.name, p.sku, p.brand, p.sell_price, p.active, "
        "COALESCE((SELECT SUM(qty_milli) FROM stock s WHERE s.product_id=p.id),0) toplam FROM products p "
        "WHERE p.equiv_group IS NOT NULL AND p.id<>? AND p.active=1 AND "
        "p.equiv_group=(SELECT equiv_group FROM products WHERE id=?) ORDER BY toplam DESC, p.name", (urun_id, urun_id)).fetchall()


def muadil_ekle(c, a, b):
    if a == b:
        raise stok.StokHatasi('Ürün kendisinin muadili olamaz.')
    with stok.islem(c):
        pa = c.execute('SELECT id, equiv_group FROM products WHERE id=?', (a,)).fetchone()
        pb = c.execute('SELECT id, equiv_group FROM products WHERE id=?', (b,)).fetchone()
        if not pa or not pb:
            raise stok.StokHatasi('Ürün bulunamadı.')
        ga, gb = pa['equiv_group'], pb['equiv_group']
        if ga and ga == gb:
            return
        if not ga and not gb:
            yeni = (c.execute('SELECT COALESCE(MAX(equiv_group),0)+1 n FROM products').fetchone()['n'])
            c.execute('UPDATE products SET equiv_group=? WHERE id IN (?,?)', (yeni, a, b))
        elif ga and gb:
            c.execute('UPDATE products SET equiv_group=? WHERE equiv_group=?', (ga, gb))
        else:
            c.execute('UPDATE products SET equiv_group=? WHERE id IN (?,?)', (ga or gb, a, b))


def muadil_cikar(c, urun_id):
    """Ürünü muadil grubundan çıkarır; grupta tek ürün kalırsa grup dağılır."""
    with stok.islem(c):
        g = c.execute('SELECT equiv_group FROM products WHERE id=?', (urun_id,)).fetchone()
        if not g or not g['equiv_group']:
            return
        c.execute('UPDATE products SET equiv_group=NULL WHERE id=?', (urun_id,))
        if c.execute('SELECT COUNT(*) FROM products WHERE equiv_group=?', (g['equiv_group'],)).fetchone()[0] < 2:
            c.execute('UPDATE products SET equiv_group=NULL WHERE equiv_group=?', (g['equiv_group'],))


def _temiz(s, n=40):
    return re.sub(r'\s+', ' ', str(s or '')).strip()[:n]


def uyum_ekle(c, urun_id, marka, model, yil_bas=None, yil_son=None, motor=None, not_=None):
    marka, model, motor = _temiz(marka), _temiz(model), _temiz(motor) or None
    if not marka or not model:
        raise stok.StokHatasi('Marka ve model gerekli.')
    for y in (yil_bas, yil_son):
        if y is not None and not 1950 <= y <= 2100:
            raise stok.StokHatasi('Yıl 1950–2100 arasında olmalı.')
    if yil_bas and yil_son and yil_bas > yil_son:
        raise stok.StokHatasi('Başlangıç yılı bitiş yılından büyük olamaz.')
    with stok.islem(c):
        v = c.execute('SELECT id FROM vehicles WHERE lower(make)=lower(?) AND lower(model)=lower(?) AND '
                      'COALESCE(year_from,0)=COALESCE(?,0) AND COALESCE(year_to,0)=COALESCE(?,0) AND '
                      'COALESCE(lower(engine_type),\'\')=COALESCE(lower(?),\'\')',
                      (marka, model, yil_bas, yil_son, motor)).fetchone()
        vid = v['id'] if v else c.execute('INSERT INTO vehicles(make,model,year_from,year_to,engine_type) VALUES(?,?,?,?,?)',
                                          (marka, model, yil_bas, yil_son, motor)).lastrowid
        c.execute('INSERT OR REPLACE INTO product_fitments(product_id,vehicle_id,note) VALUES(?,?,?)',
                  (urun_id, vid, _temiz(not_, 100) or None))
    return vid


def uyum_sil(c, urun_id, arac_id):
    with stok.islem(c):
        c.execute('DELETE FROM product_fitments WHERE product_id=? AND vehicle_id=?', (urun_id, arac_id))
        if not c.execute('SELECT 1 FROM product_fitments WHERE vehicle_id=?', (arac_id,)).fetchone():
            c.execute('DELETE FROM vehicles WHERE id=?', (arac_id,))


def uyumlar(c, urun_id):
    return c.execute('SELECT v.*, f.note FROM product_fitments f JOIN vehicles v ON v.id=f.vehicle_id '
                     'WHERE f.product_id=? ORDER BY v.make, v.model, v.year_from', (urun_id,)).fetchall()


def araca_gore(c, marka, model='', yil=None, kelime=''):
    """Marka (+model, yıl) araca uyan aktif ürünler, stoğu olanlar önce. Yıl verilirse aralığı boş olanlar da uyar."""
    ara = stok.arama_norm
    sart, par = ['p.active=1'], []
    sart.append('EXISTS (SELECT 1 FROM product_fitments f JOIN vehicles v ON v.id=f.vehicle_id WHERE f.product_id=p.id'
                ' AND arama_norm(v.make) LIKE ?' + (' AND arama_norm(v.model) LIKE ?' if model else '') +
                (' AND (v.year_from IS NULL OR v.year_from<=?) AND (v.year_to IS NULL OR v.year_to>=?)' if yil else '') + ')')
    par.append('%' + ara(marka) + '%')
    if model:
        par.append('%' + ara(model) + '%')
    if yil:
        par += [yil, yil]
    for k in str(kelime or '').split():
        sart.append("(arama_norm(p.name) LIKE ? OR arama_norm(COALESCE(p.brand,'')) LIKE ? OR EXISTS(SELECT 1 FROM product_codes k "
                    "WHERE k.product_id=p.id AND k.code_norm LIKE ?))")
        par += ['%' + ara(k) + '%', '%' + ara(k) + '%', '%' + stok.norm(k) + '%']
    return c.execute(
        "SELECT p.id, p.name, p.sku, p.brand, p.sell_price, COALESCE((SELECT SUM(qty_milli) FROM stock s WHERE s.product_id=p.id),0) toplam "
        "FROM products p WHERE " + ' AND '.join(sart) + " ORDER BY (toplam>0) DESC, p.name COLLATE NOCASE LIMIT 100", par).fetchall()


def markalar(c):
    return [r[0] for r in c.execute('SELECT DISTINCT make FROM vehicles ORDER BY make COLLATE NOCASE')]
