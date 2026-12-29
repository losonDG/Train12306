#!/usr/bin/env python3
"""12306 自动抢票系统 — 桌面版入口

Usage:
    python main.py              # 启动 GUI
    python main.py --cli        # 命令行模式 (用于无GUI服务器)

Requirements:
    Python >= 3.11
    pip install -r requirements.txt
"""

import sys
import os

# Ensure project root is in path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def run_gui():
    """Launch the PySide6 GUI application."""
    from PySide6.QtWidgets import QApplication

    from gui.main_window import MainWindow
    from gui.app_icon import load_app_icon
    from gui.appearance import apply_appearance_theme
    from config.settings import settings

    app = QApplication(sys.argv)
    app.setApplicationName("Train12306")
    app.setApplicationVersion("1.0.0")
    app.setOrganizationName("12306TicketBot")
    app.setWindowIcon(load_app_icon())

    # Qt 6 enables high-DPI scaling automatically. Keep the macOS native style.
    apply_appearance_theme(settings.gui_theme)

    window = MainWindow()
    window.show()

    sys.exit(app.exec())


def run_cli():
    """Command-line interface for headless/server operation."""
    import argparse
    from datetime import datetime

    parser = argparse.ArgumentParser(description="12306 自动抢票 — 命令行模式")
    parser.add_argument("--from", dest="from_station", required=True, help="出发站名")
    parser.add_argument("--to", dest="to_station", required=True, help="到达站名")
    parser.add_argument("--date", required=True, help="出发日期 YYYY-MM-DD")
    parser.add_argument("--train", default="", help="车次过滤 (如 G*)")
    parser.add_argument("--seats", default="二等座,一等座", help="席别 (逗号分隔)")
    parser.add_argument("--passenger", action="append", dest="passengers",
                        help="乘客姓名 (可多次指定)")
    parser.add_argument("--interval", type=float, default=1.0, help="查询间隔(秒)")

    args = parser.parse_args()

    from core.booking.booking_engine import TaskConfig, BookingEngine
    from core.monitor.ticket_monitor import TicketMonitor
    from utils.station_parser import StationParser
    from utils.logger import setup_logging

    setup_logging()

    station = StationParser()
    station.load()

    config = TaskConfig(
        task_id="cli-001",
        task_name="CLI Task",
        from_station=getattr(args, 'from_station'),
        to_station=getattr(args, 'to_station'),
        date_start=args.date,
        date_end=args.date,
        seat_types=[s.strip() for s in args.seats.split(",")],
        train_filter=args.train,
        passengers=args.passengers or [],
        auto_book=True,
        query_interval=args.interval,
    )

    monitor = TicketMonitor(station)
    monitor.add_task(config)

    print(f"🚄 抢票任务已启动: {config.from_station} → {config.to_station} ({config.date_start})")
    print(f"   席别: {', '.join(config.seat_types)}")
    print(f"   查询间隔: {config.query_interval}秒")
    print(f"   按 Ctrl+C 停止...")

    try:
        import time
        while True:
            time.sleep(1)
            states = monitor.get_all_task_states()
            for tid, info in states.items():
                if info["state"] in ("COMPLETED", "FAILED"):
                    print(f"\n任务结束: {info['state']}")
                    print(f"查询次数: {info['query_count']}, 命中: {info['match_count']}")
                    monitor.stop_all()
                    return
    except KeyboardInterrupt:
        print("\n用户中断")
        monitor.stop_all()


if __name__ == "__main__":
    if "--cli" in sys.argv:
        sys.argv.remove("--cli")
        run_cli()
    else:
        run_gui()
