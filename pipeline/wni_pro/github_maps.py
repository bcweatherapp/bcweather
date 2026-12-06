"""ウェザーニュースProの天気図を、利用者本人の非公開GitHubリポジトリの自動処理（GitHub Actions）で取得して受け取る（任意・同意制）

作者のアプリと同じ方法です（docs/ai/wni_pro_maps.md）。ブラウザは使いません。
GitHub側：利用者の非公開リポジトリで .github/workflows/fetch-maps.yml が、Secrets の WNI_ID・WNI_PASSWORD でログインして画像を取る。
このスクリプト：その自動処理を起動し、終わるまで待ち、結果のzipを受け取って展開する。

必要な環境変数（Museの安全な保管の仕組みから渡す。値を表示・保存しない）：
  GITHUB_TOKEN … 利用者の非公開リポジトリ1つだけに限った、読み書き権限の鍵（Actions: Read and write）
  GH_REPO      … 利用者の非公開リポジトリ（例 yourname/bc-weather-maps）
使い方：
  python3 github_maps.py <展開先フォルダ>            起動→待つ→受け取る（mode full）
  python3 github_maps.py <展開先フォルダ> --latest   起動せず、最後に成功した実行の結果だけ受け取る
  python3 github_maps.py <展開先フォルダ> --test     試し（mode test：ログインと1枚だけ）。準備の確認に使う
終了コード：0 成功／1 失敗／2 画像による確認（CAPTCHA）で止まった（やり直さない）
"""
import io, json, os, sys, time, zipfile
from datetime import datetime, timezone
import requests

if len(sys.argv) < 2:
    sys.exit(__doc__)
OUT = sys.argv[1]
LATEST = "--latest" in sys.argv
MODE = "test" if "--test" in sys.argv else "full"
TOKEN, REPO = os.environ.get("GITHUB_TOKEN"), os.environ.get("GH_REPO")
if not TOKEN or not REPO:
    sys.exit("環境変数 GITHUB_TOKEN と GH_REPO が必要です（docs/ai/wni_pro_maps.md の準備）")
API = f"https://api.github.com/repos/{REPO}"
S = requests.Session()
S.headers.update({"Authorization": f"Bearer {TOKEN}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28", "User-Agent": "bc-weather"})
WF = "fetch-maps.yml"


def j(r):
    if r.status_code >= 400:
        raise SystemExit(f"GitHub API エラー {r.status_code}: {r.text[:200]}")
    return r.json() if r.text else {}


def dispatch_and_wait():
    started = datetime.now(timezone.utc)
    ref = j(S.get(API)).get("default_branch", "main")
    r = S.post(f"{API}/actions/workflows/{WF}/dispatches", json={"ref": ref, "inputs": {"mode": MODE}})
    if r.status_code != 204:
        raise SystemExit(f"起動できませんでした {r.status_code}: {r.text[:200]}")
    run = None
    for _ in range(30):  # 起動した実行を探す（最大約1分）
        time.sleep(2)
        runs = j(S.get(f"{API}/actions/workflows/{WF}/runs", params={"event": "workflow_dispatch", "per_page": 5})).get("workflow_runs", [])
        cand = [x for x in runs if datetime.fromisoformat(x["created_at"].replace("Z", "+00:00")) >= started.replace(microsecond=0)]
        if cand:
            run = cand[0]; break
    if not run:
        raise SystemExit("起動した実行が見つかりませんでした")
    print("実行", run["id"], "を起動しました。終わるまで待ちます（通常2〜3分、最長15分）")
    t0 = time.time()
    while run["status"] != "completed":
        if time.time() - t0 > 15 * 60:
            raise SystemExit("15分たっても終わりませんでした")
        time.sleep(12)
        run = j(S.get(f"{API}/actions/runs/{run['id']}"))
    return run


def latest_success():
    runs = j(S.get(f"{API}/actions/workflows/{WF}/runs", params={"status": "success", "per_page": 5})).get("workflow_runs", [])
    if not runs:
        raise SystemExit("成功した実行がありません")
    return runs[0]


def download(run):
    arts = j(S.get(f"{API}/actions/runs/{run['id']}/artifacts")).get("artifacts", [])
    arts = [a for a in arts if not a.get("expired")]
    if not arts:
        raise SystemExit("結果のzipがありません（保存期間の1日を過ぎた可能性）")
    r = S.get(arts[0]["archive_download_url"], allow_redirects=True, timeout=300)
    if r.status_code != 200:
        raise SystemExit(f"zipを受け取れませんでした {r.status_code}")
    os.makedirs(OUT, exist_ok=True)
    zipfile.ZipFile(io.BytesIO(r.content)).extractall(OUT)
    return len(r.content)


run = latest_success() if LATEST else dispatch_and_wait()
if not LATEST and run.get("conclusion") != "success":
    print("実行が失敗しました（", run.get("conclusion"), "）。1回だけやり直します")
    run = dispatch_and_wait()
size = download(run) if (LATEST or run.get("conclusion") == "success") else 0
mf = os.path.join(OUT, "manifest.json")
if not os.path.exists(mf):
    sys.exit(1)
m = json.load(open(mf))
by = {}
for f in m.get("files", []):
    by[f"{f['model']}/{f['element']}"] = by.get(f"{f['model']}/{f['element']}", 0) + 1
lg = m.get("login") or {}
print(f"ログイン {'成功' if lg.get('ok') else '失敗'}・画像による確認 {'あり' if lg.get('captcha') else 'なし'}")
print(f"status={m.get('status')} 画像{m.get('count')}枚 zip{size//1048576}MB 実行の開始 {run.get('run_started_at')}")
print(" ".join(f"{k}:{v}" for k, v in sorted(by.items())))
for e in m.get("errors", []):
    print("エラー:", e)
if m.get("status") == "captcha":
    sys.exit(2)
sys.exit(0 if m.get("status") in ("ok", "partial") else 1)
