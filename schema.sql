PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS documents(
 id TEXT PRIMARY KEY,name TEXT NOT NULL, size INTEGER NOT NULL, digest TEXT NOT NULL,
 created TEXT DEFAULT CURRENT_TIMESTAMP,state TEXT DEFAULT 'queued',
 done INTEGER DEFAULT 0, units INTEGER DEFAULT 0, error TEXT, lease TEXT, heartbeat INTEGER,attempt INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS queue ON documents(state,created);
CREATE TABLE IF NOT EXISTS records(
 id INTEGER PRIMARY KEY AUTOINCREMENT, doc TEXT REFERENCES documents(id) ON DELETE CASCADE,
 source TEXT, raw TEXT, data TEXT, notes TEXT, errors TEXT, identity TEXT, vector BLOB, revision INTEGER DEFAULT 1);
CREATE INDEX IF NOT EXISTS duplicates ON records(identity);
CREATE INDEX IF NOT EXISTS parent ON records(doc,id);
CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,doc TEXT REFERENCES documents(id),created TEXT DEFAULT CURRENT_TIMESTAMP,action TEXT,details TEXT);
CREATE INDEX IF NOT EXISTS history ON events(doc,id);
CREATE VIEW IF NOT EXISTS reviewed AS SELECT r.*,
 EXISTS(SELECT 1 FROM records b JOIN documents d ON d.id=b.doc WHERE b.identity=r.identity AND b.id!=r.id AND d.state='complete') AS duplicate
 FROM records r;
CREATE TABLE IF NOT EXISTS combined(doc TEXT PRIMARY KEY REFERENCES documents(id) ON DELETE CASCADE);
