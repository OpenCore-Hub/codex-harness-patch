# codex-harness-patch

以官方 Codex 版本维护 Harness usage 补丁。当前源码补丁发行 tag 为 **`codex-patch-0.172.0-20261129-3`**，固定官方提交 `3d86e43b075adeba2193ec5c22ac92f55afd82e6`。维护工具与 patch 使用同一发行身份，不使用独立工具版本或 R 编号。

仓库只包含维护工具源码、完整 patch、官方源码归档、SDK 源码、安装模板和回归程序。**不包含 CLI/helper 二进制、构建缓存、真实调用记录或历史验收证据，也不携带任何二进制生产资格。** 上游源码包是固定校验的官方源代码归档，不是预编译发行包。

## 获取和构建

需要 macOS arm64、正常模式的 Python 3.12+、Git、Xcode 命令行工具、Rust 1.99.1 和 zstd。首次 Rust 依赖缓存与链接需要足够空间；构建前强制检查至少 12 GiB 空闲，完整缓存还需要额外容量。生产验收另需 FFmpeg、mitmproxy 和用户单独提供的登录/供应商凭据。

```sh
git clone https://github.com/OpenCore-Hub/codex-harness-patch.git
cd codex-harness-patch
git checkout codex-patch-0.172.0-20261129-3
rustup toolchain install 1.99.1
python3 -B verify_release.py

# 自动回归、编译 CLI 和 helper、核对签名/schema，并验证 usage 三通道及历史重启
python3 -B scripts/build_and_test.py --source-mode bundled --out /tmp/codex-patch-build

# Git 模式：自动从官方仓库 clone/fetch 当前精确提交
python3 -B scripts/build_and_test.py --source-mode git --out /tmp/codex-patch-git-build
```

产物在指定目录的 `build/bin/codex` 和 `build/bin/codex-code-mode-host`；新生成的日志和验收记录也只写入该外部目录。单独运行 `maintain.py build --out /tmp/native-build` 时，产物位于 `/tmp/native-build/bin/`。CLI 和 helper 都由同一次 pinned Cargo recipe 从源码编译，不复制机器上已有二进制。

`--source-mode bundled` 默认使用 `source/source.tar.gz`；`git` 首次浅克隆裸仓库，之后 fetch 固定提交，使用独立缓存锁。Git 源码的路径、字节、执行权限和链接须与随包归档一致。两种模式都需要归档作为信任锚。`--git-cache` 可指定外部缓存；网络失败明确退出，不静默切换来源。`--offline` 仅用于依赖缓存齐备的 bundled 模式。helper 的 V8 静态依赖按官方 `setup-rusty-v8` 流程自动获取：校验固定源码中的 manifest SHA256，再校验 archive/binding 两个资产。依赖缓存默认位于 `~/.cache/codex-harness-patch/dependencies`，可用 `CODEX_HARNESS_DEPENDENCY_CACHE` 指定外部目录；这些上游构建依赖不进入本仓库。离线构建要求该缓存也已准备好。`--target-dir`、`--verified-source` 可复用外部缓存，但缓存源码须与已验证源码保持完整文件集合、内容、链接和执行权限一致；不忽略新增的 proto、include、隐藏文件或目录下的输入。缓存树先用 lstat 检查节点类型，拒绝 FIFO、socket、设备等特殊节点；保留与已验证源码一致的合法符号链接，并继续核对链接目标和权限。编译产物从本次 Cargo JSON 消息读取实际 executable 路径，支持配置 target triple，不按旧缓存路径猜测。

## 回归与自动化

```sh
python3 -B -m unittest discover -s tests -v
python3 -B maintain.py check --source-mode bundled --out /tmp/source-check
python3 -B maintain.py versions
```

完整构建入口强制执行维护工具回归、六类 Rust release 测试、CLI/helper 源码构建、签名和稳定/实验 schema 比较，以及 stdout/stderr/socket 上报、完成事件、持久化历史与重启读取。零匹配、测试失败或原始 quantity 字符串变化均不能通过；不调用付费供应商。

GitHub `Source regression` 在 push、PR 和 tag 上自动执行维护回归及两种源码检查。`Build native` 可手动触发，使用已配置的 **self-hosted / macOS / ARM64** runner 执行相同构建入口；runner 需要上述依赖和足够磁盘。仓库不安装或启动后台 runner。需要二进制时也可直接在本机运行上述一条构建命令；CI 产物仅作为临时 Actions artifact，不提交 Git、不自动发布为生产包。

## usage 合约与发行门禁

外部报告完全透传：`usage.v1`、quantity 字符串、未知字段、null、数组和独立重复上报保持原值；不推算单位、token、费用或预算。内置 imagegen 保留供应商原始 usage。支持 `CODEX_EXTERNAL_MODEL_USAGE_V1=` stdout/stderr marker、MCP 工具结果以及 `sdk/usage_reporter.py` 的本地 socket ACK/恢复。MCP 服务进程普通 stderr 不视为工具结果。

本地构建和回归通过不授予生产资格，也不会替换默认 Codex。维护工具的正式发布/安装仍要求同一精确构建的五项真实调用、两个原始 Skill、长稳、故障注入、HTTP/OAuth 和完整生产证据。证据必须新产生并放在仓库外；历史证据不能继承。

```sh
python3 -B maintain.py live --build /tmp/codex-patch-build/build \
  --out /tmp/codex-live --credential-file /absolute/private/openrouter.key \
  --login-home "$HOME/.codex"
python3 -B maintain.py seal-production --build /tmp/codex-patch-build/build --evidence /tmp/codex-production
python3 -B maintain.py promote --build /tmp/codex-patch-build/build \
  --live /tmp/codex-live --production /tmp/codex-production
python3 -B maintain.py install --build /tmp/codex-patch-build/build
```

运行时登记默认在 `~/.local/state/codex-harness-patch/codex-patch-0.172.0-20261129-3/latest`，可通过 `CODEX_HARNESS_STATE` 指定外部根目录。发布与安装保留内核锁、持久化事务恢复、精确哈希和历史 profile 隔离。独立包安装模板还会在复制、重装和激活前检查 CLI/helper 的执行权限。独立模板只验证包完整性与本地部署，不替代维护工具的生产资格门禁。

仓库里没有登记时，detect/install 明确报告未取得资格，不读取旧维护项目作为兼容回退。

## 完整生产验收入口

先在仓库外复制当前 `build/check/source` 为 SDK 工作目录，并在副本内运行 `pnpm install --frozen-lockfile`（Node 24.22.1+、pnpm 10.34.5）。验收会核对并冻结实际 SDK/MCP 测试源码，拒绝旧源码、测试替换和系统 Python 误选。不要把 node_modules 或测试输出放入已校验的构建源码目录。

```sh
# 只采集无需供应商生成的本地证据：三类一小时负载、故障注入、SDK49项及全MCP矩阵
python3 -B scripts/qualify.py --build /tmp/codex-patch-build/build \
  --target-dir /tmp/codex-patch-build/build/target --sdk-source /tmp/codex-sdk-workspace \
  --out /tmp/codex-qualification-local

# 取得用户明确授权后，完整采集7项媒体生成及主模型回合；每项一次，失败立即停止
python3 -B scripts/qualify.py --build /tmp/codex-patch-build/build \
  --target-dir /tmp/codex-patch-build/build/target --sdk-source /tmp/codex-sdk-workspace \
  --out /tmp/codex-qualification-full --authorize-seven-generations \
  --credential-file /absolute/private/openrouter.key --login-home "$HOME/.codex" \
  --image-python /absolute/existing/gpt-image-environment/bin/python
```

两次命令是互斥的执行选择；完整模式会重新采集本地证据，不导入第一次结果。需要代理时显式加 `--upstream-proxy`。7项分别为内置 imagegen、图片/视频各MCP与dynamic两条路由、gpt-image和ai-creator-talking-head-video原始Skill。图片、视频模型分别固定为 `black-forest-labs/flux.2-klein-4b`、`tbc/mischief-1`，视频3秒480p静音；主模型回合、OAuth及原视频ID轮询也会执行。不得将7项生成理解为仅7次HTTP请求或模型调用。

所有阶段使用新目录。失败保留证据，不自动重新POST、不继承历史资格，不会自动promote或替换默认安装。纯本地模式明确返回未取得生产资格；完整模式须通过原始门禁seal后再做独立发行审查。可用 `scripts/collect_production.py`、`scripts/collect_mcp.py`、`scripts/collect_original_skills.py` 分项定位，但分项通过不构成正式资格。独立 MCP 采集可通过 `--sdk-source /tmp/codex-sdk-workspace` 校验源码后，由 Node 模块解析器定位已按锁文件安装的官方 CLI，兼容当前 pnpm 的 hoisted 布局；也可显式传 `--conformance-cli /absolute/official/dist/index.js`。这样避免每个场景重新经过 npx 启动，不改变场景、断言或超时。

## 后续维护

在本项目修改维护代码与 patch，运行 `python3 -B make_release.py` 显式刷新源码输入 pins，再做回归。升级上游版本需同步更新固定提交、源码归档、patch、构建 recipe 与 tag 并重新验收。已发布 tag 不覆盖；同版本新补丁使用带日期的新 tag；同日后续补丁追加 `-2`、`-3` 序号。`PINNED.json` 是完整性清单，不代替 GitHub 身份、Git tag 或外部签名验证。

许可证沿用上游 Apache-2.0；官方源码归档保留上游 LICENSE/NOTICE。
