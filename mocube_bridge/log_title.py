"""
ノードのログファイル (~/.ros/log/<実行ファイル>_<pid>_<時刻>.log) の名前の先頭にタイトルをつける.

device_manager が終了するときに、端末で聞いたタイトルを "<タイトル>_" として先頭につける。
タイトルに n / no (大文字小文字は問わない) と答えたら、名前をつけずにファイルを消す。
ROS に依存しないので単体テストできる。
"""

import glob
import os
import re
import shutil

# ファイル名に使えない・使いにくい文字 (空白も含む) は _ にする
_UNSAFE = re.compile(r'[\s/\\:*?"<>|]+')


# タイトルにこれを入力したら (前後の空白・大文字小文字は問わない) 記録を残さない
_DISCARD_ANSWERS = ('n', 'no')


def wants_discard(text):
    """タイトルの入力が「残さない」(n / no) なら True."""
    return text.strip().lower() in _DISCARD_ANSWERS


def discard(path):
    """記録 (ファイルか、分割された rosbag のディレクトリ) を消す."""
    if os.path.isdir(path):
        shutil.rmtree(path)
    else:
        os.remove(path)


def sanitize_title(text):
    """タイトルをファイル名に使える形にする. 何も残らなければ空文字列."""
    return _UNSAFE.sub('_', text.strip()).strip('_.')


def find_log_file(directory, pid):
    """このプロセス (pid) のログファイルを探す. 無ければ None."""
    matches = sorted(glob.glob(os.path.join(directory, f'*_{pid}_*.log')))
    return matches[-1] if matches else None


def titled_path(path, title):
    """'.../python3_123_456.log' -> '.../<title>_python3_123_456.log'."""
    directory, name = os.path.split(path)
    return os.path.join(directory, f'{title}_{name}')


def rename_with_title(path, text):
    """
    ログファイルの名前にタイトルをつけ、新しいパスを返す.

    タイトルが空なら何もせず None。同じ名前のファイルがあれば上書きせず FileExistsError。
    """
    title = sanitize_title(text)
    if not title:
        return None
    new_path = titled_path(path, title)
    if os.path.exists(new_path):
        raise FileExistsError(new_path)
    os.rename(path, new_path)
    return new_path
