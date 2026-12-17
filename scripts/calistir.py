#!/usr/bin/env python3
"""Uygulamayı .env ayarlarıyla başlatır (Windows'ta ENVANTER.bat/otomatik başlatma, Linux'ta systemd bunu çalıştırır).
Çökerse 5 sn sonra yeniden dener (en çok 6 kez); her açılışta bir yedek alır.
.env:  DINLE_PORT (varsayılan 8000)   DINLE_ADRES (varsayılan 0.0.0.0: dükkândaki telefonlar bağlansın;
       yalnız bu bilgisayardan erişmek için 127.0.0.1)
       SERTIFIKA_DOSYASI + SERTIFIKA_ANAHTARI: ikisi de verilirse sunucu https olarak açılır (telefon kamerası için gerekir).
       Dosyalar yoksa/bozuksa hata kaydedilir ve sunucu http olarak açılır (depo durmasın)."""
import sys
import time
import traceback

import _yol
from _yol import KOK, ortam


def https_dosyalari():
    """(sertifika, anahtar) ya da None. Ayar yoksa sessizce None; ayar var ama dosya yoksa hata yazıp None."""
    import os
    sert = os.environ.get('SERTIFIKA_DOSYASI', '').strip()
    anahtar = os.environ.get('SERTIFIKA_ANAHTARI', '').strip()
    if not sert and not anahtar:
        return None
    if not (sert and anahtar and os.path.isfile(sert) and os.path.isfile(anahtar)):
        m = 'Sertifika ayarlı ama dosya bulunamadı (SERTIFIKA_DOSYASI / SERTIFIKA_ANAHTARI). Sunucu http olarak açılıyor.'
        print('UYARI:', m, flush=True)
        ortam.hata_kaydet('sunucu', m)
        return None
    return sert, anahtar


def yenile_dene():
    """lego ile sertifikayı yeniler (süresi 30 günden az kaldıysa gerçekten yeniler). Başarılıysa True."""
    import os
    alan = os.environ.get('SERTIFIKA_ALANI', '').strip()
    if not alan:
        return False
    import sertifika_al
    return sertifika_al.calistir(alan, os.environ.get('SERTIFIKA_EPOSTA', '') or 'yok@example.com', True)


def yenileme_izle(sert, durdur, aralik=24 * 3600, yenile=yenile_dene, bekle=time.sleep):
    """Arka planda günde bir sertifikayı yenilemeyi dener; dosya değiştiyse sunucuyu durdurur
    (ana döngü sunucuyu yeni sertifikayla yeniden açar). Hata olursa kaydeder, sunucu çalışmaya devam eder."""
    import os
    while True:
        bekle(aralik)
        try:
            once = os.path.getmtime(sert)
            yenile()
            if os.path.getmtime(sert) != once:
                print('Sertifika yenilendi; sunucu yeniden açılıyor.', flush=True)
                durdur()
                return
        except Exception as e:
            ortam.hata_kaydet('sertifika', 'Yenileme hatası: %r' % e)


def sunucu_calistir(uygulama, host, port):
    """Sertifika varsa cheroot (https), yoksa waitress (http). Kapanana kadar döner.
    Dönüş: 'yenile' = sertifika yenilendi, yeniden açılmalı; None = normal kapanış."""
    import os
    ssl = https_dosyalari()
    if ssl:
        from cheroot.wsgi import Server
        from cheroot.ssl.builtin import BuiltinSSLAdapter
        s = Server((host, port), uygulama, numthreads=8)
        s.ssl_adapter = BuiltinSSLAdapter(*ssl)
        print('https olarak açılıyor.', flush=True)
        import threading
        yenilendi = []
        if os.environ.get('SERTIFIKA_ALANI', '').strip():
            threading.Thread(target=yenileme_izle, args=(ssl[0], lambda: (yenilendi.append(1), s.stop())), daemon=True).start()
        try:
            s.start()
        except KeyboardInterrupt:
            pass
        finally:
            s.stop()
        return 'yenile' if yenilendi else None
    from waitress import serve
    serve(uygulama, host=host, port=port, threads=8)


def main():
    import os
    os.chdir(KOK)
    os.makedirs(os.path.join(KOK, 'data'), exist_ok=True)
    if sys.stdout is None or sys.stderr is None:          # pythonw: pencere yok, çıktıyı dosyaya al
        sys.stdout = sys.stderr = open(os.path.join(KOK, 'data', 'sunucu.log'), 'a', encoding='utf-8', buffering=1)
    host = os.environ.get('DINLE_ADRES', '0.0.0.0').strip() or '0.0.0.0'
    try:
        port = int(os.environ.get('DINLE_PORT', '8000'))
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        print('HATA: DINLE_PORT geçersiz (1-65535 olmalı).', flush=True)
        sys.exit(78)
    import app as A
    uygulama = A.create_app()
    try:
        import yedek
        y = yedek.al()
        print('Açılış yedeği:', y or 'veritabanı henüz boş', flush=True)
    except Exception as e:
        print('Açılış yedeği alınamadı:', e, flush=True)
        ortam.hata_kaydet('yedek', 'Açılış yedeği: %r' % e)
    print('Envanter %s:%s adresinde çalışıyor (durdurmak: Ctrl+C)' % (host, port), flush=True)
    deneme = 0
    while True:
        basla = time.time()
        try:
            if sunucu_calistir(uygulama, host, port) == 'yenile':
                continue
            return
        except KeyboardInterrupt:
            return
        except Exception as e:
            traceback.print_exc()
            ortam.hata_kaydet('sunucu', 'Sunucu başlatılamadı/düştü: ' + traceback.format_exc())
            if time.time() - basla > 60:
                deneme = 0
            deneme += 1
            if getattr(e, 'errno', None) in (98, 10048, 10013):
                print('HATA: %s portu başka bir program tarafından kullanılıyor (Envanter başka pencerede açık olabilir).' % port, flush=True)
            if deneme >= 6:
                print('HATA: sunucu 6 denemede de başlatılamadı, vazgeçildi.', flush=True)
                sys.exit(1)
            print('5 saniye sonra yeniden denenecek (%d/6)…' % deneme, flush=True)
            time.sleep(5)


if __name__ == '__main__':
    main()
