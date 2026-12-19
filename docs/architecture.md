# 仕組み

## サービスの配置

新しい配置（ADR 0002・0004）に移したサービスは、mini-pc の `~/services/compose.yml` の1ファイルにまとめて定義しています。データと秘密情報はサービスごとに `~/services/<サービス名>/data/`・`secrets/` に置きます。今は Bifrost・trading-studio・plant-diary・auto-diary がこの配置で、他のサービスは順次移します。

画面のあるサービスは `127.0.0.1` にだけ公開し、Tailscale Serve で tailnet 内へ HTTPS で公開します。

| サービス | mini-pc 上のポート | Tailscale Serve のポート |
|----------|------|------|
| trading-studio | `127.0.0.1:3000` | 443 |
| plant-diary | `127.0.0.1:8080` | 10000 |
| Bifrost 管理画面 | `127.0.0.1:18080` | 8443 |
| auto-diary | `127.0.0.1:8081` | 10001 |

## 日記（auto-diary）

`~/services/auto-diary/data/<日記の種類>/` に置かれた Markdown を、Caddy が開くたびに HTML にして見せます（ADR 0012）。日記の種類はゲームのプレイ日記（`game-play/`）から始め、自動で作る日記などを後から足せます。トップページは種類ごとの見出しと、その下の2階層までにある `README.md`（目次）の一覧です。雛形と CSS は `files/auto-diary/layout/` にあり、置き換えるだけで反映されます。Caddyfile を変えたときは、compose のラベルに入れたハッシュが変わり、コンテナが作り直されます。Caddy の版は `tasks/auto-diary.yml` の `auto_diary_caddy_version` で固定しており、自動更新はしません。

日記は Google ドライブの受け取りフォルダから取り込みます（本番だけ）。`auto-diary-pull.timer` が15分ごとに `/usr/local/sbin/auto-diary-pull` を動かし、1回ぶんのフォルダにある指示ファイル（`changes.yml`）のとおりに `data/` を変えます（ADR 0015）。

```
<受け取りフォルダ>/
  <1回ぶんのフォルダ（名前は自由）>/
    changes.yml          指示ファイル。最後に置く
    ...                  指示から参照するファイル（置き方は自由）
  _sitemap.txt           mini-pc が書く。data/ のファイル一覧
  _last-pull.txt         mini-pc が書く。直近の取り込み結果
  _md/                   mini-pc が書く。data/ の .md の写し
```

指示ファイルは、操作を上から順に並べた YAML です。パスは、参照するファイルは1回ぶんのフォルダから、それ以外は `data/` からの相対パスで書きます。

```yaml
- add: files/04.png                         # 新しく置く（すでにあれば見送り）
  to: game-play/games/some-game/2026-12-19/04.png
- replace: files/README.md                  # 置き換える（無ければ見送り）
  to: game-play/games/some-game/README.md
- append: files/afternoon.md                # 末尾に足す（無ければ見送り）
  to: game-play/games/some-game/2026-12-19/index.md
- delete: game-play/games/some-game/2026-12-18/03.png   # ファイルかフォルダを消す
- move: game-play/games/some-game/2026-12-18-2          # ファイルかフォルダを移す（先にあれば見送り）
  to: game-play/games/some-game/2026-12-18
```

- 反映の前に、指示を順に当てたつもりですべて確かめます。1つでもおかしければ（参照するファイルが無い、`..` や `data/` の外を指す、日記の種類のフォルダごと消す・移す、など）、そのまとまりは何も変えずにドライブに残し、理由を `_last-pull.txt` に書きます
- 反映したらドライブ側をゴミ箱へ移します。指示に出てこないファイルは取り込みません
- 消したもの、置き換え・追記の前のものは `~/services/auto-diary/trash/<日時>-<まとまり>/` に元のパスで残し、30日たったら片づけます。表示には出ません
- 確かめと反映は `/usr/local/sbin/auto-diary-apply`（`files/auto-diary/auto-diary-apply.py`）が行います

日記を置く側（Claude など）は mini-pc を見られないため、結果を受け取りフォルダの直下へ書き戻します（ADR 0014・0016）。直下のファイルと、名前が `_` で始まるフォルダは取り込みの対象になりません。

- `_sitemap.txt`: `data/` の全ファイルのパス・バイト数・更新日時（取り込んだ時刻、JST）。実行のたびに上書きします。置く前に読めば、どこに何があるか（目次の `README.md` を書き換えるときの元の場所など）が分かります
- `_last-pull.txt`: 直近の取り込み結果。まとまりごとに「取り込んだ」「取り込まない（理由）」「待っている（`changes.yml` がまだ無い）」を書きます。`changes.yml` のあるまとまりを扱った回だけ上書きし、待っているだけの回は前回の結果を残します
- `_md/`: `data/` の `.md` だけの写し（`data/` と同じ形）。実行のたびに `data/` にそろえ、消えた `.md` は写しからも消します。目次や前の日の本文を、今の中身から直して `replace` で置くために使います。ここを書き換えても `data/` には反映されません

## AI の呼び出し（Bifrost）

アプリは Docker ネットワーク `ai` に参加し、`http://bifrost:8080` を Bifrost が発行した仮想キーで呼びます（ADR 0003）。本物の API キーは Bifrost の中にだけあります。ただし plant-diary はまだ移していないため、`gemini_api_key` を直接使います。Bifrost のバージョンは `tasks/bifrost.yml` の `bifrost_version` で固定しており、自動更新はしません。

## 自動デプロイ

main の変更は GitHub Actions（`.github/workflows/deploy.yml`）が本番の mini-pc へ適用します（ADR 0011）。mini-pc には Ansible を置きません。

1. main への push、毎日 04:00 JST、手動実行のいずれかでワークフローが動く
2. GitHub のランナーが Tailscale の一時ノード（`tag:ci`）として tailnet に入る。GitHub が発行する短命トークンで認証するので、GitHub に Tailscale のシークレットは置かない
3. Tailscale SSH（tailnet 経由の ssh を、鍵ではなく Tailscale の ACL で許可する仕組み）で mini-pc に入り、`make deploy-production` と同じ処理（NAS へのバックアップ → playbook の適用）を行う

秘密と接続先は GitHub の Environment `production` に置き、使えるブランチを main に絞っています。fork の PR や他のブランチからは読めません。自動実行ではパスワードを入力できないため、本番の接続ユーザーの sudo はパスワード無しにしています。staging には自動デプロイを入れません（ADR 0010）。

Actions のログは誰でも読めます。秘密を扱うタスクには `no_log: true` を付けてください。

## コンテナの自動更新

plant-diary・health-connect-converter・trading-studio は [nicholas-fedor/watchtower](https://github.com/nicholas-fedor/watchtower)（`containrrr/watchtower` のメンテ継続フォーク。ADR 0001）により5分間隔で自動更新されます（Bifrost は対象外）。イメージはすべて公開で、GHCR へは認証なしで取得します（ADR 0013）。

## OS の自動更新

OS と apt で入れたミドルウェア（Tailscale・Docker など）は、Ubuntu 標準の unattended-upgrades が毎日 5:00 JST に更新します（ADR 0008）。

- Ubuntu 公式の更新は、公開から7日たったものだけを入れます（snapshot.ubuntu.com の「7日前の時点」を参照）。セキュリティ修正は7日を待たず、次の 5:00 の実行で入れます
- Tailscale・Docker は公開後すぐの版が入ります
- snapshot.ubuntu.com に繋がらない日は、Ubuntu 公式の通常の更新を見送ります（セキュリティ修正と Tailscale・Docker は入ります）
- 再起動が必要な更新のときは、更新の直後に自動で再起動します

## バックアップ

各サービスの `data/`（日記の本文・画像・動画を含む）を、NAS の SMB 共有 `mini-pc-backup` へ restic で毎日 3:30 にバックアップします（ADR 0005）。プレイブックの適用の最初にも1回取り、失敗したら適用を止めます。

世代は日次7・週次4・月次12を残します。同じ日に複数回取った場合は、その日の最後の1つが残ります。残さない世代のデータが NAS から実際に消えるのは、毎週日曜の点検（`mini-pc-backup-check`）のときです。
