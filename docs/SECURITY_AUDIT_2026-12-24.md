# AFS 安全审核报告（2026-12-24）

审核标准：「软件安全自审」提示词（依赖漏洞 / 代码漏洞 / 密钥与凭据泄露 / 审核报告四部分）。

## 1. 项目概况

| 项 | 内容 |
|---|---|
| 语言 / 框架 | Python 3.12（PySide6 桌面端、FastAPI + uvicorn 本机 API、官方 MCP SDK FastMCP）；Chrome MV3 扩展（原生 JS，无 npm 依赖） |
| 依赖清单 | `requirements.txt` / `pyproject.toml`（19 个直接依赖，`>=` 范围约束，无锁文件）；`constraints.txt`（10 个 AI 可选依赖锁定） |
| 实际环境 | 运行 AFS 的系统 Python 3.12，共 191 个已安装包，全部送 OSV.dev 批量查询 |
| CI/CD | `.github/workflows/release.yml`（tag / 手动触发的三平台构建发布） |
| 审核范围 | `flow_studio/`、`main.py`、`extension/`、`scripts/`、`tools/`、`installer/`、CI 工作流、git 全部历史 |

## 2. 问题汇总

| 编号 | 类别 | 严重级别 | 位置 | 状态 |
|---|---|---|---|---|
| D1 | 依赖 | High | setuptools 78.1.0（CVE-2025-47273 路径穿越） | 构建声明已修复；本机环境待开发者决定 [已更新] |
| D2 | 依赖 | High | torch 2.8.0（CVE-2026-24747 不可信 checkpoint RCE 等 8 条） | 待开发者决定（实际可利用性低） |
| D3 | 依赖 | High | transformers 4.57.6（间接依赖，CVE-2026-4372 / 5241 / 9856 / 80047 等） | 待开发者决定（实际可利用性低） |
| D4 | 依赖 | Medium | filelock 4.2.4（间接依赖，30 条锁竞争类，最高 Moderate） | 待开发者决定 |
| D5 | 依赖 | Low | 主依赖无锁文件；scenedetect 实装 0.7.4 与锁定 0.6.7.1 漂移 | 建议关注 |
| C1 | 代码（CI） | Medium | `release.yml` 解析版本号步骤：`${{ inputs.version_tag }}` 直接拼入 shell | 已修复 |
| C2 | 代码（CI） | Medium | `release.yml` 全局 `permissions: contents: write` | 已修复 |
| C3 | 代码（CI） | Medium | 第三方 Action `softprops/action-gh-release@v2` 未固定 SHA | 已修复 |
| C4 | 代码（扩展） | Medium | `extension/manifest.json` 重新加入 `debugger` 权限（工作区未提交改动） | 待开发者决定 |
| C5 | 代码（CI） | Low | 官方 `actions/*@v4/v5` 仅固定大版本标签 | 建议关注 |
| C6 | 代码（CI） | Low | `signtool /p $env:PFX_PWD` 口令出现在进程参数中（日志已被 secrets 掩码） | 建议关注 |
| K | 密钥 | — | 工作区与 git 全历史未发现硬编码密钥 / 私钥 / Webhook / OAuth 凭据 | 无问题 |

## 3. 已修复的问题及改动

- **C1 脚本注入**：手动触发输入改经 `env:`（`INPUT_VERSION_TAG` / `INPUT_PRERELEASE`）传入，并对版本号做白名单校验
  `^v?\d+\.\d+\.\d+([.-][0-9A-Za-z.]+)?$`。不合规则直接失败，因为该值会写进 `GITHUB_OUTPUT`，被后续构建和 Release 正文引用。
  已验证：`v0.28.0`、`v1.2.3-rc.1` 放行，`v1$(id)`、`v1;rm -rf` 拒绝。
- **C2 权限过宽**：工作流默认改为 `contents: read`，仅 `publish-release` job 单独授予 `contents: write`。
- **C3 第三方 Action 未固定**：`softprops/action-gh-release` 固定为 `3bb12739c298aeb8a4eeaf626c5b8d85266b0e65`。
  这是 `git ls-remote` 实测得到的提交，`v2` 与 `v2.6.2` 两个标签都指向它。
- **D1 构建声明**：`pyproject.toml` 的 `[build-system] requires` 从 `setuptools>=68` 提高到 `setuptools>=78.1.1`。

## 4. 需要开发者决定的问题

- **D1 本机 setuptools 78.1.0**：受影响的是 `PackageIndex.download`（easy_install 旧路径），AFS 运行时不调用。
  - 建议执行 `python -m pip install -U "setuptools>=78.1.1"`。这是补丁级升级，但会改动系统 Python 环境，所以留给开发者执行。
- **D2 torch 2.8.0**：
  - 实际风险：项目唯一的 `torch.load` 在 `flow_studio/core/local_upscaler.py`，只加载经 SHA-256 校验的官方权重，并开启 `weights_only=True`。
  - 利用条件：要加载攻击者提供的 checkpoint，这一点不满足，实际风险低。
  - 修复：要升到 2.10.0。torch 是"用户指定锁定组合"（含 torchvision / torchaudio / whisperx），升级需真机验证兼容性。
  - 可选方案：A. 保持锁定，仅加载官方校验权重（现状）；B. 整组升级到 torch 2.10+ 并回归 whisperx。建议 A，择期做 B。
  - 另有 CVE-2026-4538 暂无修复版本：本地低权限利用，桌面单用户场景风险低。
- **D3 transformers 4.57.6**：
  - 来源：间接依赖（whisperx / pyannote）。
  - 利用条件：漏洞需要加载不可信模型、开启 `trust_remote_code`，或调用 `save_pretrained` 的特定路径。项目只加载固定的官方模型，实际风险低。
  - 修复：要升到 5.x 大版本，部分漏洞暂无修复版本。
  - 建议：随 D2 整组升级时一并评估。在此之前不要加载来源不明的模型。
- **D4 filelock 4.2.4**：
  - 风险：多用户共享目录下的锁竞争和文件覆盖，单用户桌面场景风险低。
  - 修复：升到 4.3.0 即可；它是 torch / huggingface 的间接依赖。
  - 建议：执行 `pip install -U "filelock>=4.3.0"`，并加入 `constraints.txt` 固定版本。
- **C4 扩展 debugger 权限**：
  - 现状：工作区改动重新加入了 `debugger` 权限，用于 Google Flow 发送按钮的原生信任点击，并新增了无 debugger 的 `manifest.store.json` 双版本。
  - 已做的收窄（审查确认）：
    - 只接受本扩展自身发来的消息；
    - 只对 URL 属于 Flow 平台的标签 attach；
    - 只发送数值坐标的一次鼠标点击；
    - 完成后立即 detach。
  - 剩余风险：`debugger` 权限理论上可完全控制已 attach 的页面，Chrome 会显示调试提示条，商店审核也更严格。
  - 注意：`tests/test_extension_auto_bind.py::test_no_debugger_no_auto_focus_and_precise_chip_cleanup` 断言不含 debugger，与该改动冲突，需要同步调整测试或设计。
  - 可选方案：A. 本地版保留 debugger，商店版不带（现状）；B. 全部移除，只靠 `submit_unconfirmed` 和引擎 150s 确认兜底。

## 5. 已确认无问题的防护（抽查要点）

- **本机 API（:8765）/ MCP（:8766）**：
  - 只绑定回环地址；
  - Host 白名单防 DNS rebinding；
  - 校验 Origin，并支持扩展 ID 白名单；
  - 令牌用 `hmac.compare_digest` 比较，令牌由 `secrets.token_urlsafe(32)` 生成，无令牌一律拒绝；
  - 支持只读模式。
- **MCP 写配置**：`set_config` 走可写白名单。`post_command`、外部二进制路径、监听地址、令牌、沙箱根、代理、扩展白名单等都在
  `PROTECTED_IMPORT_KEYS` 里，AI 大脑和导入的预设包都无法改写，阻断了"改配置 → 执行任意命令"这条路径。
- **扩展**：
  - 页面消息校验 `event.source === window` 和 origin；
  - 平台判断按主机名精确匹配或子域后缀匹配；
  - 无 `externally_connectable`，不远程加载代码；
  - 外部入口禁止调用 `fetch_result` / `submit_prompt`。
- **加密**：
  - 凭据库用 PBKDF2-SHA256（60 万次迭代）派生 KEK，AES-256-GCM 加密；
  - salt 和 nonce 每次都由 `os.urandom` 生成，无硬编码 IV 或盐；
  - 未发现 MD5 / SHA1 / ECB 用于安全用途，也未关闭 TLS 证书校验。
- **注入 / 反序列化**：
  - 无 `shell=True`、`os.system`、`eval` / `exec`（字符串代码）、`pickle.load`、`yaml.load`；
  - 技能包 ZIP 解压有 ZipSlip 校验；
  - 文件类 API 用 `resolve()` + `is_relative_to` 做沙箱。
- **密钥**：
  - `.env`、`vault.enc`、`logs/`、`data/` 均在 `.gitignore` 中；
  - git 全历史未发现密钥；
  - 日志只记录配置键名，不记录密钥值。

## 6. 修复后的验证

- 工作流 YAML 解析通过，权限为顶层只读、发布 job 可写。
- 版本号白名单实测：合法版本放行，`v1$(id)`、`v1;rm -rf` 拒绝。
- `pyproject.toml` 解析通过；依赖防漂移等相关测试 6 个文件 69 个全部通过。
- 全量 pytest（每个测试文件独立进程）：122 个文件、1688 个测试通过，以下 6 个文件异常，均与本次安全修复无关：
  - `test_mock_chains::test_flow_full_chain_variants[flow_standard.html]`：工作区 `platforms/flow.py` 新增首选选择器后，模拟页 `tests/mock_pages/flow_standard.html` 还是旧结构，走了兜底。
  - `test_frame_extract::test_mcp_extract_frames_sandbox`：工作区 `mcp_server.py` 的安全断开功能新增了 `_sec_lock`，测试用 `__new__` 绕过了 `__init__`，没有这个属性。
  - `test_output_gallery`、`test_color_grader` 的"挂起"以及 `test_download_retry_token` 的退出码 139：**已查明并修复**。
    - 根因：系统 Python 同时装了 PyQt5 5.15，qtpy 默认选 PyQt5；`ui_widgets.py` 先 `import qtawesome` 再导入 PySide6，同一进程混载 PyQt5 和 PySide6 触发 access violation。
    - 修复：`flow_studio/__init__.py`、`flow_studio/ui/__init__.py`、`main.py`、`tests/conftest.py` 都锁定 `QT_API=pyside6`。
    - 回归：新增 `tests/test_ui_interaction.py::test_qt_binding_locked_to_pyside6_before_qtawesome`。
    - 修复后用系统 Python 跑这 3 个文件，49 个全部通过。
  - `test_upscaler_nomos_span_presets`：整文件被跳过（缺少可选模型），属正常情况。

## 7. 剩余风险与后续建议

1. 主依赖采用 `>=` 范围且无锁文件，每次重新安装的版本不可复现。建议发布构建时生成 `pip freeze` 快照或 hash 锁文件，并在 CI 中加入 `pip-audit`。
2. 官方 `actions/*` 也可以固定到 SHA，再用 Dependabot 的 `github-actions` 生态自动升级。
3. AI 依赖组合（torch / transformers / filelock）建议按季度整组升级并回归测试。
4. 本次为抽查式代码审查（重点覆盖对外暴露面：API / MCP / 扩展 / 子进程 / 加密 / 文件沙箱 / CI），未逐行审查全部 UI 代码。
