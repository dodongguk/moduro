"""모두로(MODURO) 서버 — 1단계: 뼈대, 회원가입/로그인, 역할 선택, 프로필.

실행:  python server.py
설정은 모두 환경변수로 받는다 (README 참고). 외부 패키지 없이 표준 라이브러리만 사용한다.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import mimetypes
import os
import re
import secrets
import sqlite3
import sys
import threading
import time
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / 'static'

# ---------------------------------------------------------------- 설정 (환경변수)
HOST = os.environ.get('MODURO_HOST', '127.0.0.1')
PORT = int(os.environ.get('MODURO_PORT') or os.environ.get('PORT') or '8000')   # PORT는 Render 같은 서버가 알려 주는 값
DB_PATH = Path(os.environ.get('MODURO_DB', str(BASE_DIR / 'data' / 'moduro.db')))
SESSION_DAYS = int(os.environ.get('MODURO_SESSION_DAYS', '14'))
# 인터넷 공개 모드(터널/HTTPS 뒤). 켜면 Secure 쿠키가 기본으로 켜진다
PUBLIC = os.environ.get('MODURO_PUBLIC', '0') == '1'
# HTTPS로 배포할 때 1로 설정하면 쿠키에 Secure가 붙는다 (공개 모드면 기본 1)
SECURE_COOKIE = os.environ.get('MODURO_SECURE_COOKIE', '1' if PUBLIC else '0') == '1'
# 가입 허용 메일 도메인 (기본: 동국대)
EMAIL_DOMAIN = os.environ.get('MODURO_EMAIL_DOMAIN', 'dgu.ac.kr').lower()
# Cloudflare 터널 등 프록시 뒤에서 돌 때 1: 실제 접속자 IP를 CF-Connecting-IP/X-Forwarded-For에서 읽음
TRUST_PROXY = os.environ.get('MODURO_TRUST_PROXY', '0') == '1'
# 지도 타일 주소. OSM이 막히면 다른 타일 서버로 바꿀 수 있음 ({s} {z} {x} {y} 사용). 키가 필요한 서버는 쓰지 말 것(주소가 브라우저에 노출됨)
TILE_URL = os.environ.get('MODURO_TILE_URL', 'https://tile.openstreetmap.org/{z}/{x}/{y}.png')
TILE_ATTRIBUTION = os.environ.get('MODURO_TILE_ATTRIBUTION',
                                  '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> 기여자')

# 시도 횟수 제한 (창 길이 초, 최대 횟수)
RATE_WINDOW = 10 * 60
LOGIN_FAIL_PER_USER = 8      # 같은 아이디로 10분에 8번 실패하면 잠시 막음
LOGIN_FAIL_PER_IP = 30       # 같은 IP에서 10분에 30번 실패
SIGNUP_PER_IP = 40           # 가입 시작/아이디 확인 요청, 같은 IP에서 10분에 40번

STATIC_TYPES = {
    '.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
    '.css': 'text/css; charset=utf-8', '.json': 'application/json; charset=utf-8',
    '.webp': 'image/webp', '.png': 'image/png', '.jpg': 'image/jpeg', '.svg': 'image/svg+xml',
    '.ico': 'image/x-icon',
}

SESSION_COOKIE = 'moduro_session'
SIGNUP_TTL = 30 * 60          # 가입 1단계 후 30분 안에 2단계를 마쳐야 함
MAX_BODY = 64 * 1024

ROLES = ('requester', 'companion')   # 동행 요구자, 동행자
AVATAR_COUNT = 12
BIRTH_YEAR_MIN, BIRTH_YEAR_MAX = 1980, 2020

USERNAME_RE = re.compile(r'^[A-Za-z0-9_]{4,20}$')
MBTI_RE = re.compile(r'^[EI][SN][TF][JP]$')

# ---------------------------------------------------------------- DB
SCHEMA = """
PRAGMA foreign_keys = ON;

-- 회원. role: requester(동행 요구자) / companion(동행자), 최초 로그인 때 한 번 정함
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    email         TEXT NOT NULL UNIQUE COLLATE NOCASE,
    name          TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role          TEXT CHECK (role IN ('requester', 'companion')),
    created_at    INTEGER NOT NULL,
    role_set_at   INTEGER,
    is_admin      INTEGER NOT NULL DEFAULT 0,    -- 3단계: python server.py make-admin 아이디 로만 지정
    guardian_phone TEXT                          -- 보호자 전화번호(가입 때 입력). 본인 화면에만 보이고 다른 사용자에게는 나가지 않음
);

-- 프로필. 실명(users.name)과 학번은 본인에게만 보인다
CREATE TABLE IF NOT EXISTS profiles (
    user_id     INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    nickname    TEXT,
    department  TEXT,
    student_id  TEXT,
    birth_year  INTEGER CHECK (birth_year BETWEEN 1980 AND 2020),
    mbti        TEXT,
    avatar      INTEGER CHECK (avatar BETWEEN 1 AND 12),
    updated_at  INTEGER
);

-- 로그인 세션. 토큰 원문은 쿠키에만 있고 DB에는 해시만 저장
CREATE TABLE IF NOT EXISTS sessions (
    token_hash  TEXT PRIMARY KEY,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at  INTEGER NOT NULL,
    expires_at  INTEGER NOT NULL
);

-- 가입 도중 임시 데이터 (1단계: 이름+메일 확인 → 2단계: 아이디/비밀번호)
CREATE TABLE IF NOT EXISTS signups (
    token_hash  TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    email       TEXT NOT NULL,
    created_at  INTEGER NOT NULL,
    expires_at  INTEGER NOT NULL,
    guardian_phone TEXT
);

-- 동행 요청과 상태/시간 (2단계)
-- status: open(대기) → helper_accepted(동행자 수락) → confirmed(요구자 최종 수락) → active(동행 중) → done(완료)
--         cancelled(요청 취소·30분 만료), closed(매칭 종료·최종 거절)
-- origin_lat/lng: 요청할 때 요구자 위치(동의한 경우만). 매칭 확정 전에는 절대 다른 사람에게 보내지 않음
CREATE TABLE IF NOT EXISTS requests (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    requester_id  INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    companion_id  INTEGER REFERENCES users(id) ON DELETE SET NULL,
    origin        TEXT,
    destination   TEXT,
    origin_lat    REAL,
    origin_lng    REAL,
    dest_lat      REAL,
    dest_lng      REAL,
    meet_at       INTEGER,
    note          TEXT,                 -- 요구자가 쓴 도움 내용
    status        TEXT NOT NULL DEFAULT 'open'
                  CHECK (status IN ('open', 'helper_accepted', 'confirmed', 'active', 'done', 'cancelled', 'closed')),
    created_at    INTEGER NOT NULL,
    matched_at    INTEGER,              -- 동행자 수락 시각
    started_at    INTEGER,
    ended_at      INTEGER,
    duration_sec  INTEGER,
    expires_at    INTEGER,              -- 이때까지 아무도 수락 안 하면 cancelled
    confirmed_at  INTEGER,
    closed_at     INTEGER,
    close_reason  TEXT,                 -- expired / requester_cancelled / requester_declined / companion_cancelled
    completed     INTEGER NOT NULL DEFAULT 0
);

-- 동행자가 요청을 거절한 기록 (같은 요청을 다시 보여주지 않기 위함)
CREATE TABLE IF NOT EXISTS declines (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id  INTEGER NOT NULL REFERENCES requests(id) ON DELETE CASCADE,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    reason      TEXT,
    created_at  INTEGER NOT NULL,
    UNIQUE (request_id, user_id)
);

-- 동행 중 위치 기록
CREATE TABLE IF NOT EXISTS locations (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    request_id   INTEGER NOT NULL REFERENCES requests(id) ON DELETE CASCADE,
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    lat          REAL NOT NULL,
    lng          REAL NOT NULL,
    accuracy     REAL,
    recorded_at  INTEGER NOT NULL
);

-- 알림
CREATE TABLE IF NOT EXISTS notices (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    type        TEXT NOT NULL,
    message     TEXT NOT NULL,
    request_id  INTEGER REFERENCES requests(id) ON DELETE CASCADE,
    link        TEXT,
    is_read     INTEGER NOT NULL DEFAULT 0,
    created_at  INTEGER NOT NULL
);

-- 시설 제보와 답변
CREATE TABLE IF NOT EXISTS reports (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id        INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    category       TEXT NOT NULL,
    title          TEXT NOT NULL,
    description    TEXT NOT NULL,
    location_text  TEXT,
    lat            REAL,
    lng            REAL,
    photo_path     TEXT,
    status         TEXT NOT NULL DEFAULT 'received'
                   CHECK (status IN ('received', 'in_review', 'resolved', 'rejected')),
    answer         TEXT,
    answered_at    INTEGER,
    created_at     INTEGER NOT NULL
);

-- 게시글
CREATE TABLE IF NOT EXISTS posts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    category    TEXT,
    title       TEXT NOT NULL,
    body        TEXT NOT NULL,
    created_at  INTEGER NOT NULL,
    updated_at  INTEGER
);

-- 좋아요 (사용자당 글 하나에 한 번)
CREATE TABLE IF NOT EXISTS likes (
    post_id     INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at  INTEGER NOT NULL,
    PRIMARY KEY (post_id, user_id)
);

-- 댓글
CREATE TABLE IF NOT EXISTS comments (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    post_id     INTEGER NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    body        TEXT NOT NULL,
    created_at  INTEGER NOT NULL
);

-- 비상연락처 (본인과 SOS 처리에만 쓰이며 다른 사용자·일반 API에는 나가지 않음)
CREATE TABLE IF NOT EXISTS emergency_contacts (
    user_id     INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    phone       TEXT NOT NULL,
    relation    TEXT NOT NULL,
    consent     INTEGER NOT NULL DEFAULT 0,
    created_at  INTEGER NOT NULL,
    updated_at  INTEGER NOT NULL
);

-- SOS 긴급 요청 (위치는 없을 수 있음)
CREATE TABLE IF NOT EXISTS sos_requests (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id        INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    lat            REAL,
    lng            REAL,
    created_at     INTEGER NOT NULL,
    status         TEXT NOT NULL DEFAULT 'unconfirmed' CHECK (status IN ('unconfirmed', 'responding', 'resolved')),
    sms_status     TEXT NOT NULL DEFAULT 'mock_sent',
    call119_status TEXT NOT NULL DEFAULT 'mock_sent',
    resolved_at    INTEGER
);

-- 동행 버킷리스트: 활동 (작성자도 bucket_members에 확정 참여자로 들어감)
CREATE TABLE IF NOT EXISTS bucket_items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title       TEXT NOT NULL,
    category    TEXT NOT NULL,
    description TEXT NOT NULL,
    start_at    INTEGER NOT NULL,
    place       TEXT NOT NULL,
    capacity    INTEGER NOT NULL CHECK (capacity BETWEEN 2 AND 10),
    tags        TEXT NOT NULL DEFAULT '[]',
    status      TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'full', 'done', 'cancelled')),
    created_at  INTEGER NOT NULL,
    closed_at   INTEGER
);

-- 동행 버킷리스트: 참여 (신청 → 승인, 개인별 완료 확인)
CREATE TABLE IF NOT EXISTS bucket_members (
    item_id      INTEGER NOT NULL REFERENCES bucket_items(id) ON DELETE CASCADE,
    user_id      INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    status       TEXT NOT NULL CHECK (status IN ('pending', 'accepted', 'rejected', 'cancelled')),
    applied_at   INTEGER NOT NULL,
    decided_at   INTEGER,
    completed_at INTEGER,
    PRIMARY KEY (item_id, user_id)
);

"""

# 표 생성 뒤(마이그레이션 뒤)에 만드는 인덱스
INDEXES = """
CREATE INDEX IF NOT EXISTS idx_sessions_user   ON sessions(user_id);
CREATE INDEX IF NOT EXISTS idx_requests_status ON requests(status, created_at);
-- 중복 방지: 요구자는 진행 중인 요청을 하나만, 동행자는 진행 중인 매칭을 하나만 가질 수 있음 (DB가 직접 막음)
CREATE UNIQUE INDEX IF NOT EXISTS uq_requests_requester_live ON requests(requester_id)
    WHERE status IN ('open', 'helper_accepted', 'confirmed', 'active');
CREATE UNIQUE INDEX IF NOT EXISTS uq_requests_companion_live ON requests(companion_id)
    WHERE status IN ('helper_accepted', 'confirmed', 'active');
CREATE INDEX IF NOT EXISTS idx_locations_user  ON locations(request_id, user_id);
CREATE INDEX IF NOT EXISTS idx_requests_req    ON requests(requester_id);
CREATE INDEX IF NOT EXISTS idx_requests_comp   ON requests(companion_id);
CREATE INDEX IF NOT EXISTS idx_locations_req   ON locations(request_id, recorded_at);
CREATE INDEX IF NOT EXISTS idx_notices_user    ON notices(user_id, is_read);
CREATE INDEX IF NOT EXISTS idx_reports_status  ON reports(status, created_at);
CREATE INDEX IF NOT EXISTS idx_posts_created   ON posts(created_at);
CREATE INDEX IF NOT EXISTS idx_comments_post   ON comments(post_id, created_at);
-- 중복 방지: 같은 사용자는 처리 완료되지 않은 SOS를 하나만 가질 수 있음
CREATE UNIQUE INDEX IF NOT EXISTS uq_sos_live ON sos_requests(user_id) WHERE status != 'resolved';
CREATE INDEX IF NOT EXISTS idx_sos_status ON sos_requests(status, created_at);
CREATE INDEX IF NOT EXISTS idx_bucket_items_status ON bucket_items(status, start_at);
CREATE INDEX IF NOT EXISTS idx_bucket_items_user ON bucket_items(user_id);
CREATE INDEX IF NOT EXISTS idx_bucket_members_user ON bucket_members(user_id, status);
"""

TABLES = ('users', 'profiles', 'sessions', 'signups', 'requests', 'declines',
          'locations', 'notices', 'reports', 'posts', 'likes', 'comments',
          'emergency_contacts', 'sos_requests', 'bucket_items', 'bucket_members')

_local = threading.local()
_all_conns: list[sqlite3.Connection] = []
_conns_lock = threading.Lock()


def get_db() -> sqlite3.Connection:
    """스레드마다 연결 하나. ThreadingHTTPServer는 요청마다 스레드를 쓴다."""
    conn = getattr(_local, 'conn', None)
    if conn is None or getattr(_local, 'path', None) != str(DB_PATH):
        conn = sqlite3.connect(DB_PATH, timeout=10, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA foreign_keys = ON')
        conn.execute('PRAGMA journal_mode = WAL')
        _local.conn, _local.path = conn, str(DB_PATH)
        with _conns_lock:
            _all_conns.append(conn)
    return conn


def close_all_connections() -> None:
    """서버 종료 시 열린 DB 연결을 모두 닫는다 (Windows에서 DB 파일 잠금 해제)."""
    with _conns_lock:
        for c in _all_conns:
            try:
                c.close()
            except sqlite3.Error:
                pass
        _all_conns.clear()


def init_db(path: Path | None = None) -> None:
    global DB_PATH
    if path is not None:
        DB_PATH = Path(path)
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    try:
        conn.executescript(SCHEMA)
        # 3단계: 1·2단계 DB의 users 표에 관리자 열 추가 (기존 데이터는 그대로)
        if 'is_admin' not in [r[1] for r in conn.execute('PRAGMA table_info(users)')]:
            conn.execute('ALTER TABLE users ADD COLUMN is_admin INTEGER NOT NULL DEFAULT 0')
        # 보호자 전화번호 열 추가 (기존 계정은 비어 있는 채로 그대로)
        for table in ('users', 'signups'):
            if 'guardian_phone' not in [r[1] for r in conn.execute(f'PRAGMA table_info({table})')]:
                conn.execute(f'ALTER TABLE {table} ADD COLUMN guardian_phone TEXT')
        migrate_requests(conn)
        conn.execute("UPDATE posts SET category = '자유게시판' WHERE category = '버킷리스트'")      # 게시판 '버킷리스트' → '자유게시판' 이름 변경 (동행 버킷리스트와 겹침 방지)
        conn.executescript(INDEXES)
        conn.commit()
    finally:
        conn.close()


# 1단계 requests 표의 상태값 → 2단계 상태값
_OLD_STATUS = {'pending': 'open', 'matched': 'confirmed', 'in_progress': 'active',
               'completed': 'done', 'cancelled': 'cancelled'}


def migrate_requests(conn: sqlite3.Connection) -> bool:
    """1단계 DB의 requests 표를 2단계 구조로 옮긴다. 데이터와 기존 열은 그대로 보존.

    SQLite는 CHECK 제약을 ALTER로 바꿀 수 없어서, 공식 문서의 절차(새 표 생성 → 복사 → 교체)를 따른다.
    이미 2단계 구조면 아무것도 하지 않는다.
    """
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='requests'").fetchone()[0]
    if "'helper_accepted'" in sql:
        return False
    old_cols = [r[1] for r in conn.execute('PRAGMA table_info(requests)')]
    conn.commit()
    conn.execute('PRAGMA foreign_keys = OFF')
    try:
        conn.execute('BEGIN')
        new_sql = re.search(r'CREATE TABLE IF NOT EXISTS requests \((.*?)\n\);', SCHEMA, re.S).group(1)
        conn.execute(f'CREATE TABLE requests_new ({new_sql}\n)')
        cols = ', '.join(old_cols)
        status_case = 'CASE status ' + ' '.join(f"WHEN '{o}' THEN '{n}'" for o, n in _OLD_STATUS.items()) + " ELSE 'closed' END"
        select_cols = ', '.join(status_case if c == 'status' else c for c in old_cols)
        conn.execute(f'INSERT INTO requests_new ({cols}) SELECT {select_cols} FROM requests')
        conn.execute("UPDATE requests_new SET completed = 1 WHERE status = 'done'")
        conn.execute('DROP TABLE requests')
        conn.execute('ALTER TABLE requests_new RENAME TO requests')
        bad = conn.execute('PRAGMA foreign_key_check').fetchall()
        if bad:
            raise sqlite3.IntegrityError(f'외래키 검사 실패: {bad[:3]}')
        conn.execute('COMMIT')
    except Exception:
        conn.execute('ROLLBACK')
        raise
    finally:
        conn.execute('PRAGMA foreign_keys = ON')
    return True


def now() -> int:
    return int(time.time())


# ---------------------------------------------------------------- 보안 도구
def hash_password(password: str) -> str:
    """scrypt + 사용자별 무작위 salt. 저장 형식: scrypt$n$r$p$salt_hex$hash_hex"""
    salt = secrets.token_bytes(16)
    n, r, p = 2 ** 14, 8, 1
    dk = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=32)
    return f'scrypt${n}${r}${p}${salt.hex()}${dk.hex()}'


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt, expected = stored.split('$')
        if algo != 'scrypt':
            return False
        dk = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt),
                            n=int(n), r=int(r), p=int(p), dklen=len(expected) // 2)
        return hmac.compare_digest(dk.hex(), expected)
    except (ValueError, TypeError):
        return False


# 존재하지 않는 아이디로 로그인할 때도 비슷한 시간이 걸리게 하는 더미 해시
_DUMMY_HASH = hash_password(secrets.token_hex(8))


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class RateLimiter:
    """메모리에 최근 시도 시각을 기억하는 간단한 제한기 (서버를 다시 켜면 초기화)"""

    def __init__(self):
        self._hits: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str, window: int) -> list[float]:
        cutoff = time.time() - window
        hits = [t for t in self._hits.get(key, []) if t > cutoff]
        if hits:
            self._hits[key] = hits
        else:
            self._hits.pop(key, None)
        return hits

    def blocked(self, key: str, limit: int, window: int = RATE_WINDOW) -> int:
        """막혀 있으면 풀릴 때까지 남은 초, 아니면 0"""
        with self._lock:
            hits = self._recent(key, window)
            if len(hits) < limit:
                return 0
            return max(1, int(hits[0] + window - time.time()))

    def hit(self, key: str) -> None:
        with self._lock:
            self._hits.setdefault(key, []).append(time.time())
            if len(self._hits) > 50000:   # 메모리 보호
                self._hits.clear()

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()


LIMITER = RateLimiter()


def too_many(seconds: int) -> 'ApiError':
    minutes = max(1, (seconds + 59) // 60)
    return ApiError(429, f'시도가 너무 많아요. {minutes}분 뒤에 다시 시도해 주세요.')


# ---------------------------------------------------------------- 입력 검증
class ApiError(Exception):
    def __init__(self, status: int, message: str, field: str | None = None):
        super().__init__(message)
        self.status, self.message, self.field = status, message, field


def clean_text(value, field: str, label: str, max_len: int, required: bool = False) -> str | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise ApiError(400, f'{label}을(를) 입력해 주세요.', field)
        return None
    if not isinstance(value, str):
        raise ApiError(400, f'{label} 형식이 올바르지 않아요.', field)
    value = ' '.join(value.split())
    if len(value) > max_len:
        raise ApiError(400, f'{label}은(는) {max_len}자 이하로 입력해 주세요.', field)
    return value


def validate_phone(value) -> str:
    """보호자 전화번호: 숫자만 9~11자리(0으로 시작)를 받아 010-1234-5678 꼴로 저장. 휴대폰·일반전화 모두 가능."""
    if not isinstance(value, str) or not value.strip():
        raise ApiError(400, '보호자 전화번호를 입력해 주세요.', 'guardian_phone')
    if not re.fullmatch(r'[0-9\s\-().+]{9,20}', value.strip()):
        raise ApiError(400, '전화번호는 숫자와 하이픈(-)으로 입력해 주세요.', 'guardian_phone')
    digits = re.sub(r'\D', '', value)
    if digits.startswith('82'):                         # +82 10-1234-5678 꼴
        digits = '0' + digits[2:]
    if not re.fullmatch(r'0\d{8,10}', digits):
        raise ApiError(400, '전화번호를 다시 확인해 주세요. 예: 010-1234-5678', 'guardian_phone')
    head, rest = (digits[:2], digits[2:]) if digits.startswith('02') else (digits[:3], digits[3:])   # 서울(02)만 두 자리 지역번호
    if len(rest) < 7:
        raise ApiError(400, '전화번호를 다시 확인해 주세요. 예: 010-1234-5678', 'guardian_phone')
    return f'{head}-{rest[:-4]}-{rest[-4:]}'


def validate_email(email) -> str:
    email = clean_text(email, 'email', '학교 메일', 100, required=True).lower()
    local, _, domain = email.rpartition('@')
    if not local or domain != EMAIL_DOMAIN or not re.fullmatch(r'[a-z0-9._%+-]+', local):
        raise ApiError(400, f'학교 메일(@{EMAIL_DOMAIN})만 가입할 수 있어요.', 'email')
    return email


def validate_password(password, confirm) -> str:
    if not isinstance(password, str) or len(password) < 8:
        raise ApiError(400, '비밀번호는 8자 이상이어야 해요.', 'password')
    if len(password) > 128:
        raise ApiError(400, '비밀번호는 128자 이하로 입력해 주세요.', 'password')
    if not (re.search(r'[A-Za-z]', password) and re.search(r'\d', password)):
        raise ApiError(400, '비밀번호에 영문과 숫자를 모두 넣어 주세요.', 'password')
    if password != confirm:
        raise ApiError(400, '비밀번호 확인이 일치하지 않아요.', 'password_confirm')
    return password


def validate_username(username) -> str:
    if not isinstance(username, str) or not USERNAME_RE.fullmatch(username.strip()):
        raise ApiError(400, '아이디는 영문, 숫자, 밑줄(_)로 4~20자여야 해요.', 'username')
    return username.strip()


def username_taken(username: str) -> bool:
    return get_db().execute('SELECT 1 FROM users WHERE username = ?', (username,)).fetchone() is not None


# ---------------------------------------------------------------- 사용자/프로필 직렬화
def profile_row(user_id: int) -> sqlite3.Row | None:
    return get_db().execute(
        """SELECT u.id, u.username, u.email, u.name, u.role, u.is_admin, u.guardian_phone,
                  p.nickname, p.department, p.student_id, p.birth_year, p.mbti, p.avatar
           FROM users u LEFT JOIN profiles p ON p.user_id = u.id WHERE u.id = ?""",
        (user_id,)).fetchone()


PROFILE_REQUIRED = ('nickname', 'department', 'student_id', 'birth_year', 'mbti', 'avatar')


def profile_complete(row) -> bool:
    return all(row[k] not in (None, '') for k in PROFILE_REQUIRED)


def contact_json(user_id: int):
    """본인 비상연락처 (본인에게만). 없으면 None"""
    c = get_db().execute('SELECT name, phone, relation, consent FROM emergency_contacts WHERE user_id = ?',
                         (user_id,)).fetchone()
    return {'name': c['name'], 'phone': c['phone'], 'relation': c['relation'], 'consent': bool(c['consent'])} if c else None


def companion_totals(user_id: int) -> dict:
    """누적 동행시간·횟수. requests 기록(정상 종료 done + completed=1)에서 서버가 계산한다. 요구자·동행자 양쪽 합산."""
    r = get_db().execute('''SELECT COUNT(*) AS n, COALESCE(SUM(duration_sec), 0) AS total FROM requests
                            WHERE status = 'done' AND completed = 1 AND (requester_id = ? OR companion_id = ?)''',
                         (user_id, user_id)).fetchone()
    return {'total_companion_sec': int(r['total']), 'companion_count': int(r['n'])}


def me_json(row: sqlite3.Row) -> dict:
    """본인에게만 주는 정보 (실명, 메일, 학번 포함)"""
    return {
        **companion_totals(row['id']),
        'emergency_contact': contact_json(row['id']) if row['role'] == 'requester' else None,
        'id': row['id'], 'username': row['username'], 'email': row['email'],
        'name': row['name'], 'role': row['role'], 'profile_complete': profile_complete(row),
        'is_admin': bool(row['is_admin']), 'guardian_phone': row['guardian_phone'],
        'profile': {
            'nickname': row['nickname'], 'department': row['department'],
            'student_id': row['student_id'], 'birth_year': row['birth_year'],
            'mbti': row['mbti'], 'avatar': row['avatar'],
        },
    }


def public_json(row: sqlite3.Row) -> dict:
    """다른 사용자에게 보이는 정보. 실명·학번·메일·아이디는 절대 넣지 않는다."""
    return {
        'id': row['id'], 'role': row['role'],
        'nickname': row['nickname'], 'department': row['department'],
        'birth_year': row['birth_year'], 'mbti': row['mbti'], 'avatar': row['avatar'],
    }


# ---------------------------------------------------------------- API 처리
def limit_signup(handler):
    key = f'signup:{handler.client_ip()}'
    wait = LIMITER.blocked(key, SIGNUP_PER_IP)
    if wait:
        raise too_many(wait)
    LIMITER.hit(key)


def api_signup_start(body, user, handler):
    limit_signup(handler)
    name = clean_text(body.get('name'), 'name', '이름', 30, required=True)
    email = validate_email(body.get('email'))
    guardian = validate_phone(body.get('guardian_phone'))
    if body.get('guardian_consent') is not True:                 # 수집 목적에 동의해야 가입 가능
        raise ApiError(400, '보호자 전화번호 수집·이용에 동의해 주세요.', 'guardian_consent')
    db = get_db()
    if db.execute('SELECT 1 FROM users WHERE email = ?', (email,)).fetchone():
        raise ApiError(409, '이미 가입된 메일이에요. 로그인해 주세요.', 'email')
    token = secrets.token_urlsafe(24)
    t = now()
    with db:
        db.execute('DELETE FROM signups WHERE expires_at < ? OR email = ?', (t, email))
        db.execute('INSERT INTO signups (token_hash, name, email, created_at, expires_at, guardian_phone) VALUES (?, ?, ?, ?, ?, ?)',
                   (token_hash(token), name, email, t, t + SIGNUP_TTL, guardian))
    return 200, {'signup_token': token, 'name': name, 'email': email}


def api_check_username(body, user, handler):
    limit_signup(handler)
    username = validate_username(body.get('username'))
    return 200, {'username': username, 'available': not username_taken(username)}


def api_signup_complete(body, user):
    token = body.get('signup_token')
    if not isinstance(token, str):
        raise ApiError(400, '가입 정보가 없어요. 처음부터 다시 진행해 주세요.')
    db = get_db()
    row = db.execute('SELECT * FROM signups WHERE token_hash = ? AND expires_at >= ?',
                     (token_hash(token), now())).fetchone()
    if row is None:
        raise ApiError(400, '가입 시간이 지났어요. 처음부터 다시 진행해 주세요.')
    username = validate_username(body.get('username'))
    password = validate_password(body.get('password'), body.get('password_confirm'))
    if username_taken(username):
        raise ApiError(409, '이미 사용 중인 아이디예요.', 'username')
    t = now()
    try:
        with db:
            cur = db.execute(
                'INSERT INTO users (username, email, name, password_hash, created_at, guardian_phone) VALUES (?, ?, ?, ?, ?, ?)',
                (username, row['email'], row['name'], hash_password(password), t, row['guardian_phone']))
            db.execute('INSERT INTO profiles (user_id, updated_at) VALUES (?, ?)', (cur.lastrowid, t))
            db.execute('DELETE FROM signups WHERE token_hash = ?', (row['token_hash'],))
    except sqlite3.IntegrityError:
        raise ApiError(409, '이미 사용 중인 아이디 또는 메일이에요.', 'username')
    return 201, {'ok': True}


def api_login(body, user, handler):
    username = body.get('username')
    password = body.get('password')
    if not isinstance(username, str) or not isinstance(password, str) or not username or not password:
        raise ApiError(400, '아이디와 비밀번호를 입력해 주세요.')
    user_key = f'login-user:{username.strip().lower()}'
    ip_key = f'login-ip:{handler.client_ip()}'
    wait = LIMITER.blocked(user_key, LOGIN_FAIL_PER_USER) or LIMITER.blocked(ip_key, LOGIN_FAIL_PER_IP)
    if wait:
        raise too_many(wait)
    db = get_db()
    row = db.execute('SELECT id, password_hash FROM users WHERE username = ?', (username.strip(),)).fetchone()
    ok = verify_password(password, row['password_hash'] if row else _DUMMY_HASH) and row is not None
    if not ok:
        LIMITER.hit(user_key)
        LIMITER.hit(ip_key)
        raise ApiError(401, '아이디 또는 비밀번호가 맞지 않아요.')
    LIMITER.reset(user_key)
    token = secrets.token_urlsafe(32)
    t = now()
    with db:
        db.execute('DELETE FROM sessions WHERE expires_at < ?', (t,))
        db.execute('INSERT INTO sessions VALUES (?, ?, ?, ?)',
                   (token_hash(token), row['id'], t, t + SESSION_DAYS * 86400))
    handler.set_session_cookie(token, SESSION_DAYS * 86400)
    return 200, {'user': me_json(profile_row(row['id']))}


def api_logout(body, user, handler):
    token = handler.session_token()
    if token:
        with get_db() as db:
            db.execute('DELETE FROM sessions WHERE token_hash = ?', (token_hash(token),))
    handler.set_session_cookie('', 0)
    return 200, {'ok': True}


def api_me(body, user):
    return 200, {'user': me_json(profile_row(user['id']))}


def api_session(body, user):
    """첫 화면에서 로그인 상태 확인용. 로그인 안 했으면 401 대신 user=null"""
    return 200, {'user': me_json(profile_row(user['id'])) if user else None}


def api_set_role(body, user):
    role = body.get('role')
    if role not in ROLES:
        raise ApiError(400, '역할을 선택해 주세요.', 'role')
    db = get_db()
    with db:
        cur = db.execute('UPDATE users SET role = ?, role_set_at = ? WHERE id = ? AND role IS NULL',
                         (role, now(), user['id']))
    if cur.rowcount == 0:
        raise ApiError(409, '역할은 처음 한 번만 정할 수 있어요.', 'role')
    return 200, {'user': me_json(profile_row(user['id']))}


def api_update_profile(body, user):
    nickname = clean_text(body.get('nickname'), 'nickname', '닉네임', 20)
    department = clean_text(body.get('department'), 'department', '학과', 40)
    student_id = clean_text(body.get('student_id'), 'student_id', '학번', 12)
    if student_id and not re.fullmatch(r'\d{6,12}', student_id):
        raise ApiError(400, '학번은 숫자만 6~12자리로 입력해 주세요.', 'student_id')
    birth_year = body.get('birth_year')
    if birth_year in ('', None):
        birth_year = None
    else:
        try:
            birth_year = int(birth_year)
        except (TypeError, ValueError):
            raise ApiError(400, '출생연도를 다시 선택해 주세요.', 'birth_year')
        if not BIRTH_YEAR_MIN <= birth_year <= BIRTH_YEAR_MAX:
            raise ApiError(400, f'출생연도는 {BIRTH_YEAR_MIN}~{BIRTH_YEAR_MAX}년 중에서 골라 주세요.', 'birth_year')
    mbti = clean_text(body.get('mbti'), 'mbti', 'MBTI', 4)
    if mbti:
        mbti = mbti.upper()
        if not MBTI_RE.fullmatch(mbti):
            raise ApiError(400, 'MBTI는 ENFP처럼 4글자로 입력해 주세요.', 'mbti')
    avatar = body.get('avatar')
    if avatar in ('', None):
        avatar = None
    else:
        if isinstance(avatar, bool) or not isinstance(avatar, (int, str)) or not str(avatar).isdigit() \
                or not 1 <= int(avatar) <= AVATAR_COUNT:
            raise ApiError(400, '프로필 사진을 다시 골라 주세요.', 'avatar')
        avatar = int(avatar)
    db = get_db()
    with db:
        db.execute(
            """INSERT INTO profiles (user_id, nickname, department, student_id, birth_year, mbti, avatar, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(user_id) DO UPDATE SET nickname = excluded.nickname,
                 department = excluded.department, student_id = excluded.student_id,
                 birth_year = excluded.birth_year, mbti = excluded.mbti,
                 avatar = excluded.avatar, updated_at = excluded.updated_at""",
            (user['id'], nickname, department, student_id, birth_year, mbti, avatar, now()))
    return 200, {'user': me_json(profile_row(user['id']))}


def api_public_profile(body, user, user_id: int):
    row = profile_row(user_id)
    if row is None:
        raise ApiError(404, '사용자를 찾을 수 없어요.')
    return 200, {'user': {**public_json(row), **companion_totals(user_id)}}      # 누적 동행시간은 공개, 개인정보는 없음


def api_config(body, user):
    return 200, {
        'email_domain': EMAIL_DOMAIN,
        'avatar_count': AVATAR_COUNT,
        'birth_year_min': BIRTH_YEAR_MIN,
        'birth_year_max': BIRTH_YEAR_MAX,
        'tile_url': TILE_URL,
        'tile_attribution': TILE_ATTRIBUTION,
    }


# ================================================================ 2단계: 동행 매칭
REQUEST_TTL = int(os.environ.get('MODURO_REQUEST_TTL', str(30 * 60)))   # 30분 안에 아무도 수락 안 하면 만료
LIVE = ('open', 'helper_accepted', 'confirmed', 'active')
FACILITIES_PATH = BASE_DIR / 'data' / 'facilities.json'

NOTICE_TEXT = {
    'helper_accepted': '동행자가 요청을 수락했어요. 확인해 주세요.',
    'confirmed': '동행 요구자가 수락했어요. 만나면 \'동행 시작\'을 눌러 주세요.',
    'requester_declined': '동행 요구자가 거절했습니다.',
    'requester_cancelled': '동행 요구자가 요청을 취소했어요.',
    'companion_cancelled': '동행자가 매칭을 취소했어요.',
    'started': '동행이 시작됐어요.',
    'ended': '동행이 끝났어요. 수고하셨어요!',
    'expired': '30분 동안 수락되지 않아 닫혔어요.',
    'report_answered': '내가 쓴 시설 제보에 관리자가 답변을 남겼어요.',
}


def haversine_m(lat1, lng1, lat2, lng2) -> float:
    """두 좌표 사이 직선거리(m). 지구 반지름 6,371,008.8m"""
    import math
    r = 6371008.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def rounded_distance(meters: float) -> int:
    """정확한 위치를 역추적하기 어렵게 10m 단위로 반올림 (최소 10m)"""
    return max(10, int(round(meters / 10.0)) * 10)


def parse_coords(lat, lng, required=False):
    """(lat, lng) 검증. 둘 다 없으면 None"""
    if lat in (None, '') and lng in (None, ''):
        if required:
            raise ApiError(400, '위치 정보가 없어요.', 'lat')
        return None
    try:
        lat, lng = float(lat), float(lng)
    except (TypeError, ValueError):
        raise ApiError(400, '위치 형식이 올바르지 않아요.', 'lat')
    if not (-90 <= lat <= 90 and -180 <= lng <= 180) or lat != lat or lng != lng:
        raise ApiError(400, '위치 값이 범위를 벗어났어요.', 'lat')
    return lat, lng


def add_notice(db, user_id: int, kind: str, request_id: int | None):
    db.execute('INSERT INTO notices (user_id, type, message, request_id, created_at) VALUES (?, ?, ?, ?, ?)',
               (user_id, kind, NOTICE_TEXT[kind], request_id, now()))


def clear_locations(db, request_id: int):
    """매칭이 끝나면 저장된 위치를 모두 지운다 (요청할 때 저장한 요구자 위치 포함)"""
    db.execute('DELETE FROM locations WHERE request_id = ?', (request_id,))
    db.execute('UPDATE requests SET origin_lat = NULL, origin_lng = NULL WHERE id = ?', (request_id,))


def expire_requests(db):
    """30분이 지난 open 요청을 cancelled로 바꾸고 요구자에게 알림"""
    t = now()
    rows = db.execute("SELECT id, requester_id FROM requests WHERE status = 'open' AND expires_at < ?", (t,)).fetchall()
    if not rows:
        return
    with db:
        for r in rows:
            cur = db.execute("""UPDATE requests SET status = 'cancelled', close_reason = 'expired', closed_at = ?
                                WHERE id = ? AND status = 'open'""", (t, r['id']))
            if cur.rowcount:
                clear_locations(db, r['id'])
                add_notice(db, r['requester_id'], 'expired', r['id'])


def require_ready(user_id: int, role: str):
    row = profile_row(user_id)
    if row['role'] != role:
        raise ApiError(403, '동행 요구자만 요청할 수 있어요.' if role == 'requester' else '동행자만 응답할 수 있어요.')
    if not profile_complete(row):
        raise ApiError(400, '프로필부터 등록해 주세요.', 'profile')
    return row


def live_request_for(db, user_id: int):
    """내가 요구자 또는 동행자로 참여 중인(끝나지 않은) 요청"""
    return db.execute(
        f"""SELECT * FROM requests WHERE status IN ({','.join('?' * len(LIVE))})
            AND (requester_id = ? OR (companion_id = ? AND status != 'open'))
            ORDER BY id DESC LIMIT 1""", (*LIVE, user_id, user_id)).fetchone()


def get_request(db, request_id) -> sqlite3.Row:
    try:
        request_id = int(request_id)
    except (TypeError, ValueError):
        raise ApiError(400, '요청 번호가 올바르지 않아요.', 'request_id')
    row = db.execute('SELECT * FROM requests WHERE id = ?', (request_id,)).fetchone()
    if row is None:
        raise ApiError(404, '요청을 찾을 수 없어요.')
    return row


def latest_location(db, request_id: int, user_id: int):
    return db.execute('''SELECT lat, lng, accuracy, recorded_at FROM locations
                         WHERE request_id = ? AND user_id = ? ORDER BY id DESC LIMIT 1''',
                      (request_id, user_id)).fetchone()


def request_view(db, r: sqlite3.Row, me_id: int, my_pos=None) -> dict:
    """내 입장에서 본 요청. 상대 좌표는 confirmed/active일 때만 넣는다."""
    is_requester = r['requester_id'] == me_id
    partner_id = r['companion_id'] if is_requester else r['requester_id']
    view = {
        'id': r['id'], 'status': r['status'], 'my_role': 'requester' if is_requester else 'companion',
        'note': r['note'], 'created_at': r['created_at'], 'expires_at': r['expires_at'],
        'matched_at': r['matched_at'], 'confirmed_at': r['confirmed_at'], 'started_at': r['started_at'],
        'ended_at': r['ended_at'], 'duration_sec': r['duration_sec'], 'close_reason': r['close_reason'],
        'partner': None, 'partner_location': None, 'distance_m': None,
    }
    if partner_id:
        prow = profile_row(partner_id)
        if prow is not None:
            view['partner'] = public_json(prow)
    if r['status'] in ('confirmed', 'active') and partner_id:
        loc = latest_location(db, r['id'], partner_id)
        if loc:
            view['partner_location'] = {'lat': loc['lat'], 'lng': loc['lng'],
                                        'accuracy': loc['accuracy'], 'updated_at': loc['recorded_at']}
    # 거리: 동행자가 보는 요구자와의 거리 (요청 때 저장한 요구자 위치 ↔ 동행자가 보낸 현재 위치)
    if not is_requester and my_pos and r['origin_lat'] is not None:
        view['distance_m'] = rounded_distance(haversine_m(r['origin_lat'], r['origin_lng'], *my_pos))
    return view


def api_companion_request(body, user):
    require_ready(user['id'], 'requester')
    note = clean_text(body.get('note'), 'note', '도움 내용', 300, required=True)
    if len(note) < 5:
        raise ApiError(400, '필요한 도움을 조금 더 자세히 적어 주세요. (5자 이상)', 'note')
    pos = parse_coords(body.get('lat'), body.get('lng'))
    db = get_db()
    expire_requests(db)
    if live_request_for(db, user['id']):
        raise ApiError(409, '이미 진행 중인 동행 요청이 있어요. 끝나거나 취소한 뒤에 새로 요청해 주세요.')
    t = now()
    try:
        with db:
            cur = db.execute(
                '''INSERT INTO requests (requester_id, note, origin_lat, origin_lng, status, created_at, expires_at)
                   VALUES (?, ?, ?, ?, 'open', ?, ?)''',
                (user['id'], note, pos[0] if pos else None, pos[1] if pos else None, t, t + REQUEST_TTL))
    except sqlite3.IntegrityError:   # 동시에 두 번 눌러도 DB 고유 인덱스가 하나만 받아 줌
        raise ApiError(409, '이미 진행 중인 동행 요청이 있어요. 끝나거나 취소한 뒤에 새로 요청해 주세요.')
    r = db.execute('SELECT * FROM requests WHERE id = ?', (cur.lastrowid,)).fetchone()
    return 201, {'request': request_view(db, r, user['id'])}


def api_companion_respond(body, user):
    require_ready(user['id'], 'companion')
    db = get_db()
    expire_requests(db)
    r = get_request(db, body.get('request_id'))
    accept = body.get('accept')
    if not isinstance(accept, bool):
        raise ApiError(400, '수락 또는 거절을 골라 주세요.', 'accept')
    if r['requester_id'] == user['id']:
        raise ApiError(400, '내 요청에는 응답할 수 없어요.')
    t = now()
    if not accept:
        with db:
            db.execute('INSERT OR IGNORE INTO declines (request_id, user_id, created_at) VALUES (?, ?, ?)',
                       (r['id'], user['id'], t))
        return 200, {'ok': True, 'declined': True}
    if r['status'] != 'open':
        raise ApiError(409, '이미 다른 동행자가 수락했거나 닫힌 요청이에요.' if r['status'] != 'cancelled'
                       else '취소되었거나 시간이 지나 닫힌 요청이에요.')
    if live_request_for(db, user['id']):
        raise ApiError(409, '이미 진행 중인 동행이 있어요.')
    try:
        with db:
            # 조건부 UPDATE: 여러 명이 동시에 눌러도 status='open'인 순간에 먼저 들어온 한 명만 성공
            cur = db.execute(
                '''UPDATE requests SET status = 'helper_accepted', companion_id = ?, matched_at = ?
                   WHERE id = ? AND status = 'open' AND expires_at >= ?
                     AND NOT EXISTS (SELECT 1 FROM declines WHERE request_id = ? AND user_id = ?)''',
                (user['id'], t, r['id'], t, r['id'], user['id']))
            if cur.rowcount == 0:
                raise ApiError(409, '이미 다른 동행자가 수락했거나 닫힌 요청이에요.')
            add_notice(db, r['requester_id'], 'helper_accepted', r['id'])
    except sqlite3.IntegrityError:
        raise ApiError(409, '이미 진행 중인 동행이 있어요.')
    r = get_request(db, r['id'])
    return 200, {'request': request_view(db, r, user['id'])}


def api_companion_confirm(body, user):
    db = get_db()
    r = get_request(db, body.get('request_id'))
    accept = body.get('accept')
    if not isinstance(accept, bool):
        raise ApiError(400, '수락 또는 거절을 골라 주세요.', 'accept')
    if r['requester_id'] != user['id']:
        raise ApiError(403, '내 요청만 확인할 수 있어요.')
    t = now()
    with db:
        if accept:
            cur = db.execute('''UPDATE requests SET status = 'confirmed', confirmed_at = ?
                                WHERE id = ? AND status = 'helper_accepted' ''', (t, r['id']))
            kind = 'confirmed'
        else:
            cur = db.execute('''UPDATE requests SET status = 'closed', close_reason = 'requester_declined', closed_at = ?
                                WHERE id = ? AND status = 'helper_accepted' ''', (t, r['id']))
            kind = 'requester_declined'
        if cur.rowcount == 0:
            raise ApiError(409, '지금은 확인할 수 있는 상태가 아니에요.')
        if not accept:
            clear_locations(db, r['id'])
        add_notice(db, r['companion_id'], kind, r['id'])
    return 200, {'request': request_view(db, get_request(db, r['id']), user['id'])}


def api_companion_start(body, user):
    db = get_db()
    r = get_request(db, body.get('request_id'))
    if r['companion_id'] != user['id']:
        raise ApiError(403, '동행자만 동행을 시작할 수 있어요.')
    with db:
        cur = db.execute('''UPDATE requests SET status = 'active', started_at = ?
                            WHERE id = ? AND status = 'confirmed' ''', (now(), r['id']))
        if cur.rowcount == 0:
            raise ApiError(409, '지금은 동행을 시작할 수 있는 상태가 아니에요.')
        add_notice(db, r['requester_id'], 'started', r['id'])
    return 200, {'request': request_view(db, get_request(db, r['id']), user['id'])}


def api_companion_end(body, user):
    db = get_db()
    r = get_request(db, body.get('request_id'))
    if user['id'] not in (r['requester_id'], r['companion_id']):
        raise ApiError(403, '내 동행만 종료할 수 있어요.')
    t = now()
    with db:
        cur = db.execute('''UPDATE requests SET status = 'done', ended_at = ?, duration_sec = ? - started_at, completed = 1
                            WHERE id = ? AND status = 'active' ''', (t, t, r['id']))
        if cur.rowcount == 0:
            raise ApiError(409, '진행 중인 동행이 아니에요.')
        clear_locations(db, r['id'])
        other = r['companion_id'] if user['id'] == r['requester_id'] else r['requester_id']
        add_notice(db, other, 'ended', r['id'])
    return 200, {'request': request_view(db, get_request(db, r['id']), user['id'])}


def api_companion_cancel(body, user):
    db = get_db()
    r = get_request(db, body.get('request_id'))
    t = now()
    with db:
        if r['requester_id'] == user['id']:
            cur = db.execute('''UPDATE requests SET status = 'cancelled', close_reason = 'requester_cancelled', closed_at = ?
                                WHERE id = ? AND status IN ('open', 'helper_accepted', 'confirmed')''', (t, r['id']))
            notify, kind = r['companion_id'], 'requester_cancelled'
        elif r['companion_id'] == user['id']:
            cur = db.execute('''UPDATE requests SET status = 'closed', close_reason = 'companion_cancelled', closed_at = ?
                                WHERE id = ? AND status IN ('helper_accepted', 'confirmed')''', (t, r['id']))
            notify, kind = r['requester_id'], 'companion_cancelled'
        else:
            raise ApiError(403, '내 요청만 취소할 수 있어요.')
        if cur.rowcount == 0:
            raise ApiError(409, '지금은 취소할 수 없어요. 동행 중이면 \'동행 종료\'를 눌러 주세요.')
        clear_locations(db, r['id'])
        if notify:
            add_notice(db, notify, kind, r['id'])
    return 200, {'request': request_view(db, get_request(db, r['id']), user['id'])}


def api_location(body, user):
    """내 위치 올리기. 저장하는 경우는 두 가지뿐:
    - 요구자의 open/helper_accepted 요청: 요청 위치(거리 계산용) 갱신
    - confirmed/active 매칭: 상대에게 보여 줄 내 현재 위치 (최신 1개만 보관)
    그 밖의 위치(매칭 전 동행자 위치 등)는 저장하지 않는다."""
    lat, lng = parse_coords(body.get('lat'), body.get('lng'), required=True)
    acc = body.get('accuracy')
    try:
        acc = None if acc is None else max(0.0, min(float(acc), 100000.0))
    except (TypeError, ValueError):
        acc = None
    db = get_db()
    r = live_request_for(db, user['id'])
    if r is None:
        return 200, {'stored': False}
    with db:
        if r['status'] in ('confirmed', 'active'):
            db.execute('DELETE FROM locations WHERE request_id = ? AND user_id = ?', (r['id'], user['id']))
            db.execute('INSERT INTO locations (request_id, user_id, lat, lng, accuracy, recorded_at) VALUES (?, ?, ?, ?, ?, ?)',
                       (r['id'], user['id'], lat, lng, acc, now()))
        elif r['requester_id'] == user['id']:
            db.execute('UPDATE requests SET origin_lat = ?, origin_lng = ? WHERE id = ?', (lat, lng, r['id']))
        else:
            return 200, {'stored': False}
    return 200, {'stored': True}


def api_companion_mine(body, user):
    db = get_db()
    rows = db.execute('''SELECT * FROM requests WHERE (requester_id = ? OR companion_id = ?)
                         AND status IN ('done', 'cancelled', 'closed') ORDER BY id DESC LIMIT 50''',
                      (user['id'], user['id'])).fetchall()
    history = [request_view(db, r, user['id']) for r in rows]
    stat = db.execute('''SELECT COUNT(*) AS n, COALESCE(SUM(duration_sec), 0) AS total FROM requests
                         WHERE status = 'done' AND completed = 1 AND (requester_id = ? OR companion_id = ?)''',
                      (user['id'], user['id'])).fetchone()
    return 200, {'history': history, 'count': stat['n'], 'total_sec': stat['total']}


def api_poll(body, user, handler):
    """3초마다 호출. 새 요청(동행자), 내 매칭 상태, 알림, 상대 위치를 한 번에 돌려준다.
    쿼리 lat/lng: 동행자의 현재 위치 — 거리 계산에만 쓰고 저장하지 않는다."""
    qs = parse_qs(urlparse(handler.path).query)
    my_pos = None
    try:
        my_pos = parse_coords(qs.get('lat', [None])[0], qs.get('lng', [None])[0])
    except ApiError:
        my_pos = None
    db = get_db()
    expire_requests(db)
    me = profile_row(user['id'])
    live = live_request_for(db, user['id'])
    incoming = []
    if me['role'] == 'companion' and live is None and profile_complete(me):
        rows = db.execute(
            '''SELECT r.* FROM requests r WHERE r.status = 'open' AND r.expires_at >= ? AND r.requester_id != ?
               AND NOT EXISTS (SELECT 1 FROM declines d WHERE d.request_id = r.id AND d.user_id = ?)
               ORDER BY r.created_at LIMIT 20''', (now(), user['id'], user['id'])).fetchall()
        for r in rows:
            v = request_view(db, r, user['id'], my_pos)
            incoming.append({'id': v['id'], 'note': v['note'], 'created_at': v['created_at'],
                             'expires_at': v['expires_at'], 'requester': v['partner'], 'distance_m': v['distance_m']})
    notices = db.execute('''SELECT id, type, message, request_id, created_at FROM notices
                            WHERE user_id = ? AND is_read = 0 ORDER BY id LIMIT 20''', (user['id'],)).fetchall()
    if notices:
        with db:
            db.execute(f"UPDATE notices SET is_read = 1 WHERE id IN ({','.join('?' * len(notices))})",
                       [n['id'] for n in notices])
    return 200, {
        'server_time': now(),
        'role': me['role'],
        'profile_complete': profile_complete(me),
        'current': request_view(db, live, user['id'], my_pos) if live else None,
        'incoming': incoming,
        'notices': [dict(n) for n in notices],
        'sos': sos_own_json(db, user['id']) if me['role'] == 'requester' else None,
        'admin_sos': sos_admin_list(db) if user['is_admin'] else None,
    }


_facilities_cache = {'mtime': None, 'data': None}


def api_facilities(body, user):
    try:
        mtime = FACILITIES_PATH.stat().st_mtime
    except FileNotFoundError:
        return 200, {'layers': [], 'disclaimer': '시설 데이터(data/facilities.json)가 없어요.'}
    if _facilities_cache['mtime'] != mtime:
        _facilities_cache['data'] = json.loads(FACILITIES_PATH.read_text(encoding='utf-8'))
        _facilities_cache['mtime'] = mtime
    return 200, _facilities_cache['data']


# ================================================================ 3단계: 시설 제보 · 게시판 · 관리자
REPORT_CATEGORIES = ('계단 혹은 경사로', '승강기', '장애인 화장실', '통행 장애물', '기타')
LIST_LIMIT = 100


def clean_body(value, field: str, label: str, max_len: int) -> str:
    """여러 줄 글. 줄바꿈은 살리고, 공백을 뺀 글자가 한 글자도 없으면 거부한다."""
    if not isinstance(value, str) or not value.strip():
        raise ApiError(400, f'{label}을(를) 입력해 주세요.', field)
    value = value.replace('\r\n', '\n').replace('\r', '\n').strip()
    if len(value) > max_len:
        raise ApiError(400, f'{label}은(는) {max_len}자 이하로 입력해 주세요.', field)
    return value


def require_admin(user):
    if not user['is_admin']:
        raise ApiError(403, '관리자만 쓸 수 있어요.')


def report_json(r, with_author=False) -> dict:
    out = {'id': r['id'], 'place': r['location_text'], 'category': r['category'],
           'description': r['description'], 'status': r['status'], 'answer': r['answer'],
           'answered_at': r['answered_at'], 'created_at': r['created_at']}
    if with_author:
        out['author'] = r['nickname'] or '익명'        # 관리자에게도 실명·학번은 보내지 않는다
    return out


def api_report_create(body, user):
    place = clean_text(body.get('place'), 'place', '시설 또는 장소', 60, required=True)
    category = body.get('category')
    if category not in REPORT_CATEGORIES:
        raise ApiError(400, '불편 유형을 선택해 주세요.', 'category')
    description = clean_body(body.get('description'), 'description', '상세 내용', 2000)
    db = get_db()
    with db:
        cur = db.execute('''INSERT INTO reports (user_id, category, title, description, location_text, status, created_at)
                            VALUES (?, ?, ?, ?, ?, 'received', ?)''',
                         (user['id'], category, place, description, place, now()))
    r = db.execute('SELECT * FROM reports WHERE id = ?', (cur.lastrowid,)).fetchone()
    return 201, {'report': report_json(r)}


def api_report_list(body, user):
    rows = get_db().execute('SELECT * FROM reports WHERE user_id = ? ORDER BY created_at DESC, id DESC LIMIT ?',
                            (user['id'], LIST_LIMIT)).fetchall()
    return 200, {'reports': [report_json(r) for r in rows]}


def api_report_get(body, user, report_id: str):
    r = get_db().execute('SELECT * FROM reports WHERE id = ?', (int(report_id),)).fetchone()
    if r is None or (r['user_id'] != user['id'] and not user['is_admin']):
        raise ApiError(404, '제보를 찾을 수 없어요.')     # 남의 제보는 있는지조차 알려 주지 않음
    return 200, {'report': report_json(r)}


def api_admin_reports(body, user):
    require_admin(user)
    rows = get_db().execute('''SELECT r.*, p.nickname FROM reports r LEFT JOIN profiles p ON p.user_id = r.user_id
                               ORDER BY (r.answer IS NOT NULL), r.created_at DESC, r.id DESC LIMIT 200''').fetchall()
    return 200, {'reports': [report_json(r, with_author=True) for r in rows]}


def api_admin_answer(body, user):
    require_admin(user)
    rid = body.get('report_id')
    if not isinstance(rid, int) or isinstance(rid, bool):
        raise ApiError(400, '제보를 골라 주세요.', 'report_id')
    answer = clean_body(body.get('answer'), 'answer', '답변', 2000)
    db = get_db()
    r = db.execute('SELECT id, user_id FROM reports WHERE id = ?', (rid,)).fetchone()
    if r is None:
        raise ApiError(404, '제보를 찾을 수 없어요.')
    with db:
        db.execute("UPDATE reports SET answer = ?, answered_at = ?, status = 'resolved' WHERE id = ?",
                   (answer, now(), rid))
        add_notice(db, r['user_id'], 'report_answered', None)
    row = db.execute('''SELECT r.*, p.nickname FROM reports r LEFT JOIN profiles p ON p.user_id = r.user_id
                        WHERE r.id = ?''', (rid,)).fetchone()
    return 200, {'report': report_json(row, with_author=True)}


# ---- 게시판
BOARD_CATEGORIES = ('공지사항', '자유게시판', '이벤트')       # 게시판 1차 카테고리
ADMIN_ONLY_CATEGORIES = ('공지사항', '이벤트')               # 이 둘은 관리자만 쓸 수 있음 (자유게시판은 누구나)
DEFAULT_CATEGORY = '자유게시판'                             # 카테고리가 없던 예전 글과, 카테고리를 안 보낸 요청의 기본값

POST_SELECT = '''SELECT p.id, p.user_id, COALESCE(p.category, '자유게시판') AS category, p.title, p.body, p.created_at,
       COALESCE(NULLIF(pr.nickname, ''), '익명') AS nickname, pr.avatar AS avatar,
       (SELECT COUNT(*) FROM likes l WHERE l.post_id = p.id) AS like_count,
       (SELECT COUNT(*) FROM comments c WHERE c.post_id = p.id) AS comment_count,
       EXISTS (SELECT 1 FROM likes l WHERE l.post_id = p.id AND l.user_id = :me) AS liked
       FROM posts p LEFT JOIN profiles pr ON pr.user_id = p.user_id'''


def post_json(r, me_id: int, full: bool) -> dict:
    body = r['body'] if full else (r['body'][:80] + ('…' if len(r['body']) > 80 else ''))
    return {'id': r['id'], 'category': r['category'], 'title': r['title'], 'body': body, 'created_at': r['created_at'],
            'author': {'nickname': r['nickname'], 'avatar': r['avatar']},
            'like_count': r['like_count'], 'comment_count': r['comment_count'],
            'liked': bool(r['liked']), 'mine': r['user_id'] == me_id}


def get_post_row(db, post_id: int, me_id: int):
    r = db.execute(POST_SELECT + ' WHERE p.id = :id', {'me': me_id, 'id': post_id}).fetchone()
    if r is None:
        raise ApiError(404, '글을 찾을 수 없어요. 지워졌을 수 있어요.')
    return r


def post_detail(db, post_id: int, me_id: int) -> dict:
    out = post_json(get_post_row(db, post_id, me_id), me_id, full=True)
    rows = db.execute('''SELECT c.id, c.user_id, c.body, c.created_at,
                                COALESCE(NULLIF(pr.nickname, ''), '익명') AS nickname, pr.avatar
                         FROM comments c LEFT JOIN profiles pr ON pr.user_id = c.user_id
                         WHERE c.post_id = ? ORDER BY c.created_at, c.id''', (post_id,)).fetchall()
    out['comments'] = [{'id': c['id'], 'body': c['body'], 'created_at': c['created_at'],
                        'author': {'nickname': c['nickname'], 'avatar': c['avatar']},
                        'mine': c['user_id'] == me_id} for c in rows]
    return out


def api_post_list(body, user, handler):
    params = parse_qs(urlparse(handler.path).query)
    q = (params.get('q', [''])[0] or '').strip()[:50]
    category = (params.get('category', [''])[0] or '').strip()
    if category and category not in BOARD_CATEGORIES:
        raise ApiError(400, '알 수 없는 카테고리예요.')
    sql, args, where = POST_SELECT, {'me': user['id'], 'lim': LIST_LIMIT}, []
    if q:
        args['q'] = '%' + q.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
        where.append("(p.title LIKE :q ESCAPE '\\' OR p.body LIKE :q ESCAPE '\\')")
    if category:
        args['cat'] = category
        where.append("COALESCE(p.category, '자유게시판') = :cat")
    if where:
        sql += ' WHERE ' + ' AND '.join(where)
    # 공지사항은 '전체'에서도 맨 위에 둔다
    rows = get_db().execute(sql + " ORDER BY (COALESCE(p.category, '자유게시판') = '공지사항') DESC, p.created_at DESC, p.id DESC LIMIT :lim",
                            args).fetchall()
    return 200, {'posts': [post_json(r, user['id'], full=False) for r in rows], 'q': q, 'category': category}


def api_post_create(body, user):
    title = clean_body(body.get('title'), 'title', '제목', 100)
    if '\n' in title:
        title = ' '.join(title.split())
    text = clean_body(body.get('body'), 'body', '내용', 3000)
    category = body.get('category', DEFAULT_CATEGORY)
    if category not in BOARD_CATEGORIES:
        raise ApiError(400, '카테고리를 골라 주세요.')
    if category in ADMIN_ONLY_CATEGORIES and not user['is_admin']:      # 화면 선택지와 상관없이 서버가 직접 확인
        raise ApiError(403, f'{category}은(는) 관리자만 쓸 수 있어요.')
    db = get_db()
    with db:
        cur = db.execute('INSERT INTO posts (user_id, category, title, body, created_at) VALUES (?, ?, ?, ?, ?)',
                         (user['id'], category, title, text, now()))
    return 201, {'post': post_detail(db, cur.lastrowid, user['id'])}


def api_post_get(body, user, post_id: str):
    return 200, {'post': post_detail(get_db(), int(post_id), user['id'])}


def api_post_delete(body, user, post_id: str):
    db = get_db()
    r = db.execute('SELECT user_id FROM posts WHERE id = ?', (int(post_id),)).fetchone()
    if r is None:
        raise ApiError(404, '글을 찾을 수 없어요. 지워졌을 수 있어요.')
    if r['user_id'] != user['id']:                      # 화면 버튼과 상관없이 서버가 작성자를 직접 확인
        raise ApiError(403, '내가 쓴 글만 지울 수 있어요.')
    with db:
        db.execute('DELETE FROM posts WHERE id = ? AND user_id = ?', (int(post_id), user['id']))   # 좋아요·댓글은 CASCADE
    return 200, {'deleted': True}


def api_post_like(body, user, post_id: str):
    """좋아요 토글: 안 눌렀으면 누르고, 이미 눌렀으면 취소. (post_id, user_id)가 PK라 두 번 누를 수 없다."""
    db = get_db()
    pid = int(post_id)
    get_post_row(db, pid, user['id'])
    try:
        with db:
            db.execute('INSERT INTO likes (post_id, user_id, created_at) VALUES (?, ?, ?)', (pid, user['id'], now()))
        liked = True
    except sqlite3.IntegrityError:
        with db:
            db.execute('DELETE FROM likes WHERE post_id = ? AND user_id = ?', (pid, user['id']))
        liked = False
    n = db.execute('SELECT COUNT(*) FROM likes WHERE post_id = ?', (pid,)).fetchone()[0]
    return 200, {'liked': liked, 'like_count': n}


def api_comment_create(body, user, post_id: str):
    text = clean_body(body.get('body'), 'body', '댓글', 500)
    db = get_db()
    pid = int(post_id)
    get_post_row(db, pid, user['id'])
    with db:
        db.execute('INSERT INTO comments (post_id, user_id, body, created_at) VALUES (?, ?, ?, ?)',
                   (pid, user['id'], text, now()))
    return 201, {'post': post_detail(db, pid, user['id'])}


# ================================================================ 비상연락처 · SOS
RELATIONS = ('부모', '형제자매', '친구', '기타')
SOS_STATUSES = ('unconfirmed', 'responding', 'resolved')
SOS_NEXT = {'unconfirmed': 'responding', 'responding': 'resolved'}


def validate_mobile(value) -> str:
    """010-0000-0000 형식 휴대폰만 받는다. 숫자만 와도 하이픈을 붙여 돌려준다."""
    digits = re.sub(r'\D', '', value) if isinstance(value, str) else ''
    if not re.fullmatch(r'010\d{8}', digits):
        raise ApiError(400, '휴대폰 번호는 010-0000-0000 형식으로 입력해 주세요.', 'phone')
    return f'{digits[:3]}-{digits[3:7]}-{digits[7:]}'


def require_requester(user):
    if user['role'] != 'requester':
        raise ApiError(403, '도움 요청자만 쓸 수 있어요.')


def api_contact_get(body, user):
    require_requester(user)
    c = contact_json(user['id'])
    prefill = None
    if c is None:
        row = get_db().execute('SELECT guardian_phone FROM users WHERE id = ?', (user['id'],)).fetchone()
        prefill = row['guardian_phone'] if row else None     # 가입 때 적은 보호자 번호를 미리 채움
    return 200, {'contact': c, 'prefill_phone': prefill}


def api_contact_put(body, user):
    require_requester(user)
    name = clean_text(body.get('name'), 'name', '보호자 이름', 20, required=True)
    phone = validate_mobile(body.get('phone'))
    relation = body.get('relation')
    if relation not in RELATIONS:
        raise ApiError(400, '보호자와의 관계를 선택해 주세요.', 'relation')
    if body.get('consent') is not True:
        raise ApiError(400, '보호자에게 동의를 받았다는 확인이 필요해요.', 'consent')
    db, t = get_db(), now()
    with db:
        db.execute('''INSERT INTO emergency_contacts (user_id, name, phone, relation, consent, created_at, updated_at)
                      VALUES (?, ?, ?, ?, 1, ?, ?)
                      ON CONFLICT(user_id) DO UPDATE SET name = excluded.name, phone = excluded.phone,
                          relation = excluded.relation, consent = 1, updated_at = excluded.updated_at''',
                   (user['id'], name, phone, relation, t, t))
    return 200, {'contact': contact_json(user['id'])}


def sos_own_json(db, user_id: int):
    """본인의 가장 최근 SOS (처리 중이거나 막 끝난 것). 위치는 돌려주지 않는다."""
    r = db.execute('SELECT * FROM sos_requests WHERE user_id = ? ORDER BY id DESC LIMIT 1', (user_id,)).fetchone()
    if r is None:
        return None
    return {'id': r['id'], 'status': r['status'], 'created_at': r['created_at'], 'resolved_at': r['resolved_at'],
            'has_location': r['lat'] is not None, 'sms_status': r['sms_status'], 'call119_status': r['call119_status']}


def sos_admin_list(db) -> list:
    """관리자용 목록: 미확인 → 대응 중 → 처리 완료 순. 보호자 이름·번호는 '등록됨/없음'만."""
    rows = db.execute(
        '''SELECT s.*, u.name AS student_name,
                  EXISTS (SELECT 1 FROM emergency_contacts c WHERE c.user_id = s.user_id) AS has_contact
           FROM sos_requests s JOIN users u ON u.id = s.user_id
           ORDER BY CASE s.status WHEN 'unconfirmed' THEN 0 WHEN 'responding' THEN 1 ELSE 2 END,
                    s.created_at DESC, s.id DESC LIMIT 30''').fetchall()
    return [{'id': r['id'], 'student_name': r['student_name'], 'status': r['status'], 'created_at': r['created_at'],
             'lat': r['lat'], 'lng': r['lng'], 'resolved_at': r['resolved_at'],
             'contact_registered': bool(r['has_contact'])} for r in rows]


def api_sos_create(body, user):
    require_requester(user)
    pos = parse_coords(body.get('lat'), body.get('lng'))      # 위치가 없어도 접수한다
    db = get_db()
    live = db.execute("SELECT id FROM sos_requests WHERE user_id = ? AND status != 'resolved'", (user['id'],)).fetchone()
    if live is None:
        try:
            with db:
                db.execute('INSERT INTO sos_requests (user_id, lat, lng, created_at) VALUES (?, ?, ?, ?)',
                           (user['id'], pos[0] if pos else None, pos[1] if pos else None, now()))
        except sqlite3.IntegrityError:
            pass                                               # 동시에 눌러도 DB가 하나만 허용
    own = sos_own_json(db, user['id'])
    return (200 if live else 201), {'sos': own, 'existing': live is not None,
                                    'contact_registered': contact_json(user['id']) is not None}


def api_admin_sos(body, user):
    require_admin(user)
    return 200, {'sos': sos_admin_list(get_db())}


def api_admin_sos_status(body, user, sos_id: str):
    require_admin(user)
    status = body.get('status')
    if status not in SOS_STATUSES:
        raise ApiError(400, '상태 값이 올바르지 않아요.', 'status')
    db = get_db()
    r = db.execute('SELECT status FROM sos_requests WHERE id = ?', (int(sos_id),)).fetchone()
    if r is None:
        raise ApiError(404, '긴급 요청을 찾을 수 없어요.')
    if SOS_NEXT.get(r['status']) != status:
        raise ApiError(409, '이 상태로는 바꿀 수 없어요.')
    with db:
        db.execute('UPDATE sos_requests SET status = ?, resolved_at = ? WHERE id = ?',
                   (status, now() if status == 'resolved' else None, int(sos_id)))
    return 200, {'sos': sos_admin_list(db)}


# ---------------------------------------------------------------- 관리자: 사용자 관리 (관리자 지정·해제)
def api_admin_users(body, user, handler):
    require_admin(user)
    q = (parse_qs(urlparse(handler.path).query).get('q', [''])[0] or '').strip()[:50]
    like = '%' + q.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_') + '%'
    rows = get_db().execute(
        '''SELECT u.id, u.username, u.role, u.is_admin, p.nickname,
                  (SELECT COUNT(*) FROM requests r WHERE r.status = 'done' AND r.completed = 1
                      AND (r.requester_id = u.id OR r.companion_id = u.id)) AS n,
                  (SELECT COALESCE(SUM(r.duration_sec), 0) FROM requests r WHERE r.status = 'done' AND r.completed = 1
                      AND (r.requester_id = u.id OR r.companion_id = u.id)) AS total
           FROM users u LEFT JOIN profiles p ON p.user_id = u.id
           WHERE (? = '' OR u.username LIKE ? ESCAPE '\\' OR p.nickname LIKE ? ESCAPE '\\')
           ORDER BY u.is_admin DESC, u.id LIMIT 200''', (q, like, like)).fetchall()
    # 비밀번호 해시·메일·실명·보호자·비상연락처는 넣지 않는다
    return 200, {'users': [{'id': r['id'], 'username': r['username'], 'nickname': r['nickname'], 'role': r['role'],
                            'is_admin': bool(r['is_admin']), 'total_companion_sec': int(r['total']),
                            'companion_count': int(r['n'])} for r in rows]}


def api_admin_set_admin(body, user, target_id: str):
    require_admin(user)
    flag = body.get('admin')
    if not isinstance(flag, bool):
        raise ApiError(400, '관리자 지정 여부(true/false)를 보내 주세요.', 'admin')
    tid = int(target_id)
    db = get_db()
    row = db.execute('SELECT id, is_admin FROM users WHERE id = ?', (tid,)).fetchone()
    if row is None:
        raise ApiError(404, '사용자를 찾을 수 없어요.')
    if flag:
        with db:
            db.execute('UPDATE users SET is_admin = 1 WHERE id = ?', (tid,))
    else:
        if tid == user['id']:
            raise ApiError(400, '자기 자신의 관리자 권한은 해제할 수 없어요.', 'admin')
        with db:       # 마지막 관리자는 해제되지 않도록 한 문장 안에서 개수를 같이 확인
            cur = db.execute('UPDATE users SET is_admin = 0 WHERE id = ? AND is_admin = 1 '
                             'AND (SELECT COUNT(*) FROM users WHERE is_admin = 1) > 1', (tid,))
        if cur.rowcount == 0 and row['is_admin']:
            raise ApiError(409, '마지막 관리자는 해제할 수 없어요. 관리자는 항상 1명 이상이어야 해요.', 'admin')
    return 200, {'id': tid, 'is_admin': bool(db.execute('SELECT is_admin FROM users WHERE id = ?', (tid,)).fetchone()[0])}


# 경로에 번호가 들어가는 API. 모두 로그인 필요. (메서드, 정규식, 함수, handler 전달 여부)
DYNAMIC_ROUTES = [
    ('POST', re.compile(r'^/api/admin/users/(\d+)/admin$'), api_admin_set_admin, False),
    ('POST', re.compile(r'^/api/admin/sos/(\d+)/status$'), api_admin_sos_status, False),
    ('GET', re.compile(r'^/api/reports/(\d+)$'), api_report_get, False),
    ('GET', re.compile(r'^/api/posts/(\d+)$'), api_post_get, False),
    ('DELETE', re.compile(r'^/api/posts/(\d+)$'), api_post_delete, False),
    ('POST', re.compile(r'^/api/posts/(\d+)/like$'), api_post_like, False),
    ('POST', re.compile(r'^/api/posts/(\d+)/comments$'), api_comment_create, False),
]


# ---- 관리자 지정: python server.py make-admin 아이디
def cli_set_admin(username: str, admin: bool) -> int:
    init_db()
    db = get_db()
    row = db.execute('SELECT id, username FROM users WHERE username = ?', (username,)).fetchone()
    if row is None:
        print(f'아이디 "{username}"인 회원이 없어요. 먼저 사이트에서 가입해 주세요.')
        return 1
    with db:
        db.execute('UPDATE users SET is_admin = ? WHERE id = ?', (1 if admin else 0, row['id']))
    print(f'"{row["username"]}" 님을 {"관리자로 지정했어요" if admin else "관리자에서 뺐어요"}. (로그인 중이면 새로고침하면 반영돼요)')
    return 0


# ---- 관리자 계정 만들기: python server.py seed-admin 아이디 비밀번호  (이미 있으면 관리자로 지정하고 비밀번호를 바꿈)
def cli_seed_admin(username: str, password: str) -> int:
    init_db()
    db = get_db()
    t = now()
    with db:
        row = db.execute('SELECT id FROM users WHERE username = ?', (username,)).fetchone()
        if row is None:
            cur = db.execute(
                "INSERT INTO users (username, email, name, password_hash, role, created_at, role_set_at, is_admin) "
                "VALUES (?, ?, '관리자', ?, 'requester', ?, ?, 1)",
                (username, f'{username}@{EMAIL_DOMAIN}', hash_password(password), t, t))
            db.execute("INSERT INTO profiles (user_id, nickname, department, student_id, birth_year, mbti, avatar, updated_at) "
                       "VALUES (?, '관리자', '관리', '0000000000', 2000, 'ISTJ', 1, ?)", (cur.lastrowid, t))
            print(f'관리자 계정 "{username}"을 만들었어요.')
        else:
            db.execute('UPDATE users SET is_admin = 1, password_hash = ? WHERE id = ?', (hash_password(password), row['id']))
            db.execute('DELETE FROM sessions WHERE user_id = ?', (row['id'],))
            print(f'"{username}" 계정을 관리자로 지정하고 비밀번호를 바꿨어요.')
    return 0


# ================================================================ 동행 버킷리스트
# 활동(bucket_items) + 참여(bucket_members). 작성자도 참여자(accepted)로 들어가서 인원은 accepted 수로만 센다.
# 도감·스탬프는 별도 표 없이 '개인별 완료 확인(completed_at)' 기록에서 계산한다.
BUCKET_CATEGORIES = ('일상·식사', '문화·예술', '캠퍼스', '학업·성장', '여행·나들이', '봉사·교류', '기타')
BUCKET_STAMPS = {'일상·식사': '첫 식탁', '문화·예술': '새로운 시선', '캠퍼스': '캠퍼스의 추억', '학업·성장': '함께하는 성장',
                 '여행·나들이': '새로운 발걸음', '봉사·교류': '따뜻한 연결', '기타': '특별한 하루'}
BUCKET_TAGS = ('계단 없는 이동 경로', '엘리베이터 이용', '휠체어 접근', '천천히 이동하기', '중간 휴식', '문자 중심 의사소통', '이동 동행 지원')
BUCKET_MAX_TAGS = 8
BUCKET_CREATE_PER_WINDOW = 20      # 사용자 한 명이 10분에 만들 수 있는 활동 수 (도배 방지)

BUCKET_SELECT = '''SELECT i.*, COALESCE(NULLIF(pr.nickname, ''), '익명') AS nickname, pr.avatar AS avatar,
       (SELECT COUNT(*) FROM bucket_members m WHERE m.item_id = i.id AND m.status = 'accepted') AS accepted_n,
       (SELECT COUNT(*) FROM bucket_members m WHERE m.item_id = i.id AND m.status = 'pending') AS pending_n,
       (SELECT COUNT(*) FROM bucket_members m WHERE m.item_id = i.id AND m.completed_at IS NOT NULL) AS completed_n,
       (SELECT m.status FROM bucket_members m WHERE m.item_id = i.id AND m.user_id = :me) AS my_status,
       (SELECT m.completed_at FROM bucket_members m WHERE m.item_id = i.id AND m.user_id = :me) AS my_completed
       FROM bucket_items i LEFT JOIN profiles pr ON pr.user_id = i.user_id'''


def bucket_tx(db, fn):
    """BEGIN IMMEDIATE로 쓰기 잠금을 먼저 잡고 확인·수정을 한 덩어리로 처리한다.
    여러 사람이 동시에 수락/신청해도 정원을 확인한 뒤 바꾸는 사이에 다른 요청이 끼어들 수 없다."""
    if db.in_transaction:
        db.commit()
    db.execute('BEGIN IMMEDIATE')
    try:
        out = fn()
        db.commit()
        return out
    except BaseException:
        db.rollback()
        raise


def bucket_id(raw: str) -> int:
    n = int(raw)
    if n > 2 ** 62:
        raise ApiError(404, '활동을 찾을 수 없어요.')
    return n


def bucket_row(db, item_id: int, me: int):
    r = db.execute(BUCKET_SELECT + ' WHERE i.id = :id', {'me': me, 'id': item_id}).fetchone()
    if r is None:
        raise ApiError(404, '활동을 찾을 수 없어요. 지워졌을 수 있어요.')
    return r


def bucket_tags(raw) -> list:
    try:
        v = json.loads(raw or '[]')
    except ValueError:
        return []
    return [t for t in v if isinstance(t, str)][:BUCKET_MAX_TAGS] if isinstance(v, list) else []


def bucket_json(r, me: int, t: int) -> dict:
    mine = r['user_id'] == me
    started = r['start_at'] <= t
    live = r['status'] in ('open', 'full')
    my = 'owner' if mine else {'pending': 'pending', 'accepted': 'accepted', 'rejected': 'rejected'}.get(r['my_status'], 'none')
    return {
        'id': r['id'], 'title': r['title'], 'category': r['category'], 'description': r['description'],
        'start_at': r['start_at'], 'place': r['place'], 'capacity': r['capacity'], 'tags': bucket_tags(r['tags']),
        'status': r['status'], 'started': started, 'created_at': r['created_at'],
        'accepted_n': r['accepted_n'], 'pending_n': r['pending_n'] if mine else 0, 'completed_n': r['completed_n'],
        'author': {'nickname': r['nickname'], 'avatar': r['avatar']}, 'mine': mine, 'my_state': my,
        'my_completed': bool(r['my_completed']),
        'can_apply': (not mine) and r['status'] == 'open' and not started and my in ('none',),
        'can_reapply': False,
        'can_withdraw': (not mine) and ((my == 'pending' and live) or (my == 'accepted' and live and not started)),
        'can_cancel': mine and live,
        'can_complete': mine and live and started and r['accepted_n'] >= 2,
        'can_confirm': (not mine) and r['status'] == 'done' and my == 'accepted' and not r['my_completed'],
    }


def bucket_detail(db, item_id: int, me: int) -> dict:
    r = bucket_row(db, item_id, me)
    out = bucket_json(r, me, now())
    if r['user_id'] == me:        # 신청자·참여자 닉네임은 작성자에게만 보여 준다
        rows = db.execute('''SELECT m.user_id, m.status, m.applied_at, m.completed_at,
                                    COALESCE(NULLIF(pr.nickname, ''), '익명') AS nickname, pr.avatar
                             FROM bucket_members m LEFT JOIN profiles pr ON pr.user_id = m.user_id
                             WHERE m.item_id = ? AND m.status IN ('pending', 'accepted') AND m.user_id != ?
                             ORDER BY m.applied_at, m.user_id''', (item_id, me)).fetchall()
        out['applicants'] = [{'user_id': m['user_id'], 'nickname': m['nickname'], 'avatar': m['avatar'],
                              'applied_at': m['applied_at']} for m in rows if m['status'] == 'pending']
        out['participants'] = [{'nickname': m['nickname'], 'avatar': m['avatar'], 'completed': bool(m['completed_at'])}
                               for m in rows if m['status'] == 'accepted']
    return out


def parse_bucket_input(body) -> dict:
    t = now()
    title = ' '.join(clean_body(body.get('title'), 'title', '활동 제목', 50).split())
    category = body.get('category')
    if category not in BUCKET_CATEGORIES:
        raise ApiError(400, '카테고리를 골라 주세요.', 'category')
    desc = clean_body(body.get('description'), 'description', '활동 소개', 500)
    place = ' '.join(clean_body(body.get('place'), 'place', '만남 장소', 100).split())
    start_at, cap = body.get('start_at'), body.get('capacity')
    if isinstance(start_at, bool) or not isinstance(start_at, int):
        raise ApiError(400, '활동 날짜와 시간을 골라 주세요.', 'start_at')
    if start_at <= t:
        raise ApiError(400, '지난 날짜와 시간에는 만들 수 없어요.', 'start_at')
    if start_at > t + 2 * 366 * 86400:
        raise ApiError(400, '활동 날짜가 너무 멀어요.', 'start_at')
    if isinstance(cap, bool) or not isinstance(cap, int) or not 2 <= cap <= 10:
        raise ApiError(400, '모집 인원은 작성자를 포함해 2~10명이에요.', 'capacity')
    raw_tags = body.get('tags', [])
    if not isinstance(raw_tags, list) or len(raw_tags) > BUCKET_MAX_TAGS:
        raise ApiError(400, '함께 고려할 조건이 너무 많아요.', 'tags')
    tags = []
    for x in raw_tags:
        if not isinstance(x, str):
            raise ApiError(400, '함께 고려할 조건 형식이 올바르지 않아요.', 'tags')
        x = ' '.join(x.split())
        if not x or len(x) > 20 or any(ord(c) < 32 for c in x):
            raise ApiError(400, '함께 고려할 조건은 1~20자로 적어 주세요.', 'tags')
        if x not in tags:
            tags.append(x)
    return {'title': title, 'category': category, 'description': desc, 'place': place, 'start_at': start_at,
            'capacity': cap, 'tags': json.dumps(tags, ensure_ascii=False)}


def api_bucket_list(body, user, handler):
    params = parse_qs(urlparse(handler.path).query)
    category = (params.get('category', [''])[0] or '').strip()
    if category and category not in BUCKET_CATEGORIES:
        raise ApiError(400, '알 수 없는 카테고리예요.')
    t = now()
    sql = BUCKET_SELECT + " WHERE i.status IN ('open', 'full') AND i.start_at > :since"
    args = {'me': user['id'], 'since': t - 3 * 86400, 'lim': LIST_LIMIT}
    if category:
        sql += ' AND i.category = :cat'
        args['cat'] = category
    rows = get_db().execute(sql + " ORDER BY (i.status = 'open') DESC, i.start_at, i.id LIMIT :lim", args).fetchall()
    return 200, {'items': [bucket_json(r, user['id'], t) for r in rows]}


def api_bucket_create(body, user):
    wait = LIMITER.blocked(f'bucket:{user["id"]}', BUCKET_CREATE_PER_WINDOW)
    if wait:
        raise ApiError(429, f'너무 자주 만들고 있어요. {max(1, (wait + 59) // 60)}분 뒤에 다시 해 주세요.')
    d = parse_bucket_input(body)
    db = get_db()
    t = now()
    with db:
        cur = db.execute('''INSERT INTO bucket_items (user_id, title, category, description, start_at, place, capacity, tags, created_at)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                         (user['id'], d['title'], d['category'], d['description'], d['start_at'], d['place'], d['capacity'], d['tags'], t))
        db.execute("INSERT INTO bucket_members (item_id, user_id, status, applied_at, decided_at) VALUES (?, ?, 'accepted', ?, ?)",
                   (cur.lastrowid, user['id'], t, t))
    LIMITER.hit(f'bucket:{user["id"]}')
    return 201, {'item': bucket_detail(db, cur.lastrowid, user['id'])}


def api_bucket_get(body, user, item_id: str):
    return 200, {'item': bucket_detail(get_db(), bucket_id(item_id), user['id'])}


def bucket_item(db, iid: int):
    r = db.execute('SELECT * FROM bucket_items WHERE id = ?', (iid,)).fetchone()
    if r is None:
        raise ApiError(404, '활동을 찾을 수 없어요. 지워졌을 수 있어요.')
    return r


def bucket_not_live(r):
    if r['status'] == 'cancelled':
        raise ApiError(409, '취소된 활동이에요.')
    if r['status'] == 'done':
        raise ApiError(409, '이미 끝난 활동이에요.')


def api_bucket_apply(body, user, item_id: str):
    iid, me = bucket_id(item_id), user['id']
    db = get_db()

    def work():
        r = bucket_item(db, iid)
        if r['user_id'] == me:
            raise ApiError(400, '내가 만든 활동에는 신청할 수 없어요.')
        bucket_not_live(r)
        if r['start_at'] <= now():
            raise ApiError(409, '활동 시간이 지나서 신청할 수 없어요.')
        if r['status'] == 'full':
            raise ApiError(409, '모집이 완료됐어요.')
        m = db.execute('SELECT status FROM bucket_members WHERE item_id = ? AND user_id = ?', (iid, me)).fetchone()
        if m is None:
            db.execute("INSERT INTO bucket_members (item_id, user_id, status, applied_at) VALUES (?, ?, 'pending', ?)", (iid, me, now()))
        elif m['status'] == 'cancelled':
            db.execute("UPDATE bucket_members SET status = 'pending', applied_at = ?, decided_at = NULL WHERE item_id = ? AND user_id = ?",
                       (now(), iid, me))
        else:
            raise ApiError(409, {'pending': '이미 신청했어요. 승인을 기다려 주세요.', 'accepted': '이미 참여가 확정됐어요.',
                                 'rejected': '이전 신청이 승인되지 않았어요.'}[m['status']])
    bucket_tx(db, work)
    return 200, {'item': bucket_detail(db, iid, me)}


def api_bucket_withdraw(body, user, item_id: str):
    """신청 취소(승인 대기) 또는 참여 취소(확정). 활동 시작 전까지만 확정 참여를 취소할 수 있다."""
    iid, me = bucket_id(item_id), user['id']
    db = get_db()

    def work():
        r = bucket_item(db, iid)
        if r['user_id'] == me:
            raise ApiError(400, '내가 만든 활동은 "활동 취소"로 취소해 주세요.')
        bucket_not_live(r)
        m = db.execute('SELECT status FROM bucket_members WHERE item_id = ? AND user_id = ?', (iid, me)).fetchone()
        if m is None or m['status'] not in ('pending', 'accepted'):
            raise ApiError(409, '취소할 신청이 없어요.')
        if m['status'] == 'accepted' and r['start_at'] <= now():
            raise ApiError(409, '활동이 시작돼서 참여를 취소할 수 없어요.')
        db.execute("UPDATE bucket_members SET status = 'cancelled', decided_at = ? WHERE item_id = ? AND user_id = ?", (now(), iid, me))
        if m['status'] == 'accepted' and r['status'] == 'full':
            db.execute("UPDATE bucket_items SET status = 'open' WHERE id = ?", (iid,))      # 자리가 생기면 다시 모집 중
    bucket_tx(db, work)
    return 200, {'item': bucket_detail(db, iid, me)}


def api_bucket_decide(body, user, item_id: str, target: str, accept: bool):
    iid, uid, me = bucket_id(item_id), bucket_id(target), user['id']
    db = get_db()

    def work():
        r = bucket_item(db, iid)
        if r['user_id'] != me:                                    # 화면 버튼과 상관없이 서버가 작성자를 직접 확인
            raise ApiError(403, '내가 만든 활동의 신청만 처리할 수 있어요.')
        bucket_not_live(r)
        m = db.execute('SELECT status FROM bucket_members WHERE item_id = ? AND user_id = ?', (iid, uid)).fetchone()
        if m is None or m['status'] != 'pending':
            raise ApiError(409, '처리할 신청이 없어요. 이미 처리됐거나 취소됐을 수 있어요.')
        if not accept:
            db.execute("UPDATE bucket_members SET status = 'rejected', decided_at = ? WHERE item_id = ? AND user_id = ?", (now(), iid, uid))
            return
        if r['start_at'] <= now():
            raise ApiError(409, '활동 시간이 지나서 수락할 수 없어요.')
        n = db.execute("SELECT COUNT(*) FROM bucket_members WHERE item_id = ? AND status = 'accepted'", (iid,)).fetchone()[0]
        if r['status'] == 'full' or n >= r['capacity']:
            raise ApiError(409, '모집 인원이 가득 찼어요.')
        db.execute("UPDATE bucket_members SET status = 'accepted', decided_at = ? WHERE item_id = ? AND user_id = ?", (now(), iid, uid))
        if n + 1 >= r['capacity']:
            db.execute("UPDATE bucket_items SET status = 'full' WHERE id = ?", (iid,))
    bucket_tx(db, work)
    return 200, {'item': bucket_detail(db, iid, me)}


def api_bucket_accept(body, user, item_id: str, target: str):
    return api_bucket_decide(body, user, item_id, target, True)


def api_bucket_reject(body, user, item_id: str, target: str):
    return api_bucket_decide(body, user, item_id, target, False)


def api_bucket_cancel(body, user, item_id: str):
    iid, me = bucket_id(item_id), user['id']
    db = get_db()

    def work():
        r = bucket_item(db, iid)
        if r['user_id'] != me:
            raise ApiError(403, '내가 만든 활동만 취소할 수 있어요.')
        bucket_not_live(r)
        db.execute("UPDATE bucket_items SET status = 'cancelled', closed_at = ? WHERE id = ?", (now(), iid))
    bucket_tx(db, work)
    return 200, {'item': bucket_detail(db, iid, me)}


def bucket_new_stamp(db, me: int, category: str):
    """이 카테고리의 완료 기록이 처음이면 새 스탬프 정보를, 아니면 None을 돌려준다 (완료 기록을 쓰기 전에 부른다)."""
    had = db.execute('''SELECT 1 FROM bucket_members m JOIN bucket_items i ON i.id = m.item_id
                        WHERE m.user_id = ? AND m.completed_at IS NOT NULL AND i.category = ? LIMIT 1''', (me, category)).fetchone()
    return None if had else {'category': category, 'name': BUCKET_STAMPS[category]}


def api_bucket_complete(body, user, item_id: str):
    """작성자의 '활동 완료 요청': 모집을 끝내고 작성자 본인의 완료를 기록한다. 참여자는 각자 '완료 확인'을 눌러야 도감에 들어간다."""
    iid, me = bucket_id(item_id), user['id']
    db = get_db()
    box = {}

    def work():
        r = bucket_item(db, iid)
        if r['user_id'] != me:
            raise ApiError(403, '내가 만든 활동만 완료 요청할 수 있어요.')
        bucket_not_live(r)
        if r['start_at'] > now():
            raise ApiError(409, '활동 시간이 지난 뒤에 완료 요청을 할 수 있어요.')
        n = db.execute("SELECT COUNT(*) FROM bucket_members WHERE item_id = ? AND status = 'accepted'", (iid,)).fetchone()[0]
        if n < 2:
            raise ApiError(409, '참여가 확정된 친구가 한 명 이상 있어야 완료할 수 있어요.')
        box['stamp'] = bucket_new_stamp(db, me, r['category'])
        t = now()
        db.execute("UPDATE bucket_items SET status = 'done', closed_at = ? WHERE id = ?", (t, iid))
        db.execute('UPDATE bucket_members SET completed_at = ? WHERE item_id = ? AND user_id = ? AND completed_at IS NULL', (t, iid, me))
    bucket_tx(db, work)
    return 200, {'item': bucket_detail(db, iid, me), 'new_stamp': box.get('stamp')}


def api_bucket_confirm(body, user, item_id: str):
    """참여자 본인의 '활동 완료 확인'. 승인된 참여자만, 한 번만 기록된다."""
    iid, me = bucket_id(item_id), user['id']
    db = get_db()
    box = {}

    def work():
        r = bucket_item(db, iid)
        if r['status'] != 'done':
            raise ApiError(409, '작성자가 완료 요청을 한 뒤에 확인할 수 있어요.')
        m = db.execute('SELECT status, completed_at FROM bucket_members WHERE item_id = ? AND user_id = ?', (iid, me)).fetchone()
        if m is None or m['status'] != 'accepted':
            raise ApiError(403, '참여가 확정된 사람만 완료를 확인할 수 있어요.')
        if m['completed_at']:
            raise ApiError(409, '이미 완료를 확인했어요.')
        box['stamp'] = bucket_new_stamp(db, me, r['category'])
        db.execute('UPDATE bucket_members SET completed_at = ? WHERE item_id = ? AND user_id = ? AND completed_at IS NULL', (now(), iid, me))
    bucket_tx(db, work)
    return 200, {'item': bucket_detail(db, iid, me), 'new_stamp': box.get('stamp')}


def api_bucket_mine(body, user):
    db, me, t = get_db(), user['id'], now()
    made = db.execute(BUCKET_SELECT + ' WHERE i.user_id = :me', {'me': me}).fetchall()
    made.sort(key=lambda r: (r['status'] not in ('open', 'full'), r['start_at'] if r['status'] in ('open', 'full') else -r['start_at']))
    applied = db.execute(BUCKET_SELECT + ''' WHERE i.user_id != :me AND EXISTS (SELECT 1 FROM bucket_members m
                         WHERE m.item_id = i.id AND m.user_id = :me AND m.status IN ('pending', 'accepted', 'rejected'))''',
                         {'me': me}).fetchall()
    applied.sort(key=lambda r: (r['start_at'] < t, abs(r['start_at'] - t)))     # 가까운 예정 활동이 먼저
    return 200, {'created': [bucket_detail(db, r['id'], me) for r in made], 'applied': [bucket_json(r, me, t) for r in applied]}


def api_bucket_book(body, user):
    db, me = get_db(), user['id']
    done = db.execute('''SELECT i.id, i.title, i.category, i.start_at, i.place, m.completed_at,
                                (SELECT COUNT(*) FROM bucket_members x WHERE x.item_id = i.id AND x.completed_at IS NOT NULL) AS confirmed_n
                         FROM bucket_members m JOIN bucket_items i ON i.id = m.item_id
                         WHERE m.user_id = ? AND m.completed_at IS NOT NULL
                         ORDER BY m.completed_at DESC, i.id DESC''', (me,)).fetchall()
    friends = db.execute('''SELECT COUNT(DISTINCT o.user_id) FROM bucket_members m
                            JOIN bucket_members o ON o.item_id = m.item_id AND o.user_id != m.user_id AND o.completed_at IS NOT NULL
                            WHERE m.user_id = ? AND m.completed_at IS NOT NULL''', (me,)).fetchone()[0]
    stamps = []
    for c in BUCKET_CATEGORIES:
        mine = [d for d in done if d['category'] == c]
        stamps.append({'category': c, 'name': BUCKET_STAMPS[c], 'earned': bool(mine),
                       'first_at': min(d['completed_at'] for d in mine) if mine else None, 'count': len(mine)})
    return 200, {
        'stats': {'achieved': len(done), 'friends': friends, 'stamps': sum(1 for s in stamps if s['earned']), 'stamp_total': len(BUCKET_CATEGORIES)},
        'stamps': stamps,
        'records': [{'id': d['id'], 'title': d['title'], 'category': d['category'], 'start_at': d['start_at'], 'place': d['place'],
                     'completed_at': d['completed_at'], 'confirmed_n': d['confirmed_n']} for d in done],
    }


# ================================================================ 4단계: AI 안내 · 3D 자리
AI_PER_WINDOW = int(os.environ.get('MODURO_AI_PER_10MIN', '20'))       # 사용자 한 명이 10분에 물어볼 수 있는 횟수 (크레딧 보호)
SCENES3D_PATH = BASE_DIR / 'data' / 'scenes3d.json'
_chatbot = None


def chatbot():
    """chatbot_core는 처음 쓸 때 불러온다. (자료 읽기가 서버 시작을 늦추지 않게, 파일이 없어도 나머지 기능은 돌아가게)"""
    global _chatbot
    if _chatbot is None:
        if str(BASE_DIR) not in sys.path:
            sys.path.insert(0, str(BASE_DIR))
        import chatbot_core
        _chatbot = chatbot_core
    return _chatbot


def api_ai_status(body, user):
    try:
        return 200, {'available': True, **chatbot().status()}
    except Exception as e:
        sys.stderr.write(f'[ai] 상태 확인 실패({type(e).__name__})\n')
        return 200, {'available': False, 'ai': False}


def api_ai_ask(body, user):
    q = body.get('question')
    if not isinstance(q, str) or not q.strip():
        raise ApiError(400, '궁금한 내용을 입력해 주세요.', 'question')
    if len(q.strip()) > 300:
        raise ApiError(400, '질문은 300자 이하로 입력해 주세요.', 'question')
    key = f'ai:{user["id"]}'
    wait = LIMITER.blocked(key, AI_PER_WINDOW)
    if wait:
        raise ApiError(429, f'질문이 너무 많아요. {max(1, (wait + 59) // 60)}분 뒤에 다시 물어봐 주세요.')
    LIMITER.hit(key)
    try:
        res = chatbot().answer(q)
    except Exception as e:
        sys.stderr.write(f'[ai] 답변 실패({type(e).__name__})\n')
        raise ApiError(503, '지금은 안내를 불러오지 못했어요. 잠시 후 다시 시도해 주세요.')
    return 200, res


def api_scenes3d(body, user):
    """3D 장면 목록. 파일이 없거나 깨져 있어도 오류 없이 빈 목록을 돌려준다 (나중에 파일만 바꿔 끼우면 됨)."""
    def num(v):
        return isinstance(v, (int, float)) and not isinstance(v, bool)
    try:
        data = json.loads(SCENES3D_PATH.read_text(encoding='utf-8'))
        kinds = data.get('kinds') if isinstance(data.get('kinds'), dict) else {}
        scenes = []
        for s in data.get('scenes', []):
            if not (isinstance(s, dict) and s.get('id') and s.get('title') and s.get('file')):
                continue
            file = str(s['file'])
            if '/' in file or '\\' in file or not (STATIC_DIR / '3d' / file).is_file():
                continue                      # 폴더 밖을 가리키거나 파일이 아직 없는 장면은 목록에 넣지 않는다
            scenes.append({'id': str(s['id']), 'title': str(s['title']), 'kind': str(s.get('kind') or 'place'), 'file': file,
                           'lat': s['lat'] if num(s.get('lat')) else None, 'lng': s['lng'] if num(s.get('lng')) else None})
    except (OSError, ValueError, AttributeError):
        scenes, kinds = [], {}
    return 200, {'scenes': scenes, 'kinds': kinds}


# (메서드, 경로) → (처리 함수, 로그인 필요 여부, handler 전달 여부)
ROUTES = {
    ('GET', '/api/config'): (api_config, False, False),
    ('POST', '/api/signup/start'): (api_signup_start, False, True),
    ('POST', '/api/signup/check-username'): (api_check_username, False, True),
    ('POST', '/api/signup/complete'): (api_signup_complete, False, False),
    ('POST', '/api/login'): (api_login, False, True),
    ('POST', '/api/logout'): (api_logout, False, True),
    ('GET', '/api/session'): (api_session, False, False),
    ('GET', '/api/me'): (api_me, True, False),
    ('POST', '/api/me/role'): (api_set_role, True, False),
    ('PUT', '/api/me/profile'): (api_update_profile, True, False),
    # 2단계: 동행 매칭
    ('GET', '/api/facilities'): (api_facilities, False, False),
    ('POST', '/api/companion/request'): (api_companion_request, True, False),
    ('POST', '/api/companion/respond'): (api_companion_respond, True, False),
    ('POST', '/api/companion/confirm'): (api_companion_confirm, True, False),
    ('POST', '/api/companion/start'): (api_companion_start, True, False),
    ('POST', '/api/companion/end'): (api_companion_end, True, False),
    ('POST', '/api/companion/cancel'): (api_companion_cancel, True, False),
    ('GET', '/api/companion/mine'): (api_companion_mine, True, False),
    ('POST', '/api/location'): (api_location, True, False),
    ('GET', '/api/poll'): (api_poll, True, True),
    # 3단계: 시설 제보, 게시판, 관리자
    ('POST', '/api/reports'): (api_report_create, True, False),
    ('GET', '/api/reports'): (api_report_list, True, False),
    ('GET', '/api/admin/reports'): (api_admin_reports, True, False),
    ('POST', '/api/admin/answer'): (api_admin_answer, True, False),
    ('GET', '/api/posts'): (api_post_list, True, True),
    ('POST', '/api/posts'): (api_post_create, True, False),
    # 4단계: AI 안내, 3D 자리
    ('GET', '/api/ai/status'): (api_ai_status, True, False),
    ('POST', '/api/ai/ask'): (api_ai_ask, True, False),
    ('GET', '/api/scenes3d'): (api_scenes3d, False, False),
    # 비상연락처 · SOS
    ('GET', '/api/me/emergency-contact'): (api_contact_get, True, False),
    ('PUT', '/api/me/emergency-contact'): (api_contact_put, True, False),
    ('POST', '/api/sos'): (api_sos_create, True, False),
    ('GET', '/api/admin/sos'): (api_admin_sos, True, False),
    ('GET', '/api/admin/users'): (api_admin_users, True, True),
    # 동행 버킷리스트
    ('GET', '/api/bucket/items'): (api_bucket_list, True, True),
    ('POST', '/api/bucket/items'): (api_bucket_create, True, False),
    ('GET', '/api/bucket/mine'): (api_bucket_mine, True, False),
    ('GET', '/api/bucket/book'): (api_bucket_book, True, False),
}
DYNAMIC_ROUTES.extend([
    ('GET', re.compile(r'^/api/bucket/items/(\d+)$'), api_bucket_get, False),
    ('POST', re.compile(r'^/api/bucket/items/(\d+)/apply$'), api_bucket_apply, False),
    ('POST', re.compile(r'^/api/bucket/items/(\d+)/withdraw$'), api_bucket_withdraw, False),
    ('POST', re.compile(r'^/api/bucket/items/(\d+)/cancel$'), api_bucket_cancel, False),
    ('POST', re.compile(r'^/api/bucket/items/(\d+)/complete$'), api_bucket_complete, False),
    ('POST', re.compile(r'^/api/bucket/items/(\d+)/confirm$'), api_bucket_confirm, False),
    ('POST', re.compile(r'^/api/bucket/items/(\d+)/members/(\d+)/accept$'), api_bucket_accept, False),
    ('POST', re.compile(r'^/api/bucket/items/(\d+)/members/(\d+)/reject$'), api_bucket_reject, False),
])
PUBLIC_PROFILE_RE = re.compile(r'^/api/users/(\d+)$')


# ---------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    server_version = 'Moduro/1'
    protocol_version = 'HTTP/1.1'

    def log_message(self, fmt, *args):
        if os.environ.get('MODURO_QUIET') != '1':
            sys.stderr.write('%s - %s\n' % (self.address_string(), fmt % args))

    def client_ip(self) -> str:
        if TRUST_PROXY:
            ip = self.headers.get('CF-Connecting-IP') or \
                (self.headers.get('X-Forwarded-For') or '').split(',')[0].strip()
            if ip:
                return ip
        return self.client_address[0]

    # ---- 쿠키/세션
    def session_token(self) -> str | None:
        raw = self.headers.get('Cookie')
        if not raw:
            return None
        c = SimpleCookie()
        try:
            c.load(raw)
        except Exception:
            return None
        m = c.get(SESSION_COOKIE)
        return m.value if m else None

    def current_user(self):
        token = self.session_token()
        if not token:
            return None
        return get_db().execute(
            '''SELECT u.id, u.role, u.is_admin FROM sessions s JOIN users u ON u.id = s.user_id
               WHERE s.token_hash = ? AND s.expires_at >= ?''', (token_hash(token), now())).fetchone()

    def set_session_cookie(self, token: str, max_age: int):
        parts = [f'{SESSION_COOKIE}={token}', 'Path=/', 'HttpOnly', 'SameSite=Lax', f'Max-Age={max_age}']
        if SECURE_COOKIE:
            parts.append('Secure')
        self._pending_cookies.append('; '.join(parts))

    # ---- 응답
    def send_json(self, status: int, payload: dict):
        data = json.dumps(payload, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-store')
        for c in self._pending_cookies:
            self.send_header('Set-Cookie', c)
        self.security_headers()
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(data)

    def security_headers(self, frame3d: bool = False):
        self.send_header('X-Content-Type-Options', 'nosniff')
        # OSM 타일 서버는 Referer가 없으면 403(사용 정책 위반)을 돌려줌 → 다른 사이트에는 출처(origin)만 보냄
        self.send_header('Referrer-Policy', 'strict-origin-when-cross-origin')
        if frame3d:
            # 3D 장면(/static/3d/)만 우리 사이트 안의 창(iframe)으로 열 수 있다. 장면 파일은 바깥으로 접속하지 못하게 막는다.
            self.send_header('Content-Security-Policy', "connect-src data: blob:; frame-ancestors 'self'; form-action 'none'; base-uri 'none'")
        else:
            self.send_header('X-Frame-Options', 'DENY')

    def send_static(self, rel: str):
        path = (STATIC_DIR / rel).resolve()
        if STATIC_DIR.resolve() not in path.parents or not path.is_file():
            return self.send_json(404, {'error': '페이지를 찾을 수 없어요.'})
        data = path.read_bytes()
        # Windows 레지스트리 값에 따라 .js가 text/plain이 되는 일을 막으려고 주요 형식은 직접 지정
        ctype = STATIC_TYPES.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] \
            or 'application/octet-stream'
        self.send_response(200)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        is3d = rel.startswith('3d/')
        self.send_header('Cache-Control', 'private, max-age=3600' if is3d
                         else 'no-cache' if path.suffix in ('.html', '.js', '.css') else 'max-age=86400')
        self.security_headers(is3d)
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(data)

    # ---- 라우팅
    def handle_any(self):
        self._pending_cookies = []
        path = urlparse(self.path).path
        if not path.startswith('/api/'):
            if self.command not in ('GET', 'HEAD'):
                return self.send_json(405, {'error': '허용되지 않은 요청이에요.'})
            if path in ('/', '/index.html'):
                return self.send_static('index.html')
            if path == '/favicon.ico':
                return self.send_static('favicon.png')
            if path.startswith('/static/'):
                return self.send_static(path[len('/static/'):])
            return self.send_json(404, {'error': '페이지를 찾을 수 없어요.'})

        try:
            body = {}
            if self.command in ('POST', 'PUT'):
                # 다른 사이트에서 보낸 폼 요청(CSRF)을 막기 위해 JSON만 받는다
                if not (self.headers.get('Content-Type') or '').startswith('application/json'):
                    raise ApiError(415, 'JSON으로 보내 주세요.')
                length = int(self.headers.get('Content-Length') or 0)
                if length > MAX_BODY:
                    raise ApiError(413, '요청이 너무 커요.')
                raw = self.rfile.read(length) if length else b'{}'
                try:
                    body = json.loads(raw or b'{}')
                except json.JSONDecodeError:
                    raise ApiError(400, '요청 형식이 올바르지 않아요.')
                if not isinstance(body, dict):
                    raise ApiError(400, '요청 형식이 올바르지 않아요.')

            m = PUBLIC_PROFILE_RE.match(path)
            if m and self.command == 'GET':
                user = self.current_user()
                if user is None:
                    raise ApiError(401, '로그인이 필요해요.')
                status, payload = api_public_profile(body, user, int(m.group(1)))
                return self.send_json(status, payload)

            for method, pattern, fn, pass_handler in DYNAMIC_ROUTES:
                dm = pattern.match(path) if method == self.command else None
                if dm:
                    user = self.current_user()
                    if user is None:
                        raise ApiError(401, '로그인이 필요해요.')
                    status, payload = fn(body, user, *dm.groups())
                    return self.send_json(status, payload)

            route = ROUTES.get((self.command, path))
            if route is None:
                raise ApiError(404, '없는 기능이에요.')
            fn, need_login, pass_handler = route
            user = self.current_user()
            if need_login and user is None:
                raise ApiError(401, '로그인이 필요해요.')
            status, payload = fn(body, user, self) if pass_handler else fn(body, user)
            self.send_json(status, payload)
        except ApiError as e:
            payload = {'error': e.message}
            if e.field:
                payload['field'] = e.field
            self.send_json(e.status, payload)
        except Exception as e:  # 예상 못한 오류는 내용을 숨기고 로그만 남김
            sys.stderr.write(f'[error] {self.command} {path}: {e!r}\n')
            self.send_json(500, {'error': '서버에 문제가 생겼어요. 잠시 후 다시 시도해 주세요.'})

    do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = handle_any


def make_server(host: str = HOST, port: int = PORT) -> ThreadingHTTPServer:
    init_db()
    srv = ThreadingHTTPServer((host, port), Handler)
    srv.daemon_threads = True
    return srv


def main():
    # Windows 콘솔(cp949)에서 출력할 수 없는 문자가 있어도 서버가 멈추지 않게 함
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors='replace')
        except (AttributeError, ValueError):
            pass
    if len(sys.argv) >= 2 and sys.argv[1] in ('make-admin', 'remove-admin'):
        if len(sys.argv) != 3:
            print(f'사용법: python server.py {sys.argv[1]} 아이디')
            sys.exit(2)
        try:
            code = cli_set_admin(sys.argv[2], sys.argv[1] == 'make-admin')
        finally:
            close_all_connections()
        sys.exit(code)
    if len(sys.argv) >= 2 and sys.argv[1] == 'seed-admin':
        if len(sys.argv) != 4:
            print('사용법: python server.py seed-admin 아이디 비밀번호')
            sys.exit(2)
        try:
            code = cli_seed_admin(sys.argv[2], sys.argv[3])
        finally:
            close_all_connections()
        sys.exit(code)
    if len(sys.argv) > 1:
        print('알 수 없는 명령이에요. 서버는 인자 없이 실행하고, 관리자 지정은 "python server.py make-admin 아이디"예요.')
        sys.exit(2)
    srv = make_server()
    host, port = srv.server_address[:2]
    print(f'모두로 서버 실행 중: http://{"localhost" if host in ("127.0.0.1", "0.0.0.0") else host}:{port}')
    print(f'DB: {DB_PATH}')
    if PUBLIC:
        print(f'공개 모드: Secure 쿠키={"켜짐" if SECURE_COOKIE else "꺼짐"}, 프록시 IP 신뢰={"켜짐" if TRUST_PROXY else "꺼짐"}')
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print('\n서버를 종료합니다.')
    finally:
        srv.server_close()
        close_all_connections()


if __name__ == '__main__':
    main()
