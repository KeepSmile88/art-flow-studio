#!/usr/bin/env python3
# -*- coding: utf-8 -*-
from __future__ import annotations
import secrets
from pathlib import Path
from typing import Any
import platformdirs
import tomlkit
from tomlkit import TOMLDocument
from flow_studio.common.app_meta import APP_ID, APP_NAME
from flow_studio.common.lock_order import LockRank, OrderedLock

class AppDirs:

    def __init__(self, root: str | Path | None=None):
        if root is not None:
            root = Path(root)
            self.config_dir = root / 'config'
            self.data_dir = root / 'data'
            self.log_dir = root / 'log'
        else:
            self.config_dir = Path(platformdirs.user_config_dir(APP_ID))
            self.data_dir = Path(platformdirs.user_data_dir(APP_ID))
            self.log_dir = Path(platformdirs.user_log_dir(APP_ID))
        for _v0 in (self.config_dir, self.data_dir, self.log_dir, self.bin_dir, self.profiles_dir):
            _v0.mkdir(parents=True, exist_ok=True)

    @property
    def bin_dir(self) -> Path:
        return self.data_dir / 'bin'

    @property
    def profiles_dir(self) -> Path:
        return self.data_dir / 'browser_profiles'

    @property
    def config_path(self) -> Path:
        return self.config_dir / 'config.toml'
DEFAULT_CONFIG = '# __APP_NAME__ 配置文件\n# 修改后保存即可生效（部分项需重启）。界面保存时本文件注释会被完整保留。\n\n[general]\n# 界面主题：pastel 粉彩粉 / lavender 淡紫 / mint 清新薄荷 / sunset 暖阳橙 /\n# sakura 樱花粉 / matcha 抹茶绿 / graphite 极简灰白 / deepsea 深海蓝（深色）/\n# starry 星空黑（深色）。也可在主窗口右上角或设置页切换。\ntheme = "pastel"\n# 输出根目录（留空 = 数据目录下的 output）；内部按日期分层 output/YYYY-MM-DD/...\noutput_dir = ""\n# 主窗口置顶 / 迷你窗口置顶 / 抽帧窗口置顶\nmain_always_on_top = false\nmini_always_on_top = true\nframe_always_on_top = false\n# 贴边隐藏开关（主窗口 / 迷你窗口）\nmain_edge_hide = true\nmini_edge_hide = true\n# 人工审核门：生成后下载前人工确认（收藏筛选亦是人工门）；默认关\nreview_gate = false\n# 生成后自动校准真实点数（Flow 点头像菜单读剩余点数覆盖台账估算；\n# 探测失败保留本地扣减并标注来源，默认开）\nauto_calibrate_points = true\n# 开机自启（可选，默认关）\nautostart = false\n# SSRF 白名单：Webhook/QC HTTP/直链下载默认拒绝内网/回环/链路本地\n# 地址；确需访问内网目标（如本机 QC 服务）时在此放行主机名/IP/网段，\n# 例：ssrf_allowlist = ["127.0.0.1", "192.168.1.0/24", "qc.local"]\nssrf_allowlist = []\n# 显式代理下跳过本机 SSRF DNS 解析（交由代理远端解析，解决国内非 TUN\n# 显式代理场景下本机 DNS 受污染；默认 false 防企业/本机代理直打内网）\nssrf_proxy_remote_dns = false\n\n[ui]\n# 监控大屏卡片密度：compact 紧凑 / standard 标准 / detail 详细\nmonitor_density = "standard"\n# Ctrl+滚轮缩放（0.6-1.8）：监控大屏卡片 / Prompt 表格 / 账号池表格\nmonitor_zoom = 1.0\n# TOTP 验证码点击显示后自动重新遮挡秒数\ntotp_reveal_sec = 15\n# 全局 UI 字体族（留空 = 跟随系统默认中文字体）与字号（pt，Ctrl+加减；与 Ctrl 滚轮缩放分开）\nfont_family = ""\nfont_size = 10\n# 护眼提醒间隔分钟数（0 = 关闭）\neye_rest_minutes = 0\n# 是否展开高级设置（默认 false = 只显示清爽好懂的基础设置）\nshow_advanced_settings = false\n# 启动欢迎与免责声明窗口：默认每次启动提示，勾选「下次启动不再显示」后置 true\nhide_welcome_disclaimer = false\ndisclaimer_accepted = false\n# 依赖向导与新手提示标记（自动维护）\nskip_dep_wizard_prompt = false\ntip_batch_seen = false\n# 批量刷图表格隐藏列清单\nprompt_hidden_columns = []\n# 当前 Tab 页（启动恢复）\ncurrent_tab = 0\n# 窗口几何 [x, y, 宽, 高] 与最大化状态（启动恢复+屏幕钳制，自动保存）\n# main_geometry = [100, 100, 1180, 760]\n# main_maximized = false\n# mini_geometry / help_geometry 同理\nprompt_zoom = 1.0\npool_zoom = 1.0\n# 交互细节：桌面通知 / 声音（默认关）/ 最小化到托盘 /\n# 减少动态效果 / 提交前预检 / 粘贴清理空白 / 异常闪烁提醒\ndesktop_notify = true\nnotify_sound = false\nminimize_to_tray = false\nreduce_motion = false\npreflight_on_submit = true\ntrim_paste = true\nflash_on_alert = true\n# 积分将耗尽预警阈值（点）\nlow_points_warn = 10\n# 首次启动向导完成标记 / 干净退出标记（崩溃恢复提示用，自动维护）\nfirst_run_done = false\nclean_exit = true\n# 迷你窗口时机：主窗最小化自动出现 / 恢复自动收起 / 启动常驻（默认关，\n# 启动绝不自动弹迷你窗，仅点击或最小化时出现）\nmini_on_minimize = true\nmini_hide_on_restore = true\nmini_resident = false\n\n[api]\n# 本地 HTTP API 监听地址与端口（仅本机回环，勿改 0.0.0.0）\nhost = "127.0.0.1"\nport = 8765\n# 访问令牌：请求须带 X-FlowStudio-Token 头。首次启动自动生成随机\n# token 落盘（防本机其他程序/网页跨站调用本地 API）；插件 options 页\n# 与 API 客户端须填同一个（界面「输出与接口」页可查看/修改）。\n# 清空后下次启动会重新生成，不提供无令牌模式。\ntoken = ""\n# 只读模式：拦截全部写工具（提交/取消/上传/改配置等），只允许查询\nreadonly = false\n# 任务完成回调地址（留空不回调）；也可在任务 JSON 里逐任务指定 callback_url\nwebhook_url = ""\n\n[downloader]\n# 采集产物独立保存目录（留空 = 走全局输出目录下的 downloads 子目录）\noutput_dir = ""\n# 批量采集自动编号起始序号与位数\nstart_seq = 1\nseq_width = 2\n# 下载完成后是否自动触发 WhisperX 语音转写及默认模型档位\nauto_transcribe = false\ntranscribe_model = "small"\n# yt-dlp / deno / ffmpeg 自定义路径（留空 = bin/ 目录 → 系统 PATH 三级查找）\nyt_dlp_path = ""\ndeno_path = ""\nffmpeg_path = ""\n# 是否挂载本地 Chrome Cookies 突破登录拦截\ncookies_from_browser = false\n# 单文件体积上限（MB，0 = 不限）\nmax_filesize_mb = 0\n# 下载分辨率：best 自动（最高）/ 1440=2K / 1080 / 720 / 360\n# （高度上限，无该档自动降档并日志说明实际档）/ audio 仅音频 mp3\nresolution = "best"\n# YouTube 字幕：同时下载中英文字幕并转 srt（默认关）\nyoutube_subtitles = false\n# WhisperX 转写性能：\n# 设备 auto=有 CUDA 用 GPU / cuda 强制 / cpu 强制；\n# 精度 auto=GPU float16、CPU int8；batch 0=按显存自适应\n# （3060 12G + medium 自动 16，OOM 自动减半重试）；\n# 词级对齐关=快速模式（srt 用段级时间戳）；VAD silero 快、\n# pyannote 重但切分更细。GPU 状态看设置页 WhisperX 组。\ntranscribe_device = "auto"\ntranscribe_compute_type = "auto"\ntranscribe_batch_size = 0\ntranscribe_align = true\ntranscribe_vad = "silero"\nsocket_timeout = 15\n# 重复链接去重策略：skip 跳过 / redownload 重下 / ask 询问\ndedup_policy = "skip"\nretries = 3\nextractor_retries = 2\n# 采集下载失败最大重试次数（系统设置→视频采集，默认 3，0=不重试；\n# cookies/登录类错误不重试直接提示开登录态）；退避间隔秒（指数退避）\nmax_retries = 3\nretry_backoff_sec = 5\n\n[frames]\n# 视频抽帧（工具菜单/采集右键独立窗口，参数改动即时保存）：\n# mode interval=按间隔秒 / fps=按帧率 / count=总帧数均匀 /\n# scene=场景变化检测（分镜）；fmt jpg/png；scale_width 0=原始。\nmode = "interval"\ninterval_sec = 1.0\nfps = 1.0\ncount = 12\nscene_threshold = 0.4\nfmt = "jpg"\nquality = 90\nscale_width = 0\nnaming = "{name}_frame_{seq:04d}"\ncontact_sheet = false\ncontact_cols = 4\n# 查看区：缩略图缩放（0.6-1.8，Ctrl+滚轮/滑杆）/ 配置区折叠\nthumb_zoom = 1.0\nconfig_collapsed = false\n\n[gallery]\n# 产出图库（工具菜单）：递归显示全局输出目录全部图片；\n# 排除目录（任意层级同名目录不显示，如废弃/不合格），\n# 设置页「产出图库」组可编辑，逗号分隔亦可\nexclude_dirs = ["废弃", "不合格"]\nalways_on_top = false\nzoom = 1.0\n\n[pool]\n# 常规任务完成后的短冷却秒数（连续成功随 ease 自动缩短至一半，默认 8 秒可缩至 4 秒）\ndefault_cooldown_seconds = 8\n# 分钟级常规冷却覆盖（0 = 使用上方 default_cooldown_seconds 秒级短间隔；>0 = 按该分钟数覆盖）\ndefault_cooldown_minutes = 0\n# 失败后短冷却（重学）分钟数\nfail_cooldown_minutes = 1\n# 触发平台限流后的指数退避基数分钟数（按 2 -> 4 -> 8 -> 16 -> 32... 分钟指数翻倍退避，成功即清零）\nrate_limit_base_minutes = 2\n# 限流指数退避封顶分钟数（防极端连续限流无限拉长永久停摆）\nrate_limit_max_minutes = 120\n# 同一 IP 同时活跃账号上限（风控克制，1-16；与调度最大线程数取小生效）\nmax_active_per_ip = 6\n\n[scheduler]\n# 最大线程数 = 全局并发上限（1-16，按网速/机器选；改后新任务按新上限\n# 派发，运行中任务不强杀）。有效上限 = min(本值, pool.max_active_per_ip,\n# platforms.<平台>.workers)，监控大屏显示三者与有效值。\nmax_threads = 6\n# 分配模式：auto = 登录态浏览器自动轮换（完成释放名额、下一个顶替）；\n# manual = 只跑手动指定了浏览器/账号的任务，未指定排队等待指定。\n# auto 下手动指定的任务仍优先且只用指定浏览器（不自动轮换）。\nassignment_mode = "auto"\n# 指定浏览器不可用时：wait = 排队等待并提示原因（默认，不擅自换）；\n# auto = 回退自动轮换分配。任务级 assignment_fallback 可覆盖本值。\nmanual_fallback = "wait"\n# 登录态轮询检测周期（秒，0=关）：只读检测已打开浏览器/插件心跳，\n# 不为检测新开浏览器；检测到恢复登录自动唤醒排队任务。\nlogin_poll_seconds = 30\n# 本地 CLI 引擎触发限流后的冷却退避基数秒数（默认 120 秒 = 2 分钟起步指数翻倍）\ncli_rate_limit_backoff_sec = 120\n\n[browser]\n# 浏览器通道：chrome = 系统 Chrome（推荐，保指纹）；chromium = Playwright 自带\nchannel = "chrome"\n# 隐藏方式：offscreen = 移出屏幕保持激活（防节流，默认）；minimize = 最小化\nhide_mode = "offscreen"\n# 沙箱：auto = Windows 开（去掉 --no-sandbox 不受支持横幅）/其他关；on/off 强制\nsandbox = "auto"\n# 浏览器心跳巡检：防长期失焦/后台节流不工作。周期+随机抖动巡检\n# 已打开标签（存活/响应/可见性/风控页）；失焦温和唤醒（置前片刻后\n# 恢复原显隐），空闲/等待期拟人小幅滚动+鼠标轨迹（生成中只读巡检，\n# 不干扰输入与提交）。任一开关关掉对应行为。\nheartbeat_enabled = true\nheartbeat_interval_seconds = 90\nheartbeat_jitter_seconds = 30\nheartbeat_wake = true\nheartbeat_humanize = true\n# 操作随机延迟抖动（毫秒，min/max）\naction_delay_min_ms = 300\naction_delay_max_ms = 1200\n# 双路浏览器：复用已有浏览器（CDP 接入）默认调试端口\nattach_default_port = 9222\n# 自定义外装 Chrome / Chromium 浏览器可执行程序路径（macOS 支持填 .app，空=自动探测）\nattach_chrome_path = ""\n# 自定义外装 Chrome User Data 或独立配置档根目录（空=自动探测系统常见位置）\nchrome_user_data_dir = ""\n# 自动探测 CDP 端口范围（如 "9222-9229,9333"；只探本机回环）\nattach_scan_ports = "9222-9229,9333"\n\n[image]\n# 切图增强参数\nupscale_factor = 2\nbilateral_d = 5\nbilateral_sigma_color = 35\nbilateral_sigma_space = 35\nunsharp_radius = 2\nunsharp_percent = 80\nunsharp_threshold = 2\njpeg_quality = 92\n\n[qc]\n# 旁路 AI 视觉质检开关（默认关 = 0 云端消耗直接入库）\nenabled = false\n# 审图通道：file（本地文件）/ http（POST 到 qc_http_url）/ mcp（大脑）/ cli（本地 CLI）\nchannel = "file"\nqc_http_url = ""\n# 本地 Agent CLI 审图程序路径与附加参数（仅本机可改，配置包导入时受保护自动剥离）\nqc_cli_executable = ""\nqc_cli_args = ""\nqc_cli_timeout_sec = 180\n# 质检拼图边长（px）\nthumb_size = 768\n# 全废自动微调重绘上限\nmax_redraw = 1\n# 质检不合格自动重绘熔断上限（轮，超限自动标记 MANUAL_REVIEW 建议人工介入）\nmax_retries = 5\n\n[gemini]\n# Gemini Key 池插件（提示词优化/TTS，默认关）\nenabled = false\n\n[extension]\n# 配套 Chrome MV3 插件（extension/ 目录，Proxy 反射页面信号回传）\n# 不装插件主程序功能不回退；端口与本地 API 端口一致（api.port）\nenabled = true\nport = 8765\n# 扩展源白名单（扩展 ID 列表）：非空时只有名单内扩展源可跨源\n# 调用本地 API/MCP（带 token 也不放行名单外扩展）；空=扩展源\n# 以 token 判定。只能本地改，预设包导入不应用 extension.*。\nallowed_ids = []\n\n[output]\n# 输出与命名（界面「输出与接口」页可视化配置；目录不存在自动递归创建）\n# 按日期分层 output/YYYY-MM-DD/...（关=直接落在输出根目录）\ndate_layer = true\n# 命名方案名（内置预设或下方自定义方案；空=历史默认名 图 {task_id}_raw / 视频 {task_id}）\nnaming_scheme = ""\n# 自定义命名模板（优先于方案名；变量 {task_id}{batch}{product}{segment}\n# {copy}{platform}{model}{date}{time}{seq}{prompt_head}{resolution}{ext}，\n# 可含 / 子目录；重名自动加序号不覆盖）\nnaming_template = ""\n# 平台实际不提供目标分辨率档位时本地 Lanczos 放大兜底（本地放大≠平台原生）\nlocal_upscale_fallback = false\n# 下载后单文件命令模板（空=不执行；变量同上 + {path}{dir}）。\n# 安全执行：参数列表方式（不经 shell），变量值不会被拆词/注入；\n# 不支持管道/重定向/&& 等 shell 语法，需要时写脚本文件再调用，\n# 例：python D:/scripts/after.py "{path}"。只能在此本地配置，\n# API/MCP 提交的任务不可携带命令字段。\npost_command = ""\n# 整批完成后批量命令模板（空=不执行；变量 {dir}{count}{batch} 等）\nbatch_command = ""\ncommand_timeout_sec = 120\n# 下载暂存目录（产物完整性核查用：预期产物缺失时到这里找同名文件\n# 一键归位；如浏览器默认下载目录。留空=不查暂存。只查此目录与\n# 配置的输出目录，绝不扫系统目录）\nstaging_dir = ""\n# 多个暂存目录（可选数组，与 staging_dir 合并）\nstaging_dirs = []\n\n[output.naming_schemes]\n# 用户自定义命名方案：方案名 = "模板"（界面保存命名方案时写入这里）\n\n[gdrive]\n# Google Drive 批量增量上传（界面「Drive 上传」页；源目录不存在报错不创建）\nconcurrency = 2\nchunk_size_mb = 8\n# 增量判定加 sha256 哈希校验（关=大小+mtime）\nhash_check = false\n# 文件变化策略：overwrite = 覆盖原 Drive 文件；new_version = 传新文件\nchanged_policy = "overwrite"\n# 上传后是否自动生成公开分享链接（默认关，保护隐私）\nshare_anyone = false\n\n[proxy]\n# 代理三档：none=无代理 / global=全局一个 / ports=多代理端口池（账号稳定分配）\nmode = "none"\n# 全局代理，如 http://user:pass@127.0.0.1:7890 或 socks5://127.0.0.1:1080\nurl = ""\n# 端口池（ports 模式），如 ["http://127.0.0.1:7891", "http://127.0.0.1:7892"]\nports = []\n# 代理失败是否允许回退直连（默认否，防 IP 泄漏）\nallow_fallback = false\n\n[retry]\n# 指数退避重试：最大次数 / 基数秒 / 单次上限秒 / 总时长上限秒\nmax_attempts = 4\nbase_sec = 1.0\ncap_sec = 60.0\nmax_total_sec = 300.0\n\n[logging]\n# 统一日志级别：DEBUG / INFO / WARNING / ERROR（设置页可调）\nlevel = "INFO"\n# 日志按日轮转保留天数\nretention_days = 14\n\n[mcp]\n# MCP 接口（供 Antigravity 等 MCP 客户端操作，默认关）\nenabled = false\n# 传输：http（streamable-http，绑本地回环，GUI 内启用）/\n# stdio（仅独立子进程 main.py --mcp-stdio；GUI 内启用时\n# 自动切 http）\ntransport = "http"\nhost = "127.0.0.1"\nport = 8766\n# HTTP 模式访问令牌（请求须带 X-FlowStudio-Token 头；首次启动\n# 自动生成随机 token 落盘，清空后下次启动重新生成）\ntoken = ""\n# 三模式：human 人工（MCP 只读感知）/ brain 大脑全自动 /\n# collab 协同（默认，人工接管优先）。只能本地界面切换。\nmode = "collab"\n# 只读模式：拦截全部 MCP 写工具\nreadonly = false\n\n[platforms.flow]\nenabled = true\n# 平台并发上限（1-16，与全局最大线程数取小生效）\nworkers = 4\n# 每日点数额度（免费账号 50）\ndaily_points = 50\n# 平台级输出目录（空=全局；批次级 settings.output_dir 优先；自动递归创建）\noutput_dir = ""\n# 平台级命名方案名（空=全局）\nnaming_scheme = ""\n# 默认下载分辨率：original 原图 / 1k / 2k / 4k（2k/4k 走平台 Upscale）\ndownload_resolution = "2k"\n# 下载策略：all=全部下载 / favorites_only=仅收藏下载（未收藏保留记录\n# 待补下载）/ manual_favorites=生成后不下载，收藏后手动批量下载。\n# 补下载只下已生成结果，不重跑生成、不重复扣积分。\ndownload_policy = "all"\n\n[platforms.flow.selectors]\n# Flow 页面选择器多路兜底：每个元素一条策略链，按序尝试\n# CSS -> XPath -> 文本(中英) -> ARIA role -> 结构特征，判定可见/可点/唯一。\n# 值写字符串 = 该条排链首 + 内置兜底链；写数组 = 整链以配置为准（可调序/增删）。\n# 策略前缀：css: / xpath: / text: / role:button[name=Generate|生成] / struct:\n# 例：generate_button = ["css:.my-gen", "xpath://button[1]", "text:生成"]\n# 真机校准：先跑「诊断探针」看命中报告（哪条生效/靠兜底/全失效），再照报告改这里。\n# 异常态判定链（可选覆盖）：anomaly_captcha / anomaly_rate_limited /\n# anomaly_insufficient，写法同上；不写走内置链 + 页面文本多语言信号。\nprompt_input = "[contenteditable=\'true\']"\nupload_button = "button:has-text(\'Upload\')"\nfile_input = "input[type=\'file\']"\ngenerate_button = "button:has-text(\'Generate\')"\nupscale_button = "button:has-text(\'Upscale\')"\n# Upscale 档位选项模板（{value}=2K/4K；留空=只点 Upscale 用平台默认档）\nupscale_option = "xpath://button[normalize-space(.)=\'{value}\']"\ndownload_button = "button:has-text(\'Download\')"\n# 收藏星标（标记收藏后下载；本地台账为准，浏览器同步失败不阻塞）\nfavorite_button = "button[aria-label*=\'favorite\' i]"\nresult_image = "img[src*=\'flow-content\']"\nresult_video = "video"\n# 生图/生视频模式切换（整文本精确匹配，\n# 子串会把 Image 误点 Add image；留空关闭点选）\nmode_option = "xpath://button[normalize-space(.)=\'{value}\']"\n# 生成数量 x1-x4（整文本精确，子串 x1 会误中 1024x1024）\ncount_option = "xpath://button[normalize-space(.)=\'{value}\']"\nlogin_indicator = "text=/Sign in|登录/"\npoints_text = "text=/credits|点数/i"\nloading_indicator = "text=/generating|生成中/i"\n# 首尾帧模式：尾帧上传入口/文件框（多路兜底，留空走内置链）\nend_image_button = "button[aria-label*=\'end frame\' i]"\nend_image_input = "input[type=\'file\'][aria-label*=\'end\' i]"\n# 真实点数探测：点头像菜单读剩余点数（读后关菜单，失败回退台账估算）\navatar_button = "button[aria-label*=\'account\' i]"\npoints_menu_text = "[role=\'menu\']"\n# settings 点选模板（{value}=模型/尺寸/时长，提交前真正应用到页面；\n# 找不到选项明确报错不静默提交；留空=关闭该项点选）\nmodel_option = "button:has-text(\'{value}\')"\naspect_option = "button:has-text(\'{value}\')"\nduration_option = "button:has-text(\'{value}\')"\nsettings_button = "button[aria-label*=\'settings\' i]"\n\n[platforms.vidu]\n# Vidu 文生/图生/参考生视频（vidu.com）\nenabled = true\nworkers = 1\n# 新账号默认套餐：free / standard / premium / ultimate\n# （Free 每月40积分+每日登录积分；Standard 800/月；Premium 3500/月+每日20条错峰；\n#  Ultimate 10000/月+每日200条错峰；订阅积分30天有效不结转）\nplan = "free"\n# 以下 0 = 按套餐预设；非 0 覆盖新账号默认值\nmonthly_points = 0\noffpeak_daily = 0\n# 每日登录积分额度（官方未公布具体数，真机确认后填；每日回满）\ndaily_login_points = 0\n# 额度消耗顺序：offpeak_first = 先用错峰条数；points_first = 先扣积分\nquota_preference = "offpeak_first"\n# 视频质检抽帧：qc.enabled 开启时，抽首/中/尾帧拼图走审图通道（默认关）\nqc_extract_frames = false\n# 平台级输出目录 / 命名方案（空=全局；批次级优先；目录自动递归创建）\noutput_dir = ""\nnaming_scheme = ""\n# 默认下载分辨率：original 按生成分辨率 / 1k=1080P / 2k=1440P / 4k\ndownload_resolution = "original"\n\n[platforms.vidu.pricing]\n# 计价覆盖（留空/删除=用内置查证值；未公布组合为估算，真机以页面显示为准）\n# q4_per_sec_540p = 2.0\n# q4_720p_multiplier = 2.0\n# q4_1080p_multiplier = 4.0\n# q4_1440p_multiplier = 6.0\n# q4_4k_multiplier = 10.0\n# q3_2k_multiplier = 1.5\n# q3_4k_multiplier = 3.0\n# q3_ref_flash_per_sec = 3.0\n# q3_ref_cinematic_per_sec = 6.0\n# audio_surcharge_per_sec = 0.0\n\n[platforms.vidu.selectors]\n# Vidu 页面选择器多路兜底：规则同 Flow（字符串排链首+内置链，数组整链覆盖，\n# 前缀 css:/xpath:/text:/role:/struct:）。真机先跑诊断探针看命中报告再改。\n# *_option 模板可含 {value} 占位，按任务 settings 点选；留空=不点选\nprompt_input = "textarea"\nupload_button = "button:has-text(\'Upload\')"\nfile_input = "input[type=\'file\']"\ngenerate_button = "button:has-text(\'Generate\')"\nresult_video = "video"\ndownload_button = "button:has-text(\'Download\')"\nupscale_button = ""\nlogin_indicator = "text=/Log in|登录/"\npoints_text = "text=/credits|积分/i"\noffpeak_text = "text=/off-peak|错峰/i"\nprogress_indicator = "text=/Generating|生成中|排队/i"\nmode_option = "xpath://button[normalize-space(.)=\'{value}\']"\nmodel_option = "button:has-text(\'{value}\')"\nduration_option = "button:has-text(\'{value}\')"\nresolution_option = "button:has-text(\'{value}\')"\naspect_option = "button:has-text(\'{value}\')"\ncount_option = "xpath://button[normalize-space(.)=\'{value}\']"\naudio_option = "xpath://button[normalize-space(.)=\'{value}\']"\n# 首尾帧模式：尾帧上传入口/文件框（多路兜底，留空走内置链）\nend_image_button = "button[aria-label*=\'end frame\' i]"\nend_image_input = "input[type=\'file\'][aria-label*=\'end\' i]"\n\n[platforms.gpt]\n# GPT：ChatGPT 网页生图（chatgpt.com）。真实限额/选择器待真机校准。\nenabled = true\nworkers = 4\n# 新账号默认档位：free / plus / pro / team（保守默认每日生图限额\n# Free 3 / Plus 50 / Pro 200 / Team 100 张，待真机校准）\nplan = "free"\n# 每日生图限额覆盖（0=按档位预设；1 张扣 1 额度，每日刷新回满）\ndaily_limit = 0\noutput_dir = ""\nnaming_scheme = ""\n# 默认下载分辨率：1k=平台原图（长边约1024）；2k/4k 本地放大兜底（非原生）\ndownload_resolution = "1k"\n\n[platforms.codex]\n# Codex：本地 codex exec 内置 image_gen 生图（非浏览器、无账号池）。\n# 前置：安装 Codex CLI 后在终端运行 codex login，用 ChatGPT 套餐\n# 登录（无需 API key）；约 1-3 分钟/张，逐张调用。套餐额度消耗\n# 无公开读数：积分未知，不估算、不扣本地账本。\nenabled = true\n# 平台并发上限（默认 1，套餐限额未知克制并发；与全局取小生效）\nworkers = 1\n# codex 可执行文件路径（空=PATH 查找 codex；Windows npm 安装为\n# codex.cmd shim 亦可填其路径）\nexecutable = ""\n# codex agent 模型（空=套餐默认；任务 custom_model 可逐任务覆盖，\n# 生图工具本身为默认 image_gen）\nmodel = ""\n# 单张超时秒数（超时杀子进程树；默认 600）\ntimeout_sec = 600\n# 产物目录（空=$CODEX_HOME/generated_images 或 ~/.codex/generated_images）\ngenerated_images_dir = ""\n# codex exec 沙箱：read-only（默认，只生图不写文件）/\n# workspace-write / danger-full-access（不推荐）\nsandbox = "read-only"\noutput_dir = ""\nnaming_scheme = ""\ndownload_resolution = "original"\n\n[platforms.gpt.selectors]\n# GPT 页面选择器多路兜底：规则同 Flow（字符串排链首+内置链，数组整链覆盖）。\nprompt_input = "#prompt-textarea"\nupload_button = "button[aria-label*=\'attach\' i]"\nfile_input = "input[type=\'file\']"\ngenerate_button = "button[aria-label=\'Send prompt\']"\nresult_image = "img[src*=\'oaiusercontent\']"\ndownload_button = "button[aria-label*=\'download\' i]"\nlogin_indicator = "text=/Log in|登录/"\npoints_text = "text=/remaining|剩余|额度/i"\nloading_indicator = "text=/Creating image|生成中/i"\nmodel_option = "button:has-text(\'{value}\')"\naspect_option = "button:has-text(\'{value}\')"\n\n[platforms.arena]\n# Arena：Arena AI 网页生图与图生词（arena.ai / lmarena.ai）。\nenabled = true\nworkers = 4\nplan = "free"\ndaily_limit = 0\noutput_dir = ""\nnaming_scheme = ""\ndownload_resolution = "1k"\n\n[platforms.arena.selectors]\n# Arena 页面选择器多路兜底（留空或默认排链首，内置五级兜底链自动接力）。\nprompt_input = "textarea[name=\'message\']"\nupload_button = "button[aria-label*=\'attach\' i]"\nfile_input = "input[type=\'file\']"\ngenerate_button = "button[type=\'submit\']"\nresult_image = "img[data-testid*=\'generated-image\' i]"\ndownload_button = "button[aria-label*=\'download\' i]"\nlogin_indicator = "text=/Sign in|Log in|登录/"\npoints_text = "text=/remaining|剩余|额度/i"\nloading_indicator = "text=/generating|生成中/i"\nmodel_option = "button:has-text(\'{value}\')"\naspect_option = "button:has-text(\'{value}\')"\n\n[platforms.muse]\n# Muse：Meta Muse AI 网页生图与图生词（muse.ai / meta.ai）。\nenabled = true\nworkers = 4\nplan = "free"\ndaily_limit = 0\noutput_dir = ""\nnaming_scheme = ""\ndownload_resolution = "1k"\n\n[platforms.muse.selectors]\n# Muse 页面选择器多路兜底（留空或默认排链首，内置五级兜底链自动接力）。\nprompt_input = "textarea[placeholder*=\'Imagine\' i]"\nupload_button = "button[aria-label*=\'attach\' i]"\nfile_input = "input[type=\'file\']"\ngenerate_button = "button[aria-label*=\'Send\' i]"\nresult_image = "img[src*=\'fbcdn.net\']"\ndownload_button = "button[aria-label*=\'download\' i]"\nlogin_indicator = "text=/Log in|Sign in|登录/"\npoints_text = "text=/remaining|剩余|额度/i"\nloading_indicator = "text=/imagining|generating|生成中/i"\nmodel_option = "button:has-text(\'{value}\')"\naspect_option = "button:has-text(\'{value}\')"\n\n[platforms.gemini]\n# Gemini：Google Gemini 网页生图与图生词（gemini.google.com）。\nenabled = true\nworkers = 4\nplan = "free"\ndaily_limit = 0\noutput_dir = ""\nnaming_scheme = ""\ndownload_resolution = "1k"\n\n[platforms.gemini.selectors]\n# Gemini 页面选择器多路兜底（留空或默认排链首，内置五级兜底链自动接力）。\nprompt_input = "rich-textarea .ql-editor[contenteditable=\'true\']"\nupload_button = "button[aria-label*=\'Open upload file menu\' i]"\nfile_input = "input[type=\'file\']"\ngenerate_button = "button.send-button"\nresult_image = "generated-image img"\ndownload_button = "button[aria-label*=\'Download\' i]"\nlogin_indicator = "text=/Sign in|登录/"\npoints_text = "text=/remaining|剩余|额度/i"\nloading_indicator = "text=/generating|生成中/i"\nmodel_option = "button:has-text(\'{value}\')"\naspect_option = "button:has-text(\'{value}\')"\n\n[platforms.claude]\n# Claude：Anthropic Claude 网页图生词文本反推（claude.ai，无生图能力）。\nenabled = true\nworkers = 4\nplan = "free"\ndaily_limit = 0\noutput_dir = ""\nnaming_scheme = ""\ndownload_resolution = "1k"\n\n[platforms.claude.selectors]\n# Claude 页面选择器多路兜底（留空或默认排链首，内置兜底链自动接力）。\nprompt_input = "div[contenteditable=\'true\'][data-testid=\'chat-input\']"\nupload_button = "button[aria-label*=\'Add files\' i]"\nfile_input = "input[type=\'file\']"\ngenerate_button = "button[aria-label=\'Send message\']"\nlogin_indicator = "text=/Log in|Sign up|登录/"\nloading_indicator = "button[aria-label*=\'Stop response\' i]"\n\n[platforms.aistudio]\n# AI Studio：Google AI Studio 网页生图与图生词（aistudio.google.com）。\nenabled = true\nworkers = 4\nplan = "free"\ndaily_limit = 0\noutput_dir = ""\nnaming_scheme = ""\ndownload_resolution = "1k"\n\n[platforms.aistudio.selectors]\n# AI Studio 页面选择器多路兜底（留空或默认排链首，内置五级兜底链自动接力）。\nprompt_input = "ms-prompt-input-wrapper textarea"\nupload_button = "button[aria-label*=\'Insert assets\' i]"\nfile_input = "input[type=\'file\']"\ngenerate_button = "button[aria-label=\'Run\']"\nresult_image = "ms-chat-turn img[src*=\'googleusercontent.com\']"\ndownload_button = "button[aria-label*=\'Download\' i]"\nlogin_indicator = "text=/Sign in|登录/"\npoints_text = "text=/remaining|剩余|额度/i"\nloading_indicator = "text=/running|generating|生成中/i"\nmodel_option = "button:has-text(\'{value}\')"\naspect_option = "button:has-text(\'{value}\')"\n\n[upscaler]\n# 本地无损 2K/4K 放大与原图色彩物理锁死引擎配置\ntarget_width = 1536\ntarget_height = 2752\nscale_factor = 0.0\nkeep_native_scale = false\nlock_original_color = true\nbackend = "auto"\nmodel_path = ""\nmodels_dir = ""\noutput_dir = ""\nprecision = "auto"\ntile_size = 512\nfp16 = true\noutput_format = "png"\n\n[color_studio]\n# 专业非破坏性批量调色工作台（32 位浮点引擎）配置\nmodels_dir = ""\nluts_dir = ""\noutput_dir = ""\noutput_format = "png"\n'.replace('__APP_NAME__', APP_NAME)

class ConfigManager:

    def __init__(self, dirs: AppDirs):
        self.dirs = dirs
        self.path = dirs.config_path
        self._lock = OrderedLock('config', LockRank.CONFIG, rlock=True)
        self._doc: TOMLDocument
        _v0 = self.path.exists()
        if not _v0:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(DEFAULT_CONFIG, encoding='utf-8')
        self._doc = tomlkit.parse(self.path.read_text(encoding='utf-8'))
        if _v0:
            self._migrate_legacy_slow_defaults()
        self.ensure_tokens()

    def _migrate_legacy_slow_defaults(self) -> None:
        with self._lock:
            _v4 = self._doc.get('pool')
            if not isinstance(_v4, dict):
                return
            if 'default_cooldown_seconds' in _v4:
                return
            _v5: dict[str, Any] = {'pool.default_cooldown_seconds': 8, 'pool.rate_limit_max_minutes': 120}
            _v1 = (('pool.default_cooldown_minutes', 30, 0), ('pool.fail_cooldown_minutes', 5, 1), ('pool.rate_limit_base_minutes', 60, 2), ('pool.max_active_per_ip', 4, 6), ('scheduler.max_threads', 4, 6), ('scheduler.cli_rate_limit_backoff_sec', 900, 120), ('platforms.flow.workers', 2, 4), ('platforms.gpt.workers', 1, 4), ('platforms.arena.workers', 1, 4), ('platforms.muse.workers', 1, 4), ('platforms.gemini.workers', 1, 4), ('platforms.claude.workers', 1, 4), ('platforms.aistudio.workers', 1, 4))
            for _v0, _v3, _v2 in _v1:
                if self.get(_v0, None) == _v3:
                    _v5[_v0] = _v2
            self.set_many(_v5)

    def ensure_tokens(self) -> None:
        for _v1 in ('api.token', 'mcp.token'):
            _v0 = self.get(_v1, '')
            if not isinstance(_v0, str) or not _v0.strip():
                self.set(_v1, secrets.token_urlsafe(32))

    def get(self, dotted: str, default: Any=None) -> Any:
        with self._lock:
            _v0: Any = self._doc
            for _v1 in dotted.split('.'):
                if not isinstance(_v0, dict) or _v1 not in _v0:
                    return default
                _v0 = _v0[_v1]
            return _v0.unwrap() if hasattr(_v0, 'unwrap') else _v0

    def _set_locked(self, dotted: str, value: Any) -> None:
        _v2 = dotted.split('.')
        _v0: Any = self._doc
        for _v1 in _v2[:-1]:
            if _v1 not in _v0:
                _v0[_v1] = tomlkit.table()
            _v0 = _v0[_v1]
        _v0[_v2[-1]] = value

    def set(self, dotted: str, value: Any) -> None:
        with self._lock:
            self._set_locked(dotted, value)
            self._save_locked()

    def set_many(self, values: dict) -> int:
        with self._lock:
            for _v0, _v1 in (values or {}).items():
                self._set_locked(str(_v0), _v1)
            if values:
                self._save_locked()
            return len(values or {})

    def _save_locked(self) -> None:
        from flow_studio.common.atomic_file import atomic_write_text
        self.path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(self.path, tomlkit.dumps(self._doc))

    def reload(self) -> dict:
        from flow_studio.common.atomic_file import atomic_write_text
        with self._lock:
            if not self.path.exists():
                self.path.parent.mkdir(parents=True, exist_ok=True)
                atomic_write_text(self.path, DEFAULT_CONFIG)
            self._doc = tomlkit.parse(self.path.read_text(encoding='utf-8'))
            self.ensure_tokens()
            return self._doc.unwrap()

    def replace_raw_toml(self, text: str) -> dict:
        from flow_studio.common.atomic_file import atomic_write_text
        if not isinstance(text, str):
            raise TypeError('TOML 配置文本必须是字符串')
        _v0 = tomlkit.parse(text)
        if not isinstance(_v0, dict):
            raise ValueError('TOML 顶层必须是表结构')
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write_text(self.path, text)
            self._doc = tomlkit.parse(self.path.read_text(encoding='utf-8'))
            self.ensure_tokens()
            return self._doc.unwrap()

    def as_dict(self) -> dict:
        with self._lock:
            return self._doc.unwrap()
