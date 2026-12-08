# ウェザーニュースProの天気図：しくみと準備・取得手順

> この文書はAI（Muse）が読むための手順書です。人が読む必要はありません。使い方は README を見てください。

この文書は、利用者とMuseの両方が読むためのものです。

**ウェザーニュースのデータは2種類あり、扱いが違います。**

| 種類 | 中身 | ログイン | GitHub | 取得するところ |
|---|---|---|---|---|
| 公開地図 | 積雪深・雨雪レーダー | 不要 | **不要** | Museの作業環境（pipeline/fetch.py） |
| **Pro天気図（この文書）** | MSM・ECMWF・GFSの天気図（地上気圧・850・700・500hPa） | 有料会員のID・パスワード | **必要** | 利用者本人の非公開GitHubリポジトリの自動処理 |

どちらも **任意・同意制** です（docs/rules.md の「1-4-1」、手順書「4-2」）。

---

## 1. しくみ（作者のアプリと同じ方法）

1. 利用者本人の **非公開** GitHubリポジトリに、天気図を取る自動処理（`.github/workflows/fetch-maps.yml` と `pipeline/wni_pro/fetch-maps.mjs`）を置きます。ウェザーニュースのID・パスワードは、そのリポジトリの **Secrets** に保存します。
2. 更新のたびに、Museが `pipeline/wni_pro/github_maps.py` で、その自動処理を起動します。GitHubのサーバー上の自動ブラウザがウェザーニュースProにログインし、天気図の画像を取って、画像と一覧（manifest.json）をzipにまとめます（2〜3分）。
3. Museがそのzipを受け取り、`pipeline/maps.py` で整理して、アプリに載せます。

### 取る範囲（fetch-maps.mjs）
- 各モデルの最新の回の一覧（`/api/contents/wxdata/pm_draw/{モデル}/latest.json`）を読み、画像（`/api/contents/wxdata/pm_draw/{モデル}/{要素}/{初期時刻UTC YYYY/MM/DD/HH}/target_{対象時刻UTC YYYYMMDDhhmm}.webp`）を取ります。
- MSM：3時間ごと（00・12UTCの回はFT78まで、それ以外はFT39まで）。ECMWF：FT72まで3時間ごと、以降6時間ごと（00・12UTCの回はFT240まで、06・18UTCの回はFT90まで）。GFS：FT72まで3時間ごと、以降6時間ごと、FT120まで。
- 最新の回にまだ無い時刻は、新しい回から順に数回前まで遡って補います。今より1時間以上前の対象時刻は取りません。同時に問い合わせるのは6件まで。
- 実測（2026年12月6日）：1回で404枚、zip約26MB。
- 画像による確認（CAPTCHA）が出たら、突破せずに止めます（manifest.json の status が `captcha`）。

---

## 2. 利用者の準備（最初に1回だけ。人が行う）

GitHubのアカウントが必要です（無料）。パソコンのブラウザで行うのが確実です。**アプリを作ったあと、Museに「WNI天気図を追加して」と頼むと、この準備を1つずつ案内し、最後にうまくできたかを確かめます（docs/ai/add_wni_pro.md の W2）。** 以下は、その内容を一覧にしたものです。

### 2-1. 自分用の非公開リポジトリを作る
1. このプロジェクトの公開リポジトリのページを開き、右上の **「Use this template」→「Create a new repository」** を押します。
2. Repository name は `bc-weather-maps` など、**Private（非公開）** を選んで作成します。
   - 必ず **Private** にしてください。天気図の画像が公開されてしまうのを防ぐためです。

### 2-2. ウェザーニュースのID・パスワードを保存する
作った非公開リポジトリで **Settings → Secrets and variables → Actions → New repository secret** を開き、次の2つを登録します。
- `WNI_ID`：ウェザーニュースProのログイン用メールアドレス
- `WNI_PASSWORD`：パスワード

### 2-3. 試しに1回動かす
**Actions → fetch-maps → Run workflow** で、mode を `test` にして実行します。2〜3分後に緑のチェックが付けば成功です（失敗したら、Summary に出る文言を見てください）。

### 2-4. Museが使う「鍵」を作る
GitHubの **Settings（右上のアイコンから）→ Developer settings → Personal access tokens → Fine-grained tokens → Generate new token** で、次のとおり作ります。
- Token name：`bc-weather-muse` など
- Expiration：1年など（期限が来たら作り直します）
- Repository access：**Only select repositories** で、2-1で作った非公開リポジトリ **1つだけ** を選ぶ
- Permissions → Repository permissions：**Actions を「Read and write」**（Metadata は自動で Read-only になります。ほかは付けない）

作った鍵（`github_pat_` で始まる文字列）は、画面を閉じると二度と表示されないので、次の2-5で預けるまで閉じないでください。

### 2-5. Museに預ける
Museの保管の仕組みに、次の2つを預けます。
- `GITHUB_TOKEN`：2-4の鍵
- `GH_REPO`：2-1のリポジトリ（例 `yourname/bc-weather-maps`）

これで準備は終わりです。Museが確認のうえで天気図の機能を有効にし、以後の更新で天気図も取るようになります。

---

## 3. Museの手順（更新のたびに。手順書2-2b）

前提：`options.json` の `wni_pro_maps.enabled` が true で、`GITHUB_TOKEN` と `GH_REPO` が安全な保管の仕組みに預けてある。どちらかが欠けていたら天気図は取らず、報告で「天気図の準備（docs/ai/wni_pro_maps.md の2）が必要」と伝える。

1. work/ で、`GITHUB_TOKEN` と `GH_REPO` を環境変数として渡し、
   `python3 ../repo/pipeline/wni_pro/github_maps.py maps_src`
   を実行する（起動→待つ→zipを受け取って maps_src/ に展開。通常2〜3分、最長15分）。
   - 終了コード 0：成功。`status=ok 画像404枚 …` のように、モデル×要素ごとの枚数が出る。
   - 終了コード 2：画像による確認で止まった。**やり直さない。** 天気図は前回分のまま、報告で知らせる。
   - 終了コード 1：失敗（スクリプトが1回だけやり直し済み）。天気図は前回分のまま、表示された文言を報告する。
   - 「GitHub API エラー 401」は鍵の期限切れや権限不足。利用者に2-4・2-5のやり直しを頼む。
2. `state/maps_index.json` があれば work/ に写し、`python3 ../repo/pipeline/maps.py maps_src maps_index.json`（無ければ最後の引数なし）。
3. `pub/maps_files.txt` のファイルを `site/` に写し、`pub/maps_remove.txt` のファイルを `site/` から消す。`pub/maps/index.json` を `state/maps_index.json` に写す。
4. 手順書2-4（embed.py）でアプリを作り直して公開する。
5. `maps_src/` は消す（天気図の画像を作業環境に残さない）。

### 報告（利用者から「天気図が出ない」と聞かれたときなど、原因を調べるとき）
利用者には、次の表を元に、どの段階で何が起きたかを分かる言葉で短く伝える（表そのものは送らない）。

| 段階 | 結果 |
|---|---|
| 起動・待ち | 実行のID、かかった時間 |
| 受け取り | github_maps.py の表示（status と枚数） |
| 整理 | maps.py の表示 |
| 公開 | アプリの大きさ（embed.py の表示） |

### ページが重すぎる場合
天気図を入れると、アプリのページは約40MBになります（実測）。公開できない、または開くのが極端に遅い場合は、`embed.py` に `--maps-hours 72` を付けて、天気図を72時間先までに絞ります（数字は変えられます）。絞ったことを報告に書きます。
