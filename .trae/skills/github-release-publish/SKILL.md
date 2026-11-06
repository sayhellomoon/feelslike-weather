---
name: github-release-publish
description: 本仓库（sayhellomoon/feelslike-weather，Qi温 安卓应用）的 GitHub 发布链路 SOP，涵盖代理连通、提交推送、Release 创建/更新、APK 上传、tag 移动与远端证据校验。当用户要求 git push、创建/修改 GitHub Release、上传 APK、移动版本 tag、检查更新相关发布操作时使用。不含 APK 本地构建（构建用 build-release.cmd）。
---

# Qi温 GitHub 发布链路 SOP（Windows + 本机代理）

固定事实：仓库 https://github.com/sayhellomoon/feelslike-weather.git（owner/repo = `sayhellomoon/feelslike-weather`）；本机**未安装 gh CLI**；git 已配置 `http.proxy=socks5h://127.0.0.1:7891`（Clash，HTTP 端口 7890）；凭据由 Git Credential Manager 存储（gho token）。

## 0. 铁律

- 只在用户**明确要求**时 commit / push / 建 Release / 移 tag；绝不 `--force` 推分支、绝不 amend、绝不改 remote
- 不动工作区未跟踪文件（build.py、test_device.py、dist/、apk/ 等按用户当次意图决定是否纳入，默认不纳入）
- 每一步"写操作"后必须拿到**远端可读证据**再汇报成功，禁止只凭命令 exit code 下结论
- PowerShell 5.1 中 git 命令**逐条执行**，不要用 `&&` 链式；git 进度走 stderr 会被包成 CLIXML 红字，属正常，看其中的 ref 更新行判断结果

## 1. 网络与凭据

```powershell
# 代理是否在线（7890/7891 LISTENING 即在线）
netstat -ano | findstr "127.0.0.1:789"
# git 走已配置的 socks5 代理，无需额外参数；仅当代理关闭时才试直连：
git -c http.proxy= -c https.proxy= ls-remote origin
# curl 走 HTTP 代理端口；api.github.com 也可 --noproxy "*" 直连（主域 github.com 直连常被重置）
curl.exe -L --proxy http://127.0.0.1:7890 ...
# 取 token（不落盘、不打印完整值）
$cred = ("protocol=https`nhost=github.com`n`n" | git credential fill)
$env:GHT = ($cred | Where-Object { $_ -like 'password=*' }) -replace 'password=',''
$h = @{ Authorization = "Bearer $env:GHT"; Accept = 'application/vnd.github+json' }
```

连接重置时按用户授权次数重试（通常 2 次）；仍失败则原样输出 git 报错并暂停，不要反复硬试或切换强推策略。

## 2. 推送提交

1. `git status --short` + `git rev-parse HEAD` 确认待推送对象
2. `git ls-remote origin refs/heads/master` 读远端头；远端必须是本地祖先（快进），否则停下报告分叉，禁止强推
3. `git push origin master`
4. 证据：再次 `git ls-remote origin refs/heads/master`，SHA 与本地 HEAD 完全一致；需要时用 API `/commits/master` 与 `/contents?ref=master` 核对文件 blob SHA（本地 `git rev-parse HEAD:<file>` 与远端 `contents[].sha` 一致）

## 3. 创建 Release + 上传 APK（REST API）

PowerShell 5.1 发 JSON 避坑（务必照做）：

- 含中文的 body **不要内联在命令里**（会被 GBK 损坏）：用 Write 工具写 JSON 文件 → 确认无 UTF-8 BOM（有 BOM 时 GitHub 返回 400 "Problems parsing JSON"；Write 工具产物可能带 BOM，用 `[IO.File]::WriteAllText(p, txt, [Text.UTF8Encoding]::new($false))` 去除）→ `curl.exe --data-binary "@file.json"` 发送
- **Release 资源（asset）文件名中的 CJK 字符会被 GitHub API 剥离**（实测 `Qi温-v1.4.2.apk` → `Qi.-v1.4.2.apk`，上传 query 与后续 PATCH 均如此）。APK 资源一律用 ASCII 名（如 `QiWen-vX.Y.Z.apk`）。应用内检查更新只读 `tag_name` 与 `html_url`，不依赖资源名
- 流程：POST `/releases`（tag_name、target_commitish=master、name、body）→ 取 release.id → POST `https://uploads.github.com/repos/<owner>/<repo>/releases/<id>/assets?name=<ASCII名>`（Content-Type: application/vnd.android.package-archive，body 为文件字节）→ 核对返回 `state=uploaded` 与 size 字节数

更新 Release 正文：PATCH `/releases/<id>`，只传需要改的字段；不传 name/body/assets 即不会改动它们。

## 4. 移动已关联 Release 的 tag（关键坑）

用户给出的三步（删远端 tag → 本地 `git tag -f vX <sha>` → push 新 tag）执行后，**GitHub 会自动把对应 Release 转为 draft**：`/releases/tags/<tag>` 返回 404，但按 id `/releases/<id>` 仍可取，且正文与附件都保留。必须补一步：

```powershell
# 最小 PATCH 重新关联并发布（不传 name/body/assets）
'{"tag_name":"v1.4.2","draft":false}' | Set-Content _relink.json -Encoding ascii -NoNewline
curl.exe -sS --noproxy "*" -X PATCH -H "Authorization: Bearer $env:GHT" `
  -H "Accept: application/vnd.github+json" -H "Content-Type: application/json" `
  --data-binary "@_relink.json" -o _resp.json -w "http=%{http_code}`n" `
  "https://api.github.com/repos/sayhellomoon/feelslike-weather/releases/<id>"
```

注意：本仓库原有 tag 是**轻量标签**（`git cat-file -t vX` = commit），重建时保持轻量，不要加 -a/-m。

## 5. 发布后校验清单（按证据强度排序）

1. `git ls-remote origin refs/tags/vX refs/heads/master` —— 两个 SHA 都等于目标提交
2. API `/releases/tags/vX`：draft=false、prerelease=false；`/releases/latest` 能取到（应用更新检查依赖它）
3. 正文长度与关键行（raw 拉取 README 或 release body 比对）、asset 的 id/name/size/state 与操作前一致
4. **源码快照已同步的最硬证据**：下载 zipball（`/releases/.../zipball/vX` 或 codeload），zip 内顶层目录名形如 `sayhellomoon-feelslike-weather-<短SHA>/`，短 SHA 必须是目标提交
5. 网络允许时下载 APK 比对 SHA-256（与本地 dist APK 一致）；github.com 主域被墙时以 uploads/API 返回的 state+size 为准

## 6. 收尾

- 删除所有临时 JSON/响应/下载文件（`_*.json`、`_*.zip` 等），`git status --short` 确认无污染
- 项目记忆（~/.trae-cn memory）记录版本号、versionCode、APK SHA-256、真机回归数据与本次新踩的坑
- 汇报必须区分：命令已执行 / 远端已证实，二者不可混为一谈
