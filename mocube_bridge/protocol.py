"""
AtomS3 モジュール <-> PC 間の UDP テキストプロトコル.

1 パケット = "COMMAND,<MAC>,arg..." のカンマ区切り 1 行。
ファームウェア側の定義は firmware/mocube_main/src/Protocol.h。
ROS に依存しないので単体テストできる。
"""

from dataclasses import dataclass

DEFAULT_PORT = 5000

# 赤外線受信チャンネル番号 -> 面の名前 (Module.receivers もこの順)
FACES = ('u', 'r', 'f')

# 受信バッファサイズ (これより長いパケットは切り捨てられる)
MAX_PACKET_SIZE = 1024

# KRS サーボ。ファームの Config.h の KRS_SERVO_COUNT / KRS_MAX_DEG と合わせる
SERVO_COUNT = 6
SERVO_MAX_DEG = 135.0  # 角度 [deg] は -135..135。ICS のポジションへの変換はファームが行う


class Command:
    """モジュール -> PC のコマンド名."""

    REGISTER = 'REGISTER'    # REGISTER,<MAC>
    HEARTBEAT = 'HEARTBEAT'  # HEARTBEAT,<MAC>
    NEIGHBOR = 'NEIGHBOR'    # NEIGHBOR,<MAC>,<ch>,<address>
    SERVO = 'SERVO'          # SERVO,<MAC>,<stretch>,<command>
    CUR = 'CUR'              # CUR,<MAC>,<c0>,...,<c5>


class ServoResult:
    """サーボへの書き込み結果. 値は mocube_msgs/ServoStatus の定数と同じ."""

    NOT_TRIED = 0
    OK = 1
    FAILED = 2


# SERVO パケットの 1 文字 -> ServoResult
_SERVO_RESULT_CHARS = {
    '-': ServoResult.NOT_TRIED,
    'o': ServoResult.OK,
    'x': ServoResult.FAILED,
}


class ProtocolError(ValueError):
    """パケットの中身が仕様に合わない."""


@dataclass(frozen=True)
class Packet:
    """受信パケットを分解したもの."""

    command: str
    mac: str      # 大文字に正規化済み
    args: tuple   # MAC より後ろのフィールド (文字列のまま)


def parse_packet(data: bytes):
    """受信バイト列を Packet にする. コマンドと MAC が無ければ None."""
    message = data.decode('utf-8', errors='ignore').strip()
    parts = message.split(',')

    if len(parts) < 2:
        return None

    return Packet(command=parts[0], mac=parts[1].upper(), args=tuple(parts[2:]))


def parse_neighbor_args(args):
    """
    NEIGHBOR の引数 (ch, address) を解釈して (face, address) を返す.

    address は相手モジュールの ID (uint8)。相手が ID 未取得なら 255。
    """
    if len(args) < 2:
        raise ProtocolError(f'NEIGHBOR needs 2 args, got {args!r}')

    try:
        channel = int(args[0])
        address = int(args[1])
    except ValueError as e:
        raise ProtocolError(f'NEIGHBOR args must be int: {args!r}') from e

    if not 0 <= channel < len(FACES):
        raise ProtocolError(f'NEIGHBOR channel out of range: {channel}')

    return FACES[channel], address


def parse_servo_args(args):
    """
    SERVO の引数 (stretch, command) を解釈して、サーボ 0..5 の (stretch, command) のリストを返す.

    stretch / command はサーボ 0..5 の結果を 1 文字ずつ並べた文字列
    (o = 成功 / x = 失敗 / - = まだ書き込んでいない)。値は ServoResult。
    """
    if len(args) < 2:
        raise ProtocolError(f'SERVO needs 2 args, got {args!r}')

    results = []
    for text in args[:2]:
        if len(text) != SERVO_COUNT:
            raise ProtocolError(f'SERVO results must be {SERVO_COUNT} chars: {args!r}')
        try:
            results.append([_SERVO_RESULT_CHARS[c] for c in text])
        except KeyError as e:
            raise ProtocolError(f'SERVO result must be o, x or -: {args!r}') from e

    return list(zip(results[0], results[1]))


# CUR の電流値 (ICS の値。0..63 正転 / 64..127 逆転)。読まなかったサーボは NO_CURRENT
NO_CURRENT = -1
MAX_CURRENT = 127


CURRENT_REVERSE_OFFSET = 64


def signed_current(current):
    """ICS の電流値を向きつきの連続値にする (正転 +0..+63 / 逆転 -0..-63、NO_CURRENT は NaN)."""
    if current == NO_CURRENT:
        return float('nan')
    if current >= CURRENT_REVERSE_OFFSET:
        return -float(current - CURRENT_REVERSE_OFFSET)
    return float(current)


def parse_current_args(args):
    """CUR の引数を解釈して、サーボ 0..5 の電流 (int, 読まなかったら NO_CURRENT) のリストを返す."""
    if len(args) != SERVO_COUNT:
        raise ProtocolError(f'CUR needs {SERVO_COUNT} args, got {args!r}')
    try:
        currents = [int(a) for a in args]
    except ValueError as e:
        raise ProtocolError(f'CUR args must be int: {args!r}') from e
    for current in currents:
        if not NO_CURRENT <= current <= MAX_CURRENT:
            raise ProtocolError(f'CUR value out of range: {args!r}')
    return currents


def stretch_all_ok(results):
    """parse_servo_args の結果で、全サーボへのストレッチの書き込みが成功しているか."""
    return len(results) == SERVO_COUNT and all(
        stretch == ServoResult.OK for stretch, _ in results)


def format_id_reply(device_id: int) -> bytes:
    """REGISTER への応答."""
    return f'ID,{device_id}'.encode()


def format_ack_reply(device_id: int) -> bytes:
    """HEARTBEAT への応答."""
    return f'ACK,{device_id}'.encode()


def _check_servo(servo: int):
    if not 0 <= servo < SERVO_COUNT:
        raise ProtocolError(f'servo out of range: {servo}')


def format_servo_angle(servo: int, angle: float) -> bytes:
    """サーボを角度 [deg] に指令する KRS パケット. 範囲外 (NaN も) なら ProtocolError."""
    _check_servo(servo)
    if not -SERVO_MAX_DEG <= angle <= SERVO_MAX_DEG:
        raise ProtocolError(f'servo angle out of range: {angle}')
    return f'KRS,setPos,{servo},{angle:g}'.encode()


def format_servo_angle_watchdog(servo: int, angle: float) -> bytes:
    """format_servo_angle と同じだが、更新が途絶えるとファームが 0 にする."""
    _check_servo(servo)
    if not -SERVO_MAX_DEG <= angle <= SERVO_MAX_DEG:
        raise ProtocolError(f'servo angle out of range: {angle}')
    return f'KRS,setPosWd,{servo},{angle:g}'.encode()


def format_servo_free(servo: int) -> bytes:
    """サーボを脱力する KRS パケット. 範囲外なら ProtocolError."""
    _check_servo(servo)
    return f'KRS,setFree,{servo}'.encode()


def format_servo_free_all() -> bytes:
    """全サーボを脱力する KRS パケット."""
    return b'KRS,setFreeAll'


# 電流制限 (ICS の値。1 ≒ 0.1 A)
MIN_CURRENT_LIMIT = 1
MAX_CURRENT_LIMIT = 63


def format_current_limit_all(limit: int) -> bytes:
    """全サーボの電流制限を書き込む KRS パケット. 1..63 でなければ ProtocolError."""
    if not MIN_CURRENT_LIMIT <= limit <= MAX_CURRENT_LIMIT:
        raise ProtocolError(
            f'current limit must be {MIN_CURRENT_LIMIT}..{MAX_CURRENT_LIMIT}: {limit}')
    return f'KRS,setCurAll,{limit}'.encode()
