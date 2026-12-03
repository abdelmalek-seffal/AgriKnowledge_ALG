# -*- coding: utf-8 -*-
import sqlite3
import os
import re
from pathlib import Path
from seed_data import CROPS, NUTRIENTS, SOURCES

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = Path(os.environ.get('AGRI_DATA_DIR', BASE_DIR / 'data'))
DB_PATH = DATA_DIR / 'agri_knowledge.db'

SCHEMA = '''
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS crops (
 id TEXT PRIMARY KEY, ar TEXT NOT NULL, fr TEXT, scientific TEXT NOT NULL,
 grp TEXT NOT NULL, wiki TEXT, soil TEXT, ph_min REAL, ph_max REAL,
 planting TEXT, season TEXT, nutrition TEXT, irrigation TEXT, symptoms TEXT,
 varieties TEXT, harvest TEXT, source_ids TEXT, image_path TEXT
);
CREATE TABLE IF NOT EXISTS nutrients (
 symbol TEXT PRIMARY KEY, name TEXT, class TEXT, mobility TEXT,
 visual TEXT, verify TEXT, caution TEXT, image_path TEXT
);
CREATE TABLE IF NOT EXISTS sources (
 id TEXT PRIMARY KEY, title TEXT, organization TEXT, url TEXT, note TEXT
);
CREATE TABLE IF NOT EXISTS roles (
 id INTEGER PRIMARY KEY,
 name TEXT NOT NULL UNIQUE CHECK (name IN ('ADMIN', 'USER'))
);
CREATE TABLE IF NOT EXISTS users (
 id INTEGER PRIMARY KEY,
 full_name TEXT NOT NULL,
 username TEXT NOT NULL COLLATE NOCASE UNIQUE,
 email TEXT NOT NULL COLLATE NOCASE UNIQUE,
 password_hash TEXT NOT NULL,
 is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS user_roles (
 user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 role_id INTEGER NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
 PRIMARY KEY (user_id, role_id)
);
CREATE TABLE IF NOT EXISTS fields (
 id INTEGER PRIMARY KEY,
 user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 name TEXT NOT NULL,
 location TEXT NOT NULL DEFAULT '',
 area REAL,
 area_unit TEXT NOT NULL DEFAULT 'm2' CHECK (area_unit IN ('m2', 'ha')),
 soil_type TEXT NOT NULL DEFAULT '',
 ph REAL,
 ec REAL,
 planting_start TEXT,
 image_path TEXT,
 notes TEXT NOT NULL DEFAULT '',
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS user_plants (
 id INTEGER PRIMARY KEY,
 user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 field_id INTEGER REFERENCES fields(id) ON DELETE SET NULL,
 crop_id TEXT REFERENCES crops(id) ON DELETE SET NULL,
 name TEXT NOT NULL,
 variety TEXT NOT NULL DEFAULT '',
 planted_at TEXT,
 plant_count INTEGER,
 growth_stage TEXT NOT NULL DEFAULT '',
 height REAL,
 leaf_count INTEGER,
 health_status TEXT NOT NULL DEFAULT 'متابعة',
 notes TEXT NOT NULL DEFAULT '',
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS plant_observations (
 id INTEGER PRIMARY KEY,
 user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 plant_id INTEGER NOT NULL REFERENCES user_plants(id) ON DELETE CASCADE,
 observed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 health_status TEXT NOT NULL DEFAULT '',
 temperature REAL,
 soil_moisture REAL,
 air_humidity REAL,
 water_liters REAL,
 height REAL,
 leaf_count INTEGER,
 symptoms TEXT NOT NULL DEFAULT '',
 notes TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS watering_records (
 id INTEGER PRIMARY KEY,
 user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 plant_id INTEGER NOT NULL REFERENCES user_plants(id) ON DELETE CASCADE,
 watered_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 water_liters REAL NOT NULL,
 method TEXT NOT NULL DEFAULT '',
 duration_minutes REAL,
 soil_moisture_before REAL,
 soil_moisture_after REAL,
 notes TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS fertilization_records (
 id INTEGER PRIMARY KEY,
 user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 plant_id INTEGER NOT NULL REFERENCES user_plants(id) ON DELETE CASCADE,
 fertilizer_type TEXT NOT NULL,
 npk TEXT NOT NULL DEFAULT '',
 micronutrients TEXT NOT NULL DEFAULT '',
 quantity REAL NOT NULL,
 applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 method TEXT NOT NULL DEFAULT '',
 result_notes TEXT NOT NULL DEFAULT '',
 notes TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS plant_images (
 id INTEGER PRIMARY KEY,
 user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 plant_id INTEGER REFERENCES user_plants(id) ON DELETE CASCADE,
 field_id INTEGER REFERENCES fields(id) ON DELETE CASCADE,
 observation_id INTEGER REFERENCES plant_observations(id) ON DELETE CASCADE,
 image_path TEXT NOT NULL,
 caption TEXT NOT NULL DEFAULT '',
 uploaded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 CHECK (plant_id IS NOT NULL OR field_id IS NOT NULL)
);
CREATE TABLE IF NOT EXISTS notifications (
 id INTEGER PRIMARY KEY,
 user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 plant_id INTEGER REFERENCES user_plants(id) ON DELETE CASCADE,
 title TEXT NOT NULL,
 message TEXT NOT NULL DEFAULT '',
 due_at TEXT,
 kind TEXT NOT NULL DEFAULT 'reminder',
 is_read INTEGER NOT NULL DEFAULT 0 CHECK (is_read IN (0, 1)),
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS activity_logs (
 id INTEGER PRIMARY KEY,
 user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
 action TEXT NOT NULL,
 entity_type TEXT NOT NULL DEFAULT '',
 entity_id TEXT NOT NULL DEFAULT '',
 details TEXT NOT NULL DEFAULT '',
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX IF NOT EXISTS idx_fields_user ON fields(user_id);
CREATE INDEX IF NOT EXISTS idx_user_plants_owner ON user_plants(user_id);
CREATE INDEX IF NOT EXISTS idx_user_plants_field ON user_plants(field_id);
CREATE INDEX IF NOT EXISTS idx_observations_owner_plant_date ON plant_observations(user_id, plant_id, observed_at);
CREATE INDEX IF NOT EXISTS idx_watering_owner_plant_date ON watering_records(user_id, plant_id, watered_at);
CREATE INDEX IF NOT EXISTS idx_fertilization_owner_plant_date ON fertilization_records(user_id, plant_id, applied_at);
CREATE INDEX IF NOT EXISTS idx_images_owner_plant ON plant_images(user_id, plant_id);
CREATE INDEX IF NOT EXISTS idx_notifications_owner_due ON notifications(user_id, due_at, is_read);
CREATE INDEX IF NOT EXISTS idx_activity_owner_date ON activity_logs(user_id, created_at);
'''

def connect():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute('PRAGMA foreign_keys = ON')
    con.execute('PRAGMA busy_timeout = 15000')
    return con

def initialize():
    """Create the schema and insert any missing starter records safely.

    Search currently uses parameterized LIKE queries, so the application does
    not require SQLite's optional FTS5 extension to start successfully.
    """
    con = connect()
    try:
        con.executescript(SCHEMA)
        with con:
            crop_columns = {row['name'] for row in con.execute('PRAGMA table_info(crops)')}
            if 'image_path' not in crop_columns:
                con.execute('ALTER TABLE crops ADD COLUMN image_path TEXT')
            nutrient_columns = {row['name'] for row in con.execute('PRAGMA table_info(nutrients)')}
            if 'image_path' not in nutrient_columns:
                con.execute('ALTER TABLE nutrients ADD COLUMN image_path TEXT')
            observation_columns = {row['name'] for row in con.execute('PRAGMA table_info(plant_observations)')}
            if 'height' not in observation_columns:
                con.execute('ALTER TABLE plant_observations ADD COLUMN height REAL')
            if 'leaf_count' not in observation_columns:
                con.execute('ALTER TABLE plant_observations ADD COLUMN leaf_count INTEGER')
            con.executemany('INSERT OR IGNORE INTO roles (name) VALUES (?)', [('ADMIN',), ('USER',)])
            for crop in CROPS:
                con.execute('''INSERT OR IGNORE INTO crops
                    (id, ar, fr, scientific, grp, wiki, soil, ph_min, ph_max,
                     planting, season, nutrition, irrigation, symptoms, varieties, harvest, source_ids)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''', (
                    crop['id'], crop['ar'], crop.get('fr', ''), crop['scientific'], crop['group'],
                    crop.get('wiki', ''), crop.get('soil', ''), crop.get('ph_min'), crop.get('ph_max'),
                    crop.get('planting', ''), crop.get('season', ''), crop.get('nutrition', ''),
                    crop.get('irrigation', ''), crop.get('symptoms', ''), crop.get('varieties', ''),
                    crop.get('harvest', ''), crop.get('source_ids', '')
                ))
            for nutrient in NUTRIENTS:
                con.execute('''INSERT OR IGNORE INTO nutrients
                    (symbol, name, class, mobility, visual, verify, caution)
                    VALUES (?,?,?,?,?,?,?)''', tuple(nutrient[key] for key in
                    ['symbol', 'name', 'class', 'mobility', 'visual', 'verify', 'caution']))
            for source in SOURCES:
                con.execute('''INSERT OR IGNORE INTO sources
                    (id, title, organization, url, note) VALUES (?,?,?,?,?)''', tuple(source[key] for key in
                    ['id', 'title', 'organization', 'url', 'note']))
    finally:
        con.close()

def row_to_dict(row):
    d = dict(row)
    d['group'] = d.pop('grp')
    return d

def list_crops(q='', group='', season='', nutrient='', ph=None, limit=200):
    con = connect()
    try:
        sql = 'SELECT * FROM crops WHERE 1=1'
        params = []
        if group:
            sql += ' AND grp = ?'; params.append(group)
        if season:
            sql += ' AND season LIKE ?'; params.append('%' + season + '%')
        if nutrient:
            sql += ' AND (nutrition LIKE ? OR symptoms LIKE ?)'; params += ['%' + nutrient + '%', '%' + nutrient + '%']
        if ph is not None:
            sql += ' AND ph_min <= ? AND ph_max >= ?'; params += [ph, ph]
        if q:
            # Use LIKE for reliable Arabic search without requiring FTS token syntax.
            sql += ''' AND (ar LIKE ? OR fr LIKE ? OR scientific LIKE ? OR grp LIKE ? OR soil LIKE ?
                      OR planting LIKE ? OR season LIKE ? OR nutrition LIKE ? OR irrigation LIKE ?
                      OR symptoms LIKE ? OR varieties LIKE ? OR harvest LIKE ? OR wiki LIKE ? OR id LIKE ?)'''
            params += ['%' + q + '%'] * 14
        sql += ' ORDER BY grp, ar LIMIT ?'; params.append(max(1, min(int(limit), 500)))
        return [row_to_dict(r) for r in con.execute(sql, params).fetchall()]
    finally:
        con.close()

def get_crop(crop_id):
    con = connect()
    try:
        row = con.execute('SELECT * FROM crops WHERE id=?', (crop_id,)).fetchone()
        if not row: return None
        d = row_to_dict(row)
        source_ids = [x for x in (d.get('source_ids') or '').split(',') if x]
        d['sources'] = [dict(r) for r in con.execute('SELECT * FROM sources WHERE id IN (%s)' % ','.join('?'*len(source_ids)), source_ids).fetchall()] if source_ids else []
        return d
    finally:
        con.close()

def get_nutrients():
    con = connect()
    try: return [dict(r) for r in con.execute('SELECT * FROM nutrients ORDER BY CASE class WHEN \'عنصر رئيسي\' THEN 1 WHEN \'عنصر ثانوي\' THEN 2 ELSE 3 END, symbol')]
    finally: con.close()

def get_sources():
    con = connect()
    try: return [dict(r) for r in con.execute('SELECT * FROM sources ORDER BY organization,title')]
    finally: con.close()

def groups():
    con = connect()
    try: return [r[0] for r in con.execute('SELECT DISTINCT grp FROM crops ORDER BY grp')]
    finally: con.close()

def add_crop(data):
    required = ['id','ar','scientific','group']
    if any(not str(data.get(k,'')).strip() for k in required):
        raise ValueError('الحقول المطلوبة: المعرّف والاسم العربي والاسم العلمي والمجموعة')
    crop_id = str(data['id']).strip().lower().replace(' ', '-')
    if not re.fullmatch(r'[a-z0-9_-]{1,80}', crop_id):
        raise ValueError('يجب أن يحتوي معرّف النبات على أحرف لاتينية أو أرقام أو شرطة فقط.')
    con = connect()
    try:
        con.execute('''INSERT INTO crops
            (id, ar, fr, scientific, grp, wiki, soil, ph_min, ph_max, planting, season,
             nutrition, irrigation, symptoms, varieties, harvest, source_ids)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''', (
            crop_id, data['ar'], data.get('fr',''), data['scientific'],
            data['group'], data.get('wiki',''), data.get('soil',''), data.get('ph_min'), data.get('ph_max'),
            data.get('planting',''), data.get('season',''), data.get('nutrition',''), data.get('irrigation',''),
            data.get('symptoms',''), data.get('varieties',''), data.get('harvest',''), data.get('source_ids','')))
        con.commit()
    finally: con.close()

def update_crop(crop_id, data):
    required = ['ar', 'scientific', 'group']
    if any(not str(data.get(key, '')).strip() for key in required):
        raise ValueError('الحقول المطلوبة: الاسم العربي والاسم العلمي والمجموعة')
    columns = {
        'ar': 'ar', 'fr': 'fr', 'scientific': 'scientific', 'group': 'grp',
        'wiki': 'wiki', 'soil': 'soil', 'ph_min': 'ph_min', 'ph_max': 'ph_max',
        'planting': 'planting', 'season': 'season', 'nutrition': 'nutrition',
        'irrigation': 'irrigation', 'symptoms': 'symptoms', 'varieties': 'varieties',
        'harvest': 'harvest', 'source_ids': 'source_ids'
    }
    updates = [(column, data[key]) for key, column in columns.items() if key in data]
    con = connect()
    try:
        cursor = con.execute(
            'UPDATE crops SET ' + ', '.join(f'"{column}" = ?' for column, _ in updates) + ' WHERE id = ?',
            [value for _, value in updates] + [crop_id]
        )
        if cursor.rowcount == 0:
            return False
        con.commit()
        return True
    finally:
        con.close()

def delete_crop(crop_id):
    con = connect()
    try:
        cursor = con.execute('DELETE FROM crops WHERE id = ?', (crop_id,))
        con.commit()
        return cursor.rowcount > 0
    finally:
        con.close()
