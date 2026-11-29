import argparse

from src.services.api import app
from src.services.desktop import configure_logging, run_desktop


def main():
    parser = argparse.ArgumentParser(description="TickLab Windows 指令仿真工作台")
    parser.add_argument("--debug", action="store_true", help="打开 WebView2 开发工具")
    parser.add_argument("--self-test", metavar="REPORT", help="运行桌面发布自检并将结果写入 JSON")
    args = parser.parse_args()
    configure_logging()
    return run_desktop(app, debug=args.debug, self_test=args.self_test)


if __name__ == "__main__":
    raise SystemExit(main())
