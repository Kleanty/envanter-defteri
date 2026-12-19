"""Tedarikçiler, sipariş önerisi, siparişler ve mal kabul sayfaları."""
from flask import abort, flash, g, redirect, render_template, request, url_for

import stok
import tedarik


def kur(app, db, para_oku, miktar_oku, urun_getir, aktif_konumlar):
    def varsayilan_konum(c, urun_id, konumlar):
        r = c.execute('SELECT location_id FROM stock WHERE product_id=? AND qty_milli>0 ORDER BY qty_milli DESC LIMIT 1', (urun_id,)).fetchone()
        gecerli = {k['id'] for k in konumlar}
        return r['location_id'] if r and r['location_id'] in gecerli else (konumlar[0]['id'] if konumlar else None)

    # ------------------------------------------------------------ tedarikçiler
    @app.route('/tedarikciler', methods=['GET', 'POST'])
    def tedarikciler():
        c = db()
        if request.method == 'POST':
            f = request.form
            ad = f.get('ad', '').strip()
            if not ad:
                flash('Tedarikçi adı gerekli.', 'hata')
            else:
                with stok.islem(c):
                    tid = c.execute('INSERT INTO suppliers(name,contact_person,phone,notes) VALUES(?,?,?,?)',
                                    (ad, f.get('kisi', '').strip() or None, f.get('tel', '').strip() or None,
                                     f.get('not', '').strip() or None)).lastrowid
                flash('Tedarikçi eklendi.', 'ok')
                return redirect(url_for('tedarikci_detay', tid=tid))
        kayitlar = c.execute(
            "SELECT s.*, (SELECT COUNT(*) FROM products p WHERE p.supplier_id=s.id AND p.active=1) urun, "
            "(SELECT COUNT(*) FROM purchase_orders o WHERE o.supplier_id=s.id AND o.status IN ('acik','kismen')) acik "
            "FROM suppliers s WHERE s.active=1 ORDER BY s.name COLLATE NOCASE").fetchall()
        return render_template('tedarikciler.html', kayitlar=kayitlar)

    @app.route('/tedarikci/<int:tid>', methods=['GET', 'POST'])
    def tedarikci_detay(tid):
        c = db()
        t = c.execute('SELECT * FROM suppliers WHERE id=?', (tid,)).fetchone()
        if not t:
            abort(404)
        if request.method == 'POST':
            f = request.form
            with stok.islem(c):
                if f.get('eylem') == 'pasif':
                    c.execute('UPDATE suppliers SET active=0 WHERE id=?', (tid,))
                    flash('Tedarikçi pasife alındı.', 'ok')
                    return redirect(url_for('tedarikciler'))
                c.execute('UPDATE suppliers SET name=?, contact_person=?, phone=?, notes=? WHERE id=?',
                          (f.get('ad', '').strip() or t['name'], f.get('kisi', '').strip() or None,
                           f.get('tel', '').strip() or None, f.get('not', '').strip() or None, tid))
            flash('Kaydedildi.', 'ok')
            return redirect(url_for('tedarikci_detay', tid=tid))
        siparisler_ = c.execute('SELECT * FROM purchase_orders WHERE supplier_id=? ORDER BY id DESC LIMIT 30', (tid,)).fetchall()
        urunler_ = c.execute('SELECT id,name,sku FROM products WHERE supplier_id=? AND active=1 ORDER BY name COLLATE NOCASE', (tid,)).fetchall()
        return render_template('tedarikci.html', t=t, siparisler=siparisler_, urunler=urunler_)

    @app.route('/urun/<int:pid>/tedarikci', methods=['POST'])
    def urun_tedarikci(pid):
        c = db()
        urun_getir(pid)
        tid = request.form.get('tedarikci', type=int) or None
        if tid and not c.execute('SELECT 1 FROM suppliers WHERE id=? AND active=1', (tid,)).fetchone():
            flash('Tedarikçi bulunamadı.', 'hata')
        else:
            with stok.islem(c):
                c.execute('UPDATE products SET supplier_id=? WHERE id=?', (tid, pid))
            flash('Tedarikçi kaydedildi.', 'ok')
        return redirect(url_for('urun_detay', pid=pid))

    # ------------------------------------------------------------ sipariş
    @app.route('/siparisler')
    def siparisler():
        c = db()
        kayitlar = c.execute(
            "SELECT o.*, s.name tedarikci, (SELECT COUNT(*) FROM po_lines l WHERE l.po_id=o.id) kalem FROM purchase_orders o "
            "JOIN suppliers s ON s.id=o.supplier_id ORDER BY (o.status IN ('acik','kismen')) DESC, o.id DESC LIMIT 100").fetchall()
        return render_template('siparisler.html', kayitlar=kayitlar, oneri_sayisi=sum(len(x[2]) for x in tedarik.oneri(c)))

    @app.route('/siparisler/oneri', methods=['GET', 'POST'])
    def siparis_oneri():
        c = db()
        if request.method == 'POST':
            f = request.form
            try:
                tid = int(f.get('tedarikci', 0))
                satirlar = []
                for pid in f.getlist('sec'):
                    pid = int(pid)
                    satirlar.append((pid, miktar_oku(f.get('m%d' % pid)), para_oku(f.get('f%d' % pid))))
                sid = tedarik.siparis_olustur(c, tid, satirlar, g.user['id'], f.get('not', '').strip())
                flash('Sipariş oluşturuldu.', 'ok')
                return redirect(url_for('siparis_detay', sid=sid))
            except (stok.StokHatasi, ValueError) as e:
                flash(str(e) if isinstance(e, stok.StokHatasi) else 'Sayı anlaşılamadı.', 'hata')
        return render_template('siparis_oneri.html', gruplar=tedarik.oneri(c))

    @app.route('/siparis/<int:sid>')
    def siparis_detay(sid):
        c = db()
        o = c.execute('SELECT o.*, s.name tedarikci, s.phone FROM purchase_orders o JOIN suppliers s ON s.id=o.supplier_id WHERE o.id=?', (sid,)).fetchone()
        if not o:
            abort(404)
        konumlar = aktif_konumlar(c)
        satirlar = [dict(s, konum=varsayilan_konum(c, s['product_id'], konumlar)) for s in tedarik.satirlar(c, sid)]
        kabuller = c.execute('SELECT * FROM goods_receipts WHERE po_id=? ORDER BY id DESC', (sid,)).fetchall()
        return render_template('siparis.html', o=o, satirlar=satirlar, konumlar=konumlar, metin=tedarik.siparis_metni(c, sid), kabuller=kabuller)

    @app.route('/siparis/<int:sid>/kabul', methods=['POST'])
    def siparis_kabul(sid):
        c = db()
        f = request.form
        try:
            kabuller = []
            for s in tedarik.satirlar(c, sid):
                m = f.get('m%d' % s['id'], '').strip()
                if m:
                    kabuller.append((s['id'], miktar_oku(m), int(f.get('k%d' % s['id'], 0)), para_oku(f.get('f%d' % s['id']))))
            tedarik.mal_kabul(c, sid, kabuller, g.user['id'], f.get('not', '').strip())
            flash('Mal kabul edildi; stok güncellendi.', 'ok')
        except (stok.StokHatasi, ValueError) as e:
            flash(str(e) if isinstance(e, stok.StokHatasi) else 'Sayı veya konum anlaşılamadı.', 'hata')
        return redirect(url_for('siparis_detay', sid=sid))

    @app.route('/siparis/<int:sid>/iptal', methods=['POST'])
    def siparis_iptal(sid):
        try:
            tedarik.siparis_iptal(db(), sid)
            flash('Sipariş kapatıldı.', 'ok')
        except stok.StokHatasi as e:
            flash(str(e), 'hata')
        return redirect(url_for('siparis_detay', sid=sid))
