#!/usr/bin/env python3
"""Bulut sunucusunda dükkân yönetimi (web paneline ek, komut satırından).
  python scripts/isletmeler.py yonetici            platform yönetici hesabını (yonetim paneli girişi) belirle/değiştir
  python scripts/isletmeler.py liste               dükkânları listele
  python scripts/isletmeler.py ac-yeni "Ad" [adres] [kullanici]    dükkân aç, geçici şifre yazdır
  python scripts/isletmeler.py sifre ADRES [kullanici]             geçici şifre ver
  python scripts/isletmeler.py kapat ADRES | ac ADRES
  python scripts/isletmeler.py belirtec ADRES      etiket köprüsü için yeni anahtar
  python scripts/isletmeler.py sil ADRES           dükkânı kalıcı kaldırır (veri _silinen/ klasörüne taşınır)
Veri klasörü: BULUT_VERI (varsayılan data/bulut)."""
import getpass
import os
import shutil
import sys
import time

import _yol
from _yol import KOK
import bulut


def main(a):
    kok = os.environ.get('BULUT_VERI') or os.path.join(KOK, 'data', 'bulut')
    os.makedirs(kok, exist_ok=True)
    kayit = bulut.Kayit(kok)
    if not a:
        print(__doc__); return 1
    k, arg = a[0], a[1:]
    try:
        if k == 'yonetici':
            ad = input('Platform yöneticisi kullanıcı adı: ').strip()
            s1 = getpass.getpass('Şifre (en az 8 karakter): '); s2 = getpass.getpass('Şifre (tekrar): ')
            if s1 != s2:
                print('Şifreler aynı değil.'); return 1
            bulut.Yonetici(kok).ayarla(ad, s1); print('OK Yönetici hesabı hazır.')
        elif k == 'liste':
            for r in bulut.isletme_ozeti(kayit):
                print('%-24s %-8s %5s ürün  %6d KB  son: %s  %s' % (r['slug'], 'açık' if r['aktif'] else 'KAPALI', r['urun'], r['boyut'] // 1024, (r['son'] or '-')[:10], r['ad']))
        elif k == 'ac-yeni':
            ad = arg[0]; slug = arg[1] if len(arg) > 1 else bulut.slug_oner(ad); kul = arg[2] if len(arg) > 2 else 'yonetici'
            g = bulut.gecici_sifre()
            bulut.isletme_olustur(kayit, slug, ad, kul, g, 'komut')
            c = bulut._tenant_db(kayit, slug); c.execute('UPDATE users SET must_change=1 WHERE username=?', (kul,)); c.commit(); c.close()
            print('OK  adres: %s   kullanıcı: %s   geçici şifre: %s   (ilk girişte değiştirilir)' % (slug, kul, g))
        elif k == 'sifre':
            kul, g = bulut.sifre_sifirla(kayit, arg[0], arg[1] if len(arg) > 1 else None)
            print('OK  kullanıcı: %s   geçici şifre: %s' % (kul, g))
        elif k in ('kapat', 'ac'):
            if not kayit.bul(arg[0]):
                print('Böyle bir dükkân yok.'); return 1
            kayit.aktif_yap(arg[0], k == 'ac'); print('OK')
        elif k == 'belirtec':
            print('Köprü anahtarı (bir daha gösterilmez):', bulut.kopru_belirteci_uret(kayit, arg[0]))
        elif k == 'sil':
            if not kayit.bul(arg[0]):
                print('Böyle bir dükkân yok.'); return 1
            if input('"%s" dükkânı kaldırılacak. Onay için adresi yazın: ' % arg[0]).strip() != arg[0]:
                print('İptal.'); return 1
            kayit.sil_kaydi(arg[0])
            hedef = os.path.join(kok, '_silinen'); os.makedirs(hedef, exist_ok=True)
            shutil.move(kayit.klasor(arg[0]), os.path.join(hedef, '%s-%d' % (arg[0], int(time.time()))))
            print('OK  veri %s altına taşındı (elle silebilirsiniz).' % hedef)
        else:
            print(__doc__); return 1
    except (ValueError, IndexError) as e:
        print('HATA:', e if isinstance(e, ValueError) else 'eksik bilgi'); return 1
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
