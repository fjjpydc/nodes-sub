# 免费节点 + WARP 订阅

自建订阅：GitHub 公开聚合源亚洲节点（日/韩/港/新）经 mihomo delay 实测筛选约 40 个，
加自己用 wgcf 注册的免费 WARP（优选 3 个入口 IP + 日本借道 WARP-JP）。

## 订阅链接

用 jsdelivr 钉 commit 版本（不要用 @main，缓存约 12 小时）：

```
https://testingcf.jsdelivr.net/gh/<用户名>/<仓库>@<commit版本号>/sub.yaml
```

commit 版本号见仓库最新提交，或 Actions 运行 Summary。

## 结构

- `自动优选`：免费节点 url-test 自动选最低延迟（不按地区分组）
- `WARP优选`：fallback，顺序 WARP-JP → WARP-1 → WARP-2 → WARP-3
  （共用同一私钥，所以不用 url-test，避免并发握手干扰；日本节点全挂自动退直连）
- `日本借道`：隐藏的日本节点 url-test 组，WARP-JP 经它借道，避免直连被绕去洛杉矶（colo=LAX）
- 规则：`GEOIP,CN,DIRECT`，其余走节点

家里直连 WARP 若不慢（延迟 <200ms、colo 不是 LAX），可把 `WARP优选` 顺序改成
WARP-1 → WARP-2 → WARP-3 → WARP-JP。

## 更新

Actions → build-sub → Run workflow。每次运行会重新拉节点实测、重新注册 WARP、重新扫入口 IP，
并把新的 `sub.yaml` / `report.json` 提交回仓库。更新后用新 commit 号拼订阅链接。

## 注意

- 本仓库是公开的（jsdelivr 需要），`sub.yaml` 里含 WARP 私钥，任何人拿到链接都能用这个
  WARP 账号。只是免费账号、无绑卡，但不要把链接到处发；泄露了就重跑一次 workflow 换新账号。
- 免费节点是陌生人运营的，可能记录/篡改流量。不要用它登银行、支付、重要账号。
- 延迟是在 GitHub Actions runner 上测的，不是家里宽带，排序仅供参考；
  客户端里 `自动优选` 会按你本地延迟重新选。
