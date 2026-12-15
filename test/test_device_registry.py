import json
import os

from mocube_bridge.device_registry import (
    DeviceRegistry,
    FALLBACK_DEVICE_FILE,
    workspace_device_file,
)
import pytest


class FakeClock:

    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return FakeClock()


def make_registry(tmp_path, clock):
    return DeviceRegistry(str(tmp_path / 'devices.json'), timeout=3.0, clock=clock)


def test_register_assigns_sequential_ids_and_saves(tmp_path, clock):
    registry = make_registry(tmp_path, clock)

    a, a_new = registry.get_or_register('AA', '10.0.0.1')
    b, b_new = registry.get_or_register('BB', '10.0.0.2')
    a2, a2_new = registry.get_or_register('AA', '10.0.0.9')

    assert (a.id, b.id) == (0, 1)
    assert (a_new, b_new, a2_new) == (True, True, False)
    assert a2 is a and a.addr == '10.0.0.9'

    # IP などの変わる値は書かず、{MAC: ID} だけを ID 順に書く
    assert (tmp_path / 'devices.json').read_text() == '{\n    "AA": 0,\n    "BB": 1\n}\n'


def test_load_continues_ids_and_starts_offline(tmp_path, clock):
    (tmp_path / 'devices.json').write_text(json.dumps({
        'AA': {'id': 4, 'addr': '10.0.0.1', 'online': True},
        'BB': {'id': 1, 'addr': '10.0.0.2'},
    }))
    registry = make_registry(tmp_path, clock)

    assert registry.load() == 2
    assert not registry.devices['AA'].online

    c, _ = registry.get_or_register('CC', '10.0.0.3')
    assert c.id == 5


def test_load_mac_to_id_table_in_id_order(tmp_path, clock):
    (tmp_path / 'devices.json').write_text('{"bb:01": 3, "AA:02": 0}')
    registry = make_registry(tmp_path, clock)

    assert registry.load() == 2
    assert [(d.mac, d.id) for d in registry.devices.values()] == [('AA:02', 0), ('BB:01', 3)]
    c, _ = registry.get_or_register('CC', '10.0.0.3')
    assert c.id == 4


@pytest.mark.parametrize('text', ['{"AA": 0, "BB": 0}', '{"AA": "0"}', '[0]'])
def test_load_rejects_bad_table(tmp_path, clock, text):
    (tmp_path / 'devices.json').write_text(text)
    with pytest.raises(ValueError):
        make_registry(tmp_path, clock).load()


def test_workspace_device_file(tmp_path):
    (tmp_path / 'src').mkdir()
    expected = str(tmp_path / 'config' / 'module_ids.json')
    assert workspace_device_file(tmp_path / 'install' / 'mocube_bridge') == expected
    assert workspace_device_file(tmp_path / 'install') == expected
    assert workspace_device_file('/opt/ros/jazzy') == os.path.expanduser(FALLBACK_DEVICE_FILE)


def test_load_missing_file(tmp_path, clock):
    assert make_registry(tmp_path, clock).load() == 0


def test_load_broken_file_raises(tmp_path, clock):
    (tmp_path / 'devices.json').write_text('{broken')
    with pytest.raises(ValueError):
        make_registry(tmp_path, clock).load()


def test_heartbeat_timeout(tmp_path, clock):
    registry = make_registry(tmp_path, clock)
    registry.get_or_register('AA', '10.0.0.1')
    registry.mark_heartbeat('AA')

    clock.now += 3.0
    registry.update_online()
    assert registry.devices['AA'].online

    clock.now += 0.1
    registry.update_online()
    assert not registry.devices['AA'].online


def test_set_neighbor(tmp_path, clock):
    registry = make_registry(tmp_path, clock)
    registry.get_or_register('AA', '10.0.0.1')
    registry.set_neighbor('AA', 'r', 2)
    assert registry.devices['AA'].neighbors['r'] == [2, clock.now]


def test_set_servos_is_not_saved(tmp_path, clock):
    registry = make_registry(tmp_path, clock)
    registry.get_or_register('AA', '10.0.0.1')
    assert registry.devices['AA'].servos == []
    assert registry.devices['AA'].servos_t == 0.0

    registry.set_servos('AA', [(1, 2)] * 6)
    assert registry.devices['AA'].servos == [(1, 2)] * 6
    assert registry.devices['AA'].servos_t == clock.now

    # 起動ごとに送り直されるので台帳には残さない
    registry.save()
    assert json.loads((tmp_path / 'devices.json').read_text()) == {'AA': 0}

    registry.clear_servos('AA')
    assert registry.devices['AA'].servos == []
    assert registry.devices['AA'].servos_t == 0.0


def test_set_currents(tmp_path, clock):
    registry = make_registry(tmp_path, clock)
    registry.get_or_register('AA', '10.0.0.1')
    assert registry.devices['AA'].currents == []
    assert registry.devices['AA'].currents_t == 0.0

    registry.set_currents('AA', [3, -1, -1, -1, -1, 70])
    assert registry.devices['AA'].currents == [3, -1, -1, -1, -1, 70]
    assert registry.devices['AA'].currents_t == clock.now

    registry.save()
    assert json.loads((tmp_path / 'devices.json').read_text()) == {'AA': 0}

    # 起動しなおしたら (REGISTER) 前の値は消す
    registry.clear_servos('AA')
    assert registry.devices['AA'].currents == []
    assert registry.devices['AA'].currents_t == 0.0


def test_find_by_id(tmp_path, clock):
    registry = make_registry(tmp_path, clock)
    registry.get_or_register('AA', '10.0.0.1')
    b, _ = registry.get_or_register('BB', '10.0.0.2')

    assert registry.find_by_id(1) is b
    assert registry.find_by_id(5) is None


def test_save_creates_parent_directory(tmp_path, clock):
    path = tmp_path / 'nested' / 'dir' / 'devices.json'
    registry = DeviceRegistry(str(path), timeout=3.0, clock=clock)

    registry.get_or_register('AA', '10.0.0.1')

    assert json.loads(path.read_text()) == {'AA': 0}
