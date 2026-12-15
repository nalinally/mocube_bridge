# mocube_bridge

mocube のモジュール (M5Stack AtomS3) と ROS 2 をつなぐ UDP ブリッジです。
`device_manager` ノードがモジュールからの UDP を受けて ID を払い出し、全モジュールの状態を `/modules` に publish します。
`/servo_commands` を受けると、中身を検査して指定されたモジュールに KRS サーボの指令を UDP で送ります。
`servo_teleop` ノードを使うと、端末のキー操作でサーボを手動で動かせます (角度モード / 回転モード)。

メッセージ定義は [mocube_msgs](https://github.com/nalinally/mocube_msgs)、
通信プロトコルの一覧は mocube_ws の README にあります。

## 使い方

```bash
ros2 run mocube_bridge device_manager
ros2 run mocube_bridge device_manager --ros-args -p device_file:=/abs/path/module_ids.json
```

### ログのタイトル

device_manager のログ (`get_logger()` の出力) は、起動 1 回ごとに `~/.ros/log/python3_<pid>_<時刻>.log` に残ります。
端末で直接動かしているとき (`ros2 run`) は、Ctrl+C で止めると次のように聞かれ、入力したタイトルがファイル名の先頭につきます。

```
ログ python3_32971_1797319742482.log にタイトルをつけますか? (つけないなら空のまま Enter、ログを残さないなら n): スタック 試験
ログ: /home/obamanarito/.ros/log/スタック_試験_python3_32971_1797319742482.log
```

- `n` / `no` (大文字小文字は問わない) ならログを消して残さない
- 空のまま Enter・Ctrl+C・Ctrl+D ならつけない。空白やファイル名に使えない文字は `_` にする。同じ名前があれば上書きしない
- launch から起動したとき (`real.launch.py` など) は出力が端末ではないので聞かない

### パラメータ

| 名前 | 既定値 | 説明 |
|---|---|---|
| `port` | `5000` | 受信する UDP ポート。ファームの `Config.h` の `UDP_PORT` と合わせる |
| `device_file` | (空) | MAC -> ID の対応表。空なら WS の `config/module_ids.json` (git で管理。下の「対応表の形式」)。WS の外にインストールしたときは `~/.ros/mocube/devices.json`。`~` は展開する。相対パスは ros2 run したカレントディレクトリ基準。起動時に `Loaded N devices from <絶対パス>` と出る |
| `timeout` | `3.0` | この秒数 HEARTBEAT が無いと offline |
| `publish_period` | `0.01` | 受信処理と `/modules` publish の周期 [s] |
| `current_limit` | `0` | 全サーボの電流制限 1..63 (1 ≒ 0.1 A、6 なら約 0.6 A)。0 なら送らず、ファームの起動時の値 (`KRS_CURRENT_LIMIT`) のまま。device_manager が起動してから各モジュールの HEARTBEAT を初めて受けたとき (モジュールが先に動いていても届く)、REGISTER のとき (モジュールが起動しなおしたとき)、`ros2 param set /device_manager current_limit <値>` で変えたとき (オンラインの全モジュール。オフラインのものには次の HEARTBEAT で) に `KRS,setCurAll,<値>` を送る。サーボは電源が入っている間、最後に書かれた値を覚えている。範囲外の値は受け付けない |

### トピック

| トピック | 型 | 周期 |
|---|---|---|
| `/modules` (publish) | `mocube_msgs/Modules` | `publish_period` ごと (既定 100 Hz)。変化が無くても流れる |
| `/servo_commands` (subscribe) | `mocube_msgs/ServoCommands` | 受けたらすぐ、各指令を `KRS,...` にしてモジュールへ送る |

## servo_teleop (サーボの手動操作)

```bash
ros2 run mocube_bridge servo_teleop                            # 全サーボ角度モードで開始
ros2 run mocube_bridge servo_teleop --ros-args -p rotation:=true  # 全サーボ回転モードで開始
```

device_manager を起動しておきます。端末 (curses) に `/modules` のモジュール一覧と各サーボの状態が表として出て、
キーを押すたびに `/servo_commands` に指令を publish します。

送る値はどちらのモードも角度 [deg] (-135..135) です。回転モード (サーボの EEPROM で設定) のサーボは
この値を「速さと向き」として扱い、**0 で停止**、0 から離れるほど速く回ります。
teleop 上のモードは表示と停止操作のためのもので、サーボ自体のモードは切り替わりません
(サーボ側の設定と合わせて使う)。

| キー | 動作 |
|---|---|
| ↑ / ↓ (`k` / `j`) | モジュールを選ぶ |
| ← / → (`h` / `l`) | サーボ (0..5) を選ぶ |
| `m` | 選択中のサーボの 角度モード / 回転モード を切り替える (指令は送らない) |
| `d` / `a` (`+` / `-`) | 選択中のサーボを step だけ動かす。回転モードなら速さを変える (-135..135 に丸める) |
| `]` / `[` | step を 1 / 5 / 10 / 30 deg で切り替える (既定 5) |
| Space / `c` | 0 を送る (角度モード: 中央へ / 回転モード: 停止) |
| `s` | 選択中のモジュールの回転モードのサーボを全部止める |
| `f` | 選択中のサーボを脱力 |
| `F` | 選択中のモジュールの全サーボを脱力 |
| `q` / Esc / Ctrl+C | 終了。回転中のサーボには 0 を送って止める (角度モードのサーボはそのまま) |

表の見方: `+10` = 角度モードで +10 deg、`r+10` = 回転モードで速さ +10、`r0` = 停止、`F` / `rF` = 脱力。

- 表の値は「servo_teleop が最後に送った指令」。サーボから読み返した値ではない
- 起動直後は全サーボ脱力扱い。脱力中のサーボを `a` / `d` で動かすと **0 を基準に** 動き出すので、
  角度モードではサーボの実際の角度が中央から離れていると一気に動く
- キーを押しっぱなしにすると端末のキーリピートの速さで指令が飛ぶ。端末ではキーを離したことが分からないので、
  回転は「押している間だけ回る」ではなく、止めるまで回り続ける
- servo_teleop を `kill` した場合や device_manager が先に止まった場合は停止指令が届かない。止まらなければ `F`
- 範囲の定数は `protocol.py` の `SERVO_*` (device_manager と同じ)

## ファイル構成

```
mocube_bridge/
├── protocol.py         # パケットの分解・応答/KRS 指令の組み立て (ROS 非依存)
├── device_registry.py  # MAC -> Device の台帳, ID 払い出し, 永続化, タイムアウト (ROS 非依存)
├── device_manager.py   # ROS ノード: UDP ソケット, コマンド振り分け, /modules への変換, /servo_commands の転送
├── log_title.py        # 終了時にログファイルの名前へタイトルをつける (ROS 非依存)
├── teleop_state.py     # servo_teleop のカーソル、角度/回転モード、送った指令の管理 (ROS 非依存)
└── servo_teleop.py     # ROS ノード: curses の画面とキー操作 -> /servo_commands
test/
├── test_protocol.py
├── test_device_registry.py
├── test_teleop_state.py
├── test_log_title.py
└── test_flake8.py / test_pep257.py / test_copyright.py (ament 標準)
```

## 処理の流れ

`DeviceManager.__init__`:

1. パラメータ読み込み
2. `DeviceRegistry.load()` — 台帳ファイルを読む。ファイルが無ければ空で開始、**壊れていたら例外で起動失敗**
3. UDP ソケットを `0.0.0.0:<port>` に bind (SO_BROADCAST, ノンブロッキング)
4. `/servo_commands` の subscription と `publish_period` のタイマーを作る

タイマー (`_on_timer`) ごとに:

1. ソケットから受信できるだけ (最大 100 パケット) 読み、`_handle_datagram()` へ
2. `registry.update_online()` — `timeout` を超えたモジュールを offline に
3. 全モジュールを `Modules` にして publish

`_handle_datagram()`:

1. `protocol.parse_packet()` — `COMMAND,<MAC>,...` に分解。MAC は大文字化。2 フィールド未満は捨てる
2. `self._handlers[command]` を呼ぶ。未知のコマンドは debug ログだけ出して無視
3. ハンドラ内で `ProtocolError` が出たら warning ログを出して捨てる (ノードは落ちない)

| コマンド | ハンドラ | 処理 |
|---|---|---|
| `REGISTER` | `_on_register` | `get_or_register()` → `servos` と `currents` を空に戻す (起動しなおしたので、次の SERVO でストレッチの結果をまたログに出す) → `ID,<id>` を送信元に返す、info ログ |
| `HEARTBEAT` | `_on_heartbeat` | `get_or_register()` → `ACK,<id>` を返す → `last_seen` 更新・online |
| `NEIGHBOR` | `_on_neighbor` | 引数を検証 (`ch` は 0..2) → `get_or_register()` → 面 `FACES[ch]` を `[address, 今]` に更新 |
| `SERVO` | `_on_servo` | 引数を検証 (`o` / `x` / `-` が 6 文字ずつ) → `get_or_register()` → `servos` を上書き。失敗したサーボの組が変わったら warning ログ、ストレッチが全台成功になったら info ログ (`Stretch written to all 6 servos on module ID=...`) を 1 回 |
| `CUR` | `_on_current` | 引数を検証 (-1..127 の整数が 6 個) → `get_or_register()` → `currents` を上書き (`/modules` の `servo_currents`。向きつきに直した値を `servo_currents_signed` にも出す) |

どのコマンドも未登録の MAC なら新規登録します (REGISTER を取りこぼしても HEARTBEAT で登録される)。

## DeviceRegistry (台帳)

- `devices`: `MAC -> Device` の dict (登録順 = `/modules` の並び順)
- `Device`: `mac`, `id`, `addr`, `last_seen`, `online`, `neighbors` (`{"u": [address, t], "r": ..., "f": ...}`),
  `servos` (サーボ 0..5 の `(stretch, command)`、値は `ServoResult`。SERVO を受けるまで空), `servos_t`、`currents` (サーボ 0..5 の電流、読まなかったら -1。CUR を受けるまで空), `currents_t`。`servos` / `currents` は台帳ファイルに保存しない
- ID の払い出し: 新しい MAC が来たら `_next_id` を付けて +1。`_next_id` は起動時に「台帳の最大 ID + 1」(空なら 0)。
  ID は再利用しない (台帳から消さない限り)
- 保存: **新規登録したときだけ** `device_file` に `{MAC: ID}` を ID 順で書く。HEARTBEAT ごとには書かない
- 読み込み: MAC と ID だけを使う (以前の形式なら `addr` も)。全台 offline、`last_seen` = 起動時刻、隣接は未受信 (-1) から始まる
- `online`: HEARTBEAT を受けたら true、`now - last_seen > timeout` で false
- `neighbors`: NEIGHBOR で上書きされるだけで、**時間が経っても消えない**。意図した仕様で、
  古い情報を無視する判断は `/modules` を読む側 (接続状態を推定するノードを別に作る予定) で `t` を見て行う

### 対応表の形式 (`config/module_ids.json`)

```json
{
    "7C:E8:B1:E3:5E:44": 0,
    "DC:54:75:C8:D8:80": 1
}
```

MAC -> ID だけを ID 順に書きます。WS の git で管理するので、PC を変えても同じ ID になります。
新しいモジュールを登録すると device_manager が書き足すので、**その変更をコミットして push してください**
(別の PC で同じ時期に別のモジュールを登録すると同じ ID になりうるので、登録したらすぐ push する)。
以前の `~/.ros/mocube/devices.json` の形式 (`{"MAC": {"id": 0, "addr": ...}}`) も読めます。
ID が重複していたり整数でなかったりすると、起動時に例外で止まります。

ID を振り直したいときはノードを止めてから手で編集します。
ID を変えたモジュールは、次の HEARTBEAT への `ACK,<新ID>` で自動的に新しい ID に切り替わります (リセット不要)。

`/servo_commands` を受けたとき (`_on_servo_commands`)、`commands` を先頭から順に:

1. `to_servo_packet()` でパケットにする

   | `mode` | `servo` | パケット |
   |---|---|---|
   | `POSITION` | 0..5 | `KRS,setPos,<servo>,<angle>` (`angle` は -135..135 [deg]、ICS の値への変換はファーム)。`watchdog` が true なら `KRS,setPosWd,<servo>,<angle>` |
   | `FREE` | 0..5 | `KRS,setFree,<servo>` |
   | `FREE` | `ALL_SERVOS` (-1) | `KRS,setFreeAll` |

   範囲外や未知の `mode` は `ProtocolError` になり、warning ログを出してその指令だけ捨てる
2. `_send_to_module()` — `registry.find_by_id()` でモジュールを引き、`(device.addr, port)` に送る。
   台帳に無い ID は warning ログを出して捨てる

- 送り先は台帳の `addr` (最後にパケットを受けた IP) なので、offline のモジュールにも送る (届くかは分からない)
- 範囲の定数 (`SERVO_COUNT` など) は `protocol.py`。ファームの `Config.h` を変えたらこちらも合わせる

## テスト

```bash
colcon build --packages-select mocube_bridge
colcon test --packages-select mocube_bridge && colcon test-result --verbose
```

`protocol.py` と `device_registry.py`、`teleop_state.py` は ROS 無しで単体テストできます (時計は `clock` 引数で差し替え)。

実機無しで動作を見るには、ノードを起動して別ターミナルから疑似パケットを送ります:

```bash
python3 -c "
import socket; s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.settimeout(1)
s.sendto(b'REGISTER,AA:BB:CC:DD:EE:FF', ('127.0.0.1', 5000)); print(s.recv(64))
s.sendto(b'NEIGHBOR,AA:BB:CC:DD:EE:FF,1,3', ('127.0.0.1', 5000))"
ros2 topic echo --once /modules
```

## デバッグ

| 症状 | 原因の候補 |
|---|---|
| `OSError: [Errno 98] Address already in use` で起動失敗 | 別の device_manager (や他のプロセス) が同じ `port` を使っている。`ss -ulpn \| grep 5000` |
| `json.decoder.JSONDecodeError` / `ValueError` で起動失敗 | 対応表が壊れている / ID が重複・整数でない。空の対応表で起動すると既存モジュールと ID が衝突するので、わざと落としている |
| `Loaded 0 devices` なのに既存モジュールがある | ログのパスを確認。`device_file` で別の (または存在しない) 対応表を指定している、WS の外にインストールした (`~/.ros/mocube/devices.json` を読む) |
| ログに何も出ない (REGISTER が来ない) | パケットが届いていない。`sudo tcpdump -i any -n udp port 5000`。同じサブネットか、FW、WSL2 なら mirrored モード |
| `Bad packet from ...: NEIGHBOR ...` | ファームと PC でプロトコルがずれている (ch が 0..2 外、引数不足) |
| online が勝手に false になる | HEARTBEAT が `timeout` 秒来ていない。Wi-Fi の取りこぼし、モジュールのループ停止 (サーボ応答待ちなど) |
| モジュールの ID が勝手に変わった | 台帳上の ID とモジュールが持っていた ID が違ったので、ACK で PC 側に合わせた (台帳を消した/別の台帳で起動した)。モジュールのシリアルに `ID changed by ACK` が出る |
| `/modules` の `addr` が古い | `addr` は最後にパケットを受けた送信元。DHCP で変わっても次のパケットで更新される |

ログ出力は `rclpy` のロガー (`[device_manager]`)。未知コマンドのログは debug レベルなので、
見たいときは `--ros-args --log-level device_manager:=debug`。
