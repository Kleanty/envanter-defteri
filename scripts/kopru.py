#!/usr/bin/env python3
"""Etiket köprüsü: yazıcının bağlı olduğu bilgisayarda çalışır, buluttaki Envanter'den etiketleri alıp yazıcıya gönderir.
Bağlantıyı bu program başlatır (dışarı doğru, https) — modemde port açmak gerekmez.
  python scripts/kopru.py kur        sunucu adresi + belirteç + yazıcı seçimi (.env'e yazılır)
  python scripts/kopru.py calistir   sürekli çalışır (Ctrl+C ile durur)
  python scripts/kopru.py deneme     bağlantıyı ve yazıcı seçimini kontrol eder (etiket basmaz)
Yazıcı türleri: windows (kuyruk adı) · usb (2d37:82c5 gibi kimlik) · seri (Bluetooth eşleşince oluşan COM5 / COM5@9600) · aygit (/dev/usb/lp0)
Ayarlar .env içinde: KOPRU_SUNUCU, KOPRU_BELIRTEC, KOPRU_YAZICI_TUR, KOPRU_YAZICI_AD"""
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request

import _yol
import ortam
import yazici

ARALIK = 3.0          # boştayken sunucuya sorma sıklığı (sn)
EN_UZUN_BEKLEME = 30.0


class Hata(Exception):
    pass


class Kopru:
    def __init__(self, sunucu, belirtec, gonder, log=print, host=None):
        self.sunucu = sunucu.rstrip('/')
        self.belirtec = belirtec
        self.gonder = gonder                       # gonder(veri_bayt) -> (ok, mesaj)
        self.log = log
        self.host = host                           # yalnız deneme için: DNS henüz yayılmadıysa Host başlığını elle verir

    def istek(self, yol, veri=None):
        r = urllib.request.Request(self.sunucu + yol, data=json.dumps(veri or {}).encode(), method='POST',
                                   headers={'Authorization': 'Bearer ' + self.belirtec, 'Content-Type': 'application/json',
                                            'User-Agent': 'envanter-kopru/1', **({'Host': self.host} if self.host else {})})
        try:
            with urllib.request.urlopen(r, timeout=20) as y:
                return json.load(y)
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise Hata('Belirteç geçersiz. Ayarlar sayfasından yeni belirteç üretip «kur» ile girin.')
            raise Hata('Sunucu hatası: %s' % e.code)
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise ConnectionError(str(e))

    def bir_tur(self):
        """Bir iş varsa işler. True = iş vardı (hemen yenisini sor), False = boştu."""
        j = self.istek('/api/kopru/al').get('is_')
        if not j:
            return False
        try:
            ok, mesaj = self.gonder(base64.b64decode(j['veri']))
        except Exception as e:                      # yazıcı katmanı beklenmedik hata verirse köprü çökmesin
            ok, mesaj = False, 'Yazıcıya gönderilemedi: %s' % e
        self.log('%s  %s: %s' % (time.strftime('%H:%M:%S'), j['baslik'], 'basıldı' if ok else 'HATA ' + mesaj))
        try:
            self.istek('/api/kopru/bitti', {'id': j['id'], 'ok': bool(ok), 'mesaj': '' if ok else mesaj})
        except ConnectionError:
            self.log('Sonuç bildirilemedi (ağ yok); sunucu işi bir süre sonra yeniden verebilir.')
        return True

    def calistir(self, durdur=lambda: False, bekle=time.sleep):
        bekleme = ARALIK
        while not durdur():
            try:
                bekleme = 0 if self.bir_tur() else ARALIK
                if bekleme == ARALIK and getattr(self, '_koptu', False):
                    self.log('Sunucuya yeniden bağlandı.'); self._koptu = False
            except ConnectionError as e:
                if not getattr(self, '_koptu', False):
                    self.log('Sunucuya ulaşılamıyor (%s); deneniyor…' % e); self._koptu = True
                bekleme = min(EN_UZUN_BEKLEME, max(bekleme, ARALIK) * 2)
            bekle(bekleme)


def ayar():
    return {k: ortam.env_oku(k) or os.environ.get(k, '') for k in ('KOPRU_SUNUCU', 'KOPRU_BELIRTEC', 'KOPRU_YAZICI_TUR', 'KOPRU_YAZICI_AD')}


def kopru_olustur(a, log=print):
    for k in ('KOPRU_SUNUCU', 'KOPRU_BELIRTEC', 'KOPRU_YAZICI_TUR'):
        if not a[k]:
            raise Hata('%s ayarlı değil. Önce: python scripts/kopru.py kur' % k)
    if not a['KOPRU_SUNUCU'].startswith(('https://', 'http://localhost', 'http://127.0.0.1')):
        raise Hata('Sunucu adresi https:// ile başlamalı.')
    return Kopru(a['KOPRU_SUNUCU'], a['KOPRU_BELIRTEC'], lambda v: yazici.gonder(v, a['KOPRU_YAZICI_TUR'], a['KOPRU_YAZICI_AD']), log)


def kur():
    print('== Etiket köprüsü kurulumu ==')
    s = input('Sunucu adresi (örn. https://firmaniz.envanterdefterim.com): ').strip().rstrip('/')
    b = input('Köprü belirteci (Ayarlar sayfasındaki «Belirteç üret» ile alınır): ').strip()
    k = Kopru(s, b, None)
    try:
        k.istek('/api/kopru/ping')
    except (Hata, ConnectionError) as e:
        print('Bağlanılamadı:', e); return 1
    print('OK  Sunucuya bağlanıldı.')
    secenek = [('windows', n) for n in yazici.win_yazicilar()] + [('usb', '%s  (%s)' % (i, a)) for i, a, yz in yazici.usb_yazicilar() if yz] + \
              [('seri', '%s  (%s)' % (p, d)) for p, d in yazici.seri_portlari()] + [('aygit', p) for p in yazici.aygit_listesi()]
    if not secenek:
        print('Yazıcı bulunamadı. Bluetooth yazıcıyı önce Windows/Linux\'ta eşleştirin; USB ise takılı ve açık olsun.')
        t = input('Elle yazmak ister misiniz? Tür (windows/usb/seri/aygit) [Enter = vazgeç]: ').strip()
        if not t:
            return 1
        ad = input('Ad / kimlik / port: ').strip()
    else:
        for i, (t, n) in enumerate(secenek, 1):
            print('  %d) [%s] %s' % (i, t, n))
        try:
            t, n = secenek[int(input('Yazıcının numarası: ')) - 1]
        except (ValueError, IndexError):
            print('Geçersiz seçim.'); return 1
        ad = n.split('  (')[0]
    ortam.env_yaz('KOPRU_SUNUCU', s); ortam.env_yaz('KOPRU_BELIRTEC', b)
    ortam.env_yaz('KOPRU_YAZICI_TUR', t); ortam.env_yaz('KOPRU_YAZICI_AD', ad)
    print('OK  Kaydedildi. Başlatmak için: python scripts/kopru.py calistir')
    return 0


def main(a):
    if not a or a[0] not in ('kur', 'calistir', 'deneme'):
        print(__doc__); return 1
    if a[0] == 'kur':
        return kur()
    try:
        k = kopru_olustur(ayar())
        if a[0] == 'deneme':
            k.istek('/api/kopru/ping'); print('OK  Sunucuya bağlanıldı. Yazıcı: %s %s' % (ayar()['KOPRU_YAZICI_TUR'], ayar()['KOPRU_YAZICI_AD']))
            return 0
        print('Köprü çalışıyor: %s  (durdurmak için Ctrl+C)' % k.sunucu, flush=True)
        k.calistir()
    except Hata as e:
        print('HATA:', e); return 1
    except ConnectionError as e:
        print('Sunucuya ulaşılamıyor:', e); return 1
    except KeyboardInterrupt:
        print('Durduruldu.')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
