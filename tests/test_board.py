"""모두로 3단계 테스트: 시설 제보, 관리자 답변, 게시판(작성·검색·좋아요·댓글·삭제).

실행: python -m unittest discover -s tests -v   (moduro 폴더에서)
사용자마다 쿠키 저장소가 따로 있는 Client로 '서로 다른 기기, 다른 계정'을 흉내 낸다.
"""
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

os.environ['MODURO_QUIET'] = '1'
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server  # noqa: E402
from test_moduro import Client  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]


class BoardTest(unittest.TestCase):
    _seq = 0

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.db_path = Path(cls.tmp.name) / 'board.db'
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

    def user(self, nickname=None, admin=False):
        BoardTest._seq += 1
        n = BoardTest._seq
        c = Client(self.base)
        _, r, _ = c.call('POST', '/api/signup/start', {'guardian_phone': '010-1234-5678', 'guardian_consent': True, 'name': f'게시실명{n}', 'email': f'b{n}@dgu.ac.kr'})
        c.call('POST', '/api/signup/complete', {'signup_token': r['signup_token'], 'username': f'board_{n:03d}',
                                                'password': 'abcd1234', 'password_confirm': 'abcd1234'})
        st, me, _ = c.call('POST', '/api/login', {'username': f'board_{n:03d}', 'password': 'abcd1234'})
        self.assertEqual(st, 200)
        c.call('POST', '/api/me/role', {'role': 'requester'})
        c.call('PUT', '/api/me/profile', {'nickname': nickname or f'게시닉{n}', 'department': '불교학부',
                                          'student_id': f'20221{n:05d}', 'birth_year': 2003, 'mbti': 'ISFJ', 'avatar': 2})
        c.id = me['user']['id']
        c.username = f'board_{n:03d}'
        c.real_name = f'게시실명{n}'
        c.student_id = f'20221{n:05d}'
        if admin:
            self.db_exec('UPDATE users SET is_admin = 1 WHERE id = ?', (c.id,))
        return c

    def report(self, c, place='중앙도서관 1층 승강기', category='승강기', description='문이 자주 닫히지 않아요.'):
        return c.call('POST', '/api/reports', {'place': place, 'category': category, 'description': description})

    def write(self, c, payload):
        """글쓰기는 관리자만 가능하므로, 일반 사용자 계정으로 글을 만들어야 하는 테스트는 잠깐 관리자로 올렸다가 되돌린다."""
        was = self.db_exec('SELECT is_admin FROM users WHERE id = ?', (c.id,))[0][0]
        self.db_exec('UPDATE users SET is_admin = 1 WHERE id = ?', (c.id,))
        try:
            return c.call('POST', '/api/posts', payload)
        finally:
            self.db_exec('UPDATE users SET is_admin = ? WHERE id = ?', (was, c.id))

    def post(self, c, title='점심 같이 먹어요', body='학생식당에서 12시에 만나요.'):
        st, res, _ = self.write(c, {'title': title, 'body': body})
        self.assertEqual(st, 201, res)
        return res['post']

    # ------------------------------------------------------------ 보호자 전화번호 · 관리자 계정
    def test_guardian_phone_required_normalized_and_private(self):
        n = BoardTest._seq = BoardTest._seq + 1
        c = Client(self.base)
        for bad in (None, '', '   ', 'abc', '12-34', '0101234', '99999999999'):
            body = {'name': '보호자시험', 'email': f'g{n}@dgu.ac.kr', 'guardian_consent': True, **({'guardian_phone': bad} if bad is not None else {})}
            st, res, _ = c.call('POST', '/api/signup/start', body)
            self.assertEqual((st, res.get('field')), (400, 'guardian_phone'), bad)
        # 수집 목적에 동의하지 않으면(안 보냄·false·문자열) 가입 불가
        for consent in (None, False, 'true', 1):
            body = {'name': '보호자시험', 'email': f'g{n}@dgu.ac.kr', 'guardian_phone': '010-1234-5678', **({'guardian_consent': consent} if consent is not None else {})}
            st, res, _ = c.call('POST', '/api/signup/start', body)
            self.assertEqual((st, res.get('field')), (400, 'guardian_consent'), consent)
        for raw, want in (('01012345678', '010-1234-5678'), ('010 9876 5432', '010-9876-5432'), ('02-123-4567', '02-123-4567'),
                          ('+82 10-1111-2222', '010-1111-2222')):
            n = BoardTest._seq = BoardTest._seq + 1
            _, r, _ = c.call('POST', '/api/signup/start', {'name': '보호자시험', 'email': f'g{n}@dgu.ac.kr', 'guardian_phone': raw, 'guardian_consent': True})
            c.call('POST', '/api/signup/complete', {'signup_token': r['signup_token'], 'username': f'guard_{n:03d}',
                                                    'password': 'abcd1234', 'password_confirm': 'abcd1234'})
            self.assertEqual(self.db_exec('SELECT guardian_phone FROM users WHERE username = ?', (f'guard_{n:03d}',))[0][0], want, raw)
        # 본인 정보에는 있고, 다른 사람이 보는 목록·프로필에는 안 나감
        c.call('POST', '/api/login', {'username': f'guard_{n:03d}', 'password': 'abcd1234'})
        self.assertEqual(c.call('GET', '/api/me')[1]['user']['guardian_phone'], '010-1111-2222')
        other = self.user()
        self.assertNotIn('guardian', json.dumps(other.call('GET', '/api/posts')[1]) + json.dumps(other.call('GET', '/api/reports')[1]))

    def test_existing_member_without_guardian_phone_can_still_log_in(self):
        """보호자 전화번호가 생기기 전에 가입한 사람(값이 비어 있음)도 로그인·이용이 그대로 됨"""
        c = self.user()
        self.db_exec('UPDATE users SET guardian_phone = NULL WHERE id = ?', (c.id,))
        c2 = Client(self.base)
        st, me, _ = c2.call('POST', '/api/login', {'username': c.username, 'password': 'abcd1234'})
        self.assertEqual(st, 200, me)
        self.assertIsNone(me['user']['guardian_phone'])
        self.assertEqual(c2.call('GET', '/api/me')[0], 200)
        self.assertEqual(c2.call('GET', '/api/posts')[0], 200)

    def test_seed_admin_cli_creates_working_admin(self):
        env = {**os.environ, 'MODURO_DB': str(self.db_path), 'PYTHONIOENCODING': 'utf-8'}
        out = subprocess.run([sys.executable, '-I', str(ROOT / 'server.py'), 'seed-admin', 'seedadmin', 'adminadmin'],
                             env=env, capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(out.returncode, 0, out.stderr)
        c = Client(self.base)
        st, me, _ = c.call('POST', '/api/login', {'username': 'seedadmin', 'password': 'adminadmin'})
        self.assertEqual((st, me['user']['is_admin']), (200, True))
        self.assertEqual(c.call('POST', '/api/posts', {'category': '공지사항', 'title': '관리자 공지', 'body': '내용'})[0], 201)
        self.assertEqual(c.call('GET', '/api/admin/reports')[0], 200)
        self.assertEqual(subprocess.run([sys.executable, '-I', str(ROOT / 'server.py'), 'seed-admin', 'x'], env=env,
                                        capture_output=True).returncode, 2)

    # ------------------------------------------------------------ 게시판 카테고리
    def test_post_categories(self):
        c, admin = self.user(), self.user(admin=True)
        # 일반 사용자: 자유게시판는 가능(카테고리를 안 보내도 자유게시판), 공지사항·이벤트는 서버가 막음(403)하고 DB에도 안 남음
        for payload in ({'category': '자유게시판', 'title': '벚꽃길 걷기', 'body': '졸업 전에 꼭'}, {'title': '기본값', 'body': '카테고리 없음'}):
            st, res, _ = c.call('POST', '/api/posts', payload)
            self.assertEqual((st, res['post']['category']), (201, '자유게시판'))
        before = self.db_exec('SELECT COUNT(*) FROM posts')[0][0]
        for cat in ('공지사항', '이벤트'):
            self.assertEqual(c.call('POST', '/api/posts', {'category': cat, 'title': 'x', 'body': 'y'})[0], 403, cat)
        self.assertEqual(self.db_exec('SELECT COUNT(*) FROM posts')[0][0], before)
        # 관리자는 세 카테고리 모두 가능
        for cat in ('공지사항', '이벤트', '자유게시판'):
            st, res, _ = admin.call('POST', '/api/posts', {'category': cat, 'title': f'{cat} 글', 'body': '내용'})
            self.assertEqual((st, res['post']['category']), (201, cat))
        # 잘못된 카테고리는 400, 카테고리를 안 보내면 자유게시판(이전 방식 호환)
        self.assertEqual(admin.call('POST', '/api/posts', {'category': '자유', 'title': 'x', 'body': 'y'})[0], 400)
        self.assertEqual(admin.call('POST', '/api/posts', {'category': 5, 'title': 'x', 'body': 'y'})[0], 400)

    def test_post_list_filter_and_notice_first(self):
        c, admin = self.user(), self.user(admin=True)
        self.write(c, {'category': '자유게시판', 'title': 'cat-필터-버킷', 'body': '필터시험'})
        admin.call('POST', '/api/posts', {'category': '이벤트', 'title': 'cat-필터-이벤트', 'body': '필터시험'})
        admin.call('POST', '/api/posts', {'category': '공지사항', 'title': 'cat-필터-공지', 'body': '필터시험'})
        self.write(c, {'category': '자유게시판', 'title': 'cat-필터-버킷2', 'body': '필터시험'})
        _, res, _ = c.call('GET', '/api/posts?q=' + urllib_quote('필터시험'))
        titles = [p['title'] for p in res['posts']]
        self.assertEqual(titles[0], 'cat-필터-공지', '공지사항은 전체 목록 맨 위')
        self.assertEqual(titles[1:], ['cat-필터-버킷2', 'cat-필터-이벤트', 'cat-필터-버킷'])
        for cat, want in (('자유게시판', ['cat-필터-버킷2', 'cat-필터-버킷']), ('이벤트', ['cat-필터-이벤트']), ('공지사항', ['cat-필터-공지'])):
            _, res, _ = c.call('GET', '/api/posts?q=' + urllib_quote('필터시험') + '&category=' + urllib_quote(cat))
            self.assertEqual([p['title'] for p in res['posts']], want, cat)
            self.assertTrue(all(p['category'] == cat for p in res['posts']))
        self.assertEqual(c.call('GET', '/api/posts?category=' + urllib_quote('자유'))[0], 400)
        self.assertEqual(c.call('GET', '/api/posts?category=%27%20OR%201%3D1')[0], 400)       # 끼워 넣기 시도도 막힘

    def test_old_posts_without_category_show_as_bucketlist(self):
        c = self.user()
        self.db_exec("INSERT INTO posts (user_id, category, title, body, created_at) VALUES (?, NULL, '예전글-카테고리없음', '본문', ?)",
                     (c.id, int(time.time())))
        _, res, _ = c.call('GET', '/api/posts?q=' + urllib_quote('예전글-카테고리없음') + '&category=' + urllib_quote('자유게시판'))
        self.assertEqual([p['category'] for p in res['posts']], ['자유게시판'])
        _, res, _ = c.call('GET', '/api/posts?q=' + urllib_quote('예전글-카테고리없음') + '&category=' + urllib_quote('공지사항'))
        self.assertEqual(res['posts'], [])

    # ------------------------------------------------------------ 시설 제보
    def test_report_requires_login(self):
        anon = Client(self.base)
        self.assertEqual(anon.call('GET', '/api/reports')[0], 401)
        self.assertEqual(anon.call('POST', '/api/reports', {'place': 'a', 'category': '기타', 'description': 'b'})[0], 401)
        self.assertEqual(anon.call('GET', '/api/admin/reports')[0], 401)

    def test_report_saved_to_db_and_listed_newest_first(self):
        c = self.user()
        st, res, _ = self.report(c, place='공학관 앞', category='통행 장애물', description='공사 자재가 길을 막고 있어요.\n두 번째 줄')
        self.assertEqual(st, 201, res)
        self.assertEqual(res['report']['status'], 'received')
        self.assertIsNone(res['report']['answer'])
        first_id = res['report']['id']
        # DB에 실제로 저장됐는지 직접 확인
        row = self.db_exec('SELECT user_id, category, location_text, description FROM reports WHERE id = ?', (first_id,))[0]
        self.assertEqual(row, (c.id, '통행 장애물', '공학관 앞', '공사 자재가 길을 막고 있어요.\n두 번째 줄'))
        second_id = self.report(c, place='신공학관 화장실', category='장애인 화장실')[1]['report']['id']
        lst = c.call('GET', '/api/reports')[1]['reports']
        self.assertEqual([r['id'] for r in lst][:2], [second_id, first_id], '방금 쓴 제보가 맨 위')
        self.assertIn('\n', lst[1]['description'], '줄바꿈이 보존됨')

    def test_report_validation(self):
        c = self.user()
        bad = [({'place': '', 'category': '기타', 'description': 'x'}, 'place'),
               ({'place': '   ', 'category': '기타', 'description': 'x'}, 'place'),
               ({'place': '장소', 'category': '', 'description': 'x'}, 'category'),
               ({'place': '장소', 'category': '없는유형', 'description': 'x'}, 'category'),
               ({'place': '장소', 'category': '기타', 'description': '  \n '}, 'description'),
               ({'place': '장소', 'category': '기타', 'description': 'x' * 2001}, 'description'),
               ({'place': '장' * 61, 'category': '기타', 'description': 'x'}, 'place')]
        for body, field in bad:
            st, res, _ = c.call('POST', '/api/reports', body)
            self.assertEqual((st, res.get('field')), (400, field), body)
        for cat in server.REPORT_CATEGORIES:
            self.assertEqual(self.report(c, category=cat)[0], 201, cat)
        self.assertEqual(server.REPORT_CATEGORIES, ('계단 혹은 경사로', '승강기', '장애인 화장실', '통행 장애물', '기타'))

    def test_only_my_reports_visible(self):
        a, b = self.user(), self.user()
        ra = self.report(a, place='A의 제보 장소')[1]['report']
        self.report(b, place='B의 제보 장소')
        mine_a = [r['place'] for r in a.call('GET', '/api/reports')[1]['reports']]
        mine_b = [r['place'] for r in b.call('GET', '/api/reports')[1]['reports']]
        self.assertIn('A의 제보 장소', mine_a)
        self.assertNotIn('B의 제보 장소', mine_a)
        self.assertNotIn('A의 제보 장소', mine_b)
        # 남의 제보를 번호로 직접 열어 봐도 못 봄
        self.assertEqual(b.call('GET', f'/api/reports/{ra["id"]}')[0], 404)
        self.assertEqual(a.call('GET', f'/api/reports/{ra["id"]}')[0], 200)

    def test_admin_panel_requires_admin(self):
        normal = self.user()
        rid = self.report(normal)[1]['report']['id']
        self.assertFalse(normal.call('GET', '/api/me')[1]['user']['is_admin'])
        self.assertEqual(normal.call('GET', '/api/admin/reports')[0], 403)
        st, res, _ = normal.call('POST', '/api/admin/answer', {'report_id': rid, 'answer': '내가 답변'})
        self.assertEqual(st, 403)
        self.assertIsNone(self.db_exec('SELECT answer FROM reports WHERE id = ?', (rid,))[0][0], '일반 사용자는 답변을 못 씀')

    def test_admin_sees_all_and_answers(self):
        admin = self.user(admin=True)
        a, b = self.user(nickname='제보자가'), self.user(nickname='제보자나')
        ra = self.report(a, place='가 장소')[1]['report']
        rb = self.report(b, place='나 장소')[1]['report']
        self.assertTrue(admin.call('GET', '/api/me')[1]['user']['is_admin'])
        lst = admin.call('GET', '/api/admin/reports')[1]['reports']
        by_id = {r['id']: r for r in lst}
        self.assertIn(ra['id'], by_id)
        self.assertIn(rb['id'], by_id)
        self.assertEqual(by_id[ra['id']]['author'], '제보자가')
        raw = json.dumps(lst, ensure_ascii=False)
        self.assertNotIn(a.real_name, raw, '관리자에게도 실명은 안 보임')
        self.assertNotIn(a.student_id, raw)
        # 답변 전: 제보자 목록에 답변이 없음
        self.assertIsNone(a.call('GET', '/api/reports')[1]['reports'][0]['answer'])
        # 답변
        st, res, _ = admin.call('POST', '/api/admin/answer', {'report_id': ra['id'], 'answer': '다음 주에 수리할게요.'})
        self.assertEqual(st, 200, res)
        mine = {r['id']: r for r in a.call('GET', '/api/reports')[1]['reports']}
        self.assertEqual(mine[ra['id']]['answer'], '다음 주에 수리할게요.')
        self.assertEqual(mine[ra['id']]['status'], 'resolved')
        self.assertTrue(mine[ra['id']]['answered_at'])
        # 다른 사람의 제보는 그대로 미답변
        self.assertIsNone(b.call('GET', '/api/reports')[1]['reports'][0]['answer'])
        # 답변 안 한 제보가 관리자 목록 위쪽
        lst = admin.call('GET', '/api/admin/reports')[1]['reports']
        ids = [r['id'] for r in lst]
        self.assertLess(ids.index(rb['id']), ids.index(ra['id']))
        # 제보자에게 알림이 감
        notes = a.call('GET', '/api/poll')[1]['notices']
        self.assertIn('report_answered', [n['type'] for n in notes])
        # 답변 수정, 잘못된 값
        self.assertEqual(admin.call('POST', '/api/admin/answer', {'report_id': ra['id'], 'answer': '수리 완료했어요.'})[0], 200)
        self.assertEqual(admin.call('POST', '/api/admin/answer', {'report_id': ra['id'], 'answer': '  '})[0], 400)
        self.assertEqual(admin.call('POST', '/api/admin/answer', {'report_id': 999999, 'answer': '네'})[0], 404)
        self.assertEqual(admin.call('POST', '/api/admin/answer', {'report_id': 'x', 'answer': '네'})[0], 400)

    def test_make_admin_command(self):
        c = self.user()
        env = dict(os.environ, MODURO_DB=str(self.db_path), PYTHONIOENCODING='utf-8')
        run = lambda *a: subprocess.run([sys.executable, '-I', str(ROOT / 'server.py'), *a], cwd=ROOT, env=env,
                                        capture_output=True, timeout=60)
        self.assertFalse(c.call('GET', '/api/me')[1]['user']['is_admin'])
        out = run('make-admin', c.username)
        self.assertEqual(out.returncode, 0, out.stderr.decode('utf-8', 'replace'))
        self.assertTrue(c.call('GET', '/api/me')[1]['user']['is_admin'], '명령 한 줄로 관리자가 됨(이미 로그인한 세션도 반영)')
        self.assertEqual(c.call('GET', '/api/admin/reports')[0], 200)
        # 없는 아이디, 인자 없음
        self.assertEqual(run('make-admin', 'no_such_user_zz').returncode, 1)
        self.assertEqual(run('make-admin').returncode, 2)
        # 되돌리기
        self.assertEqual(run('remove-admin', c.username).returncode, 0)
        self.assertEqual(c.call('GET', '/api/admin/reports')[0], 403)

    def test_old_db_gets_is_admin_column(self):
        """1·2단계 DB(users에 is_admin이 없음)도 서버를 켜면 열이 추가되고 데이터가 남는다"""
        path = Path(self.tmp.name) / 'old.db'
        conn = sqlite3.connect(path)
        conn.executescript("""CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE COLLATE NOCASE,
            email TEXT NOT NULL UNIQUE COLLATE NOCASE, name TEXT NOT NULL, password_hash TEXT NOT NULL,
            role TEXT CHECK (role IN ('requester', 'companion')), created_at INTEGER NOT NULL, role_set_at INTEGER);
            INSERT INTO users (username, email, name, password_hash, created_at) VALUES ('old_user', 'o@dgu.ac.kr', '옛', 'x', 1);""")
        conn.commit()
        conn.close()
        server.init_db(path)
        conn = sqlite3.connect(path)
        try:
            self.assertEqual(conn.execute('SELECT username, is_admin FROM users').fetchall(), [('old_user', 0)])
        finally:
            conn.close()
        server.init_db(self.db_path)            # 원래 테스트 DB로 되돌림
        server.close_all_connections()

    # ------------------------------------------------------------ 게시판
    def test_board_requires_login(self):
        anon = Client(self.base)
        self.assertEqual(anon.call('GET', '/api/posts')[0], 401)
        self.assertEqual(anon.call('POST', '/api/posts', {'title': 'a', 'body': 'b'})[0], 401)
        self.assertEqual(anon.call('GET', '/api/posts/1')[0], 401)
        self.assertEqual(anon.call('POST', '/api/posts/1/like', {})[0], 401)
        self.assertEqual(anon.call('DELETE', '/api/posts/1')[0], 401)

    def test_post_validation_needs_nonblank_title_and_body(self):
        c = self.user()
        for body in ({'title': '', 'body': '내용'}, {'title': '   ', 'body': '내용'}, {'title': '제목', 'body': ''},
                     {'title': '제목', 'body': ' \n\t '}, {'title': '제목'}, {'body': '내용'}, {'title': 5, 'body': '내용'},
                     {'title': 'ㅁ' * 101, 'body': '내용'}, {'title': '제목', 'body': 'ㅁ' * 3001}):
            self.assertEqual(c.call('POST', '/api/posts', body)[0], 400, body)
        # 한 글자씩만 있어도 됨
        st, res, _ = self.write(c, {'title': '가', 'body': ' 나 '})
        self.assertEqual(st, 201, res)

    def test_post_saved_and_visible_to_others_newest_first(self):
        a, b = self.user(nickname='글쓴이'), self.user(nickname='구경꾼')
        p1 = self.post(a, '첫 글', '내용 하나')
        p2 = self.post(a, '둘째 글', '내용 둘\n줄바꿈')
        row = self.db_exec('SELECT user_id, title, body FROM posts WHERE id = ?', (p2['id'],))[0]
        self.assertEqual(row, (a.id, '둘째 글', '내용 둘\n줄바꿈'))
        cat = '?category=' + urllib_quote('자유게시판')      # 공지사항은 전체 목록 맨 위에 고정되므로 일반 글만 보고 최신순을 확인
        lst = b.call('GET', '/api/posts' + cat)[1]['posts']
        ids = [p['id'] for p in lst]
        self.assertEqual(ids[:2], [p2['id'], p1['id']], '최신순, 방금 쓴 글이 맨 위')
        self.assertEqual(lst[0]['author']['nickname'], '글쓴이')
        self.assertFalse(lst[0]['mine'])
        self.assertTrue(a.call('GET', '/api/posts' + cat)[1]['posts'][0]['mine'])
        raw = json.dumps(lst, ensure_ascii=False)
        self.assertNotIn(a.real_name, raw, '게시판에도 실명·학번이 나가지 않음')
        self.assertNotIn(a.student_id, raw)
        self.assertNotIn(a.username, raw)

    def test_post_detail_fields(self):
        a, b = self.user(nickname='상세글쓴이'), self.user()
        p = self.post(a, '상세 제목', '상세 내용')
        d = b.call('GET', f'/api/posts/{p["id"]}')[1]['post']
        self.assertEqual((d['title'], d['body'], d['author']['nickname']), ('상세 제목', '상세 내용', '상세글쓴이'))
        self.assertTrue(d['created_at'])
        self.assertEqual((d['like_count'], d['liked'], d['comments'], d['mine']), (0, False, [], False))
        self.assertEqual(b.call('GET', '/api/posts/999999')[0], 404)

    def test_search_title_and_body(self):
        c = self.user()
        t = self.post(c, '휠체어 경사로 후기', '본관 뒤쪽이 편했어요')
        b = self.post(c, '맛집', '학생식당 엘리베이터 근처가 좋아요 (50%할인)')
        x = self.post(c, '밑줄_테스트', '와일드카드 확인')
        ids = lambda q: [p['id'] for p in c.call('GET', '/api/posts?q=' + urllib_quote(q))[1]['posts']]
        self.assertEqual(ids('경사로'), [t['id']], '제목에서 검색')
        self.assertEqual(ids('엘리베이터'), [b['id']], '내용에서 검색')
        self.assertEqual(ids('50%'), [b['id']], '% 문자는 그대로 검색')
        self.assertEqual(ids('_테스트'), [x['id']])
        self.assertEqual(ids('없는검색어zzqq'), [])
        self.assertGreaterEqual(len(ids('')), 3, '빈 검색은 전체')
        self.assertGreaterEqual(len(ids('   ')), 3)
        self.assertEqual(ids("' OR 1=1 --"), [], 'SQL 주입이 안 통함')
        self.assertEqual(ids('%'), [b['id']], '% 한 글자는 와일드카드가 아니라 글자로 취급')

    def test_like_toggle_and_visible_to_others(self):
        a, b, c = self.user(), self.user(), self.user()
        p = self.post(a)
        url = f'/api/posts/{p["id"]}/like'
        st, r, _ = b.call('POST', url, {})
        self.assertEqual((st, r['liked'], r['like_count']), (200, True, 1))
        self.assertEqual(self.db_exec('SELECT COUNT(*) FROM likes WHERE post_id = ?', (p['id'],))[0][0], 1, 'DB 저장')
        r = c.call('POST', url, {})[1]
        self.assertEqual(r['like_count'], 2)
        # 다른 사람 화면(a)에서도 숫자가 바뀜
        d = a.call('GET', f'/api/posts/{p["id"]}')[1]['post']
        self.assertEqual((d['like_count'], d['liked']), (2, False))
        self.assertTrue(b.call('GET', f'/api/posts/{p["id"]}')[1]['post']['liked'])
        listed = [x for x in a.call('GET', '/api/posts')[1]['posts'] if x['id'] == p['id']][0]
        self.assertEqual(listed['like_count'], 2)
        # 다시 누르면 취소 (한 사람이 두 번 누를 수 없음)
        r = b.call('POST', url, {})[1]
        self.assertEqual((r['liked'], r['like_count']), (False, 1))
        r = b.call('POST', url, {})[1]
        self.assertEqual((r['liked'], r['like_count']), (True, 2))
        self.assertEqual(self.db_exec('SELECT COUNT(*) FROM likes WHERE post_id = ? AND user_id = ?', (p['id'], b.id))[0][0], 1)
        self.assertEqual(b.call('POST', '/api/posts/999999/like', {})[0], 404)

    def test_like_twice_concurrently_never_double_counts(self):
        a, b = self.user(), self.user()
        p = self.post(a)
        res = []
        ts = [threading.Thread(target=lambda: res.append(b.call('POST', f'/api/posts/{p["id"]}/like', {})[0])) for _ in range(8)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertTrue(all(s == 200 for s in res), res)
        n = self.db_exec('SELECT COUNT(*) FROM likes WHERE post_id = ? AND user_id = ?', (p['id'], b.id))[0][0]
        self.assertIn(n, (0, 1))

    def test_comments_saved_and_visible_to_others(self):
        a, b = self.user(nickname='글쓴이다'), self.user(nickname='댓글러')
        p = self.post(a)
        st, res, _ = b.call('POST', f'/api/posts/{p["id"]}/comments', {'body': '좋은 정보 고마워요\n정말요'})
        self.assertEqual(st, 201, res)
        self.assertEqual(self.db_exec('SELECT user_id, body FROM comments WHERE post_id = ?', (p['id'],)),
                         [(b.id, '좋은 정보 고마워요\n정말요')], 'DB 저장')
        d = a.call('GET', f'/api/posts/{p["id"]}')[1]['post']
        self.assertEqual(len(d['comments']), 1)
        self.assertEqual(d['comments'][0]['author']['nickname'], '댓글러')
        self.assertEqual(d['comments'][0]['body'], '좋은 정보 고마워요\n정말요')
        self.assertFalse(d['comments'][0]['mine'])
        self.assertEqual(a.call('POST', f'/api/posts/{p["id"]}/comments', {'body': '답글이에요'})[0], 201)
        d = b.call('GET', f'/api/posts/{p["id"]}')[1]['post']
        self.assertEqual([c['body'] for c in d['comments']], ['좋은 정보 고마워요\n정말요', '답글이에요'], '오래된 순')
        listed = [x for x in a.call('GET', '/api/posts')[1]['posts'] if x['id'] == p['id']][0]
        self.assertEqual(listed['comment_count'], 2)
        # 빈 댓글·너무 긴 댓글·없는 글
        for body in ('', '   ', None, 'ㅁ' * 501):
            self.assertEqual(b.call('POST', f'/api/posts/{p["id"]}/comments', {'body': body})[0], 400, body)
        self.assertEqual(b.call('POST', '/api/posts/999999/comments', {'body': '안녕'})[0], 404)

    def test_only_author_can_delete(self):
        a, b = self.user(), self.user()
        p = self.post(a)
        b.call('POST', f'/api/posts/{p["id"]}/like', {})
        b.call('POST', f'/api/posts/{p["id"]}/comments', {'body': '댓글'})
        # 남의 글: 서버가 거부하고 아무것도 지워지지 않음
        st, res, _ = b.call('DELETE', f'/api/posts/{p["id"]}')
        self.assertEqual(st, 403, res)
        self.assertEqual(self.db_exec('SELECT COUNT(*) FROM posts WHERE id = ?', (p['id'],))[0][0], 1)
        # 관리자도 게시글은 못 지움 (작성자만)
        admin = self.user(admin=True)
        self.assertEqual(admin.call('DELETE', f'/api/posts/{p["id"]}')[0], 403)
        # 작성자는 지울 수 있고 좋아요·댓글도 함께 정리
        self.assertEqual(a.call('DELETE', f'/api/posts/{p["id"]}')[0], 200)
        self.assertEqual(self.db_exec('SELECT COUNT(*) FROM posts WHERE id = ?', (p['id'],))[0][0], 0)
        self.assertEqual(self.db_exec('SELECT COUNT(*) FROM likes WHERE post_id = ?', (p['id'],))[0][0], 0)
        self.assertEqual(self.db_exec('SELECT COUNT(*) FROM comments WHERE post_id = ?', (p['id'],))[0][0], 0)
        self.assertEqual(a.call('GET', f'/api/posts/{p["id"]}')[0], 404)
        self.assertEqual(a.call('DELETE', f'/api/posts/{p["id"]}')[0], 404)
        self.assertNotIn(p['id'], [x['id'] for x in b.call('GET', '/api/posts')[1]['posts']])

    def test_html_in_posts_is_stored_as_text(self):
        c = self.user()
        p = self.post(c, '<script>alert(1)</script>', '<img src=x onerror=alert(1)>')
        d = c.call('GET', f'/api/posts/{p["id"]}')[1]['post']
        self.assertEqual(d['title'], '<script>alert(1)</script>')   # 화면에서는 textContent/esc로만 그려짐

    def test_stage1_and_2_tables_still_12(self):
        names = [r[0] for r in self.db_exec("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        self.assertEqual(len(names), 16)      # 기본 12 + SOS 2 + 자유게시판 2


def urllib_quote(s):
    from urllib.parse import quote
    return quote(s, safe='')


if __name__ == '__main__':
    unittest.main()
