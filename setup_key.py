"""API 키를 한 번 입력해 저장하는 안내용 도구.

사용:  python setup_key.py                  (기본: OPENROUTER_API_KEY)
       python setup_key.py ANTHROPIC_API_KEY
       python setup_key.py --delete         저장해 둔 키 지우기
       python setup_key.py --status         키가 있는지만 확인 (값은 보여 주지 않음)

- Windows: 입력한 키를 이 PC의 내 계정으로만 풀 수 있게 암호화해서 저장해요. 프로젝트 폴더 밖이라 저장소에 올라가지 않아요.
- Windows가 아니거나 Render 같은 서버: 파일에 저장하지 않고, 환경변수로 설정하는 방법만 알려 줘요.
- 키 값은 화면에 보이지 않게 입력받고, 어디에도 출력하거나 기록하지 않아요.
"""
import getpass
import sys

import keystore


def say(msg: str):
    print(msg)


def main(argv: list[str]) -> int:
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    except (AttributeError, ValueError):
        pass
    flags = [a for a in argv if a.startswith('--')]
    names = [a for a in argv if not a.startswith('--')]
    name = names[0] if names else 'OPENROUTER_API_KEY'
    try:
        keystore.key_path(name)
    except ValueError as e:
        say(str(e))
        return 2

    if '--status' in flags:
        src = keystore.source(name)
        say(f'{name}: ' + {'env': '환경변수로 설정돼 있어요.', 'windows': '이 PC에 암호화되어 저장돼 있어요.', 'dotenv': '.env 파일에 설정돼 있어요.'}.get(src, '설정돼 있지 않아요.'))
        return 0 if src else 1

    if '--delete' in flags:
        say('저장해 둔 키를 지웠어요.' if keystore.delete_key(name) else '지울 키가 없어요. (환경변수는 직접 지워야 해요.)')
        return 0

    if not keystore.IS_WINDOWS:
        say('이 환경에서는 키를 파일에 저장하지 않아요. 환경변수로 설정해 주세요:')
        say(f'  export {name}="발급받은 키"        (리눅스·맥, 서버를 켜는 터미널에서)')
        say(f'  Render: 대시보드 > Environment 에서 {name} 추가 (render.yaml에는 값을 쓰지 않아요)')
        return 0

    say(f'{name} 를 입력해 주세요. (입력해도 화면에 보이지 않아요. 비워 두면 취소)')
    value = getpass.getpass('키: ')
    if not value.strip():
        say('취소했어요.')
        return 1
    try:
        path = keystore.save_key(name, value)
    except (ValueError, OSError) as e:
        say(f'저장하지 못했어요: {e}')
        return 1
    finally:
        value = ''
    say(f'저장했어요. (파일: {path})')
    say('이제 서버를 다시 켜면 AI 안내가 외부 AI와 연결돼요. 환경변수가 있으면 환경변수가 먼저 쓰여요.')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
