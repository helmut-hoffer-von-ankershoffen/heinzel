// The relay's storage in the Worker (ADR 0176): one table in the SQLite database of the relay's single Durable Object.
// Every call is synchronous SQL behind an async signature, so a get and the put after it run with no other request in
// between: rate limits and the replay check are exact. Expired rows are invisible at once and deleted by `prune`,
// which the object's alarm runs every hour.

// WITHOUT ROWID: the key is the table's own order, with no second index that would double every billed row write.
const TABLE =
  "CREATE TABLE IF NOT EXISTS entries (key TEXT PRIMARY KEY, value TEXT NOT NULL, expires INTEGER) WITHOUT ROWID";

export class SqlStore {
  /** `sql`: the object's `ctx.storage.sql` (`exec(query, ...bindings)` returning a cursor); `clock()` in seconds. */
  constructor(sql, clock = () => Math.floor(Date.now() / 1000)) {
    this.sql = sql;
    this.clock = clock;
    sql.exec(TABLE);
  }
  async get(key) {
    const rows = this.sql
      .exec("SELECT value FROM entries WHERE key = ? AND (expires IS NULL OR expires > ?)", key, this.clock())
      .toArray();
    return rows.length ? rows[0].value : null;
  }
  async put(key, value, options = {}) {
    const expires = options.expirationTtl ? this.clock() + options.expirationTtl : null;
    this.sql.exec(
      "INSERT INTO entries (key, value, expires) VALUES (?, ?, ?) " +
        "ON CONFLICT (key) DO UPDATE SET value = excluded.value, expires = excluded.expires",
      key,
      String(value),
      expires,
    );
  }
  async delete(key) {
    this.sql.exec("DELETE FROM entries WHERE key = ?", key);
  }
  /** Delete what expired; the number of rows left. */
  prune() {
    this.sql.exec("DELETE FROM entries WHERE expires IS NOT NULL AND expires <= ?", this.clock());
    return Number(this.sql.exec("SELECT count(*) AS left FROM entries").toArray()[0].left);
  }
}
