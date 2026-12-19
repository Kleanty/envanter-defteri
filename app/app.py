"""Envanter — Flask arayüzü. İş kuralları stok.py'dedir; burası yalnızca giriş/çıkış ve sayfalardır."""
import os
import re
import base64
import hashlib
import secrets
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone

from flask import (Flask, Response, abort, jsonify, send_from_directory, flash, g, redirect, render_template, request, session, url_for)
from werkzeug.security import check_password_hash, generate_password_hash

import etiket
import iceaktar
import stok
import yazici
import ortam
import katalog
import satis
import rotalar_katalog
import rotalar_satis
import rotalar_tedarik
import servis

TR = timezone(timedelta(hours=3))          # Türkiye sabit UTC+3


def create_app(veri_klasoru_=None, bulut=None):
    """bulut: çok işletmeli çalışmada {'taban': 'https://firma.alanadi.com', 'https': bool, 'proxy': bool}; None = yerel kurulum."""
    veri = veri_klasoru_ or ortam.veri_klasoru()
    os.makedirs(veri, exist_ok=True)
    app = Flask(__name__)
    app.config['DB_YOL'] = os.path.join(veri, 'envanter.db')
    anahtar_yolu = os.path.join(veri, 'secret.key')
    if not os.path.exists(anahtar_yolu):
        with open(anahtar_yolu, 'w') as f:
            f.write(secrets.token_hex(32))
    with open(anahtar_yolu) as f:
        app.secret_key = f.read().strip()
    app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax',
                      SESSION_COOKIE_SECURE=(bool(bulut.get('https')) if bulut else
                                             os.environ.get('ENVANTER_ADRES', '').strip().lower().startswith('https://')),
                      BULUT=bool(bulut), GUVEN_PROXY=bool(bulut and bulut.get('proxy')),
                      TABAN_ADRES=(bulut or {}).get('taban', ''),
                      PERMANENT_SESSION_LIFETIME=timedelta(days=30))
    deneme_kaydi = {}                                    # (ip, kullanıcı) -> [hatalı deneme zamanları]
    SINIR, PENCERE = 5, 600

    # ---------------------------------------------------------------- veritabanı
    c0 = stok.baglan(app.config['DB_YOL'])
    if not c0.execute("SELECT 1 FROM sqlite_master WHERE name='products'").fetchone():
        stok.kur(c0)
    stok.gecis(c0)
    if not c0.execute('SELECT 1 FROM locations').fetchone():
        stok.konum_ekle(c0, 'Ana depo', 'depo', None, 'Ana depo')
    c0.close()

    def db():
        if 'db' not in g:
            g.db = stok.baglan(app.config['DB_YOL'])
        return g.db

    @app.teardown_appcontext
    def kapat(_):
        c = g.pop('db', None)
        if c is not None:
            c.close()

    # ---------------------------------------------------------------- yardımcılar
    def para_oku(s):
        """'1.250,50' / '180,5' / '180' → kuruş."""
        s = str(s or '').strip().replace(' ', '').replace('₺', '')
        if not s:
            return 0
        if ',' in s:
            s = s.replace('.', '').replace(',', '.')
        elif s.count('.') > 1:
            s = s.replace('.', '')
        if not re.fullmatch(r'\d+(\.\d{1,2})?', s):
            raise stok.StokHatasi('Fiyat anlaşılamadı: %s' % s)
        return int(round(float(s) * 100))

    def miktar_oku(s):
        s = str(s or '').strip().replace(' ', '')
        if ',' in s:
            s = s.replace('.', '').replace(',', '.')
        if not re.fullmatch(r'\d+(\.\d{1,3})?', s):
            raise stok.StokHatasi('Miktar anlaşılamadı. Örnek: 2 veya 2,5')
        m = int(round(float(s) * 1000))
        if m <= 0:
            raise stok.StokHatasi('Miktar sıfırdan büyük olmalı.')
        return m

    def para_yaz(k):
        k = int(k or 0)
        t = '{:,.2f}'.format(k / 100).replace(',', 'X').replace('.', ',').replace('X', '.')
        return t + ' ₺'

    def para_alan(k):
        return '' if not k else ('%.2f' % (k / 100)).replace('.', ',')

    def zaman(ts):
        try:
            d = datetime.strptime(ts[:19], '%Y-%m-%dT%H:%M:%S').replace(tzinfo=timezone.utc).astimezone(TR)
        except Exception:
            return ts
        bugun = datetime.now(TR).date()
        if d.date() == bugun:
            return d.strftime('Bugün %H:%M')
        if d.date() == bugun - timedelta(days=1):
            return d.strftime('Dün %H:%M')
        return d.strftime('%d.%m.%Y %H:%M')

    app.jinja_env.filters.update(para=para_yaz, miktar=stok.miktar_yaz, zaman=zaman)
    app.jinja_env.globals.update(para_alan=para_alan)

    TUR_AD = {'ilk_stok': 'İlk stok', 'giris': 'Giriş', 'satis': 'Satış', 'iade': 'Müşteri iadesi',
              'alis_iadesi': 'Alış iadesi', 'transfer_cikis': 'Transfer çıkışı',
              'transfer_giris': 'Transfer girişi', 'sayim_farki': 'Sayım farkı', 'fire': 'Fire / hasar',
              'duzeltme': 'Düzeltme', 'ic_kullanim': 'İç kullanım', 'iptal': 'İptal'}
    app.jinja_env.filters['tl'] = lambda k: para_yaz(round(k or 0))
    app.jinja_env.filters['turad'] = lambda t: TUR_AD.get(t, t)

    def csrf():
        if '_csrf' not in session:
            session['_csrf'] = secrets.token_hex(16)
        return session['_csrf']

    app.jinja_env.globals['csrf'] = csrf

    def aktif_konumlar(c):
        """Stok tutulabilen (alt bölümü olmayan) konumlar."""
        return c.execute(
            "SELECT l.id, l.code, l.name FROM locations l WHERE l.active=1 AND NOT EXISTS "
            "(SELECT 1 FROM locations x WHERE x.parent_id=l.id AND x.active=1) ORDER BY l.code").fetchall()

    def denetle(c, eylem, varlik, varlik_id=None, once=None, sonra=None):
        c.execute('INSERT INTO audit_log(user_id,action,entity,entity_id,before,after) VALUES(?,?,?,?,?,?)',
                  (g.user['id'] if g.get('user') else None, eylem, varlik, varlik_id, once, sonra))

    # ---------------------------------------------------------------- oturum / güvenlik
    @app.before_request
    def onkontrol():
        g.user = None
        acik = request.endpoint in ('giris', 'kurulum', 'static', 'saglik', 'api_kopru_al', 'api_kopru_bitti', 'api_kopru_ping')
        c = db()
        ilk = not c.execute('SELECT 1 FROM users LIMIT 1').fetchone()
        if ilk and request.endpoint not in ('kurulum', 'static', 'saglik'):
            return redirect(url_for('kurulum'))
        uid = session.get('uid')
        if uid:
            g.user = c.execute('SELECT * FROM users WHERE id=? AND active=1', (uid,)).fetchone()
            if g.user is None:
                session.clear()
        if request.method == 'POST' and request.endpoint not in ('api_kopru_al', 'api_kopru_bitti', 'api_kopru_ping'):
            belirteç = request.form.get('_csrf') or request.headers.get('X-CSRF') or ''
            if not secrets.compare_digest(belirteç, session.get('_csrf', 'x')):
                if request.path.startswith('/api/'):
                    return jsonify(hata='csrf'), 400
                abort(400, 'Oturum süresi dolmuş olabilir. Sayfayı yenileyip tekrar deneyin.')
        if g.user is not None and g.user['must_change'] and request.endpoint not in ('sifre', 'cikis', 'static', 'saglik'):
            if request.path.startswith('/api/'):
                return jsonify(hata='sifre_degismeli'), 403
            return redirect(url_for('sifre'))
        if not acik and g.user is None:
            if request.path.startswith('/api/'):
                return jsonify(hata='oturum'), 401
            return redirect(url_for('giris', sonra=request.full_path.rstrip('?')))

    def yonetici_gerek():
        if not g.user or g.user['role'] != 'yonetici':
            abort(403)

    @app.errorhandler(400)
    @app.errorhandler(403)
    @app.errorhandler(404)
    def hata(e):
        mesaj = {403: 'Bu sayfa için yetkiniz yok.', 404: 'Sayfa bulunamadı.'}.get(e.code, e.description)
        return render_template('hata.html', mesaj=mesaj, kod=e.code), e.code

    @app.route('/saglik')
    def saglik():
        return 'ok'

    @app.route('/kurulum', methods=['GET', 'POST'])
    def kurulum():
        c = db()
        if c.execute('SELECT 1 FROM users LIMIT 1').fetchone():
            return redirect(url_for('panel'))
        if request.method == 'POST':
            ad = request.form.get('username', '').strip()
            sifre = request.form.get('password', '')
            if not ad or len(sifre) < 6:
                flash('Kullanıcı adı yazın; şifre en az 6 karakter olsun.', 'hata')
            else:
                with stok.islem(c):
                    c.execute('INSERT INTO users(username,password_hash,role) VALUES(?,?,?)',
                              (ad, generate_password_hash(sifre), 'yonetici'))
                flash('Kurulum tamam. Giriş yapabilirsiniz.', 'ok')
                return redirect(url_for('giris'))
        return render_template('kurulum.html')

    def istemci_ip():
        # Cloudflare tüneli aynı bilgisayardan bağlanır (127.0.0.1): gerçek IP yalnız o zaman başlıktan okunur
        if app.config['GUVEN_PROXY']:                       # bulut: uygulamaya yalnız kendi ters vekil sunucusu (Caddy) erişir
            return request.headers.get('X-Forwarded-For', '').split(',')[0].strip() or request.remote_addr
        if request.remote_addr in ('127.0.0.1', '::1'):
            return request.headers.get('CF-Connecting-IP') or request.headers.get('X-Forwarded-For', '').split(',')[0].strip() or request.remote_addr
        return request.remote_addr

    @app.route('/giris', methods=['GET', 'POST'])
    def giris():
        if request.method == 'POST':
            anahtar = (istemci_ip(), request.form.get('username', '').strip().lower())
            simdi = datetime.now().timestamp()
            kayit = [t for t in deneme_kaydi.get(anahtar, []) if simdi - t < PENCERE]
            deneme_kaydi[anahtar] = kayit
            if len(kayit) >= SINIR:
                flash('Çok fazla hatalı deneme. %d dakika sonra tekrar deneyin.' % (PENCERE // 60), 'hata')
                return render_template('giris.html'), 429
            u = db().execute('SELECT * FROM users WHERE username=? AND active=1',
                             (request.form.get('username', '').strip(),)).fetchone()
            if u and check_password_hash(u['password_hash'], request.form.get('password', '')):
                deneme_kaydi.pop(anahtar, None)
                session.clear()
                session['uid'] = u['id']
                session.permanent = True
                sonra = request.args.get('sonra', '')
                if u['must_change']:
                    flash('Geçici şifreyle girdiniz. Lütfen kendi şifrenizi belirleyin.', 'ok')
                    return redirect(url_for('sifre'))
                return redirect(sonra if sonra.startswith('/') and not sonra.startswith('//') else url_for('panel'))
            kayit.append(simdi)
            flash('Kullanıcı adı veya şifre yanlış.', 'hata')
        return render_template('giris.html')

    @app.route('/cikis', methods=['POST'])
    def cikis():
        session.clear()
        return redirect(url_for('giris'))

    # ---------------------------------------------------------------- panel / arama
    def toplam_stok_sorgusu():
        return ("SELECT p.*, COALESCE((SELECT SUM(qty_milli) FROM stock s WHERE s.product_id=p.id),0) AS toplam "
                "FROM products p")

    @app.route('/')
    def panel():
        c = db()
        kritik = c.execute(
            "SELECT * FROM (" + toplam_stok_sorgusu() + " WHERE p.active=1) "
            "WHERE toplam<=0 OR (min_milli IS NOT NULL AND toplam<=min_milli) ORDER BY toplam, name LIMIT 8").fetchall()
        kritik_say = c.execute(
            "SELECT COUNT(*) n FROM (" + toplam_stok_sorgusu() + " WHERE p.active=1) "
            "WHERE toplam<=0 OR (min_milli IS NOT NULL AND toplam<=min_milli)").fetchone()['n']
        biten = c.execute(
            "SELECT COUNT(*) n FROM (" + toplam_stok_sorgusu() + " WHERE p.active=1) WHERE toplam<=0").fetchone()['n']
        urun_say = c.execute('SELECT COUNT(*) n FROM products WHERE active=1').fetchone()['n']
        son = c.execute("SELECT m.*, p.name pname, l.code lcode, u.username FROM stock_movements m "
                        "JOIN products p ON p.id=m.product_id JOIN locations l ON l.id=m.location_id "
                        "LEFT JOIN users u ON u.id=m.user_id ORDER BY m.id DESC LIMIT 5").fetchall()
        return render_template('panel.html', kritik=kritik, kritik_say=kritik_say, biten=biten,
                               urun_say=urun_say, son=son)

    @app.route('/ara')
    def ara():
        """Üst arama ve okuyucu alanı: kod çözülürse doğrudan ürüne/konuma, değilse liste."""
        q = request.args.get('q', '').strip()
        sonra = request.args.get('git', '')
        if not q:
            return redirect(url_for('urunler'))
        r = stok.kod_coz(db(), q)
        if r['tur'] == 'urun' and len(r['ids']) == 1:
            if sonra in ('giris', 'cikis'):
                return redirect(url_for('stok_islem', yon=sonra, urun=r['ids'][0]))
            return redirect(url_for('urun_detay', pid=r['ids'][0]))
        if r['tur'] == 'konum':
            return redirect(url_for('konumlar', _anchor='k%d' % r['ids'][0]))
        return redirect(url_for('urunler', q=q, git=sonra))

    @app.route('/P/<kod>')
    def qr_inis(kod):
        r = stok.kod_coz(db(), kod)
        if r['tur'] == 'urun':
            return redirect(url_for('urun_detay', pid=r['ids'][0]))
        abort(404)

    # ---------------------------------------------------------------- ürünler
    def urun_ara(c, q, durum):
        where, par = [], []
        if durum == 'pasif':
            where.append('p.active=0')
        else:
            where.append('p.active=1')
        for kelime in arama_kelimeleri(q):
            where.append("(arama_norm(p.name) LIKE ? OR arama_norm(p.sku) LIKE ? OR arama_norm(COALESCE(p.brand,'')) LIKE ? "
                         "OR EXISTS(SELECT 1 FROM product_codes k WHERE k.product_id=p.id AND k.code_norm LIKE ?))")
            k = '%' + stok.arama_norm(kelime) + '%'
            par += [k, k, k, '%' + stok.norm(kelime) + '%']
        sql = ("SELECT * FROM (" + toplam_stok_sorgusu() + " WHERE " + ' AND '.join(where) +
               ") ORDER BY name COLLATE NOCASE LIMIT 200")
        return c.execute(sql, par).fetchall()

    def arama_kelimeleri(q):
        return [k for k in re.split(r'\s+', (q or '').strip()) if k]

    @app.route('/urunler')
    def urunler():
        q = request.args.get('q', '').strip()
        durum = request.args.get('durum', 'aktif')
        liste = urun_ara(db(), q, durum)
        return render_template('urunler.html', liste=liste, q=q, durum=durum, git=request.args.get('git', ''))

    def urun_formu_oku(f):
        ad = f.get('name', '').strip()
        if not ad:
            raise stok.StokHatasi('Ürün adı boş olamaz.')
        kdv = f.get('tax', '20').strip().replace(',', '.')
        if not re.fullmatch(r'\d{1,2}(\.\d{1,2})?', kdv):
            raise stok.StokHatasi('KDV oranı anlaşılamadı.')
        min_s = f.get('min', '').strip()
        return dict(name=ad, brand=f.get('brand', '').strip() or None, sku=f.get('sku', '').strip() or None,
                    buy=para_oku(f.get('buy')), sell=para_oku(f.get('sell')), tax_bp=int(round(float(kdv) * 100)),
                    min_milli=miktar_oku(min_s) if min_s and min_s != '0' else None,
                    notes=f.get('notes', '').strip() or None,
                    usta=para_oku(f.get('usta')) if f.get('usta', '').strip() else None,
                    toptan=para_oku(f.get('toptan')) if f.get('toptan', '').strip() else None)

    def kod_satirlari(f, urun_id):
        """Forma yazılan ek kodları kaydeder; ilk hatada durur."""
        for alan, tur in (('barkod', None), ('mpn', 'mpn'), ('oem', 'oem')):
            v = f.get(alan, '').strip()
            if not v:
                continue
            if alan == 'barkod':
                n = stok.norm(v)
                tur = 'ean13' if (len(n) == 13 and n.isdigit() and stok.ean13_gecerli(n)) else 'barkod'
            stok.kod_ekle(db(), urun_id, tur, v)

    @app.route('/urun/yeni', methods=['GET', 'POST'])
    def urun_yeni():
        c = db()
        if request.method == 'POST':
            f = request.form
            try:
                d = urun_formu_oku(f)
                ilk = f.get('ilk', '').strip()
                ilk_m = miktar_oku(ilk) if ilk and ilk != '0' else 0
                konum = int(f.get('konum') or 0)
                with stok.islem(c):
                    pid = stok.urun_ekle(c, d['name'], d['sku'], d['brand'], d['buy'], d['sell'], d['min_milli'])
                    c.execute('UPDATE products SET tax_bp=?, notes=?, price_usta=?, price_toptan=? WHERE id=?',
                              (d['tax_bp'], d['notes'], d['usta'], d['toptan'], pid))
                    kod_satirlari(f, pid)
                    if ilk_m:
                        stok.hareket(c, pid, konum, ilk_m, 'ilk_stok', g.user['id'], 'Ürün açılışı',
                                     anahtar='yeni-' + f.get('_anahtar', uuid.uuid4().hex),
                                     maliyet=d['buy'] or None)
                    denetle(c, 'olustur', 'product', pid, None, d['name'])
                flash('Ürün eklendi.', 'ok')
                return redirect(url_for('urun_detay', pid=pid))
            except stok.StokHatasi as e:
                flash(str(e), 'hata')
            except ValueError:
                flash('Konum seçimi anlaşılamadı.', 'hata')
        return render_template('urun_form.html', u=None, form=request.form, konumlar=aktif_konumlar(c),
                               anahtar=uuid.uuid4().hex)

    def urun_getir(pid):
        u = db().execute('SELECT * FROM products WHERE id=?', (pid,)).fetchone()
        if not u:
            abort(404)
        return u

    @app.route('/urun/<int:pid>')
    def urun_detay(pid):
        c = db()
        u = urun_getir(pid)
        stoklar = c.execute("SELECT s.qty_milli, l.id lid, l.code, l.name FROM stock s JOIN locations l ON l.id=s.location_id "
                            "WHERE s.product_id=? AND s.qty_milli<>0 ORDER BY l.code", (pid,)).fetchall()
        toplam = sum(s['qty_milli'] for s in stoklar)
        kodlar = c.execute('SELECT * FROM product_codes WHERE product_id=? ORDER BY id', (pid,)).fetchall()
        hareketler = c.execute(
            "SELECT m.*, l.code lcode, us.username FROM stock_movements m JOIN locations l ON l.id=m.location_id "
            "LEFT JOIN users us ON us.id=m.user_id WHERE m.product_id=? ORDER BY m.id DESC LIMIT 15", (pid,)).fetchall()
        iptal_edilen = {r['reverses_id'] for r in c.execute(
            'SELECT reverses_id FROM stock_movements WHERE product_id=? AND reverses_id IS NOT NULL', (pid,))}
        birim = c.execute('SELECT name FROM units WHERE id=?', (u['unit_id'],)).fetchone()['name']
        return render_template('urun.html', u=u, stoklar=stoklar, toplam=toplam, kodlar=kodlar,
                               hareketler=hareketler, iptal_edilen=iptal_edilen, birim=birim,
                               muadiller=katalog.muadilleri(c, pid), uyumlar=katalog.uyumlar(c, pid),
                               tedarikciler=c.execute('SELECT id,name FROM suppliers WHERE active=1 ORDER BY name COLLATE NOCASE').fetchall())

    @app.route('/urun/<int:pid>/duzenle', methods=['GET', 'POST'])
    def urun_duzenle(pid):
        c = db()
        u = urun_getir(pid)
        if request.method == 'POST':
            try:
                d = urun_formu_oku(request.form)
                with stok.islem(c):
                    try:
                        c.execute('UPDATE products SET name=?, brand=?, sku=?, buy_price=?, sell_price=?, tax_bp=?, '
                                  'min_milli=?, notes=?, price_usta=?, price_toptan=? WHERE id=?',
                                  (d['name'], d['brand'], d['sku'] or u['sku'], d['buy'], d['sell'], d['tax_bp'],
                                   d['min_milli'], d['notes'], d['usta'], d['toptan'], pid))
                    except sqlite3.IntegrityError:
                        raise stok.StokHatasi('Bu SKU başka üründe kullanılıyor.')
                    denetle(c, 'duzenle', 'product', pid,
                            '%s | alış %s | satış %s' % (u['name'], u['buy_price'], u['sell_price']),
                            '%s | alış %s | satış %s' % (d['name'], d['buy'], d['sell']))
                flash('Kaydedildi.', 'ok')
                return redirect(url_for('urun_detay', pid=pid))
            except stok.StokHatasi as e:
                flash(str(e), 'hata')
        return render_template('urun_form.html', u=u, form=request.form if request.method == 'POST' else None,
                               konumlar=[], anahtar='')

    @app.route('/urun/<int:pid>/kod', methods=['POST'])
    def urun_kod(pid):
        urun_getir(pid)
        tur = request.form.get('tur', '')
        kod = request.form.get('kod', '')
        if tur not in ('barkod', 'mpn', 'oem', 'muadil'):
            abort(400, 'Kod türü anlaşılamadı.')
        try:
            if tur == 'barkod':
                n = stok.norm(kod)
                tur = 'ean13' if (len(n) == 13 and n.isdigit() and stok.ean13_gecerli(n)) else 'barkod'
            stok.kod_ekle(db(), pid, tur, kod)
            flash('Kod eklendi.', 'ok')
        except stok.StokHatasi as e:
            flash(str(e), 'hata')
        return redirect(url_for('urun_detay', pid=pid))

    @app.route('/urun/<int:pid>/kod/<int:kid>/sil', methods=['POST'])
    def urun_kod_sil(pid, kid):
        c = db()
        k = c.execute('SELECT * FROM product_codes WHERE id=? AND product_id=?', (kid, pid)).fetchone()
        if not k:
            abort(404)
        if k['kind'] == 'sistem':
            flash('Sistem kodu silinemez; etiketler bu koda dayanır.', 'hata')
        else:
            with stok.islem(c):
                c.execute('DELETE FROM product_codes WHERE id=?', (kid,))
            flash('Kod silindi.', 'ok')
        return redirect(url_for('urun_detay', pid=pid))

    @app.route('/urun/<int:pid>/durum', methods=['POST'])
    def urun_durum(pid):
        c = db()
        u = urun_getir(pid)
        yeni = 0 if u['active'] else 1
        if yeni == 0:
            t = c.execute('SELECT COALESCE(SUM(qty_milli),0) t FROM stock WHERE product_id=?', (pid,)).fetchone()['t']
            if t != 0:
                flash('Stoğu olan ürün pasife alınamaz. Önce stoğu sıfırlayın.', 'hata')
                return redirect(url_for('urun_detay', pid=pid))
        with stok.islem(c):
            c.execute('UPDATE products SET active=? WHERE id=?', (yeni, pid))
            denetle(c, 'aktif' if yeni else 'pasif', 'product', pid)
        flash('Ürün geri alındı.' if yeni else 'Ürün pasife alındı. "Silinenler" listesinden geri getirebilirsiniz.', 'ok')
        return redirect(url_for('urun_detay', pid=pid))

    # ---------------------------------------------------------------- stok işlemleri
    @app.route('/islem')
    def islem_sec():
        return render_template('islem_sec.html')

    GIRIS = [('giris', 'Mal girişi'), ('iade', 'Müşteri iadesi')]
    CIKIS = [('satis', 'Satıldı'), ('ic_kullanim', 'Atölyede kullanıldı'), ('fire', 'Fire / hasar'), ('alis_iadesi', 'Tedarikçiye iade')]

    @app.route('/stok/<yon>', methods=['GET', 'POST'])
    def stok_islem(yon):
        if yon not in ('giris', 'cikis'):
            abort(404)
        c = db()
        turler = GIRIS if yon == 'giris' else CIKIS
        konumlar = aktif_konumlar(c)
        pid = request.values.get('urun', type=int)
        u = c.execute('SELECT * FROM products WHERE id=? AND active=1', (pid,)).fetchone() if pid else None
        if request.method == 'POST' and u:
            f = request.form
            try:
                tur = f.get('tur') or turler[0][0]
                if tur not in dict(turler):
                    abort(400, 'İşlem türü anlaşılamadı.')
                m = miktar_oku(f.get('miktar'))
                konum = int(f.get('konum') or (konumlar[0]['id'] if len(konumlar) == 1 else 0))
                maliyet = para_oku(f.get('maliyet')) or None if (yon == 'giris' and tur == 'giris') else None
                fiyat = para_oku(f.get('fiyat')) if (tur in ('satis', 'iade') and f.get('fiyat', '').strip()) else None
                hid = stok.hareket(c, u['id'], konum, m if yon == 'giris' else -m, tur, g.user['id'],
                                   f.get('not', '').strip() or None, anahtar='ui-' + f.get('_anahtar', ''),
                                   maliyet=maliyet, fiyat=fiyat)
                if yon == 'giris' and tur == 'giris' and maliyet:
                    with stok.islem(c):
                        c.execute('UPDATE products SET buy_price=? WHERE id=?', (maliyet, u['id']))
                yeni = stok.stok(c, u['id'], konum)
                flash('%s: %s %s. Şimdi %s.' % (u['name'], stok.miktar_yaz(m),
                                              'eklendi' if yon == 'giris' else 'düşüldü', stok.miktar_yaz(yeni)), 'ok')
                return redirect(url_for('stok_islem', yon=yon, son=hid))
            except stok.StokHatasi as e:
                flash(str(e), 'hata')
            except ValueError:
                flash('Konum seçimi anlaşılamadı.', 'hata')
        son = None
        if not u and request.args.get('son', type=int):
            son = c.execute('SELECT m.id, m.type FROM stock_movements m WHERE m.id=? AND m.type<>\'iptal\' AND NOT EXISTS '
                            '(SELECT 1 FROM stock_movements r WHERE r.reverses_id=m.id)', (request.args.get('son', type=int),)).fetchone()
        stoklar = []
        if u:
            stoklar = c.execute("SELECT s.qty_milli, l.id lid, l.code FROM stock s JOIN locations l ON l.id=s.location_id "
                                "WHERE s.product_id=? AND s.qty_milli<>0 ORDER BY l.code", (u['id'],)).fetchall()
        return render_template('stok_islem.html', yon=yon, turler=turler, konumlar=konumlar, u=u, stoklar=stoklar,
                               form=request.form if request.method == 'POST' else None, anahtar=uuid.uuid4().hex, son=son)

    # ---------------------------------------------------------------- raporlar (yalnız yönetici: maliyet/kâr içerir)
    SATIS_SQL = ("FROM stock_movements m JOIN products p ON p.id=m.product_id "
                 "WHERE m.type IN ('satis','iade') AND m.ts>=? AND m.ts<? "
                 "AND NOT EXISTS (SELECT 1 FROM stock_movements r WHERE r.reverses_id=m.id)")

    def tarih_oku(s, varsayilan):
        try:
            return datetime.strptime(s, '%Y-%m-%d').date()
        except (TypeError, ValueError):
            return varsayilan

    @app.route('/rapor')
    def rapor():
        yonetici_gerek()
        c = db()
        bugun = datetime.now(TR).date()
        bas = tarih_oku(request.args.get('bas'), bugun.replace(day=1))
        bit = tarih_oku(request.args.get('bit'), bugun)
        if bit < bas:
            bas, bit = bit, bas
        # yerel gün sınırları -> UTC
        utc = lambda d: (datetime(d.year, d.month, d.day, tzinfo=TR).astimezone(timezone.utc)).strftime('%Y-%m-%dT%H:%M:%S')
        aralik = (utc(bas), utc(bit + timedelta(days=1)))
        # işaret: satış -delta (adet), iade +delta (düşülür). KDV hariç = fiyat*10000/(10000+kdv)
        net = '(-m.delta_milli)'                                     # satışta +adet, iadede -adet (iade düşülür)
        kalemler = ("SELECT p.id, p.name, p.sku, SUM(%s) adet, "
                    "SUM(%s * m.unit_price * 1.0 / 1000) brut, "
                    "SUM(%s * m.unit_price * 10000.0 / (10000 + p.tax_bp) / 1000) net_ciro, "
                    "SUM(%s * COALESCE(m.unit_cost,0) * 1.0 / 1000) maliyet, "
                    "SUM(CASE WHEN m.unit_cost IS NULL OR m.unit_cost=0 THEN 1 ELSE 0 END) maliyetsiz " % (net, net, net, net)
                    + SATIS_SQL + " GROUP BY p.id")
        satir = c.execute("SELECT * FROM (" + kalemler + ") ORDER BY net_ciro DESC", aralik).fetchall()
        toplam = {k: sum((r[k] or 0) for r in satir) for k in ('brut', 'net_ciro', 'maliyet', 'maliyetsiz')}
        toplam['kar'] = toplam['net_ciro'] - toplam['maliyet']
        fiyatsiz = c.execute("SELECT COUNT(*) FROM stock_movements m WHERE m.type='satis' AND m.unit_price IS NULL AND m.ts>=? AND m.ts<?",
                             aralik).fetchone()[0]
        deger = c.execute("SELECT COALESCE(SUM(s.qty_milli * p.avg_cost / 1000.0),0) maliyet, "
                          "COALESCE(SUM(s.qty_milli * p.sell_price * 10000.0 / (10000 + p.tax_bp) / 1000),0) satis "
                          "FROM stock s JOIN products p ON p.id=s.product_id WHERE p.active=1 AND s.qty_milli>0").fetchone()
        dusuk = c.execute("SELECT * FROM (" + toplam_stok_sorgusu() + " WHERE p.active=1) "
                          "WHERE toplam<=0 OR (min_milli IS NOT NULL AND toplam<=min_milli) ORDER BY toplam, name LIMIT 50").fetchall()
        hareketsiz = c.execute(
            "SELECT * FROM (" + toplam_stok_sorgusu() + " WHERE p.active=1) t WHERE toplam>0 AND NOT EXISTS ("
            "SELECT 1 FROM stock_movements m WHERE m.product_id=t.id AND m.type='satis' AND m.ts>=?) ORDER BY toplam*avg_cost DESC LIMIT 30",
            (utc(bugun - timedelta(days=90)),)).fetchall()
        alacak = c.execute(
            "SELECT COALESCE(SUM(b),0) FROM (SELECT (SELECT COALESCE(SUM(total),0) FROM sales WHERE customer_id=m.id AND payment='veresiye' AND status='tamam') "
            "- (SELECT COALESCE(SUM(amount),0) FROM payments WHERE customer_id=m.id AND status='tamam') b FROM customers m) WHERE b>0").fetchone()[0]
        # liste fiyatı (perakende) KDV hariç, ortalama maliyetin %15'inden az kâr bırakıyorsa
        dusuk_marj = c.execute(
            "SELECT id, name, sku, avg_cost, sell_price, sell_price*10000.0/(10000+tax_bp) net FROM products "
            "WHERE active=1 AND avg_cost>0 AND sell_price>0 AND sell_price*10000.0/(10000+tax_bp) < avg_cost*1.15 "
            "ORDER BY (sell_price*10000.0/(10000+tax_bp))/avg_cost LIMIT 30").fetchall()
        return render_template('rapor.html', bas=bas, bit=bit, bugun=bugun, satir=satir, toplam=toplam, fiyatsiz=fiyatsiz,
                               deger=deger, dusuk=dusuk, hareketsiz=hareketsiz, timedelta=timedelta, alacak=alacak,
                               dusuk_marj=dusuk_marj)

    # ---------------------------------------------------------------- CSV ile ürün aktarma (yönetici)
    @app.route('/ice-aktar/ornek.csv')
    def ice_aktar_ornek():
        yonetici_gerek()
        return Response('\ufeff' + iceaktar.ORNEK, mimetype='text/csv; charset=utf-8',
                        headers={'Content-Disposition': 'attachment; filename=envanter-ornek.csv'})

    @app.route('/ice-aktar', methods=['GET', 'POST'])
    def ice_aktar():
        yonetici_gerek()
        c = db()
        konumlar = {stok.norm(k['code']): k['id'] for k in aktif_konumlar(c)}
        metin = None
        if request.method == 'POST':
            try:
                if request.form.get('adim') == 'uygula':
                    metin = request.form.get('metin', '')
                    satirlar, _ = iceaktar.oku(metin)
                    eklenen, hatalar = iceaktar.uygula(c, satirlar, g.user['id'], konumlar)
                    denetle(c, 'csv_aktar', 'product', None, None, '%d eklendi, %d hatalı' % (eklenen, len(hatalar)))
                    return render_template('ice_aktar.html', sonuc=(eklenen, hatalar), onizle=None, metin=None)
                dosya = request.files.get('dosya')
                veri = dosya.read(3 * 1024 * 1024 + 1) if dosya and dosya.filename else b''
                if len(veri) > 3 * 1024 * 1024:
                    raise stok.StokHatasi('Dosya 3 MB sınırından büyük.')
                metin = iceaktar.metni_coz(veri)
                satirlar, bilinmeyen = iceaktar.oku(metin)
                var = {r[0] for r in c.execute('SELECT sku FROM products')}
                gorulen, onizle = set(), []
                for s in satirlar:
                    sku = s['v'].get('sku', '').strip()
                    sorun = None
                    if not s['v'].get('name', '').strip():
                        sorun = 'ad boş'
                    elif sku and (sku in var or sku in gorulen):
                        sorun = 'bu kod zaten var'
                    gorulen.add(sku)
                    onizle.append((s, sorun))
                return render_template('ice_aktar.html', sonuc=None, onizle=onizle, metin=metin, bilinmeyen=bilinmeyen)
            except stok.StokHatasi as e:
                flash(str(e), 'hata')
        return render_template('ice_aktar.html', sonuc=None, onizle=None, metin=None)

    # ---------------------------------------------------------------- konum değiştirme (transfer)
    @app.route('/transfer', methods=['GET', 'POST'])
    def transfer():
        c = db()
        konumlar = aktif_konumlar(c)
        q = request.values.get('q', '').strip()
        pid = request.values.get('urun', type=int)
        if q and not pid:
            r = stok.kod_coz(c, q)
            if r['tur'] == 'urun' and len(r['ids']) == 1:
                return redirect(url_for('transfer', urun=r['ids'][0]))
        u = c.execute('SELECT * FROM products WHERE id=? AND active=1', (pid,)).fetchone() if pid else None
        if request.method == 'POST' and u:
            f = request.form
            try:
                m = miktar_oku(f.get('miktar'))
                kaynak, hedef = int(f.get('kaynak') or 0), int(f.get('hedef') or 0)
                stok.transfer(c, u['id'], kaynak, hedef, m, g.user['id'], f.get('not', '').strip() or None,
                              anahtar='ui-' + f.get('_anahtar', ''))
                flash('%s: %s taşındı.' % (u['name'], stok.miktar_yaz(m)), 'ok')
                return redirect(url_for('transfer'))
            except stok.StokHatasi as e:
                flash(str(e), 'hata')
            except ValueError:
                flash('Konum seçimi anlaşılamadı.', 'hata')
        adaylar = urun_ara(c, q, 'aktif') if q and not u else []
        stoklar = []
        if u:
            stoklar = c.execute("SELECT s.qty_milli, l.id lid, l.code FROM stock s JOIN locations l ON l.id=s.location_id "
                                "WHERE s.product_id=? AND s.qty_milli>0 ORDER BY l.code", (u['id'],)).fetchall()
        return render_template('transfer.html', u=u, q=q, adaylar=adaylar, konumlar=konumlar, stoklar=stoklar,
                               form=request.form if request.method == 'POST' else None, anahtar=uuid.uuid4().hex)

    # ---------------------------------------------------------------- sayım
    @app.route('/sayim', methods=['GET', 'POST'])
    def sayimlar():
        c = db()
        if request.method == 'POST':
            ad = request.form.get('ad', '').strip() or 'Sayım ' + datetime.now().strftime('%d.%m.%Y')
            return redirect(url_for('sayim', sid=stok.sayim_ac(c, ad[:80], g.user['id'])))
        liste = c.execute('SELECT o.*, (SELECT COUNT(*) FROM count_lines WHERE session_id=o.id) satir '
                          'FROM count_sessions o ORDER BY o.id DESC LIMIT 50').fetchall()
        return render_template('sayimlar.html', liste=liste)

    @app.route('/sayim/<int:sid>', methods=['GET', 'POST'])
    def sayim(sid):
        c = db()
        o = c.execute('SELECT * FROM count_sessions WHERE id=?', (sid,)).fetchone()
        if not o:
            abort(404)
        konumlar = aktif_konumlar(c)
        q = request.values.get('q', '').strip()
        pid = request.values.get('urun', type=int)
        if request.method == 'POST' and request.form.get('islem') in ('onayla', 'iptal'):
            yonetici_gerek()
            try:
                if request.form['islem'] == 'onayla':
                    farklar = stok.sayim_onayla(c, sid, g.user['id'])
                    denetle(c, 'sayim_onay', 'count_sessions', sid, None, '%d fark' % len(farklar))
                    flash('Sayım onaylandı: %d üründe fark düzeltildi.' % len(farklar), 'ok')
                else:
                    with stok.islem(c):
                        c.execute("UPDATE count_sessions SET status='iptal' WHERE id=? AND status='acik'", (sid,))
                    flash('Sayım iptal edildi; stokta değişiklik yapılmadı.', 'ok')
            except stok.StokHatasi as e:
                flash(str(e), 'hata')
            return redirect(url_for('sayim', sid=sid))
        if q and not pid:
            r = stok.kod_coz(c, q)
            if r['tur'] == 'urun' and len(r['ids']) == 1:
                return redirect(url_for('sayim', sid=sid, urun=r['ids'][0]))
        u = c.execute('SELECT * FROM products WHERE id=? AND active=1', (pid,)).fetchone() if pid else None
        if request.method == 'POST' and u:
            try:
                f = request.form
                s = f.get('sayilan', '').strip().replace(' ', '')
                if ',' in s:
                    s = s.replace('.', '').replace(',', '.')
                if not re.fullmatch(r'\d+(\.\d{1,3})?', s):
                    raise stok.StokHatasi('Sayılan miktar anlaşılamadı. Hiç yoksa 0 yazın.')
                konum = int(f.get('konum') or (konumlar[0]['id'] if len(konumlar) == 1 else 0))
                stok.sayim_say(c, sid, u['id'], konum, int(round(float(s) * 1000)), g.user['id'])
                flash('%s sayıldı.' % u['name'], 'ok')
                return redirect(url_for('sayim', sid=sid))
            except stok.StokHatasi as e:
                flash(str(e), 'hata')
            except ValueError:
                flash('Konum seçimi anlaşılamadı.', 'hata')
        adaylar = urun_ara(c, q, 'aktif') if q and not u else []
        satirlar = c.execute('SELECT l.*, p.name, p.sku, k.code konum, '
                             '(SELECT qty_milli FROM stock s WHERE s.product_id=l.product_id AND s.location_id=l.location_id) simdi '
                             'FROM count_lines l JOIN products p ON p.id=l.product_id JOIN locations k ON k.id=l.location_id '
                             'WHERE l.session_id=? ORDER BY l.counted_at DESC', (sid,)).fetchall()
        mevcut = None
        if u:
            mevcut = c.execute('SELECT s.qty_milli, l.id lid, l.code FROM stock s JOIN locations l ON l.id=s.location_id '
                               'WHERE s.product_id=? AND s.qty_milli<>0 ORDER BY l.code', (u['id'],)).fetchall()
        return render_template('sayim.html', o=o, u=u, q=q, adaylar=adaylar, konumlar=konumlar, satirlar=satirlar, mevcut=mevcut,
                               form=request.form if request.method == 'POST' else None)

    @app.route('/hareketler')
    def hareketler():
        c = db()
        tur = request.args.get('tur', '')
        sayfa = max(request.args.get('s', 1, type=int), 1)
        where, par = '', []
        if tur in TUR_AD:
            where, par = 'WHERE m.type=?', [tur]
        satirlar = c.execute(
            "SELECT m.*, p.name pname, l.code lcode, u.username FROM stock_movements m "
            "JOIN products p ON p.id=m.product_id JOIN locations l ON l.id=m.location_id "
            "LEFT JOIN users u ON u.id=m.user_id " + where + " ORDER BY m.id DESC LIMIT 51 OFFSET ?",
            par + [(sayfa - 1) * 50]).fetchall()
        iptal_edilen = {r['reverses_id'] for r in c.execute(
            'SELECT reverses_id FROM stock_movements WHERE reverses_id IS NOT NULL')}
        return render_template('hareketler.html', satirlar=satirlar[:50], daha=len(satirlar) > 50, sayfa=sayfa,
                               tur=tur, turlar=TUR_AD, iptal_edilen=iptal_edilen)

    @app.route('/hareket/<int:hid>/iptal', methods=['POST'])
    def hareket_iptal(hid):
        try:
            m = db().execute('SELECT doc_type, doc_id FROM stock_movements WHERE id=?', (hid,)).fetchone()
            if m and m['doc_type'] == 'sale':
                raise stok.StokHatasi('Bu hareket bir fişe ait; fişin tamamı Fiş sayfasından iptal edilir.')
            stok.iptal(db(), hid, g.user['id'], request.form.get('not', '').strip() or None)
            flash('Hareket iptal edildi (ters kayıt yazıldı).', 'ok')
        except stok.StokHatasi as e:
            flash(str(e), 'hata')
        dön = request.form.get('don', '')
        return redirect(dön if dön.startswith('/') and not dön.startswith('//') else url_for('hareketler'))


    # ---------------------------------------------------------------- etiket köprüsü (bulutta yazıcı sunucuya takılı değil)
    # Tezgâhtaki bilgisayarda çalışan küçük program (scripts/kopru.py) buraya belirteçle bağlanır, sıradaki etiketi alır,
    # yazıcıya (USB / Windows / Bluetooth COM) gönderir ve sonucu bildirir. Bağlantıyı hep köprü başlatır: modem ayarı gerekmez.
    ESKI_SN, ZAMAN_ASIMI_SN = 7 * 86400, 90

    def simdi_s(): return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S')

    def belirtec_ozeti(b): return hashlib.sha256(b.encode()).hexdigest()

    def kopru_son_gorulme(c):
        r = c.execute("SELECT value FROM settings WHERE key='kopru_son'").fetchone()
        try:
            return int(datetime.now(timezone.utc).timestamp() - datetime.strptime(r['value'], '%Y-%m-%dT%H:%M:%S').replace(tzinfo=timezone.utc).timestamp()) if r else None
        except (ValueError, TypeError):
            return None

    def kuyruga_ekle(c, veri, baslik):
        if c.execute("SELECT COUNT(*) FROM print_jobs WHERE status IN ('bekliyor','alindi')").fetchone()[0] >= 100:
            return 'Yazdırma kuyruğunda çok fazla bekleyen iş var; köprü çalışıyor mu bakın.', 'hata'
        if len(veri) > 2 * 1024 * 1024:
            return 'Etiket çok büyük.', 'hata'
        with stok.islem(c):
            c.execute("DELETE FROM print_jobs WHERE created_at < strftime('%Y-%m-%dT%H:%M:%S','now','-7 days')")
            c.execute('INSERT INTO print_jobs(title,payload,user_id) VALUES(?,?,?)', (baslik[:80], veri, g.user['id']))
        s = kopru_son_gorulme(c)
        if s is not None and s < 30:
            return 'Etiket kuyruğa eklendi; birkaç saniye içinde basılır.', 'ok'
        return 'Etiket kuyruğa eklendi ama yazıcı köprüsü şu an bağlı görünmüyor. Tezgâh bilgisayarında köprü çalışınca basılır.', 'hata'

    def kopru_kimlik():
        b = request.headers.get('Authorization', '')
        c = db()
        r = c.execute("SELECT value FROM settings WHERE key='kopru_belirtec'").fetchone()
        if not b.startswith('Bearer ') or not r or not secrets.compare_digest(belirtec_ozeti(b[7:].strip()), r['value']):
            return None
        return c

    def kopru_isaretle(c):
        s = kopru_son_gorulme(c)
        if s is None or s >= 15:                              # her istekte yazma olmasın
            with stok.islem(c):
                c.execute("INSERT INTO settings(key,value) VALUES('kopru_son',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (simdi_s(),))

    @app.route('/api/kopru/al', methods=['POST'])
    def api_kopru_al():
        c = kopru_kimlik()
        if c is None:
            return jsonify(hata='belirtec'), 401
        kopru_isaretle(c)
        with stok.islem(c):
            c.execute("UPDATE print_jobs SET status='bekliyor' WHERE status='alindi' AND claimed_at < strftime('%Y-%m-%dT%H:%M:%S','now',?)",
                      ('-%d seconds' % ZAMAN_ASIMI_SN,))
            j = c.execute("SELECT id,title,payload FROM print_jobs WHERE status='bekliyor' ORDER BY id LIMIT 1").fetchone()
            if j:
                c.execute("UPDATE print_jobs SET status='alindi', claimed_at=? WHERE id=?", (simdi_s(), j['id']))
        if not j:
            return jsonify(is_=None)
        return jsonify(is_={'id': j['id'], 'baslik': j['title'], 'veri': base64.b64encode(j['payload']).decode()})

    @app.route('/api/kopru/ping', methods=['POST'])
    def api_kopru_ping():
        c = kopru_kimlik()
        if c is None:
            return jsonify(hata='belirtec'), 401
        kopru_isaretle(c)
        return jsonify(ok=True, ad=ayar(c, 'etiket_en') + 'x' + ayar(c, 'etiket_boy'))

    @app.route('/api/kopru/bitti', methods=['POST'])
    def api_kopru_bitti():
        c = kopru_kimlik()
        if c is None:
            return jsonify(hata='belirtec'), 401
        d = request.get_json(silent=True)
        if not isinstance(d, dict) or not isinstance(d.get('id'), int):
            return jsonify(hata='gecersiz'), 400
        with stok.islem(c):
            n = c.execute("UPDATE print_jobs SET status=?, done_at=?, message=? WHERE id=? AND status='alindi'",
                          ('basildi' if d.get('ok') else 'hata', simdi_s(), str(d.get('mesaj', ''))[:200], d['id'])).rowcount
        return jsonify(ok=bool(n))

    @app.route('/ayarlar/kopru-belirteci', methods=['POST'])
    def kopru_belirteci_yeni():
        yonetici_gerek()
        b = 'kp_' + secrets.token_urlsafe(24)
        with stok.islem(db()):
            db().execute("INSERT INTO settings(key,value) VALUES('kopru_belirtec',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (belirtec_ozeti(b),))
        session['yeni_belirtec'] = b                       # yalnız bir kez gösterilir
        return redirect(url_for('ayarlar', _anchor='kopru'))

    # ---------------------------------------------------------------- etiket / yazıcı
    def ayar(c, anahtar):
        if app.config['BULUT'] and anahtar == 'taban_adres':
            r = c.execute('SELECT value FROM settings WHERE key=?', (anahtar,)).fetchone()
            return (r['value'] if r else '') or app.config['TABAN_ADRES']
        if app.config['BULUT'] and anahtar in ('yazici_tur', 'yazici_ad'):      # bulutta sunucuya yazıcı takılı değil; .env etkisiz
            r = c.execute('SELECT value FROM settings WHERE key=?', (anahtar,)).fetchone()
            return r['value'] if r else ('yok' if anahtar == 'yazici_tur' else '')
        if anahtar in ('yazici_tur', 'yazici_ad'):               # kurulumda .env'e yazıldıysa o geçerlidir
            tur, ad = yazici.ortamdan()
            if tur:
                return tur if anahtar == 'yazici_tur' else ad
        if anahtar == 'taban_adres' and not app.config['BULUT'] and os.environ.get('ENVANTER_ADRES', '').strip():
            return os.environ['ENVANTER_ADRES'].strip().rstrip('/')
        r = c.execute('SELECT value FROM settings WHERE key=?', (anahtar,)).fetchone()
        return r['value'] if r else etiket.VARSAYILAN.get(anahtar, '')

    def ayar_yaz(c, anahtar, deger):
        c.execute('INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',
                  (anahtar, deger))

    def etiket_hazirla(c, kod, baslik, alt, adet):
        """(önizleme resmi, yazıcıya gidecek bayt, QR adresi). 'yerel' kipte yazıcı kendi QR/barkod/yazı komutlarını
        kullanır (Servis Defteri'nde donanımda çalışan yol; Türkçe harfler ASCII'ye çevrilir). 'resim' kipte tüm
        etiket bitmap gider (Türkçe harfli, ama donanımda denenmedi)."""
        taban = ayar(c, 'taban_adres') or request.host_url
        en, boy, dpi = float(ayar(c, 'etiket_en')), float(ayar(c, 'etiket_boy')), int(ayar(c, 'etiket_dpi'))
        adres = etiket.qr_adresi(taban, kod)
        yerel = ayar(c, 'etiket_mod') != 'resim'
        resim = etiket.etiket_ciz(kod, etiket.ascii_ad(baslik) if yerel else baslik, alt, adres, en, boy, dpi)
        if yerel:
            veri = etiket.tspl_yerel(kod, baslik, alt, adres, ayar(c, 'etiket_en'), ayar(c, 'etiket_boy'),
                                     ayar(c, 'etiket_bosluk'), dpi, adet, int(ayar(c, 'etiket_x')),
                                     int(ayar(c, 'etiket_y')), int(ayar(c, 'etiket_yogunluk')))
        else:
            veri = etiket.tspl(resim, ayar(c, 'etiket_en'), ayar(c, 'etiket_boy'), ayar(c, 'etiket_bosluk'), adet,
                               ayar(c, 'etiket_ters') == '1')
        return resim, veri, adres

    def etiket_kaynagi(tur, nid):
        c = db()
        if tur == 'urun':
            u = urun_getir(nid)
            kod = 'P%07d' % nid
            return kod, u['name'], u['sku']
        k = c.execute('SELECT * FROM locations WHERE id=?', (nid,)).fetchone()
        if not k:
            abort(404)
        return 'L%07d' % nid, k['name'] or k['code'], k['code']

    def adet_oku():
        return min(max(request.values.get('adet', 1, type=int), 1), 99)

    @app.route('/etiket/<tur>/<int:nid>')
    def etiket_sayfa(tur, nid):
        if tur not in ('urun', 'konum'):
            abort(404)
        kod, baslik, alt = etiket_kaynagi(tur, nid)
        try:
            _, _, adres = etiket_hazirla(db(), kod, baslik, alt, 1)
            hata = None
        except ValueError as e:
            adres, hata = '', str(e)
        yazici = ayar(db(), 'yazici_tur')
        return render_template('etiket.html', tur=tur, nid=nid, kod=kod, baslik=baslik, adres=adres, hata=hata,
                               yazici=yazici, taban_bos=not ayar(db(), 'taban_adres'))

    @app.route('/etiket/<tur>/<int:nid>.png')
    def etiket_png(tur, nid):
        kod, baslik, alt = etiket_kaynagi(tur, nid)
        resim, _, _ = etiket_hazirla(db(), kod, baslik, alt, 1)
        return Response(etiket.png(resim, 2), mimetype='image/png', headers={'Cache-Control': 'no-store'})

    @app.route('/etiket/<tur>/<int:nid>.prn')
    def etiket_prn(tur, nid):
        kod, baslik, alt = etiket_kaynagi(tur, nid)
        _, veri, _ = etiket_hazirla(db(), kod, baslik, alt, adet_oku())
        return Response(veri, mimetype='application/octet-stream',
                        headers={'Content-Disposition': 'attachment; filename=%s.prn' % kod})

    @app.route('/etiket/<tur>/<int:nid>/yazdir', methods=['POST'])
    def etiket_yazdir(tur, nid):
        c = db()
        kod, baslik, alt = etiket_kaynagi(tur, nid)
        try:
            _, veri, _ = etiket_hazirla(c, kod, baslik, alt, adet_oku())
            if ayar(c, 'yazici_tur') == 'kopru':
                flash(*kuyruga_ekle(c, veri, baslik))
            else:
                ok, mesaj = yazici.gonder(veri, ayar(c, 'yazici_tur'), ayar(c, 'yazici_ad'))
                flash(mesaj, 'ok' if ok else 'hata')
        except ValueError as e:
            flash(str(e), 'hata')
        return redirect(url_for('etiket_sayfa', tur=tur, nid=nid))

    @app.route('/K/<kod>')
    def qr_konum(kod):
        r = stok.kod_coz(db(), kod)
        if r['tur'] == 'konum':
            return redirect(url_for('konumlar', _anchor='k%d' % r['ids'][0]))
        abort(404)


    # ---------------------------------------------------------------- telefon: tarama sayfası, katalog, çevrimdışı senkron
    GIRIS_TUR = dict(GIRIS)
    CIKIS_TUR = dict(CIKIS)

    @app.route('/depo')
    def depo():
        return render_template('depo.html', giris=GIRIS, cikis=CIKIS)

    @app.route('/sw.js')
    def sw():
        r = send_from_directory(app.static_folder, 'sw.js', mimetype='text/javascript')
        r.headers['Service-Worker-Allowed'] = '/'
        r.headers['Cache-Control'] = 'no-cache'
        return r

    @app.route('/manifest.webmanifest')
    def manifest():
        return jsonify(name='Envanter', short_name='Envanter', start_url='/depo', scope='/', display='standalone',
                       background_color='#eef0f2', theme_color='#1f5f99',
                       icons=[{'src': '/static/ikon-192.png', 'sizes': '192x192', 'type': 'image/png'},
                              {'src': '/static/ikon-512.png', 'sizes': '512x512', 'type': 'image/png'}])

    @app.route('/api/oturum')
    def api_oturum():
        return jsonify(kullanici=g.user['username'], rol=g.user['role'], csrf=csrf())

    @app.route('/api/katalog')
    def api_katalog():
        c = db()
        urunler = [dict(id=r['id'], ad=r['name'], sku=r['sku'], marka=r['brand'] or '', min=r['min_milli'])
                   for r in c.execute('SELECT id,name,sku,brand,min_milli FROM products WHERE active=1 ORDER BY name')]
        aktif = {u['id'] for u in urunler}
        kodlar = {}
        oncelik = {'sistem': 0, 'ean13': 0, 'upc': 0, 'barkod': 0, 'mpn': 2, 'oem': 2, 'muadil': 2}
        for r in c.execute('SELECT product_id, kind, code_norm FROM product_codes'):
            if r['product_id'] in aktif:
                kodlar.setdefault(r['code_norm'], []).append((oncelik.get(r['kind'], 2), r['product_id']))
        for u in c.execute('SELECT id, sku FROM products WHERE active=1'):
            kodlar.setdefault(stok.norm(u['sku']), []).append((1, u['id']))
        cozulmus = {}
        for n, liste in kodlar.items():
            en_iyi = min(o for o, _ in liste)                   # barkod/sistem > SKU > MPN/OEM (sunucudaki kod_coz ile aynı sıra)
            cozulmus[n] = sorted({p for o, p in liste if o == en_iyi})
        stoklar = {}
        for r in c.execute('SELECT product_id, location_id, qty_milli FROM stock WHERE qty_milli<>0'):
            stoklar.setdefault(str(r['product_id']), {})[str(r['location_id'])] = r['qty_milli']
        return jsonify(uretildi=datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'), urunler=urunler,
                       kodlar=cozulmus, stok=stoklar,
                       konumlar=[dict(id=k['id'], kod=k['code'], ad=k['name'] or k['code']) for k in aktif_konumlar(c)],
                       negatif=ayar(c, 'negatif_stok') == '1')

    @app.route('/api/senkron', methods=['POST'])
    def api_senkron():
        """Telefonda biriken işlemler. Her kayıt kendi anahtarıyla gönderilir: aynı kayıt iki kez gelirse
        ikinci kez işlenmez. Hata alan kayıt diğerlerini engellemez; sonuç satır satır döner."""
        veri = request.get_json(silent=True) or {}
        islemler = veri.get('islemler')
        if not isinstance(islemler, list) or len(islemler) > 200:
            return jsonify(hata='gecersiz'), 400
        c = db()
        konumlar = {k['id'] for k in aktif_konumlar(c)}
        sonuc = []
        for it in islemler:
            anahtar = str(it.get('anahtar', ''))[:80] if isinstance(it, dict) else ''
            try:
                if len(anahtar) < 8:
                    raise stok.StokHatasi('Kayıt kimliği geçersiz.')
                yon = it.get('yon')
                turler = GIRIS_TUR if yon == 'giris' else CIKIS_TUR if yon == 'cikis' else None
                if turler is None or it.get('tur') not in turler:
                    raise stok.StokHatasi('İşlem türü geçersiz.')
                m = it.get('miktar_milli')
                if not isinstance(m, int) or isinstance(m, bool) or not 0 < m <= 10 ** 9:
                    raise stok.StokHatasi('Miktar geçersiz.')
                pid, kid = it.get('urun'), it.get('konum')
                u = c.execute('SELECT * FROM products WHERE id=? AND active=1', (pid,)).fetchone() if isinstance(pid, int) else None
                if not u:
                    raise stok.StokHatasi('Ürün artık yok veya pasif.')
                if kid not in konumlar:
                    raise stok.StokHatasi('Konum artık yok veya bölümlere ayrılmış.')
                stok.hareket(c, pid, kid, m if yon == 'giris' else -m, it['tur'], g.user['id'],
                             (str(it.get('not') or '')[:200] or None), anahtar='tel-' + anahtar)
                sonuc.append(dict(anahtar=anahtar, ok=True, yeni=stok.stok(c, pid, kid), ad=u['name']))
            except stok.StokHatasi as e:
                sonuc.append(dict(anahtar=anahtar, ok=False, mesaj=str(e)))
        return jsonify(sonuc=sonuc)

    # ---------------------------------------------------------------- konumlar
    @app.route('/konumlar', methods=['GET', 'POST'])
    def konumlar():
        c = db()
        if request.method == 'POST':
            yonetici_gerek()
            kod = request.form.get('kod', '').strip()
            ust = request.form.get('ust', type=int)
            tur = request.form.get('tur', 'raf')
            if tur not in ('depo', 'raf', 'bolme'):
                abort(400)
            try:
                if not kod:
                    raise stok.StokHatasi('Konum kodu yazın. Örnek: A01 veya A01-02')
                stok.konum_ekle(c, kod, tur, ust, request.form.get('ad', '').strip() or None)
                flash('Konum eklendi.', 'ok')
            except stok.StokHatasi as e:
                flash(str(e), 'hata')
            return redirect(url_for('konumlar'))
        tum = c.execute(
            "SELECT l.*, COALESCE((SELECT SUM(qty_milli) FROM stock s WHERE s.location_id=l.id),0) toplam, "
            "(SELECT COUNT(*) FROM stock s WHERE s.location_id=l.id AND s.qty_milli<>0) cesit "
            "FROM locations l WHERE l.active=1 ORDER BY l.code").fetchall()
        return render_template('konumlar.html', tum=tum)

    # ---------------------------------------------------------------- kullanıcılar / ayarlar
    @app.route('/daha')
    def daha():
        return render_template('daha.html')

    @app.route('/kullanicilar', methods=['GET', 'POST'])
    def kullanicilar():
        yonetici_gerek()
        c = db()
        if request.method == 'POST':
            ad = request.form.get('username', '').strip()
            sifre = request.form.get('password', '')
            rol = request.form.get('role', 'personel')
            if rol not in ('yonetici', 'personel'):
                abort(400)
            if not ad or len(sifre) < 6:
                flash('Kullanıcı adı yazın; şifre en az 6 karakter olsun.', 'hata')
            else:
                try:
                    with stok.islem(c):
                        c.execute('INSERT INTO users(username,password_hash,role) VALUES(?,?,?)',
                                  (ad, generate_password_hash(sifre), rol))
                    flash('Kullanıcı eklendi.', 'ok')
                except sqlite3.IntegrityError:
                    flash('Bu kullanıcı adı var.', 'hata')
            return redirect(url_for('kullanicilar'))
        return render_template('kullanicilar.html', liste=c.execute('SELECT * FROM users ORDER BY username').fetchall())

    @app.route('/kullanici/<int:uid>/durum', methods=['POST'])
    def kullanici_durum(uid):
        yonetici_gerek()
        c = db()
        if uid == g.user['id']:
            flash('Kendi hesabınızı kapatamazsınız.', 'hata')
        else:
            with stok.islem(c):
                c.execute('UPDATE users SET active = 1-active WHERE id=?', (uid,))
            flash('Güncellendi.', 'ok')
        return redirect(url_for('kullanicilar'))

    @app.route('/sifre', methods=['GET', 'POST'])
    def sifre():
        if request.method == 'POST':
            if not check_password_hash(g.user['password_hash'], request.form.get('eski', '')):
                flash('Mevcut şifre yanlış.', 'hata')
            elif len(request.form.get('yeni', '')) < 6:
                flash('Yeni şifre en az 6 karakter olsun.', 'hata')
            else:
                with stok.islem(db()):
                    db().execute('UPDATE users SET password_hash=?, must_change=0 WHERE id=?',
                                 (generate_password_hash(request.form['yeni']), g.user['id']))
                flash('Şifre değişti.', 'ok')
                return redirect(url_for('daha'))
        return render_template('sifre.html')

    @app.route('/ayarlar', methods=['GET', 'POST'])
    def ayarlar():
        yonetici_gerek()
        c = db()
        if request.method == 'POST':
            f = request.form
            try:
                yeni = {'negatif_stok': '1' if f.get('negatif') == '1' else '0',
                        'taban_adres': f.get('taban_adres', ayar(c, 'taban_adres')).strip().rstrip('/'),
                        'yazici_tur': f.get('yazici_tur', ayar(c, 'yazici_tur')),
                        'yazici_ad': f.get('yazici_ad', ayar(c, 'yazici_ad')).strip(),
                        'etiket_ters': '1' if f.get('etiket_ters') == '1' else '0',
                        'etiket_dpi': f.get('etiket_dpi', ayar(c, 'etiket_dpi')),
                        'etiket_mod': f.get('etiket_mod', ayar(c, 'etiket_mod'))}
                if yeni['yazici_tur'] not in (('yok', 'kopru') if app.config['BULUT'] else ('yok', 'windows', 'usb', 'seri', 'aygit', 'kopru')) or yeni['etiket_mod'] not in ('yerel', 'resim') or yeni['etiket_dpi'] not in ('203', '300'):
                    raise stok.StokHatasi('Seçim anlaşılamadı.')
                if yeni['taban_adres'] and not re.fullmatch(r'https?://[A-Za-z0-9.\-]+(:\d+)?', yeni['taban_adres']):
                    raise stok.StokHatasi('Adres şöyle olmalı: http://192.168.1.20:8000 (alt çizgi ve yol olmadan).')
                for k in ('etiket_x', 'etiket_y', 'etiket_yogunluk'):
                    v = f.get(k, ayar(c, k)).strip()
                    if not re.fullmatch(r'-?\d{1,3}', v) or (k == 'etiket_yogunluk' and not 1 <= int(v) <= 15):
                        raise stok.StokHatasi('Kaydırma tam sayı (nokta), koyuluk 1–15 olmalı.')
                    yeni[k] = v
                for k in ('etiket_en', 'etiket_boy', 'etiket_bosluk'):
                    v = f.get(k, ayar(c, k)).strip().replace(',', '.')
                    if not re.fullmatch(r'\d{1,3}(\.\d)?', v) or float(v) <= 0 and k != 'etiket_bosluk':
                        raise stok.StokHatasi('Etiket ölçüsü anlaşılamadı (mm).')
                    yeni[k] = v
                with stok.islem(c):
                    for k, v in yeni.items():
                        ayar_yaz(c, k, v)
                    denetle(c, 'ayar', 'settings', None, None, ', '.join('%s=%s' % kv for kv in yeni.items()))
                flash('Ayarlar kaydedildi.', 'ok')
                return redirect(url_for('ayarlar'))
            except stok.StokHatasi as e:
                flash(str(e), 'hata')
        deger = {k: ayar(c, k) for k in etiket.VARSAYILAN}
        kurulumdan = bool(yazici.ortamdan()[0]) and not app.config['BULUT']
        deger['negatif_stok'] = ayar(c, 'negatif_stok')
        kopru = {'var': bool(c.execute("SELECT 1 FROM settings WHERE key='kopru_belirtec'").fetchone()), 'son': kopru_son_gorulme(c),
                 'bekleyen': c.execute("SELECT COUNT(*) FROM print_jobs WHERE status IN ('bekliyor','alindi')").fetchone()[0],
                 'hatalar': c.execute("SELECT title, message, done_at FROM print_jobs WHERE status='hata' ORDER BY id DESC LIMIT 3").fetchall(),
                 'yeni': session.pop('yeni_belirtec', None), 'adres': ayar(c, 'taban_adres') or request.host_url.rstrip('/')}
        sd_adres, sd_anahtar = servis.ayarlar(c)
        return render_template('ayarlar.html', a=deger, sd={'adres': sd_adres, 'anahtar_var': bool(sd_anahtar)}, seviyeler=satis.SEVIYELER, servis_liste=satis.seviye_bul(c, 'servis', None), onerilen=request.host_url.rstrip('/'), bulut=app.config['BULUT'], kopru=kopru,
                               win=[] if app.config['BULUT'] else yazici.win_yazicilar(),
                               aygitlar=[] if app.config['BULUT'] else yazici.aygit_listesi(), kurulumdan=kurulumdan)

    rotalar_katalog.kur(app, db, urun_getir, urun_ara, denetle)
    rotalar_tedarik.kur(app, db, para_oku, miktar_oku, urun_getir, aktif_konumlar)
    rotalar_satis.kur(app, db, para_oku, miktar_oku, urun_ara, denetle, ayar_yaz, yonetici_gerek)
    return app


if __name__ == '__main__':
    uygulama = create_app()
    port = int(os.environ.get('PORT', 8000))
    try:
        from waitress import serve
        print('Envanter: http://0.0.0.0:%d' % port)
        serve(uygulama, host='0.0.0.0', port=port, threads=8)
    except ImportError:
        uygulama.run(host='0.0.0.0', port=port, threaded=True)
