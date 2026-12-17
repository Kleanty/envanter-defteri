#!/usr/bin/env python3
"""Alan adini (alanadiniz.com) baglama yardimcisi: Cloudflare Tunnel kodunu (token) kurar (Windows; Linux'ta komut gosterilir),
siteyi disaridan dogrular, aciliyorsa .env icine ENVANTER_ADRES=https://alanadiniz.com yazar. Cloudflare hesabindaki adimlar
(domain ekleme, tunel olusturma, Public hostname) elle yapilir: docs/DOMAIN-BAGLAMA.txt.
Kullanim:  python scripts/domain_bagla.py [alanadiniz.com] [--tunel-yok] [--zorla] [--bekle SANIYE]
Cikis kodu: 0 = ENVANTER_ADRES yazildi (uygulama yeniden baslatilmali), 2 = site acilmadi (YAZILMADI), 1 = hata/iptal."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

import _yol
from _yol import ortam

MSI_URL = 'https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.msi'
ALAN = re.compile(r'^(?=.{4,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:[a-z]{2,24}|xn--[a-z0-9-]{2,59})$')
TOKEN = re.compile(r'eyJ[A-Za-z0-9+/=_-]{60,}')


def alan_temizle(ham):
    s = (ham or '').strip().lower()
    s = re.sub(r'^[a-z]+://', '', s)
    s = re.split(r'[/?#\s]', s, maxsplit=1)[0].strip('.')
    try:
        s = s.encode('idna').decode('ascii')
    except UnicodeError:
        pass
    if not ALAN.match(s):
        raise ValueError('Alan adi gecersiz: "%s" (ornek: alanadiniz.com)' % (ham or '').strip())
    return s


def token_ayikla(ham):
    """Cloudflare'in verdigi tum komutu ya da yalniz token'i yapistirsa da token'i bulur; yoksa None."""
    m = TOKEN.search(ham or '')
    return m.group(0) if m else None


def gizle(metin, token):
    return (metin or '').replace(token, '****') if token else (metin or '')


def acik_mi(alan, acici=None):
    """(acik_mi, aciklama): /saglik 'ok' donuyorsa uygulamaya ulasiliyor demektir (Cloudflare hata sayfasi degil)."""
    istek = urllib.request.Request('https://%s/saglik' % alan, headers={'User-Agent': 'Envanter-Domain/1.0'})
    try:
        with (acici or urllib.request.urlopen)(istek, timeout=10) as r:
            govde, kod = r.read(64).decode('utf-8', 'replace').strip(), r.status
    except urllib.error.HTTPError as e:
        ipucu = {502: 'uygulama calismiyor olabilir (menu: Yeniden baslat)', 530: 'tunel bagli degil ya da Public hostname eksik',
                 404: 'Public hostname bu alan adina tanimli degil'}.get(e.code, '')
        return False, 'HTTP %s %s' % (e.code, ipucu)
    except (urllib.error.URLError, OSError) as e:
        return False, 'ulasilamadi: %s' % (getattr(e, 'reason', None) or e)
    if kod == 200 and govde == 'ok':
        return True, 'tamam'
    return False, 'HTTP %s ama yanit beklenen uygulama degil (Public hostname hedefi localhost:8000 mi?)' % kod


def bekle_ve_dogrula(alan, sure=90, aralik=5, acici=None, uyku=time.sleep, yaz=print):
    son, t0 = '', time.time()
    while True:
        ok, son = acik_mi(alan, acici)
        if ok:
            return True, son
        if time.time() - t0 + aralik > sure:
            return False, son
        yaz('   ... bekleniyor (%s)' % son)
        uyku(aralik)


def cloudflared_yolu():
    adaylar = [shutil.which('cloudflared')] + [os.path.join(os.environ.get(v, ''), 'cloudflared', 'cloudflared.exe')
                                               for v in ('ProgramFiles(x86)', 'ProgramFiles')]
    return next((p for p in adaylar if p and os.path.exists(p)), None)


def imza_dogru(dosya, calistir=subprocess.run):
    kod = ("$s = Get-AuthenticodeSignature -LiteralPath $env:CF_DOSYA; "
           "if ($s.Status -eq 'Valid' -and $s.SignerCertificate.Subject -match 'Cloudflare') { exit 0 } else { exit 1 }")
    return calistir(['powershell', '-NoProfile', '-Command', kod], env=dict(os.environ, CF_DOSYA=dosya),
                    capture_output=True).returncode == 0


def tunel_kur(token, calistir=subprocess.run, indir=urllib.request.urlretrieve, imza=imza_dogru, yaz=print):
    """cloudflared'i (yoksa Cloudflare'in imzali MSI'sindan) kurar, tuneli Windows hizmeti olarak ekler. (basarili_mi, aciklama)"""
    exe = cloudflared_yolu()
    if not exe:
        msi = os.path.join(tempfile.gettempdir(), 'cloudflared-windows-amd64.msi')
        yaz('   cloudflared indiriliyor (Cloudflare resmi surumu)...')
        try:
            indir(MSI_URL, msi)
        except (OSError, urllib.error.URLError) as e:
            return False, 'cloudflared indirilemedi (%s). Interneti kontrol et ya da docs/DOMAIN-BAGLAMA.txt Adim 2 ile elle kur.' % e
        if not imza(msi):
            return False, 'Indirilen dosyanin Cloudflare dijital imzasi dogrulanamadi; kurulum YAPILMADI.'
        r = calistir(['msiexec', '/i', msi, '/qn', '/norestart'], capture_output=True)
        exe = cloudflared_yolu()
        if r.returncode not in (0, 3010) or not exe:
            return False, 'cloudflared kurulamadi (msiexec kodu %s).' % r.returncode
    yaz('   Tunel hizmeti kuruluyor...')
    r = calistir([exe, 'service', 'install', token], capture_output=True, text=True, errors='replace')
    cikti = gizle((r.stdout or '') + (r.stderr or ''), token)
    if r.returncode != 0 and 'already' in cikti.lower():
        yaz('   Onceki tunel hizmeti bulundu; yenisiyle degistiriliyor...')
        calistir([exe, 'service', 'uninstall'], capture_output=True, text=True, errors='replace')
        r = calistir([exe, 'service', 'install', token], capture_output=True, text=True, errors='replace')
        cikti = gizle((r.stdout or '') + (r.stderr or ''), token)
    if r.returncode != 0:
        return False, 'Tunel hizmeti kurulamadi (kod %s): %s' % (r.returncode, cikti.strip()[:300])
    return True, 'Tunel hizmeti kuruldu ve baslatildi.'


def _sor(metin):
    try:
        return input(metin).strip()
    except EOFError:
        return ''


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    sure = 90
    if '--bekle' in argv:
        i = argv.index('--bekle')
        try:
            sure = int(argv[i + 1])
            del argv[i:i + 2]
        except (IndexError, ValueError):
            print('--bekle icin saniye sayisi ver.')
            return 1
    args = [a for a in argv if not a.startswith('--')]
    print('ALAN ADI BAGLAMA (once docs/DOMAIN-BAGLAMA.txt Adim 1 ve 2: Cloudflare hesabinda domain + tunel hazir olmali)')
    mevcut = ortam.env_oku('ENVANTER_ADRES')
    if mevcut:
        print('   Su an kayitli adres: ' + mevcut)
    try:
        alan = alan_temizle(args[0] if args else _sor('   Alan adin (ornek: alanadiniz.com): '))
    except ValueError as e:
        print('   !! ' + str(e))
        return 1
    if os.name == 'nt' and '--tunel-yok' not in argv:
        print('   Cloudflare panelinde tunel olustururken verilen kurulum komutunu (ya da icindeki eyJ... kodunu) yapistirirsan tunel bu bilgisayara kurulur.')
        ham = _sor('   Tunel kodu (Enter = tunel zaten kurulu, bu adimi gec): ')
        if ham:
            token = token_ayikla(ham)
            if not token:
                print('   !! Yapistirilan metinde tunel kodu (eyJ ile baslayan uzun kod) bulunamadi.')
                return 1
            ok, mesaj = tunel_kur(token)
            print(('   OK  ' if ok else '   !!  ') + mesaj)
            if not ok:
                return 1
    elif os.name != 'nt':
        print('   (Linux: tuneli Cloudflare panelinin verdigi komutla kur: sudo cloudflared service install <kod>; sonra bu adim siteyi dogrular.)')
    print('   Site https://%s/ adresinden aciliyor mu bakiliyor (en fazla %d sn)...' % (alan, sure))
    ok, aciklama = bekle_ve_dogrula(alan, sure=sure)
    if not ok and '--zorla' not in argv:
        print('   !! Site henuz acilmiyor: ' + aciklama)
        print('   ENVANTER_ADRES YAZILMADI (yazilirsa basilan etiketlerin QR kodu acilmayan adrese gider).')
        print('   Kontrol: Cloudflare domain "Active" mi, tunel HEALTHY mi, Public hostname hizmeti HTTP localhost:8000 mi. DNS yayilimi saatler surebilir.')
        return 2
    ortam.env_yaz('ENVANTER_ADRES', 'https://' + alan)
    print('   OK  Site aciliyor. ENVANTER_ADRES=https://%s yazildi. Uygulama yeniden baslayinca etiketlerdeki QR bu adresi kullanir.' % alan)
    return 0


if __name__ == '__main__':
    sys.exit(main())
