"""
device_manager ノード.

UDP でモジュール (AtomS3) からの REGISTER / HEARTBEAT / NEIGHBOR / SERVO / CUR を受け、
ID の払い出しと応答を行い、全モジュールの状態を /modules に publish する。
/servo_commands を受けると、指定されたモジュールに KRS パケットを送る。
端末で直接動かしているとき (ros2 run) は、終了時にログのタイトルを聞き、
ログファイル ~/.ros/log/python3_<pid>_<時刻>.log の名前の先頭に <タイトル>_ をつける (n / no ならログを消す)。

新しいモジュール -> PC コマンドを追加するときは
  1. protocol.py の Command に名前、必要ならパーサを追加
  2. DeviceManager に _on_<command>(packet, addr) を作り self._handlers に登録

ROS から PC -> モジュールのコマンドを送れるようにするときは
  1. mocube_msgs に module_id を持つ型付きのメッセージを作る (ファームの文字列は ROS に出さない)
  2. protocol.py に format_xxx() を作り、引数の検査もそこで行う (範囲外は ProtocolError)
  3. メッセージ -> パケットの変換関数 (to_servo_packet など) を作り、
     subscription のコールバックから self._send_to_module() で送る
"""

import os
import socket
import sys
import time

from ament_index_python.packages import get_package_prefix
from mocube_bridge.device_registry import DeviceRegistry, workspace_device_file
from mocube_bridge.log_title import discard, find_log_file, rename_with_title, wants_discard
from mocube_bridge.protocol import (
    Command,
    DEFAULT_PORT,
    FACES,
    format_ack_reply,
    format_current_limit_all,
    format_id_reply,
    format_servo_angle,
    format_servo_angle_watchdog,
    format_servo_free,
    format_servo_free_all,
    MAX_CURRENT_LIMIT,
    MAX_PACKET_SIZE,
    MIN_CURRENT_LIMIT,
    NO_CURRENT,
    parse_current_args,
    parse_neighbor_args,
    parse_packet,
    parse_servo_args,
    ProtocolError,
    SERVO_COUNT,
    ServoResult,
    signed_current,
    stretch_all_ok,
)
from mocube_msgs.msg import (
    IrReceiver,
    Module,
    Modules,
    ServoCommand,
    ServoCommands,
    ServoStatus,
)
from rcl_interfaces.msg import SetParametersResult
import rclpy
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node

# 台帳の既定の場所。起動したディレクトリによって別の台帳を使わないよう絶対パスにする

# 1 回のタイマーで処理する最大パケット数 (受信が多すぎてもタイマーが詰まらないように)
MAX_PACKETS_PER_TICK = 100


def to_modules_msg(devices, stamp):
    """Device の一覧を Modules メッセージにする."""
    msg = Modules()
    msg.t = stamp
    for device in devices:
        module = Module()
        module.id = int(device.id)
        module.mac = device.mac
        module.addr = device.addr
        module.online = device.online
        module.last_seen = float(device.last_seen)
        for face in FACES:
            address, t = device.neighbors[face]
            receiver = IrReceiver()
            receiver.face = face
            receiver.address = int(address)
            receiver.t = float(t)
            module.receivers.append(receiver)
        for servo, (stretch, command) in enumerate(device.servos):
            status = ServoStatus()
            status.servo = servo
            status.stretch = int(stretch)
            status.command = int(command)
            module.servos.append(status)
        module.servos_t = float(device.servos_t)
        # CUR を受ける前も 6 台分出す (PlotJuggler などで、最初から系列があるように)
        currents = device.currents or [NO_CURRENT] * SERVO_COUNT
        module.servo_currents = [int(c) for c in currents]
        module.servo_currents_signed = [signed_current(c) for c in currents]
        module.servo_currents_t = float(device.currents_t)
        msg.modules.append(module)
    return msg


def to_servo_packet(command):
    """1 つの ServoCommand を KRS パケットにする. 中身が不正なら ProtocolError."""
    if command.mode == ServoCommand.POSITION:
        if command.watchdog:
            return format_servo_angle_watchdog(command.servo, command.angle)
        return format_servo_angle(command.servo, command.angle)
    if command.mode == ServoCommand.FREE:
        if command.servo == ServoCommand.ALL_SERVOS:
            return format_servo_free_all()
        return format_servo_free(command.servo)
    raise ProtocolError(f'unknown servo mode: {command.mode}')


class DeviceManager(Node):

    def __init__(self):
        super().__init__('device_manager')

        port = self.declare_parameter('port', DEFAULT_PORT).value
        # 空なら WS の config/module_ids.json (git で管理する)。
        # ~ は展開する。相対パスは「ros2 run を実行したカレントディレクトリ」基準
        device_file = self.declare_parameter('device_file', '').value or \
            workspace_device_file(get_package_prefix('mocube_bridge'))
        device_file = os.path.abspath(os.path.expanduser(device_file))
        timeout = self.declare_parameter('timeout', 3.0).value
        publish_period = self.declare_parameter('publish_period', 0.01).value
        # 全サーボの電流制限 (1..63、1 ≒ 0.1 A)。0 なら送らず、ファームの起動時の値 (KRS_CURRENT_LIMIT) のまま。
        # 送るのは、この device_manager が起動してから各モジュールの HEARTBEAT を初めて受けたとき
        # (モジュールが先に動いていて REGISTER が来ない場合のため)、REGISTER のとき、ros2 param set で変えたとき
        self._current_limit = self.declare_parameter('current_limit', 0).value
        self._current_limit_sent = set()  # 今の current_limit を送ったモジュールの MAC

        self._registry = DeviceRegistry(device_file, timeout)
        count = self._registry.load()
        self.get_logger().info(f'Loaded {count} devices from {device_file}')

        self._port = port
        self._sock = self._open_socket(port)
        self.get_logger().info(f'AtomS3 server started (UDP port {port})')

        self._handlers = {
            Command.REGISTER: self._on_register,
            Command.HEARTBEAT: self._on_heartbeat,
            Command.NEIGHBOR: self._on_neighbor,
            Command.SERVO: self._on_servo,
            Command.CUR: self._on_current,
        }

        self._servo_subscription = self.create_subscription(
            ServoCommands, 'servo_commands', self._on_servo_commands, 10)
        self._publisher = self.create_publisher(Modules, 'modules', 10)
        self._timer = self.create_timer(publish_period, self._on_timer)
        self.add_on_set_parameters_callback(self._on_set_parameters)

    @staticmethod
    def _open_socket(port):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        # 全てのネットワークインターフェースで受信 (ブロードキャストも届く)
        sock.bind(('0.0.0.0', port))
        sock.setblocking(False)
        return sock

    def destroy_node(self):
        self._sock.close()
        return super().destroy_node()

    # ------------------------------------------------------------
    # timer
    # ------------------------------------------------------------

    def _on_timer(self):
        for _ in range(MAX_PACKETS_PER_TICK):
            try:
                data, addr = self._sock.recvfrom(MAX_PACKET_SIZE)
            except BlockingIOError:
                break
            self._handle_datagram(data, addr)

        self._registry.update_online()
        self._publisher.publish(
            to_modules_msg(self._registry.devices.values(), time.time()))

    def _handle_datagram(self, data, addr):
        packet = parse_packet(data)
        if packet is None:
            return

        handler = self._handlers.get(packet.command)
        if handler is None:
            self.get_logger().debug(f'Unknown command from {addr[0]}: {data!r}')
            return

        try:
            handler(packet, addr)
        except ProtocolError as e:
            self.get_logger().warning(f'Bad packet from {addr[0]}: {e}')

    def _register(self, packet, addr):
        device, is_new = self._registry.get_or_register(packet.mac, addr[0])
        if is_new:
            self.get_logger().info(
                f'New AtomS3 detected: MAC={device.mac} ID={device.id}')
        return device

    # ------------------------------------------------------------
    # command handlers
    # ------------------------------------------------------------

    def _on_register(self, packet, addr):
        device = self._register(packet, addr)
        # REGISTER はモジュールが起動して Wi-Fi に繋がったときに来る。
        # 前回の起動の結果を消し、この起動のストレッチの結果をあらためてログに出す
        self._registry.clear_servos(device.mac)
        self._sock.sendto(format_id_reply(device.id), addr)
        self.get_logger().info(
            f'REGISTER: ID={device.id}, MAC={device.mac}, IP={addr[0]}')
        # 起動しなおしたモジュールは、ファームの起動時の電流制限に戻っている
        self._send_current_limit([device])

    def _on_set_parameters(self, params):
        """current_limit が変わったら、オンラインの全モジュールに送る."""
        for param in params:
            if param.name != 'current_limit':
                continue
            limit = param.value
            if not isinstance(limit, int) or not (
                    limit == 0 or MIN_CURRENT_LIMIT <= limit <= MAX_CURRENT_LIMIT):
                return SetParametersResult(
                    successful=False,
                    reason=f'current_limit must be 0 or {MIN_CURRENT_LIMIT}..{MAX_CURRENT_LIMIT}')
            self._current_limit = limit
            # オフラインのモジュールには、次に HEARTBEAT を受けたときに送る
            self._current_limit_sent.clear()
            self._send_current_limit(
                [d for d in self._registry.devices.values() if d.online])
        return SetParametersResult(successful=True)

    def _send_current_limit(self, devices):
        """current_limit が 0 でなければ、devices に電流制限を送る."""
        if not self._current_limit:
            return
        try:
            packet = format_current_limit_all(self._current_limit)
        except ProtocolError as e:
            self.get_logger().warning(f'Bad current_limit: {e}')
            return
        for device in devices:
            self._sock.sendto(packet, (device.addr, self._port))
            self._current_limit_sent.add(device.mac)
            self.get_logger().info(
                f'Current limit {self._current_limit} (~{self._current_limit / 10:g} A) '
                f'-> module ID={device.id}')

    def _on_heartbeat(self, packet, addr):
        device = self._register(packet, addr)
        self._sock.sendto(format_ack_reply(device.id), addr)
        self._registry.mark_heartbeat(device.mac)
        if device.mac not in self._current_limit_sent:
            self._send_current_limit([device])

    def _on_neighbor(self, packet, addr):
        face, address = parse_neighbor_args(packet.args)
        device = self._register(packet, addr)
        self._registry.set_neighbor(device.mac, face, address)

    def _on_servo(self, packet, addr):
        results = parse_servo_args(packet.args)
        device = self._register(packet, addr)
        # 失敗が新しく出たときだけ知らせる (同じ内容は 1 秒ごとに届く)
        failed = [i for i, r in enumerate(results) if ServoResult.FAILED in r]
        old_failed = [i for i, r in enumerate(device.servos) if ServoResult.FAILED in r]
        if failed and failed != old_failed:
            self.get_logger().warning(
                f'Servo write failed on module ID={device.id}: servos {failed} '
                f'(stretch={packet.args[0]}, command={packet.args[1]})')
        # 全台に書き込めたことは、そうなったときに 1 回だけ知らせる
        if stretch_all_ok(results) and not stretch_all_ok(device.servos):
            self.get_logger().info(
                f'Stretch written to all {len(results)} servos on module ID={device.id}')
        self._registry.set_servos(device.mac, results)

    def _on_current(self, packet, addr):
        currents = parse_current_args(packet.args)
        device = self._register(packet, addr)
        self._registry.set_currents(device.mac, currents)

    # ------------------------------------------------------------
    # subscription
    # ------------------------------------------------------------

    def _on_servo_commands(self, msg):
        for command in msg.commands:
            try:
                packet = to_servo_packet(command)
            except ProtocolError as e:
                self.get_logger().warning(
                    f'Bad servo command to module ID={command.module_id}: {e}')
                continue
            self._send_to_module(command.module_id, packet)

    def _send_to_module(self, module_id, data):
        """ID のモジュールに送る. 台帳に無ければ warning を出して捨てる."""
        device = self._registry.find_by_id(module_id)
        if device is None:
            self.get_logger().warning(f'Unknown module ID={module_id}')
            return
        # モジュールは port で待っている (REGISTER の送信元ポートと同じ)
        self._sock.sendto(data, (device.addr, self._port))


def ask_log_title(log_file):
    """
    端末で動いているときだけ、ログのタイトルを聞いてファイル名につける.

    launch から起動したとき (出力がパイプ) は聞かない。空の入力・Ctrl+C・Ctrl+D ならつけない。
    """
    if log_file is None or not (sys.stdin.isatty() and sys.stdout.isatty()):
        return
    try:
        text = input(f'\nログ {os.path.basename(log_file)} にタイトルをつけますか? '
                     '(つけないなら空のまま Enter、ログを残さないなら n): ')
    except (EOFError, KeyboardInterrupt):
        print()
        return
    if wants_discard(text):
        try:
            discard(log_file)
        except OSError as e:
            print(f'ログを消せませんでした: {e}')
            return
        print(f'ログを消しました: {log_file}')
        return
    try:
        new_path = rename_with_title(log_file, text)
    except OSError as e:
        print(f'ログの名前を変えられませんでした: {e}')
        return
    if new_path is not None:
        print(f'ログ: {new_path}')


def main(args=None):
    rclpy.init(args=args)
    # ログファイルは rclpy.init で作られる。名前を変えるのはノードを止めてから
    log_file = find_log_file(rclpy.logging.get_logging_directory(), os.getpid())

    device_manager = DeviceManager()

    try:
        rclpy.spin(device_manager)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        device_manager.destroy_node()
        rclpy.try_shutdown()
        ask_log_title(log_file)


if __name__ == '__main__':
    main()
