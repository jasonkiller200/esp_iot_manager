"""
清理資料庫腳本（僅限開發/測試環境；正式環境拒絕執行以防誤刪）
"""

import os
import sys

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from app import create_app, db
from app.models.device import Device
from app.models.datastream import DataStream, DataPoint, HourlyAggregate
from app.models.command import DeviceCommand


def _guard_production():
    if os.getenv("FLASK_ENV", "production") == "production" and "--force-production" not in sys.argv:
        print("拒絕執行：FLASK_ENV=production 禁止直接清空資料庫。")
        sys.exit(1)


def clear_all_data():
    _guard_production()
    app = create_app(start_mqtt=False)
    with app.app_context():
        device_count = Device.query.count()
        datastream_count = DataStream.query.count()
        datapoint_count = DataPoint.query.count()
        hourly_count = HourlyAggregate.query.count()
        cmd_count = DeviceCommand.query.count()

        print(
            f"清理前統計: devices={device_count}, streams={datastream_count}, "
            f"points={datapoint_count}, hourly={hourly_count}, commands={cmd_count}"
        )
        confirm = input("確定要清除所有設備與歷史資料嗎？(yes/no): ")
        if confirm.lower() != "yes":
            print("已取消")
            return

        DeviceCommand.query.delete()
        DataPoint.query.delete()
        HourlyAggregate.query.delete()
        DataStream.query.delete()
        Device.query.delete()
        db.session.commit()
        print("資料庫清理完成")


def clear_specific_device(mac_address):
    _guard_production()
    app = create_app(start_mqtt=False)
    with app.app_context():
        device = Device.query.filter_by(mac=mac_address).first()
        if not device:
            print(f"找不到設備: {mac_address}")
            return
        DeviceCommand.query.filter_by(device_mac=mac_address).delete()
        DataPoint.query.filter_by(device_mac=mac_address).delete()
        HourlyAggregate.query.filter_by(device_mac=mac_address).delete()
        DataStream.query.filter_by(device_mac=mac_address).delete()
        db.session.delete(device)
        db.session.commit()
        print(f"已刪除設備 {mac_address} 與所有關聯資料")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "clear":
        clear_all_data()
    elif len(sys.argv) > 2 and sys.argv[1] == "device":
        clear_specific_device(sys.argv[2])
    else:
        print("用法: python clear_database.py clear | device <MAC>")
