"""Fiş (sepet) ekranı, fiş listesi, müşteri/veresiye sayfaları ve Servis Defteri ayarı. İş kuralları satis.py / servis.py'dedir."""
import uuid

from flask import abort, flash, g, redirect, render_template, request, session, url_for

import katalog
import satis
import servis
import stok


def kur(app, db, para_oku, miktar_oku, ara_urun, denetle, ayar_yaz, yonetici_gerek):
    BOS = {'tur': 'tezgah', 'sat': [], 'plaka': '', 'km': '', 'musteri': 0, 'odeme': 'pesin', 'not': '', 'anahtar': ''}

    def sepet():
        s = session.get('sepet')
        if not isinstance(s, dict):
            s = dict(BOS, sat=[], anahtar=uuid.uuid4().hex)
        s.setdefault('anahtar', uuid.uuid4().hex)
        return s

    def sepet_kaydet(s):
        session['sepet'] = s
        session.modified = True

    def baslik_oku(s, f):
        """Formdaki başlık alanlarını ve satır miktar/fiyatlarını sepete işler (düzenlemeler kaybolmasın).
        Formdaki fiyat, form açıldığındaki liste fiyatıyla aynıysa 'elle girilmemiş' sayılır; böylece müşteri/tür değişince
        fiyat yeni listeye göre güncellenir."""
        eski_seviye = satis.seviye_bul(db(), s['tur'], s['musteri'])
        if f.get('tur') in satis.TURLER:
            s['tur'] = f['tur']
        for k in ('plaka', 'km', 'odeme', 'not'):
            if k in f:
                s[k] = f.get(k, '').strip()
        if 'musteri' in f:
            s['musteri'] = f.get('musteri', type=int) or 0
        for i, satir in enumerate(s['sat']):
            q, p = f.get('m%d' % i), f.get('f%d' % i)
            if q is not None and q.strip():
                satir[1] = miktar_oku(q)
            if p is not None and p.strip():
                girilen = para_oku(p)
                # liste fiyatıyla aynıysa 'otomatik' kalır: müşteri/tür değişince fiyat da değişsin
                satir[2] = None if girilen == satis.liste_fiyati(db(), satir[0], eski_seviye) else girilen

    def ekle(s, pid, adet=1000):
        c = db()
        u = c.execute('SELECT id FROM products WHERE id=? AND active=1', (pid,)).fetchone()
        if not u:
            raise stok.StokHatasi('Ürün bulunamadı.')
        for satir in s['sat']:
            if satir[0] == pid:                       # aynı ürünü tekrar okutmak miktarı bir artırır
                satir[1] += adet
                return
        s['sat'].append([pid, adet, None])

    def sepet_goster(s):
        c = db()
        satirlar, toplam = [], 0
        seviye = satis.seviye_bul(c, s['tur'], s['musteri'])
        for i, (pid, milli, fiyat) in enumerate(s['sat']):
            if fiyat is None:
                fiyat = satis.liste_fiyati(c, pid, seviye)
            u = c.execute("SELECT p.id, p.name, p.sku, p.tax_bp, un.name birim, "
                          "COALESCE((SELECT SUM(qty_milli) FROM stock WHERE product_id=p.id),0) stok "
                          "FROM products p JOIN units un ON un.id=p.unit_id WHERE p.id=?", (pid,)).fetchone()
            if not u:
                continue
            tutar = (milli * fiyat + 500) // 1000
            toplam += tutar
            yetmez = milli > u['stok']
            muadil = [m for m in katalog.muadilleri(c, pid) if m['toplam'] > 0][:3] if yetmez else []
            satirlar.append(dict(i=i, u=u, milli=milli, fiyat=fiyat, tutar=tutar, yetmez=yetmez, muadil=muadil,
                                 zarar=satis.maliyet_alti_mi(c, pid, fiyat)))
        return satirlar, toplam, seviye

    @app.route('/satis', methods=['GET', 'POST'])
    def satis_sepeti():
        c = db()
        s = sepet()
        if request.method == 'GET' and request.args.get('tur') in satis.TURLER and not s['sat']:
            s['tur'] = request.args['tur']
            sepet_kaydet(s)
        if request.method == 'POST':
            f = request.form
            eylem = f.get('eylem', 'ekle')
            try:
                baslik_oku(s, f)
                if eylem == 'temizle':
                    s = dict(BOS, sat=[], anahtar=uuid.uuid4().hex)
                elif eylem == 'sil':
                    i = int(f.get('i', -1))
                    if 0 <= i < len(s['sat']):
                        del s['sat'][i]
                elif eylem == 'sec':
                    ekle(s, int(f.get('pid', 0)))
                elif eylem == 'degistir':                      # stoğu olmayan kalemi muadiliyle değiştir
                    i, yeni = int(f.get('i', -1)), int(f.get('pid', 0))
                    if 0 <= i < len(s['sat']):
                        milli = s['sat'][i][1]
                        del s['sat'][i]
                        ekle(s, yeni, milli)
                elif eylem == 'ekle':
                    q = f.get('q', '').strip()
                    if q:
                        r = stok.kod_coz(c, q)
                        if r['tur'] == 'urun' and len(r['ids']) == 1:
                            ekle(s, r['ids'][0])
                        else:
                            bulunan = ara_urun(c, q, 'aktif')
                            if len(bulunan) == 1:
                                ekle(s, bulunan[0]['id'])
                            elif not bulunan:
                                flash('Bulunamadı: %s' % q, 'hata')
                            else:
                                sepet_kaydet(s)
                                return redirect(url_for('satis_sepeti', q=q))
                elif eylem == 'tamamla':
                    sepet_kaydet(s)
                    return tamamla(s)
            except (stok.StokHatasi, ValueError) as e:
                flash(str(e) if isinstance(e, stok.StokHatasi) else 'Sayı anlaşılamadı.', 'hata')
            sepet_kaydet(s)
            return redirect(url_for('satis_sepeti'))
        q = request.args.get('q', '').strip()
        sonuc = ara_urun(c, q, 'aktif')[:15] if q else []
        satirlar, toplam, seviye = sepet_goster(s)
        musteriler = c.execute('SELECT id, name FROM customers WHERE active=1 ORDER BY name COLLATE NOCASE').fetchall()
        return render_template('satis.html', s=s, satirlar=satirlar, toplam=toplam, seviye=dict(satis.SEVIYELER)[seviye], sonuc=sonuc, q=q, musteriler=musteriler,
                               sd_hazir=servis.hazir_mi(c))

    def tamamla(s):
        c = db()
        try:
            km = int(s['km']) if str(s['km']).strip() else None
        except ValueError:
            flash('Kilometre sayı olmalı.', 'hata')
            return redirect(url_for('satis_sepeti'))
        try:
            seviye = satis.seviye_bul(c, s['tur'], s['musteri'])
            satirlar_ = [(p_, m_, f_ if f_ is not None else satis.liste_fiyati(c, p_, seviye)) for p_, m_, f_ in s['sat']]
            sid = satis.olustur(c, g.user['id'], satirlar_, s['tur'], s['musteri'] or None,
                                s['plaka'], km, s['odeme'], s['not'], 'fis-' + s['anahtar'])
        except stok.StokHatasi as e:
            flash(str(e), 'hata')
            return redirect(url_for('satis_sepeti'))
        f = c.execute('SELECT kind, sd_status FROM sales WHERE id=?', (sid,)).fetchone()
        if f['kind'] == 'servis' and not f['sd_status']:
            durum, mesaj = servis.gonder(c, sid)
            flash('Fiş kaydedildi. ' + mesaj, 'ok' if durum in ('eslesti', 'beklemede') else 'hata')
        else:
            flash('Fiş kaydedildi.', 'ok')
        session.pop('sepet', None)
        return redirect(url_for('fis_detay', sid=sid))

    # ---------------------------------------------------------------- fişler
    @app.route('/fisler')
    def fisler():
        c = db()
        tur = request.args.get('tur', '')
        plaka = satis.plaka_temizle(request.args.get('plaka', ''))
        where, par = [], []
        if tur in satis.TURLER:
            where.append('s.kind=?')
            par.append(tur)
        if plaka:
            where.append('s.plate LIKE ?')
            par.append('%' + plaka + '%')
        kayitlar = c.execute(
            "SELECT s.*, m.name musteri, (SELECT COUNT(*) FROM sale_lines l WHERE l.sale_id=s.id) kalem FROM sales s "
            "LEFT JOIN customers m ON m.id=s.customer_id " + ('WHERE ' + ' AND '.join(where) if where else '') +
            " ORDER BY s.id DESC LIMIT 100", par).fetchall()
        bekleyen = c.execute("SELECT COUNT(*) FROM sales WHERE kind='servis' AND sd_status IN ('ulasilamadi','hata','ayarsiz')").fetchone()[0]
        return render_template('fisler.html', kayitlar=kayitlar, tur=tur, plaka=request.args.get('plaka', ''), bekleyen=bekleyen)

    @app.route('/fis/<int:sid>')
    def fis_detay(sid):
        c = db()
        f = c.execute("SELECT s.*, m.name musteri, u.username kullanici FROM sales s LEFT JOIN customers m ON m.id=s.customer_id "
                      "LEFT JOIN users u ON u.id=s.created_by WHERE s.id=?", (sid,)).fetchone()
        if not f:
            abort(404)
        satirlar = c.execute("SELECT p.name, p.sku, un.name birim, l.qty_milli, l.price, lo.code konum FROM sale_lines l "
                             "JOIN products p ON p.id=l.product_id JOIN units un ON un.id=p.unit_id "
                             "JOIN locations lo ON lo.id=l.location_id WHERE l.sale_id=? ORDER BY l.id", (sid,)).fetchall()
        return render_template('fis.html', f=f, satirlar=satirlar)

    @app.route('/fis/<int:sid>/iptal', methods=['POST'])
    def fis_iptal(sid):
        c = db()
        try:
            if satis.iptal(c, sid, g.user['id']):
                with stok.islem(c):
                    denetle(c, 'fis_iptal', 'sales', sid)
                durum, mesaj = servis.gonder(c, sid)
                flash('Fiş iptal edildi; stok geri döndü.' + ((' ' + mesaj) if durum != 'yok' else ''), 'ok')
        except stok.StokHatasi as e:
            flash(str(e), 'hata')
        return redirect(url_for('fis_detay', sid=sid))

    @app.route('/fis/<int:sid>/gonder', methods=['POST'])
    def fis_gonder(sid):
        durum, mesaj = servis.gonder(db(), sid)
        flash(mesaj or 'Bu fiş Servis Defteri\'ne gönderilmez.', 'ok' if durum in ('eslesti', 'beklemede') else 'hata')
        return redirect(url_for('fis_detay', sid=sid))

    @app.route('/fisler/bekleyenleri-gonder', methods=['POST'])
    def fisler_bekleyen_gonder():
        sonuc = servis.bekleyenleri_gonder(db())
        flash('Yeniden denendi: ' + (', '.join('%s: %d' % kv for kv in sonuc.items()) if sonuc else 'bekleyen yok'), 'ok')
        return redirect(url_for('fisler'))

    # ---------------------------------------------------------------- müşteriler / veresiye
    @app.route('/musteriler', methods=['GET', 'POST'])
    def musteriler():
        c = db()
        if request.method == 'POST':
            ad = request.form.get('ad', '').strip()
            if not ad:
                flash('Müşteri adı gerekli.', 'hata')
            else:
                with stok.islem(c):
                    mid = c.execute('INSERT INTO customers(name,phone,notes,tier) VALUES(?,?,?,?)',
                                    (ad, request.form.get('tel', '').strip() or None, request.form.get('not', '').strip() or None,
                                     request.form.get('seviye') if request.form.get('seviye') in dict(satis.SEVIYELER) else 'perakende')).lastrowid
                return redirect(url_for('musteri_detay', mid=mid))
        q = request.args.get('q', '').strip()
        kayitlar = c.execute(
            "SELECT m.*, (SELECT COALESCE(SUM(total),0) FROM sales WHERE customer_id=m.id AND payment='veresiye' AND status='tamam') "
            "- (SELECT COALESCE(SUM(amount),0) FROM payments WHERE customer_id=m.id AND status='tamam') bakiye "
            "FROM customers m WHERE m.active=1 AND (?='' OR m.name LIKE ? OR COALESCE(m.phone,'') LIKE ?) "
            "ORDER BY bakiye DESC, m.name COLLATE NOCASE LIMIT 200", (q, '%' + q + '%', '%' + q + '%')).fetchall()
        return render_template('musteriler.html', kayitlar=kayitlar, q=q, seviyeler=satis.SEVIYELER,
                               toplam=sum(r['bakiye'] for r in kayitlar if r['bakiye'] > 0))

    @app.route('/musteri/<int:mid>')
    def musteri_detay(mid):
        c = db()
        m = c.execute('SELECT * FROM customers WHERE id=?', (mid,)).fetchone()
        if not m:
            abort(404)
        fisler_ = c.execute("SELECT * FROM sales WHERE customer_id=? ORDER BY id DESC LIMIT 100", (mid,)).fetchall()
        odemeler = c.execute("SELECT * FROM payments WHERE customer_id=? ORDER BY id DESC LIMIT 100", (mid,)).fetchall()
        return render_template('musteri.html', m=m, fisler=fisler_, odemeler=odemeler, bakiye=satis.bakiye(c, mid), seviyeler=satis.SEVIYELER)

    @app.route('/musteri/<int:mid>/seviye', methods=['POST'])
    def musteri_seviye(mid):
        c = db()
        seviye = request.form.get('seviye')
        if seviye not in dict(satis.SEVIYELER) or not c.execute('SELECT 1 FROM customers WHERE id=?', (mid,)).fetchone():
            abort(400)
        with stok.islem(c):
            c.execute('UPDATE customers SET tier=? WHERE id=?', (seviye, mid))
        flash('Fiyat listesi güncellendi.', 'ok')
        return redirect(url_for('musteri_detay', mid=mid))

    @app.route('/musteri/<int:mid>/tahsilat', methods=['POST'])
    def musteri_tahsilat(mid):
        c = db()
        try:
            satis.tahsilat_ekle(c, mid, para_oku(request.form.get('tutar')), request.form.get('yontem', 'nakit'),
                                request.form.get('not', '').strip(), g.user['id'])
            flash('Tahsilat kaydedildi.', 'ok')
        except stok.StokHatasi as e:
            flash(str(e), 'hata')
        return redirect(url_for('musteri_detay', mid=mid))

    @app.route('/tahsilat/<int:oid>/iptal', methods=['POST'])
    def tahsilat_iptal(oid):
        c = db()
        o = c.execute('SELECT customer_id FROM payments WHERE id=?', (oid,)).fetchone()
        if not o:
            abort(404)
        satis.tahsilat_iptal(c, oid)
        flash('Tahsilat iptal edildi.', 'ok')
        return redirect(url_for('musteri_detay', mid=o['customer_id']))

    # ---------------------------------------------------------------- Servis Defteri ayarı (yalnız yönetici)
    @app.route('/ayarlar/servis-defteri', methods=['POST'])
    def ayar_servis_defteri():
        yonetici_gerek()
        c = db()
        adres = request.form.get('sd_adres', '').strip().rstrip('/')
        anahtar = request.form.get('sd_anahtar', '').strip()
        import re
        if adres and not re.fullmatch(r'https?://[A-Za-z0-9.\-]+(:\d{1,5})?(/[A-Za-z0-9._~/\-]*)?', adres):
            flash('Adres şöyle olmalı: http://192.168.1.20:5000 veya https://servis.alanadi.com', 'hata')
            return redirect(url_for('ayarlar'))
        with stok.islem(c):
            ayar_yaz(c, 'sd_adres', adres)
            if anahtar:                              # boş bırakılırsa mevcut anahtar korunur
                ayar_yaz(c, 'sd_anahtar', anahtar)
            if request.form.get('servis_liste') in dict(satis.SEVIYELER):
                ayar_yaz(c, 'servis_liste', request.form['servis_liste'])
            if request.form.get('kaldir') == '1':
                ayar_yaz(c, 'sd_adres', '')
                ayar_yaz(c, 'sd_anahtar', '')
            denetle(c, 'ayar', 'settings', None, None, 'servis_defteri bağlantısı güncellendi')
        if request.form.get('kaldir') == '1':
            flash('Servis Defteri bağlantısı kaldırıldı.', 'ok')
        else:
            ok, mesaj = servis.baglanti_dene(c)
            flash(('Kaydedildi. ' if ok else 'Kaydedildi, ama: ') + mesaj, 'ok' if ok else 'hata')
        return redirect(url_for('ayarlar'))
