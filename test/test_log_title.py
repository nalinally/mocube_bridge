from mocube_bridge.log_title import (
    find_log_file,
    rename_with_title,
    sanitize_title,
    titled_path,
)
import pytest


def test_sanitize_title():
    assert sanitize_title('  サーボ5 空回し  ') == 'サーボ5_空回し'
    assert sanitize_title('a/b\\c:d*e?f"g<h>i|j') == 'a_b_c_d_e_f_g_h_i_j'
    assert sanitize_title('../x') == 'x'
    assert sanitize_title('   ') == ''
    assert sanitize_title('/') == ''


def test_titled_path():
    assert titled_path('/log/python3_12_34.log', 'stall') == '/log/python3_12_34_stall.log'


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
    assert new_path == str(tmp_path / 'python3_12_100_スタック_試験.log')
    assert not log.exists()
    assert (tmp_path / 'python3_12_100_スタック_試験.log').read_text() == 'hello'


def test_rename_with_title_does_not_overwrite(tmp_path):
    log = tmp_path / 'python3_12_100.log'
    log.write_text('new')
    (tmp_path / 'python3_12_100_x.log').write_text('old')
    with pytest.raises(FileExistsError):
        rename_with_title(str(log), 'x')
    assert (tmp_path / 'python3_12_100_x.log').read_text() == 'old'
