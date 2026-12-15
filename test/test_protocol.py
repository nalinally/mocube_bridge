import math

from mocube_bridge.protocol import (
    format_ack_reply,
    format_current_limit_all,
    format_id_reply,
    format_servo_angle,
    format_servo_angle_watchdog,
    format_servo_free,
    format_servo_free_all,
    NO_CURRENT,
    parse_current_args,
    parse_neighbor_args,
    parse_packet,
    parse_servo_args,
    ProtocolError,
    ServoResult,
    signed_current,
    stretch_all_ok,
)
import pytest


def test_parse_packet_normalizes_mac():
    packet = parse_packet(b'HEARTBEAT,dc:54:75:cb:bf:2c\n')
    assert packet.command == 'HEARTBEAT'
    assert packet.mac == 'DC:54:75:CB:BF:2C'
    assert packet.args == ()


def test_parse_packet_keeps_args():
    packet = parse_packet(b'NEIGHBOR,AA,2,7')
    assert packet.args == ('2', '7')


@pytest.mark.parametrize('data', [b'', b'REGISTER', b'\xff\xfe'])
def test_parse_packet_rejects_short(data):
    assert parse_packet(data) is None


def test_parse_neighbor_args():
    assert parse_neighbor_args(('0', '3')) == ('u', 3)
    assert parse_neighbor_args(('2', '255')) == ('f', 255)


@pytest.mark.parametrize('args', [(), ('1',), ('x', '1'), ('3', '1'), ('-1', '1')])
def test_parse_neighbor_args_rejects_bad(args):
    with pytest.raises(ProtocolError):
        parse_neighbor_args(args)


def test_replies():
    assert format_id_reply(3) == b'ID,3'
    assert format_ack_reply(12) == b'ACK,12'


def test_format_servo():
    assert format_servo_angle(0, 0.0) == b'KRS,setPos,0,0'
    assert format_servo_angle(1, -12.5) == b'KRS,setPos,1,-12.5'
    assert format_servo_angle(2, 135.0) == b'KRS,setPos,2,135'
    assert format_servo_free(5) == b'KRS,setFree,5'
    assert format_servo_free_all() == b'KRS,setFreeAll'


@pytest.mark.parametrize(
    'servo, angle', [(-1, 0.0), (6, 0.0), (0, -135.1), (0, 135.1), (0, float('nan'))])
def test_format_servo_angle_rejects_out_of_range(servo, angle):
    with pytest.raises(ProtocolError):
        format_servo_angle(servo, angle)


def test_format_servo_free_rejects_out_of_range():
    with pytest.raises(ProtocolError):
        format_servo_free(6)


def test_format_servo_angle_watchdog():
    assert format_servo_angle_watchdog(1, -12.5) == b'KRS,setPosWd,1,-12.5'
    with pytest.raises(ProtocolError):
        format_servo_angle_watchdog(0, 136.0)


def test_parse_servo_args():
    ok, fail, none = ServoResult.OK, ServoResult.FAILED, ServoResult.NOT_TRIED
    assert parse_servo_args(('oooxoo', '-o-x--')) == [
        (ok, none), (ok, ok), (ok, none), (fail, fail), (ok, none), (ok, none)]


@pytest.mark.parametrize('args', [
    (),
    ('oooooo',),
    ('ooooo', 'oooooo'),
    ('oooooo', 'ooooooo'),
    ('oooooo', 'ooooo1'),
])
def test_parse_servo_args_rejects_bad(args):
    with pytest.raises(ProtocolError):
        parse_servo_args(args)


def test_stretch_all_ok():
    assert stretch_all_ok(parse_servo_args(('oooooo', '------')))
    assert not stretch_all_ok(parse_servo_args(('oooxoo', 'oooooo')))
    assert not stretch_all_ok(parse_servo_args(('-ooooo', 'oooooo')))
    assert not stretch_all_ok([])


def test_parse_current_args():
    assert parse_current_args(('0', '12', '-1', '64', '127', '-1')) == [0, 12, -1, 64, 127, -1]


@pytest.mark.parametrize('raw, signed', [
    (0, 0.0),
    (12, 12.0),
    (63, 63.0),
    (64, -0.0),
    (70, -6.0),
    (127, -63.0),
])
def test_signed_current(raw, signed):
    assert signed_current(raw) == signed


def test_signed_current_unread_is_nan():
    assert math.isnan(signed_current(NO_CURRENT))


@pytest.mark.parametrize('args', [
    ('0',) * 5,
    ('0',) * 7,
    ('0', '0', '0', '0', '0', 'a'),
    ('0', '0', '0', '0', '0', '128'),
    ('0', '0', '0', '0', '0', '-2'),
])
def test_parse_current_args_rejects_bad(args):
    with pytest.raises(ProtocolError):
        parse_current_args(args)


def test_format_current_limit_all():
    assert format_current_limit_all(6) == b'KRS,setCurAll,6'
    assert format_current_limit_all(1) == b'KRS,setCurAll,1'
    assert format_current_limit_all(63) == b'KRS,setCurAll,63'


@pytest.mark.parametrize('limit', [0, 64, -1])
def test_format_current_limit_all_rejects_out_of_range(limit):
    with pytest.raises(ProtocolError):
        format_current_limit_all(limit)
