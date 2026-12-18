"""모두로 2단계 테스트: 동행 매칭.

실행: python -m unittest discover -s tests -v   (moduro 폴더에서)
사용자마다 쿠키 저장소가 따로 있는 Client를 써서 '서로 다른 기기, 다른 계정'을 흉내 낸다.
"""
import json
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

# 동국대 서울캠퍼스 근처 좌표
BONGWAN = (37.558064, 126.998307)        # 요구자 위치(예시)
LIBRARY = (37.557754, 127.001776)        # 동행자 위치(예시)
NEAR = (37.558100, 126.998400)


class CompanionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db_path = Path(cls.tmp.name) / 'companion.db'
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
        # 앞 테스트가 남긴 대기 요청이 다음 테스트의 '새 요청 목록'에 섞이지 않게 정리
        self.db_exec("UPDATE requests SET status = 'closed' WHERE status IN ('open', 'helper_accepted', 'confirmed', 'active')")

    _seq = 0

    def user(self, role, complete=True, nickname=None):
        """가입 + 로그인 + 역할 + (선택) 프로필까지 마친 '기기 하나'를 돌려준다"""
        CompanionTest._seq += 1
        n = CompanionTest._seq
        c = Client(self.base)
        _, r, _ = c.call('POST', '/api/signup/start', {'guardian_phone': '010-1234-5678', 'guardian_consent': True, 'name': f'실명{n}', 'email': f'c{n}@dgu.ac.kr'})
        c.call('POST', '/api/signup/complete', {'signup_token': r['signup_token'], 'username': f'comp_{n:03d}',
                                                'password': 'abcd1234', 'password_confirm': 'abcd1234'})
        st, me, _ = c.call('POST', '/api/login', {'username': f'comp_{n:03d}', 'password': 'abcd1234'})
        self.assertEqual(st, 200)
        c.call('POST', '/api/me/role', {'role': role})
        if complete:
            st, res, _ = c.call('PUT', '/api/me/profile', {
                'nickname': nickname or f'닉{n}', 'department': '컴퓨터공학과', 'student_id': f'20211{n:05d}',
                'birth_year': 2002, 'mbti': 'ENFP', 'avatar': (n % 12) + 1})
            self.assertEqual(st, 200, res)
        c.id = me['user']['id']
        c.real_name = f'실명{n}'
        c.student_id = f'20211{n:05d}'
        return c

    def poll(self, c, pos=None):
        q = f'?lat={pos[0]}&lng={pos[1]}' if pos else ''
        st, res, _ = c.call('GET', '/api/poll' + q)
        self.assertEqual(st, 200, res)
        return res

    def request(self, req, pos=BONGWAN, note='본관에서 중앙도서관까지 이동하는 걸 도와주세요.'):
        body = {'note': note}
        if pos:
            body.update(lat=pos[0], lng=pos[1])
        st, res, _ = req.call('POST', '/api/companion/request', body)
        self.assertEqual(st, 201, res)
        return res['request']['id']

    def db(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def db_exec(self, sql, args=()):
        conn = self.db()
        try:
            rows = conn.execute(sql, args).fetchall()
            conn.commit()
            return rows
        finally:
            conn.close()

    def matched_pair(self):
        """요청 → 동행자 수락 → 요구자 최종 수락까지 마친 (요구자, 동행자, 요청번호)"""
        req, comp = self.user('requester'), self.user('companion')
        rid = self.request(req)
        self.assertEqual(comp.call('POST', '/api/companion/respond', {'request_id': rid, 'accept': True})[0], 200)
        self.assertEqual(req.call('POST', '/api/companion/confirm', {'request_id': rid, 'accept': True})[0], 200)
        return req, comp, rid

    # ------------------------------------------------------------ 기본 규칙
    def test_haversine(self):
        self.assertAlmostEqual(server.haversine_m(37.0, 127.0, 38.0, 127.0), 111195, delta=5)
        self.assertEqual(server.haversine_m(*BONGWAN, *BONGWAN), 0)
        d = server.haversine_m(*BONGWAN, *LIBRARY)
        self.assertTrue(300 < d < 320, d)   # 본관 근처 ↔ 도서관 근처 약 310m

    def test_profile_required(self):
        req = self.user('requester', complete=False)
        st, res, _ = req.call('POST', '/api/companion/request', {'note': '도와주세요 부탁해요'})
        self.assertEqual(st, 400)
        self.assertEqual(res['error'], '프로필부터 등록해 주세요.')
        comp = self.user('companion', complete=False)
        rid = self.request(self.user('requester'))
        st, res, _ = comp.call('POST', '/api/companion/respond', {'request_id': rid, 'accept': True})
        self.assertEqual(res['error'], '프로필부터 등록해 주세요.')

    def test_role_rules(self):
        comp = self.user('companion')
        self.assertEqual(comp.call('POST', '/api/companion/request', {'note': '도와주세요 부탁해요'})[0], 403)
        req = self.user('requester')
        rid = self.request(req)
        other_req = self.user('requester')
        self.assertEqual(other_req.call('POST', '/api/companion/respond', {'request_id': rid, 'accept': True})[0], 403)

    def test_one_live_request_per_requester(self):
        req = self.user('requester')
        self.request(req)
        st, res, _ = req.call('POST', '/api/companion/request', {'note': '두 번째 요청이에요'})
        self.assertEqual(st, 409)

    def test_note_validation(self):
        req = self.user('requester')
        self.assertEqual(req.call('POST', '/api/companion/request', {'note': ''})[0], 400)
        self.assertEqual(req.call('POST', '/api/companion/request', {'note': '짧음'})[0], 400)
        self.assertEqual(req.call('POST', '/api/companion/request', {'note': 'x' * 301})[0], 400)
        self.assertEqual(req.call('POST', '/api/companion/request', {'note': '도와주세요 부탁해요', 'lat': 999, 'lng': 0})[0], 400)

    # ------------------------------------------------------------ 요청 전달·거리
    def test_request_delivered_with_distance_but_no_coords(self):
        req = self.user('requester', nickname='요구자닉')
        comp = self.user('companion')
        rid = self.request(req, pos=BONGWAN)
        res = self.poll(comp, LIBRARY)
        item = next(i for i in res['incoming'] if i['id'] == rid)
        self.assertEqual(item['note'], '본관에서 중앙도서관까지 이동하는 걸 도와주세요.')
        self.assertEqual(item['requester']['nickname'], '요구자닉')
        expected = server.rounded_distance(server.haversine_m(*BONGWAN, *LIBRARY))
        self.assertEqual(item['distance_m'], expected)
        self.assertEqual(item['distance_m'] % 10, 0, '10m 단위')
        raw = json.dumps(res, ensure_ascii=False)
        for secret in (str(BONGWAN[0]), str(BONGWAN[1]), req.real_name, req.student_id):
            self.assertNotIn(secret, raw, f'매칭 전에 {secret}가 새어 나가면 안 됨')

    def test_distance_unknown_without_consent(self):
        req = self.user('requester')
        comp = self.user('companion')
        rid = self.request(req, pos=None)       # 요구자가 위치 동의 안 함
        item = next(i for i in self.poll(comp, LIBRARY)['incoming'] if i['id'] == rid)
        self.assertIsNone(item['distance_m'])
        req2 = self.user('requester')
        rid2 = self.request(req2, pos=BONGWAN)
        item = next(i for i in self.poll(comp, None)['incoming'] if i['id'] == rid2)   # 동행자가 위치 동의 안 함
        self.assertIsNone(item['distance_m'])

    def test_requester_does_not_see_incoming(self):
        req = self.user('requester')
        self.request(self.user('requester'))
        self.assertEqual(self.poll(req)['incoming'], [])

    # ------------------------------------------------------------ 거절·수락
    def test_decline_hides_only_for_that_companion(self):
        req = self.user('requester')
        a, b = self.user('companion'), self.user('companion')
        rid = self.request(req)
        self.assertEqual(a.call('POST', '/api/companion/respond', {'request_id': rid, 'accept': False})[0], 200)
        self.assertNotIn(rid, [i['id'] for i in self.poll(a)['incoming']])
        self.assertIn(rid, [i['id'] for i in self.poll(b)['incoming']])
        # 거절한 사람은 나중에 수락하려 해도 안 됨
        self.assertEqual(a.call('POST', '/api/companion/respond', {'request_id': rid, 'accept': True})[0], 409)
        with self.db() as conn:
            self.assertEqual(conn.execute('SELECT COUNT(*) FROM declines WHERE request_id = ?', (rid,)).fetchone()[0], 1)
        conn.close()

    def test_accept_notifies_requester_and_shows_companion_profile(self):
        req = self.user('requester')
        comp = self.user('companion', nickname='동행닉')
        rid = self.request(req)
        st, res, _ = comp.call('POST', '/api/companion/respond', {'request_id': rid, 'accept': True})
        self.assertEqual(st, 200)
        self.assertEqual(res['request']['status'], 'helper_accepted')
        p = self.poll(req)
        self.assertEqual(p['current']['status'], 'helper_accepted')
        self.assertEqual(p['current']['partner']['nickname'], '동행닉')
        self.assertIn('helper_accepted', [n['type'] for n in p['notices']])
        raw = json.dumps(p, ensure_ascii=False)
        self.assertNotIn(comp.real_name, raw)
        self.assertNotIn(comp.student_id, raw)
        self.assertEqual(self.poll(req)['notices'], [], '알림은 한 번만 전달')
        # 수락한 요청은 다른 동행자 목록에서 사라짐
        self.assertNotIn(rid, [i['id'] for i in self.poll(self.user('companion'))['incoming']])

    def test_concurrent_accept_only_one_wins(self):
        req = self.user('requester')
        comps = [self.user('companion') for _ in range(6)]
        rid = self.request(req)
        results = [None] * len(comps)
        barrier = threading.Barrier(len(comps))

        def go(i):
            barrier.wait()
            results[i] = comps[i].call('POST', '/api/companion/respond', {'request_id': rid, 'accept': True})[0]

        threads = [threading.Thread(target=go, args=(i,)) for i in range(len(comps))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(results.count(200), 1, results)
        self.assertEqual(results.count(409), len(comps) - 1, results)
        winner = comps[results.index(200)]
        row = self.db_exec('SELECT status, companion_id FROM requests WHERE id = ?', (rid,))[0]
        self.assertEqual((row['status'], row['companion_id']), ('helper_accepted', winner.id))

    def test_companion_cannot_hold_two_matches(self):
        comp = self.user('companion')
        r1 = self.request(self.user('requester'))
        r2 = self.request(self.user('requester'))
        self.assertEqual(comp.call('POST', '/api/companion/respond', {'request_id': r1, 'accept': True})[0], 200)
        self.assertEqual(comp.call('POST', '/api/companion/respond', {'request_id': r2, 'accept': True})[0], 409)
        self.assertEqual(self.poll(comp)['incoming'], [], '매칭 중에는 새 요청을 안 보여 줌')

    def test_db_unique_index_blocks_duplicates(self):
        """API를 거치지 않고 DB에 직접 넣어도 중복이 막히는지"""
        req = self.user('requester')
        self.request(req)
        conn = self.db()
        try:
            with self.assertRaises(sqlite3.IntegrityError):
                conn.execute("INSERT INTO requests (requester_id, note, status, created_at) VALUES (?, 'x', 'open', 0)", (req.id,))
        finally:
            conn.close()

    # ------------------------------------------------------------ 요구자 최종 확인
    def test_requester_final_decline(self):
        req, comp = self.user('requester'), self.user('companion')
        rid = self.request(req)
        comp.call('POST', '/api/companion/respond', {'request_id': rid, 'accept': True})
        st, res, _ = req.call('POST', '/api/companion/confirm', {'request_id': rid, 'accept': False})
        self.assertEqual(st, 200)
        self.assertEqual(res['request']['status'], 'closed')
        p = self.poll(comp)
        self.assertIsNone(p['current'])
        self.assertIn('동행 요구자가 거절했습니다.', [n['message'] for n in p['notices']])
        self.assertEqual(self.db_exec('SELECT origin_lat FROM requests WHERE id = ?', (rid,))[0][0], None)
        # 요구자는 다시 요청할 수 있음
        self.request(req)

    def test_requester_final_accept(self):
        req, comp, rid = self.matched_pair()
        self.assertEqual(self.poll(req)['current']['status'], 'confirmed')
        p = self.poll(comp)
        self.assertEqual(p['current']['status'], 'confirmed')
        self.assertIn('confirmed', [n['type'] for n in p['notices']])
        # 확인은 한 번만
        self.assertEqual(req.call('POST', '/api/companion/confirm', {'request_id': rid, 'accept': True})[0], 409)

    def test_only_requester_can_confirm(self):
        req, comp = self.user('requester'), self.user('companion')
        rid = self.request(req)
        comp.call('POST', '/api/companion/respond', {'request_id': rid, 'accept': True})
        self.assertEqual(comp.call('POST', '/api/companion/confirm', {'request_id': rid, 'accept': True})[0], 403)

    # ------------------------------------------------------------ 위치 공유
    def test_location_shared_only_after_confirm_and_only_between_pair(self):
        req, comp = self.user('requester'), self.user('companion')
        rid = self.request(req)
        comp.call('POST', '/api/companion/respond', {'request_id': rid, 'accept': True})
        # 확정 전: 동행자 위치는 저장도 안 되고 요구자에게 보이지도 않음
        st, res, _ = comp.call('POST', '/api/location', {'lat': LIBRARY[0], 'lng': LIBRARY[1]})
        self.assertFalse(res['stored'])
        self.assertIsNone(self.poll(req)['current']['partner_location'])
        self.assertIsNone(self.poll(comp)['current']['partner_location'])
        req.call('POST', '/api/companion/confirm', {'request_id': rid, 'accept': True})
        # 확정 후: 서로의 위치가 보이고, 움직이면 갱신
        self.assertTrue(comp.call('POST', '/api/location', {'lat': LIBRARY[0], 'lng': LIBRARY[1], 'accuracy': 12})[1]['stored'])
        self.assertTrue(req.call('POST', '/api/location', {'lat': BONGWAN[0], 'lng': BONGWAN[1]})[1]['stored'])
        self.assertEqual((self.poll(req)['current']['partner_location']['lat']), LIBRARY[0])
        self.assertEqual((self.poll(comp)['current']['partner_location']['lat']), BONGWAN[0])
        comp.call('POST', '/api/location', {'lat': NEAR[0], 'lng': NEAR[1]})
        self.assertEqual(self.poll(req)['current']['partner_location']['lat'], NEAR[0])
        rows = self.db_exec('SELECT COUNT(*) FROM locations WHERE request_id = ? AND user_id = ?', (rid, comp.id))
        self.assertEqual(rows[0][0], 1, '최신 위치 하나만 보관')
        # 제3자는 볼 수 없고 저장도 안 됨
        outsider = self.user('companion')
        p = self.poll(outsider)
        self.assertNotIn(str(NEAR[0]), json.dumps(p))
        self.assertFalse(outsider.call('POST', '/api/location', {'lat': 1, 'lng': 1})[1]['stored'])

    def test_requester_location_update_before_match(self):
        req, comp = self.user('requester'), self.user('companion')
        rid = self.request(req, pos=None)
        self.assertIsNone(next(i for i in self.poll(comp, LIBRARY)['incoming'] if i['id'] == rid)['distance_m'])
        self.assertTrue(req.call('POST', '/api/location', {'lat': BONGWAN[0], 'lng': BONGWAN[1]})[1]['stored'])
        self.assertIsNotNone(next(i for i in self.poll(comp, LIBRARY)['incoming'] if i['id'] == rid)['distance_m'])

    # ------------------------------------------------------------ 시간 측정·저장·종료
    def test_start_end_duration_saved_and_locations_cleared(self):
        req, comp, rid = self.matched_pair()
        self.assertEqual(req.call('POST', '/api/companion/start', {'request_id': rid})[0], 403, '동행자만 시작')
        self.assertEqual(req.call('POST', '/api/companion/end', {'request_id': rid})[0], 409, '시작 전엔 종료 불가')
        st, res, _ = comp.call('POST', '/api/companion/start', {'request_id': rid})
        self.assertEqual(st, 200)
        started = res['request']['started_at']
        self.assertIsNotNone(started)
        # 새로고침(다시 폴링)해도 시작 시각은 서버 값 그대로
        self.assertEqual(self.poll(comp)['current']['started_at'], started)
        self.assertEqual(self.poll(req)['current']['started_at'], started)
        comp.call('POST', '/api/location', {'lat': LIBRARY[0], 'lng': LIBRARY[1]})
        req.call('POST', '/api/location', {'lat': BONGWAN[0], 'lng': BONGWAN[1]})
        # 2분 5초 걸린 것처럼 시작 시각을 앞당김
        self.db_exec('UPDATE requests SET started_at = started_at - 125 WHERE id = ?', (rid,))
        st, res, _ = comp.call('POST', '/api/companion/end', {'request_id': rid})
        self.assertEqual(st, 200)
        row = self.db_exec('SELECT * FROM requests WHERE id = ?', (rid,))[0]
        self.assertEqual(row['status'], 'done')
        self.assertEqual(row['completed'], 1)
        self.assertEqual((row['requester_id'], row['companion_id']), (req.id, comp.id))
        self.assertGreaterEqual(row['duration_sec'], 125)
        self.assertEqual(row['duration_sec'], row['ended_at'] - row['started_at'])
        # 위치 공유 중단 + 저장된 위치 삭제
        self.assertEqual(self.db_exec('SELECT COUNT(*) FROM locations WHERE request_id = ?', (rid,))[0][0], 0)
        self.assertIsNone(row['origin_lat'])
        p = self.poll(req)
        self.assertIsNone(p['current'])
        self.assertIn('ended', [n['type'] for n in p['notices']], '종료 알림이 상대에게 감')
        self.assertFalse(req.call('POST', '/api/location', {'lat': 1, 'lng': 1})[1]['stored'])
        # 기록과 누적 시간
        for c in (req, comp):
            st, mine, _ = c.call('GET', '/api/companion/mine')
            self.assertEqual(mine['count'], 1)
            self.assertGreaterEqual(mine['total_sec'], 125)
            self.assertEqual(mine['history'][0]['status'], 'done')

    def test_total_time_accumulates(self):
        req, comp = self.user('requester'), self.user('companion')
        for secs in (60, 90):
            rid = self.request(req)
            comp.call('POST', '/api/companion/respond', {'request_id': rid, 'accept': True})
            req.call('POST', '/api/companion/confirm', {'request_id': rid, 'accept': True})
            comp.call('POST', '/api/companion/start', {'request_id': rid})
            self.db_exec('UPDATE requests SET started_at = started_at - ? WHERE id = ?', (secs, rid))
            comp.call('POST', '/api/companion/end', {'request_id': rid})
        mine = comp.call('GET', '/api/companion/mine')[1]
        self.assertEqual(mine['count'], 2)
        self.assertGreaterEqual(mine['total_sec'], 150)

    # ------------------------------------------------------------ 취소·만료
    def test_cancel_by_requester_notifies_companion(self):
        req, comp = self.user('requester'), self.user('companion')
        rid = self.request(req)
        comp.call('POST', '/api/companion/respond', {'request_id': rid, 'accept': True})
        st, res, _ = req.call('POST', '/api/companion/cancel', {'request_id': rid})
        self.assertEqual((st, res['request']['status']), (200, 'cancelled'))
        p = self.poll(comp)
        self.assertIsNone(p['current'])
        self.assertIn('requester_cancelled', [n['type'] for n in p['notices']])

    def test_cancel_by_companion_closes(self):
        req, comp, rid = self.matched_pair()
        st, res, _ = comp.call('POST', '/api/companion/cancel', {'request_id': rid})
        self.assertEqual(res['request']['status'], 'closed')
        self.assertIn('companion_cancelled', [n['type'] for n in self.poll(req)['notices']])

    def test_active_cannot_be_cancelled(self):
        req, comp, rid = self.matched_pair()
        comp.call('POST', '/api/companion/start', {'request_id': rid})
        self.assertEqual(req.call('POST', '/api/companion/cancel', {'request_id': rid})[0], 409)

    def test_request_expires_after_30_minutes(self):
        self.assertEqual(server.REQUEST_TTL, 30 * 60)
        req, comp = self.user('requester'), self.user('companion')
        rid = self.request(req)
        self.db_exec('UPDATE requests SET expires_at = ? WHERE id = ?', (server.now() - 1, rid))
        self.assertNotIn(rid, [i['id'] for i in self.poll(comp)['incoming']])
        p = self.poll(req)
        self.assertIsNone(p['current'])
        self.assertIn('30분 동안 수락되지 않아 닫혔어요.', [n['message'] for n in p['notices']])
        row = self.db_exec('SELECT status, close_reason, origin_lat FROM requests WHERE id = ?', (rid,))[0]
        self.assertEqual((row['status'], row['close_reason'], row['origin_lat']), ('cancelled', 'expired', None))
        self.assertEqual(comp.call('POST', '/api/companion/respond', {'request_id': rid, 'accept': True})[0], 409)

    # ------------------------------------------------------------ 기타
    def test_poll_requires_login(self):
        self.assertEqual(Client(self.base).call('GET', '/api/poll')[0], 401)
        self.assertEqual(Client(self.base).call('POST', '/api/location', {'lat': 1, 'lng': 1})[0], 401)

    def test_facilities(self):
        st, res, _ = Client(self.base).call('GET', '/api/facilities')
        self.assertEqual(st, 200)
        self.assertEqual({l['id'] for l in res['layers']}, {'caution', 'ramp', 'elevator'})

    def test_me_has_profile_complete(self):
        c = self.user('requester', complete=False)
        self.assertFalse(c.call('GET', '/api/me')[1]['user']['profile_complete'])
        c2 = self.user('requester')
        self.assertTrue(c2.call('GET', '/api/me')[1]['user']['profile_complete'])


class MigrationTest(unittest.TestCase):
    """1단계 DB(옛 requests 표)를 2단계로 올려도 데이터가 남는지"""

    OLD_REQUESTS = """CREATE TABLE requests (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        requester_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        companion_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
        origin TEXT NOT NULL, destination TEXT NOT NULL,
        origin_lat REAL, origin_lng REAL, dest_lat REAL, dest_lng REAL, meet_at INTEGER, note TEXT,
        status TEXT NOT NULL DEFAULT 'pending'
            CHECK (status IN ('pending', 'matched', 'in_progress', 'completed', 'cancelled')),
        created_at INTEGER NOT NULL, matched_at INTEGER, started_at INTEGER, ended_at INTEGER, duration_sec INTEGER)"""

    def test_migrates_old_requests_table(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'old.db'
            schema_wo_requests = re.sub(r'CREATE TABLE IF NOT EXISTS requests \(.*?\n\);', '', server.SCHEMA, flags=re.S)
            conn = sqlite3.connect(path)
            conn.executescript(schema_wo_requests)
            conn.execute(self.OLD_REQUESTS)
            conn.execute("INSERT INTO users (id, username, email, name, password_hash, created_at) VALUES (1, 'old_user', 'o@dgu.ac.kr', '옛사람', 'x', 0)")
            conn.execute("INSERT INTO requests (requester_id, origin, destination, note, status, created_at, started_at, ended_at, duration_sec) "
                         "VALUES (1, '본관', '도서관', '옛 요청', 'completed', 10, 20, 80, 60)")
            conn.execute("INSERT INTO notices (user_id, type, message, request_id, created_at) VALUES (1, 't', 'm', 1, 0)")
            conn.commit()
            conn.close()
            old = server.DB_PATH
            try:
                server.init_db(path)
                server.init_db(path)   # 두 번 돌려도 안전
            finally:
                server.init_db(old)
            conn = sqlite3.connect(path)
            try:
                row = conn.execute('SELECT origin, destination, note, status, duration_sec, completed FROM requests').fetchone()
                self.assertEqual(row, ('본관', '도서관', '옛 요청', 'done', 60, 1))
                n = conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchone()[0]
                self.assertEqual(n, 16)
                self.assertEqual(conn.execute('PRAGMA foreign_key_check').fetchall(), [])
                self.assertEqual(conn.execute('SELECT request_id FROM notices').fetchone()[0], 1, '알림의 요청 연결 유지')
                sql = conn.execute("SELECT sql FROM sqlite_master WHERE name='notices'").fetchone()[0]
                self.assertIn('REFERENCES requests(id)', sql, '다른 표의 외래키가 옛 이름으로 바뀌면 안 됨')
            finally:
                conn.close()


import re  # noqa: E402  (MigrationTest에서 사용)

if __name__ == '__main__':
    unittest.main(verbosity=2)
