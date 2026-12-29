import os
import re
import sqlite3

DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()

if DATABASE_URL:
    import psycopg2
    from psycopg2.extras import RealDictCursor

class FilaHibrida(dict):
    def __getitem__(self, key):
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)

class CursorPuente:
    def __init__(self, cur, es_pg=False):
        self.cur = cur
        self.es_pg = es_pg
        self.lastrowid = None
        self._vacio = False

    def _adaptar_sql(self, sql: str) -> str:
        if not self.es_pg:
            return sql
        s = sql.strip()
        if s.upper().startswith("PRAGMA"):
            return ""
        s = re.sub(r"ALTER\s+TABLE\s+(\w+)\s+ADD\s+COLUMN\s+(?!IF\s+NOT\s+EXISTS)", r"ALTER TABLE \1 ADD COLUMN IF NOT EXISTS ", s, flags=re.IGNORECASE)
        s = re.sub(r"INTEGER\s+PRIMARY\s+KEY\s+AUTOINCREMENT", "SERIAL PRIMARY KEY", s, flags=re.IGNORECASE)
        s = re.sub(r"\bAUTOINCREMENT\b", "", s, flags=re.IGNORECASE)
        s = re.sub(r"\bDATETIME\b", "TIMESTAMP", s, flags=re.IGNORECASE)
        s = re.sub(r"INSERT\s+OR\s+IGNORE\s+INTO", "INSERT INTO", s, flags=re.IGNORECASE)
        if "INSERT OR IGNORE" in sql.upper() and "ON CONFLICT" not in s.upper():
            s = s.rstrip(";") + " ON CONFLICT DO NOTHING"
        s = re.sub(r"INSERT\s+OR\s+REPLACE\s+INTO\s+clientes_padron", "INSERT INTO clientes_padron", s, flags=re.IGNORECASE)
        if "clientes_padron" in s and "INSERT OR REPLACE" in sql.upper():
            s = s.rstrip(";") + " ON CONFLICT (doc) DO UPDATE SET nombre=EXCLUDED.nombre, direccion=EXCLUDED.direccion"
        s = re.sub(r"INSERT\s+OR\s+REPLACE\s+INTO\s+empresa_config", "INSERT INTO empresa_config", s, flags=re.IGNORECASE)
        if "empresa_config" in s and "INSERT OR REPLACE" in sql.upper():
            s = s.rstrip(";") + " ON CONFLICT (ruc) DO UPDATE SET razon_social=EXCLUDED.razon_social, nombre_comercial=EXCLUDED.nombre_comercial, direccion=EXCLUDED.direccion, departamento=EXCLUDED.departamento, provincia=EXCLUDED.provincia, distrito=EXCLUDED.distrito, ubigeo=EXCLUDED.ubigeo, whatsapp=EXCLUDED.whatsapp, correo=EXCLUDED.correo, vence_certificado=EXCLUDED.vence_certificado, observaciones=EXCLUDED.observaciones, activa=EXCLUDED.activa"
        s = s.replace("printf('%08d', c.numero)", "LPAD(c.numero::text, 8, '0')")
        s = s.replace("?", "%s")
        return s

    def execute(self, sql: str, params=()):
        self._vacio = False
        sql_final = self._adaptar_sql(sql)
        if not sql_final:
            self._vacio = True
            return self
        if self.es_pg and sql_final.lstrip().upper().startswith("INSERT") and "RETURNING" not in sql_final.upper() and "ON CONFLICT DO NOTHING" not in sql_final.upper():
            try:
                self.cur.execute("SAVEPOINT sp_ins")
                self.cur.execute(sql_final.rstrip(";") + " RETURNING id", params)
                row = self.cur.fetchone()
                if row and "id" in row:
                    self.lastrowid = row["id"]
                self.cur.execute("RELEASE SAVEPOINT sp_ins")
                return self
            except Exception:
                self.cur.execute("ROLLBACK TO SAVEPOINT sp_ins")
        self.cur.execute(sql_final, params)
        return self

    def executemany(self, sql: str, seq_params):
        for params in seq_params:
            self.execute(sql, params)
        return self

    def fetchone(self):
        if self._vacio:
            return None
        r = self.cur.fetchone()
        if r is None:
            return None
        return FilaHibrida(r) if self.es_pg else r

    def fetchall(self):
        if self._vacio:
            return []
        rows = self.cur.fetchall()
        return [FilaHibrida(r) for r in rows] if self.es_pg else rows

class ConexionPuente:
    def __init__(self):
        self.es_pg = bool(DATABASE_URL)
        if self.es_pg:
            self.conn = psycopg2.connect(DATABASE_URL, cursor_factory=RealDictCursor)
        else:
            self.conn = sqlite3.connect("xjp_transporte.db", check_same_thread=False)
            self.conn.row_factory = sqlite3.Row

    def cursor(self):
        return CursorPuente(self.conn.cursor(), self.es_pg)

    def execute(self, sql: str, params=()):
        c = self.cursor()
        return c.execute(sql, params)

    def executemany(self, sql: str, seq_params):
        c = self.cursor()
        return c.executemany(sql, seq_params)

    def commit(self):
        self.conn.commit()

    def close(self):
        self.conn.close()

def conectar_bd():
    return ConexionPuente()
