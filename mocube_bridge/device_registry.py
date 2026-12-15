"""
モジュール (AtomS3) の台帳.

MAC アドレス -> ID の対応を JSON ファイルに永続化し、
オンライン状態と赤外線で見えている隣接モジュールを保持する。
対応表は既定で WS の config/module_ids.json に置き、git で管理する (PC が変わっても ID を変えないため)。
ROS に依存しないので単体テストできる。
"""

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import time

from mocube_bridge.protocol import FACES

# 隣接情報の address の初期値 (まだ何も受信していない)
NO_NEIGHBOR = -1

# WS の外で動かしたときの対応表
FALLBACK_DEVICE_FILE = '~/.ros/mocube/devices.json'


def workspace_device_file(package_prefix):
    """
    パッケージのインストール先から WS を探し、WS の config/module_ids.json のパスを返す.

    colcon の install/<パッケージ> (既定) と install (--merge-install) のどちらでもよい。
    WS (install と同じ階層に src があるところ) が見つからなければ FALLBACK_DEVICE_FILE を返す。
    """
    for install in (Path(package_prefix).parent, Path(package_prefix)):
        workspace = install.parent
        if install.name == 'install' and (workspace / 'src').is_dir():
            return str(workspace / 'config' / 'module_ids.json')
    return os.path.expanduser(FALLBACK_DEVICE_FILE)


def _empty_neighbors():
    return {face: [NO_NEIGHBOR, 0.0] for face in FACES}


@dataclass
class Device:
    """1 モジュール分の状態."""

    mac: str
    id: int  # noqa: A003  (Module.msg に合わせる)
    addr: str                 # 最後にパケットを受けた送信元 IP
    last_seen: float          # 最後に HEARTBEAT を受けた時刻 (UNIX time)
    online: bool
    # face -> [相手の address, 受信時刻]。一度入った値はタイムアウトしない
    neighbors: dict = field(default_factory=_empty_neighbors)
    # サーボ 0..5 の (stretch, command) の書き込み結果 (ServoResult)。SERVO を受けるまで空
    servos: list = field(default_factory=list)
    servos_t: float = 0.0     # 最後に SERVO を受けた時刻 (UNIX time)。未受信なら 0
    # サーボ 0..5 の電流 (ICS の値、読まなかったら -1)。CUR を受けるまで空
    currents: list = field(default_factory=list)
    currents_t: float = 0.0   # 最後に CUR を受けた時刻 (UNIX time)。未受信なら 0


class DeviceRegistry:
    """MAC -> Device の台帳と ID の払い出し."""

    def __init__(self, path, timeout, clock=time.time):
        self.path = path
        self.timeout = timeout
        self._clock = clock
        self.devices = {}  # MAC -> Device (登録順)
        self._next_id = 0

    def load(self):
        """
        台帳ファイルを読み込み、読み込んだ台数を返す.

        ファイルが無ければ空のまま 0 を返す。壊れている場合は例外を投げる
        (空の台帳で起動すると ID 0 から払い出して既存の対応を上書きしてしまうため)。
        形式は {MAC: ID}。以前の形式 {MAC: {"id": ID, "addr": ...}} も読める (id と addr だけ使う)。
        全台オフラインから始める。
        """
        if not os.path.exists(self.path):
            return 0

        with open(self.path, 'r') as f:
            raw = json.load(f)

        if not isinstance(raw, dict):
            raise ValueError(f'{self.path}: MAC -> ID の対応が書かれていません')

        now = self._clock()
        self.devices = {}
        for mac, data in sorted(raw.items(), key=lambda item: _entry_id(item[1])):
            device = Device(
                mac=str(mac).upper(),
                id=_entry_id(data),
                addr=str(data.get('addr', '')) if isinstance(data, dict) else '',
                last_seen=now,
                online=False,
            )
            if self.find_by_id(device.id) is not None:
                raise ValueError(f'{self.path}: ID {device.id} が重複しています')
            self.devices[device.mac] = device
        if self.devices:
            self._next_id = max(d.id for d in self.devices.values()) + 1
        return len(self.devices)

    def save(self):
        """{MAC: ID} を ID 順に書く (git で差分が読めるように、IP などの変わる値は書かない)."""
        directory = os.path.dirname(self.path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        devices = sorted(self.devices.values(), key=lambda d: d.id)
        with open(self.path, 'w') as f:
            json.dump({d.mac: d.id for d in devices}, f, indent=4)
            f.write('\n')

    def get_or_register(self, mac, addr):
        """
        MAC に対応する Device を返す. 未登録なら新しい ID を払い出して保存する.

        戻り値は (device, 新規登録されたか)。
        """
        device = self.devices.get(mac)
        if device is not None:
            device.addr = addr
            return device, False

        device = Device(
            mac=mac,
            id=self._next_id,
            addr=addr,
            last_seen=self._clock(),
            online=True,
        )
        self.devices[mac] = device
        self._next_id += 1
        self.save()
        return device, True

    def mark_heartbeat(self, mac):
        device = self.devices[mac]
        device.last_seen = self._clock()
        device.online = True

    def set_neighbor(self, mac, face, address):
        self.devices[mac].neighbors[face] = [address, self._clock()]

    def set_servos(self, mac, results):
        """SERVO で受けたサーボごとの書き込み結果を上書きする (台帳ファイルには保存しない)."""
        device = self.devices[mac]
        device.servos = list(results)
        device.servos_t = self._clock()

    def set_currents(self, mac, currents):
        """CUR で受けたサーボごとの電流を上書きする (台帳ファイルには保存しない)."""
        device = self.devices[mac]
        device.currents = list(currents)
        device.currents_t = self._clock()

    def clear_servos(self, mac):
        """サーボの書き込み結果と電流を未受信に戻す (モジュールが起動しなおしたとき)."""
        device = self.devices[mac]
        device.servos = []
        device.servos_t = 0.0
        device.currents = []
        device.currents_t = 0.0

    def update_online(self):
        """HEARTBEAT が timeout 秒以上来ていないモジュールをオフラインにする."""
        now = self._clock()
        for device in self.devices.values():
            if now - device.last_seen > self.timeout:
                device.online = False

    def find_by_id(self, device_id):
        """ID に対応する Device を返す. 無ければ None."""
        for device in self.devices.values():
            if device.id == device_id:
                return device
        return None


def _entry_id(data):
    """対応表の 1 項目 (ID、または以前の形式の {"id": ID, ...}) から ID を取り出す."""
    value = data['id'] if isinstance(data, dict) else data
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f'ID が整数ではありません: {value!r}')
    return value
