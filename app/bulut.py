"""Çok işletmeli (bulut) çalışma: her işletme kendi alt alanında (firma.alanadi.com) ve KENDİ veritabanında çalışır.
Uygulama kodu aynıdır; işletmeler arası veri ortak değildir (ayrı dosya, ayrı gizli anahtar, ayrı oturum).
Dağıtıcı (WSGI): Host başlığına bakar -> o işletmenin Flask uygulamasına yönlendirir. Ana alan adı: tanıtım + kayıt sayfası."""
import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import threading
import time
import unicodedata
from datetime import datetime, timezone

from flask import Flask, abort, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

import stok

AYRILMIS = {'www', 'api', 'admin', 'app', 'mail', 'smtp', 'ftp', 'bulut', 'kayit', 'giris', 'destek', 'yardim', 'static',
            'cdn', 'test', 'demo', 'root', 'panel', 'envanter', 'status', 'ns1', 'ns2', 'blog', 'help', 'support', 'login'}
SLUG = re.compile(r'^[a-z][a-z0-9-]{1,28}[a-z0-9]$')
_TR = str.maketrans({'ç': 'c', 'ğ': 'g', 'ı': 'i', 'ö': 'o', 'ş': 's', 'ü': 'u', 'Ç': 'c', 'Ğ': 'g', 'İ': 'i', 'I': 'i', 'Ö': 'o', 'Ş': 's', 'Ü': 'u'})


def slug_oner(ad):
    ad = ''.join(c for c in unicodedata.normalize('NFKD', ad.translate(_TR)) if not unicodedata.combining(c))   # â, é gibi harfler de sadeleşir
    s = re.sub(r'[^a-z0-9]+', '-', ad.lower()).strip('-')
    return s[:30].strip('-')


def slug_hatasi(s):
    if not SLUG.match(s or ''):
        return 'Adres 3-30 karakter olmalı: küçük harf, rakam ve tire (harfle başlar, tireyle bitmez).'
    if '--' in s:
        return 'Adreste art arda iki tire olamaz.'
    if s in AYRILMIS:
        return 'Bu adres ayrılmış; başka bir ad seçin.'
    return None


class Kayit:
    """İşletme listesi (isletmeler.db) + her işletmenin veri klasörü."""

    def __init__(self, kok):
        self.kok = kok
        self.isletmeler = os.path.join(kok, 'isletmeler')
        os.makedirs(self.isletmeler, exist_ok=True)
        self.yol = os.path.join(kok, 'isletmeler.db')
        c = self.baglan()
        c.execute('CREATE TABLE IF NOT EXISTS isletme(slug TEXT PRIMARY KEY, ad TEXT NOT NULL, olusturma TEXT NOT NULL, '
                  'aktif INTEGER NOT NULL DEFAULT 1, kayit_ip TEXT)')
        c.commit(); c.close()

    def baglan(self):
        c = sqlite3.connect(self.yol, timeout=10)
        c.row_factory = sqlite3.Row
        c.execute('PRAGMA journal_mode=WAL')
        return c

    def klasor(self, slug):
        return os.path.join(self.isletmeler, slug)

    def bul(self, slug):
        c = self.baglan()
        try:
            return c.execute('SELECT * FROM isletme WHERE slug=?', (slug,)).fetchone()
        finally:
            c.close()

    def liste(self):
        c = self.baglan()
        try:
            return c.execute('SELECT * FROM isletme ORDER BY olusturma').fetchall()
        finally:
            c.close()

    def say(self):
        return len(self.liste())

    def ekle(self, slug, ad, ip=None):
        c = self.baglan()
        try:
            c.execute('INSERT INTO isletme(slug,ad,olusturma,kayit_ip) VALUES(?,?,?,?)',
                      (slug, ad, datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S'), ip))
            c.commit()
        except sqlite3.IntegrityError:
            raise ValueError('Bu adres kullanılıyor.')
        finally:
            c.close()

    def sil_kaydi(self, slug):
        c = self.baglan()
        c.execute('DELETE FROM isletme WHERE slug=?', (slug,)); c.commit(); c.close()

    def aktif_yap(self, slug, aktif):
        c = self.baglan()
        c.execute('UPDATE isletme SET aktif=? WHERE slug=?', (1 if aktif else 0, slug)); c.commit(); c.close()


def isletme_olustur(kayit, slug, ad, kullanici, sifre, ip=None):
    """Kayıt + veri klasörü + yönetici kullanıcı. Hata olursa yarım kalanı temizler."""
    h = slug_hatasi(slug)
    if h:
        raise ValueError(h)
    if not ad.strip():
        raise ValueError('İşletme adını yazın.')
    if not kullanici.strip() or len(sifre) < 6:
        raise ValueError('Kullanıcı adı yazın; şifre en az 6 karakter olsun.')
    kayit.ekle(slug, ad.strip()[:80], ip)
    klasor = kayit.klasor(slug)
    try:
        os.makedirs(klasor, exist_ok=True)
        import app as uyg
        a = uyg.create_app(klasor, bulut={'taban': ''})          # veritabanı + varsayılan depo oluşur
        c = stok.baglan(os.path.join(klasor, 'envanter.db'))
        with stok.islem(c):
            c.execute('INSERT INTO users(username,password_hash,role) VALUES(?,?,?)',
                      (kullanici.strip(), generate_password_hash(sifre), 'yonetici'))
        c.close()
    except Exception:
        kayit.sil_kaydi(slug)
        shutil.rmtree(klasor, ignore_errors=True)
        raise


_GECICI = 'abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789'      # karışan harfler (l, I, 0, O, 1) yok


def gecici_sifre(n=10):
    return ''.join(secrets.choice(_GECICI) for _ in range(n))


def _tenant_db(kayit, slug):
    if not kayit.bul(slug):
        raise ValueError('Böyle bir işletme yok.')
    yol = os.path.join(kayit.klasor(slug), 'envanter.db')
    if not os.path.exists(yol):
        raise ValueError('İşletme veritabanı bulunamadı.')
    c = stok.baglan(yol)
    stok.gecis(c)
    return c


def sifre_sifirla(kayit, slug, kullanici=None):
    """İşletmenin yöneticisine (ya da verilen kullanıcıya) geçici şifre verir; ilk girişte değiştirmesi zorunlu olur."""
    c = _tenant_db(kayit, slug)
    try:
        u = (c.execute('SELECT id,username FROM users WHERE username=? AND active=1', (kullanici,)).fetchone() if kullanici else
             c.execute("SELECT id,username FROM users WHERE role='yonetici' AND active=1 ORDER BY id LIMIT 1").fetchone())
        if not u:
            raise ValueError('Kullanıcı bulunamadı.')
        gecici = gecici_sifre()
        with stok.islem(c):
            c.execute('UPDATE users SET password_hash=?, must_change=1 WHERE id=?', (generate_password_hash(gecici), u['id']))
        return u['username'], gecici
    finally:
        c.close()


def kopru_belirteci_uret(kayit, slug):
    """Etiket köprüsü için yeni belirteç (eskisi geçersiz olur). Düz hâli yalnız bir kez döner."""
    c = _tenant_db(kayit, slug)
    try:
        b = 'kp_' + secrets.token_urlsafe(24)
        with stok.islem(c):
            c.execute("INSERT INTO settings(key,value) VALUES('kopru_belirtec',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                      (hashlib.sha256(b.encode()).hexdigest(),))
        return b
    finally:
        c.close()


def isletme_ozeti(kayit):
    """Yönetim paneli listesi: ad, adres, durum, veri boyutu, son hareket."""
    cikti = []
    for r in kayit.liste():
        yol = os.path.join(kayit.klasor(r['slug']), 'envanter.db')
        boyut = os.path.getsize(yol) if os.path.exists(yol) else 0
        son = urun = None
        try:
            c = stok.baglan(yol)
            son = c.execute('SELECT MAX(ts) FROM stock_movements').fetchone()[0]
            urun = c.execute('SELECT COUNT(*) FROM products WHERE active=1').fetchone()[0]
            c.close()
        except Exception:
            pass
        cikti.append({'slug': r['slug'], 'ad': r['ad'], 'aktif': r['aktif'], 'olusturma': r['olusturma'][:10], 'boyut': boyut, 'son': son, 'urun': urun})
    return cikti


class Yonetici:
    """Platform yöneticisi (tek kişi): kullanıcı adı + şifre özeti yonetici.json'da."""

    def __init__(self, kok):
        self.yol = os.path.join(kok, 'yonetici.json')

    def var(self):
        return os.path.exists(self.yol)

    def ayarla(self, kullanici, sifre):
        if not kullanici.strip() or len(sifre) < 8:
            raise ValueError('Kullanıcı adı yazın; şifre en az 8 karakter olsun.')
        with open(self.yol, 'w', encoding='utf-8') as f:
            json.dump({'kullanici': kullanici.strip(), 'hash': generate_password_hash(sifre)}, f)
        try:
            os.chmod(self.yol, 0o600)
        except OSError:
            pass

    def dogru(self, kullanici, sifre):
        if not self.var():
            return False
        d = json.load(open(self.yol, encoding='utf-8'))
        ok = check_password_hash(d['hash'], sifre)
        return ok and secrets.compare_digest(kullanici.strip(), d['kullanici'])


def tanitim_uygulamasi(kayit, alanadi, https, kayit_kodu, azami, ip_al, kayit_acik=False, yonetici=None):
    """Ana alan adındaki sayfalar: tanıtım, kayıt."""
    here = os.path.dirname(os.path.abspath(__file__))
    a = Flask('bulut_site', template_folder=os.path.join(here, 'templates_bulut'), static_folder=os.path.join(here, 'static'))
    anahtar = os.path.join(kayit.kok, 'site.key')
    if not os.path.exists(anahtar):
        open(anahtar, 'w').write(secrets.token_hex(32))
    a.secret_key = open(anahtar).read().strip()
    a.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax', SESSION_COOKIE_SECURE=bool(https))
    denemeler = {}                                           # ip -> [zaman]
    yon_deneme = {}                                          # yönetim girişi: ip -> [zaman]
    yonetici = yonetici or Yonetici(kayit.kok)
    sema = 'https' if https else 'http'

    def adres(slug):
        return '%s://%s.%s' % (sema, slug, alanadi)

    def csrf():
        if '_csrf' not in session:
            session['_csrf'] = secrets.token_hex(16)
        return session['_csrf']
    a.jinja_env.globals['csrf'] = csrf
    a.jinja_env.globals['alanadi'] = alanadi

    @a.route('/')
    def ana():
        return render_template('landing.html', acik=kayit_acik)

    @a.route('/kayit', methods=['GET', 'POST'])
    def kayit_ol():
        if not kayit_acik:
            abort(404)
        f = request.form
        if request.method == 'POST':
            ip = ip_al()
            simdi = time.time()
            son = [t for t in denemeler.get(ip, []) if simdi - t < 3600]
            denemeler[ip] = son
            if not secrets.compare_digest(f.get('_csrf', ''), session.get('_csrf', 'x')):
                flash('Sayfa süresi dolmuş; tekrar deneyin.', 'hata')
            elif len(son) >= 5:
                flash('Bu bağlantıdan çok fazla kayıt denemesi yapıldı. Bir saat sonra tekrar deneyin.', 'hata')
            elif kayit_kodu and not secrets.compare_digest(f.get('kod', '').strip(), kayit_kodu):
                son.append(simdi); flash('Davet kodu yanlış.', 'hata')
            elif kayit.say() >= azami:
                flash('Şu an yeni kayıt alınmıyor.', 'hata')
            else:
                slug = f.get('slug', '').strip().lower()
                son.append(simdi)
                try:
                    isletme_olustur(kayit, slug, f.get('ad', ''), f.get('kullanici', ''), f.get('sifre', ''), ip)
                    return render_template('hazir.html', adres=adres(slug), ad=f.get('ad', '').strip(), kullanici=f.get('kullanici', '').strip())
                except ValueError as e:
                    flash(str(e), 'hata')
        return render_template('kayit.html', f=f, kodlu=bool(kayit_kodu))

    # ------------------------------------------------------------ platform yönetimi (yalnız sen)
    def yon_gerek():
        if not session.get('yon'):
            abort(404)                                       # giriş yapmayana sayfanın varlığı bile belli olmasın

    @a.route('/yonetim/giris', methods=['GET', 'POST'])
    def yon_giris():
        if request.method == 'POST':
            ip, simdi = ip_al(), time.time()
            son = [t for t in yon_deneme.get(ip, []) if simdi - t < 600]
            yon_deneme[ip] = son
            if not secrets.compare_digest(request.form.get('_csrf', ''), session.get('_csrf', 'x')):
                flash('Sayfa süresi dolmuş; tekrar deneyin.', 'hata')
            elif len(son) >= 5:
                flash('Çok fazla deneme. 10 dakika sonra tekrar deneyin.', 'hata')
            elif yonetici.dogru(request.form.get('kullanici', ''), request.form.get('sifre', '')):
                yon_deneme.pop(ip, None)
                tok = session.get('_csrf')
                session.clear(); session['_csrf'] = tok or secrets.token_hex(16)
                session['yon'] = True; session.permanent = False
                return redirect(url_for('yonetim'))
            else:
                son.append(simdi); flash('Kullanıcı adı veya şifre yanlış.', 'hata')
        return render_template('yon_giris.html', kurulu=yonetici.var())

    @a.route('/yonetim/cikis', methods=['POST'])
    def yon_cikis():
        session.clear()
        return redirect(url_for('ana'))

    def yon_csrf_kontrol():
        if not secrets.compare_digest(request.form.get('_csrf', ''), session.get('_csrf', 'x')):
            abort(400)

    @a.route('/yonetim')
    def yonetim():
        yon_gerek()
        return render_template('yonetim.html', liste=isletme_ozeti(kayit), adres=adres, sonuc=session.pop('yon_sonuc', None), f={})

    @a.route('/yonetim/yeni', methods=['POST'])
    def yon_yeni():
        yon_gerek(); yon_csrf_kontrol()
        f = request.form
        ad = f.get('ad', '').strip(); slug = f.get('slug', '').strip().lower() or slug_oner(ad)
        kullanici = f.get('kullanici', '').strip() or 'yonetici'
        gecici = gecici_sifre()
        try:
            isletme_olustur(kayit, slug, ad, kullanici, gecici, 'yonetim')
            c = _tenant_db(kayit, slug)
            with stok.islem(c):
                c.execute('UPDATE users SET must_change=1 WHERE username=?', (kullanici,))
            c.close()
            session['yon_sonuc'] = {'tur': 'yeni', 'ad': ad, 'adres': adres(slug), 'kullanici': kullanici, 'sifre': gecici}
        except ValueError as e:
            flash(str(e), 'hata')
        return redirect(url_for('yonetim'))

    @a.route('/yonetim/<slug>/<islem>', methods=['POST'])
    def yon_islem(slug, islem):
        yon_gerek(); yon_csrf_kontrol()
        if not kayit.bul(slug):
            abort(404)
        try:
            if islem == 'kapat':
                kayit.aktif_yap(slug, False); flash('%s kapatıldı: girişler durdu, veriler duruyor.' % slug, 'ok')
            elif islem == 'ac':
                kayit.aktif_yap(slug, True); flash('%s açıldı.' % slug, 'ok')
            elif islem == 'sifre':
                k, sf = sifre_sifirla(kayit, slug, request.form.get('kullanici', '').strip() or None)
                session['yon_sonuc'] = {'tur': 'sifre', 'ad': slug, 'adres': adres(slug), 'kullanici': k, 'sifre': sf}
            elif islem == 'belirtec':
                session['yon_sonuc'] = {'tur': 'belirtec', 'ad': slug, 'adres': adres(slug), 'belirtec': kopru_belirteci_uret(kayit, slug)}
            else:
                abort(404)
        except ValueError as e:
            flash(str(e), 'hata')
        return redirect(url_for('yonetim'))

    @a.route('/saglik')
    def saglik():
        return 'ok'
    return a


class Bulut:
    """WSGI dağıtıcı."""

    def __init__(self, kok, alanadi, https=True, proxy=True, kayit_kodu='', azami=500, onbellek=64, kayit_acik=False):
        self.kayit = Kayit(kok)
        self.alanadi = alanadi.lower().strip('.')
        self.https, self.proxy = https, proxy
        self.onbellek = onbellek
        self._apps, self._kilit = {}, threading.Lock()
        self.site = tanitim_uygulamasi(self.kayit, self.alanadi, https, kayit_kodu, azami, self._ip_al, kayit_acik)

    def _ip_al(self):
        # tanıtım uygulaması request bağlamında çağırır
        if self.proxy:
            return request.headers.get('X-Forwarded-For', '').split(',')[0].strip() or request.remote_addr
        return request.remote_addr

    def uygulama(self, slug):
        with self._kilit:
            a = self._apps.get(slug)
            if a is None:
                import app as uyg
                a = uyg.create_app(self.kayit.klasor(slug), bulut={
                    'taban': '%s://%s.%s' % ('https' if self.https else 'http', slug, self.alanadi),
                    'https': self.https, 'proxy': self.proxy})
                if len(self._apps) >= self.onbellek:
                    self._apps.pop(next(iter(self._apps)))
                self._apps[slug] = a
            return a

    def _sayfa(self, start_response, kod, metin):
        govde = ('<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">'
                 '<title>Envanter</title><body style="font-family:sans-serif;max-width:30em;margin:15vh auto;padding:0 16px">'
                 '<h2>%s</h2></body>' % metin).encode('utf-8')
        start_response(kod, [('Content-Type', 'text/html; charset=utf-8'), ('Content-Length', str(len(govde)))])
        return [govde]

    def __call__(self, environ, start_response):
        if self.proxy and environ.get('HTTP_X_FORWARDED_PROTO') in ('http', 'https'):
            environ['wsgi.url_scheme'] = environ['HTTP_X_FORWARDED_PROTO']
        host = environ.get('HTTP_HOST', '').split(':')[0].lower().rstrip('.')
        yol = environ.get('PATH_INFO', '')
        # Caddy "bu alan adı için sertifika alınsın mı" sorusu: yalnız iç ağdan, dış başlık yok
        if yol == '/_ask' and not environ.get('HTTP_X_FORWARDED_FOR'):
            from urllib.parse import parse_qs
            d = parse_qs(environ.get('QUERY_STRING', '')).get('domain', [''])[0].lower().rstrip('.')
            ok = d == self.alanadi or d == 'www.' + self.alanadi or (
                d.endswith('.' + self.alanadi) and (lambda r: bool(r and r['aktif']))(self.kayit.bul(d[:-len(self.alanadi) - 1])))
            return self._sayfa(start_response, '200 OK' if ok else '404 Not Found', 'ok' if ok else 'yok')
        if host in (self.alanadi, 'www.' + self.alanadi) or not host:
            return self.site(environ, start_response)
        if not host.endswith('.' + self.alanadi):
            return self._sayfa(start_response, '404 Not Found', 'Bu adres tanınmıyor.')
        slug = host[:-len(self.alanadi) - 1]
        if not SLUG.match(slug):
            return self._sayfa(start_response, '404 Not Found', 'Böyle bir işletme yok.')
        r = self.kayit.bul(slug)
        if r is None:
            return self._sayfa(start_response, '404 Not Found', 'Böyle bir işletme yok.')
        if not r['aktif']:
            return self._sayfa(start_response, '403 Forbidden', 'Bu hesap şu an kapalı. Yöneticiye başvurun.')
        return self.uygulama(slug)(environ, start_response)
