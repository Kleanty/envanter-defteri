"""Ham TSPL verisini USB etiket yazıcısına gönderir. Servis Defteri'nde gerçek donanımda (Xprinter XP-470B)
çalışan gönderme mantığından uyarlandı: Windows RAW kuyruk, pyusb doğrudan USB, Linux /dev/usb/lp*.
Kural: seçili yazıcı yoksa başka bir yazıcıya ASLA gönderilmez; yanıt vermeyen yazıcı sunucuyu dondurmaz."""
import errno
import glob
import logging
import os
import select
import sys
import threading
import time

log = logging.getLogger('yazici')
_kilit = threading.Lock()
_arka = None
WIN_ZAMAN_ASIMI_SN = 12.0


class YaziciBulunamadi(FileNotFoundError):
    pass


class ZamanAsimi(TimeoutError):
    pass


# ------------------------------------------------------------- Windows
def _win_modul():
    if sys.platform != 'win32':
        return None
    try:
        import win32print
        return win32print
    except Exception:
        return None


def win_yazicilar():
    w = _win_modul()
    return [p[2] for p in w.EnumPrinters(w.PRINTER_ENUM_LOCAL | w.PRINTER_ENUM_CONNECTIONS)] if w else []


def _win_ara(ad, liste):
    """Tam ad eşleşmesi önce; kısmi eşleşme yalnızca TEK yazıcıyı gösteriyorsa. Birden fazlaysa tahmin yok."""
    adaylar = [ad.strip().lower()] if ad and ad.strip() else ['xp-dt', 'xp-470', 'xprinter', 'etiket', 'label']
    for a in adaylar:
        tam = [p for p in liste if p.lower() == a]
        if tam:
            return tam[0]
        kism = [p for p in liste if a in p.lower()]
        if len(kism) == 1:
            return kism[0]
        if len(kism) > 1:
            raise YaziciBulunamadi('Birden fazla yazıcı eşleşti (%s). Yanlış yazıcıya göndermemek için durdu; '
                                   'Ayarlar\'a yazıcının tam adını yazın.' % ', '.join(kism))
    raise YaziciBulunamadi('Windows\'ta etiket yazıcısı bulunamadı. Sürücüyü kurun, USB\'yi takın; adı Ayarlar\'a yazın.')


def _yaz_win(ad, veri):
    w = _win_modul()
    if w is None:
        raise FileNotFoundError('pywin32 yok (pip install pywin32)')
    ad = _win_ara(ad, win_yazicilar())
    h = w.OpenPrinter(ad)
    try:
        try:
            st = w.GetPrinter(h, 2)
            if (st.get('Status', 0) & (w.PRINTER_STATUS_OFFLINE | w.PRINTER_STATUS_NOT_AVAILABLE)) or \
                    (st.get('Attributes', 0) & w.PRINTER_ATTRIBUTE_WORK_OFFLINE):
                raise YaziciBulunamadi('Yazıcı çevrimdışı görünüyor. Kabloyu ve yazıcının açık olduğunu kontrol edin; '
                                       'Windows yazıcı kuyruğunda "Çevrimdışı kullan" işaretliyse kaldırın.')
        except YaziciBulunamadi:
            raise
        except Exception:
            pass
        w.StartDocPrinter(h, 1, ('Etiket', None, 'RAW'))
        try:
            w.StartPagePrinter(h)
            w.WritePrinter(h, veri)
            w.EndPagePrinter(h)
        finally:
            w.EndDocPrinter(h)
    finally:
        try:
            w.ClosePrinter(h)
        except Exception:
            pass


# ------------------------------------------------------------- doğrudan USB (pyusb)
def _yaz_usb(usb_id, veri, zaman_asimi=8.0):
    try:
        import usb.core
        import usb.util
    except Exception:
        raise FileNotFoundError('pyusb/libusb yok (pip install pyusb; Linux: sudo apt install libusb-1.0-0)')
    try:
        v, p = [int(x, 16) for x in usb_id.strip().split(':')]
    except ValueError:
        raise YaziciBulunamadi('USB kimliği şöyle yazılmalı: 2d37:82c5 (lsusb çıktısındaki xxxx:yyyy).')
    dev = usb.core.find(idVendor=v, idProduct=p)
    if dev is None:
        raise YaziciBulunamadi('Seçili yazıcı (USB %s) bulunamadı. Takılı ve açık mı? Başka yazıcıya GÖNDERİLMEDİ.' % usb_id)
    try:
        try:
            dev.set_configuration()
        except usb.core.USBError as ex:
            if getattr(ex, 'errno', None) != errno.EBUSY:
                raise
        cfg = dev.get_active_configuration()
        hedef = None
        for intf in cfg:
            for ep in intf:
                if usb.util.endpoint_direction(ep.bEndpointAddress) == usb.util.ENDPOINT_OUT:
                    hedef = (intf, ep)
                    break
            if hedef:
                break
        if hedef is None:
            raise OSError(errno.ENODEV, 'OUT uç noktası bulunamadı')
        intf, ep = hedef
        try:
            if dev.is_kernel_driver_active(intf.bInterfaceNumber):
                dev.detach_kernel_driver(intf.bInterfaceNumber)
        except (NotImplementedError, usb.core.USBError):
            pass
        usb.util.claim_interface(dev, intf.bInterfaceNumber)
        bitis, gidilen = time.monotonic() + zaman_asimi, 0
        while gidilen < len(veri):
            kalan = bitis - time.monotonic()
            if kalan <= 0:
                raise TimeoutError('yazıcı yanıt vermedi')
            try:
                gidilen += ep.write(veri[gidilen:gidilen + 4096], timeout=int(min(kalan, 3.0) * 1000))
            except usb.core.USBTimeoutError:
                raise TimeoutError('yazıcı yanıt vermedi')
    except usb.core.USBError as ex:
        if getattr(ex, 'errno', None) == errno.EACCES:
            raise PermissionError(ex)
        if getattr(ex, 'errno', None) in (errno.ENODEV, errno.EIO):
            raise FileNotFoundError(ex)
        raise
    finally:
        try:
            usb.util.dispose_resources(dev)
        except Exception:
            pass


# ------------------------------------------------------------- aygıt dosyası (/dev/usb/lp0)
def aygit_listesi():
    return sorted(glob.glob('/dev/usb/lp*'))


def _yaz_aygit(yol, veri, zaman_asimi=8.0):
    """O_NONBLOCK + select: kâğıt bitti/kapak açık gibi durumlarda sonsuza dek takılmaz."""
    if not yol:
        raise YaziciBulunamadi('Aygıt yolu yazılmamış (örn. /dev/usb/lp0).')
    fd = os.open(yol, os.O_WRONLY | os.O_NONBLOCK)
    try:
        bitis, gidilen = time.monotonic() + zaman_asimi, 0
        while gidilen < len(veri):
            kalan = bitis - time.monotonic()
            if kalan <= 0:
                raise TimeoutError('yazıcı yanıt vermedi')
            _, w, _ = select.select([], [fd], [], min(kalan, 1.0))
            if not w:
                continue
            try:
                gidilen += os.write(fd, veri[gidilen:gidilen + 4096])
            except BlockingIOError:
                continue
    finally:
        os.close(fd)


# ------------------------------------------------------------- ortak
def seri_portlari():
    """(port, açıklama) listesi — Bluetooth yazıcı eşleşince Windows'ta COM portu, Linux'ta /dev/rfcomm* olarak görünür."""
    try:
        from serial.tools import list_ports
        return [(p.device, p.description) for p in list_ports.comports()]
    except Exception:
        return []


def _yaz_seri(ad, veri, zaman_asimi=10.0):
    """ad: 'COM5' ya da 'COM5@9600' (baud; varsayılan 115200). Bluetooth yazıcılar eşleştirildikten sonra seri port gibi görünür."""
    try:
        import serial
    except ImportError:
        raise FileNotFoundError('pyserial paketi yok (pip install pyserial)')
    port, _, baud = (ad or '').partition('@')
    if not port:
        raise YaziciBulunamadi('Seri port/Bluetooth COM portu yazılmamış (örn. COM5).')
    try:
        with serial.Serial(port, int(baud or 115200), timeout=zaman_asimi, write_timeout=zaman_asimi) as sp:
            for i in range(0, len(veri), 512):                    # bluetooth yazıcıların tamponu küçüktür: parça parça
                sp.write(veri[i:i + 512])
                sp.flush()
                time.sleep(0.03)
    except serial.SerialTimeoutException:
        raise TimeoutError('seri port yazma zaman aşımı')
    except serial.SerialException as e:
        raise YaziciBulunamadi('Seri porta bağlanılamadı (%s): yazıcı açık ve eşleşmiş mi? %s' % (port, e))


def _sinirli(fn, *args):
    """Windows kuyruğu takılırsa istek donmasın; takılan iş bitene kadar yeni baskı reddedilir (çift etiket çıkmasın)."""
    global _arka
    sonuc = {}

    def is_():
        try:
            fn(*args)
        except BaseException as ex:
            sonuc['hata'] = ex
    t = threading.Thread(target=is_, daemon=True)
    t.start()
    t.join(WIN_ZAMAN_ASIMI_SN)
    if t.is_alive():
        _arka = t
        raise ZamanAsimi('Yazıcı süresinde yanıt vermedi; etiket gecikmeli basılabilir. Tekrar basmadan önce yazıcıya ve '
                         'yazıcı kuyruğuna bakın.')
    if 'hata' in sonuc:
        raise sonuc['hata']


def hata_mesaji(e):
    if isinstance(e, (YaziciBulunamadi, ZamanAsimi)):
        return str(e)
    if isinstance(e, TimeoutError):
        return 'Yazıcı yanıt vermiyor. Kapağı, kâğıdı ve yazıcının açık olduğunu kontrol edin.'
    if isinstance(e, FileNotFoundError) or getattr(e, 'errno', None) in (errno.ENOENT, errno.ENODEV, errno.ENXIO):
        return 'Yazıcı bağlı değil (veya gerekli paket eksik: %s). USB kablosunu ve yazıcının açık olduğunu kontrol edin.' % e
    if isinstance(e, PermissionError):
        return 'Yazıcı portuna izin yok. Linux\'ta kullanıcıyı lp grubuna ekleyin veya udev kuralı kurun.'
    if getattr(e, 'errno', None) == errno.EBUSY:
        return 'Yazıcı başka bir program tarafından kullanılıyor. 10 sn sonra tekrar deneyin.'
    return 'Yazıcıya gönderilemedi. Yazıcıyı kapatıp açıp tekrar deneyin.'


def gonder(veri, tur, ad):
    """(ok, mesaj). tur: windows | usb | aygit. Asla istisna fırlatmaz."""
    if tur not in ('windows', 'usb', 'aygit', 'seri'):
        return False, 'Yazıcı ayarlanmamış. Ayarlar sayfasından seçin.'
    if not _kilit.acquire(timeout=3):
        return False, 'Yazıcı şu an meşgul. Birkaç saniye sonra tekrar deneyin.'
    try:
        if _arka is not None and _arka.is_alive():
            return False, 'Önceki yazdırma isteği hâlâ yazıcı kuyruğunda takılı; yazıcıyı kontrol edin.'
        if tur == 'windows':
            _sinirli(_yaz_win, ad, veri)
        elif tur == 'usb':
            _yaz_usb(ad, veri)
        elif tur == 'seri':
            _sinirli(_yaz_seri, ad, veri)
        else:
            _yaz_aygit(ad, veri)
        return True, 'Etiket yazıcıya gönderildi.'
    except Exception as e:
        log.warning('Etiket yazdırılamadı (%s %s): %r', tur, ad, e)
        return False, hata_mesaji(e)
    finally:
        _kilit.release()


def ortamdan():
    """Kurulumda .env'e yazılan yazıcı seçimi → (tur, ad); yoksa (None, None). Öncelik: ETIKET_AYGIT, sonra Windows'ta
    ETIKET_YAZICI_ADI, diğer sistemlerde ETIKET_USB_ID (Windows'ta da USB kimliği varsa ikinci seçenek)."""
    e = lambda k: os.environ.get(k, '').strip()
    if e('ETIKET_AYGIT'):
        return 'aygit', e('ETIKET_AYGIT')
    if sys.platform == 'win32':
        if e('ETIKET_YAZICI_ADI'):
            return 'windows', e('ETIKET_YAZICI_ADI')
        if e('ETIKET_USB_ID'):
            return 'usb', e('ETIKET_USB_ID')
    else:
        if e('ETIKET_USB_ID'):
            return 'usb', e('ETIKET_USB_ID')
    return None, None


def usb_yazicilar():
    """Takılı USB aygıtları: [(vid:pid, ad, yazici_sinifi_mi)]. pyusb/libusb yoksa boş liste."""
    try:
        import usb.core
        import usb.util
    except Exception:
        return []
    sonuc = []
    try:
        for d in usb.core.find(find_all=True):
            sinif = d.bDeviceClass == 7
            try:
                for cfg in d:
                    for i in cfg:
                        if i.bInterfaceClass == 7:
                            sinif = True
            except Exception:
                pass
            try:
                ad = ((usb.util.get_string(d, d.iManufacturer) or '') + ' ' + (usb.util.get_string(d, d.iProduct) or '')).strip()
            except Exception:
                ad = ''
            if sinif or any(a in ad.lower() for a in ('xprinter', 'label', 'etiket', 'barcode', 'barkod')):
                sonuc.append(('%04x:%04x' % (d.idVendor, d.idProduct), ad or 'USB yazıcı', sinif))
    except Exception as ex:
        log.warning('USB tarama hatası: %r', ex)
    return sonuc
