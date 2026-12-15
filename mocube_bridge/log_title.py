"""
ノードのログファイル (~/.ros/log/<実行ファイル>_<pid>_<時刻>.log) の名前の後ろにタイトルをつける.

device_manager が終了するときに、端末で聞いたタイトルを "_<タイトル>" としてつける。
ROS に依存しないので単体テストできる。
"""

import glob
import os
import re

# ファイル名に使えない・使いにくい文字 (空白も含む) は _ にする
_UNSAFE = re.compile(r'[\s/\\:*?"<>|]+')


def sanitize_title(text):
    """タイトルをファイル名に使える形にする. 何も残らなければ空文字列."""
    return _UNSAFE.sub('_', text.strip()).strip('_.')


def find_log_file(directory, pid):
    """このプロセス (pid) のログファイルを探す. 無ければ None."""
    matches = sorted(glob.glob(os.path.join(directory, f'*_{pid}_*.log')))
    return matches[-1] if matches else None


def titled_path(path, title):
    """'.../python3_123_456.log' -> '.../python3_123_456_<title>.log'."""
    stem, ext = os.path.splitext(path)
    return f'{stem}_{title}{ext}'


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
