"""누적 동행시간, 관리자 지정·해제(사용자 관리) 테스트."""
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
from pathlib import Path

os.environ['MODURO_QUIET'] = '1'
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server  # noqa: E402
from test_moduro import Client  # noqa: E402


class AdminUsersTest(unittest.TestCase):
    _seq = 0

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db_path = Path(cls.tmp.name) / 'au.db'
        server.init_db(cls.db_path)
        cls.srv = server.make_server('127.0.0.1', 0)
        cls.base = f'http://127.0.0.1:{cls.srv.server_address[1]}'
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()
        server.close_all_connections()
        cls.tmp.cleanup()

    def setUp(self):
        server.LIMITER.clear()

    def db_exec(self, sql, args=()):
        conn = sqlite3.connect(self.db_path)
        try:
            cur = conn.execute(sql, args)
            conn.commit()
            return cur.fetchall()
        finally:
            conn.close()

    def user(self, role='requester', admin=False):
        AdminUsersTest._seq += 1
        n = AdminUsersTest._seq
        c = Client(self.base)
        _, r, _ = c.call('POST', '/api/signup/start', {'guardian_phone': '010-9999-8888', 'guardian_consent': True,
                                                       'name': f'관리실명{n}', 'email': f'au{n}@dgu.ac.kr'})
        c.call('POST', '/api/signup/complete', {'signup_token': r['signup_token'], 'username': f'au_{n:03d}',
                                                'password': 'abcd1234', 'password_confirm': 'abcd1234'})
        _, me, _ = c.call('POST', '/api/login', {'username': f'au_{n:03d}', 'password': 'abcd1234'})
        c.call('POST', '/api/me/role', {'role': role})
        c.call('PUT', '/api/me/profile', {'nickname': f'관리닉{n}', 'department': '불교학부', 'student_id': f'20241{n:05d}',
                                          'birth_year': 2003, 'mbti': 'ISFJ', 'avatar': 2})
        c.id = me['user']['id']
        if admin:
            self.db_exec('UPDATE users SET is_admin = 1 WHERE id = ?', (c.id,))
        return c

    def ride(self, requester, companion, status='done', completed=1, sec=600):
        self.db_exec("INSERT INTO requests (requester_id, companion_id, status, created_at, duration_sec, completed) "
                     "VALUES (?, ?, ?, 1, ?, ?)", (requester.id, companion.id, status, sec, completed))

    # ------------------------------------------------------------ 누적 동행시간
    def test_totals_count_only_done_and_sum_both_roles(self):
        a, b, c = self.user('requester'), self.user('companion'), self.user('companion')
        self.ride(a, b, sec=600)                         # a, b 모두에게 10분
        self.ride(a, c, sec=3000)                        # a 50분 → a 합계 1시간
        self.ride(a, b, status='cancelled', completed=0, sec=999)
        self.ride(a, b, status='closed', completed=0, sec=999)
        self.ride(a, b, status='done', completed=0, sec=999)     # 도중 종료(완료 아님)
        self.ride(a, b, status='active', completed=0, sec=None)
        ua = a.call('GET', '/api/me')[1]['user']
        ub = b.call('GET', '/api/me')[1]['user']
        uc = c.call('GET', '/api/me')[1]['user']
        self.assertEqual((ua['total_companion_sec'], ua['companion_count']), (3600, 2))
        self.assertEqual((ub['total_companion_sec'], ub['companion_count']), (600, 1))
        self.assertEqual((uc['total_companion_sec'], uc['companion_count']), (3000, 1))
        self.assertEqual(self.user().call('GET', '/api/me')[1]['user']['total_companion_sec'], 0)

    def test_public_profile_shows_totals_without_private_info(self):
        a, b, viewer = self.user('requester'), self.user('companion'), self.user()
        self.ride(a, b, sec=1500)
        st, res, _ = viewer.call('GET', f'/api/users/{b.id}')
        self.assertEqual((st, res['user']['total_companion_sec'], res['user']['companion_count']), (200, 1500, 1))
        text = str(res)
        for secret in ('010-9999-8888', 'guardian', 'email', 'username', 'student_id', 'emergency', '관리실명'):
            self.assertNotIn(secret, text)

    # ------------------------------------------------------------ 관리자 지정·해제
    def test_admin_user_list_is_admin_only_and_has_no_private_fields(self):
        admin, normal = self.user(admin=True), self.user()
        self.assertEqual(normal.call('GET', '/api/admin/users')[0], 403)
        self.assertEqual(Client(self.base).call('GET', '/api/admin/users')[0], 401)
        a, b = self.user('requester'), self.user('companion')
        self.ride(a, b, sec=7300)
        st, res, _ = admin.call('GET', '/api/admin/users')
        self.assertEqual(st, 200)
        row = [u for u in res['users'] if u['id'] == b.id][0]
        self.assertEqual((row['total_companion_sec'], row['companion_count'], row['role'], row['is_admin']), (7300, 1, 'companion', False))
        text = str(res)
        for secret in ('010-9999-8888', 'password', 'hash', '@dgu.ac.kr', '관리실명', 'guardian', 'emergency', 'student_id'):
            self.assertNotIn(secret, text)
        # 검색 (닉네임·아이디)
        from urllib.parse import quote
        _, found, _ = admin.call('GET', f'/api/admin/users?q={quote(row["nickname"])}')
        self.assertEqual([u['id'] for u in found['users']], [b.id])
        self.assertEqual(admin.call('GET', '/api/admin/users?q=%25')[1]['users'], [])          # % 는 글자 그대로 검색

    def test_grant_and_revoke_with_permission_and_immediate_effect(self):
        admin, normal, target = self.user(admin=True), self.user(), self.user()
        self.assertEqual(normal.call('POST', f'/api/admin/users/{target.id}/admin', {'admin': True})[0], 403)
        self.assertEqual(normal.call('POST', f'/api/admin/users/{normal.id}/admin', {'admin': True})[0], 403)   # 스스로 올릴 수도 없음
        self.assertEqual(admin.call('POST', f'/api/admin/users/{target.id}/admin', {'admin': 'yes'})[0], 400)
        self.assertEqual(admin.call('POST', '/api/admin/users/999999/admin', {'admin': True})[0], 404)
        self.assertEqual(target.call('GET', '/api/admin/users')[0], 403)
        st, res, _ = admin.call('POST', f'/api/admin/users/{target.id}/admin', {'admin': True})
        self.assertEqual((st, res['is_admin']), (200, True))
        self.assertEqual(target.call('GET', '/api/admin/users')[0], 200)              # 로그인 그대로 다음 요청부터 반영
        self.assertTrue(target.call('GET', '/api/me')[1]['user']['is_admin'])
        st, res, _ = admin.call('POST', f'/api/admin/users/{target.id}/admin', {'admin': False})
        self.assertEqual((st, res['is_admin']), (200, False))
        self.assertEqual(target.call('GET', '/api/admin/users')[0], 403)

    def test_cannot_revoke_self_or_last_admin(self):
        self.db_exec('UPDATE users SET is_admin = 0')                                   # 이 시험에서는 관리자를 처음부터 새로 만든다
        a, b = self.user(admin=True), self.user()
        st, res, _ = a.call('POST', f'/api/admin/users/{a.id}/admin', {'admin': False})
        self.assertEqual((st, res.get('field')), (400, 'admin'))                        # 자기 자신 금지
        self.assertTrue(a.call('GET', '/api/me')[1]['user']['is_admin'])
        a.call('POST', f'/api/admin/users/{b.id}/admin', {'admin': True})
        self.assertEqual(a.call('POST', f'/api/admin/users/{b.id}/admin', {'admin': False})[0], 200)   # 둘일 때 다른 사람은 해제 가능
        # 마지막 한 명: b가 관리자가 아닌 상태에서 a를 해제하려면 a 자신이라 막힘. 다른 관리자가 없는 상태에서 b를 올려 a를 내려 본다
        c = self.user(admin=True)
        self.assertEqual(c.call('POST', f'/api/admin/users/{a.id}/admin', {'admin': False})[0], 200)
        self.db_exec('UPDATE users SET is_admin = 0 WHERE id = ?', (a.id,))
        # 이제 관리자는 c 한 명뿐. 다른 관리자가 없으니 c를 해제하는 길은 '자기 자신 금지'로도 막히고, 아래처럼 직접 호출해도 DB가 막음
        self.assertEqual(c.call('POST', f'/api/admin/users/{c.id}/admin', {'admin': False})[0], 400)
        n = self.db_exec('SELECT COUNT(*) FROM users WHERE is_admin = 1')[0][0]
        self.assertEqual(n, 1)

    def test_last_admin_guard_in_database_statement(self):
        """다른 관리자가 이미 사라진 경쟁 상황을 흉내: 호출자(관리자)가 요청 직전에 유일한 관리자가 된 경우"""
        self.db_exec('UPDATE users SET is_admin = 0')
        x, y = self.user(admin=True), self.user(admin=True)
        self.assertEqual(x.call('POST', f'/api/admin/users/{y.id}/admin', {'admin': False})[0], 200)   # 둘 → 하나
        z = self.user()
        self.db_exec('UPDATE users SET is_admin = 1 WHERE id = ?', (z.id,))
        self.db_exec('UPDATE users SET is_admin = 0 WHERE id = ?', (x.id,))               # x가 호출 직전에 권한을 잃은 척 → 403
        self.assertEqual(x.call('POST', f'/api/admin/users/{z.id}/admin', {'admin': False})[0], 403)
        self.assertEqual(self.db_exec('SELECT COUNT(*) FROM users WHERE is_admin = 1')[0][0], 1)


if __name__ == '__main__':
    unittest.main()
