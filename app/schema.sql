CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY,
  username TEXT UNIQUE NOT NULL,
  password_hash TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('client', 'courier', 'operator', 'manager', 'admin')),
  failed INTEGER NOT NULL DEFAULT 0,
  locked_until TEXT,
  client_id INTEGER REFERENCES clients(id)
);

CREATE TABLE IF NOT EXISTS clients (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  phone TEXT UNIQUE,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS products (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  price INTEGER NOT NULL CHECK (price >= 0),
  aliases TEXT NOT NULL DEFAULT '',
  active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS orders (
  id INTEGER PRIMARY KEY,
  client_id INTEGER NOT NULL REFERENCES clients(id),
  channel TEXT NOT NULL,
  pickup TEXT,
  status TEXT NOT NULL DEFAULT 'new'
    CHECK (status IN ('new', 'cooking', 'ready', 'done', 'cancelled')),
  paid INTEGER NOT NULL DEFAULT 0,
  total INTEGER NOT NULL,
  note TEXT NOT NULL DEFAULT '',
  created_at TEXT NOT NULL,
  created_by TEXT NOT NULL,
  done_at TEXT,
  kind TEXT NOT NULL DEFAULT 'pickup' CHECK (kind IN ('hall', 'pickup', 'delivery')),
  address TEXT NOT NULL DEFAULT '',
  courier TEXT,
  pay_method TEXT CHECK (pay_method IN ('cash', 'card')),
  paid_at TEXT,
  paid_by TEXT,
  cash_received INTEGER,
  card_last4 TEXT,
  auth_code TEXT,
  track TEXT UNIQUE,
  user_id INTEGER REFERENCES users(id)
);

-- name/price are copied so old orders keep their price after catalog changes
CREATE TABLE IF NOT EXISTS order_items (
  id INTEGER PRIMARY KEY,
  order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  product_id INTEGER REFERENCES products(id),
  name TEXT NOT NULL,
  price INTEGER NOT NULL,
  qty INTEGER NOT NULL CHECK (qty BETWEEN 1 AND 99)
);

CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY,
  at TEXT NOT NULL,
  user TEXT NOT NULL,
  action TEXT NOT NULL,
  details TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_orders_created ON orders(created_at);
CREATE INDEX IF NOT EXISTS idx_items_order ON order_items(order_id);
