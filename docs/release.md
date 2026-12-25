# Windows 64bit 版の配布

## 初回の設定と動作確認

GitHub の Settings → Actions → General で Actions と使用アクション
（actions/checkout、setup-python、upload-artifact、download-artifact、astral-sh/setup-uv）を許可する。
既定権限は読み取りでよい。組織ポリシーとタグの ruleset で公開ジョブの
`GITHUB_TOKEN` による contents 書き込みと `siren6_*` の新規作成が可能か確認する。PAT は不要。
main とワークフロー変更はレビューで保護する。

1. マージ前は PR の Windows CI を確認する。2.10.0 で試験ビルド後、開発版を再ビルドする。
   成功した実行の Summary → Artifacts → `windows-<SHA>` を保存する。PR の SHA はテスト用マージコミット。
2. 外側の ZIP を開き、PowerShell で `Get-FileHash .\siren6_helper.zip` の値を
   同梱の `.sha256` と実行 Summary の値に照合する。内側の ZIP を新しい場所に展開する。
3. `siren6_helper\siren6_helper.exe` を起動し、バージョン表示、OBS の HTML、
   キャプチャ、OCR、Spout、更新元の設定を保った上での旧版からの移行を実機で確認する。
   CI では実機接続を行わず、Qt 初期化、OpenCV・ONNX Runtime・SpoutGL 読込と版番号を検査する。
4. 手動実行には既定ブランチへのワークフロー導入が必要。マージ後は最初に main で
   build-only を試し、正式番号の ZIP を同様に確認する。別実行の ZIP は同一バイト列とは限らない。

## 次のリリース

[Actions → Windows Release](https://github.com/dj-kata/siren_helper/actions/workflows/release.yml)
→ Run workflow で main を選ぶ。実行開始時の SHA がビルド・公開対象になる。
version に未使用の半角数字 X.Y.Z（例 2.6.0、各成分 0～65535、余分な先頭ゼロなし）を入力する。
title は任意で「シレン6版v2.6.0」の後ろに追加される。試験公開の場合のみ prerelease をオンにする。
自動更新は全ページのシレン6安定版から版番号が最大のものを選ぶ。公開順には依存しない。
最新版に siren6_helper.zip がない場合は古い版に戻らず、今回の更新を見送る。
途中の通信失敗時も取得済みの一部だけで更新を案内しない。
旧クライアントは prerelease を拾う可能性がある。

| mode | 動作 |
| --- | --- |
| build-only | 作業ブランチも可。テスト・ビルド・検証・Artifact 保存まで。既存番号も再ビルド可 |
| draft（既定） | main 限定。検証済み ZIP と SHA256 を添付した非公開の下書きを作る |
| publish | main 限定。ZIP と .sha256 それぞれのアップロード状態・サイズ・SHA256 一致を確認後、タグを作成し自動公開する |

通常は draft を選び、Releases → Draft → Edit で自動生成ノートから他製品の変更を除き、
必要な移行手順を追記する。添付物と対象 SHA を照合し、公開時に Publish release を押す。
新しいタグ `siren6_2.6.0` は下書き保存時には作られず、画面から公開するときに作成される。
公開前に同名タグが別途作られていた場合は中止する。publish モードは明示的にタグを先に作る。
既存 Draft を publish モードで再利用することはできない。
[GitHub のリリース管理](https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository)
と [Release API](https://docs.github.com/en/rest/releases/releases#create-a-release) も参照。

## ローカルと再ビルド

Windows x64、Git for Windows、uv、Python 3.11 を用意し、クリーンな Git checkout で実行する。

```powershell
$env:UV_PROJECT_ENVIRONMENT = ".venv-win"
uv sync --locked --python 3.11
uv run --locked python -B -m unittest discover -s misc
uv run --locked python scripts/package_windows.py
```

[WSL の make / make build](wslc-devcontainer.md) も同じ処理を使う。
出力はルートの siren6_helper.zip と siren6_helper.zip.sha256。以前の展開済みフォルダは変更しない。
配布には Git 管理対象の現在の作業ファイルを使う。未追跡の追加データは含まれない。
Git がなくてもアプリの版取得は可能。開発版は 0.0.0.dev0。uv の 0.1.0 は依存管理専用で更新不要。
正式番号は一時ディレクトリ内の version.txt に書かれ、cx_Freeze・アプリ・exe（末尾 .0）に反映される。
リポジトリの version.txt は編集しない。

導入後のタグを再現する場合は別の checkout で次を実行する。依存版と版番号の再現が目的で、
ビルド時刻等の違いによるハッシュ差はあり得る。導入前のタグは当時の Makefile を参照する。

```powershell
git fetch --tags
git switch --detach siren6_2.6.0
$env:UV_PROJECT_ENVIRONMENT = ".venv-win"
uv sync --locked --python 3.11
uv run --locked python scripts/package_windows.py --version 2.6.0
```

## 途中で失敗したら

- テスト・ビルド・ZIP・Artifact 検証失敗時は公開ジョブが実行されない。失敗ステップのログを確認し、
  修正後に build-only からやり直す。ローカルには前回成功時の ZIP が残る場合がある。
- 同一番号は直列化される。重複エラー時は Releases の下書きも含め、タグと対象 SHA を確認する。
  既存タグ・公開版を上書きしない。別の変更には新しい番号を使う。
- 添付失敗時は非公開のままにする。同じ実行の Artifact が残っていれば SHA256 を検証し、
  対象 SHA が一致する自分の下書きに不足分だけ追加する。不一致なら公開せず別番号で再検証する。
- タグ作成後に公開が失敗した場合は Releases の公開状態を確認する。
  `git ls-remote origin refs/tags/siren6_2.6.0` の SHA、実行 SHA、両添付物が一致する場合のみ
  既存下書きを画面から公開する。権限不足なら Actions 設定と ruleset を確認する。
