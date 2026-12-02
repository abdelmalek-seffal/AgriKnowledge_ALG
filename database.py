# -*- coding: utf-8 -*-
import sqlite3
import os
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
 varieties TEXT, harvest TEXT, source_ids TEXT
);
CREATE TABLE IF NOT EXISTS nutrients (
 symbol TEXT PRIMARY KEY, name TEXT, class TEXT, mobility TEXT,
 visual TEXT, verify TEXT, caution TEXT
);
CREATE TABLE IF NOT EXISTS sources (
 id TEXT PRIMARY KEY, title TEXT, organization TEXT, url TEXT, note TEXT
);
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
    con = connect()
    try:
        con.execute('''INSERT INTO crops VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''', (
            data['id'].strip().lower().replace(' ','-'), data['ar'], data.get('fr',''), data['scientific'],
            data['group'], data.get('wiki',''), data.get('soil',''), data.get('ph_min'), data.get('ph_max'),
            data.get('planting',''), data.get('season',''), data.get('nutrition',''), data.get('irrigation',''),
            data.get('symptoms',''), data.get('varieties',''), data.get('harvest',''), data.get('source_ids','')))
        con.commit()
    finally: con.close()
