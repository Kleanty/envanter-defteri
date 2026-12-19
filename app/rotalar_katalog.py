"""Muadil ve araç uyumu sayfaları."""
from flask import abort, flash, g, redirect, render_template, request, url_for

import katalog
import stok


def kur(app, db, urun_getir, ara_urun, denetle):
    def yil_oku(s):
        s = (s or '').strip()
        if not s:
            return None
        if not s.isdigit():
            raise stok.StokHatasi('Yıl sayı olmalı.')
        return int(s)

    @app.route('/urun/<int:pid>/muadil', methods=['GET', 'POST'])
    def urun_muadil(pid):
        c = db()
        u = urun_getir(pid)
        if request.method == 'POST':
            try:
                if request.form.get('eylem') == 'cikar':
                    katalog.muadil_cikar(c, pid)
                    flash('Ürün muadil grubundan çıkarıldı.', 'ok')
                else:
                    katalog.muadil_ekle(c, pid, int(request.form.get('hedef', 0)))
                    flash('Muadil olarak bağlandı.', 'ok')
                    with stok.islem(c):
                        denetle(c, 'muadil', 'product', pid, None, request.form.get('hedef'))
            except (stok.StokHatasi, ValueError) as e:
                flash(str(e) if isinstance(e, stok.StokHatasi) else 'Ürün anlaşılamadı.', 'hata')
            return redirect(url_for('urun_detay', pid=pid))
        q = request.args.get('q', '').strip()
        sonuc = [p for p in ara_urun(c, q, 'aktif') if p['id'] != pid][:20] if q else []
        return render_template('muadil.html', u=u, q=q, sonuc=sonuc)

    @app.route('/urun/<int:pid>/uyum', methods=['POST'])
    def urun_uyum(pid):
        urun_getir(pid)
        f = request.form
        try:
            katalog.uyum_ekle(db(), pid, f.get('marka'), f.get('model'), yil_oku(f.get('yil_bas')), yil_oku(f.get('yil_son')),
                              f.get('motor'), f.get('not'))
            flash('Araç uyumu eklendi.', 'ok')
        except stok.StokHatasi as e:
            flash(str(e), 'hata')
        return redirect(url_for('urun_detay', pid=pid))

    @app.route('/urun/<int:pid>/uyum/<int:vid>/sil', methods=['POST'])
    def urun_uyum_sil(pid, vid):
        urun_getir(pid)
        katalog.uyum_sil(db(), pid, vid)
        return redirect(url_for('urun_detay', pid=pid))

    @app.route('/uyum')
    def uyum_ara():
        c = db()
        marka, model = request.args.get('marka', '').strip(), request.args.get('model', '').strip()
        try:
            yil = yil_oku(request.args.get('yil'))
        except stok.StokHatasi:
            yil = None
            flash('Yıl sayı olmalı.', 'hata')
        sonuc = katalog.araca_gore(c, marka, model, yil, request.args.get('q', '')) if marka else None
        return render_template('uyum.html', sonuc=sonuc, marka=marka, model=model, yil=yil or '', q=request.args.get('q', ''),
                               markalar=katalog.markalar(c))
