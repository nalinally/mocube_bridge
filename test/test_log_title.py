from mocube_bridge.log_title import (
    discard,
    find_log_file,
    rename_with_title,
    sanitize_title,
    titled_path,
    wants_discard,
)
import pytest


def test_sanitize_title():
    assert sanitize_title('  サーボ5 空回し  ') == 'サーボ5_空回し'
    assert sanitize_title('a/b\\c:d*e?f"g<h>i|j') == 'a_b_c_d_e_f_g_h_i_j'
    assert sanitize_title('../x') == 'x'
    assert sanitize_title('   ') == ''
    assert sanitize_title('/') == ''


def test_titled_path():
    assert titled_path('/log/python3_12_34.log', 'stall') == '/log/stall_python3_12_34.log'


def test_find_log_file(tmp_path):
    (tmp_path / 'python3_12_100.log').write_text('')
    (tmp_path / 'python3_123_200.log').write_text('')
    assert find_log_file(str(tmp_path), 12) == str(tmp_path / 'python3_12_100.log')
    assert find_log_file(str(tmp_path), 99) is None


def test_rename_with_title(tmp_path):
    log = tmp_path / 'python3_12_100.log'
    log.write_text('hello')
    assert rename_with_title(str(log), '') is None
    assert log.exists()

    new_path = rename_with_title(str(log), 'スタック 試験')
    assert new_path == str(tmp_path / 'スタック_試験_python3_12_100.log')
    assert not log.exists()
    assert (tmp_path / 'スタック_試験_python3_12_100.log').read_text() == 'hello'


def test_rename_with_title_does_not_overwrite(tmp_path):
    log = tmp_path / 'python3_12_100.log'
    log.write_text('new')
    (tmp_path / 'x_python3_12_100.log').write_text('old')
    with pytest.raises(FileExistsError):
        rename_with_title(str(log), 'x')
    assert (tmp_path / 'x_python3_12_100.log').read_text() == 'old'


@pytest.mark.parametrize('text', ['n', 'N', 'no', 'No', 'NO', ' no '])
def test_wants_discard(text):
    assert wants_discard(text)


@pytest.mark.parametrize('text', ['', 'nothing', 'none', 'non', 'n o', 'いいえ'])
def test_wants_discard_keeps_others(text):
    assert not wants_discard(text)


def test_discard_file_and_directory(tmp_path):
    log = tmp_path / 'python3_12_100.log'
    log.write_text('hello')
    discard(str(log))
    assert not log.exists()

    bag = tmp_path / '20261215_171311'
    bag.mkdir()
    (bag / '20261215_171311_0.mcap').write_text('')
    discard(str(bag))
    assert not bag.exists()
