"""개발 서버 실행: python run.py [포트]  (기본 127.0.0.1:8000, 데이터는 app/data/submate.db)"""

import sys
from pathlib import Path

from submate.server import create_server

DATA_DIR = Path(__file__).resolve().parent / "data"


def main() -> None:
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    DATA_DIR.mkdir(exist_ok=True)
    server = create_server(str(DATA_DIR / "submate.db"), "127.0.0.1", port, demo_mode=True)
    print(f"등골이 휜다 실행 중: http://127.0.0.1:{port}  (종료: Ctrl+C)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
