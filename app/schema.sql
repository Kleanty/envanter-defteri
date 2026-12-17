-- Envanter ve Yedek Parça Yönetim Sistemi: veritabanı şeması (Aşama 2 taslağı)
-- Para: kuruş (tam sayı). Miktar: binde bir birim (tam sayı, 1 adet = 1000). Vergi: baz puan (%20 = 2000).
-- Zaman: UTC, ISO 8601.

CREATE TABLE users(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  username TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN ('yonetici','personel')),
  active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE units(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE,
  decimals INTEGER NOT NULL DEFAULT 0
);
INSERT INTO units(name, decimals) VALUES ('Adet',0), ('Takım',0), ('Kutu',0), ('Metre',3), ('Litre',3);

CREATE TABLE categories(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  parent_id INTEGER REFERENCES categories(id),
  name TEXT NOT NULL,
  UNIQUE(parent_id, name)
);

CREATE TABLE suppliers(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  contact_person TEXT, phone TEXT, email TEXT,
  tax_office TEXT, tax_no TEXT, address TEXT, notes TEXT,
  active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE customers(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  phone TEXT, email TEXT,
  tax_office TEXT, tax_no TEXT, address TEXT, notes TEXT,
  active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE products(
  id INTEGER PRIMARY KEY AUTOINCREMENT,            -- kalıcı sistem kimliği, yeniden kullanılmaz
  sku TEXT NOT NULL UNIQUE,                        -- düzenlenebilir işletme kodu
  name TEXT NOT NULL,
  description TEXT, brand TEXT, manufacturer TEXT,
  category_id INTEGER REFERENCES categories(id),
  unit_id INTEGER NOT NULL DEFAULT 1 REFERENCES units(id),
  buy_price INTEGER NOT NULL DEFAULT 0,
  sell_price INTEGER NOT NULL DEFAULT 0,           -- KDV dahil
  tax_bp INTEGER NOT NULL DEFAULT 2000,
  avg_cost INTEGER NOT NULL DEFAULT 0,             -- ağırlıklı ortalama alış maliyeti
  min_milli INTEGER, max_milli INTEGER,
  supplier_id INTEGER REFERENCES suppliers(id),
  image TEXT, notes TEXT,
  active INTEGER NOT NULL DEFAULT 1,
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE product_codes(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE RESTRICT,
  kind TEXT NOT NULL CHECK(kind IN ('sistem','ean13','upc','barkod','mpn','oem','muadil')),
  code TEXT NOT NULL,
  code_norm TEXT NOT NULL,
  UNIQUE(product_id, kind, code_norm)
);
-- Barkod türleri bütün sistemde benzersiz; mpn/oem/muadil aynı kodla birden fazla ürüne denk gelebilir.
CREATE UNIQUE INDEX ux_barkod ON product_codes(code_norm) WHERE kind IN ('sistem','ean13','upc','barkod');
CREATE INDEX ix_codes_norm ON product_codes(code_norm);

CREATE TABLE vehicles(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  make TEXT NOT NULL, model TEXT NOT NULL,
  year_from INTEGER, year_to INTEGER,
  engine_type TEXT, engine_code TEXT
);
CREATE TABLE product_fitments(
  product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
  vehicle_id INTEGER NOT NULL REFERENCES vehicles(id) ON DELETE CASCADE,
  note TEXT,
  PRIMARY KEY(product_id, vehicle_id)
);

CREATE TABLE locations(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  parent_id INTEGER REFERENCES locations(id),
  kind TEXT NOT NULL CHECK(kind IN ('depo','raf','bolme')),
  code TEXT NOT NULL UNIQUE,                       -- insan okur kod (A01-01); etiket kodu L + id
  name TEXT,
  active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE stock(
  product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE RESTRICT,
  location_id INTEGER NOT NULL REFERENCES locations(id) ON DELETE RESTRICT,
  qty_milli INTEGER NOT NULL,
  PRIMARY KEY(product_id, location_id)
);

CREATE TABLE stock_movements(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE RESTRICT,
  location_id INTEGER NOT NULL REFERENCES locations(id) ON DELETE RESTRICT,
  type TEXT NOT NULL CHECK(type IN ('ilk_stok','giris','satis','iade','alis_iadesi','transfer_cikis',
        'transfer_giris','sayim_farki','fire','duzeltme','ic_kullanim','iptal')),
  delta_milli INTEGER NOT NULL CHECK(delta_milli <> 0),
  before_milli INTEGER NOT NULL,
  after_milli INTEGER NOT NULL,
  user_id INTEGER REFERENCES users(id),
  note TEXT,
  doc_type TEXT, doc_id INTEGER,
  reverses_id INTEGER UNIQUE REFERENCES stock_movements(id),   -- bir hareket en fazla bir kez iptal edilir
  transfer_group TEXT,
  request_key TEXT UNIQUE,                                     -- çift gönderim koruması
  unit_cost INTEGER,                                           -- giriş: alış maliyeti; satış/iade: o andaki ortalama maliyet
  unit_price INTEGER                                           -- satış/iade: KDV dahil birim satış fiyatı (kuruş)
);
CREATE INDEX ix_mov_product ON stock_movements(product_id, id);
CREATE INDEX ix_mov_doc ON stock_movements(doc_type, doc_id);

-- Hareket defteri eklenir, değiştirilmez, silinmez.
CREATE TRIGGER trg_mov_no_update BEFORE UPDATE ON stock_movements
BEGIN SELECT RAISE(ABORT, 'Stok hareketi değiştirilemez; iptal için ters hareket yazın.'); END;
CREATE TRIGGER trg_mov_no_delete BEFORE DELETE ON stock_movements
BEGIN SELECT RAISE(ABORT, 'Stok hareketi silinemez; iptal için ters hareket yazın.'); END;

CREATE TABLE purchase_orders(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  no TEXT NOT NULL UNIQUE,
  supplier_id INTEGER NOT NULL REFERENCES suppliers(id),
  status TEXT NOT NULL DEFAULT 'acik' CHECK(status IN ('taslak','acik','kismen','tamam','iptal')),
  expected_date TEXT, note TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE po_lines(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  po_id INTEGER NOT NULL REFERENCES purchase_orders(id) ON DELETE CASCADE,
  product_id INTEGER NOT NULL REFERENCES products(id),
  qty_milli INTEGER NOT NULL CHECK(qty_milli > 0),
  price INTEGER NOT NULL, discount_bp INTEGER NOT NULL DEFAULT 0, tax_bp INTEGER NOT NULL DEFAULT 2000
);
CREATE TABLE goods_receipts(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  no TEXT NOT NULL UNIQUE,
  po_id INTEGER REFERENCES purchase_orders(id),
  supplier_id INTEGER REFERENCES suppliers(id),
  note TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE receipt_lines(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  receipt_id INTEGER NOT NULL REFERENCES goods_receipts(id) ON DELETE CASCADE,
  po_line_id INTEGER REFERENCES po_lines(id),
  product_id INTEGER NOT NULL REFERENCES products(id),
  location_id INTEGER NOT NULL REFERENCES locations(id),
  qty_milli INTEGER NOT NULL CHECK(qty_milli > 0),
  price INTEGER NOT NULL
);

CREATE TABLE sales(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  no TEXT NOT NULL UNIQUE,
  customer_id INTEGER REFERENCES customers(id),    -- boşsa peşin müşteri
  status TEXT NOT NULL DEFAULT 'tamam' CHECK(status IN ('tamam','iptal')),
  total INTEGER NOT NULL, tax_total INTEGER NOT NULL, discount_total INTEGER NOT NULL DEFAULT 0,
  request_key TEXT UNIQUE,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE sale_lines(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  sale_id INTEGER NOT NULL REFERENCES sales(id) ON DELETE CASCADE,
  product_id INTEGER NOT NULL REFERENCES products(id),
  location_id INTEGER NOT NULL REFERENCES locations(id),
  qty_milli INTEGER NOT NULL CHECK(qty_milli > 0),
  price INTEGER NOT NULL, discount_bp INTEGER NOT NULL DEFAULT 0, tax_bp INTEGER NOT NULL DEFAULT 2000
);
CREATE TABLE returns(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  sale_id INTEGER NOT NULL REFERENCES sales(id),
  note TEXT,
  created_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE return_lines(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  return_id INTEGER NOT NULL REFERENCES returns(id) ON DELETE CASCADE,
  sale_line_id INTEGER NOT NULL REFERENCES sale_lines(id),
  location_id INTEGER NOT NULL REFERENCES locations(id),
  qty_milli INTEGER NOT NULL CHECK(qty_milli > 0)
);

CREATE TABLE count_sessions(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'acik' CHECK(status IN ('acik','onaylandi','iptal')),
  created_by INTEGER REFERENCES users(id),
  approved_by INTEGER REFERENCES users(id),
  created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  approved_at TEXT
);
CREATE TABLE count_lines(
  session_id INTEGER NOT NULL REFERENCES count_sessions(id) ON DELETE CASCADE,
  product_id INTEGER NOT NULL REFERENCES products(id),
  location_id INTEGER NOT NULL REFERENCES locations(id),
  expected_milli INTEGER NOT NULL,                 -- sayıldığı andaki defter stoku
  counted_milli INTEGER NOT NULL,
  counted_by INTEGER REFERENCES users(id),
  counted_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  PRIMARY KEY(session_id, product_id, location_id)
);

CREATE TABLE label_templates(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL UNIQUE,
  width_mm REAL NOT NULL, height_mm REAL NOT NULL, dpi INTEGER NOT NULL,
  elements TEXT NOT NULL,                          -- JSON, mm cinsinden konumlar
  x_offset INTEGER NOT NULL DEFAULT 0, y_offset INTEGER NOT NULL DEFAULT 0,
  density INTEGER NOT NULL DEFAULT 8,
  is_default INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE audit_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
  user_id INTEGER REFERENCES users(id),
  action TEXT NOT NULL, entity TEXT NOT NULL, entity_id INTEGER,
  before TEXT, after TEXT
);

CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
INSERT INTO settings(key, value) VALUES ('negatif_stok','0');
