"""모두로 1단계 테스트: 회원가입·로그인, 최초 1회 역할 선택, 프로필 등록·수정.

실행: python -m unittest discover -s tests -v   (moduro 폴더에서)
실제 서버를 임시 DB로 띄우고 HTTP로 요청을 보내 확인한다.
"""
import contextlib
import http.cookiejar
import json
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

os.environ['MODURO_QUIET'] = '1'
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server  # noqa: E402


class Client:
    """쿠키를 기억하는 간단한 HTTP 클라이언트 (브라우저 한 개처럼 동작)"""

    def __init__(self, base):
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def call(self, method, path, body=None, content_type='application/json'):
        data = None
        headers = {}
        if body is not None:
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            headers['Content-Type'] = content_type
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        try:
            with self.opener.open(req, timeout=10) as res:
                raw = res.read()
                return res.status, self._parse(raw, res.headers), res.headers
        except urllib.error.HTTPError as e:
            raw = e.read()
            return e.code, self._parse(raw, e.headers), e.headers

    @staticmethod
    def _parse(raw, headers):
        if 'application/json' in (headers.get('Content-Type') or ''):
            return json.loads(raw)
        return raw


class ModuroTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db_path = Path(cls.tmp.name) / 'test.db'
        server.init_db(cls.db_path)
        cls.srv = server.make_server('127.0.0.1', 0)
        cls.base = f'http://127.0.0.1:{cls.srv.server_address[1]}'
        cls.thread = threading.Thread(target=cls.srv.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        server.close_all_connections()
        cls.tmp.cleanup()

    _seq = 0

    def setUp(self):
        server.LIMITER.clear()   # 테스트끼리 시도 횟수 제한이 섞이지 않게

    def new_user(self, password='abcd1234', name='김동국'):
        """가입까지 마친 사용자 정보를 돌려준다"""
        ModuroTest._seq += 1
        n = ModuroTest._seq
        c = Client(self.base)
        email = f'user{n}@dgu.ac.kr'
        username = f'user_{n:03d}'
        st, res, _ = c.call('POST', '/api/signup/start', {'guardian_phone': '010-1234-5678', 'guardian_consent': True, 'name': name, 'email': email})
        self.assertEqual(st, 200, res)
        st, res, _ = c.call('POST', '/api/signup/complete', {
            'signup_token': res['signup_token'], 'username': username,
            'password': password, 'password_confirm': password})
        self.assertEqual(st, 201, res)
        return {'username': username, 'password': password, 'email': email, 'name': name}

    def login(self, u):
        c = Client(self.base)
        st, res, _ = c.call('POST', '/api/login', {'username': u['username'], 'password': u['password']})
        self.assertEqual(st, 200, res)
        return c, res['user']

    @contextlib.contextmanager
    def db(self):
        """테스트에서 DB를 직접 들여다볼 때 쓰는 연결 (끝나면 커밋 후 닫음)"""
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    # ------------------------------------------------------------ 뼈대
    def test_00_twelve_tables_created(self):
        with self.db() as conn:
            names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for t in server.TABLES:
            self.assertIn(t, names)
        self.assertEqual(len(server.TABLES), 16)     # 기본 12 + 비상연락처·SOS 2 + 버킷리스트 2

    def test_01_static_files_served(self):
        c = Client(self.base)
        st, body, h = c.call('GET', '/')
        self.assertEqual(st, 200)
        self.assertIn('text/html', h['Content-Type'])
        self.assertIn('모두로'.encode(), body)
        for path, ctype in [('/static/app.js', 'javascript'), ('/static/style.css', 'text/css'),
                            ('/static/profiles/zodiac-12.webp', 'image/webp'), ('/static/logo.webp', 'image/webp'),
                            ('/static/banner.webp', 'image/webp')]:
            st, _, h = c.call('GET', path)
            self.assertEqual(st, 200, path)
            self.assertIn(ctype, h['Content-Type'], path)

    def test_02_path_traversal_blocked(self):
        c = Client(self.base)
        for p in ['/static/../server.py', '/static/%2e%2e/server.py', '/static/../data/moduro.db']:
            st, _, _ = c.call('GET', p)
            self.assertEqual(st, 404, p)

    # ------------------------------------------------------------ 회원가입
    def test_10_signup_rejects_non_school_email(self):
        c = Client(self.base)
        for email in ['a@gmail.com', 'a@dgu.ac.kr.evil.com', 'a@xdgu.ac.kr', '@dgu.ac.kr', 'dgu.ac.kr']:
            st, res, _ = c.call('POST', '/api/signup/start', {'guardian_phone': '010-1234-5678', 'guardian_consent': True, 'name': '홍길동', 'email': email})
            self.assertEqual(st, 400, email)
            self.assertEqual(res['field'], 'email')

    def test_11_signup_requires_name(self):
        st, res, _ = Client(self.base).call('POST', '/api/signup/start', {'guardian_phone': '010-1234-5678', 'guardian_consent': True, 'name': '  ', 'email': 'x@dgu.ac.kr'})
        self.assertEqual(st, 400)
        self.assertEqual(res['field'], 'name')

    def test_12_full_signup_saves_hashed_password(self):
        u = self.new_user(password='secret999')
        with self.db() as conn:
            row = conn.execute('SELECT * FROM users WHERE username = ?', (u['username'],)).fetchone()
            prof = conn.execute('SELECT * FROM profiles WHERE user_id = ?', (row['id'],)).fetchone()
            pending = conn.execute('SELECT COUNT(*) FROM signups WHERE email = ?', (u['email'],)).fetchone()[0]
        self.assertEqual(row['name'], u['name'])
        self.assertEqual(row['email'], u['email'])
        self.assertNotIn('secret999', row['password_hash'])
        self.assertTrue(row['password_hash'].startswith('scrypt$'))
        self.assertIsNone(row['role'])
        self.assertIsNotNone(prof)
        self.assertEqual(pending, 0, '가입이 끝나면 임시 데이터는 지워져야 함')

    def test_13_same_password_different_hash(self):
        a = server.hash_password('samepass1')
        b = server.hash_password('samepass1')
        self.assertNotEqual(a, b)
        self.assertTrue(server.verify_password('samepass1', a))
        self.assertFalse(server.verify_password('wrongpass1', a))

    def test_14_duplicate_username_detected(self):
        u = self.new_user()
        c = Client(self.base)
        st, res, _ = c.call('POST', '/api/signup/check-username', {'username': u['username']})
        self.assertEqual(st, 200)
        self.assertFalse(res['available'])
        st, res, _ = c.call('POST', '/api/signup/check-username', {'username': u['username'].upper()})
        self.assertFalse(res['available'], '대소문자만 다른 아이디도 중복으로 봐야 함')
        st, res, _ = c.call('POST', '/api/signup/check-username', {'username': 'brand_new_id'})
        self.assertTrue(res['available'])
        # 확인을 건너뛰고 바로 가입해도 서버에서 막아야 함
        st, res, _ = c.call('POST', '/api/signup/start', {'guardian_phone': '010-1234-5678', 'guardian_consent': True, 'name': '이중복', 'email': 'dup@dgu.ac.kr'})
        st, res, _ = c.call('POST', '/api/signup/complete', {
            'signup_token': res['signup_token'], 'username': u['username'],
            'password': 'abcd1234', 'password_confirm': 'abcd1234'})
        self.assertEqual(st, 409)
        self.assertEqual(res['field'], 'username')

    def test_15_duplicate_email_rejected(self):
        u = self.new_user()
        st, res, _ = Client(self.base).call('POST', '/api/signup/start', {'guardian_phone': '010-1234-5678', 'guardian_consent': True, 'name': '또가입', 'email': u['email'].upper()})
        self.assertEqual(st, 409)

    def test_16_password_mismatch_and_weak(self):
        c = Client(self.base)
        _, res, _ = c.call('POST', '/api/signup/start', {'guardian_phone': '010-1234-5678', 'guardian_consent': True, 'name': '박비번', 'email': 'pw@dgu.ac.kr'})
        token = res['signup_token']
        cases = [('abcd1234', 'abcd12345', 'password_confirm'),
                 ('short1', 'short1', 'password'),
                 ('onlyletters', 'onlyletters', 'password'),
                 ('12345678', '12345678', 'password')]
        for pw, pw2, field in cases:
            st, res, _ = c.call('POST', '/api/signup/complete', {
                'signup_token': token, 'username': 'pw_user', 'password': pw, 'password_confirm': pw2})
            self.assertEqual(st, 400, (pw, pw2))
            self.assertEqual(res['field'], field, (pw, pw2))

    def test_17_invalid_username_format(self):
        c = Client(self.base)
        for bad in ['ab', 'has space', '한글아이디', 'x' * 21, 'semi;colon']:
            st, res, _ = c.call('POST', '/api/signup/check-username', {'username': bad})
            self.assertEqual(st, 400, bad)

    def test_18_signup_token_required_and_single_use(self):
        c = Client(self.base)
        st, _, _ = c.call('POST', '/api/signup/complete', {
            'signup_token': 'fake', 'username': 'fake_user', 'password': 'abcd1234', 'password_confirm': 'abcd1234'})
        self.assertEqual(st, 400)
        _, res, _ = c.call('POST', '/api/signup/start', {'guardian_phone': '010-1234-5678', 'guardian_consent': True, 'name': '한번만', 'email': 'once@dgu.ac.kr'})
        body = {'signup_token': res['signup_token'], 'username': 'once_user',
                'password': 'abcd1234', 'password_confirm': 'abcd1234'}
        self.assertEqual(c.call('POST', '/api/signup/complete', body)[0], 201)
        body['username'] = 'once_user2'
        self.assertEqual(c.call('POST', '/api/signup/complete', body)[0], 400, '같은 가입 토큰은 다시 못 씀')

    def test_19_expired_signup_token(self):
        c = Client(self.base)
        _, res, _ = c.call('POST', '/api/signup/start', {'guardian_phone': '010-1234-5678', 'guardian_consent': True, 'name': '늦음', 'email': 'late@dgu.ac.kr'})
        with self.db() as conn:
            conn.execute('UPDATE signups SET expires_at = 0 WHERE email = ?', ('late@dgu.ac.kr',))
        st, res, _ = c.call('POST', '/api/signup/complete', {
            'signup_token': res['signup_token'], 'username': 'late_user',
            'password': 'abcd1234', 'password_confirm': 'abcd1234'})
        self.assertEqual(st, 400)

    # ------------------------------------------------------------ 로그인
    def test_20_login_success_loads_user(self):
        u = self.new_user()
        c, user = self.login(u)
        self.assertEqual(user['name'], u['name'])
        self.assertEqual(user['email'], u['email'])
        self.assertNotIn('password_hash', user)
        st, res, _ = c.call('GET', '/api/me')
        self.assertEqual(st, 200)
        self.assertEqual(res['user']['username'], u['username'])

    def test_21_login_wrong_password_and_unknown_user(self):
        u = self.new_user()
        c = Client(self.base)
        st, res, _ = c.call('POST', '/api/login', {'username': u['username'], 'password': 'wrong1234'})
        self.assertEqual(st, 401)
        st2, res2, _ = c.call('POST', '/api/login', {'username': 'nobody_here', 'password': 'wrong1234'})
        self.assertEqual(st2, 401)
        self.assertEqual(res['error'], res2['error'], '아이디 존재 여부가 드러나면 안 됨')

    def test_22_session_cookie_flags_and_hashed_storage(self):
        u = self.new_user()
        c = Client(self.base)
        _, _, h = c.call('POST', '/api/login', {'username': u['username'], 'password': u['password']})
        cookie = h['Set-Cookie']
        self.assertIn('HttpOnly', cookie)
        self.assertIn('SameSite=Lax', cookie)
        token = next(ck.value for ck in c.jar if ck.name == server.SESSION_COOKIE)
        with self.db() as conn:
            stored = [r[0] for r in conn.execute('SELECT token_hash FROM sessions')]
        self.assertNotIn(token, stored)
        self.assertIn(server.token_hash(token), stored)

    def test_22b_session_endpoint(self):
        st, res, _ = Client(self.base).call('GET', '/api/session')
        self.assertEqual((st, res['user']), (200, None), '로그인 안 했으면 오류 대신 user=null')
        c, user = self.login(self.new_user())
        st, res, _ = c.call('GET', '/api/session')
        self.assertEqual(res['user']['id'], user['id'])

    def test_23_logout_invalidates_session(self):
        c, _ = self.login(self.new_user())
        self.assertEqual(c.call('POST', '/api/logout', {})[0], 200)
        self.assertEqual(c.call('GET', '/api/me')[0], 401)

    def test_24_auth_required(self):
        c = Client(self.base)
        self.assertEqual(c.call('GET', '/api/me')[0], 401)
        self.assertEqual(c.call('POST', '/api/me/role', {'role': 'companion'})[0], 401)
        self.assertEqual(c.call('PUT', '/api/me/profile', {'nickname': 'x'})[0], 401)
        self.assertEqual(c.call('GET', '/api/users/1')[0], 401)

    def test_24b_login_rate_limited(self):
        u = self.new_user()
        c = Client(self.base)
        for _ in range(server.LOGIN_FAIL_PER_USER):
            st, _, _ = c.call('POST', '/api/login', {'username': u['username'], 'password': 'wrong1234'})
            self.assertEqual(st, 401)
        st, res, _ = c.call('POST', '/api/login', {'username': u['username'], 'password': 'wrong1234'})
        self.assertEqual(st, 429, '같은 아이디로 너무 많이 틀리면 잠시 막아야 함')
        st, _, _ = c.call('POST', '/api/login', {'username': u['username'], 'password': u['password']})
        self.assertEqual(st, 429, '막힌 동안에는 맞는 비밀번호도 거부')
        server.LIMITER.clear()
        self.assertEqual(c.call('POST', '/api/login', {'username': u['username'], 'password': u['password']})[0], 200)

    def test_24c_signup_rate_limited(self):
        c = Client(self.base)
        for _ in range(server.SIGNUP_PER_IP):
            c.call('POST', '/api/signup/check-username', {'username': 'some_name'})
        st, _, _ = c.call('POST', '/api/signup/check-username', {'username': 'some_name'})
        self.assertEqual(st, 429)

    def test_24d_proxy_ip_only_when_trusted(self):
        """프록시 헤더는 MODURO_TRUST_PROXY=1일 때만 믿는다 (아니면 위조로 제한 우회 가능)"""
        u = self.new_user()
        c = Client(self.base)
        for i in range(server.LOGIN_FAIL_PER_IP):
            c.call('POST', '/api/login', {'username': f'nouser_{i}', 'password': 'wrong1234'})
        req = urllib.request.Request(self.base + '/api/login', method='POST',
                                     data=json.dumps({'username': u['username'], 'password': u['password']}).encode(),
                                     headers={'Content-Type': 'application/json', 'CF-Connecting-IP': '1.2.3.4'})
        try:
            urllib.request.urlopen(req, timeout=10)
            st = 200
        except urllib.error.HTTPError as e:
            st = e.code
        self.assertEqual(st, 429, '헤더를 위조해도 같은 IP로 취급해야 함')

    def test_25_rejects_non_json_post(self):
        st, _, _ = Client(self.base).call('POST', '/api/login', b'username=a&password=b',
                                          content_type='application/x-www-form-urlencoded')
        self.assertEqual(st, 415)

    # ------------------------------------------------------------ 최초 1회 역할 선택
    def test_30_role_chosen_once(self):
        u = self.new_user()
        c, user = self.login(u)
        self.assertIsNone(user['role'], '처음 로그인하면 역할이 비어 있어 선택 화면이 나와야 함')
        st, res, _ = c.call('POST', '/api/me/role', {'role': 'requester'})
        self.assertEqual(st, 200)
        self.assertEqual(res['user']['role'], 'requester')
        st, res, _ = c.call('POST', '/api/me/role', {'role': 'companion'})
        self.assertEqual(st, 409, '두 번째 선택은 막아야 함')
        # 다시 로그인해도 역할이 남아 있어 선택 화면을 건너뜀
        _, user2 = self.login(u)
        self.assertEqual(user2['role'], 'requester')

    def test_31_invalid_role(self):
        c, _ = self.login(self.new_user())
        for bad in ['admin', '', None, 1]:
            self.assertEqual(c.call('POST', '/api/me/role', {'role': bad})[0], 400, bad)

    # ------------------------------------------------------------ 프로필
    def test_40_profile_save_and_reload(self):
        u = self.new_user(name='최프로')
        c, _ = self.login(u)
        c.call('POST', '/api/me/role', {'role': 'companion'})
        body = {'nickname': '동행러', 'department': '컴퓨터공학과', 'student_id': '2021123456',
                'birth_year': 2002, 'mbti': 'enfp', 'avatar': 5}
        st, res, _ = c.call('PUT', '/api/me/profile', body)
        self.assertEqual(st, 200, res)
        p = res['user']['profile']
        self.assertEqual(p['mbti'], 'ENFP')
        # 새로 로그인해서 열어도 그대로
        c2, user = self.login(u)
        p = user['profile']
        self.assertEqual((p['nickname'], p['department'], p['student_id'], p['birth_year'], p['mbti'], p['avatar']),
                         ('동행러', '컴퓨터공학과', '2021123456', 2002, 'ENFP', 5))
        self.assertEqual(user['name'], '최프로')
        # 수정
        st, res, _ = c2.call('PUT', '/api/me/profile', {**body, 'nickname': '새닉', 'avatar': 12, 'birth_year': 1980})
        self.assertEqual(res['user']['profile']['nickname'], '새닉')
        self.assertEqual(res['user']['profile']['avatar'], 12)
        self.assertEqual(res['user']['profile']['birth_year'], 1980)

    def test_41_name_cannot_be_changed(self):
        u = self.new_user(name='원래이름')
        c, _ = self.login(u)
        st, res, _ = c.call('PUT', '/api/me/profile', {'name': '바꾼이름', 'nickname': 'n'})
        self.assertEqual(st, 200)
        self.assertEqual(res['user']['name'], '원래이름')

    def test_42_profile_validation(self):
        c, _ = self.login(self.new_user())
        cases = [({'birth_year': 1979}, 'birth_year'), ({'birth_year': 2021}, 'birth_year'),
                 ({'birth_year': 'abc'}, 'birth_year'), ({'avatar': 0}, 'avatar'), ({'avatar': 13}, 'avatar'),
                 ({'avatar': True}, 'avatar'), ({'mbti': 'ABCD'}, 'mbti'), ({'mbti': 'ENFPX'}, 'mbti'),
                 ({'student_id': '12ab'}, 'student_id'), ({'nickname': 'x' * 21}, 'nickname')]
        for body, field in cases:
            st, res, _ = c.call('PUT', '/api/me/profile', body)
            self.assertEqual(st, 400, body)
            self.assertEqual(res['field'], field, body)

    def test_43_public_profile_hides_real_name_and_student_id(self):
        owner = self.new_user(name='비밀실명')
        oc, ouser = self.login(owner)
        oc.call('POST', '/api/me/role', {'role': 'requester'})
        oc.call('PUT', '/api/me/profile', {'nickname': '공개닉', 'student_id': '2020999999',
                                           'department': '경영학과', 'avatar': 3})
        viewer, _ = self.login(self.new_user())
        st, res, _ = viewer.call('GET', f"/api/users/{ouser['id']}")
        self.assertEqual(st, 200)
        raw = json.dumps(res, ensure_ascii=False)
        self.assertNotIn('비밀실명', raw)
        self.assertNotIn('2020999999', raw)
        self.assertNotIn(owner['email'], raw)
        self.assertNotIn(owner['username'], raw)
        self.assertEqual(res['user']['nickname'], '공개닉')
        self.assertEqual(res['user']['avatar'], 3)

    def test_44_profile_clear_optional_fields(self):
        c, _ = self.login(self.new_user())
        c.call('PUT', '/api/me/profile', {'nickname': '임시', 'birth_year': 2000, 'avatar': 2})
        st, res, _ = c.call('PUT', '/api/me/profile', {'nickname': '', 'birth_year': '', 'avatar': None})
        self.assertEqual(st, 200)
        p = res['user']['profile']
        self.assertIsNone(p['nickname'])
        self.assertIsNone(p['birth_year'])
        self.assertIsNone(p['avatar'])

    # ------------------------------------------------------------ 영속성
    def test_50_data_survives_restart(self):
        u = self.new_user()
        c, _ = self.login(u)
        c.call('POST', '/api/me/role', {'role': 'companion'})
        c.call('PUT', '/api/me/profile', {'nickname': '재시작'})
        # 같은 DB 파일로 서버를 하나 더 띄워서 확인 (껐다 켠 것과 같음)
        srv2 = server.make_server('127.0.0.1', 0)
        t = threading.Thread(target=srv2.serve_forever, daemon=True)
        t.start()
        try:
            c2 = Client(f'http://127.0.0.1:{srv2.server_address[1]}')
            st, res, _ = c2.call('POST', '/api/login', {'username': u['username'], 'password': u['password']})
            self.assertEqual(st, 200)
            self.assertEqual(res['user']['role'], 'companion')
            self.assertEqual(res['user']['profile']['nickname'], '재시작')
        finally:
            srv2.shutdown()
            srv2.server_close()

    def test_51_db_created_automatically(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'sub' / 'new.db'
            old = server.DB_PATH
            try:
                server.init_db(path)
                self.assertTrue(path.exists())
                conn = sqlite3.connect(path)
                try:
                    n = conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchone()[0]
                finally:
                    conn.close()
                self.assertEqual(n, 16)
            finally:
                server.init_db(old)


if __name__ == '__main__':
    unittest.main(verbosity=2)
