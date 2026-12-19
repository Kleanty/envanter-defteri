"""Tedarikçi, satın alma siparişi ve mal kabul. Sipariş stoğu değiştirmez; stok yalnızca mal kabulde, 'giris' hareketiyle artar
(maliyet = siparişteki KDV hariç alış fiyatı; ortalama maliyet buna göre güncellenir)."""
import stok


def oneri(c):
    """Asgari stoğun altındaki (veya eşit) ürünler, tedarikçiye göre. Yoldaki (açık siparişteki) miktar düşülür.
    Önerilen miktar: asgarinin iki katına tamamlamak. Dönüş: [(tedarikci_id|None, tedarikci_adi, [satir...])]"""
    satirlar = c.execute(
        "SELECT p.id, p.name, p.sku, p.buy_price, p.min_milli, p.supplier_id, COALESCE(sp.name,'Tedarikçisiz') sad, "
        "COALESCE((SELECT SUM(qty_milli) FROM stock WHERE product_id=p.id),0) toplam, "
        "COALESCE((SELECT SUM(l.qty_milli - COALESCE((SELECT SUM(r.qty_milli) FROM receipt_lines r WHERE r.po_line_id=l.id),0)) "
        "  FROM po_lines l JOIN purchase_orders o ON o.id=l.po_id WHERE l.product_id=p.id AND o.status IN ('acik','kismen')),0) yolda "
        "FROM products p LEFT JOIN suppliers sp ON sp.id=p.supplier_id "
        "WHERE p.active=1 AND p.min_milli IS NOT NULL AND p.min_milli>0 ORDER BY sad COLLATE NOCASE, p.name COLLATE NOCASE").fetchall()
    gruplar = {}
    for r in satirlar:
        eksik = r['min_milli'] * 2 - r['toplam'] - r['yolda']
        if r['toplam'] > r['min_milli'] or eksik <= 0:
            continue
        gruplar.setdefault((r['supplier_id'], r['sad']), []).append(dict(r, onerilen=eksik))
    return [(k[0], k[1], v) for k, v in gruplar.items()]


def siparis_olustur(c, tedarikci_id, satirlar, kullanici_id, not_=None, beklenen=None):
    """satirlar: [(urun_id, miktar_milli, alis_fiyati_kurus_kdv_haric)]. Sipariş id'si döner."""
    if not c.execute('SELECT 1 FROM suppliers WHERE id=? AND active=1', (tedarikci_id,)).fetchone():
        raise stok.StokHatasi('Tedarikçi bulunamadı.')
    if not satirlar:
        raise stok.StokHatasi('Siparişte ürün yok.')
    with stok.islem(c):
        sid = c.execute("INSERT INTO purchase_orders(no,supplier_id,status,note,expected_date,created_by) VALUES(?,?, 'acik',?,?,?)",
                        ('GECICI', tedarikci_id, not_ or None, beklenen or None, kullanici_id)).lastrowid
        c.execute('UPDATE purchase_orders SET no=? WHERE id=?', ('S%05d' % sid, sid))
        for urun, miktar, fiyat in satirlar:
            u = c.execute('SELECT tax_bp FROM products WHERE id=? AND active=1', (urun,)).fetchone()
            if not u:
                raise stok.StokHatasi('Ürün bulunamadı veya pasif.')
            if not isinstance(miktar, int) or miktar <= 0 or not isinstance(fiyat, int) or fiyat < 0:
                raise stok.StokHatasi('Miktar veya fiyat geçersiz.')
            c.execute('INSERT INTO po_lines(po_id,product_id,qty_milli,price,tax_bp) VALUES(?,?,?,?,?)',
                      (sid, urun, miktar, fiyat, u['tax_bp']))
    return sid


def satirlar(c, po_id):
    """Sipariş satırları: gelen ve kalan miktarlarla."""
    return c.execute(
        "SELECT l.id, l.product_id, l.qty_milli, l.price, p.name, p.sku, "
        "COALESCE((SELECT SUM(r.qty_milli) FROM receipt_lines r WHERE r.po_line_id=l.id),0) gelen "
        "FROM po_lines l JOIN products p ON p.id=l.product_id WHERE l.po_id=? ORDER BY l.id", (po_id,)).fetchall()


def mal_kabul(c, po_id, kabuller, kullanici_id, not_=None):
    """kabuller: [(po_line_id, miktar_milli, konum_id, fiyat_kurus)]. Fazla teslimat kabul edilir (sipariş miktarını aşabilir).
    Sipariş tamamlanınca 'tamam', eksik kalırsa 'kismen'. Mal kabul fişi id'si döner."""
    kabuller = [k for k in kabuller if k[1]]
    if not kabuller:
        raise stok.StokHatasi('Kabul edilecek miktar girilmedi.')
    with stok.islem(c):
        po = c.execute('SELECT id, supplier_id, status FROM purchase_orders WHERE id=?', (po_id,)).fetchone()
        if not po:
            raise stok.StokHatasi('Sipariş bulunamadı.')
        if po['status'] not in ('acik', 'kismen'):
            raise stok.StokHatasi('Bu sipariş artık mal kabul almıyor (%s).' % po['status'])
        rid = c.execute('INSERT INTO goods_receipts(no,po_id,supplier_id,note,created_by) VALUES(?,?,?,?,?)',
                        ('GECICI', po_id, po['supplier_id'], not_ or None, kullanici_id)).lastrowid
        no = 'M%05d' % rid
        c.execute('UPDATE goods_receipts SET no=? WHERE id=?', (no, rid))
        for lid, miktar, konum, fiyat in kabuller:
            l = c.execute('SELECT product_id FROM po_lines WHERE id=? AND po_id=?', (lid, po_id)).fetchone()
            if not l:
                raise stok.StokHatasi('Sipariş satırı bulunamadı.')
            if not isinstance(miktar, int) or miktar <= 0 or not isinstance(fiyat, int) or fiyat < 0:
                raise stok.StokHatasi('Miktar veya fiyat geçersiz.')
            stok.hareket(c, l['product_id'], konum, miktar, 'giris', kullanici_id, 'Mal kabul %s' % no,
                         belge_tur='receipt', belge_id=rid, maliyet=fiyat)
            c.execute('INSERT INTO receipt_lines(receipt_id,po_line_id,product_id,location_id,qty_milli,price) VALUES(?,?,?,?,?,?)',
                      (rid, lid, l['product_id'], konum, miktar, fiyat))
            c.execute('UPDATE products SET buy_price=? WHERE id=?', (fiyat, l['product_id']))     # son alış fiyatı
        eksik = any(s['gelen'] < s['qty_milli'] for s in satirlar(c, po_id))
        c.execute('UPDATE purchase_orders SET status=? WHERE id=?', ('kismen' if eksik else 'tamam', po_id))
    return rid


def siparis_iptal(c, po_id):
    with stok.islem(c):
        po = c.execute('SELECT status FROM purchase_orders WHERE id=?', (po_id,)).fetchone()
        if not po:
            raise stok.StokHatasi('Sipariş bulunamadı.')
        if po['status'] not in ('acik', 'kismen'):
            raise stok.StokHatasi('Bu sipariş iptal edilemez (%s).' % po['status'])
        if any(s['gelen'] for s in satirlar(c, po_id)):
            c.execute("UPDATE purchase_orders SET status='tamam' WHERE id=?", (po_id,))   # gelen kısım var: kalan beklenmesin
        else:
            c.execute("UPDATE purchase_orders SET status='iptal' WHERE id=?", (po_id,))


def siparis_metni(c, po_id):
    """Tedarikçiye WhatsApp/e-posta ile yapıştırılacak düz metin."""
    po = c.execute('SELECT o.no, o.note, s.name FROM purchase_orders o JOIN suppliers s ON s.id=o.supplier_id WHERE o.id=?', (po_id,)).fetchone()
    satir = ['Sipariş %s — %s' % (po['no'], po['name']), '']
    for s in satirlar(c, po_id):
        kodlar = [r['code'] for r in c.execute("SELECT code FROM product_codes WHERE product_id=? AND kind IN ('oem','mpn') ORDER BY id LIMIT 2", (s['product_id'],))]
        satir.append('• %s%s × %s' % (s['name'], (' [' + ', '.join(kodlar) + ']') if kodlar else '', stok.miktar_yaz(s['qty_milli'] - s['gelen'])))
    if po['note']:
        satir += ['', po['note']]
    return '\n'.join(satir)
